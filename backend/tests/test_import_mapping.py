"""Summary tables cannot become customer datasets through mapping confirmation."""

import pytest
from fastapi.testclient import TestClient

from app.models.upload import DatasetType
from app.modules.upload.normalization import validate_mapping


@pytest.mark.parametrize(
    "kind",
    ["prabayar", "pascabayar", "dil", "pdpj", "idpel_tidak_ketemu", "idpel_kosong"],
)
def test_summary_cannot_be_activated_even_with_explicit_mapping(
    client: TestClient, kind: str
) -> None:
    archive = client.post(
        "/upload/files",
        files={"file": ("ringkasan.csv", b"Row Labels,Count of objectid\nGardu A,8\n")},
    )
    assert archive.status_code == 200, archive.text
    imported = client.post(
        f"/upload/files/{archive.json()['id']}/import-sheet",
        json={"dataset_type": kind},
    )
    assert imported.status_code == 200, imported.text
    response = client.post(
        "/upload/confirm-mapping",
        json={
            "batch_id": imported.json()["id"],
            "column_mapping": {"idpel": "Row Labels"},
        },
    )
    assert response.status_code == 422
    assert "ringkasan pivot" in response.json()["detail"]
    history = client.get("/upload/files").json()
    assert history[0]["imports"][0]["status"] == "needs_mapping"


@pytest.mark.parametrize(
    "headers, mapping, kind",
    [
        ({"Nomor Langganan", "NAMA"}, {"idpel": "Nomor Langganan"}, DatasetType.DIL),
        ({"NAMA", "LAT", "LON"}, {}, DatasetType.IDPEL_KOSONG),
        ({"Row Labels", "Count of objectid", "IDPEL"}, {}, DatasetType.PRABAYAR),
        ({"Row Labels", "Referensi"}, {"idpel": "Referensi"}, DatasetType.PDPJ),
    ],
)
def test_custom_headers_and_empty_id_category_remain_supported(
    headers: set[str], mapping: dict[str, str], kind: DatasetType
) -> None:
    validate_mapping(mapping, headers, kind)


def test_localized_pivot_summary_is_rejected() -> None:
    with pytest.raises(ValueError, match="ringkasan pivot"):
        validate_mapping(
            {}, {"Label Baris", "Jumlah dari objectid"}, DatasetType.IDPEL_KOSONG
        )
