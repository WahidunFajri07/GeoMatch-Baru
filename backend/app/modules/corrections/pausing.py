"""Acknowledge pause intent while a matching transaction is still running."""

import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.correction import utc_now
from app.models.matching import MatchingRun, ProcessStatus
from app.processing_activity import lock_path


def pause_path(db: Session, run_id: int) -> Path:
    return lock_path(db, "correction-pause", run_id).with_suffix(".pause")


def pause_request(db: Session, run: MatchingRun) -> dict[str, Any] | None:
    try:
        saved = json.loads(pause_path(db, run.id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if (
        saved.get("process_id") != run.process_id
        or saved.get("created_at") != run.created_at.isoformat()
    ):
        return None
    return saved


def request_pause(db: Session, run: MatchingRun) -> None:
    if (
        run.status in {ProcessStatus.COMPLETED, ProcessStatus.CANCELLED}
        or (run.processing or {}).get("state") == "paused"
        or pause_request(db, run)
    ):
        return
    path = pause_path(db, run.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(
                {
                    "process_id": run.process_id,
                    "created_at": run.created_at.isoformat(),
                    "requested_at": utc_now().isoformat(),
                }
            ),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def clear_pause(db: Session, run: MatchingRun) -> None:
    if pause_request(db, run):
        pause_path(db, run.id).unlink(missing_ok=True)


def apply_pause(db: Session, run: MatchingRun) -> bool:
    if (
        run.status in {ProcessStatus.COMPLETED, ProcessStatus.CANCELLED}
        or (run.processing or {}).get("state") != "running"
        or not pause_request(db, run)
    ):
        return False
    saved = run.processing or {}
    run.processing = {
        **saved,
        "state": "paused",
        "revision": saved.get("revision", 0) + 1,
        "updated_at": utc_now().isoformat(),
        "error": None,
    }
    return True
