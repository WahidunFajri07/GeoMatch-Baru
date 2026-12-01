"""Pause reaches a busy server immediately and leaves cancellation available."""

from pathlib import Path
from time import monotonic

import httpx
import pytest
from playwright.sync_api import Page, expect

import test_refresh_activity_browser as controls
from test_corrections_browser import prepare, upload

activity_files = controls.activity_files
servers = controls.servers


@pytest.mark.parametrize("cancel_after_pause", [False, True])
def test_pause_acknowledges_while_working_and_survives_reload(
    page: Page, servers: tuple[str, str], activity_files: Path, cancel_after_pause: bool
) -> None:
    for name in ("block", "entered", "release"):
        (activity_files / name).unlink(missing_ok=True)
    api = servers[1]
    review = prepare(api, candidates=2)
    batch = upload(api, "idpel_tidak_ketemu", "IDPEL,LAT,LON\n" + "999,-6.2,106.8\n" * 205)
    result = httpx.post(f"{api}/corrections/idpel_tidak_ketemu/checks", json={"batch_id": batch, "pdpj_review_id": review, "radius_meters": 10, "actor": "Petugas", "request_key": f"pause_browser_{cancel_after_pause}", "incremental": True})
    result.raise_for_status()
    check = result.json()
    base = f"{api}/corrections/idpel_tidak_ketemu/checks/{check['process_id']}"
    run = check["latest_run"]
    prepared = httpx.post(base + "/advance", json={"run_id": run["id"], "revision": run["processing"]["revision"]})
    prepared.raise_for_status()
    page.goto(f"/koreksi/idpel-tidak-ketemu?batch_id={batch}&process_id={check['process_id']}")
    expect(page.get_by_role("heading", name="Data Koreksi", exact=True)).to_be_visible()
    progress = page.get_by_role("region", name="Progres pemeriksaan koreksi", exact=True)
    (activity_files / "block").write_text("correction_matching")
    try:
        progress.get_by_role("button", name="Lanjutkan pemeriksaan koreksi", exact=True).click()
        deadline = monotonic() + 10
        while not (activity_files / "entered").exists() and monotonic() < deadline:
            page.wait_for_timeout(20)
        assert (activity_files / "entered").exists()
        with page.expect_response(lambda response: response.url.endswith("/pause") and response.ok):
            progress.get_by_role("button", name="Hentikan sementara koreksi", exact=True).click()
        expect(progress.get_by_role("status")).to_contain_text("Permintaan jeda diterima")
        expect(progress.get_by_role("button", name="Batalkan pemeriksaan", exact=True)).to_be_enabled()
        snapshot = httpx.get(base + "/progress").json()
        assert snapshot["pause_requested"] and snapshot["activity"]["active"]
        assert snapshot["processing"]["processed_rows"] == 0
        page.reload()
        expect(page.get_by_role("heading", name="Data Koreksi", exact=True)).to_be_visible()
        expect(progress.get_by_role("status")).to_contain_text("Permintaan jeda diterima")
        expect(progress.get_by_role("button", name="Batalkan pemeriksaan", exact=True)).to_be_enabled()
        expect(progress.get_by_role("button", name="Lanjutkan pemeriksaan koreksi", exact=True)).to_have_count(0)
        if cancel_after_pause:
            page.once("dialog", lambda dialog: dialog.accept())
            progress.get_by_role("button", name="Batalkan pemeriksaan", exact=True).click()
            deadline = monotonic() + 5
            while monotonic() < deadline:
                if httpx.get(base + "/progress").json()["cancellation_requested"]:
                    break
                page.wait_for_timeout(20)
            else:
                pytest.fail("Cancel must reach the server before work is released")
    finally:
        (activity_files / "release").write_text("release")
    if cancel_after_pause:
        expect(progress.get_by_role("heading", name="Pemeriksaan dibatalkan", exact=True)).to_be_visible(timeout=15000)
    else:
        expect(progress.get_by_role("status")).to_have_text("Proses dijeda · siap dilanjutkan", timeout=15000)
        expect(progress.get_by_role("button", name="Lanjutkan pemeriksaan koreksi", exact=True)).to_be_enabled()
        assert httpx.get(base + "/progress").json()["processing"]["processed_rows"] == 1
