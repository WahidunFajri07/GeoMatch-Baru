"""Admin source inventory and dependency-checked, atomic selective deletion."""

import hashlib
import json
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from app.config import settings
from app.database import Base
from app.models.coordinate_repair import CoordinateRepair
from app.models.correction import CorrectionCheck, CorrectionTarget
from app.models.correction_decision import CorrectionDecision
from app.models.master_sisa import (
    CleanedMasterRecord,
    MasterPreparation,
    MasterSisaRecord,
    MasterSnapshot,
)
from app.models.master_summary import MasterSummaryCache
from app.models.matching import MatchCandidate, MatchingRun, ReconciliationProcess
from app.models.pdpj import PdpjRecommendation, PdpjReview, PdpjRow
from app.models.upload import BatchStatus, SourceRecord, UploadBatch
from app.models.upload_file import UploadFileArchive, UploadSheetImport
from app.modules.auth.router import verify_admin
from app.modules.auth.security import AdminUser, DbSession, audit
from app.modules.pdpj.service import lock_review_session
from app.modules.upload.archive import archive_path
from app.modules.upload.progress import upload_lock
from app.modules.upload.storage import database_write_error

router = APIRouter(prefix="/admin/sources", tags=["Source Administration"])
SAFE_CHILDREN = {
    "source_records",
    "coordinate_repairs",
    "upload_sheet_imports",
    "cleaned_master_records",
}
SOURCE_KEYS = {"prabayar", "pascabayar", "dil", "pdpj", "target"}
REFERENCE_LABELS = {
    "pdpj_rows": "Baris pemeriksaan PDPJ",
    "pdpj_recommendations": "Rekomendasi pemeriksaan PDPJ",
    "master_sisa_records": "Baris snapshot master",
    "correction_master_observations": "Observasi master koreksi",
    "match_candidates": "Kandidat rekonsiliasi",
    "correction_targets": "Hasil pemeriksaan koreksi",
    "correction_decisions": "Keputusan koreksi",
    "pdpj_reviews": "Pemeriksaan PDPJ",
    "master_snapshots": "Snapshot master",
    "master_preparations": "Persiapan master",
    "reconciliation_processes": "Proses rekonsiliasi",
}


def upload_sessions() -> list[tuple[str, dict[str, Any]]]:
    """Read only upload ownership metadata, never source cell contents."""
    result = []
    for path in (Path(settings.UPLOAD_STORAGE_DIR) / "progress").glob("*.json"):
        try:
            result.append((path.stem, json.loads(path.read_text(encoding="utf-8"))))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            raise HTTPException(
                503, "Status unggahan belum dapat diperiksa. Coba lagi."
            ) from exc
    return result


def owns_batch(snapshot: dict[str, Any], batch: UploadBatch) -> bool:
    return any(
        item.get("id") == batch.id
        and item.get("created_at")
        == (batch.created_at.isoformat() if batch.created_at else None)
        for item in snapshot.get("batches", [])
    )


