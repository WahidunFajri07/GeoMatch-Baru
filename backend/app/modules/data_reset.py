"""Reviewed, session-bound, one-time full reset of business data only."""

import hashlib
import json
import secrets
from contextlib import ExitStack
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.data_maintenance import data_revision, exclusive_reset
from app.database import Base
from app.models.auth import AuthAudit, AuthSession, utcnow
from app.models.matching import MatchingRun, ProcessStatus, ReconciliationProcess
from app.models.pdpj import PdpjReview
from app.models.upload import UploadBatch
from app.models.upload_file import UploadFileArchive
from app.models.user import User, UserRole
from app.modules.auth.router import verify_admin
from app.modules.auth.security import AdminUser, DbSession, audit, digest, throttle
from app.modules.pdpj.service import lock_review_session
from app.modules.source_management import upload_sessions
from app.modules.upload.archive import archive_path
from app.modules.upload.progress import (
    UploadProgress,
    cancel_path,
    pause_path,
    upload_lock,
)
from app.modules.upload.storage import database_write_error
from app.processing_activity import activity_lock, request_activity

router = APIRouter(prefix="/admin/sources/reset", tags=["Source Administration"])
RESET_PHRASE = "RESET SEMUA DATA"
BUSINESS_TABLES = [
    "coordinate_repairs",
    "master_summary_caches",
    "upload_sheet_imports",
    "correction_decisions",
    "correction_candidate_evidence",
    "correction_targets",
    "correction_attempts",
    "correction_checks",
    "correction_master_observations",
    "correction_observation_catalogs",
    "master_preparation_excluded",
    "master_preparation_identities",
    "master_preparations",
    "pdpj_changes",
    "pdpj_recommendations",
    "pdpj_rows",
    "pdpj_reviews",
    "match_candidates",
    "matching_runs",
    "reconciliation_processes",
    "master_sisa_records",
    "master_snapshots",
    "cleaned_master_records",
    "source_records",
    "upload_batches",
    "upload_file_archives",
]
COUNT_LABELS = {
    "upload_batches": "Sumber Master, PDPJ, dan Koreksi",
    "source_records": "Baris sumber asli",
    "reconciliation_processes": "Proses rekonsiliasi dan koreksi",
    "matching_runs": "Versi hasil pemeriksaan",
    "pdpj_reviews": "Pemeriksaan dan publikasi PDPJ",
    "pdpj_rows": "Baris hasil pemeriksaan PDPJ",
    "match_candidates": "Kandidat rekonsiliasi",
    "correction_decisions": "Riwayat keputusan koreksi",
    "master_snapshots": "Snapshot master",
    "upload_file_archives": "Berkas asli unggahan",
}


def reset_preview(db: Session) -> dict[str, Any]:
    counts = {
        name: db.scalar(select(func.count()).select_from(Base.metadata.tables[name]))
        or 0
        for name in BUSINESS_TABLES
    }
    batches = db.query(UploadBatch).order_by(UploadBatch.id).all()
    reviews = db.query(PdpjReview).order_by(PdpjReview.id).all()
    runs = db.query(MatchingRun).order_by(MatchingRun.id).all()
    processes = db.query(ReconciliationProcess).order_by(ReconciliationProcess.id).all()
    archives = db.query(UploadFileArchive).order_by(UploadFileArchive.id).all()
    sources = [
        {
            "id": item.id,
            "filename": item.filename,
            "dataset_type": item.dataset_type.value,
            "source_sheet": item.source_sheet,
            "period": item.period,
            "total_rows": item.total_rows or 0,
        }
        for item in batches
    ]
    blockers = []
    if not any(counts.values()):
        blockers.append("Belum ada data kerja yang perlu direset.")
    for review in reviews:
        if request_activity(db, "pdpj", review.id)["active"]:
            blockers.append(f"Pemeriksaan PDPJ #{review.id} masih aktif di server.")
    for run in runs:
        if request_activity(db, "correction", run.id)["active"]:
            blockers.append(
                f"Pemeriksaan koreksi versi #{run.id} masih aktif di server."
            )
        elif (
            run.status in {ProcessStatus.QUEUED, ProcessStatus.RUNNING}
            and not run.processing
        ):
            blockers.append(
                f"Proses latar belakang versi #{run.id} masih berjalan atau mengantre."
            )
    for _, snapshot in upload_sessions():
        if snapshot.get("status") in {"running", "paused", "cancelling"} and (
            snapshot.get("archive")
            or snapshot.get("batches")
            or snapshot.get("phase") not in {"waiting", "reset"}
        ):
            blockers.append(
                "Masih ada unggahan berjalan, dijeda, atau belum selesai dibatalkan."
            )
    state = {
        "data_revision": data_revision(),
        "counts": counts,
        "batches": [
            [
                item.id,
                item.created_at,
                item.status.value,
                item.total_rows,
                item.valid_rows,
                item.error_rows,
                item.column_mapping,
                item.period,
                item.source_sheet,
            ]
            for item in batches
        ],
        "reviews": [
            [item.id, item.revision, item.status, item.processing, item.publication]
            for item in reviews
        ],
        "runs": [
            [item.id, item.status.value, item.processing, item.completed_at]
            for item in runs
        ],
        "processes": [
            [
                item.id,
                item.current_generation,
                str(item.matching_status),
                str(item.review_status),
                item.source_batches,
            ]
            for item in processes
        ],
        "archives": [[item.id, item.sha256, item.size_bytes] for item in archives],
    }
    fingerprint = hashlib.sha256(
        json.dumps(state, default=str, sort_keys=True).encode()
    ).hexdigest()
    return {
        "fingerprint": fingerprint,
        "generated_at": utcnow(),
        "can_reset": not blockers,
        "blocked_reasons": list(dict.fromkeys(blockers)),
        "sources": sources,
        "impact": [
            {"key": name, "label": label, "count": counts[name]}
            for name, label in COUNT_LABELS.items()
        ],
        "table_counts": counts,
        "file_bytes": sum(item.size_bytes for item in archives),
        "user_count": db.query(User).count(),
        "audit_count": db.query(AuthAudit).count(),
        "preserved": [
            "Akun pengguna, peran, dan password",
            "Riwayat audit administrator dan keamanan",
            "Pengaturan aplikasi dan skema database",
        ],
    }


