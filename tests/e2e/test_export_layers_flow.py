"""Choose a destination, tailor the layers, and download the actual ZIP."""

import json
import zipfile

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import CANDIDATES, SCAN, format_rows
from tests.e2e.map_shell import open_world_export_formats
from world.export_layers import HEIGHT_SCALE, LAYERS


pytestmark = pytest.mark.e2e


def _open(page, *, via_formats=False):
    if via_formats:
        open_world_export_formats(page)
        page.locator("#btn-dl-layer-zip").click()
    else:
        page.locator("#btn-export-dropdown").click()
        page.locator("#export-intent-engine").click()
        page.locator('[data-export-format="btn-dl-layer-zip"]').click()
    dialog = page.locator("#import-export-page")
    expect(dialog).to_be_visible()
    return dialog


@pytest.mark.viewports("desktop", reason="the destination's checked layers and ZIP contents are layout-independent")
@pytest.mark.parametrize("preset,chosen", [
    ("blender", {"heightmap", "land", "sea", "water", "biome", "night-lights", "hillshade"}),
    ("unreal", {"heightmap", "land", "sea", "water", "biome", "rainfall", "temperature"}),
    ("tabletop", {"land", "water", "biome", "rivers", "contours", "hillshade"}),
    ("files", set(LAYERS)),
])
def test_each_destination_downloads_its_layers(atlas_page, preset, chosen):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    dialog = _open(page)
    if preset == "files":  # Apply Files after a different preset, rather than reading the initial selection.
        dialog.locator('[data-layer-preset="blender"]').click()
    control = dialog.locator(f'[data-layer-preset="{preset}"]')
    control.click()
    expect(control).to_have_attribute("aria-pressed", "true")
    assert set(dialog.locator("input:checked").evaluate_all("nodes => nodes.map(node => node.value)")) == chosen
    with page.expect_download() as caught:
        dialog.locator("#export-layers-download").click()
    download = caught.value
    assert download.suggested_filename.endswith("_layers.zip")
    expect(dialog).to_be_hidden()
    with zipfile.ZipFile(download.path()) as bundle:
        expected = {LAYERS[layer] for layer in chosen} | {"layers.json"}
        if "heightmap" in chosen:
            expected.add(HEIGHT_SCALE)
            scale = json.loads(bundle.read(HEIGHT_SCALE))
            assert scale["bits"] == 16 and scale["metres_per_pixel"] > 0
            assert scale["low_m"] < scale["high_m"] and scale["projection"] == "equirectangular"
        assert set(bundle.namelist()) == expected
        assert bundle.testzip() is None


@pytest.mark.viewports("desktop", reason="the journey resizes the open dialog at each language")
def test_custom_layer_choice_and_live_localized_layout(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    dialog = _open(page, via_formats=True)
    files = dialog.locator('[data-layer-preset="files"]')
    expect(files).to_have_attribute("aria-pressed", "true")

    for language, title in (("en", "Import and export"), ("de", "Importieren und exportieren"),
                            ("fr", "Importer et exporter"), ("es", "Importar y exportar"),
                            ("pt", "Importar e exportar"), ("pl", "Importuj i eksportuj")):
        page.evaluate("language => { window.atlasAppSettings.set({appearance: {language}}); }", language)
        expect(dialog.locator("h3")).to_have_text(title, timeout=30_000)
        expect(files).to_have_attribute("aria-pressed", "true")
        for width, height in ((1440, 1000), (1280, 720), (390, 844)):
            page.set_viewport_size({"width": width, "height": height})
            page.evaluate("async () => { await document.fonts.ready; }")
            rows = page.evaluate(SCAN, {
                "candidates": f"#import-export-page :is({CANDIDATES}), #export-layers-grid-note",
                "userText": [],
            })
            clipped = [row for row in rows if "export-layer" in row["selector"]]
            assert not clipped, f"{language} at {width}×{height}\n{format_rows(clipped)}"
            assert dialog.evaluate("node => node.scrollWidth <= node.clientWidth + 1")

    for layer in dialog.locator('input[name="layer"]').all():
        layer.uncheck()
    expect(files).to_have_attribute("aria-pressed", "false")
    download = dialog.locator("#export-layers-download")
    expect(download).to_be_disabled()
    dialog.locator('input[value="rivers"]').check()
    with page.expect_download() as caught:
        download.click()
    with zipfile.ZipFile(caught.value.path()) as bundle:
        assert set(bundle.namelist()) == {"river_overlay.png", "layers.json"}
    expect(page.locator("#btn-export-dropdown")).to_be_focused()
    page.evaluate("() => { window.atlasAppSettings.set({appearance: {language: 'en'}}); }")
    expect(page.locator("html")).to_have_attribute("lang", "en", timeout=30_000)
