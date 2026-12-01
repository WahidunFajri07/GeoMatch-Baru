"""Real pause acknowledgement, bounded checkpoints, and conservative search bounds."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Column, Float, Integer, MetaData, Table, create_engine, select
from sqlalchemy.orm import Session

from app.models.correction import CorrectionTarget
from app.modules.corrections.spatial_window import spatial_window
from app.modules.corrections.writer import SearchWriter
from app.modules.spatial.engine import calculate_haversine_distance
from tests import test_correction_progress as progress_tests
from tests import test_upload_pause as pause_tests

pending = progress_tests.pending
file_client = pause_tests.file_client
advance = progress_tests.advance
path = progress_tests.path


def test_pause_acknowledges_before_the_active_row_finishes_and_resumes_without_duplicates(
    file_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sessions = file_client
    check = progress_tests.pending.__wrapped__(client, monkeypatch)
    prepared = advance(client, check, check["latest_run"])
    entered, release = Event(), Event()
    original = SearchWriter.outcome

    def held_row(self: SearchWriter, values: dict[str, Any]) -> None:
        original(self, values)
        if not entered.is_set():
            entered.set()
            assert release.wait(10)

    monkeypatch.setattr(SearchWriter, "outcome", held_row)
    with ThreadPoolExecutor(max_workers=2) as executor:
        active = executor.submit(advance, client, check, prepared)
        try:
            assert entered.wait(10)
            pause = executor.submit(
                client.post, path(check) + "/pause", json={"run_id": prepared["id"]}
            )
            acknowledgement = pause.result(timeout=2)
            assert acknowledgement.status_code == 200, acknowledgement.text
            assert acknowledgement.json()["pause_requested"]
            assert acknowledgement.json()["activity"]["operation"] == "pausing"
            assert not active.done()
            assert client.get(path(check) + "/progress").json()["pause_requested"]
        finally:
            release.set()
        paused = active.result(timeout=5)
    assert paused["processing"]["state"] == "paused"
    assert paused["processing"]["processed_rows"] == 1
    assert not paused["pause_requested"]
    resumed = client.post(path(check) + "/resume", json={"run_id": prepared["id"]})
    assert resumed.status_code == 200
    assert not resumed.json()["pause_requested"]
    finished = progress_tests.finish(client, check, resumed.json())
    assert finished["processing"]["processed_rows"] == 5
    with sessions() as db:
        assert db.query(CorrectionTarget).count() == 5


def test_cancel_can_override_an_acknowledged_pause(
    file_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = file_client
    check = progress_tests.pending.__wrapped__(client, monkeypatch)
    prepared = advance(client, check, check["latest_run"])
    entered, release = Event(), Event()
    original = SearchWriter.outcome

    def held_row(self: SearchWriter, values: dict[str, Any]) -> None:
        original(self, values)
        entered.set()
        assert release.wait(10)

    monkeypatch.setattr(SearchWriter, "outcome", held_row)
    with ThreadPoolExecutor(max_workers=2) as executor:
        active = executor.submit(advance, client, check, prepared)
        try:
            assert entered.wait(10)
            pause = client.post(path(check) + "/pause", json={"run_id": prepared["id"]})
            assert pause.status_code == 200 and pause.json()["pause_requested"]
            cancel = executor.submit(
                client.post, path(check) + "/cancel", json={"run_id": prepared["id"]}
            )
            # Wait for the intent, never for the blocked active transaction.
            for _ in range(100):
                if client.get(path(check) + "/progress").json()[
                    "cancellation_requested"
                ]:
                    break
            else:
                pytest.fail("Cancellation must be accepted while pause is pending")
        finally:
            release.set()
        assert active.result(timeout=5)["status"] == "cancelled"
        result = cancel.result(timeout=5)
    assert result.status_code == 200
    assert result.json()["status"] == "cancelled"
    assert not result.json()["pause_requested"]


def test_matching_yields_a_saved_checkpoint_when_its_time_budget_expires(
    client: TestClient,
    pending: dict,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.corrections import engine

    prepared = advance(client, pending, pending["latest_run"])
    ticks = iter([0.0, 2.0])
    with monkeypatch.context() as clock:
        clock.setattr(engine, "perf_counter", lambda: next(ticks))
        saved = advance(client, pending, prepared)
    assert saved["processing"]["processed_rows"] == 1
    assert saved["processing"]["state"] == "running"
    assert db_session.query(CorrectionTarget).count() == 1
    finished = progress_tests.finish(client, pending, saved)
    assert finished["processing"]["processed_rows"] == 5
    assert db_session.query(CorrectionTarget).count() == 5


@pytest.mark.parametrize(
    "lat,lon",
    [(-6.2, 106.8), (0, 179.9998), (0, -179.9998), (89.9995, 30), (-89.9995, -30)],
)
def test_spatial_prefilter_keeps_every_actual_candidate_at_dateline_and_poles(
    lat: float, lon: float
) -> None:
    metadata = MetaData()
    points = Table(
        "points",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("lat", Float),
        Column("lon", Float),
    )
    engine = create_engine("sqlite:///:memory:")
    metadata.create_all(engine)
    samples = [
        {
            "id": i,
            "lat": max(-90.0, min(90.0, lat + dlat)),
            "lon": (lon + dlon + 180) % 360 - 180,
        }
        for i, (dlat, dlon) in enumerate(
            (a, b)
            for a in [-0.003, -0.001, 0, 0.001, 0.003]
            for b in [-179, -0.003, -0.001, 0, 0.001, 0.003, 179]
        )
    ]
    expected = {
        p["id"]
        for p in samples
        if calculate_haversine_distance(lat, lon, p["lat"], p["lon"]) <= 250
    }
    with engine.begin() as connection:
        connection.execute(points.insert(), samples)
        actual = set(
            connection.execute(
                select(points.c.id).where(
                    spatial_window(points.c.lat, points.c.lon, lat, lon, 250)
                )
            ).scalars()
        )
    assert expected <= actual
    if abs(lat) < 89:
        assert len(actual) < len(samples)
    engine.dispose()
