"""Review transitions require real attestations and lock every correction writer."""

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.correction_review_schema import upgrade_correction_review
from app.models.auth import AuthAudit
from app.models.matching import ReconciliationProcess, ReviewStatus
from app.modules.auth.security import require_admin
from tests import test_authentication as auth_tests
from tests import test_correction_progress as progress_tests
from tests import test_corrections as correction_tests

reference = correction_tests.reference
pending = progress_tests.pending
secured = auth_tests.secured


def setup(
    client: TestClient, reference: int, kind: str = "idpel_kosong"
) -> dict[str, Any]:
    targets = (
        ",-6.2,106.8\n,-6.2,106.8\n,,\n"
        if kind == "idpel_kosong"
        else "701,-6.2,106.8\n702,-6.2,106.8\n703,,\n"
    )
    batch = correction_tests.upload(client, kind, "IDPEL,LAT,LON\n" + targets)
    return correction_tests.check(client, kind, batch, reference)


def base(check: dict[str, Any]) -> str:
    return f"/corrections/{check['category']}/checks/{check['process_id']}"


def control(info: dict[str, Any]) -> dict[str, Any]:
    return {"generation": info["generation"], "revision": info["revision"]}


def final_body(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        **control(plan),
        "fingerprint": plan["fingerprint"],
        "request_key": "final_review_request_1",
        "confirmed": True,
        "accept_unselected": True,
        "note": "Baris yang belum dipilih telah ditinjau dan dicatat sebagai pengecualian.",
    }


