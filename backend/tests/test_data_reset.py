"""Multi-step admin reset must fail closed and retain accounts and security audit."""

from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.dml import Delete

from app.data_maintenance import data_operation, exclusive_reset
from app.database import Base
from app.models.auth import AuthAudit, utcnow
from app.models.correction import CorrectionCheck
from app.models.correction_decision import CorrectionDecision
from app.models.matching import MatchCandidate, ProcessStatus, ReconciliationProcess
from app.models.pdpj import PdpjReview
from app.models.upload import UploadBatch
from app.models.upload_file import UploadFileArchive
from app.models.user import User
from app.modules.data_reset import BUSINESS_TABLES
from app.modules.upload.archive import archive_path
from app.modules.upload.progress import UploadProgress, cancel_path
from tests import test_authentication as auth_tests
from tests.test_authentication import OTHER_PASSWORD, PASSWORD, add_user, login
from tests.test_source_management import source

secured = auth_tests.secured


def review(client: Any) -> dict[str, Any]:
    response = client.get("/admin/sources/reset/preview")
    assert response.status_code == 200, response.text
    return response.json()


def verification_body(preview: dict[str, Any]) -> dict[str, Any]:
    return {
        "fingerprint": preview["fingerprint"],
        "admin_password": PASSWORD,
        "confirmation": "RESET SEMUA DATA",
        "reviewed_sources": True,
        "reviewed_history": True,
        "understands_permanent": True,
    }


def authorize(client: Any) -> dict[str, Any]:
    response = client.post(
        "/admin/sources/reset/verify", json=verification_body(review(client))
    )
    assert response.status_code == 200, response.text
    return response.json()


def execute_body(authorization: dict[str, Any]) -> dict[str, Any]:
    return {
        "verification_id": authorization["verification_id"],
        "code": authorization["code"],
        "confirmed": True,
    }


