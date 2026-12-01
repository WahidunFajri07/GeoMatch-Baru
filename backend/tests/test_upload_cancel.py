"""Cancellation removes partial rows, owned archives, and late writes across workers."""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Semaphore
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.upload import SourceRecord, UploadBatch
from app.models.upload_file import UploadFileArchive, UploadSheetImport
from app.modules.upload.archive import archive_path
from app.modules.upload.progress import UploadProgress, cancel_path
from tests import test_upload_pause as pause_tests

file_client = pause_tests.file_client


def test_cancel_preview_deletes_owned_file_and_rejects_late_requests(
    client: TestClient, db_session: Session
) -> None:
    token = client.post("/upload/progress").json()["id"]
    headers = {"X-Upload-Progress": token}
    stored = client.post(
        "/upload/files", headers=headers, files={"file": ("new.csv", b"IDPEL\n001\n")}
    )
    assert stored.status_code == 200
    archive = db_session.get(UploadFileArchive, stored.json()["id"])
    path = archive_path(archive.storage_key)
    assert path.exists()
    for _ in range(2):
        result = client.post(f"/upload/progress/{token}/cancel")
        assert result.status_code == 200
        assert result.json()["status"] == "cancelled"
    assert client.get("/upload/files").json() == []
    assert not path.exists()
    late = client.post(
        "/upload/files", headers=headers, files={"file": ("new.csv", b"IDPEL\n002\n")}
    )
    assert late.status_code == 409
    assert client.get("/upload/files").json() == []
    assert client.post(f"/upload/progress/{token}/resume").status_code == 409
    replacement = client.post(
        "/upload/files", files={"file": ("replacement.csv", b"IDPEL\n002\n")}
    ).json()
    client.post(f"/upload/progress/{token}/cancel").raise_for_status()
    assert client.get("/upload/files").json()[0]["id"] == replacement["id"]


@pytest.mark.parametrize("phase", ["reading", "validating"])
def test_cancel_paused_import_removes_committed_chunks(
    file_client: Any, monkeypatch: Any, phase: str
) -> None:
    from app.modules.upload import ingestion, router

    client, sessions = file_client
    monkeypatch.setattr(ingestion, "IMPORT_CHUNK_ROWS", 2)
    monkeypatch.setattr(router, "IMPORT_CHUNK_ROWS", 2)
    token = client.post("/upload/progress").json()["id"]
    headers = {"X-Upload-Progress": token}
    stored = client.post(
        "/upload/files",
        headers=headers,
        files={"file": ("cancel.csv", b"IDPEL\n001\n002\n003\n004\n005\n")},
    ).json()
    import_url = f"/upload/files/{stored['id']}/import-sheet"
    batch_id = None
    if phase == "validating":
        batch_id = client.post(
            import_url, headers=headers, json={"dataset_type": "dil"}
        ).json()["id"]
    arrived: Queue[int] = Queue()
    permit = Semaphore(0)
    original = UploadProgress.update

    def measured(
        self: UploadProgress, processed: int, total: int | None = None
    ) -> None:
        original(self, processed, total)
        if self.token == token and self.snapshot["phase"] == phase and processed == 2:
            arrived.put(processed)
            assert permit.acquire(timeout=10)

    monkeypatch.setattr(UploadProgress, "update", measured)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            client.post,
            import_url if phase == "reading" else "/upload/confirm-mapping",
            headers=headers,
            json={"dataset_type": "dil"}
            if phase == "reading"
            else {"batch_id": batch_id, "column_mapping": {"idpel": "IDPEL"}},
        )
        try:
            assert arrived.get(timeout=10) == 2
            client.post(f"/upload/progress/{token}/pause").raise_for_status()
            permit.release()
            pause_tests.wait_paused(client, token)
            with sessions() as db:
                assert db.query(SourceRecord).count() > 0
            response = client.post(f"/upload/progress/{token}/cancel")
            assert response.status_code == 200
            assert future.result(timeout=10).status_code == 409
        finally:
            cancel_path(token).touch()
            permit.release()
    assert (
        client.post(f"/upload/progress/{token}/cancel").json()["status"] == "cancelled"
    )
    with sessions() as db:
        assert db.query(UploadBatch).count() == 0
        assert db.query(SourceRecord).count() == 0
        assert db.query(UploadSheetImport).count() == 0
        assert db.query(UploadFileArchive).count() == 0
    assert client.get("/master/dil/summary").json()["total_rows"] == 0