def inventory(
    db: Session, ids: list[int] | None = None, *, include_references: bool = False
) -> list[dict[str, Any]]:
    batches = db.query(UploadBatch).order_by(UploadBatch.id.desc())
    if ids is not None:
        batches = batches.filter(UploadBatch.id.in_(ids))
    sources = {batch.id: batch for batch in batches.all()}
    if not sources:
        return []
    dependencies: dict[int, dict[tuple[str, int], dict[str, Any]]] = defaultdict(dict)

    def add(
        batch_id: int | None,
        kind: str,
        entity_id: int,
        label: str,
        status: str | None,
        href: str | None,
        role: str,
    ) -> None:
        if batch_id is None or batch_id not in sources:
            return
        entry = dependencies[batch_id].setdefault(
            (kind, entity_id),
            {
                "kind": kind,
                "id": entity_id,
                "label": label,
                "status": status,
                "href": href,
                "roles": [],
            },
        )
        if role not in entry["roles"]:
            entry["roles"].append(role)

    reviews = {review.id: review for review in db.query(PdpjReview).all()}
    snapshots = {snapshot.id: snapshot for snapshot in db.query(MasterSnapshot).all()}
    batch_id: int | None
    for review in reviews.values():
        for batch_id in {review.batch_id, *review.master_batch_ids}:
            add(
                batch_id,
                "pdpj",
                review.id,
                f"Pemeriksaan PDPJ #{review.id}",
                review.status,
                f"/pdpj?batch_id={review.batch_id}&review_id={review.id}",
                "Sumber PDPJ" if batch_id == review.batch_id else "Master acuan",
            )
    for snapshot in snapshots.values():
        for batch_id in (snapshot.master_batch_id, snapshot.pdpj_batch_id):
            add(
                batch_id,
                "snapshot",
                snapshot.id,
                f"Snapshot master #{snapshot.id}",
                "ready" if snapshot.ready else "preparing",
                None,
                "Data turunan tersimpan",
            )
    for prepared in db.query(MasterPreparation).all():
        for batch_id in {
            prepared.master_batch_id,
            *(source["id"] for source in prepared.sources),
        }:
            add(
                batch_id,
                "preparation",
                prepared.id,
                f"Persiapan master #{prepared.id}",
                prepared.processing.get("phase"),
                None,
                "Sumber persiapan master",
            )
    correction_reviews = {
        check.process_id: check.pdpj_review_id
        for check in db.query(CorrectionCheck).all()
    }
    processes = {
        process.id: process for process in db.query(ReconciliationProcess).all()
    }
    for process in processes.values():
        pinned = process.source_batches or {}
        used = {process.target_batch_id}
        for key in SOURCE_KEYS:
            value = pinned.get(key)
            used.update(value if isinstance(value, list) else [value])
        pinned_snapshot = (
            snapshots.get(process.master_snapshot_id)
            if process.master_snapshot_id is not None
            else None
        )
        if pinned_snapshot:
            used.update(
                (pinned_snapshot.master_batch_id, pinned_snapshot.pdpj_batch_id)
            )
        review_id = pinned.get("pdpj_review_id") or correction_reviews.get(process.id)
        pinned_review = reviews.get(review_id) if isinstance(review_id, int) else None
        if pinned_review:
            used.update((pinned_review.batch_id, *pinned_review.master_batch_ids))
        for batch_id in used:
            add(
                batch_id,
                "process",
                process.id,
                process.process_name,
                process.matching_status.value if process.matching_status else None,
                f"/result?process_id={process.id}",
                "Target pemeriksaan"
                if batch_id == process.target_batch_id
                else "Sumber/acuan proses",
            )

    # Lists use pinned metadata and existence checks. Exact row totals are read
    # only for the opened source, using the covering (batch_id, id) source index.
    # Avoid a global source-row join: old SQLite reference tables may not have
    # an index on their foreign-key column and millions of wide source rows.
    references: dict[int, list[dict[str, Any]]] = defaultdict(list)
    row_usage: set[int] = set()
    for current_id in sources:
        related_ids = select(SourceRecord.id).where(SourceRecord.batch_id == current_id)
        for table in Base.metadata.tables.values():
            for fk in table.foreign_keys:
                if (
                    fk.target_fullname == "upload_batches.id"
                    and table.name not in SAFE_CHILDREN
                ):
                    condition = fk.parent == current_id
                elif fk.target_fullname == "source_records.id":
                    condition = fk.parent.in_(related_ids)
                else:
                    continue
                if include_references:
                    referenced = (
                        db.scalar(
                            select(func.count()).select_from(table).where(condition)
                        )
                        or 0
                    )
                    if referenced:
                        row_usage.add(current_id)
                        references[current_id].append(
                            {
                                "label": REFERENCE_LABELS.get(
                                    table.name, "Referensi data tersimpan"
                                ),
                                "count": referenced,
                            }
                        )
                elif (
                    not dependencies[current_id]
                    and db.execute(select(fk.parent).where(condition).limit(1)).first()
                ):
                    row_usage.add(current_id)
                    break
            if not include_references and current_id in row_usage:
                break
        if not include_references:
            continue
        # Recover actual owners even for older rows without pinned JSON lists.
        owner_queries: list[tuple[str, Select[Any]]] = [
            (
                "snapshot",
                select(MasterSisaRecord.snapshot_id).where(
                    MasterSisaRecord.source_record_id.in_(related_ids)
                ),
            ),
            (
                "pdpj",
                select(PdpjRow.review_id).where(
                    PdpjRow.source_record_id.in_(related_ids)
                ),
            ),
            (
                "pdpj",
                select(PdpjRow.review_id)
                .select_from(PdpjRecommendation)
                .join(PdpjRow, PdpjRow.id == PdpjRecommendation.row_id)
                .where(PdpjRecommendation.source_record_id.in_(related_ids)),
            ),
            (
                "process",
                select(MatchCandidate.process_id).where(
                    MatchCandidate.target_record_id.in_(related_ids)
                ),
            ),
            (
                "process",
                select(MatchingRun.process_id)
                .select_from(CorrectionTarget)
                .join(MatchingRun, MatchingRun.id == CorrectionTarget.run_id)
                .where(CorrectionTarget.source_record_id.in_(related_ids)),
            ),
            (
                "process",
                select(CorrectionDecision.process_id).where(
                    CorrectionDecision.target_record_id.in_(related_ids)
                ),
            ),
        ]
        for owner_kind, query in owner_queries:
            for owner_id in db.scalars(query.distinct()):
                if owner_kind == "snapshot":
                    owning_snapshot = snapshots.get(owner_id)
                    if owning_snapshot:
                        add(
                            current_id,
                            "snapshot",
                            owner_id,
                            f"Snapshot master #{owner_id}",
                            "ready" if owning_snapshot.ready else "preparing",
                            None,
                            "Baris sumber snapshot",
                        )
                        for consumer in processes.values():
                            if consumer.master_snapshot_id == owner_id:
                                add(
                                    current_id,
                                    "process",
                                    consumer.id,
                                    consumer.process_name,
                                    consumer.matching_status.value
                                    if consumer.matching_status
                                    else None,
                                    f"/result?process_id={consumer.id}",
                                    "Sumber snapshot proses",
                                )
                elif owner_kind == "pdpj":
                    owning_review = reviews.get(owner_id)
                    if owning_review:
                        add(
                            current_id,
                            "pdpj",
                            owner_id,
                            f"Pemeriksaan PDPJ #{owner_id}",
                            owning_review.status,
                            f"/pdpj?batch_id={owning_review.batch_id}&review_id={owner_id}",
                            "Referensi baris pemeriksaan",
                        )
                else:
                    owning_process = processes.get(owner_id)
                    if owning_process:
                        add(
                            current_id,
                            "process",
                            owner_id,
                            owning_process.process_name,
                            owning_process.matching_status.value
                            if owning_process.matching_status
                            else None,
                            f"/result?process_id={owner_id}",
                            "Referensi baris hasil pemeriksaan",
                        )

    archives = {archive.id: archive for archive in db.query(UploadFileArchive).all()}
    links = db.query(UploadSheetImport).all()
    sessions = upload_sessions()
    result = []
    for batch in sources.values():
        uses = list(dependencies[batch.id].values())
        for use in uses:
            if use["kind"] == "process":
                owner = processes[use["id"]]
                use.update(
                    created_at=owner.created_at,
                    completed_at=owner.completed_at,
                    total_rows=owner.total_targets,
                    version=owner.current_generation,
                )
            elif use["kind"] == "pdpj":
                owner_review = reviews[use["id"]]
                use.update(
                    created_at=owner_review.created_at,
                    completed_at=owner_review.completed_at,
                    total_rows=(owner_review.publication or {}).get(
                        "row_count", (owner_review.processing or {}).get("total_rows")
                    ),
                    version=owner_review.revision,
                )
            elif use["kind"] == "snapshot":
                use["created_at"] = snapshots[use["id"]].created_at
        refs = references[batch.id]
        active_upload = any(
            owns_batch(snapshot, batch)
            and snapshot.get("status") in {"running", "paused", "cancelling"}
            for _, snapshot in sessions
        )
        reasons = []
        if batch.status == BatchStatus.PROCESSING or active_upload:
            reasons.append(
                "Impor sedang berjalan atau dijeda. Selesaikan atau batalkan proses unggahan terlebih dahulu."
            )
        if uses or refs or batch.id in row_usage:
            reasons.append(
                "Sumber masih digunakan pemeriksaan, proses, atau data turunan tersimpan."
            )
        link = next((link for link in links if link.batch_id == batch.id), None)
        archive = archives.get(link.file_id) if link else None
        result.append(
            {
                "id": batch.id,
                "revision": hashlib.sha256(
                    json.dumps(
                        [
                            batch.id,
                            batch.created_at,
                            batch.filename,
                            batch.source_sheet,
                            batch.period,
                            batch.status.value,
                            batch.total_rows,
                            batch.valid_rows,
                            batch.error_rows,
                            batch.column_mapping,
                        ],
                        default=str,
                        sort_keys=True,
                    ).encode()
                ).hexdigest(),
                "filename": batch.filename,
                "dataset_type": batch.dataset_type.value,
                "period": batch.period,
                "source_sheet": batch.source_sheet,
                "created_at": batch.created_at,
                "status": batch.status.value,
                "total_rows": batch.total_rows or 0,
                "valid_rows": batch.valid_rows or 0,
                "error_rows": batch.error_rows or 0,
                "can_delete": not reasons,
                "blocked_reasons": reasons,
                "process_count": sum(item["kind"] == "process" for item in uses),
                "pdpj_count": sum(item["kind"] == "pdpj" for item in uses),
                "derived_count": sum(
                    item["kind"] in {"snapshot", "preparation"} for item in uses
                ),
                "dependencies": uses,
                "references": refs,
                "archive": {
                    "id": archive.id,
                    "filename": archive.filename,
                    "size_bytes": archive.size_bytes,
                    "sheet_names": archive.sheet_names,
                    "other_batch_ids": [
                        item.batch_id
                        for item in links
                        if item.file_id == archive.id and item.batch_id != batch.id
                    ],
                }
                if archive
                else None,
                "column_mapping": batch.column_mapping or {},
                "headers": batch.source_headers or [],
            }
        )
    return result


