"""Review status stays consistent across map, results, dashboard, and history."""

import httpx
import pytest
from playwright.sync_api import Page, expect

from test_correction_map_browser import setup_map


@pytest.mark.parametrize("kind,mobile", [("idpel_kosong", False), ("idpel_tidak_ketemu", True)])
def test_review_start_finalize_lock_reopen_and_consistent_status(
    page: Page, servers: tuple[str, str], kind: str, mobile: bool
) -> None:
    if mobile:
        page.set_viewport_size({"width": 390, "height": 844})
    batch, process = setup_map(page, servers[1], kind=kind, count=2)
    review = page.get_by_role("region", name="Peninjauan hasil koreksi", exact=True)
    expect(review.get_by_role("status")).to_have_text("Siap ditinjau")
    review.get_by_role("button", name="Mulai peninjauan", exact=True).click()
    expect(review.get_by_role("status").first).to_have_text("Sedang ditinjau")
    if mobile:
        page.get_by_role("tab", name="Daftar", exact=True).click()
    page.get_by_role("button", name="Pilih target baris 2", exact=True).click()
    candidates = page.get_by_role("region", name="Kandidat target peta", exact=True)
    candidates.get_by_role("button", name="Pilih kandidat 1", exact=True).click()
    detail = page.get_by_role("region", name="Detail target terpilih", exact=True)
    expect(detail).to_contain_text("Pilihan aktif:")
    review.get_by_role("button", name="Selesaikan peninjauan", exact=True).click()
    dialog = page.get_by_role("dialog", name="Selesaikan peninjauan koreksi", exact=True)
    expect(dialog.get_by_text("Pilihan aktif", exact=True).locator("..").locator("dd")).to_have_text("1")
    expect(dialog.get_by_text("Belum ada pilihan", exact=True).locator("..").locator("dd")).to_have_text("2")
    save = dialog.get_by_role("button", name="Konfirmasi selesai ditinjau", exact=True)
    expect(save).to_be_disabled()
    dialog.get_by_role("checkbox", name="Saya telah meninjau hasil, pilihan kandidat, dan bukti sumber.", exact=True).check()
    expect(save).to_be_disabled()
    dialog.get_by_role("checkbox", name="Saya menyetujui penyelesaian dengan 2 baris tanpa pilihan aktif dan menjelaskannya pada catatan.", exact=True).check()
    expect(save).to_be_disabled()
    dialog.get_by_label("Catatan peninjauan", exact=True).fill("Dua baris tanpa pilihan sudah ditinjau dan dicatat untuk tindak lanjut.")
    expect(save).to_be_enabled()
    save.click()
    expect(dialog).to_have_count(0)
    expect(review.get_by_role("status").first).to_have_text("Selesai ditinjau")
    expect(review).to_contain_text("Diselesaikan oleh test-admin")
    expect(detail.get_by_role("button", name="Batalkan pilihan", exact=True)).to_be_disabled()
    expect(candidates.get_by_role("button", name="Pilih kandidat 2", exact=True)).to_be_disabled()
    base = f"{servers[1]}/corrections/{kind}/checks/{process}"
    assert httpx.get(base).json()["review_status"] == "finalized"
    page.goto("/")
    expect(page.get_by_role("heading", name="Dashboard", exact=True)).to_be_visible()
    overview = page.get_by_role("complementary", name="Ikhtisar ruang kerja", exact=True)
    expect(overview.get_by_text("Selesai ditinjau", exact=True).locator("..").locator("..").get_by_text("1", exact=True)).to_be_visible()
    expect(overview.get_by_text("Siap ditinjau", exact=True).locator("..").locator("..").get_by_text("0", exact=True)).to_be_visible()
    page.goto("/history")
    expect(page.get_by_role("heading", name="Riwayat Proses Rekonsiliasi", exact=True)).to_be_visible()
    expect(page.get_by_text("Selesai ditinjau", exact=True).nth(0 if mobile else 1)).to_be_visible()
    page.goto(f"/result?category={kind}&process_id={process}")
    expect(page.get_by_role("heading", name="Hasil Koreksi", exact=True)).to_be_visible()
    expect(review.get_by_role("status").first).to_have_text("Selesai ditinjau")
    review.get_by_role("button", name="Buka kembali peninjauan", exact=True).click()
    reopen = page.get_by_role("dialog", name="Buka kembali peninjauan koreksi", exact=True)
    reopen.get_by_label("Alasan membuka kembali peninjauan", exact=True).fill("Ada bukti sumber baru yang perlu ditinjau kembali.")
    reopen.get_by_role("button", name="Buka kembali peninjauan", exact=True).click()
    expect(reopen).to_have_count(0)
    expect(review.get_by_role("status").first).to_have_text("Sedang ditinjau")
    page.goto(f"/peta-koreksi?category={kind}&batch_id={batch}&process_id={process}")
    expect(page.get_by_role("heading", name="Peta Koreksi", exact=True)).to_be_visible()
    if mobile:
        page.get_by_role("tab", name="Daftar", exact=True).click()
    page.get_by_role("button", name="Pilih target baris 2", exact=True).click()
    page.get_by_label("Alasan perubahan pilihan", exact=True).fill("Periksa ulang kandidat berdasarkan bukti baru.")
    expect(detail.get_by_role("button", name="Batalkan pilihan", exact=True)).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
