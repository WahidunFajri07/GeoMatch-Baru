"""Delete only resources belonging to the cancelled upload, preserving reused files."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import Base
from app.models.coordinate_repair import CoordinateRepair
from app.models.master_summary import MasterSummaryCache
from app.models.matching import ReconciliationProcess
from app.models.pdpj import PdpjReview
from app.models.upload import SourceRecord, UploadBatch
from app.models.upload_file import UploadFileArchive, UploadSheetImport
from app.modules.pdpj.service import lock_review_session

from .progress import UploadProgress


def ensure_unused(db: Session, batch_id: int) -> None:
    """Reject a late cancellation if another process has already pinned this data."""
    safe_children = {"source_records", "coordinate_repairs", "upload_sheet_imports"}
    for table in Base.metadata.tables.values():
        for key in table.foreign_keys:
            if (
                key.target_fullname == "upload_batches.id"
                and table.name not in safe_children
                and db.execute(
                    select(key.parent).where(key.parent == batch_id).limit(1)
                ).first()
            ):
                raise HTTPException(
                    409,
                    "Data sudah digunakan pemeriksaan lain dan tidak dapat dibatalkan",
                )
    for review in db.query(PdpjReview).all():
        if batch_id in review.master_batch_ids:
            raise HTTPException(409, "Data sudah digunakan pemeriksaan PDPJ")
    for (sources,) in db.query(ReconciliationProcess.source_batches).all():
        if sources and any(
            batch_id in value if isinstance(value, list) else batch_id == value
            for value in sources.values()
        ):
            raise HTTPException(409, "Data sudah digunakan proses rekonsiliasi")


def discard_upload(db: Session, progress: UploadProgress) -> None:
    """Rollback uncommitted writes and remove any previously committed pause chunks."""
    from .archive import archive_path

    db.rollback()
    paths = set()
    owned = progress.snapshot.get("archive")
    if progress.snapshot.get("temporary_key") and (
        not owned or owned["key"] != progress.snapshot["temporary_key"]
    ):
        paths.add(archive_path(progress.snapshot["temporary_key"]))
    try:
        lock_review_session(db)
        batches = []
        for item in progress.snapshot.get("batches", []):
            batch = (
                db.query(UploadBatch).filter_by(id=item["id"]).with_for_update().first()
            )
            if (
                batch is not None
                and (batch.created_at.isoformat() if batch.created_at else None)
                == item["created_at"]
            ):
                ensure_unused(db, batch.id)
                batches.append(batch)
        for batch in batches:
            db.query(CoordinateRepair).filter_by(batch_id=batch.id).delete()
            db.query(UploadSheetImport).filter_by(batch_id=batch.id).delete()
            db.query(SourceRecord).filter_by(batch_id=batch.id).delete()
            db.delete(batch)
        if batches:
            db.query(MasterSummaryCache).delete()
        if owned:
            archive = (
                db.query(UploadFileArchive)
                .filter_by(id=owned["id"], storage_key=owned["key"])
                .with_for_update()
                .first()
            )
            if (
                archive
                and not db.query(UploadSheetImport)
                .filter_by(file_id=archive.id)
                .first()
            ):
                paths.add(archive_path(archive.storage_key))
                db.delete(archive)
            elif archive is None:
                paths.add(archive_path(owned["key"]))
        db.commit()
        for path in paths:
            path.unlink(missing_ok=True)
    except HTTPException:
        db.rollback()
        raise
    except (OSError, SQLAlchemyError) as exc:
        db.rollback()
        raise HTTPException(
            503, "Penghapusan unggahan belum selesai. Coba batalkan kembali."
        ) from exc
    progress.finish("cancelled")
