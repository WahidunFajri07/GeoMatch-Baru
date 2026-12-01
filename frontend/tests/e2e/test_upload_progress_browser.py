"""Progress counters, ETA, disconnect feedback, and completion in the import UI."""

import time

import httpx
import pytest
from playwright.sync_api import Page, Route, expect


def test_master_import_displays_measured_progress_and_waits_for_commit(
    page: Page, servers: tuple[str, str], tmp_path
) -> None:
    pending = []
    processed = 1
    disconnected = False

    def hold_validation(route: Route) -> None:
        pending.append(route)

    def progress_snapshot(route: Route) -> None:
        if not pending:
            route.continue_()
            return
        if disconnected:
            route.fulfill(status=503, json={"detail": "Pembaruan sementara terputus"})
            return
        now = time.time()
        route.fulfill(json={
            "id": route.request.url.rsplit("/", 1)[-1],
            "phase": "validating", "status": "running", "processed": processed,
            "total": 4, "unit": "rows", "started_at": now - 8,
            "phase_started_at": now - 5, "updated_at": now,
        })

    page.route("**/api/upload/confirm-mapping", hold_validation)
    page.route("**/api/upload/progress/*", progress_snapshot)
    page.goto("/master/dil")
    page.get_by_role("button", name="Unggah berkas", exact=True).click()
    page.locator("input[type=file]").set_input_files({
        "name": "progres.csv", "mimeType": "text/csv",
        "buffer": b"IDPEL,NAMA,LAT,LON\n001,Satu,-6.2,106.8\n002,Dua,-6.2,106.8\n003,Tiga,-6.2,106.8\n004,Empat,-6.2,106.8\n",
    })
    save = page.get_by_role("button", name="Simpan dan validasi master", exact=True)
    expect(save).to_be_enabled()
    panel = page.get_by_role("region", name="Progres impor data", exact=True)
    expect(panel).to_contain_text("Pratinjau siap")
    steps = panel.get_by_role("list", name="Tahapan impor", exact=True)
    expect(steps.locator('li[data-state="done"]')).to_have_count(2)
    expect(steps.locator('li[aria-current="step"]')).to_contain_text("Pemetaan kolom")
    save.click()
    bar = panel.get_by_role("progressbar", name="Progres tahap impor", exact=True)
    expect(bar).to_have_attribute("value", "1")
    expect(bar).to_have_attribute("max", "4")
    expect(panel).to_contain_text("25% tahap ini")
    expect(steps.locator('li[data-state="done"]')).to_have_count(4)
    expect(steps.locator('li[aria-current="step"]')).to_contain_text("Validasi data")
    expect(panel).to_contain_text("1 baris dari 4 baris")
    expect(panel).to_contain_text("Sekitar")
    expect(panel.locator("svg.geo-power-loader").first).to_be_visible()
    assert httpx.get(f"{servers[1]}/master/dil/summary").json()["total_rows"] == 0
    processed = 3
    expect(bar).to_have_attribute("value", "3")
    expect(panel).to_contain_text("75% tahap ini")
    panel.screenshot(path=tmp_path / "upload-running.png")
    disconnected = True
    expect(panel).to_contain_text("Pembaruan progres belum tersambung", timeout=10000)
    expect(bar).to_have_attribute("value", "3")
    expect(page.get_by_role("button", name="Menyimpan dan memvalidasi", exact=False)).to_be_disabled()
    expect(page.get_by_text("progres.csv berhasil disimpan.", exact=True)).to_have_count(0)
    pending.pop().continue_()
    expect(page.get_by_text("progres.csv berhasil disimpan.", exact=True)).to_be_visible()
    expect(page.get_by_role("list", name="Tahapan impor selesai", exact=True).locator('li[data-state="done"]')).to_have_count(6)
    assert httpx.get(f"{servers[1]}/master/dil/summary").json()["total_rows"] == 4


