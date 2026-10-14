"""The layered vector map, from the Export menu to a file an editor opens.

A Delta V3 tester: "Other file formats like SVG, PDF, and such that allow
vector artists or world builders to just download and load into Illustrator
or Affinity, Inkscape, etc. would be very helpful." The journey opens the
setup from the grouped Export menu, downloads a PDF and then an SVG with a
layer left out, and reads both files back.
"""

import xml.etree.ElementTree as ET

import pytest


pytestmark = pytest.mark.e2e

SVG = "{http://www.w3.org/2000/svg}"
INKSCAPE = "{http://www.inkscape.org/namespaces/inkscape}"


def _open_setup(page):
    page.locator("#btn-export-dropdown").click()
    menu = page.locator("#export-dropdown-menu")
    menu.wait_for(state="visible")
    page.locator("#btn-dl-vector-map").click()
    modal = page.locator("#vector-map-modal")
    modal.wait_for(state="visible")
    assert not menu.is_visible(), "choosing a format closes the menu"
    return modal


def test_the_vector_map_setup_downloads_a_pdf_and_a_layered_svg(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    # The menu is a keyboard menu: Escape closes it and gives focus back.
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    page.keyboard.press("Escape")
    page.locator("#export-dropdown-menu").wait_for(state="hidden")
    assert page.evaluate("document.activeElement.id") == "btn-export-dropdown"

    modal = _open_setup(page)
    assert page.locator("#vector-map-projection").inner_text().strip()
    page.locator("#vector-map-format").select_option("pdf")
    assert page.locator("#btn-vector-map-export").inner_text() == "Download PDF"
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=120_000) as caught:
        page.locator("#btn-vector-map-export").click()
    pdf = caught.value
    assert pdf.suggested_filename.endswith("_vector_map.pdf")
    data = open(pdf.path(), "rb").read()
    assert data.startswith(b"%PDF-")
    assert b"/Subtype /Image" not in data, "a vector page, not a picture of one"
    modal.wait_for(state="hidden")
    page.locator("#btn-export-dropdown .busy-spinner").wait_for(state="detached")

    modal = _open_setup(page)
    page.locator("#vector-map-format").select_option("svg")
    page.locator('#vector-map-layers input[value="graticule"]').uncheck()
    page.locator("#vector-map-land").select_option("biomes")
    with page.expect_download(timeout=120_000) as caught:
        page.locator("#btn-vector-map-export").click()
    svg = caught.value
    atlas_page.failures.ignore_navigation_aborts = False
    assert svg.suggested_filename.endswith("_vector_map.svg")
    root = ET.parse(svg.path()).getroot()
    layers = [g.get(f"{INKSCAPE}label") for g in root if g.tag == f"{SVG}g"]
    assert "Graticule" not in layers
    assert "Land by biome" in layers and "Coastline" in layers
    assert all(g.get(f"{INKSCAPE}groupmode") == "layer" for g in root if g.tag == f"{SVG}g")
    names = {"".join(text.itertext()) for text in root.iter(f"{SVG}text")}
    assert names, "names are live text"
    page.locator(".interaction-notice.is-completed").filter(
        has_text="vector_map.svg").wait_for(state="visible")


