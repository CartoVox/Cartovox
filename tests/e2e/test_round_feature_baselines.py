"""Feature states that do not already have their own browser journey."""
from io import BytesIO
from itertools import groupby

import pytest
from playwright.sync_api import expect

from tests.e2e.map_shell import open_world_export_formats
from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", reason="the author tools and art fit together in one viewport")
def test_personal_sketch_is_visible_over_the_saved_world(atlas_page):
    atlas_page.set_theme("dark")
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    page = atlas_page.page
    page.locator("#map-tools-menu > summary").click()
    page.locator("#world-sketch-toggle").click()
    tools = page.locator("#world-sketch-tools")
    tools.locator("[data-sketch-kind]").select_option("arrow")
    overlay = page.locator("#world-sketch-overlay")
    expect(overlay).to_be_visible()
    bounds = overlay.bounding_box()
    x, y = bounds["x"], bounds["y"]
    w, h = bounds["width"], bounds["height"]
    with page.expect_response(lambda response: response.request.method == "POST"
                              and "map-sketches" in response.url) as saved:
        page.mouse.move(x + w * .40, y + h * .52)
        page.mouse.down()
        page.mouse.move(x + w * .51, y + h * .42, steps=8)
        page.mouse.up()
    assert saved.value.ok
    assert len(saved.value.json()["marks"]) == 1
    expect(tools.locator("[data-sketch-kind]")).to_be_enabled()
    compare_feature(atlas_page, "world-personal-sketch")


@pytest.mark.viewports("desktop", reason="the dialog's PDF/EPUB and player choice fit at desktop")
def test_world_bible_export_options_are_visible(atlas_page):
    atlas_page.set_theme("light")
    atlas_page.open_fixture_world()
    page = atlas_page.page
    open_world_export_formats(page)
    page.locator("#btn-dl-world-bible").click()
    dialog = page.get_by_role("dialog", name="World Bible")
    expect(dialog).to_be_visible()
    expect(dialog.locator("#world-bible-format")).to_have_value("pdf")
    expect(dialog.locator("#world-bible-players")).not_to_be_checked()
    compare_feature(atlas_page, "world-bible-atlas-day", locator=dialog)


@pytest.mark.viewports("desktop", reason="the inspector and the explanation fit beside the map")
def test_rain_origin_distinguishes_traced_and_unresolved_water(atlas_page):
    import numpy as np

    archive = atlas_page.server.world_dir / "world_data.npz"
    with np.load(archive, allow_pickle=False) as saved:
        fields = {key: saved[key] for key in saved.files}
    for name, share in (("ocean", .75), ("recycled", .20), ("unresolved", .05)):
        fields[f"precip_{name}_source_mm"] = fields["precip_annual"] * share
    np.savez_compressed(archive, **fields)
    atlas_page.set_theme("light")
    atlas_page.open_fixture_world()
    page = atlas_page.page
    page.evaluate("() => inspectMapCell(3.75, -86.25)")
    page.locator("#cell-why-run").click()
    context = page.locator("#cell-why-extra")
    expect(context).to_contain_text("From ocean evaporation")
    expect(context).to_contain_text("From water recycled over land")
    expect(context).to_contain_text("Source unresolved")
    compare_feature(atlas_page, "world-rain-origin-atlas-day", locator=context)


@pytest.mark.viewports("desktop", reason="a fixed deep viewport exposes native marine class joins")
def test_marine_classes_draw_at_deep_zoom(atlas_page):
    import numpy as np

    from tests.e2e.map_shell import choose, tick
    from tests.e2e.test_map_sharpen_flow import SETTLED
    from tests.e2e.test_map_zoom_seamless_flow import CENTRE, TILES_SETTLED, VIEW_TILES
    from world.biomes import BIOME_INDEX

    archive = atlas_page.server.world_dir / "world_data.npz"
    with np.load(archive, allow_pickle=False) as saved:
        fields = {key: saved[key] for key in saved.files}
    h, w = fields["land"].shape
    yy, xx = np.mgrid[:h, :w]
    shelf = ~fields["land"] & (xx >= 34) & (xx <= 39 + (yy % 3 == 0))
    reef = shelf & (xx <= 37 + (yy % 3 == 1)) & (yy >= 8) & (yy <= 15)
    fields["biome_id"][shelf] = BIOME_INDEX["shelf"]
    fields["biome_id"][reef] = BIOME_INDEX["reef"]
    fields["elevation"][shelf] = -75
    fields["elevation"][reef] = -12
    np.savez_compressed(archive, **fields)
    atlas_page.set_theme("dark")
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    page = atlas_page.page
    choose(page, "#map-projection-select", "equirectangular")
    page.wait_for_function("() => AtlasMapProjection.activeId() === 'equirectangular'")
    tick(page, "#map-sharpen-zoom", False)
    page.evaluate("() => selectMapView('biomes')")
    page.wait_for_function("() => state.activeLayer === 'biomes'")
    atlas_page.wait_for_map_ready()
    # Real detail now opens a dock and refits the camera. Close the offer
    # before framing the two reef seams at the same pixels in both shots.
    centre = [38 / w, 12 / h, 20]
    page.evaluate(CENTRE, centre)
    page.locator(".map-real-detail-close").click()
    page.wait_for_function("document.querySelector('#map-viewport').clientWidth === 1340")
    page.evaluate(CENTRE, centre)
    page.wait_for_function(TILES_SETTLED, timeout=120_000)
    assert page.evaluate(VIEW_TILES)["covered"]
    viewport = page.locator("#map-viewport")
    ordinary = compare_feature(atlas_page, "world-deep-marine-biomes", locator=viewport)
    tick(page, "#map-sharpen-zoom")
    page.wait_for_function(SETTLED, arg=["sharp"], timeout=120_000)
    sharpened = compare_feature(atlas_page, "world-sharpened-marine-biomes", locator=viewport)
    if ordinary is not None:
        _check_marine_part_seams(ordinary, sharpened)


def _check_marine_part_seams(ordinary, sharpened):
    """Across two split-part edges, reef on both sides must remain reef."""
    import numpy as np
    from PIL import Image

    plain, sharp = (np.asarray(Image.open(BytesIO(image)).convert("RGB"))
                    for image in (ordinary, sharpened))
    assert plain.shape == sharp.shape == (924, 1340, 3)
    delta = np.abs(sharp.astype(np.int16) - (71, 156, 168)).max(axis=2)
    reef = delta == 0
    exposed = np.all(sharp == plain, axis=2) & ~reef
    for name, cover, contrast, water, span, coordinates in (
        ("vertical", exposed, delta, reef, slice(330, 640), range(1220, 1240)),
        ("horizontal", exposed.T, delta.T, reef.T, slice(1040, 1330), range(448, 467)),
    ):
        reef_pairs = np.array([water[span, c - 8] & water[span, c + 8] for c in coordinates])
        assert reef_pairs.any(), f"{name} split must cross a pair of reef samples"
        along = contrast[span, coordinates].T
        loss = reef_pairs & (cover[span, coordinates].T | (along > 2))
        longest = max((len(list(run)) for line in loss for present, run in groupby(line)
                       if present), default=0)
        peak = along[reef_pairs].max()
        assert longest < 12, (f"{name} split changes {longest} continuous reef pixels, "
                              f"maximum RGB difference {peak}/255")
