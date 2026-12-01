"""Search inputs debounce requests, preserve paging, and filter the expected fields."""

import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from openpyxl import load_workbook
from playwright.sync_api import Page, expect
from test_correction_map_browser import setup_map
from test_corrections_browser import prepare, upload


def test_master_search_debounces_prepares_and_preserves_pagination(
    page: Page, servers: tuple[str, str],
) -> None:
    upload(servers[1], "dil", "IDPEL,NAMA,LAT,LON\n" + "".join(
        f"{i:06},Original {i:04},-6.2,106.8\n" for i in range(1, 1002)
    ) + "999999,SearchNeedle,-6.2,106.8\n")
    page.goto("/master/dil")
    field = page.get_by_role("searchbox", name="Cari data master", exact=True)
    expect(page.get_by_role("cell", name="000001", exact=False)).to_be_visible()
    requests = []
    page.on("request", lambda r: requests.append(parse_qs(urlparse(r.url).query).get("q", [""])[0])
            if "/master/dil/records?" in r.url else None)
    field.press_sequentially("Needle", delay=30)
    expect(page.get_by_text("Menyiapkan pencarian pada data tersimpan", exact=False)).to_be_visible()
    expect(page.get_by_role("cell", name="999999 SearchNeedle", exact=False)).to_be_visible(timeout=15000)
    assert set(requests) == {"Needle"}, requests
    field.fill("Original")
    expect(page.get_by_label("Navigasi halaman master")).to_contain_text("1.001 baris")
    page.get_by_role("button", name="Halaman berikutnya", exact=True).click()
    expect(page.get_by_role("cell", name="000026", exact=False)).to_be_visible()
    field.fill("Needle")
    expect(page.get_by_role("cell", name="999999 SearchNeedle", exact=False)).to_be_visible()
    expect(page.get_by_label("Navigasi halaman master")).to_contain_text("Halaman 1 dari 1")
    field.fill("")
    expect(page.get_by_label("Navigasi halaman master")).to_contain_text("1.002 baris")


@pytest.mark.parametrize("kind", ["idpel_kosong", "idpel_tidak_ketemu"])
def test_correction_search_filters_and_clears(
    page: Page, servers: tuple[str, str], kind: str,
) -> None:
    identity = "" if kind == "idpel_kosong" else "900"
    batch = upload(servers[1], kind, "IDPEL,NAMA,LAT,LON\n" +
                   f"{identity},Needle One,-6.2,106.8\n{identity},Needle Two,-6.2,106.8\n{identity},Other,-6.2,106.8\n")
    page.goto(f"/koreksi/{kind.replace('_', '-')}?batch_id={batch}")
    field = page.get_by_role("searchbox", name="Cari data koreksi", exact=True)
    field.fill("needle")
    expect(page.get_by_label("Navigasi halaman koreksi")).to_contain_text("2 baris")
    expect(page.get_by_role("cell", name=re.compile("Needle One"))).to_be_visible()
    expect(page.get_by_role("cell", name="Other", exact=False)).not_to_be_visible()
    field.fill("")
    expect(page.get_by_label("Navigasi halaman koreksi")).to_contain_text("3 baris")


def test_pdpj_search_includes_kwh_meter_and_clear(
    page: Page, servers: tuple[str, str],
) -> None:
    prepare(servers[1])
    batch = upload(servers[1], "pdpj", "IDPEL,NAMA,LAT,LON,NOAGENDA,NOMOR_METER_KWH\n001,Needle PDPJ,-6.2,106.8,AGENDA-OTHER,KWH-98765\n")
    review = httpx.post(f"{servers[1]}/pdpj/reviews", json={"batch_id": batch}).json()
    finished = httpx.post(f"{servers[1]}/pdpj/reviews/{review['id']}/complete", json={"revision": review["revision"], "actor": "Search test"})
    finished.raise_for_status()
    page.goto(f"/pdpj?batch_id={batch}&review_id={review['id']}")
    field = page.get_by_role("searchbox", name="Cari data PDPJ", exact=True)
    field.fill("98765")
    expect(page.get_by_role("cell", name=re.compile("Needle PDPJ"))).to_be_visible()
    field.fill("missing-search-value")
    expect(page.get_by_text("Tidak ada baris sesuai filter.", exact=True)).to_be_visible()
    field.fill("")
    expect(page.get_by_role("cell", name=re.compile("Needle PDPJ"))).to_be_visible()


