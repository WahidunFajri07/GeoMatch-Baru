"""Review first: no destructive request until all reset checks are complete."""

from pathlib import Path

import httpx
import pytest
from conftest import TEST_PASSWORD
from playwright.sync_api import Page, expect
from test_source_management_browser import upload


def open_review(page: Page) -> None:
    page.goto("/admin/sources")
    page.get_by_role("button", name="Reset semua data", exact=True).click()


def review_and_verify(page: Page) -> None:
    dialog = page.get_by_role("dialog", name="Tinjauan reset seluruh data", exact=True)
    expect(
        dialog.get_by_role("button", name="Lanjut verifikasi admin", exact=True)
    ).to_be_disabled()
    dialog.get_by_label("Saya sudah meninjau daftar sumber", exact=False).check()
    dialog.get_by_label("Saya memahami seluruh hasil pemeriksaan", exact=False).check()
    dialog.get_by_role("button", name="Lanjut verifikasi admin", exact=True).click()
    expect(
        dialog.get_by_role("button", name="Verifikasi dan lanjut", exact=True)
    ).to_be_disabled()
    dialog.get_by_label("Saya memahami reset bersifat permanen", exact=False).check()
    dialog.get_by_label("Frasa konfirmasi reset", exact=True).fill("RESET SEMUA DATA")
    dialog.get_by_label("Password admin Anda", exact=True).fill(TEST_PASSWORD)
    dialog.get_by_role("button", name="Verifikasi dan lanjut", exact=True).click()
    expect(
        dialog.get_by_text("Identitas admin berhasil diverifikasi", exact=True)
    ).to_be_visible()


@pytest.mark.parametrize("width", [1440, 390])
def test_full_reset_requires_three_stages_and_preserves_account(
    page: Page, servers: tuple[str, str], tmp_path: Path, width: int
) -> None:
    api = servers[1]
    master = upload(api, "dil", "master-reset.csv")
    pdpj = upload(api, "pdpj", "pdpj-reset.csv")
    upload(api, "idpel_tidak_ketemu", "koreksi-reset.csv")
    httpx.post(
        api + "/pdpj/reviews",
        json={"batch_id": pdpj, "master_batch_ids": [master], "actor": "Admin"},
    ).raise_for_status()
    writes = []
    page.on(
        "request",
        lambda request: (
            writes.append(request.url)
            if request.method == "POST" and "/reset/" in request.url
            else None
        ),
    )
    page.set_viewport_size({"width": width, "height": 1000})
    open_review(page)
    dialog = page.get_by_role("dialog", name="Tinjauan reset seluruh data", exact=True)
    expect(dialog.get_by_label("Ringkasan dampak reset")).to_contain_text("Sumber3")
    dialog.get_by_text("Tinjau daftar 3 sumber", exact=True).click()
    expect(dialog.get_by_text("#1 · master-reset.csv", exact=True)).to_be_visible()
    assert writes == []
    dialog.screenshot(path=tmp_path / "reset-review.png")
    review_and_verify(page)
    assert sum(url.endswith("/verify") for url in writes) == 1
    assert not any(url.endswith("/execute") for url in writes)
    assert len(httpx.get(api + "/upload/batches").json()) == 3
    final = dialog.get_by_role("button", name="Hapus seluruh data sekarang", exact=True)
    expect(final).to_be_disabled()
    dialog.get_by_label("Kode konfirmasi reset", exact=True).fill("WRONGCOD")
    dialog.get_by_label(
        "Saya menyetujui penghapusan seluruh data kerja", exact=False
    ).check()
    expect(final).to_be_disabled()
    code = dialog.get_by_label("Kode reset yang ditampilkan", exact=True).inner_text()
    dialog.get_by_label("Kode konfirmasi reset", exact=True).fill(code)
    expect(final).to_be_enabled()
    dialog.screenshot(path=tmp_path / "reset-final-confirmation.png")
    final.click()
    expect(dialog).to_have_count(0)
    expect(
        page.get_by_text(
            "Seluruh data sumber, pemeriksaan, dan hasil berhasil direset.", exact=True
        )
    ).to_be_visible()
    assert httpx.get(api + "/upload/batches").json() == []
    assert httpx.get(api + "/upload/files").json() == []
    assert httpx.get(api + "/auth/me").json()["role"] == "admin"
    assert sum(url.endswith("/execute") for url in writes) == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="Reset semua data", exact=True).click()
    expect(
        page.get_by_text("Belum ada data kerja yang perlu direset.", exact=True)
    ).to_be_visible()
    expect(
        page.get_by_role("button", name="Lanjut verifikasi admin", exact=True)
    ).to_be_disabled()


