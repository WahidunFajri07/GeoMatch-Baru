"""Cancellation is terminal, survives reload, and respects in-flight chunks."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.correction_cancel_schema import upgrade_correction_cancellation
from app.models.auth import AuthAudit
from app.models.correction import CorrectionCandidateEvidence, CorrectionTarget
from app.models.matching import MatchCandidate, MatchingRun
from app.models.upload import SourceRecord, UploadBatch
from app.modules.corrections.writer import SearchWriter
from tests import test_authentication as auth_tests
from tests import test_correction_progress as progress_tests
from tests import test_upload_pause as pause_tests

pending = progress_tests.pending
secured = auth_tests.secured
file_client = pause_tests.file_client
advance = progress_tests.advance
path = progress_tests.path


@pytest.mark.parametrize(
    "stage", ["preparing", "matching", "paused", "validating", "publishing"]
)
def test_cancel_at_each_checkpoint_is_terminal_and_preserves_sources(
    client: TestClient, db_session: Session, pending: dict, stage: str
) -> None:
    run = pending["latest_run"]
    if stage != "preparing":
        run = advance(client, pending, run)
        run = advance(client, pending, run)
    if stage == "paused":
        run = client.post(path(pending) + "/pause", json={"run_id": run["id"]}).json()
    if stage in {"validating", "publishing"}:
        while run["processing"]["stage"] != stage:
            run = advance(client, pending, run)
    models = [
        UploadBatch,
        SourceRecord,
        CorrectionTarget,
        MatchCandidate,
        CorrectionCandidateEvidence,
    ]
    counts = [db_session.query(model).count() for model in models]
    cancelled = client.post(path(pending) + "/cancel", json={"run_id": run["id"]})
    assert cancelled.status_code == 200, cancelled.text
    result = cancelled.json()
    assert result["status"] == result["processing"]["state"] == "cancelled"
    assert result["processing"]["processed_rows"] == run["processing"]["processed_rows"]
    assert result["processing"]["cancelled_by"] == "Petugas Uji"
    assert result["completed_at"] is None
    assert not result["cancellation_requested"]
    restored = client.get(path(pending)).json()
    assert restored["latest_run"]["processing"] == result["processing"]
    assert restored["current_generation"] == 0
    assert [db_session.query(model).count() for model in models] == counts
    assert (
        client.post(path(pending) + "/resume", json={"run_id": run["id"]}).status_code
        == 409
    )
    # A delayed advance must not write another chunk, even with the old revision.
    stale = advance(client, pending, run)
    assert stale["processing"] == result["processing"]
    again = client.post(path(pending) + "/cancel", json={"run_id": run["id"]})
    assert again.status_code == 200
    assert again.json()["processing"] == result["processing"]
    assert (
        db_session.query(AuthAudit).filter_by(action="correction_cancelled").count()
        == 1
    )
    assert [db_session.query(model).count() for model in models] == counts


def test_cancel_keeps_completed_history_and_allows_a_new_version(
    client: TestClient, pending: dict
) -> None:
    completed = progress_tests.finish(client, pending, pending["latest_run"])
    rows = client.get(
        "/corrections/idpel_kosong/records",
        params={"process_id": pending["process_id"]},
    ).json()["items"]
    record_id = rows[0]["id"]
    detail = client.get(
        f"/corrections/idpel_kosong/records/{record_id}",
        params={"process_id": pending["process_id"]},
    ).json()
    choice_url = path(pending) + f"/records/{record_id}/choice"
    choice = client.post(
        choice_url,
        json={
            "generation": 1,
            "expected_revision": 0,
            "candidate_id": detail["candidates"][0]["id"],
            "actor": "Petugas",
            "request_key": "before_cancel_choice",
        },
    )
    assert choice.status_code == 200, choice.text
    previous = client.get(
        "/corrections/idpel_kosong/summary",
        params={"process_id": pending["process_id"], "generation": 1},
    ).json()
    retry_body = {
        "latest_run_id": completed["id"],
        "radius_meters": 20,
        "request_key": "cancel_new_version",
        "actor": "Petugas",
        "incremental": True,
    }
    retry = client.post(path(pending) + "/retry", json=retry_body)
    assert retry.status_code == 200, retry.text
    run = advance(client, pending, retry.json()["latest_run"])
    run = advance(client, pending, run)
    result = client.post(path(pending) + "/cancel", json={"run_id": run["id"]})
    assert result.status_code == 200, result.text
    assert client.get(path(pending)).json()["current_generation"] == 1
    assert (
        client.get(
            "/corrections/idpel_kosong/summary",
            params={"process_id": pending["process_id"], "generation": 1},
        ).json()
        == previous
    )
    assert (
        client.get(choice_url).json()["current"]["id"] == choice.json()["current"]["id"]
    )
    rejected = client.post(
        choice_url,
        json={
            "generation": 2,
            "expected_revision": 1,
            "candidate_id": None,
            "actor": "Petugas",
            "reason": "Tidak digunakan",
            "request_key": "cancelled_readonly",
        },
    )
    assert rejected.status_code == 409
    assert "dibatalkan" in rejected.text
    new = client.post(
        path(pending) + "/retry",
        json={
            **retry_body,
            "latest_run_id": run["id"],
            "request_key": "after_cancel_version",
        },
    )
    assert new.status_code == 200, new.text
    assert new.json()["latest_run"]["generation"] == 3
    assert new.json()["latest_run"]["processing"]["state"] == "running"


def test_cancel_does_not_relabel_completed_or_another_version(
    client: TestClient, pending: dict
) -> None:
    completed = progress_tests.finish(client, pending, pending["latest_run"])
    for kind, run_id in [
        ("idpel_kosong", completed["id"]),
        ("idpel_kosong", completed["id"] + 1),
        ("idpel_tidak_ketemu", completed["id"]),
    ]:
        result = client.post(
            f"/corrections/{kind}/checks/{pending['process_id']}/cancel",
            json={"run_id": run_id},
        )
        assert result.status_code in {404, 409}
    assert client.get(path(pending)).json()["latest_run"]["status"] == "completed"


def test_cancel_signal_reaches_a_chunk_while_it_holds_the_database_lock(
    file_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sessions = file_client
    check = progress_tests.pending.__wrapped__(client, monkeypatch)
    prepared = advance(client, check, check["latest_run"])
    arrived, permit = Event(), Event()
    original = SearchWriter.flush

    def held_flush(self: SearchWriter) -> None:
        original(self)
        arrived.set()
        assert permit.wait(10)

    monkeypatch.setattr(SearchWriter, "flush", held_flush)
    with ThreadPoolExecutor(max_workers=2) as executor:
        active = executor.submit(advance, client, check, prepared)
        try:
            assert arrived.wait(10)
            cancel = executor.submit(
                client.post, path(check) + "/cancel", json={"run_id": prepared["id"]}
            )
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                snapshot = client.get(path(check) + "/progress").json()
                if snapshot["cancellation_requested"]:
                    break
                time.sleep(0.01)
            else:
                pytest.fail(
                    "Cancellation intent must arrive before the active transaction commits"
                )
            assert snapshot["activity"]["active"]
            assert not cancel.done()
            permit.set()
            assert active.result(timeout=10)["status"] == "cancelled"
            cancelled = cancel.result(timeout=10)
            assert cancelled.status_code == 200, cancelled.text
            assert cancelled.json()["processing"]["processed_rows"] == 2
        finally:
            permit.set()
    with sessions() as db:
        assert db.query(CorrectionTarget).count() == 2
        assert db.get(MatchingRun, prepared["id"]).status.value == "cancelled"
        assert db.query(AuthAudit).filter_by(action="correction_cancelled").count() == 1


def test_cancel_requires_a_logged_in_writer(secured: Any) -> None:
    client, _ = secured
    url = "/corrections/idpel_kosong/checks/1/cancel"
    assert client.post(url, json={"run_id": 1}).status_code == 401
    auth_tests.login(client)
    auth_tests.add_user(client, username="auditor", role="auditor")
    client.post("/auth/logout")
    auth_tests.login(client, "auditor", auth_tests.OTHER_PASSWORD)
    assert client.post(url, json={"run_id": 1}).status_code == 403


def test_delayed_worker_and_failure_cannot_restart_a_cancelled_run(
    client: TestClient,
    db_session: Session,
    pending: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.corrections.engine import run_correction_matching
    from app.modules.spatial import pipeline
    from app.tasks.spatial_tasks import mark_process_failed

    run_id = pending["latest_run"]["id"]
    result = client.post(path(pending) + "/cancel", json={"run_id": run_id})
    assert result.status_code == 200, result.text
    prepare = Mock(
        side_effect=AssertionError("A cancelled run must not prepare master")
    )
    monkeypatch.setattr(pipeline, "prepare_process_master", prepare)
    assert (
        pipeline.execute_pipeline(db_session, pending["process_id"], run_id)["status"]
        == "cancelled"
    )
    assert not prepare.called
    assert (
        run_correction_matching(
            db_session, pending["process_id"], pending["batch_id"], run_id
        )["status"]
        == "cancelled"
    )
    mark_process_failed(db_session, pending["process_id"], run_id)
    assert client.get(path(pending)).json()["latest_run"]["status"] == "cancelled"
    assert db_session.query(CorrectionTarget).count() == 0


def test_postgres_enum_upgrade_does_not_scan_business_data() -> None:
    connection = Mock()
    connection.dialect.name = "postgresql"
    upgrade_correction_cancellation(connection)
    statement = str(connection.execute.call_args.args[0])
    assert statement == "ALTER TYPE processstatus ADD VALUE IF NOT EXISTS 'CANCELLED'"