def choose_first(
    client: TestClient, check: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    rows = client.get(
        f"/corrections/{check['category']}/records",
        params={"process_id": check["process_id"]},
    ).json()["items"]
    record = rows[0]["id"]
    detail = client.get(
        f"/corrections/{check['category']}/records/{record}",
        params={"process_id": check["process_id"]},
    ).json()
    url = base(check) + f"/records/{record}/choice"
    body = {
        "generation": check["latest_run"]["generation"],
        "expected_revision": 0,
        "candidate_id": detail["candidates"][0]["id"],
        "actor": "Petugas",
        "reason": "",
        "request_key": "review_first_choice",
    }
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    return url, body


@pytest.mark.parametrize("kind", ["idpel_kosong", "idpel_tidak_ketemu"])
def test_completed_search_ready_review_finalized_locked_and_admin_reopened(
    client: TestClient, db_session: Session, reference: int, kind: str
) -> None:
    check = setup(client, reference, kind)
    url = base(check) + "/review"
    ready = client.get(url).json()
    assert ready["work_status"] == "ready" and ready["state"] == "not_started"
    assert (
        db_session.get(ReconciliationProcess, check["process_id"]).review_status
        == ReviewStatus.NOT_STARTED
    )
    start = client.post(url + "/start", json=control(ready))
    assert start.status_code == 200, start.text
    assert start.json()["state"] == "in_progress"
    assert start.json()["started_by"]
    choice_url, choice_body = choose_first(client, check)
    plan = client.get(url + "/preview", params={"generation": 1}).json()
    assert plan["can_finalize"]
    assert plan["counts"]["total"] == plan["counts"]["saved"] == 3
    assert plan["counts"]["selected"] == 1 and plan["counts"]["unselected"] == 2
    assert plan["counts"]["incomplete_coordinates"] == 1
    body = final_body(plan)
    finalized = client.post(url + "/finalize", json=body)
    assert finalized.status_code == 200, finalized.text
    assert finalized.json()["work_status"] == "finalized"
    assert finalized.json()["snapshot"] == plan["counts"]
    assert client.post(url + "/finalize", json=body).status_code == 200
    assert (
        db_session.query(AuthAudit)
        .filter_by(action="correction_review_finalized")
        .count()
        == 1
    )
    assert (
        client.post(
            choice_url,
            json={
                **choice_body,
                "expected_revision": 1,
                "candidate_id": None,
                "reason": "Tinjau kembali",
                "request_key": "blocked_final_choice",
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            base(check) + "/retry",
            json={
                "latest_run_id": check["latest_run"]["id"],
                "radius_meters": 20,
                "request_key": "blocked_final_retry",
                "actor": "Petugas",
                "incremental": True,
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            base(check) + "/automatic/preview",
            json={"generation": 1, "radius_meters": 10},
        ).status_code
        == 409
    )
    history = client.get("/history/processes").json()
    assert (
        next(item for item in history if item["id"] == check["process_id"])[
            "work_status"
        ]
        == "finalized"
    )
    assert client.get(base(check) + "/results/export").status_code == 200
    client.app.dependency_overrides[require_admin] = lambda: SimpleNamespace(
        username="Admin Uji"
    )
    reopened = client.post(
        url + "/reopen",
        json={
            **control(finalized.json()),
            "note": "Ada bukti baru untuk diperiksa ulang",
        },
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["state"] == "in_progress"
    assert [event["action"] for event in reopened.json()["history"]] == [
        "started",
        "finalized",
        "reopened",
    ]
    assert reopened.json()["history"][1]["counts"] == plan["counts"]
    assert (
        db_session.query(AuthAudit)
        .filter_by(action="correction_review_reopened")
        .count()
        == 1
    )
    assert (
        client.post(
            choice_url,
            json={
                **choice_body,
                "expected_revision": 1,
                "candidate_id": None,
                "reason": "Kandidat diperiksa kembali",
                "request_key": "reopened_choice_cancel",
            },
        ).status_code
        == 200
    )


def test_finalization_requires_start_attestation_exception_note_and_fresh_choices(
    client: TestClient, reference: int
) -> None:
    check = setup(client, reference)
    url = base(check) + "/review"
    before = client.get(url + "/preview", params={"generation": 1}).json()
    assert not before["can_finalize"]
    assert client.post(url + "/finalize", json=final_body(before)).status_code == 409
    started = client.post(url + "/start", json={"generation": 1, "revision": 0})
    assert started.status_code == 200
    plan = client.get(url + "/preview", params={"generation": 1}).json()
    for invalid in ({"confirmed": False}, {"accept_unselected": False}, {"note": " "}):
        assert (
            client.post(
                url + "/finalize", json={**final_body(plan), **invalid}
            ).status_code
            == 422
        )
    choose_first(client, check)
    assert client.post(url + "/finalize", json=final_body(plan)).status_code == 409
    fresh = client.get(url + "/preview", params={"generation": 1}).json()
    assert fresh["fingerprint"] != plan["fingerprint"]
    assert client.post(url + "/finalize", json=final_body(fresh)).status_code == 200


def test_existing_choices_begin_review_and_legacy_empty_in_progress_is_ready(
    client: TestClient, db_session: Session, reference: int
) -> None:
    check = setup(client, reference)
    process = db_session.get(ReconciliationProcess, check["process_id"])
    process.review_status = ReviewStatus.IN_PROGRESS
    db_session.commit()
    assert client.get(base(check) + "/review").json()["work_status"] == "ready"
    choose_first(client, check)
    active = client.get(base(check) + "/review").json()
    assert active["work_status"] == "in_review" and active["started_by"] == "Petugas"
    rows = client.get("/history/processes").json()
    assert rows[0]["work_status"] == "in_review"


def test_unfinished_or_historical_generation_cannot_be_finalized(
    client: TestClient, pending: dict
) -> None:
    url = base(pending) + "/review"
    assert (
        client.post(url + "/start", json={"generation": 1, "revision": 0}).status_code
        == 409
    )
    run = progress_tests.finish(client, pending, pending["latest_run"])
    assert (
        client.post(url + "/start", json={"generation": 1, "revision": 0}).status_code
        == 200
    )
    plan = client.get(url + "/preview", params={"generation": 1}).json()
    retry = client.post(
        base(pending) + "/retry",
        json={
            "latest_run_id": run["id"],
            "radius_meters": 20,
            "request_key": "review_new_generation",
            "actor": "Petugas",
            "incremental": True,
        },
    )
    assert retry.status_code == 200, retry.text
    assert client.post(url + "/finalize", json=final_body(plan)).status_code == 409
    old = client.get(url, params={"generation": 1}).json()
    assert old["historical"] and not old["can_finalize"]


def test_reopened_completion_request_cannot_reuse_an_old_fingerprint(
    client: TestClient, reference: int
) -> None:
    check = setup(client, reference)
    url = base(check) + "/review"
    assert (
        client.post(url + "/start", json={"generation": 1, "revision": 0}).status_code
        == 200
    )
    plan = client.get(url + "/preview", params={"generation": 1}).json()
    finalized = client.post(url + "/finalize", json=final_body(plan)).json()
    client.app.dependency_overrides[require_admin] = lambda: SimpleNamespace(
        username="Admin Uji"
    )
    assert (
        client.post(
            url + "/reopen",
            json={**control(finalized), "note": "Tinjau ulang berdasarkan bukti baru"},
        ).status_code
        == 200
    )
    assert client.post(url + "/finalize", json=final_body(plan)).status_code == 409


def test_review_api_roles_and_admin_only_reopening(secured: Any) -> None:
    client, _ = secured
    paths = ["start", "finalize", "reopen"]
    for action in paths:
        assert (
            client.post(
                f"/corrections/idpel_kosong/checks/1/review/{action}", json={}
            ).status_code
            == 401
        )
    auth_tests.login(client)
    auth_tests.add_user(client, "writer", "analis")
    auth_tests.add_user(client, "reader", "auditor")
    client.post("/auth/logout")
    auth_tests.login(client, "writer", auth_tests.OTHER_PASSWORD)
    assert (
        client.post(
            "/corrections/idpel_kosong/checks/1/review/reopen",
            json={
                "generation": 1,
                "revision": 0,
                "note": "Buka kembali hasil yang ditinjau",
            },
        ).status_code
        == 403
    )
    client.post("/auth/logout")
    auth_tests.login(client, "reader", auth_tests.OTHER_PASSWORD)
    for action in paths:
        assert (
            client.post(
                f"/corrections/idpel_kosong/checks/1/review/{action}", json={}
            ).status_code
            == 403
        )


def test_review_schema_upgrade_keeps_existing_checkpoints_and_is_idempotent() -> None:
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE matching_runs (id INTEGER PRIMARY KEY, processing JSON)")
        )
        connection.execute(
            text('INSERT INTO matching_runs VALUES (1, \'{"state":"ready"}\')')
        )
        upgrade_correction_review(connection)
        upgrade_correction_review(connection)
        assert connection.execute(
            text("SELECT processing,review FROM matching_runs")
        ).one() == ('{"state":"ready"}', None)
    engine.dispose()


def test_all_targets_selected_can_finalize_without_exception_note(
    client: TestClient, reference: int
) -> None:
    batch = correction_tests.upload(
        client, "idpel_kosong", "IDPEL,LAT,LON\n,-6.2,106.8\n"
    )
    check = correction_tests.check(client, "idpel_kosong", batch, reference)
    choose_first(client, check)
    url = base(check) + "/review"
    plan = client.get(url + "/preview", params={"generation": 1}).json()
    assert plan["counts"]["selected"] == 1 and plan["counts"]["unselected"] == 0
    payload = {**final_body(plan), "accept_unselected": False, "note": ""}
    finished = client.post(url + "/finalize", json=payload)
    assert finished.status_code == 200, finished.text
    assert (
        client.post(
            url + "/finalize",
            json={**payload, "note": "Isi baru untuk kunci yang sama"},
        ).status_code
        == 409
    )