def test_cancel_deduplicated_file_preserves_previous_completed_import(
    client: TestClient, db_session: Session
) -> None:
    content = b"IDPEL\n001\n"
    stored = client.post(
        "/upload/files", files={"file": ("shared.csv", content)}
    ).json()
    batch = client.post(
        f"/upload/files/{stored['id']}/import-sheet", json={"dataset_type": "dil"}
    ).json()
    client.post(
        "/upload/confirm-mapping",
        json={"batch_id": batch["id"], "column_mapping": {"idpel": "IDPEL"}},
    ).raise_for_status()
    token = client.post("/upload/progress").json()["id"]
    headers = {"X-Upload-Progress": token}
    duplicate = client.post(
        "/upload/files", headers=headers, files={"file": ("shared.csv", content)}
    ).json()
    assert duplicate["id"] == stored["id"]
    other = client.post(
        f"/upload/files/{stored['id']}/import-sheet",
        headers=headers,
        json={"dataset_type": "prabayar", "period": "2026-10"},
    ).json()
    client.post(f"/upload/progress/{token}/cancel").raise_for_status()
    db_session.expire_all()
    assert db_session.get(UploadBatch, other["id"]) is None
    assert db_session.get(UploadBatch, batch["id"]) is not None
    assert len(client.get("/upload/files").json()) == 1
    assert client.get("/master/dil/summary").json()["total_rows"] == 1
    assert archive_path(
        db_session.get(UploadFileArchive, stored["id"]).storage_key
    ).exists()


def test_cancel_after_archive_commit_removes_late_response_resources(
    file_client: Any, monkeypatch: Any
) -> None:
    from app.modules.upload import archive

    client, sessions = file_client
    token = client.post("/upload/progress").json()["id"]
    arrived: Queue[bool] = Queue()
    permit = Semaphore(0)
    original = archive.archive_info

    def slow_response(db: Session, item: UploadFileArchive) -> dict:
        arrived.put(True)
        assert permit.acquire(timeout=10)
        return original(db, item)

    monkeypatch.setattr(archive, "archive_info", slow_response)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            client.post,
            "/upload/files",
            headers={"X-Upload-Progress": token},
            files={"file": ("late.csv", b"IDPEL\n001\n")},
        )
        try:
            assert arrived.get(timeout=10)
            with sessions() as db:
                saved = db.query(UploadFileArchive).one()
                path = archive_path(saved.storage_key)
                assert path.exists()
            assert (
                client.post(f"/upload/progress/{token}/cancel").json()["status"]
                == "cancelling"
            )
        finally:
            permit.release()
        assert future.result(timeout=10).status_code == 409
    assert not path.exists()
    with sessions() as db:
        assert db.query(UploadFileArchive).count() == 0


def test_cancel_keeps_owned_archive_if_another_import_uses_it(
    client: TestClient, db_session: Session
) -> None:
    token = client.post("/upload/progress").json()["id"]
    stored = client.post(
        "/upload/files",
        headers={"X-Upload-Progress": token},
        files={"file": ("shared-new.csv", b"IDPEL\n001\n")},
    ).json()
    batch = client.post(
        f"/upload/files/{stored['id']}/import-sheet", json={"dataset_type": "dil"}
    ).json()
    client.post(f"/upload/progress/{token}/cancel").raise_for_status()
    db_session.expire_all()
    assert db_session.get(UploadBatch, batch["id"]) is not None
    assert archive_path(
        db_session.get(UploadFileArchive, stored["id"]).storage_key
    ).is_file()
    assert len(client.get("/upload/files").json()) == 1


def test_cancel_resumed_mapping_before_first_chunk_discards_pending_batch(
    file_client: Any,
) -> None:
    client, sessions = file_client
    batch = client.post(
        "/upload/",
        data={"dataset_type": "dil"},
        files={"file": ("pending.csv", b"IDPEL\n001\n")},
    ).json()
    token = client.post("/upload/progress").json()["id"]
    client.post(f"/upload/progress/{token}/pause").raise_for_status()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            client.post,
            "/upload/confirm-mapping",
            headers={"X-Upload-Progress": token},
            json={"batch_id": batch["id"], "column_mapping": {"idpel": "IDPEL"}},
        )
        pause_tests.wait_paused(client, token)
        client.post(f"/upload/progress/{token}/cancel").raise_for_status()
        assert future.result(timeout=10).status_code == 409
    with sessions() as db:
        assert db.query(UploadBatch).count() == db.query(SourceRecord).count() == 0