@router.get("/preview")
def preview_reset(admin: AdminUser, db: DbSession) -> dict[str, Any]:
    return reset_preview(db)


class VerifyReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: str = Field(min_length=64, max_length=64)
    admin_password: str = Field(min_length=1, max_length=128)
    confirmation: Literal["RESET SEMUA DATA"]
    reviewed_sources: Literal[True]
    reviewed_history: Literal[True]
    understands_permanent: Literal[True]


@router.post("/verify")
def verify_reset(
    req: VerifyReset, request: Request, admin: AdminUser, db: DbSession
) -> dict[str, Any]:
    verify_admin(db, request, admin, req.admin_password)
    preview = reset_preview(db)
    if not preview["can_reset"] or preview["fingerprint"] != req.fingerprint:
        db.rollback()
        raise HTTPException(
            409,
            "Data berubah atau masih ada proses aktif. Kembali ke tahap tinjauan dan periksa dampak terbaru.",
        )
    code = secrets.token_hex(4).upper()
    expires_at = utcnow() + timedelta(minutes=5)
    audit(
        db,
        request,
        "data_reset_authorized",
        actor_id=admin.id,
        fingerprint=req.fingerprint,
        session=admin.session_hash,
        code_hash=digest(code),
        expires_at=expires_at.isoformat(),
        consumed=False,
    )
    db.flush()
    authorization = (
        db.query(AuthAudit)
        .filter_by(actor_id=admin.id, action="data_reset_authorized")
        .order_by(AuthAudit.id.desc())
        .first()
    )
    assert authorization is not None
    verification_id = authorization.id
    db.commit()
    return {
        "verification_id": verification_id,
        "code": code,
        "expires_at": expires_at,
        "fingerprint": req.fingerprint,
    }


class ExecuteReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verification_id: int = Field(gt=0)
    code: str = Field(min_length=8, max_length=8)
    confirmed: Literal[True]