def test_closing_after_verification_does_not_delete_any_data(
    page: Page, servers: tuple[str, str]
) -> None:
    upload(servers[1], "dil", "cancel-reset.csv")
    executed = []
    page.on(
        "request",
        lambda request: (
            executed.append(request) if request.url.endswith("/reset/execute") else None
        ),
    )
    open_review(page)
    review_and_verify(page)
    page.get_by_role("button", name="Tutup tinjauan reset", exact=True).click()
    expect(
        page.get_by_role("dialog", name="Tinjauan reset seluruh data", exact=True)
    ).to_have_count(0)
    assert len(httpx.get(servers[1] + "/upload/batches").json()) == 1
    assert not executed


def test_change_after_admin_verification_forces_review_again(
    page: Page, servers: tuple[str, str]
) -> None:
    api = servers[1]
    upload(api, "dil", "old-preview.csv")
    open_review(page)
    review_and_verify(page)
    dialog = page.get_by_role("dialog", name="Tinjauan reset seluruh data", exact=True)
    code = dialog.get_by_label("Kode reset yang ditampilkan", exact=True).inner_text()
    upload(api, "pdpj", "new-after-verification.csv")
    dialog.get_by_label("Kode konfirmasi reset", exact=True).fill(code)
    dialog.get_by_label(
        "Saya menyetujui penghapusan seluruh data kerja", exact=False
    ).check()
    dialog.get_by_role("button", name="Hapus seluruh data sekarang", exact=True).click()
    expect(
        dialog.get_by_text("Data berubah atau masih ada proses aktif.", exact=False)
    ).to_be_visible()
    expect(
        dialog.get_by_role("button", name="Lanjut verifikasi admin", exact=True)
    ).to_be_disabled()
    expect(dialog.get_by_label("Ringkasan dampak reset")).to_contain_text("Sumber2")
    assert len(httpx.get(api + "/upload/batches").json()) == 2


def test_eligible_source_delete_button_stays_enabled_after_window_focus(
    page: Page, servers: tuple[str, str], tmp_path: Path
) -> None:
    batch_id = upload(servers[1], "idpel_tidak_ketemu", "delete-enabled.csv")
    page.goto("/admin/sources")
    page.get_by_role("row").filter(has_text="delete-enabled.csv").click()
    dialog = page.get_by_role("dialog", name="Detail penggunaan sumber", exact=True)
    action = dialog.get_by_role("button", name=f"Hapus sumber #{batch_id}", exact=True)
    expect(
        dialog.get_by_text("Sumber belum digunakan dan dapat dihapus", exact=True)
    ).to_be_visible()
    expect(action).to_be_enabled()
    page.evaluate("window.dispatchEvent(new Event('visibilitychange'))")
    expect(action).to_be_enabled()
    action.scroll_into_view_if_needed()
    dialog.screenshot(path=tmp_path / "source-detail-enabled.png")
    action.click()
    expect(
        page.get_by_role("dialog", name="Konfirmasi penghapusan sumber", exact=True)
    ).to_be_visible()
    assert len(httpx.get(servers[1] + "/upload/batches").json()) == 1
