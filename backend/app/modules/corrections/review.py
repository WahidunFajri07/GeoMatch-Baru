"""Preview, attest, lock, and explicitly reopen a completed correction review."""

import hashlib
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.correction import CorrectionTarget, utc_now
from app.models.correction_decision import CorrectionDecision
from app.models.matching import (
    MatchCandidate,
    MatchingRun,
    ProcessStatus,
    ReconciliationProcess,
    ReviewStatus,
)
from app.models.upload import UploadBatch
from app.modules.auth.security import AdminUser, CurrentActor, audit
from app.modules.corrections.review_state import begin_review, review_state, work_state
from app.modules.corrections.selection_state import current_choices
from app.modules.corrections.service import CorrectionKind, check_process
from app.modules.pdpj.service import lock_review_session

router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]


class ReviewControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: int = Field(ge=1)
    revision: int = Field(ge=0)


class FinalizeReview(ReviewControl):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    request_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    confirmed: Literal[True]
    accept_unselected: bool = False
    note: str = Field(default="", max_length=2000)

    @field_validator("note")
    @classmethod
    def trim_note(cls, value: str) -> str:
        return value.strip()


class ReopenReview(ReviewControl):
    note: str = Field(min_length=10, max_length=2000)

    @field_validator("note")
    @classmethod
    def trim_note(cls, value: str) -> str:
        if len(value.strip()) < 10:
            raise ValueError("Jelaskan alasan pembukaan kembali minimal 10 karakter")
        return value.strip()


def review_scope(
    db: Session,
    kind: CorrectionKind,
    process_id: int,
    generation: int | None = None,
    *,
    locked: bool = False,
) -> tuple[ReconciliationProcess, MatchingRun, MatchingRun]:
    if locked:
        lock_review_session(db)
    check_process(db, kind, process_id)
    processes = db.query(ReconciliationProcess).filter_by(id=process_id)
    runs = db.query(MatchingRun).filter_by(process_id=process_id)
    if locked:
        processes = processes.with_for_update().populate_existing()
        runs = runs.with_for_update().populate_existing()
    process = processes.one()
    latest = runs.order_by(MatchingRun.generation.desc()).first()
    if latest is None:
        raise HTTPException(404, "Pemeriksaan belum memiliki versi hasil")
    selected = (
        latest
        if generation is None or generation == latest.generation
        else runs.filter_by(generation=generation).first()
    )
    if selected is None:
        raise HTTPException(404, "Versi peninjauan tidak ditemukan")
    return process, selected, latest


def info(
    db: Session, process: ReconciliationProcess, run: MatchingRun, latest: MatchingRun
) -> dict[str, Any]:
    state = review_state(db, process, run)
    saved = run.review or {}
    current = (
        run.id == latest.id
        and run.generation == process.current_generation
        and run.status == ProcessStatus.COMPLETED
    )
    return {
        "process_id": process.id,
        "run_id": run.id,
        "generation": run.generation,
        "revision": saved.get("revision", 0),
        "state": state.value,
        "work_status": work_state(run.status, run.processing, state),
        "historical": run.id != latest.id,
        "can_start": current and state == ReviewStatus.NOT_STARTED,
        "can_finalize": current and state == ReviewStatus.IN_PROGRESS,
        "can_reopen": current and state == ReviewStatus.FINALIZED,
        "started_at": saved.get("started_at"),
        "started_by": saved.get("started_by"),
        "finalized_at": saved.get("finalized_at"),
        "finalized_by": saved.get("finalized_by"),
        "note": saved.get("note", ""),
        "snapshot": saved.get("snapshot"),
        "reopened_at": saved.get("reopened_at"),
        "reopened_by": saved.get("reopened_by"),
        "reopen_reason": saved.get("reopen_reason"),
        "history": saved.get("history", []),
    }


def require_current(
    process: ReconciliationProcess, run: MatchingRun, latest: MatchingRun, revision: int
) -> None:
    if (
        run.id != latest.id
        or run.status != ProcessStatus.COMPLETED
        or process.current_generation != run.generation
    ):
        raise HTTPException(
            409,
            "Peninjauan memerlukan versi terbaru yang sudah selesai. Selesaikan pemeriksaan aktif terlebih dahulu.",
        )
    if (run.review or {}).get("revision", 0) != revision:
        raise HTTPException(
            409, "Status peninjauan berubah. Muat ulang ringkasan sebelum melanjutkan."
        )


