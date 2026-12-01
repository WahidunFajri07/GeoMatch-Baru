"""User management keeps the list in place while editing an account in a drawer."""

from pathlib import Path

import httpx
from playwright.sync_api import Page, Route, expect

from conftest import TEST_PASSWORD


def test_admin_drawer_edit_filters_and_responsive_layout(
    page: Page, authenticated_api: httpx.Client, tmp_path: Path
) -> None:
    created = authenticated_api.post("/admin/users", json={
        "username": "layout-analis", "role": "analis",
        "password": "Password browser layout 2026!", "admin_password": TEST_PASSWORD,
    })
    created.raise_for_status()
    account = created.json()
    page.goto("/admin")
    table = page.get_by_role("table")
    expect(table).to_contain_text("layout-analis")
    before = table.bounding_box()
    page.screenshot(path=tmp_path / "admin-desktop.png")
    add = page.get_by_role("button", name="Tambah pengguna", exact=True)
    add.click()
    drawer = page.get_by_role("dialog", name="Tambah pengguna", exact=True)
    form = drawer.get_by_role("region", name="Tambah pengguna", exact=True)
    expect(form.get_by_label("Username", exact=True)).to_have_value("")
    expect(form).to_contain_text("Identitas dan akses")
    expect(form).to_contain_text("Konfirmasi administrator")
    drawer.screenshot(path=tmp_path / "admin-panel-desktop.png")
    # Opening the editor must not push the list below an inline form.
    after = table.bounding_box()
    assert before is not None and after is not None
    assert abs(before["y"] - after["y"]) < 1
    bounds = drawer.bounding_box()
    assert bounds is not None and bounds["x"] > 0
    assert bounds["x"] + bounds["width"] <= page.viewport_size["width"] + 1
    page.screenshot(path=tmp_path / "admin-add-desktop.png")
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)
    expect(add).to_be_focused()

    edit = page.get_by_role("button", name="Ubah pengguna layout-analis", exact=True)
    edit.click()
    editor = page.get_by_role("dialog", name="Kelola akses pengguna", exact=True)
    expect(editor.get_by_label("Username", exact=True)).to_have_attribute("readonly", "")
    editor.get_by_label("Peran", exact=True).select_option("auditor")
    expect(editor).to_contain_text("Melihat dan mengunduh data tanpa mengubah hasil rekonsiliasi.")
    editor.get_by_role("checkbox", name="Akun aktif", exact=True).uncheck()
    expect(editor).to_contain_text("Pengguna tidak dapat masuk ke aplikasi.")
    # Changing role/status does not require resetting the user's password.
    expect(editor.get_by_label("Password baru (opsional)", exact=True)).to_have_value("")
    editor.get_by_label("Password admin Anda", exact=True).fill(TEST_PASSWORD)
    requests: list[Route] = []
    page.route("**/api/admin/users/" + account["id"], lambda route: requests.append(route))
    editor.get_by_role("button", name="Simpan perubahan pengguna", exact=True).click()
    expect(editor.get_by_role("button", name="Tutup formulir pengguna", exact=True)).to_be_disabled()
    page.keyboard.press("Escape")
    expect(editor).to_be_visible()
    expect(editor).not_to_have_attribute("data-closing", "true")
    assert requests
    requests[0].continue_()
    expect(editor).to_have_count(0)
    expect(page.get_by_role("status").filter(has_text="Pengguna berhasil disimpan.")).to_be_visible()
    page.get_by_label("Filter status pengguna", exact=True).select_option("inactive")
    page.get_by_label("Cari pengguna", exact=True).fill("LAYOUT")
    expect(table.get_by_role("row")).to_have_count(2)
    expect(table).to_contain_text("layout-analis")
    expect(table).to_contain_text("Auditor (baca saja)")
    expect(table).to_contain_text("Nonaktif")
    page.get_by_label("Filter status pengguna", exact=True).select_option("active")
    expect(page.get_by_text("Tidak ada pengguna sesuai pencarian.", exact=True)).to_be_visible()

    page.set_viewport_size({"width": 390, "height": 844})
    add.click()
    expect(drawer).to_be_visible()
    assert drawer.evaluate("element => element.scrollWidth <= element.clientWidth")
    drawer.screenshot(path=tmp_path / "admin-panel-mobile.png")
    page.screenshot(path=tmp_path / "admin-add-mobile.png")
    drawer.get_by_role("button", name="Batal", exact=True).click()
    expect(drawer).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