@pytest.mark.parametrize("phase", ["import", "validation"])
def test_pause_and_resume_master_import_waits_for_server_acknowledgement(
    page: Page, servers: tuple[str, str], phase: str
) -> None:
    pending = []
    failed_pause = failed_resume = False
    pattern = "**/api/upload/files/*/import-sheet" if phase == "import" else "**/api/upload/confirm-mapping"
    page.route(pattern, lambda route: pending.append(route))

    def control(route: Route) -> None:
        nonlocal failed_pause, failed_resume
        if phase == "validation" and route.request.url.endswith("/pause") and not failed_pause:
            failed_pause = True
            route.fulfill(status=503, json={"detail": "Perintah jeda belum tersambung"})
        elif phase == "validation" and route.request.url.endswith("/resume") and not failed_resume:
            failed_resume = True
            route.fulfill(status=503, json={"detail": "Perintah lanjutkan belum tersambung"})
        else:
            route.continue_()

    page.route("**/api/upload/progress/*/pause", control)
    page.route("**/api/upload/progress/*/resume", control)
    page.goto("/master/dil")
    page.get_by_role("button", name="Unggah berkas", exact=True).click()
    page.locator("input[type=file]").set_input_files({
        "name": "pause.csv", "mimeType": "text/csv",
        "buffer": b"IDPEL,NAMA,LAT,LON\n001,Satu,-6.2,106.8\n002,Dua,-6.2,106.8\n003,Tiga,-6.2,106.8\n",
    })
    save = page.get_by_role("button", name="Simpan dan validasi master", exact=True)
    expect(save).to_be_enabled()
    with page.expect_request(lambda request: request.method == "POST" and (request.url.endswith("/import-sheet") if phase == "import" else request.url.endswith("/confirm-mapping"))):
        save.click()
    panel = page.get_by_role("region", name="Progres impor data", exact=True)
    pause = panel.get_by_role("button", name="Jeda", exact=True)
    pause.click()
    if phase == "validation":
        expect(panel.get_by_role("alert")).to_have_text("Perintah jeda belum tersambung")
        expect(panel.get_by_role("button", name="Lanjutkan", exact=True)).to_have_count(0)
        pause.click()
    expect(panel).to_contain_text("Jeda diminta")
    assert len(pending) == 1
    token = pending[0].request.header_value("x-upload-progress")
    assert token is not None
    pending.pop().continue_()
    expect(panel).to_contain_text("Proses dijeda", timeout=10000)
    expect(panel.locator("svg.geo-power-loader")).to_have_count(0)
    expect(panel).to_contain_text("Dijeda")
    snapshot = httpx.get(f"{servers[1]}/upload/progress/{token}").json()
    assert snapshot["status"] == "paused"
    assert snapshot["pause_requested"]
    assert httpx.get(f"{servers[1]}/master/dil/summary").json()["total_rows"] == 0
    expect(page.get_by_text("pause.csv berhasil disimpan.", exact=True)).to_have_count(0)
    resume = panel.get_by_role("button", name="Lanjutkan", exact=True)
    resume.click()
    if phase == "validation":
        expect(panel.get_by_role("alert")).to_have_text("Perintah lanjutkan belum tersambung")
        expect(panel).to_contain_text("Proses dijeda")
        assert httpx.get(f"{servers[1]}/upload/progress/{token}").json()["status"] == "paused"
        resume.click()
    expect(page.get_by_text("pause.csv berhasil disimpan.", exact=True)).to_be_visible(timeout=10000)
    records = httpx.get(f"{servers[1]}/master/dil/records").json()
    assert records["total"] == 3
    assert [row["fields"]["idpel"] for row in records["items"]] == ["001", "002", "003"]


@pytest.mark.parametrize("phase", ["preview", "import", "validation"])
def test_cancel_upload_deletes_data_and_allows_a_clean_retry(
    page: Page, servers: tuple[str, str], phase: str, tmp_path
) -> None:
    pending = []
    failed_cancel = False
    pattern = "**/api/upload/files/*/import-sheet" if phase == "import" else "**/api/upload/confirm-mapping"
    if phase != "preview":
        page.route(pattern, lambda route: pending.append(route))

    def cancel_request(route: Route) -> None:
        nonlocal failed_cancel
        if phase == "validation" and not failed_cancel:
            failed_cancel = True
            route.fulfill(status=503, json={"detail": "Pembatalan sementara belum tersambung"})
        else:
            route.continue_()

    page.route("**/api/upload/progress/*/cancel", cancel_request)
    page.goto("/master/dil")
    page.get_by_role("button", name="Unggah berkas", exact=True).click()
    content = {"name": "cancel-flow.csv", "mimeType": "text/csv", "buffer": b"IDPEL,NAMA,LAT,LON\n001,Satu,-6.2,106.8\n002,Dua,-6.2,106.8\n003,Tiga,-6.2,106.8\n"}
    page.locator("input[type=file]").set_input_files(content)
    save = page.get_by_role("button", name="Simpan dan validasi master", exact=True)
    expect(save).to_be_enabled()
    panel = page.get_by_role("region", name="Progres impor data", exact=True)
    if phase != "preview":
        with page.expect_request(lambda request: request.method == "POST" and (request.url.endswith("/import-sheet") if phase == "import" else request.url.endswith("/confirm-mapping"))):
            save.click()
        panel.get_by_role("button", name="Jeda", exact=True).click()
        expect(panel).to_contain_text("Jeda diminta")
        pending.pop().continue_()
        expect(panel).to_contain_text("Proses dijeda", timeout=10000)
        if phase == "validation":
            assert httpx.get(f"{servers[1]}/upload/batches").json()
        panel.screenshot(path=tmp_path / "upload-paused.png")
        page.unroute(pattern)
    else:
        panel.screenshot(path=tmp_path / "upload-mapping.png")
    panel.get_by_role("button", name="Batalkan proses", exact=True).click()
    if phase == "validation":
        expect(panel.get_by_role("alert")).to_contain_text("Pembatalan sementara belum tersambung")
        expect(panel).to_contain_text("Membatalkan proses dan menghapus data unggahan")
        expect(page.locator("input[type=file]")).to_be_disabled()
        panel.get_by_role("button", name="Batalkan proses", exact=True).click()
    expect(panel).to_contain_text("Proses dibatalkan. Data dari proses ini sudah dihapus.", timeout=15000)
    expect(panel).to_have_attribute("aria-busy", "false")
    expect(panel.locator("svg.geo-power-loader")).to_have_count(0)
    expect(page.get_by_text("cancel-flow.csv berhasil disimpan.", exact=True)).to_have_count(0)
    assert httpx.get(f"{servers[1]}/upload/files").json() == []
    assert httpx.get(f"{servers[1]}/upload/batches").json() == []
    assert httpx.get(f"{servers[1]}/master/dil/summary").json()["total_rows"] == 0
    expect(page.locator("input[type=file]")).to_be_enabled()
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    panel.screenshot(path=tmp_path / "upload-cancelled-mobile.png")
    page.locator("input[type=file]").set_input_files(content)
    expect(save).to_be_enabled()
    save.click()
    expect(page.get_by_text("cancel-flow.csv berhasil disimpan.", exact=True)).to_be_visible(timeout=15000)
    assert httpx.get(f"{servers[1]}/master/dil/summary").json()["total_rows"] == 3


