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
    assert page.locator("#vector-map-projection").inner_text().startswith(
        "Uses this map's projection:")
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