@router.get("")
def list_sources(admin: AdminUser, db: DbSession) -> list[dict[str, Any]]:
    return inventory(db)


@router.get("/{batch_id}")
def source_detail(batch_id: int, admin: AdminUser, db: DbSession) -> dict[str, Any]:
    entries = inventory(db, [batch_id], include_references=True)
    if not entries:
        raise HTTPException(404, "Sumber tidak ditemukan")
    return entries[0]


class DeleteSources(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_ids: list[int] = Field(min_length=1, max_length=100)
    expected_revisions: dict[int, str]
    admin_password: str = Field(min_length=1, max_length=128)
    remove_empty_files: bool = False


@router.post("/delete")
def delete_sources(
    req: DeleteSources, request: Request, admin: AdminUser, db: DbSession
) -> dict[str, Any]:
    """Recheck all selected sources under locks; delete all or none."""
    verify_admin(db, request, admin, req.admin_password)
    ids = sorted(set(req.batch_ids))
    paths = []
    with ExitStack() as locks:
        try:
            # Take upload locks before DB locks to avoid deadlocks with import workers.
            selected = db.query(UploadBatch).filter(UploadBatch.id.in_(ids)).all()
            for token, snapshot in upload_sessions():
                if any(
                    owns_batch(snapshot, batch) for batch in selected
                ) and not locks.enter_context(upload_lock(token)):
                    raise HTTPException(
                        409,
                        "Sumber sedang diproses oleh unggahan. Tunggu atau batalkan unggahan terlebih dahulu.",
                    )
            lock_review_session(db)
            locked = (
                db.query(UploadBatch)
                .filter(UploadBatch.id.in_(ids))
                .order_by(UploadBatch.id)
                .with_for_update()
                .populate_existing()
                .all()
            )
            if len(locked) != len(ids):
                raise HTTPException(
                    409, "Daftar sumber berubah. Muat ulang sebelum menghapus."
                )
            entries = inventory(db, ids)
            if set(req.expected_revisions) != set(ids) or any(
                req.expected_revisions[item["id"]] != item["revision"]
                for item in entries
            ):
                raise HTTPException(
                    409,
                    "Sumber berubah sejak konfirmasi dibuka. Muat ulang dan periksa kembali pilihan Anda.",
                )
            blocked = [item for item in entries if not item["can_delete"]]
            if blocked:
                raise HTTPException(
                    409,
                    "Sumber masih digunakan atau sedang diproses: "
                    + ", ".join(f"#{item['id']}" for item in blocked)
                    + ". Tidak ada sumber yang dihapus.",
                )
            file_ids = [
                file_id
                for (file_id,) in db.query(UploadSheetImport.file_id)
                .filter(UploadSheetImport.batch_id.in_(ids))
                .distinct()
            ]
            for model in (
                CoordinateRepair,
                UploadSheetImport,
                CleanedMasterRecord,
                SourceRecord,
            ):
                db.query(model).filter(model.batch_id.in_(ids)).delete(
                    synchronize_session=False
                )
            db.query(UploadBatch).filter(UploadBatch.id.in_(ids)).delete(
                synchronize_session=False
            )
            db.query(MasterSummaryCache).delete(synchronize_session=False)
            removed_files = []
            if req.remove_empty_files:
                for file_id in file_ids:
                    archive = (
                        db.query(UploadFileArchive)
                        .filter_by(id=file_id)
                        .with_for_update()
                        .first()
                    )
                    if (
                        archive
                        and not db.query(UploadSheetImport)
                        .filter_by(file_id=file_id)
                        .first()
                    ):
                        paths.append(archive_path(archive.storage_key))
                        removed_files.append(file_id)
                        db.delete(archive)
            audit(
                db,
                request,
                "sources_deleted",
                actor_id=admin.id,
                batch_ids=ids,
                rows=sum(item["total_rows"] for item in entries),
                sources=[
                    {
                        key: item[key]
                        for key in (
                            "id",
                            "filename",
                            "dataset_type",
                            "source_sheet",
                            "period",
                            "total_rows",
                        )
                    }
                    for item in entries
                ],
                removed_file_ids=removed_files,
            )
            db.commit()
        except HTTPException:
            db.rollback()
            raise
        except SQLAlchemyError as exc:
            raise database_write_error(
                db,
                exc,
                "penghapusan sumber",
                busy_message="Sumber sedang dipakai proses lain. Muat ulang dan coba lagi.",
            ) from exc
    warnings = []
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            warnings.append(
                "Sumber telah dihapus dari aplikasi; satu berkas fisik belum dapat dibersihkan oleh server."
            )
    return {
        "deleted_ids": ids,
        "deleted_rows": sum(item["total_rows"] for item in entries),
        "deleted_file_ids": removed_files,
        "warnings": warnings,
    }
