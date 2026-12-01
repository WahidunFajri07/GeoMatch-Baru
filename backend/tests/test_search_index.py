"""Indexed search preserves literal substring semantics and tracks transactional edits."""

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import search_index
from app.database import Base
from app.models.correction import CorrectionTarget
from app.models.correction_decision import CorrectionDecision
from app.models.pdpj import PdpjRow
from app.models.upload import DatasetType, SourceRecord, UploadBatch
from app.sqlite_runtime import configure_sqlite_engine
from tests import test_correction_results
from tests.test_corrections import upload

partial = test_correction_results.partial


@pytest.fixture
def db_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'search.db').as_posix()}")
    configure_sqlite_engine(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    deadline = time.monotonic() + 5
    while search_index._working.get(engine) and time.monotonic() < deadline:
        time.sleep(0.01)
    engine.dispose()


def original(client, endpoint, params, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(search_index, "_engine", lambda db: None)
        response = client.get(endpoint, params=params)
        assert response.status_code == 200, response.text
        return response.json()


@pytest.mark.parametrize("kind", ["dil", "prabayar", "pascabayar", "idpel_kosong", "idpel_tidak_ketemu"])
def test_source_search_matches_original_substrings_scope_and_pages(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch, kind: str,
) -> None:
    identity = "" if kind == "idpel_kosong" else "00123"
    content = (
        "IDPEL,NAMA,KODEGARDU,LAT,LON\n"
        f"{identity},Alice 100%_A\\B,GARDU42,-6.2,106.8\n"
        f"{identity},budi Sample,GARDU43,-6.2,106.8\n"
        f"{identity},Cafe café,GARDU44,-6.2,106.8\n"
    )
    old = upload(client, kind, content)
    upload(client, kind, content)
    endpoint = f"/master/{kind}/records" if kind in {"dil", "prabayar", "pascabayar"} else f"/corrections/{kind}/records"
    before = [(r.id, r.data, r.normalized_data) for r in db_session.query(SourceRecord).all()]
    for q in ("ice", "BUDI", "00123", "%", "_", "A\\B", "fé", "a", "42", "' OR 1=1 --"):
        for scope in ({}, {"batch_id": old}, {"skip": 1, "limit": 1}):
            params = {"q": q, **scope}
            expected = original(client, endpoint, params, monkeypatch)
            actual = client.get(endpoint, params=params)
            assert actual.status_code == 200, actual.text
            assert actual.json() == expected, (q, scope)
    assert [(r.id, r.data, r.normalized_data) for r in db_session.query(SourceRecord).all()] == before
    plan = db_session.connection().exec_driver_sql(
        "EXPLAIN QUERY PLAN SELECT rowid FROM quick_search_v1_source WHERE search_text LIKE '%Alice%'"
    ).all()
    assert any("L0" in row[3] for row in plan), plan


def test_index_follows_edits_rollbacks_inserts_and_deletes(
    client: TestClient, db_session: Session,
) -> None:
    batch = upload(client, "dil", "IDPEL,NAMA,LAT,LON\n001,Original,-6.2,106.8\n")
    endpoint = "/master/dil/records"
    assert client.get(endpoint, params={"q": "Original"}).json()["total"] == 1
    record = db_session.query(SourceRecord).filter_by(batch_id=batch).one()
    record.normalized_data = {**record.normalized_data, "nama": "Renamed"}
    db_session.flush()
    assert client.get(endpoint, params={"q": "Renamed"}).json()["total"] == 1
    db_session.rollback()
    assert client.get(endpoint, params={"q": "Original"}).json()["total"] == 1
    assert client.get(endpoint, params={"q": "Renamed"}).json()["total"] == 0
    record.normalized_data = {**record.normalized_data, "nama": "Committed"}
    db_session.commit()
    assert client.get(endpoint, params={"q": "Committed"}).json()["total"] == 1
    upload(client, "dil", "IDPEL,NAMA,LAT,LON\n002,Inserted,-6.2,106.8\n")
    assert client.get(endpoint, params={"q": "Inserted"}).json()["total"] == 1
    db_session.delete(record)
    db_session.commit()
    assert client.get(endpoint, params={"q": "Committed"}).json()["total"] == 0


def test_background_preparation_is_reported_and_resumes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_index, "CHUNK_ROWS", 2)
    upload(client, "dil", "IDPEL,NAMA,LAT,LON\n" + "001,Target,-6.2,106.8\n" * 8)
    endpoint = "/master/dil/records"
    first = client.get(endpoint, params={"q": "Target"}).json()
    assert first["search_index"]["ready"] is False
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = client.get(endpoint, params={"q": "Target"}).json()
        if "search_index" not in result:
            break
        time.sleep(0.02)
    assert result["total"] == 8


def test_preparation_bounds_reads_when_generated_master_rows_are_skipped(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch,
) -> None:
    batch = UploadBatch(dataset_type=DatasetType.MASTER, filename="generated")
    db_session.add(batch)
    db_session.flush()
    for index in range(5):
        db_session.add(SourceRecord(batch_id=batch.id, data={}, normalized_data={"nama": "Excluded"}, row_number=index))
    db_session.commit()
    upload(client, "dil", "IDPEL,NAMA,LAT,LON\n001,Included,-6.2,106.8\n")
    monkeypatch.setattr(search_index, "CHUNK_ROWS", 2)
    engine = db_session.get_bind()
    assert search_index._initialize(engine, "source")
    assert search_index._chunk(engine, "source") is False
    with engine.connect() as connection:
        last, processed = connection.exec_driver_sql(
            "SELECT last_id,processed FROM quick_search_progress WHERE kind='quick_search_v1_source'"
        ).one()
        assert (last, processed) == (2, 0)
    assert search_index._chunk(engine, "source") is False
    assert search_index._chunk(engine, "source") is True
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM quick_search_v1_source").scalar_one() == 1
        assert connection.exec_driver_sql(
            "SELECT search_text FROM quick_search_v1_source"
        ).scalar_one().find("Included") >= 0


def test_pdpj_and_saved_result_search_preserve_candidates_actors_and_versions(
    client: TestClient, db_session: Session, partial: dict, monkeypatch: pytest.MonkeyPatch,
) -> None:
    choice = test_correction_results.choose(client, partial)
    endpoint = partial["base"] + "/results"
    for q in ("Target", "First", "Second", choice["current"]["actor"], "%", "001"):
        params = {"q": q, "status": "all", "generation": 1}
        expected = original(client, endpoint, params, monkeypatch)
        actual = client.get(endpoint, params=params)
        assert actual.status_code == 200, actual.text
        assert actual.json() == expected, q
    endpoint = f"/pdpj/reviews/{partial['pdpj_review_id']}/rows"
    for q in ("001", "PDPJ", "_"):
        expected = original(client, endpoint, {"q": q}, monkeypatch)
        assert client.get(endpoint, params={"q": q}).json() == expected
    row = db_session.query(PdpjRow).filter_by(review_id=partial["pdpj_review_id"]).first()
    row.current_fields = {**row.current_fields, "nama": "Updated PDPJ name"}
    db_session.commit()
    assert client.get(endpoint, params={"q": "Updated PDPJ"}).json()["total"] == 1
    row.current_fields = {
        **row.current_fields, "target_ref": "AGENDA-ONLY",
        "meter_ref": "METER-98765", "nomor_meter_kwh": "KWH-12345",
        "nomor_meter_prepaid": "PRE-44444",
    }
    db_session.commit()
    for term in ("98765", "12345", "44444"):
        assert client.get(endpoint, params={"q": term}).json()["total"] == 1


def test_result_search_finds_preview_identifiers_with_indexes_enabled(
    client: TestClient,
    db_session: Session,
    partial: dict,
) -> None:
    source = db_session.get(SourceRecord, partial["record"])
    source.data = {
        **source.data,
        "OBJECT_ID": "000OBJ%_AB",
        "NOMORMETER": "METER-UNIQUE",
    }
    source.row_number = 43017
    source.normalized_data = {
        **source.normalized_data,
        "target_ref": "METER-UNIQUE",
        "meter_ref": "METER-UNIQUE",
    }
    batch = db_session.get(UploadBatch, source.batch_id)
    batch.source_headers = list(source.data)
    outcome = (
        db_session.query(CorrectionTarget).filter_by(source_record_id=source.id).one()
    )
    outcome.fields = {
        **outcome.fields,
        "target_ref": "METER-UNIQUE",
        "meter_ref": "METER-UNIQUE",
    }
    db_session.commit()
    choice = test_correction_results.choose(client, partial)
    event = (
        db_session.query(CorrectionDecision)
        .filter_by(process_id=partial["process_id"])
        .one()
    )
    original = event.candidate["observations"][0]
    # Search saved provenance, even if the current master has been renamed.
    db_session.get(
        UploadBatch, original["batch_id"]
    ).filename = "renamed-live-master.xlsx"
    db_session.commit()
    endpoint = partial["base"] + "/results"
    for term in (
        "000OBJ%_AB",
        "000AGENDA0",
        "METER-UNIQUE",
        "43017",
        "first",
        "Target 0",
        choice["current"]["candidate"]["fields"]["idpel"],
        "Petugas",
        "PRABAYAR",
        "master-pelanggan.xlsx",
        "Master Pelanggan",
        "master-pelanggan.xlsx (Master Pelanggan)",
    ):
        params = {"q": term}
        response = client.get(endpoint, params=params)
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 1
        assert response.json()["items"][0]["row_number"] == 43017
        test_correction_results.assert_preview_matches_export(
            client, partial["base"], **params
        )
    for term in ("000OBJZ_AB", "000OBJ%ZAB", "renamed-live-master.xlsx", "43018"):
        assert client.get(endpoint, params={"q": term}).json()["total"] == 0
    # Pagination does not renumber source rows; numeric search uses the full source number.
    page = client.get(endpoint, params={"q": "43017", "skip": 1, "limit": 1}).json()
    assert page["total"] == 1 and page["items"] == []
    # The source header fallback keeps older imports searchable too.
    batch.source_headers = None
    db_session.commit()
    assert client.get(endpoint, params={"q": "000OBJ%_AB"}).json()["total"] == 1
    # Saved target fields take precedence over raw fallback values, as in XLSX.
    event.target_fields = {**event.target_fields, "agenda_ref": "SNAPSHOT-AGENDA"}
    db_session.commit()
    assert client.get(endpoint, params={"q": "000AGENDA0"}).json()["total"] == 0
    assert client.get(endpoint, params={"q": "SNAPSHOT-AGENDA"}).json()["total"] == 1
    test_correction_results.assert_preview_matches_export(
        client, partial["base"], q="SNAPSHOT-AGENDA"
    )


def test_result_source_search_uses_only_exported_coordinate_evidence(
    client: TestClient,
    db_session: Session,
    partial: dict,
) -> None:
    test_correction_results.choose(client, partial)
    event = (
        db_session.query(CorrectionDecision)
        .filter_by(process_id=partial["process_id"])
        .one()
    )
    candidate = dict(event.candidate)
    primary = candidate["observations"][0]
    candidate["fields"] = {
        **candidate["fields"],
        "source_record_id": primary["record_id"],
    }
    alternate = {
        **primary,
        "record_id": 987654,
        "filename": "alternate-coordinate.xlsx",
    }
    different = {
        **primary,
        "record_id": 987655,
        "filename": "different-coordinate.xlsx",
        "fields": {**primary["fields"], "lat": -7.0},
    }
    candidate["observations"] = [primary, alternate, different]
    event.candidate = candidate
    db_session.commit()
    endpoint = partial["base"] + "/results"
    assert client.get(endpoint, params={"q": primary["filename"]}).json()["total"] == 1
    for filename in (alternate["filename"], different["filename"]):
        assert client.get(endpoint, params={"q": filename}).json()["total"] == 0
    # If coordinates came from another observation, all matching pairs are exported.
    candidate = {
        **candidate,
        "fields": {**candidate["fields"], "source_record_id": None},
    }
    event.candidate = candidate
    db_session.commit()
    assert (
        client.get(endpoint, params={"q": alternate["filename"]}).json()["total"] == 1
    )
    test_correction_results.assert_preview_matches_export(
        client, partial["base"], q=alternate["filename"]
    )
    test_correction_results.choose(client, partial, index=None, revision=1)
    assert (
        client.get(
            endpoint, params={"q": primary["filename"], "status": "cancelled"}
        ).json()["total"]
        == 0
    )


def test_result_search_field_isolates_row_number_and_uses_fast_path(
    client: TestClient,
    db_session: Session,
    partial: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.corrections import result_search as search_module
    from app.modules.corrections import results as result_module
    from app.modules.corrections.service import CorrectionKind

    source = db_session.get(SourceRecord, partial["record"])
    source.row_number = 80
    source.data = {**source.data, "OBJECT_ID": "22817"}
    batch = db_session.get(UploadBatch, source.batch_id)
    batch.source_headers = list(source.data)
    other = (
        db_session.query(SourceRecord)
        .filter(SourceRecord.batch_id == source.batch_id, SourceRecord.id != source.id)
        .order_by(SourceRecord.id)
        .first()
    )
    other.data = {**other.data, "OBJECT_ID": "80059", "NOAGENDA": "AGENDA-80"}
    outcome = (
        db_session.query(CorrectionTarget).filter_by(source_record_id=other.id).one()
    )
    outcome.fields = {**outcome.fields, "agenda_ref": "AGENDA-80"}
    db_session.commit()
    choice = test_correction_results.choose(client, partial)
    endpoint = partial["base"] + "/results"
    general = client.get(endpoint, params={"q": "80", "status": "all"}).json()
    assert general["total"] == 2

    def unexpected_work(*args, **kwargs):
        pytest.fail(
            "A field-specific search must skip global FTS and coordinate evidence scans"
        )

    with monkeypatch.context() as patch:
        patch.setattr(search_index, "prepare_search", unexpected_work)
        patch.setattr(search_index, "search_candidates", unexpected_work)
        # Broad result searches must also stay within the active file.
        assert client.get(endpoint, params={"q": "80", "status": "all"}).json()["total"] == 2
        patch.setattr(search_module, "coordinate_source_match", unexpected_work)
        for field, term, expected_ids in (
            ("row_number", "80", [source.id]),
            ("row_number", " 80 ", [source.id]),
            ("row_number", "80059", []),
            ("objectid", "80", [other.id]),
            ("agenda", "80", [other.id]),
            ("idpel", "80", []),
            ("idpel", choice["current"]["candidate"]["fields"]["idpel"], [source.id]),
        ):
            params = {"q": term, "search_field": field, "status": "all"}
            response = client.get(endpoint, params=params)
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["total"] == len(expected_ids)
            assert [item["record_id"] for item in data["items"]] == expected_ids
            assert "search_index" not in data
            test_correction_results.assert_preview_matches_export(
                client, partial["base"], **params
            )
        assert (
            client.get(
                endpoint,
                params={
                    "q": "80",
                    "search_field": "row_number",
                    "status": "never_selected",
                },
            ).json()["total"]
            == 0
        )
        assert (
            client.get(
                endpoint,
                params={
                    "q": "80",
                    "search_field": "row_number",
                    "processing_status": "not_processed",
                },
            ).json()["total"]
            == 0
        )
        cleared = client.get(
            endpoint, params={"q": "", "search_field": "row_number", "status": "all"}
        ).json()
        assert cleared["total"] == 5
        kind = CorrectionKind(partial["kind"])
        _, process, run = result_module.result_scope(
            db_session, kind, partial["process_id"]
        )
        query = result_module.result_query(
            db_session,
            process,
            run,
            "80",
            "all",
            run.radius_meters,
            search_field="row_number",
        )
        compiled = str(
            query.statement.compile(
                dialect=db_session.get_bind().dialect,
                compile_kwargs={"literal_binds": True},
            )
        )
        plan = (
            db_session.connection()
            .exec_driver_sql("EXPLAIN QUERY PLAN " + compiled)
            .all()
        )
        assert any("SEARCH source_records" in row[3] and "batch_id=?" in row[3] for row in plan), plan
        assert "json_each" not in compiled

    for suffix in ("", "/export"):
        for term in ("0", "-1", "80.5", "abc", "2147483648", "1" * 40):
            response = client.get(
                endpoint + suffix, params={"q": term, "search_field": "row_number"}
            )
            assert response.status_code == 422
        assert (
            client.get(
                endpoint + suffix, params={"q": "80", "search_field": "invalid"}
            ).status_code
            == 422
        )
