"""Display a saved correction master and its coordinate provenance."""

from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, func
from sqlalchemy.orm import Session, aliased, load_only

from app.models.correction import CorrectionCheck
from app.models.master_sisa import MasterPreparation, MasterSnapshot
from app.models.master_summary import MasterSummaryCache
from app.models.matching import ReconciliationProcess
from app.models.upload import BatchStatus, DatasetType, SourceRecord, UploadBatch
from app.modules.master.summary import signature, stored_counts
from app.modules.upload.pagination import load_original_cells, source_page_ids


def correction_master(
    db: Session, batch_id: int | None = None
) -> tuple[UploadBatch, MasterSnapshot] | None:
    query = (
        db.query(UploadBatch, MasterSnapshot)
        .join(MasterSnapshot, MasterSnapshot.master_batch_id == UploadBatch.id)
        .join(
            ReconciliationProcess,
            ReconciliationProcess.master_snapshot_id == MasterSnapshot.id,
        )
        .join(CorrectionCheck, CorrectionCheck.process_id == ReconciliationProcess.id)
        .filter(
            UploadBatch.dataset_type == DatasetType.MASTER,
            UploadBatch.status == BatchStatus.COMPLETED,
            MasterSnapshot.ready.is_(True),
        )
    )
    if batch_id is not None:
        query = query.filter(UploadBatch.id == batch_id)
    result = query.order_by(MasterSnapshot.id.desc()).first()
    if result is None:
        if batch_id is not None:
            raise HTTPException(404, "Master pelanggan tidak ditemukan")
        return None
    return result[0], result[1]


def customer_page(
    db: Session, batch: UploadBatch, skip: int, limit: int
) -> dict[str, Any]:
    query = db.query(SourceRecord).filter(SourceRecord.batch_id == batch.id)
    total, identities = source_page_ids(
        db,
        query,
        [batch.id],
        skip,
        limit,
        unfiltered=True,
        known_totals={batch.id: batch.total_rows},
    )
    records = (
        query.filter(SourceRecord.id.in_(identities))
        .options(
            load_only(
                SourceRecord.id,
                SourceRecord.idpel,
                SourceRecord.normalized_data,
                SourceRecord.is_valid,
            )
        )
        .order_by(SourceRecord.id)
        .all()
        if identities
        else []
    )
    load_original_cells(
        db,
        [
            record.id
            for record in records
            if not record.normalized_data
            or "source_batch_id" not in record.normalized_data
        ],
    )
    fields = [
        record.normalized_data
        if record.normalized_data and "source_batch_id" in record.normalized_data
        else record.data or {}
        for record in records
    ]
    source_ids = {row.get("source_batch_id") for row in fields} - {None}
    sources = {
        source.id: source
        for source in db.query(UploadBatch).filter(UploadBatch.id.in_(source_ids))
    }
    items = []
    for record, row in zip(records, fields):
        source = sources.get(row.get("source_batch_id"))
        items.append(
            {
                "id": record.id,
                "idpel": record.idpel,
                "name": row.get("nama"),
                "service": row.get("jenis_pel"),
                "latitude": row.get("lat"),
                "longitude": row.get("lon"),
                "filename": source.filename if source else None,
                "source_sheet": source.source_sheet if source else None,
                "period": row.get("tglbaca") or (source.period if source else None),
                "is_valid": record.is_valid,
            }
        )
    return {"batch_id": batch.id, "total": total, "items": items}


def customer_summary(
    db: Session, batch: UploadBatch, snapshot: MasterSnapshot
) -> dict[str, Any]:
    key = signature(
        DatasetType.MASTER,
        [
            {
                "view": "customer_coordinates",
                "batch": batch.id,
                "created": batch.created_at.isoformat() if batch.created_at else None,
                "snapshot": snapshot.id,
            }
        ],
    )
    cached = db.get(MasterSummaryCache, key)
    if cached is not None:
        return cached.counts

    original = aliased(SourceRecord)
    fields = SourceRecord.normalized_data
    dataset = func.lower(
        func.coalesce(
            fields["source_dataset_type"].as_string(),
            SourceRecord.data["source_dataset_type"].as_string(),
        )
    )
    original_id = func.coalesce(
        fields["source_record_id"].as_integer(),
        SourceRecord.data["source_record_id"].as_integer(),
    )
    valid = SourceRecord.is_valid.is_(True)
    complete = and_(
        fields["lat"].as_float().is_not(None), fields["lon"].as_float().is_not(None)
    )
    base = dataset.in_([DatasetType.PRABAYAR.value, DatasetType.PASCABAYAR.value])
    original_complete = and_(
        original.normalized_data["lat"].as_float().is_not(None),
        original.normalized_data["lon"].as_float().is_not(None),
    )
    # A complete pair from a PR/PC identity with an incomplete original pair
    # was supplied by DIL during master preparation.
    from_pr_pc = and_(base, original_complete)
    from_dil = (dataset == DatasetType.DIL.value) | and_(
        base, original.id.is_not(None), ~original_complete
    )
    pr_pc, dil, incomplete = (
        db.query(
            func.count().filter(valid, complete, from_pr_pc),
            func.count().filter(valid, complete, from_dil),
            func.count().filter(valid, ~complete),
        )
        .select_from(SourceRecord)
        .outerjoin(original, and_(base, complete, original.id == original_id))
        .filter(SourceRecord.batch_id == batch.id)
        .one()
    )
    prepared = (
        db.query(MasterPreparation.processing)
        .filter_by(snapshot_id=snapshot.id)
        .first()
    )
    counts = {
        "coordinates_pr_pc": pr_pc,
        "coordinates_dil": dil,
        "incomplete_coordinates": incomplete,
        "invalid_rows": prepared[0].get("skipped_rows", 0)
        if prepared is not None
        else batch.error_rows or 0,
    }
    stored_counts(db, key, counts)
    db.commit()
    return counts
