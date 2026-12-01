"""Real admin sessions, complete source dependencies, and selective deletion."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.models.auth import AuthAudit
from app.models.master_sisa import MasterSisaRecord, MasterSnapshot
from app.models.matching import ProcessStatus, ReconciliationProcess
from app.models.pdpj import PdpjRecommendation, PdpjReview, PdpjRow
from app.models.upload import SourceRecord, UploadBatch
from app.models.upload_file import UploadFileArchive, UploadSheetImport
from app.modules.upload.archive import archive_path
from app.modules.upload.progress import UploadProgress, upload_lock
from tests import test_authentication as auth_tests
from tests.test_authentication import OTHER_PASSWORD, PASSWORD, add_user, login

secured = auth_tests.secured


def source(
    client: TestClient,
    kind: str = "dil",
    period: str | None = None,
    filename: str = "unused.csv",
) -> int:
    content = b"IDPEL,NAMA,LAT,LON\n001,A,-6.2,106.8\n"
    if kind == "idpel_kosong":
        content = b"IDPEL,NAMA,LAT,LON\n,A,-6.2,106.8\n"
    stored = client.post("/upload/files", files={"file": (filename, content)})
    stored.raise_for_status()
    imported = client.post(
        f"/upload/files/{stored.json()['id']}/import-sheet",
        json={"dataset_type": kind, "period": period},
    )
    imported.raise_for_status()
    batch_id = imported.json()["id"]
    if imported.json()["status"] != "completed":
        client.post(
            "/upload/confirm-mapping",
            json={"batch_id": batch_id, "column_mapping": {"idpel": "IDPEL"}},
        ).raise_for_status()
    return batch_id


def deletion(client: TestClient, ids: list[int], **extra: Any) -> dict[str, Any]:
    return {
        "batch_ids": ids,
        "expected_revisions": {
            str(batch_id): client.get(f"/admin/sources/{batch_id}").json()["revision"]
            for batch_id in ids
        },
        "admin_password": PASSWORD,
        **extra,
    }


@pytest.mark.parametrize(
    "kind",
    ["prabayar", "pascabayar", "dil", "pdpj", "idpel_tidak_ketemu", "idpel_kosong"],
)
def test_admin_can_delete_unused_source_and_preserve_original_by_default(
    secured: Any, kind: str
) -> None:
    client, db = secured
    assert login(client).status_code == 200
    batch_id = source(client, kind)
    detail = client.get(f"/admin/sources/{batch_id}").json()
    assert detail["can_delete"] and detail["valid_rows"] == 1
    assert detail["process_count"] == detail["pdpj_count"] == 0
    assert detail["archive"]["id"] and detail["column_mapping"]["idpel"] == "IDPEL"
    response = client.post("/admin/sources/delete", json=deletion(client, [batch_id]))
    assert response.status_code == 200, response.text
    assert response.json()["deleted_rows"] == 1
    assert db.query(UploadBatch).count() == db.query(SourceRecord).count() == 0
    assert db.query(UploadSheetImport).count() == 0
    assert db.query(UploadFileArchive).count() == 1
    assert client.get(f"/admin/sources/{batch_id}").status_code == 404
    audit = db.query(AuthAudit).filter_by(action="sources_deleted").one()
    assert audit.details["batch_ids"] == [batch_id] and "password" not in audit.details


@pytest.mark.parametrize("role", ["analis", "auditor"])
def test_non_admin_cannot_list_inspect_or_delete_sources(
    secured: Any, role: str
) -> None:
    client, db = secured
    assert client.get("/admin/sources").status_code == 401
    login(client)
    batch_id = source(client)
    body = deletion(client, [batch_id])
    add_user(client, username=role, role=role)
    client.post("/auth/logout")
    assert login(client, username=role, password=OTHER_PASSWORD).status_code == 200
    assert client.get("/admin/sources").status_code == 403
    assert client.get(f"/admin/sources/{batch_id}").status_code == 403
    assert client.post("/admin/sources/delete", json=body).status_code == 403
    assert db.query(UploadBatch).count() == 1


def test_mixed_selection_is_atomic_and_completed_json_dependencies_are_named(
    secured: Any,
) -> None:
    client, db = secured
    login(client)
    master = source(client)
    target = source(client, "idpel_tidak_ketemu")
    unused = source(client, "pdpj")
    process = ReconciliationProcess(
        process_name="Proses historis",
        matching_status=ProcessStatus.COMPLETED,
        target_batch_id=target,
        source_batches={"dil": [master, master]},
    )
    db.add(process)
    db.commit()
    detail = client.get(f"/admin/sources/{master}").json()
    assert not detail["can_delete"] and detail["process_count"] == 1
    assert detail["dependencies"][0]["id"] == process.id
    assert detail["dependencies"][0]["label"] == "Proses historis"
    response = client.post(
        "/admin/sources/delete", json=deletion(client, [master, unused])
    )
    assert response.status_code == 409, response.text
    assert db.query(UploadBatch).count() == 3
    assert not client.get(f"/admin/sources/{target}").json()["can_delete"]


def test_pdpj_master_json_and_legacy_recommendation_references_are_protected(
    secured: Any,
) -> None:
    client, db = secured
    login(client)
    master = source(client)
    legacy = source(client, "prabayar")
    pdpj = source(client, "pdpj")
    review = PdpjReview(batch_id=pdpj, master_batch_ids=[master], status="completed")
    db.add(review)
    db.flush()
    pdpj_record = db.query(SourceRecord).filter_by(batch_id=pdpj).one()
    row = PdpjRow(
        review_id=review.id,
        source_record_id=pdpj_record.id,
        row_number=2,
        original_fields={},
        current_fields={},
        existence="found",
    )
    db.add(row)
    db.flush()
    legacy_record = db.query(SourceRecord).filter_by(batch_id=legacy).one()
    db.add(
        PdpjRecommendation(
            row_id=row.id,
            source_record_id=legacy_record.id,
            fields={},
            provenance={},
            validation_errors=[],
        )
    )
    db.commit()
    for batch_id in (master, pdpj, legacy):
        detail = client.get(f"/admin/sources/{batch_id}").json()
        assert not detail["can_delete"] and detail["pdpj_count"] == 1
        assert any(
            use["id"] == review.id and use["kind"] == "pdpj"
            for use in detail["dependencies"]
        )
        assert (
            client.post(
                "/admin/sources/delete", json=deletion(client, [batch_id])
            ).status_code
            == 409
        )


def test_snapshot_and_paused_upload_are_protected(secured: Any) -> None:
    client, db = secured
    login(client)
    master = source(client)
    pending = source(client, "pdpj")
    db.add(MasterSnapshot(master_batch_id=master))
    db.commit()
    detail = client.get(f"/admin/sources/{master}").json()
    assert detail["derived_count"] == 1 and not detail["can_delete"]
    token = client.post("/upload/progress").json()["id"]
    progress = UploadProgress(token)
    batch = db.get(UploadBatch, pending)
    progress.claim(
        "batches", [{"id": batch.id, "created_at": batch.created_at.isoformat()}]
    )
    progress.finish("paused")
    assert not client.get(f"/admin/sources/{pending}").json()["can_delete"]
    body = deletion(client, [pending])
    assert client.post("/admin/sources/delete", json=body).status_code == 409
    progress.finish("completed")
    with upload_lock(token) as acquired:
        assert acquired
        assert client.post("/admin/sources/delete", json=body).status_code == 409
    assert db.query(UploadBatch).count() == 2


def test_shared_archive_preserved_until_last_import_is_removed(secured: Any) -> None:
    client, db = secured
    login(client)
    october = source(client, period="2026-10")
    no_period = source(client)
    archive = db.query(UploadFileArchive).one()
    path = archive_path(archive.storage_key)
    assert path.is_file()
    detail = client.get(f"/admin/sources/{no_period}").json()
    assert detail["period"] is None and detail["archive"]["other_batch_ids"] == [
        october
    ]
    first = client.post(
        "/admin/sources/delete",
        json=deletion(client, [no_period], remove_empty_files=True),
    )
    assert first.status_code == 200 and first.json()["deleted_file_ids"] == []
    assert path.is_file() and db.query(UploadBatch).count() == 1
    second = client.post(
        "/admin/sources/delete",
        json=deletion(client, [october], remove_empty_files=True),
    )
    assert second.status_code == 200 and len(second.json()["deleted_file_ids"]) == 1
    assert not path.exists() and db.query(UploadFileArchive).count() == 0


def test_delete_rechecks_password_revision_and_new_dependencies(secured: Any) -> None:
    client, db = secured
    login(client)
    batch_id = source(client)
    body = deletion(client, [batch_id])
    assert (
        client.post(
            "/admin/sources/delete", json={**body, "admin_password": "wrong"}
        ).status_code
        == 403
    )
    batch = db.get(UploadBatch, batch_id)
    batch.period = "2026-11"
    db.commit()
    assert client.post("/admin/sources/delete", json=body).status_code == 409
    fresh = deletion(client, [batch_id])
    db.add(
        ReconciliationProcess(
            process_name="Proses baru", source_batches={"dil": [batch_id]}
        )
    )
    db.commit()
    assert client.post("/admin/sources/delete", json=fresh).status_code == 409
    assert db.query(UploadBatch).count() == 1


def test_legacy_snapshot_records_identify_indirect_process_consumers(
    secured: Any,
) -> None:
    client, db = secured
    login(client)
    original = source(client)
    combined = source(client, "master")
    snapshot = MasterSnapshot(master_batch_id=combined)
    db.add(snapshot)
    db.flush()
    record = db.query(SourceRecord).filter_by(batch_id=original).one()
    db.add(
        MasterSisaRecord(
            snapshot_id=snapshot.id,
            source_record_id=record.id,
            idpel="001",
            latitude=-6.2,
            longitude=106.8,
        )
    )
    db.add(
        ReconciliationProcess(
            process_name="Proses snapshot lama", master_snapshot_id=snapshot.id
        )
    )
    db.commit()
    listed = next(
        item for item in client.get("/admin/sources").json() if item["id"] == original
    )
    assert not listed["can_delete"]
    detail = client.get(f"/admin/sources/{original}").json()
    assert detail["derived_count"] == detail["process_count"] == 1
    assert any(use["label"] == "Proses snapshot lama" for use in detail["dependencies"])
