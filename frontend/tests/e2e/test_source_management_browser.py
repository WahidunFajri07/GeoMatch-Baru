"""Admin source inventory, dependency details, and explicit selective deletion."""

from pathlib import Path

import httpx
import pytest
from conftest import TEST_PASSWORD
from playwright.sync_api import Page, expect


def upload(api: str, kind: str, filename: str, period: str | None = None) -> int:
    content = f"IDPEL,NAMA,LAT,LON\n{' ' if kind == 'idpel_kosong' else '001'},{filename},-6.2,106.8\n".encode()
    archive = httpx.post(api + "/upload/files", files={"file": (filename, content)})
    archive.raise_for_status()
    imported = httpx.post(
        f"{api}/upload/files/{archive.json()['id']}/import-sheet",
        json={"dataset_type": kind, "period": period},
    )
    imported.raise_for_status()
    batch_id = imported.json()["id"]
    if imported.json()["status"] != "completed":
        httpx.post(
            api + "/upload/confirm-mapping",
            json={"batch_id": batch_id, "column_mapping": {"idpel": "IDPEL"}},
        ).raise_for_status()
    return batch_id


@pytest.mark.parametrize("width", [1440, 390])
def test_bulk_delete_previews_rows_requires_admin_password_and_refreshes_inventory(
    page: Page, servers: tuple[str, str], tmp_path: Path, width: int
) -> None:
    api = servers[1]
    upload(api, "dil", "master-unused.csv")
    upload(api, "pdpj", "pdpj-unused.csv")
    upload(api, "idpel_kosong", "koreksi-unused.csv")
    page.set_viewport_size({"width": width, "height": 1000})
    page.goto("/admin/sources")
    expect(
        page.get_by_role("heading", name="Pengelolaan Sumber", exact=True)
    ).to_be_visible()
    table = page.get_by_role("table")
    expect(table.get_by_role("row")).to_have_count(4)
    expect(page.get_by_label("Ringkasan sumber tersimpan")).to_contain_text(
        "Dapat dihapus3"
    )
    page.get_by_label(
        "Pilih sumber yang dapat dihapus pada hasil filter", exact=True
    ).check()
    page.get_by_role("button", name="Hapus pilihan", exact=True).click()
    dialog = page.get_by_role(
        "dialog", name="Konfirmasi penghapusan sumber", exact=True
    )
    expect(dialog.get_by_text("Tidak ditemukan penggunaan", exact=True)).to_have_count(
        3
    )
    expect(
        dialog.get_by_role("button", name="Hapus permanen", exact=True)
    ).to_be_disabled()
    assert len(httpx.get(api + "/upload/batches").json()) == 3
    dialog.get_by_label("Hapus juga berkas asli", exact=False).check()
    confirmation = dialog.get_by_label(
        "Saya memahami 3 sumber dan 3 baris", exact=False
    )
    confirmation.check()
    dialog.get_by_label("Password admin Anda", exact=True).fill("wrong")
    dialog.get_by_role("button", name="Hapus permanen", exact=True).click()
    expect(dialog.get_by_role("alert")).to_contain_text("Password admin tidak sesuai")
    assert len(httpx.get(api + "/upload/batches").json()) == 3
    expect(confirmation).to_be_enabled()
    confirmation.check()
    dialog.get_by_label("Password admin Anda", exact=True).fill(TEST_PASSWORD)
    dialog.screenshot(path=tmp_path / "delete-preview.png")
    dialog.get_by_role("button", name="Hapus permanen", exact=True).click()
    expect(dialog).to_have_count(0)
    expect(
        page.get_by_text("3 sumber dan 3 baris berhasil dihapus.", exact=True)
    ).to_be_visible()
    assert httpx.get(api + "/upload/batches").json() == []
    assert httpx.get(api + "/upload/files").json() == []
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_usage_detail_names_pdpj_and_protects_both_inputs(
    page: Page, servers: tuple[str, str], tmp_path: Path
) -> None:
    api = servers[1]
    master = upload(api, "dil", "master-used.csv")
    pdpj = upload(api, "pdpj", "pdpj-used.csv")
    review = httpx.post(
        api + "/pdpj/reviews",
        json={"batch_id": pdpj, "master_batch_ids": [master], "actor": "Admin"},
    )
    review.raise_for_status()
    page.goto("/admin/sources")
    expect(page.get_by_label(f"Pilih sumber #{master}", exact=True)).to_be_disabled()
    expect(page.get_by_label(f"Pilih sumber #{pdpj}", exact=True)).to_be_disabled()
    page.get_by_role("row").filter(has_text="master-used.csv").click()
    detail = page.get_by_role("dialog", name="Detail penggunaan sumber", exact=True)
    expect(
        detail.get_by_text("Sumber dilindungi dari penghapusan", exact=True)
    ).to_be_visible()
    expect(
        detail.get_by_text(f"Pemeriksaan PDPJ #{review.json()['id']}", exact=True)
    ).to_be_visible()
    expect(detail.get_by_label("Jumlah penggunaan sumber")).to_contain_text(
        "Pemeriksaan PDPJ1"
    )
    expect(
        detail.get_by_role("button", name=f"Hapus sumber #{master}", exact=True)
    ).to_be_disabled()
    detail.screenshot(path=tmp_path / "protected-source.png")