def test_map_and_saved_result_search_keep_the_selected_scope(
    page: Page, servers: tuple[str, str],
) -> None:
    _batch, process = setup_map(page, servers[1], count=12)
    field = page.get_by_role("searchbox", name="Cari target peta", exact=True)
    field.fill("Target 12")
    expect(page.get_by_role("button", name="Pilih target baris 13", exact=True)).to_be_visible()
    expect(page.get_by_label("Navigasi halaman peta")).to_contain_text("1 baris")
    field.fill("")
    expect(page.get_by_label("Navigasi halaman peta")).to_contain_text("13 baris")
    rows = httpx.get(f"{servers[1]}/corrections/idpel_kosong/records", params={"process_id": process}).json()["items"]
    record = rows[0]["id"]
    detail = httpx.get(f"{servers[1]}/corrections/idpel_kosong/records/{record}", params={"process_id": process}).json()
    response = httpx.post(f"{servers[1]}/corrections/idpel_kosong/checks/{process}/records/{record}/choice", json={
        "generation": 1, "expected_revision": 0, "candidate_id": detail["candidates"][0]["id"],
        "actor": "test-admin", "reason": "Uji pencarian", "request_key": "search_browser_choice",
    })
    response.raise_for_status()
    page.goto(f"/result?category=idpel_kosong&process_id={process}")
    field = page.get_by_role("searchbox", name="Cari hasil koreksi", exact=True)
    results = page.get_by_role("region", name="Daftar hasil koreksi", exact=True)
    result_row = results.locator("tbody tr").filter(
        has=page.get_by_role("button", name=f"Detail hasil baris {rows[0]['row_number']}", exact=True)
    )
    saved = response.json()["current"]["candidate"]
    sources = [item for item in saved["observations"] if
               item["fields"].get("lat") == saved["fields"].get("lat") and
               item["fields"].get("lon") == saved["fields"].get("lon")]
    primary = [item for item in sources if item.get("record_id") == saved["fields"].get("source_record_id")]
    source = (primary or sources)[0]
    for term in ("test-admin", saved["fields"]["idpel"], str(rows[0]["row_number"]), source["filename"]):
        field.fill(term)
        expect(result_row).to_be_visible()
        expect(results.get_by_label("Cakupan ekspor")).to_contain_text("1 baris sesuai filter")
        expect(result_row.get_by_role("cell").first).to_have_text(str(rows[0]["row_number"]))
    field.fill("missing-search-value")
    expect(results.get_by_text("Tidak ada data yang cocok dengan pencarian dan filter aktif.", exact=True)).to_be_visible()
    field.fill("")
    expect(result_row).to_be_visible()



def test_admin_local_search_matches_real_usernames(page: Page, authenticated_api: httpx.Client) -> None:
    from conftest import TEST_PASSWORD
    for username, role in (("auditor1", "auditor"), ("petugas", "analis")):
        authenticated_api.post("/admin/users", json={"username": username, "role": role, "password": "Password pencarian browser 763!", "admin_password": TEST_PASSWORD}).raise_for_status()
    page.goto("/admin")
    # The entrance makes the workspace inert until it finishes revealing.
    expect(page.get_by_role("heading", name="Manajemen Pengguna", exact=True)).to_be_visible()
    field = page.get_by_label("Cari pengguna", exact=True)
    field.fill("AUDITOR")
    expect(field).to_have_value("AUDITOR")
    expect(page.get_by_role("cell", name="auditor1", exact=True)).to_be_visible()
    expect(page.get_by_role("cell", name="petugas", exact=True)).not_to_be_visible()
    field.fill("")
    expect(page.get_by_role("cell", name="petugas", exact=True)).to_be_visible()


