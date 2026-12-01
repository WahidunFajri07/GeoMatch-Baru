"""Loading feedback and consistent dismissal of inspection drawers."""

import httpx
from playwright.sync_api import Page, Route, expect

from test_corrections_browser import prepare, upload


def test_table_rows_open_detail_by_click_and_keyboard(
    page: Page, servers: tuple[str, str]
) -> None:
    review_id = prepare(servers[1], candidates=1)
    page.goto("/master/dil")
    row = page.get_by_role("row").filter(
        has=page.get_by_role("button", name="Lihat detail baris 2", exact=True)
    )
    drawer = page.get_by_role("dialog", name="Detail sumber pelanggan", exact=True)
    # Selecting a value for copying must not open the panel.
    row.locator("td").nth(1).evaluate("""cell => {
        const range = document.createRange();
        range.selectNodeContents(cell);
        window.getSelection().removeAllRanges();
        window.getSelection().addRange(range);
        cell.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    }""")
    expect(drawer).to_have_count(0)
    page.evaluate("window.getSelection().removeAllRanges()")
    row.locator("td").first.click()
    expect(drawer).to_contain_text("Data asli berkas")
    expect(row).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)
    expect(row).to_be_focused()
    expect(row).to_have_attribute("aria-expanded", "false")
    row.press("Enter")
    expect(drawer).to_be_visible()
    drawer.get_by_role("button", name="Tutup detail data", exact=True).click()
    expect(drawer).to_have_count(0)
    row.press("Space")
    expect(drawer).to_be_visible()
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)

    review = httpx.get(f"{servers[1]}/pdpj/reviews/{review_id}").json()
    page.goto(f"/pdpj?batch_id={review['batch_id']}&review_id={review_id}")
    pdpj_row = page.get_by_role("row").filter(
        has=page.get_by_role("button", name="Detail PDPJ baris 2", exact=True)
    )
    pdpj_row.locator("td").first.click()
    pdpj_drawer = page.get_by_role("dialog", name="Panel pemeriksaan PDPJ", exact=True)
    expect(pdpj_drawer).to_contain_text("Detail PDPJ")
    page.keyboard.press("Escape")
    expect(pdpj_drawer).to_have_count(0)
    expect(pdpj_row).to_be_focused()


def test_correction_automatic_and_result_rows_open_detail(
    page: Page, servers: tuple[str, str]
) -> None:
    api = servers[1]
    review_id = prepare(api, candidates=1)
    kind = "idpel_kosong"
    batch_id = upload(api, kind, "IDPEL,NAMA,LAT,LON\n,Target,-6.2,106.8\n")
    response = httpx.post(f"{api}/corrections/{kind}/checks", json={
        "batch_id": batch_id, "pdpj_review_id": review_id, "radius_meters": 10,
        "actor": "Petugas", "request_key": "row_detail_browser", "incremental": True,
    })
    response.raise_for_status()
    check = response.json()
    process_id, run = check["process_id"], check["latest_run"]
    for _ in range(12):
        if run["status"] == "completed":
            break
        response = httpx.post(f"{api}/corrections/{kind}/checks/{process_id}/advance", json={
            "run_id": run["id"], "revision": run["processing"]["revision"], "chunk_size": 100,
        })
        response.raise_for_status()
        run = response.json()
    assert run["status"] == "completed"
    urls = [
        f"/koreksi/idpel-kosong?batch_id={batch_id}&process_id={process_id}",
        f"/koreksi/pemilihan-otomatis?category={kind}&batch_id={batch_id}&process_id={process_id}",
    ]
    for url in urls:
        page.goto(url)
        row = page.get_by_role("row").filter(
            has=page.get_by_role("button", name="Detail koreksi baris 2", exact=True)
        )
        row.locator("td").first.click()
        drawer = page.get_by_role("dialog", name="Panel data koreksi", exact=True)
        expect(drawer).to_contain_text("Kandidat tersimpan (1)")
        page.keyboard.press("Escape")
        expect(drawer).to_have_count(0)
        expect(row).to_be_focused()

    # Results without a saved choice also expose a useful detail panel.
    page.goto(f"/result?category={kind}&process_id={process_id}")
    page.get_by_label("Filter hasil pilihan", exact=True).select_option("all")
    result_row = page.get_by_role("row").filter(
        has=page.get_by_role("button", name="Detail hasil baris 2", exact=True)
    )
    result_row.locator("td").first.click()
    result_drawer = page.get_by_role("dialog", name="Panel detail hasil koreksi", exact=True)
    expect(result_drawer).to_contain_text("Perbandingan target dan kandidat")
    expect(result_drawer).to_contain_text("Belum ada pilihan kandidat yang disimpan.")
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(reduced_motion="reduce")
    expect(result_drawer).to_be_visible()
    assert result_drawer.evaluate("element => element.scrollWidth <= element.clientWidth")
    result_drawer.get_by_role("button", name="Tutup detail hasil", exact=True).click()
    expect(result_drawer).to_have_count(0)


