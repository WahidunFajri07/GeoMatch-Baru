"""The cancel button stops further chunks and remains terminal after reload."""

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

from test_corrections_browser import prepare, upload
from test_processing_progress_browser import captured


@pytest.mark.parametrize("paused", [False, True])
def test_cancel_correction_retains_saved_rows_and_does_not_resume(
    page: Page, servers: tuple[str, str], paused: bool
) -> None:
    api = servers[1]
    review = prepare(api, candidates=2)
    batch = upload(api, "idpel_kosong", "NAMA,LAT,LON\n" + "Target,-6.2,106.8\n" * 205)
    # Start from a durable partial checkpoint to verify saved data survives.
    response = httpx.post(f"{api}/corrections/idpel_kosong/checks", json={"batch_id": batch, "pdpj_review_id": review, "radius_meters": 10, "actor": "Petugas Browser", "request_key": f"cancel_browser_{paused}", "incremental": True})
    response.raise_for_status()
    check = response.json()
    base = f"{api}/corrections/idpel_kosong/checks/{check['process_id']}"
    run = check["latest_run"]
    while run["processing"]["processed_rows"] == 0:
        step = httpx.post(base + "/advance", json={"run_id": run["id"], "revision": run["processing"]["revision"], "chunk_size": 100})
        step.raise_for_status()
        run = step.json()
    if paused:
        httpx.post(base + "/pause", json={"run_id": run["id"]}).raise_for_status()
    page.goto(f"/koreksi/idpel-kosong?batch_id={batch}&process_id={check['process_id']}")
    expect(page.get_by_role("heading", name="Data Koreksi", exact=True)).to_be_visible()
    progress = page.get_by_role("region", name="Progres pemeriksaan koreksi")
    expect(progress.get_by_role("button", name="Batalkan pemeriksaan", exact=True)).to_be_enabled()
    advances: list[Route] = []
    if not paused:
        page.route("**/corrections/*/checks/*/advance", lambda route: advances.append(route))
        progress.get_by_role("button", name="Lanjutkan pemeriksaan koreksi", exact=True).click()
        captured(page, advances)
        expect(progress.get_by_role("button", name="Hentikan sementara koreksi", exact=True)).to_be_enabled()
    # Dismissing the confirmation leaves the run alone.
    page.once("dialog", lambda dialog: dialog.dismiss())
    progress.get_by_role("button", name="Batalkan pemeriksaan", exact=True).click()
    assert httpx.get(base).json()["latest_run"]["status"] == "running"
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(lambda response: response.url.endswith("/cancel") and response.ok):
        progress.get_by_role("button", name="Batalkan pemeriksaan", exact=True).click()
    if advances:
        advances[0].continue_()
    expect(progress.get_by_role("heading", name="Pemeriksaan dibatalkan", exact=True)).to_be_visible()
    expect(progress.get_by_role("button", name="Lanjutkan pemeriksaan koreksi", exact=True)).to_have_count(0)
    expect(page.get_by_role("dialog", name="Pemeriksaan koreksi selesai", exact=True)).to_have_count(0)
    cancelled = httpx.get(base).json()
    assert cancelled["latest_run"]["status"] == "cancelled"
    assert cancelled["latest_run"]["processing"]["processed_rows"] == 100
    assert cancelled["current_generation"] == 0
    page.reload()
    expect(page.get_by_role("heading", name="Data Koreksi", exact=True)).to_be_visible()
    expect(progress.get_by_role("heading", name="Pemeriksaan dibatalkan", exact=True)).to_be_visible()
    expect(progress).to_have_attribute("aria-busy", "false")
    expect(progress.get_by_role("button")).to_have_count(0)
    expect(page.get_by_role("button", name="Periksa ulang", exact=True)).to_be_enabled()
    expect(page.get_by_role("button", name="Detail koreksi baris 2", exact=True)).to_be_visible()
    assert httpx.get(base).json()["latest_run"]["processing"] == cancelled["latest_run"]["processing"]
    assert len(advances) == (0 if paused else 1)
