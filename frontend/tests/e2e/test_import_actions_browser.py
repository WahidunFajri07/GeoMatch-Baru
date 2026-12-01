"""All upload categories expose mapping actions and recover from summary sheets."""

from io import BytesIO

import httpx
import pytest
from openpyxl import Workbook
from playwright.sync_api import Page, expect

KINDS = ["prabayar", "pascabayar", "dil", "pdpj", "idpel_tidak_ketemu", "idpel_kosong"]


@pytest.mark.parametrize(
    "path, source_label",
    [
        ("/pdpj", "Berkas PDPJ"),
        ("/koreksi/idpel-tidak-ketemu", "Berkas koreksi"),
        ("/koreksi/idpel-kosong", "Berkas koreksi"),
    ],
)
def test_empty_workspace_does_not_show_completed_import(
    page: Page, path: str, source_label: str
) -> None:
    page.goto(path)
    expect(page.get_by_label(source_label, exact=True)).to_have_value("")
    expect(page.get_by_role("list", name="Tahapan impor selesai", exact=True)).to_have_count(0)


def open_import(page: Page, kind: str) -> str:
    if kind in {"prabayar", "pascabayar", "dil"}:
        page.goto(f"/master/{kind}")
        page.get_by_role("button", name="Unggah berkas", exact=True).click()
        return "Simpan dan validasi master"
    if kind == "pdpj":
        page.goto("/pdpj")
        page.get_by_role("button", name="Unggah PDPJ", exact=True).click()
        return "Simpan dan validasi PDPJ"
    page.goto("/koreksi/" + kind.replace("_", "-"))
    page.get_by_role("button", name="Unggah data koreksi", exact=True).click()
    return "Simpan dan validasi data koreksi"


@pytest.mark.parametrize("kind", KINDS)
def test_mapping_action_focuses_missing_column_and_save_requires_explicit_click(
    page: Page, servers: tuple[str, str], kind: str, tmp_path
) -> None:
    save_label = open_import(page, kind)
    if kind == "prabayar":
        page.set_viewport_size({"width": 390, "height": 844})
    empty_id = kind == "idpel_kosong"
    content = (
        "NAMA,LAT,LON,ID_TITIK\nPelanggan A,-6.2,106.8,TITIK-A\n"
        if empty_id
        else "Nomor Langganan,NAMA,LAT,LON\n001,Pelanggan A,-6.2,106.8\n"
    )
    page.locator("input[type=file]").set_input_files(
        {"name": "kolom-manual.csv", "mimeType": "text/csv", "buffer": content.encode()}
    )
    save = page.get_by_role("button", name=save_label, exact=True)
    idpel = page.get_by_label("Kolom IDPEL", exact=True)
    expect(idpel).to_be_visible()
    if not empty_id:
        expect(save).to_be_disabled()
        expect(idpel).to_have_attribute("aria-invalid", "true")
        expect(page.get_by_text("Pemetaan belum lengkap", exact=True)).to_be_visible()
        expect(save).to_have_accessible_description(
            "Belum dapat menyimpan: kolom IDPEL wajib dipetakan."
        )
        page.screenshot(path=tmp_path / "mapping-required.png", full_page=True)
        page.get_by_role(
            "button", name="Pemetaan kolom: Lengkapi pemetaan", exact=True
        ).click()
        expect(idpel).to_be_focused()
        idpel.select_option("Nomor Langganan")
    else:
        expect(idpel).to_have_value("")
    expect(save).to_be_enabled()
    expect(page.get_by_text("Pemetaan siap", exact=True)).to_be_visible()
    page.get_by_role(
        "button", name="Pemetaan kolom: Periksa pemetaan", exact=True
    ).click()
    expect(
        page.get_by_role("heading", name="Pemetaan kolom", exact=True)
    ).to_be_focused()
    page.get_by_role("button", name="Lanjut ke simpan", exact=True).click()
    expect(save).to_be_focused()
    assert httpx.get(servers[1] + "/upload/batches").json() == []
    page.screenshot(path=tmp_path / "ready-to-save.png", full_page=True)
    save.click()
    expect(
        page.get_by_role("list", name="Tahapan impor selesai", exact=True)
    ).to_be_visible(timeout=20000)
    batches = httpx.get(servers[1] + "/upload/batches").json()
    assert len(batches) == 1 and batches[0]["dataset_type"] == kind
    assert batches[0]["status"] == "completed"