def test_reset_requires_review_acknowledgements_password_and_final_code(
    secured: Any,
) -> None:
    client, db = secured
    login(client)
    source(client)
    preview = review(client)
    assert preview["sources"][0]["filename"] == "unused.csv"
    assert preview["table_counts"]["upload_batches"] == 1
    assert preview["user_count"] == 1 and preview["preserved"]
    body = verification_body(preview)
    for key in ("reviewed_sources", "reviewed_history", "understands_permanent"):
        assert (
            client.post(
                "/admin/sources/reset/verify", json={**body, key: False}
            ).status_code
            == 422
        )
    assert (
        client.post(
            "/admin/sources/reset/verify", json={**body, "confirmation": "RESET"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/admin/sources/reset/verify", json={**body, "admin_password": "wrong"}
        ).status_code
        == 403
    )
    authorization = authorize(client)
    assert db.query(UploadBatch).count() == 1
    assert (
        client.post(
            "/admin/sources/reset/execute",
            json={**execute_body(authorization), "confirmed": False},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/admin/sources/reset/execute",
            json={**execute_body(authorization), "code": "WRONGCOD"},
        ).status_code
        == 403
    )
    assert db.query(UploadBatch).count() == 1


def test_success_removes_used_business_data_and_files_but_preserves_admin_and_audit(
    secured: Any,
) -> None:
    client, db = secured
    login(client)
    master = source(client)
    pdpj = source(client, "pdpj")
    correction = source(client, "idpel_tidak_ketemu")
    pdpj_review = PdpjReview(
        batch_id=pdpj, master_batch_ids=[master], status="completed"
    )
    db.add(pdpj_review)
    db.flush()
    process = ReconciliationProcess(
        process_name="Proses selesai",
        matching_status=ProcessStatus.COMPLETED,
        target_batch_id=correction,
        source_batches={
            "dil": [master],
            "pdpj": pdpj,
            "pdpj_review_id": pdpj_review.id,
        },
    )
    db.add(process)
    db.flush()
    db.add(
        CorrectionCheck(
            process_id=process.id,
            category="idpel_tidak_ketemu",
            pdpj_review_id=pdpj_review.id,
        )
    )
    db.flush()
    record = (
        db.query(Base.metadata.tables["source_records"])
        .filter_by(batch_id=correction)
        .first()
    )
    db.add(
        CorrectionDecision(
            process_id=process.id,
            target_record_id=record.id,
            generation=1,
            revision=1,
            request_key="decision-reset",
            actor="admin",
            reason="Tinjauan",
            target_fields={},
            candidate={},
        )
    )
    db.commit()
    assert not client.get(f"/admin/sources/{master}").json()["can_delete"]
    paths = [archive_path(item.storage_key) for item in db.query(UploadFileArchive)]
    token = client.post("/upload/progress").json()["id"]
    tracker = UploadProgress(token)
    tracker.finish("completed")
    authorization = authorize(client)
    result = client.post(
        "/admin/sources/reset/execute", json=execute_body(authorization)
    )
    assert result.status_code == 200, result.text
    assert result.json()["deleted_counts"]["upload_batches"] == 3
    assert result.json()["deleted_counts"]["correction_decisions"] == 1
    for name in BUSINESS_TABLES:
        assert db.query(Base.metadata.tables[name]).count() == 0, name
    assert all(not path.exists() for path in paths)
    assert db.query(User).count() == 1
    assert client.get("/auth/me").json()["role"] == "admin"
    assert db.query(AuthAudit).filter_by(action="data_reset_completed").count() == 1
    authorized = db.get(AuthAudit, authorization["verification_id"])
    assert authorized.details["consumed"] and authorization["code"] not in str(
        authorized.details
    )
    assert cancel_path(token).exists()
    assert (
        client.post(
            "/admin/sources/reset/execute", json=execute_body(authorization)
        ).status_code
        == 409
    )


@pytest.mark.parametrize("change_stage", ["before_verify", "before_execute"])
def test_data_changed_since_review_requires_new_review_and_never_partially_deletes(
    secured: Any, change_stage: str
) -> None:
    client, db = secured
    login(client)
    source(client)
    preview = review(client)
    authorization = authorize(client) if change_stage == "before_execute" else None
    source(client, "pdpj")
    response = (
        client.post("/admin/sources/reset/execute", json=execute_body(authorization))
        if authorization
        else client.post("/admin/sources/reset/verify", json=verification_body(preview))
    )
    assert response.status_code == 409, response.text
    assert db.query(UploadBatch).count() == 2
    assert db.query(AuthAudit).filter_by(action="data_reset_completed").count() == 0


def test_expired_or_other_session_verification_cannot_reset_data(secured: Any) -> None:
    client, db = secured
    login(client)
    source(client)
    authorization = authorize(client)
    row = db.get(AuthAudit, authorization["verification_id"])
    row.details = {
        **row.details,
        "expires_at": (utcnow() - timedelta(minutes=1)).isoformat(),
    }
    db.commit()
    assert (
        client.post(
            "/admin/sources/reset/execute", json=execute_body(authorization)
        ).status_code
        == 409
    )
    fresh = authorize(client)
    login(client)  # Rotates the browser session even for the same admin.
    assert (
        client.post(
            "/admin/sources/reset/execute", json=execute_body(fresh)
        ).status_code
        == 409
    )
    assert db.query(UploadBatch).count() == 1


@pytest.mark.parametrize("role", ["analis", "auditor"])
def test_only_admin_can_review_verify_and_execute_reset(
    secured: Any, role: str
) -> None:
    client, db = secured
    assert client.get("/admin/sources/reset/preview").status_code == 401
    login(client)
    source(client)
    authorization = authorize(client)
    add_user(client, username=role, role=role)
    client.post("/auth/logout")
    login(client, username=role, password=OTHER_PASSWORD)
    assert client.get("/admin/sources/reset/preview").status_code == 403
    assert (
        client.post(
            "/admin/sources/reset/verify",
            json=verification_body({"fingerprint": "a" * 64}),
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/admin/sources/reset/execute", json=execute_body(authorization)
        ).status_code
        == 403
    )
    assert db.query(UploadBatch).count() == 1


def test_active_data_operations_block_reset_and_reset_blocks_new_mutations(
    secured: Any,
) -> None:
    client, db = secured
    login(client)
    source(client)
    authorization = authorize(client)
    with data_operation():
        response = client.post(
            "/admin/sources/reset/execute", json=execute_body(authorization)
        )
        assert response.status_code == 409, response.text
    with exclusive_reset():
        blocked = client.post(
            "/upload/files", files={"file": ("blocked.csv", b"IDPEL\n002\n")}
        )
        assert blocked.status_code == 409 and "Reset" in blocked.json()["detail"]
    assert db.query(UploadBatch).count() == 1
    assert (
        client.post(
            "/admin/sources/reset/execute", json=execute_body(authorization)
        ).status_code
        == 200
    )


def test_paused_upload_and_empty_database_cannot_be_authorized(secured: Any) -> None:
    client, db = secured
    login(client)
    assert not review(client)["can_reset"]
    batch_id = source(client)
    token = client.post("/upload/progress").json()["id"]
    batch = db.get(UploadBatch, batch_id)
    tracker = UploadProgress(token)
    tracker.claim(
        "batches", [{"id": batch_id, "created_at": batch.created_at.isoformat()}]
    )
    tracker.finish("paused")
    preview = review(client)
    assert not preview["can_reset"] and "unggahan" in " ".join(
        preview["blocked_reasons"]
    )
    assert (
        client.post(
            "/admin/sources/reset/verify", json=verification_body(preview)
        ).status_code
        == 409
    )
    assert db.query(UploadBatch).count() == 1


def test_edit_with_unchanged_counts_invalidates_the_reset_review(secured: Any) -> None:
    client, db = secured
    login(client)
    source(client)
    process = ReconciliationProcess(
        process_name="Proses lama",
        current_generation=1,
        matching_status=ProcessStatus.COMPLETED,
    )
    db.add(process)
    db.flush()
    candidate = MatchCandidate(
        process_id=process.id,
        generation=1,
        target_ref="Titik uji",
        target_lat=-6.2,
        target_lon=106.8,
        candidate_idpel="001",
        candidate_lat=-6.2,
        candidate_lon=106.8,
        distance_meters=0,
        rank=1,
    )
    db.add(candidate)
    db.commit()
    before = review(client)
    authorization = authorize(client)
    changed = client.post(
        f"/process/candidates/{candidate.id}/decision", json={"is_accepted": 1}
    )
    assert changed.status_code == 200, changed.text
    after = review(client)
    assert before["table_counts"] == after["table_counts"]
    assert before["fingerprint"] != after["fingerprint"]
    assert (
        client.post(
            "/admin/sources/reset/execute", json=execute_body(authorization)
        ).status_code
        == 409
    )
    assert db.query(UploadBatch).count() == 1


def test_reset_rolls_back_every_table_when_a_delete_fails(
    secured: Any, monkeypatch: Any
) -> None:
    client, db = secured
    login(client)
    source(client)
    authorization = authorize(client)
    original = db.execute

    def fail_source_delete(statement: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(statement, Delete) and statement.table.name == "source_records":
            raise SQLAlchemyError("Private SQL failure")
        return original(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", fail_source_delete)
    response = client.post(
        "/admin/sources/reset/execute", json=execute_body(authorization)
    )
    assert response.status_code == 500 and "Private SQL" not in response.text
    assert db.query(UploadBatch).count() == 1
    assert db.query(Base.metadata.tables["upload_sheet_imports"]).count() == 1
    assert db.query(Base.metadata.tables["source_records"]).count() == 1
    assert not db.get(AuthAudit, authorization["verification_id"]).details["consumed"]
    assert db.query(AuthAudit).filter_by(action="data_reset_completed").count() == 0


def test_admin_revoked_after_authentication_is_rechecked_before_reset(
    secured: Any, monkeypatch: Any
) -> None:
    from app.modules import data_reset

    client, db = secured
    login(client)
    source(client)
    authorization = authorize(client)
    original = data_reset.exclusive_reset

    @contextmanager
    def revoke_before_reset():
        with original():
            account = db.query(User).filter_by(username="admin").one()
            account.is_active = False
            db.commit()
            yield

    monkeypatch.setattr(data_reset, "exclusive_reset", revoke_before_reset)
    response = client.post(
        "/admin/sources/reset/execute", json=execute_body(authorization)
    )
    assert response.status_code == 401
    assert db.query(UploadBatch).count() == 1
    assert not db.get(AuthAudit, authorization["verification_id"]).details["consumed"]


def test_reset_scope_contains_all_business_tables_and_excludes_security() -> None:
    preserved = {name for name in Base.metadata.tables if name.startswith("auth_")} | {
        "users",
        "app_schema_state",
    }
    assert set(BUSINESS_TABLES) == set(Base.metadata.tables) - preserved