@router.post("/execute")
def execute_reset(
    req: ExecuteReset, request: Request, admin: AdminUser, db: DbSession
) -> dict[str, Any]:
    warnings = []
    with exclusive_reset(), ExitStack() as locks:
        try:
            throttle(db, request, "data-reset:" + admin.id)
            account = (
                db.query(User)
                .filter_by(id=admin.id)
                .with_for_update()
                .populate_existing()
                .first()
            )
            session = (
                db.query(AuthSession)
                .filter_by(token_hash=admin.session_hash)
                .populate_existing()
                .first()
            )
            if (
                not account
                or not account.is_active
                or account.role != UserRole.ADMIN
                or session is None
            ):
                raise HTTPException(
                    401, "Sesi admin sudah tidak berlaku. Silakan login kembali."
                )
            # Block non-HTTP upload workers and chunk activity as well.
            sessions = upload_sessions()
            for token, _ in sessions:
                if not locks.enter_context(upload_lock(token)):
                    raise HTTPException(
                        409,
                        "Unggahan masih aktif. Tunggu atau batalkan unggahan sebelum reset.",
                    )
            for scope, identities in (
                ("pdpj", [item.id for item in db.query(PdpjReview.id)]),
                ("correction", [item.id for item in db.query(MatchingRun.id)]),
            ):
                for identity in identities:
                    for suffix in ("", ":pause"):
                        if locks.enter_context(
                            activity_lock(db, scope + suffix, identity, "resetting")
                        )["active"]:
                            raise HTTPException(
                                409,
                                "Pemeriksaan masih aktif di server. Tunggu hingga berhenti sebelum reset.",
                            )
            lock_review_session(db)
            postgres_tables = None
            if db.get_bind().dialect.name == "postgresql":
                preparer = db.get_bind().dialect.identifier_preparer
                postgres_tables = ", ".join(
                    preparer.quote(name) for name in BUSINESS_TABLES
                )
                db.execute(
                    text(
                        f"LOCK TABLE {postgres_tables} IN ACCESS EXCLUSIVE MODE NOWAIT"
                    )
                )
            authorization: Any = (
                db.query(AuthAudit)
                .filter_by(
                    id=req.verification_id,
                    actor_id=admin.id,
                    action="data_reset_authorized",
                )
                .with_for_update()
                .populate_existing()
                .first()
            )
            details: dict[str, Any] = authorization.details if authorization else {}
            if (
                not authorization
                or details.get("session") != admin.session_hash
                or details.get("consumed")
                or str(details.get("expires_at", "")) <= utcnow().isoformat()
            ):
                raise HTTPException(
                    409,
                    "Verifikasi reset sudah kedaluwarsa, telah dipakai, atau tidak sesuai sesi. Ulangi peninjauan.",
                )
            if not secrets.compare_digest(
                details.get("code_hash", ""), digest(req.code)
            ):
                db.commit()
                raise HTTPException(403, "Kode konfirmasi reset tidak sesuai.")
            preview = reset_preview(db)
            # The activity locks above are held by this reset; only pre-existing
            # upload/background blockers matter after admission is exclusive.
            blockers = [
                reason
                for reason in preview["blocked_reasons"]
                if "unggahan" in reason.lower() or "latar belakang" in reason.lower()
            ]
            if blockers or preview["fingerprint"] != details.get("fingerprint"):
                raise HTTPException(
                    409,
                    "Data berubah atau masih ada proses aktif. Ulangi tahap tinjauan; tidak ada data yang dihapus.",
                )
            paths = [
                archive_path(item.storage_key)
                for item in db.query(UploadFileArchive).all()
            ]
            if postgres_tables is not None:
                # Truncate the full dependency set together without expanding the reset scope.
                db.execute(
                    text(f"TRUNCATE TABLE {postgres_tables} CONTINUE IDENTITY RESTRICT")
                )
            else:
                for name in BUSINESS_TABLES:
                    db.execute(Base.metadata.tables[name].delete())
            authorization.details = {
                **details,
                "consumed": True,
                "consumed_at": utcnow().isoformat(),
            }
            audit(
                db,
                request,
                "data_reset_completed",
                actor_id=admin.id,
                verification_id=req.verification_id,
                fingerprint=preview["fingerprint"],
                counts=preview["table_counts"],
                source_count=len(preview["sources"]),
            )
            db.commit()
        except HTTPException:
            db.rollback()
            raise
        except SQLAlchemyError as exc:
            raise database_write_error(
                db,
                exc,
                "reset seluruh data",
                busy_message="Database masih digunakan. Reset dibatalkan tanpa menghapus sebagian data; coba lagi setelah proses selesai.",
            ) from exc
        from app.modules.corrections.pdpj_index import clear_pdpj_indexes

        clear_pdpj_indexes()
        for token, _ in sessions:
            try:
                cancel_path(token).touch(exist_ok=True)
                pause_path(token).unlink(missing_ok=True)
                progress = UploadProgress(token)
                progress.snapshot.update(batches=[], archive=None, phase="reset")
                progress.finish("cancelled")
            except (OSError, HTTPException):
                warnings.append(
                    "Data telah direset; satu status unggahan lama belum dapat dibersihkan."
                )
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                warnings.append(
                    "Data aplikasi telah direset; satu berkas fisik belum dapat dibersihkan oleh server."
                )
    return {
        "message": "Seluruh data sumber, pemeriksaan, dan hasil berhasil direset.",
        "deleted_counts": preview["table_counts"],
        "preserved": preview["preserved"],
        "warnings": warnings,
    }