def test_master_drawer_closes_outside_and_restores_focus(
    page: Page, servers: tuple[str, str]
) -> None:
    prepare(servers[1], candidates=1)
    page.goto("/master/dil")
    trigger = page.get_by_role("button", name="Lihat detail baris 2", exact=True)
    trigger.click()
    drawer = page.get_by_role("dialog", name="Detail sumber pelanggan", exact=True)
    expect(drawer).to_contain_text("Data asli berkas")
    drawer.get_by_role("heading", name="Detail sumber pelanggan", exact=True).click()
    expect(drawer).to_be_visible()
    # A selection that starts inside and ends outside must not dismiss the drawer.
    bounds = drawer.bounding_box()
    assert bounds is not None
    page.mouse.move(bounds["x"] + 20, 200)
    page.mouse.down()
    page.mouse.move(20, 200)
    page.mouse.up()
    expect(drawer).to_be_visible()
    page.mouse.click(20, 200)
    expect(drawer).to_have_count(0)
    expect(trigger).to_be_focused()
    assert page.evaluate("document.body.style.overflow") != "hidden"
    trigger.click()
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)


def test_pdpj_loading_feedback_and_drawer_dismissal(
    page: Page, servers: tuple[str, str]
) -> None:
    review_id = prepare(servers[1], candidates=1)
    review = httpx.get(f"{servers[1]}/pdpj/reviews/{review_id}").json()
    observed = []

    def hold_batches(route: Route) -> None:
        response = route.fetch()
        loading = page.get_by_role("status").filter(has_text="Memuat daftar berkas PDPJ...")
        expect(loading).to_be_visible()
        expect(loading.locator("svg.geo-power-loader")).to_be_visible()
        expect(loading).to_contain_text("Mohon tunggu, data sedang dimuat.")
        observed.append(True)
        route.fulfill(response=response)

    page.route("**/api/pdpj/batches", hold_batches)
    with page.expect_response("**/api/pdpj/batches"):
        page.goto(f"/pdpj?batch_id={review['batch_id']}&review_id={review_id}")
    trigger = page.get_by_role("button", name="Detail PDPJ baris 2", exact=True)
    expect(trigger).to_be_enabled()
    assert observed
    expect(page.get_by_text("Mohon tunggu, data sedang dimuat.", exact=True)).to_have_count(0)
    trigger.click()
    drawer = page.get_by_role("dialog", name="Panel pemeriksaan PDPJ", exact=True)
    expect(drawer).to_contain_text("Detail PDPJ")
    drawer.get_by_role("heading", name="Detail PDPJ", exact=False).click()
    expect(drawer).to_be_visible()
    page.mouse.click(20, 200)
    expect(drawer).to_have_count(0)
    expect(trigger).to_be_focused()
    trigger.click()
    drawer.get_by_role("button", name="Tutup detail PDPJ", exact=True).click()
    expect(drawer).to_have_count(0)