def test_themes_greyscale_heightmap_and_layer_tints(atlas_page):
    """Tester round 2026-10-02: thematic vector layers, a greyscale picture,
    the heightmap, and the flat atlas look."""
    import json

    from PIL import Image

    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function("(state.mapCatalog || []).some(view => view.id === 'relief' && view.available)")
    themes = {"koppen": ("climate", "Köppen climate"), "soils": ("soils", "Soils"),
              "bedrock": ("geology", "Bedrock geology"),
              "resources": ("resources", "Resource provinces"),
              "floodplain_exposure": ("floodplains", "Floodplains"),
              "currents": ("currents", "Ocean currents"),
              "realms": ("realm-fills", "Realm fills")}
    view = next((name for name in themes if page.evaluate(f"selectMapView('{name}')")), None)
    assert view, page.evaluate("(state.mapCatalog || []).filter(v => v.available).map(v => v.id).join(' ')")
    page.wait_for_function("""id => {
      const image = document.querySelector('#active-map-img');
      const expected = state.mapDetailActiveUrl;
      return state.activeLayer === id && image?.complete && image.naturalWidth > 0
        && expected && new URL(image.getAttribute('src'), location.href).href
          === new URL(expected, location.href).href;
    }""", arg=view)

    # The picture row offers the vector file for a view that has a layer.
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    chip = page.locator("#btn-dl-view-svg")
    chip.wait_for(state="visible")
    chip.click()
    modal = page.locator("#vector-map-modal")
    modal.wait_for(state="visible")
    theme, label = themes[view]
    assert page.locator(f'#vector-map-modal input[value="{theme}"]').is_checked()
    season = page.locator("#vector-map-wind-season")
    assert season.is_disabled()
    page.locator('#vector-map-themes input[value="winds"]').check()
    page.locator('#vector-map-themes input[value="currents"]').check()
    assert season.is_enabled()
    season.select_option("midsummer")
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=120_000) as caught:
        page.locator("#btn-vector-map-export").click()
    root = ET.parse(caught.value.path()).getroot()
    layers = [g.get(f"{INKSCAPE}label") for g in root if g.tag == f"{SVG}g"]
    assert label in layers
    # Arrows wherever the world saved the winds and currents they are drawn from.
    import numpy as np
    saved = np.load(atlas_page.server.data_root / "worlds" / "world_professionalization"
                    / "world_data.npz").files
    if "season_midsummer_wind_u" in saved:
        assert "Midsummer winds" in layers
        keys = [g.get(f"{INKSCAPE}label") for g in root.iter(f"{SVG}g")]
        assert "Midsummer winds key" in keys
    if "current_u" in saved:
        assert "Ocean currents" in layers
    modal.wait_for(state="hidden")
    page.locator("#btn-export-dropdown .busy-spinner").wait_for(state="detached")

    # Greyscale is a toggle: the menu stays open for the projection after it.
    page.evaluate("selectMapView('relief')")
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    assert not page.locator("#btn-dl-view-svg").is_visible()
    page.locator("#btn-dl-greyscale").click()
    assert page.locator("#btn-dl-greyscale").get_attribute("aria-checked") == "true"
    assert page.locator("#export-dropdown-menu").is_visible()
    with page.expect_download(timeout=120_000) as caught:
        page.locator("#btn-dl-robinson").click()
    assert caught.value.suggested_filename.endswith("_grey.png")
    with Image.open(caught.value.path()) as grey:
        assert grey.mode in ("L", "LA")
    page.locator("#btn-export-dropdown .busy-spinner").wait_for(state="detached")

    # The heightmap, 16-bit, with its scale in the PNG text.
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    with page.expect_download(timeout=120_000) as caught:
        page.locator("#btn-dl-heightmap-16").click()
    assert caught.value.suggested_filename.endswith("_heightmap_16bit.png")
    with Image.open(caught.value.path()) as heightmap:
        assert heightmap.mode.startswith("I")
        scale = json.loads(heightmap.text["cartovox:heightmap"])
    assert scale["bits"] == 16 and scale["metres_per_step"] > 0
    atlas_page.failures.ignore_navigation_aborts = False
    page.locator("#btn-export-dropdown .busy-spinner").wait_for(state="detached")

    # The flat atlas look is a map look; shelf glow does not apply to it.
    page.locator("#map-view-menu > summary").click()
    looks = page.locator("#map-style-select")
    looks.wait_for(state="visible")
    looks.select_option("tints")
    page.wait_for_function(
        "document.getElementById('map-shallows-select').disabled === true")
    looks.select_option("natural")
    page.wait_for_function(
        "document.getElementById('map-shallows-select').disabled === false")