@pytest.mark.parametrize("kind", ["dil", "pdpj", "idpel_kosong"])
def test_cancel_resumed_mapping_removes_pending_batch_and_clears_selection(
    page: Page, servers: tuple[str, str], kind: str
) -> None:
    api = servers[1]
    archive = httpx.post(f"{api}/upload/files", files={"file": ("resume-cancel.csv", b"IDPEL,NAMA,LAT,LON\n001,Satu,-6.2,106.8\n")}).json()
    batch = httpx.post(f"{api}/upload/files/{archive['id']}/import-sheet", json={"dataset_type": kind}).json()
    pending = []
    page.route("**/api/upload/confirm-mapping", lambda route: pending.append(route))
    if kind == "dil":
        page.goto("/master/dil")
        page.get_by_label("Berkas sumber", exact=True).select_option(str(batch["id"]))
        page.get_by_role("button", name="Lanjutkan mapping", exact=True).click()
        save = "Simpan dan validasi master"
        selector = "Berkas sumber"
    elif kind == "pdpj":
        page.goto(f"/pdpj?batch_id={batch['id']}")
        page.get_by_role("button", name="Lanjutkan mapping PDPJ", exact=True).click()
        save = "Simpan dan validasi PDPJ"
        selector = "Berkas PDPJ"
    else:
        page.goto(f"/koreksi/idpel-kosong?batch_id={batch['id']}")
        page.get_by_role("button", name="Lanjutkan mapping koreksi", exact=True).click()
        save = "Simpan dan validasi data koreksi"
        selector = "Berkas koreksi"
    with page.expect_request("**/api/upload/confirm-mapping"):
        page.get_by_role("button", name=save, exact=True).click()
    panel = page.get_by_role("region", name="Progres impor data", exact=True)
    panel.get_by_role("button", name="Jeda", exact=True).click()
    expect(panel).to_contain_text("Jeda diminta")
    pending.pop().continue_()
    expect(panel).to_contain_text("Proses dijeda", timeout=10000)
    panel.get_by_role("button", name="Batalkan proses", exact=True).click()
    expect(panel).to_have_count(0)
    expect(page.get_by_label(selector, exact=True)).to_have_value("")
    assert httpx.get(f"{api}/upload/batches").json() == []
    history = httpx.get(f"{api}/upload/files").json()
    assert len(history) == 1 and history[0]["imports"] == []


def test_preview_worker_can_pause_and_resume_without_losing_preview_rows(page: Page) -> None:
    page.goto("/master/dil")
    result = page.evaluate("""async () => {
      const { readMasterPreview } = await import('/src/lib/master-preview.ts');
      let acknowledge;
      const paused = new Promise(resolve => { acknowledge = resolve; });
      const updates = [];
      const task = readMasterPreview(new File(['IDPEL,NAMA\\n001,Satu\\n002,Dua'], 'preview.csv'), 'dil',
        (processed) => updates.push(processed), (value) => { if (value) acknowledge(); });
      task.pause();
      const first = await Promise.race([paused.then(() => 'paused'), task.result.then(() => 'completed')]);
      if (first !== 'paused') throw new Error('Preview finished without acknowledging Pause');
      const before = updates.length;
      await new Promise(resolve => setTimeout(resolve, 100));
      if (updates.length !== before) throw new Error('Preview progressed while paused');
      task.resume();
      return (await task.result).preview;
    }""")
    assert result["headers"] == ["IDPEL", "NAMA"]
    assert [row["IDPEL"] for row in result["rows"]] == ["001", "002"]
