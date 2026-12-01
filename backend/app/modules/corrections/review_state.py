"""Separate completed searches from deliberate, versioned review decisions."""

from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.correction import utc_now
from app.models.correction_decision import CorrectionDecision
from app.models.matching import (
    MatchingRun,
    ProcessStatus,
    ReconciliationProcess,
    ReviewStatus,
)
from app.modules.auth.security import audit


def review_state(
    db: Session, process: ReconciliationProcess, run: MatchingRun
) -> ReviewStatus:
    saved = run.review or {}
    if (
        run.generation == process.current_generation
        and process.review_status == ReviewStatus.FINALIZED
    ):
        return ReviewStatus.FINALIZED
    if saved.get("state") in {
        ReviewStatus.IN_PROGRESS.value,
        ReviewStatus.FINALIZED.value,
    }:
        return ReviewStatus(saved["state"])
    # Old searches set IN_PROGRESS on completion, even with no review activity.
    # An indexed existence check reconciles that label without changing history.
    decision = (
        db.query(CorrectionDecision.id)
        .filter(
            CorrectionDecision.process_id == process.id,
            CorrectionDecision.generation <= run.generation,
        )
        .first()
    )
    return ReviewStatus.IN_PROGRESS if decision else ReviewStatus.NOT_STARTED


def work_state(
    status: ProcessStatus, processing: dict[str, Any] | None, review: ReviewStatus
) -> str:
    if status == ProcessStatus.COMPLETED:
        return (
            "finalized"
            if review == ReviewStatus.FINALIZED
            else "in_review"
            if review == ReviewStatus.IN_PROGRESS
            else "ready"
        )
    if status == ProcessStatus.RUNNING and (processing or {}).get("state") == "paused":
        return "paused"
    return status.value


def begin_review(
    db: Session, process: ReconciliationProcess, run: MatchingRun, actor: str
) -> None:
    if (
        process.review_status == ReviewStatus.FINALIZED
        or (run.review or {}).get("state") == "finalized"
    ):
        raise HTTPException(
            409,
            "Peninjauan sudah selesai. Admin perlu membuka peninjauan kembali sebelum mengubah hasil.",
        )
    if not run.review:
        now = utc_now().isoformat()
        run.review = {
            "state": "in_progress",
            "revision": 1,
            "started_at": now,
            "started_by": actor,
            "history": [{"action": "started", "actor": actor, "at": now}],
        }
        audit(
            db,
            None,
            "correction_review_started",
            process_id=process.id,
            run_id=run.id,
            generation=run.generation,
            actor=actor,
        )
    process.review_status = ReviewStatus.IN_PROGRESS


def publish_review_state(
    db: Session, process: ReconciliationProcess, run: MatchingRun
) -> None:
    process.review_status = review_state(db, process, run)