def preview(
    db: Session, process: ReconciliationProcess, run: MatchingRun, latest: MatchingRun
) -> dict[str, Any]:
    state = info(db, process, run, latest)
    statuses = {
        status: count
        for status, count in db.query(
            CorrectionTarget.search_status, func.count(CorrectionTarget.id)
        )
        .filter_by(run_id=run.id)
        .group_by(CorrectionTarget.search_status)
        .all()
    }
    choices = (
        current_choices(db, process.id, run.generation)
        .with_entities(
            CorrectionDecision.target_record_id.label("target"),
            CorrectionDecision.candidate_id.label("candidate"),
        )
        .subquery()
    )
    active = (
        db.query(
            func.count(),
            func.count(func.distinct(MatchCandidate.candidate_idpel)),
            func.sum(
                case(
                    (
                        or_(
                            CorrectionTarget.id.is_(None),
                            CorrectionTarget.search_status != "matched",
                            MatchCandidate.target_record_id != choices.c.target,
                            MatchCandidate.distance_meters.is_(None),
                            MatchCandidate.distance_meters < 0,
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            func.sum(
                case((MatchCandidate.distance_meters > run.radius_meters, 1), else_=0)
            ),
        )
        .select_from(choices)
        .join(MatchCandidate, MatchCandidate.id == choices.c.candidate)
        .outerjoin(
            CorrectionTarget,
            (CorrectionTarget.run_id == run.id)
            & (CorrectionTarget.source_record_id == choices.c.target),
        )
        .one()
    )
    selected, unique, invalid, outside = (int(value or 0) for value in active)
    cancelled = (
        db.query(func.count())
        .select_from(choices)
        .filter(choices.c.candidate.is_(None))
        .scalar()
        or 0
    )
    batch = db.get(UploadBatch, process.target_batch_id)
    total = batch.total_rows if batch else run.total_targets
    version = (
        db.query(func.max(CorrectionDecision.id))
        .filter_by(process_id=process.id)
        .scalar()
        or 0
    )
    counts = {
        "total": total,
        "saved": sum(statuses.values()),
        "selected": selected,
        "unselected": max(0, total - selected),
        "cancelled": cancelled,
        "with_candidates": statuses.get("matched", 0),
        "without_candidates": statuses.get("no_candidates", 0),
        "pdpj_conflicts": statuses.get("pdpj_conflict", 0),
        "invalid_data": statuses.get("invalid_data", 0),
        "incomplete_coordinates": statuses.get("incomplete_coordinates", 0),
        "duplicate_choices": selected - unique,
        "invalid_choices": invalid,
        "outside_radius": outside,
    }
    blockers = []
    if not state["can_finalize"]:
        blockers.append(
            "Mulai peninjauan pada versi terbaru yang sudah selesai terlebih dahulu."
        )
    if counts["saved"] != total:
        blockers.append("Masih ada baris yang belum selesai diperiksa.")
    if selected != unique:
        blockers.append("Masih ada IDPEL yang dipilih untuk lebih dari satu target.")
    if invalid:
        blockers.append(
            "Ada pilihan yang tidak sesuai dengan hasil pemeriksaan terbaru. Tinjau atau batalkan melalui peta."
        )
    fingerprint = hashlib.sha256(
        json.dumps(
            [
                process.id,
                run.id,
                latest.id,
                state["state"],
                state["revision"],
                version,
                counts,
            ],
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return {
        **state,
        "radius_meters": run.radius_meters,
        "counts": counts,
        "decision_version": version,
        "fingerprint": fingerprint,
        "blockers": blockers,
        "can_finalize": not blockers,
    }


@router.get("/{kind}/checks/{process_id}/review")
def get_review(
    kind: CorrectionKind,
    process_id: int,
    db: DbSession,
    generation: int | None = Query(None, ge=1),
) -> dict[str, Any]:
    return info(db, *review_scope(db, kind, process_id, generation))


@router.get("/{kind}/checks/{process_id}/review/preview")
def preview_review(
    kind: CorrectionKind, process_id: int, db: DbSession, generation: int = Query(ge=1)
) -> dict[str, Any]:
    return preview(db, *review_scope(db, kind, process_id, generation))


@router.post("/{kind}/checks/{process_id}/review/start")
def start_review(
    kind: CorrectionKind,
    process_id: int,
    req: ReviewControl,
    db: DbSession,
    actor: CurrentActor,
) -> dict[str, Any]:
    process, run, latest = review_scope(
        db, kind, process_id, req.generation, locked=True
    )
    require_current(process, run, latest, req.revision)
    begin_review(db, process, run, actor)
    db.commit()
    return info(db, process, run, latest)


@router.post("/{kind}/checks/{process_id}/review/finalize")
def finalize_review(
    kind: CorrectionKind,
    process_id: int,
    req: FinalizeReview,
    db: DbSession,
    actor: CurrentActor,
    request: Request,
) -> dict[str, Any]:
    process, run, latest = review_scope(
        db, kind, process_id, req.generation, locked=True
    )
    saved = run.review or {}
    if (
        saved.get("request_key") == req.request_key
        and saved.get("fingerprint") != req.fingerprint
    ):
        raise HTTPException(
            409, "Kunci finalisasi sudah dipakai untuk ringkasan yang berbeda."
        )
    if (
        saved.get("state") == "finalized"
        and saved.get("request_key") == req.request_key
        and saved.get("fingerprint") == req.fingerprint
    ):
        if (
            saved.get("note") != req.note
            or saved.get("accept_unselected") != req.accept_unselected
        ):
            raise HTTPException(
                409, "Kunci finalisasi sudah dipakai untuk konfirmasi yang berbeda."
            )
        return info(db, process, run, latest)
    require_current(process, run, latest, req.revision)
    plan = preview(db, process, run, latest)
    if req.fingerprint != plan["fingerprint"] or not plan["can_finalize"]:
        raise HTTPException(
            409, "Ringkasan atau pilihan berubah. Periksa pratinjau peninjauan kembali."
        )
    remaining = plan["counts"]["unselected"]
    if (remaining and not req.accept_unselected) or (
        (remaining or plan["counts"]["outside_radius"]) and len(req.note) < 10
    ):
        raise HTTPException(
            422,
            "Akui baris tanpa pilihan dan isi catatan minimal 10 karakter untuk pengecualian atau pilihan di luar radius.",
        )
    now = utc_now().isoformat()
    run.review = {
        **saved,
        "state": "finalized",
        "revision": saved.get("revision", 0) + 1,
        "finalized_at": now,
        "finalized_by": actor,
        "note": req.note,
        "snapshot": plan["counts"],
        "decision_version": plan["decision_version"],
        "request_key": req.request_key,
        "fingerprint": req.fingerprint,
        "confirmed": True,
        "accept_unselected": req.accept_unselected,
        "history": [
            *saved.get("history", []),
            {
                "action": "finalized",
                "actor": actor,
                "at": now,
                "note": req.note,
                "counts": plan["counts"],
            },
        ],
    }
    process.review_status = ReviewStatus.FINALIZED
    principal = getattr(request.state, "principal", None)
    audit(
        db,
        request,
        "correction_review_finalized",
        actor_id=principal.id if principal else None,
        process_id=process.id,
        run_id=run.id,
        generation=run.generation,
        actor=actor,
        note=req.note,
        counts=plan["counts"],
    )
    db.commit()
    return info(db, process, run, latest)


@router.post("/{kind}/checks/{process_id}/review/reopen")
def reopen_review(
    kind: CorrectionKind,
    process_id: int,
    req: ReopenReview,
    db: DbSession,
    admin: AdminUser,
    request: Request,
) -> dict[str, Any]:
    process, run, latest = review_scope(
        db, kind, process_id, req.generation, locked=True
    )
    require_current(process, run, latest, req.revision)
    if review_state(db, process, run) != ReviewStatus.FINALIZED:
        raise HTTPException(409, "Peninjauan belum diselesaikan.")
    saved = run.review or {}
    now = utc_now().isoformat()
    run.review = {
        **saved,
        "state": "in_progress",
        "revision": saved.get("revision", 0) + 1,
        "reopened_at": now,
        "reopened_by": admin.username,
        "reopen_reason": req.note,
        "history": [
            *saved.get("history", []),
            {
                "action": "reopened",
                "actor": admin.username,
                "at": now,
                "note": req.note,
            },
        ],
    }
    process.review_status = ReviewStatus.IN_PROGRESS
    principal = getattr(request.state, "principal", None)
    audit(
        db,
        request,
        "correction_review_reopened",
        actor_id=principal.id if principal else None,
        process_id=process.id,
        run_id=run.id,
        generation=run.generation,
        actor=admin.username,
        note=req.note,
        previous_snapshot=saved.get("snapshot"),
    )
    db.commit()
    return info(db, process, run, latest)