@pytest.mark.parametrize("kind", KINDS)
def test_pivot_sheet_offers_active_sheet_change_without_importing_summary(
    page: Page, servers: tuple[str, str], kind: str, tmp_path
) -> None:
    save_label = open_import(page, kind)
    book = Workbook()
    book.active.title = "Ringkasan"
    book.active.append(["Row Labels", "Count of objectid"])
    book.active.append(["53311 GD AGJA", 8])
    detail = book.create_sheet("Pelanggan")
    detail.append(["IDPEL", "NAMA", "LAT", "LON"])
    detail.append(
        [None if kind == "idpel_kosong" else "001", "Pelanggan A", -6.2, 106.8]
    )
    stream = BytesIO()
    book.save(stream)
    page.locator("input[type=file]").set_input_files(
        {
            "name": "ringkasan-dan-data.xlsx",
            "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "buffer": stream.getvalue(),
        }
    )
    selector = page.get_by_label("Sheet yang diimpor", exact=True)
    expect(selector).to_be_enabled()
    expect(selector).to_have_value("")
    assert httpx.get(servers[1] + "/upload/files").json() == []
    selector.select_option("Ringkasan")
    action = page.get_by_role(
        "button", name="Pemetaan kolom: Pilih sheet lain", exact=True
    )
    expect(action).to_be_visible()
    save = page.get_by_role("button", name=save_label, exact=True)
    expect(save).to_be_disabled()
    expect(
        page.get_by_text("Pilih sheet berisi data pelanggan", exact=True)
    ).to_be_visible()
    expect(page.get_by_label("Kolom IDPEL", exact=True)).to_be_disabled()
    assert httpx.get(servers[1] + "/upload/batches").json() == []
    page.screenshot(path=tmp_path / "pivot-recovery.png", full_page=True)
    action.click()
    expect(selector).to_be_focused()
    selector.select_option("Pelanggan")
    expect(save).to_be_enabled()
    expect(page.get_by_text("Pelanggan A", exact=True)).to_be_visible()
    assert httpx.get(servers[1] + "/upload/batches").json() == []
    assert len(httpx.get(servers[1] + "/upload/files").json()) == 1
    save.click()
    expect(
        page.get_by_role("list", name="Tahapan impor selesai", exact=True)
    ).to_be_visible(timeout=20000)
    batches = httpx.get(servers[1] + "/upload/batches").json()
    assert len(batches) == 1
    stored = httpx.get(servers[1] + "/upload/files").json()
    assert len(stored[0]["imports"]) == 1
    assert stored[0]["imports"][0]["source_sheet"] == "Pelanggan"
    assert batches[0]["dataset_type"] == kind and batches[0]["total_rows"] == 1


def test_csv_summary_offers_change_file_action(
    page: Page, servers: tuple[str, str]
) -> None:
    save_label = open_import(page, "idpel_kosong")
    picker = page.locator("input[type=file]")
    picker.set_input_files(
        {
            "name": "pivot.csv",
            "mimeType": "text/csv",
            "buffer": b"Row Labels,Count of objectid\nGardu A,8\n",
        }
    )
    page.get_by_role("button", name="Pemetaan kolom: Ganti berkas", exact=True).click()
    expect(picker).to_be_focused()
    save = page.get_by_role("button", name=save_label, exact=True)
    expect(save).to_be_disabled()
    assert httpx.get(servers[1] + "/upload/batches").json() == []
    picker.set_input_files(
        {
            "name": "pelanggan.csv",
            "mimeType": "text/csv",
            "buffer": b"NAMA,LAT,LON\nPelanggan A,-6.2,106.8\n",
        }
    )
    expect(save).to_be_enabled()
    assert httpx.get(servers[1] + "/upload/batches").json() == []
    save.click()
    expect(
        page.get_by_role("list", name="Tahapan impor selesai", exact=True)
    ).to_be_visible(timeout=20000)
    batches = httpx.get(servers[1] + "/upload/batches").json()
    assert len(batches) == 1 and batches[0]["filename"] == "pelanggan.csv"
