"""The polyhedral (icosahedron) world map, on screen and as a printable sheet.

A Delta V14 tester: "you should totally add this kind of polyhedral world
map. It looks great for hex grid." The journey shows the world on the
icosahedron's twenty faces in the World map, then exports the hex-gridded
sheet as a PNG of the look on screen and as an SVG with glue tabs.
"""

from tests.e2e.map_shell import open_world_export_formats
import xml.etree.ElementTree as ET

import pytest
from PIL import Image

pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop")]

SVG = "{http://www.w3.org/2000/svg}"
INKSCAPE = "{http://www.inkscape.org/namespaces/inkscape}"


def _open_setup(page):
    open_world_export_formats(page)
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    page.locator("#btn-dl-polyhedral-map").click()
    modal = page.locator("#polyhedral-map-modal")
    modal.wait_for(state="visible")
    return modal


def test_the_icosahedron_on_screen_and_as_a_folding_sheet(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('icosahedron')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'icosahedron'
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection=icosahedron')
        && document.querySelector('#active-map-img').complete
        && document.querySelector('#active-map-img').naturalWidth > 0
        && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""",
                           timeout=60000)
    shape = page.evaluate("""() => { const img = document.getElementById('active-map-img');
      const p = window.AtlasMapProjection; const f = p.activeToFraction(40, -20);
      return { aspect: img.naturalWidth / img.naturalHeight, back: p.activeFromFraction(f.x, f.y),
               faces: p.activeOutlines().length, sky: p.activeFromFraction(0.01, 0.01) }; }""")
    assert abs(shape["aspect"] - 2.117) < 0.05
    assert abs(shape["back"]["lon"] - 40) < 1e-6 and abs(shape["back"]["lat"] + 20) < 1e-6
    assert shape["faces"] == 20 and shape["sky"] is None

    modal = _open_setup(page)
    assert page.locator("#btn-polyhedral-map-export").inner_text() == "Download PNG"
    assert page.locator("#polyhedral-map-paper").is_hidden()
    page.locator("#polyhedral-map-pixels").select_option("2k")
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=120_000) as caught:
        page.locator("#btn-polyhedral-map-export").click()
    png = caught.value
    assert png.suggested_filename.endswith("_polyhedral_map.png")
    with Image.open(png.path()) as image:
        assert image.width == 2048 and image.height < 1300
    modal.wait_for(state="hidden")
    page.locator("#btn-export-dropdown .busy-spinner").wait_for(state="detached")

    _open_setup(page)
    page.locator("#polyhedral-map-format").select_option("svg")
    assert page.locator("#polyhedral-map-paper").is_visible()
    page.locator("#polyhedral-map-land").select_option("bands")
    page.locator("#polyhedral-map-hexes").select_option("20")
    page.locator("#polyhedral-map-tabs").check()
    with page.expect_download(timeout=120_000) as caught:
        page.locator("#btn-polyhedral-map-export").click()
    svg = caught.value
    atlas_page.failures.ignore_navigation_aborts = False
    assert svg.suggested_filename.endswith("_polyhedral_map.svg")
    root = ET.parse(svg.path()).getroot()
    layers = [g.get(f"{INKSCAPE}label") for g in root if g.tag == f"{SVG}g"]
    for name in ("Glue tabs", "Land by elevation", "Climate bands", "Hex grid", "Faces", "Title"):
        assert name in layers, name
    texts = {"".join(text.itertext()) for text in root.iter(f"{SVG}text")}
    assert {"ARCTIC", "EQUATOR", "Polyhedral world map"} <= texts
    page.locator(".interaction-notice.is-completed").filter(
        has_text="polyhedral_map.svg").wait_for(state="visible")