def test_sheet_and_period_are_distinct_and_shared_archive_survives_delete(
    page: Page, servers: tuple[str, str]
) -> None:
    api = servers[1]
    october = upload(api, "idpel_tidak_ketemu", "same-source.csv", "2026-10")
    no_period = upload(api, "idpel_tidak_ketemu", "same-source.csv")
    page.goto("/admin/sources")
    expect(page.get_by_role("table").get_by_role("row")).to_have_count(3)
    page.get_by_label("Jenis sumber", exact=True).select_option("koreksi")
    page.get_by_label("Cari sumber", exact=True).fill("2026-10")
    expect(page.get_by_role("table").get_by_role("row")).to_have_count(2)
    page.get_by_label("Cari sumber", exact=True).fill("")
    page.get_by_role("row").filter(has_text=f"#{no_period} · same-source.csv").click()
    detail = page.get_by_role("dialog", name="Detail penggunaan sumber", exact=True)
    detail.get_by_role("button", name=f"Hapus sumber #{no_period}", exact=True).click()
    dialog = page.get_by_role(
        "dialog", name="Konfirmasi penghapusan sumber", exact=True
    )
    expect(dialog.get_by_text("Tidak ditemukan penggunaan", exact=True)).to_be_visible()
    dialog.get_by_label("Hapus juga berkas asli", exact=False).check()
    dialog.get_by_label("Saya memahami 1 sumber dan 1 baris", exact=False).check()
    dialog.get_by_label("Password admin Anda", exact=True).fill(TEST_PASSWORD)
    dialog.get_by_role("button", name="Hapus permanen", exact=True).click()
    expect(dialog).to_have_count(0)
    assert [item["id"] for item in httpx.get(api + "/upload/batches").json()] == [
        october
    ]
    assert len(httpx.get(api + "/upload/files").json()) == 1


def test_new_usage_after_confirmation_is_rejected_without_deleting_source(
    page: Page, servers: tuple[str, str]
) -> None:
    api = servers[1]
    master = upload(api, "dil", "late-master.csv")
    pdpj = upload(api, "pdpj", "late-pdpj.csv")
    page.goto("/admin/sources")
    page.get_by_label(f"Pilih sumber #{master}", exact=True).check()
    page.get_by_role("button", name="Hapus pilihan", exact=True).click()
    dialog = page.get_by_role(
        "dialog", name="Konfirmasi penghapusan sumber", exact=True
    )
    expect(dialog.get_by_text("Tidak ditemukan penggunaan", exact=True)).to_be_visible()
    httpx.post(
        api + "/pdpj/reviews",
        json={"batch_id": pdpj, "master_batch_ids": [master], "actor": "Admin"},
    ).raise_for_status()
    dialog.get_by_label("Saya memahami 1 sumber dan 1 baris", exact=False).check()
    dialog.get_by_label("Password admin Anda", exact=True).fill(TEST_PASSWORD)
    dialog.get_by_role("button", name="Hapus permanen", exact=True).click()
    expect(
        dialog.get_by_text("Sebagian sumber masih digunakan.", exact=False)
    ).to_be_visible()
    expect(
        dialog.get_by_role("button", name="Hapus permanen", exact=True)
    ).to_be_disabled()
    assert len(httpx.get(api + "/upload/batches").json()) == 2


@pytest.mark.parametrize("role", ["analis", "auditor"])
def test_non_admin_has_no_source_management_menu_and_direct_page_is_denied(
    page: Page, servers: tuple[str, str], role: str
) -> None:
    username = "sources-" + role
    password = "Source role test password 2026!"
    httpx.post(
        servers[1] + "/admin/users",
        json={
            "username": username,
            "password": password,
            "role": role,
            "admin_password": TEST_PASSWORD,
        },
    ).raise_for_status()
    signed_in = page.context.request.post(
        servers[1] + "/auth/login",
        data={"username": username, "password": password},
        headers={"X-Requested-With": "PLN-GeoMatch"},
    )
    assert signed_in.ok
    page.goto("/admin/sources")
    expect(
        page.get_by_role("heading", name="Akses Ditolak", exact=True)
    ).to_be_visible()
    expect(
        page.get_by_role("link", name="Pengelolaan Sumber", exact=True)
    ).to_have_count(0)
