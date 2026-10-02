"""A saved sheet that was Original-only now has denser drawings (C-26).

The fixture world gains the tidal field and the tides sheet generation would
have drawn from it. The journey opens that sheet, checks it opens as the
world saved it, asks for 2x and gets the same page drawn twice as large from
the saved world (with the badge and the download saying so), goes back to
Original, and then opens the winds, which say plainly why they stay at their
saved size.
"""

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image


pytestmark = pytest.mark.e2e


def _open(atlas_page, layer, group):
    page = atlas_page.page
    button = page.locator(f'[data-layer="{layer}"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        page.locator(f'[data-map-group="{group}"]').click()
    button.click()


def _detail(page):
    """The detail select, which lives in the map's View menu."""
    select = page.locator("#map-detail-select")
    if not select.is_visible():
        page.locator("#map-view-menu > summary").click()
        select.wait_for(state="visible")
    return select


def _close_view(page):
    """Fold the View menu, whose popover sits over the map's own controls."""
    if page.locator("#map-detail-select").is_visible():
        page.locator("#map-view-menu > summary").click()
        page.locator("#map-detail-select").wait_for(state="hidden")


def _wait_for_tip(page, words):
    # ui-hints turns the control's title into its tooltip (data-tip).
    page.wait_for_function("""words => (document.querySelector(
      '#map-detail-control')?.getAttribute('data-tip') || '').includes(words)""",
        arg=words)


def test_a_saved_sheet_is_drawn_again_denser_on_request(atlas_page, tmp_path):
    from world import render
    from world.sphere import Grid

    page = atlas_page.page
    world = atlas_page.server.world_dir
    archive = world / "world_data.npz"
    with np.load(archive) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    land = fields["land"].astype(bool)
    rows, columns = land.shape
    x = np.indices(land.shape)[1]
    fields["coastal_tidal_range_m"] = np.where(
        land, 0.0, 0.5 + 5.0 * x / columns).astype(np.float32)
    # Written beside it and swapped in, so a map the page is already
    # drawing never reads half an archive.
    staged = world / "world_data.staged.npz"
    np.savez_compressed(staged, **fields)
    staged.replace(archive)
    tidal = fields["coastal_tidal_range_m"]
    render.render_scalar(
        Grid(columns, rows, 6100.0), land, tidal,
        str(world / "16_tidal_range.png"), "Typical coastal tidal range",
        "viridis", "metres, low to high tide", vmin=0,
        vmax=max(4.0, float(np.percentile(tidal[tidal > 0], 99))))
    Image.new("RGB", (1760, 946), "white").save(
        world / "15_winds_1_midwinter.png")
    saved_sheet = (world / "16_tidal_range.png").read_bytes()

    atlas_page.open_fixture_world()
    _open(atlas_page, "tides", "water_air")
    page.wait_for_function("""() => {
      const img = document.querySelector('#active-map-img');
      return img.src.includes('16_tidal_range.png') && img.complete
        && img.naturalWidth === 1760;
    }""")
    select = _detail(page)
    # It opens as the world saved it: the durable file, Original chosen.
    assert select.input_value() == "original"
    assert select.is_enabled()
    _wait_for_tip(page, "redraw this sheet")

    select.select_option("2")
    page.wait_for_function("""() => {
      const img = document.querySelector('#active-map-img');
      return img.src.includes('/scaled-map?') && img.src.includes('view=tides')
        && img.src.includes('scale=2') && img.complete
        && img.naturalWidth === 3520 && img.naturalHeight === 1892;
    }""")
    page.wait_for_function("""() => document.querySelector(
      '#map-resolution-summary')?.textContent.includes('3520 × 1892 drawing')""")
    assert f"{columns} × {rows} simulation" in page.locator(
        "#map-resolution-summary").inner_text()
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "tides-2x.png"))
    _close_view(page)
    # The downloads share the Map layers drawer's Download menu.
    page.locator("#map-download-menu > summary").click()
    with page.expect_download() as download:
        page.locator("#btn-download-current-map").click()
    assert download.value.suggested_filename == "16_tidal_range@2x.png"
    output = tmp_path / "tides-2x-download.png"
    download.value.save_as(output)
    with Image.open(output) as image:
        assert image.size == (3520, 1892)
        assert "nothing below one cell was simulated" in image.text["Description"]

    _detail(page).select_option("original")
    page.wait_for_function("""() => {
      const img = document.querySelector('#active-map-img');
      return img.src.includes('16_tidal_range.png') && img.complete
        && img.naturalWidth === 1760;
    }""")
    _close_view(page)
    # Asking for a denser drawing never touched the sheet the world kept.
    assert (world / "16_tidal_range.png").read_bytes() == saved_sheet

    _open(atlas_page, "wind_midwinter", "water_air")
    page.wait_for_function("""() => document.querySelector('#active-map-img')
      .src.includes('15_winds_1_midwinter.png')""")
    select = _detail(page)
    assert select.input_value() == "original"
    assert select.is_disabled()
    _wait_for_tip(page, "saved at half the grid")
