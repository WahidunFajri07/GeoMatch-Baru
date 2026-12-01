"""Signal cancellation without waiting for a chunk's database write lock."""

import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.correction import utc_now
from app.models.matching import MatchingRun, ProcessStatus, ReconciliationProcess
from app.modules.auth.security import audit
from app.processing_activity import lock_path


def cancellation_path(db: Session, run_id: int) -> Path:
    return lock_path(db, "correction-cancel", run_id).with_suffix(".cancel")


def cancellation_request(db: Session, run: MatchingRun) -> dict[str, Any] | None:
    try:
        saved = json.loads(cancellation_path(db, run.id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if (
        saved.get("process_id") != run.process_id
        or saved.get("created_at") != run.created_at.isoformat()
    ):
        return None
    return saved


def request_cancellation(
    db: Session, run: MatchingRun, actor: str, actor_id: str | None = None
) -> None:
    if run.status == ProcessStatus.COMPLETED:
        raise HTTPException(
            409, "Pemeriksaan sudah selesai dan tidak dapat dibatalkan."
        )
    if run.status == ProcessStatus.CANCELLED or cancellation_request(db, run):
        return
    path = cancellation_path(db, run.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(
                {
                    "process_id": run.process_id,
                    "created_at": run.created_at.isoformat(),
                    "actor": actor,
                    "actor_id": actor_id,
                    "requested_at": utc_now().isoformat(),
                }
            ),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def apply_cancellation(
    db: Session, process: ReconciliationProcess, run: MatchingRun
) -> bool:
    """Keep committed partial results; never publish a cancelled run as completed."""
    if run.status == ProcessStatus.CANCELLED:
        return True
    if run.status == ProcessStatus.COMPLETED:
        return False
    requested = cancellation_request(db, run)
    if not requested:
        return False
    saved = run.processing or {}
    run.processing = {
        **saved,
        "state": "cancelled",
        "revision": saved.get("revision", 0) + 1,
        "updated_at": utc_now().isoformat(),
        "cancelled_at": utc_now().isoformat(),
        "cancelled_by": requested["actor"],
        "error": None,
    }
    run.status = process.matching_status = ProcessStatus.CANCELLED
    run.failure_code = None
    audit(
        db,
        None,
        "correction_cancelled",
        actor_id=requested.get("actor_id"),
        process_id=process.id,
        run_id=run.id,
        generation=run.generation,
        processed_rows=saved.get("processed_rows", 0),
        cancelled_by=requested["actor"],
    )
    # current_generation continues to identify the last fully published result.
    return True
