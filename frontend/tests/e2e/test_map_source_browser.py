"""Source changes immediately update the map, summary, URLs, and export scope."""

from pathlib import Path

import httpx
from playwright.sync_api import Page, expect
from test_correction_map_browser import setup_map
from test_corrections_browser import upload


def test_source_selection_switches_immediately_and_summary_is_above_controls(
    page: Page, servers: tuple[str, str], tmp_path: Path
) -> None:
    api = servers[1]
    batch, process = setup_map(page, api, count=2)
    check = httpx.get(f"{api}/corrections/idpel_kosong/checks/{process}").json()
    second_batch = upload(
        api, "idpel_kosong", "NAMA,LAT,LON\nBerkas kedua,-6.2,106.8\n"
    )
    response = httpx.post(
        f"{api}/corrections/idpel_kosong/checks",
        json={
            "batch_id": second_batch,
            "pdpj_review_id": check["pdpj_review_id"],
            "radius_meters": 10,
            "actor": "Petugas",
            "request_key": "source_second_check",
        },
        timeout=30,
    )
    response.raise_for_status()
    second_process = response.json()["process_id"]
    page.reload()
    source = page.get_by_role("region", name="Filter peta koreksi", exact=True)
    active = page.get_by_label("Sumber data aktif", exact=True)
    summary = page.get_by_role("region", name="Ringkasan radius peta", exact=True)
    expect(source.get_by_label("Kategori peta", exact=True)).to_be_visible()
    expect(source.get_by_label("Berkas peta", exact=True)).to_have_value(str(batch))
    expect(active).to_contain_text(f"Pemeriksaan #{process}")
    expect(
        source.get_by_role("button", name="Terapkan pilihan", exact=True)
    ).to_have_count(0)
    expect(
        source.get_by_text("Pilihan sumber belum diterapkan", exact=True)
    ).to_have_count(0)
    expect(
        summary.get_by_text("Total baris", exact=True).locator("..").locator("dd")
    ).to_have_text("3")
    assert summary.evaluate("""element => {
        const controls = document.querySelector('[aria-label="Kontrol radius"]');
        const map = document.querySelector('#map-workspace');
        return Boolean(element.compareDocumentPosition(controls) & Node.DOCUMENT_POSITION_FOLLOWING)
            && Boolean(element.compareDocumentPosition(map) & Node.DOCUMENT_POSITION_FOLLOWING);
    }""")
    page.get_by_role("button", name="Pilih target baris 2", exact=True).click()
    original_url = page.url
    source.get_by_label("Berkas peta", exact=True).select_option(str(second_batch))
    expect(source.get_by_label("Pemeriksaan peta", exact=True)).to_have_value(
        str(second_process)
    )
    expect(active).to_contain_text(f"Pemeriksaan #{second_process}")
    assert page.url != original_url and f"batch_id={second_batch}" in page.url
    expect(
        summary.get_by_text("Total baris", exact=True).locator("..").locator("dd")
    ).to_have_text("1")
    expect(
        page.get_by_role("region", name="Tabel target peta", exact=True)
    ).to_contain_text("Berkas kedua")
    expect(
        page.get_by_role("group", name="Target yang dipilih", exact=True)
    ).to_have_count(0)
    assert "record_id=" not in page.url
    page.reload()
    expect(source.get_by_label("Berkas peta", exact=True)).to_have_value(
        str(second_batch)
    )
    expect(active).to_contain_text(f"Pemeriksaan #{second_process}")
    page.get_by_role(
        "heading", name="Peta Koreksi", exact=True
    ).scroll_into_view_if_needed()
    page.screenshot(path=tmp_path / "overview-desktop.png")
    source.screenshot(path=tmp_path / "source-desktop.png")
    page.set_viewport_size({"width": 390, "height": 844})
    expect(source.get_by_label("Berkas peta", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.get_by_role(
        "heading", name="Peta Koreksi", exact=True
    ).scroll_into_view_if_needed()
    page.screenshot(path=tmp_path / "overview-mobile.png")
    source.screenshot(path=tmp_path / "source-mobile.png")
    # An empty category also switches immediately and clears the previous source.
    source.get_by_label("Kategori peta", exact=True).select_option("idpel_tidak_ketemu")
    expect(active).to_contain_text("IDPEL Tidak Ketemu")
    expect(active).to_contain_text("Belum ada berkas pemeriksaan")
    expect(
        page.get_by_text(
            "Belum ada pemeriksaan. Selesaikan pemeriksaan pada Data Koreksi untuk menampilkan peta.",
            exact=True,
        )
    ).to_be_visible()


def test_category_and_process_changes_immediately_clear_the_previous_scope(
    page: Page, servers: tuple[str, str]
) -> None:
    api = servers[1]
    _, original_process = setup_map(page, api, count=2)
    original = httpx.get(
        f"{api}/corrections/idpel_kosong/checks/{original_process}"
    ).json()
    batch = upload(
        api, "idpel_tidak_ketemu", "IDPEL,NAMA,LAT,LON\n999,Kategori lain,-6.2,106.8\n"
    )
    processes = []
    for radius in (20, 30):
        result = httpx.post(
            f"{api}/corrections/idpel_tidak_ketemu/checks",
            json={
                "batch_id": batch,
                "pdpj_review_id": original["pdpj_review_id"],
                "radius_meters": radius,
                "actor": "Petugas",
                "request_key": f"direct_source_{radius}",
            },
            timeout=30,
        )
        result.raise_for_status()
        processes.append(result.json()["process_id"])
    page.get_by_role("button", name="Pilih target baris 2", exact=True).click()
    writes = []
    page.on(
        "request",
        lambda request: (
            writes.append(request.url) if request.method == "POST" else None
        ),
    )
    source = page.get_by_role("region", name="Filter peta koreksi", exact=True)
    source.get_by_label("Kategori peta", exact=True).select_option("idpel_tidak_ketemu")
    active = page.get_by_label("Sumber data aktif", exact=True)
    expect(active).to_contain_text("IDPEL Tidak Ketemu")
    expect(active).to_contain_text(f"Pemeriksaan #{processes[1]}")
    expect(page.get_by_label("Radius peta (meter)", exact=True)).to_have_value("30")
    expect(
        page.get_by_role("group", name="Target yang dipilih", exact=True)
    ).to_have_count(0)
    assert "record_id=" not in page.url and f"batch_id={batch}" in page.url
    source.get_by_label("Pemeriksaan peta", exact=True).select_option(str(processes[0]))
    expect(active).to_contain_text(f"Pemeriksaan #{processes[0]}")
    expect(page.get_by_label("Radius peta (meter)", exact=True)).to_have_value("20")
    expect(
        page.get_by_role("region", name="Ringkasan radius peta", exact=True)
    ).to_contain_text("Radius 20 m")
    page.reload()
    expect(source.get_by_label("Pemeriksaan peta", exact=True)).to_have_value(
        str(processes[0])
    )
    expect(active).to_contain_text(f"Pemeriksaan #{processes[0]}")
    assert not writes