def test_result_search_mode_separates_row_80_from_other_fields(
    page: Page, servers: tuple[str, str], tmp_path: Path,
) -> None:
    api = servers[1]
    review = prepare(api, candidates=2)
    batch = upload(api, "idpel_tidak_ketemu", "OBJECT_ID,IDPEL,NAMA,NOAGENDA,LAT,LON\n" + "".join(
        f"{'80059' if row == 5 else '22817' if row == 80 else 'R' + str(row)},{900000 + row},Target {row},AG-{row},-6.2,106.8\n"
        for row in range(2, 81)
    ))
    response = httpx.post(f"{api}/corrections/idpel_tidak_ketemu/checks", json={
        "batch_id": batch, "pdpj_review_id": review, "radius_meters": 10,
        "actor": "test-admin", "request_key": "result_field_browser",
    }, timeout=30)
    response.raise_for_status()
    process = response.json()["process_id"]
    page.goto(f"/result?category=idpel_tidak_ketemu&process_id={process}")
    results = page.get_by_role("region", name="Daftar hasil koreksi", exact=True)
    results.get_by_label("Filter hasil pilihan").select_option("all")
    mode = results.get_by_label("Cari hasil berdasarkan", exact=True)
    field = results.get_by_role("searchbox", name="Cari hasil koreksi", exact=True)
    field.fill("80")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("2 baris sesuai filter")
    mode.select_option("row_number")
    expect(field).to_have_value("")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("79 baris sesuai filter")
    expect(results.locator("tbody tr td").first).to_have_text("2")
    field.fill("80")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("1 baris sesuai filter")
    expect(results.locator("tbody tr")).to_have_count(1)
    expect(results.locator("tbody tr td").first).to_have_text("80")
    with page.expect_download() as download:
        results.get_by_role("button", name="Ekspor hasil XLSX", exact=True).click()
    download.value.save_as(tmp_path / "source-row-80.xlsx")
    book = load_workbook(tmp_path / "source-row-80.xlsx")
    values = list(book["Hasil Koreksi"].values)
    assert len(values) == 2 and len(values[0]) == 12
    assert "Baris sumber" not in values[0] and values[1][0] == "22817"
    book.close()
    field.fill("80.5")
    expect(field).to_have_attribute("aria-invalid", "true")
    expect(results.get_by_role("alert")).to_contain_text("Nomor baris harus berupa bilangan bulat")
    expect(results.get_by_role("button", name="Ekspor hasil XLSX", exact=True)).to_be_disabled()
    mode.select_option("objectid")
    expect(field).to_have_value("")
    expect(field).not_to_have_attribute("aria-invalid", "true")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("79 baris sesuai filter")
    field.fill("80")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("1 baris sesuai filter")
    expect(results.locator("tbody tr td").first).to_have_text("5")
    mode.select_option("agenda")
    expect(field).to_have_value("")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("79 baris sesuai filter")
    field.fill("AG-80")
    expect(results.locator("tbody tr td").first).to_have_text("80")
    mode.select_option("idpel")
    expect(field).to_have_value("")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("79 baris sesuai filter")
    field.fill("900080")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("1 baris sesuai filter")
    expect(results.locator("tbody tr td").first).to_have_text("80")
    field.fill("")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("79 baris sesuai filter")
    results.get_by_role("button", name="Hasil berikutnya", exact=True).click()
    expect(results.locator("tbody tr td").first).to_have_text("27")
    mode.select_option("all")
    expect(field).to_have_value("")
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("79 baris sesuai filter")
    expect(results.locator("tbody tr td").first).to_have_text("2")
    expect(results.get_by_label("Filter hasil pilihan")).to_have_value("all")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_result_search_error_stops_loading_and_manual_reload_recovers(
    page: Page, servers: tuple[str, str],
) -> None:
    _batch, process = setup_map(page, servers[1], count=3)
    page.goto(f"/result?category=idpel_kosong&process_id={process}&generation=1")
    results = page.get_by_role("region", name="Daftar hasil koreksi", exact=True)
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("0 baris sesuai filter")
    attempts = []
    pattern = re.compile(rf"/corrections/idpel_kosong/checks/{process}/results\?")

    def unavailable(route):
        if parse_qs(urlparse(route.request.url).query).get("q") != ["ErrorProbe"]:
            route.continue_()
            return
        attempts.append(route.request.url)
        if len(attempts) == 1:
            response = route.fetch()
            data = response.json()
            data["search_index"] = {"ready": False, "processed_rows": 1}
            route.fulfill(response=response, json=data)
        else:
            route.fulfill(status=503, json={"detail": "Server uji sementara tidak tersedia."})

    page.route(pattern, unavailable)
    field = results.get_by_role("searchbox", name="Cari hasil koreksi", exact=True)
    field.fill("ErrorProbe")
    expect(results.get_by_role("alert")).to_contain_text("Server uji sementara tidak tersedia.")
    expect(results.get_by_text("Memuat hasil koreksi...", exact=True)).to_have_count(0)
    expect(results.get_by_text("Memuat hasil pencarian", exact=False)).to_have_count(0)
    expect(results.get_by_text("Menyiapkan pencarian", exact=False)).to_have_count(0)
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("Cakupan ekspor belum dapat dimuat")
    expect(results.get_by_role("button", name="Ekspor hasil XLSX", exact=True)).to_be_disabled()
    reload = page.get_by_role("button", name="Muat ulang hasil", exact=True)
    expect(reload).to_be_enabled()
    assert len(attempts) == 2
    page.unroute(pattern)
    reload.click()
    expect(results.get_by_role("alert")).to_have_count(0)
    expect(results.get_by_label("Cakupan ekspor")).to_contain_text("0 baris sesuai filter")
