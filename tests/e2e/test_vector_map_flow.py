"""The layered vector map, from the Export menu to a file an editor opens.

A Delta V3 tester: "Other file formats like SVG, PDF, and such that allow
vector artists or world builders to just download and load into Illustrator
or Affinity, Inkscape, etc. would be very helpful." The journey opens the
setup from the grouped Export menu, downloads a PDF and then an SVG with a
layer left out, and reads both files back.
"""

from tests.e2e.map_shell import open_world_export_formats
import xml.etree.ElementTree as ET

import pytest


pytestmark = pytest.mark.e2e

SVG = "{http://www.w3.org/2000/svg}"
INKSCAPE = "{http://www.inkscape.org/namespaces/inkscape}"


def _open_setup(page):
    open_world_export_formats(page)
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
    open_world_export_formats(page)
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    page.keyboard.press("Escape")
    page.locator("#export-dropdown-menu").wait_for(state="hidden")
    assert page.evaluate("document.activeElement.id") == "btn-export-dropdown"

    modal = _open_setup(page)
    assert page.locator("#vector-map-projection").inner_text().strip()
    page.locator("#vector-preview-button").click()
    preview = page.locator("#vector-sheet-preview")
    preview.wait_for(state="visible", timeout=90000)
    assert preview.evaluate("img => img.naturalWidth > 0")
    page.locator("#vector-map-format").select_option("pdf")
    assert preview.is_hidden()
    assert page.locator("#btn-vector-map-export").inner_text() == "Download PDF"
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=120_000) as caught:
        page.locator("#btn-vector-map-export").click()
    pdf = caught.value
    assert pdf.suggested_filename.endswith("_vector_map.pdf")
    data = open(pdf.path(), "rb").read()
    assert data.startswith(b"%PDF-")
    assert b"/Subtype /Image" not in data, "a vector page, not a picture of one"
    # A PDF's setup stays open to say what the saved file measured.
    page.locator("#vector-map-preflight.is-measured").wait_for(state="visible", timeout=60_000)
    page.locator("#btn-vector-map-cancel").click()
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


def test_a_print_shop_poster_is_its_exact_size_in_cmyk_and_says_so(atlas_page):
    """1.1.3 DM1: a print shop asks for one flat CMYK page at the poster's
    exact size, fonts embedded, any picture at 300 dpi. The setup predicts
    that before the export and reads it back from the saved file after."""
    from world.pdf_preflight import inspect_pdf

    page = atlas_page.page
    atlas_page.open_fixture_world()
    modal = _open_setup(page)
    page.locator("#vector-map-format").select_option("pdf")
    colour = page.locator("#vector-map-colour")
    assert colour.is_enabled()
    page.locator("#vector-map-size").select_option("custom")
    custom = page.locator("#vector-map-custom")
    custom.wait_for(state="visible")
    page.locator("#vector-map-page-unit").select_option("mm")
    page.locator("#vector-map-page-width").fill("5000")
    page.wait_for_function("document.getElementById('btn-vector-map-export').disabled")
    page.locator("#vector-map-page-width").fill("600")
    page.locator("#vector-map-page-height").fill("400")
    page.wait_for_function("!document.getElementById('btn-vector-map-export').disabled")
    preflight = page.locator("#vector-map-preflight")
    page.wait_for_function(
        "/600 x 400 mm landscape/.test(document.getElementById('vector-map-preflight').textContent)")
    from clipped_text import format_rows, scan
    cut = [row for row in scan(page, "#vector-map-preflight, #vector-map-size-note")
           if not row["userText"]]
    assert not cut, format_rows(cut)

    page.locator("#vector-map-size").select_option("poster-18x24")
    custom.wait_for(state="hidden")
    colour.select_option("cmyk")
    page.locator('#vector-map-layers input[value="shaded-relief"]').check()
    page.wait_for_function("""() => {
      const text = document.getElementById('vector-map-preflight').textContent;
      return /^Will be: 24 x 18 in landscape, shaded relief 3\\d\\d dpi, CMYK$/.test(text);
    }""")

    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=180_000) as caught:
        page.locator("#btn-vector-map-export").click()
    pdf = caught.value
    assert pdf.suggested_filename.endswith("_vector_map-cmyk.pdf")
    measured = page.locator("#vector-map-preflight.is-measured")
    measured.wait_for(state="visible", timeout=120_000)
    atlas_page.failures.ignore_navigation_aborts = False
    line = preflight.inner_text()
    assert line.startswith("Checked in the file: 24 x 18 in landscape, shaded relief 3"), line
    assert line.endswith("CMYK, fonts embedded, one flat page"), line
    cut = [row for row in scan(page, "#vector-map-preflight") if not row["userText"]]
    assert not cut, format_rows(cut)

    facts = inspect_pdf(pdf.path())
    assert facts["pages"] == 1 and not facts["optional_content"]
    assert facts["page_in"] == [24.0, 18.0]
    assert facts["min_image_dpi"] >= 300
    assert facts["colour"] == "cmyk" and facts["output_intent"]["components"] == 4
    assert facts["fonts"] and facts["fonts_embedded"]
    page.locator("#btn-vector-map-cancel").click()
    modal.wait_for(state="hidden")
    page.locator("#btn-export-dropdown .busy-spinner").wait_for(state="detached")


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
    open_world_export_formats(page)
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
    open_world_export_formats(page)
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    assert not page.locator("#btn-dl-view-svg").is_visible()
    page.locator("#btn-dl-greyscale").click()
    assert page.locator("#btn-dl-greyscale").get_attribute("aria-checked") == "true"
    assert page.locator("#export-dropdown-menu").is_visible()
    with page.expect_download(timeout=120_000) as caught:
        page.select_option('#export-projection', 'btn-dl-robinson')
        page.locator('.export-projection').get_by_role('button', name='Download', exact=True).click()
    assert caught.value.suggested_filename.endswith("_grey.png")
    with Image.open(caught.value.path()) as grey:
        assert grey.mode in ("L", "LA")
    page.locator("#btn-export-dropdown .busy-spinner").wait_for(state="detached")

    # The heightmap, 16-bit, with its scale in the PNG text.
    open_world_export_formats(page)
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


def test_star_poster_uses_the_shared_print_setup_and_verifies_its_pdf(atlas_page):
    from playwright.sync_api import expect
    from pypdf import PdfReader
    from e2e.test_planet_observatory_flow import _open

    page, _ = _open(atlas_page)
    page.locator('#sky-export-what').select_option('poster:pdf')
    page.locator('#sky-export').click()
    modal = page.locator('#vector-map-modal')
    expect(modal).to_be_visible()
    expect(modal.locator('#vector-map-title')).to_have_text('Star-map wall poster', use_inner_text=True)
    expect(modal.locator('#vector-map-layers')).to_be_hidden()
    preflight = modal.locator('#vector-map-preflight')
    expect(preflight).to_contain_text('Will be: 36 x 24 in landscape, vector artwork, CMYK')
    modal.locator('#vector-map-size').select_option('custom')
    modal.locator('#vector-map-page-width').fill('20')
    modal.locator('#vector-map-page-height').fill('31')
    modal.get_by_label('Include an orrery inset').check()
    expect(preflight).to_contain_text('Will be: 31 x 20 in landscape, vector artwork, CMYK')
    with page.expect_download(timeout=120_000) as result:
        modal.locator('#btn-vector-map-export').click()
    assert result.value.suggested_filename.endswith('_star_poster-cmyk.pdf')
    pdf = PdfReader(result.value.path())
    assert pdf.trailer['/Root']['/OutputIntents'][0].get_object()['/OutputConditionIdentifier'] == 'FOGRA39'
    expect(preflight).to_contain_text(
        'Checked in the file: 31 x 20 in landscape, vector artwork, CMYK, fonts embedded, one flat page')
    assert modal.locator('.modal-content').evaluate('e => e.scrollWidth <= e.clientWidth + 1')
    modal.locator('#btn-vector-map-cancel').click()
    expect(modal).to_be_hidden()
    expect(page.locator('#sky-observatory')).to_be_visible()
    page.get_by_role('button', name='Close sky & planet', exact=True).click()
    page.locator('#btn-close-weather-year').click()
    open_world_export_formats(page)
    page.locator('#btn-dl-vector-map').click()
    expect(modal.locator('#vector-map-title')).to_have_text('Vector map', use_inner_text=True)
    expect(modal.locator('#vector-map-size')).to_have_value('a3')


def test_sea_chart_poster_downloads_on_the_waterman_butterfly(atlas_page):
    from pypdf import PdfReader
    from world.pdf_preflight import inspect_pdf

    page = atlas_page.page
    atlas_page.open_fixture_world()
    view = page.locator("#map-view-menu > summary")
    view.click()
    selector = page.locator("#map-projection-select")
    selector.select_option("waterman")
    page.wait_for_function("""() => AtlasMapProjection.activeId() === 'waterman'
      && !document.querySelector('#map-projection-select').disabled""", timeout=90_000)
    view.click()
    atlas_page.wait_for_map_ready()

    page.locator("#btn-export-dropdown").click()
    page.get_by_role("menuitem", name="Print a poster").click()
    page.locator('[data-export-format="btn-dl-sea-chart"]').click()
    page.locator("#vector-map-modal").wait_for(state="visible")
    assert not page.locator("#export-dropdown-menu").is_visible()
    assert page.locator("#vector-map-style").input_value() == "sea-chart"
    assert page.locator("#vector-map-name").inner_text() == "Sea chart poster"
    assert "Waterman butterfly" in page.locator("#vector-map-projection").inner_text()
    assert page.locator("#vector-map-size").input_value() == "poster-24x36"
    assert page.locator("#vector-map-land").input_value() == "flat"
    assert page.locator("#vector-map-colour").input_value() == "cmyk"
    assert page.locator("#vector-map-routes-label").inner_text() == "Sea lanes"
    for layer in ("harbours", "soundings", "sea-depths"):
        assert page.locator(f'input[name="vector-map-layer"][value="{layer}"]').is_checked()
    assert not page.locator('input[name="vector-map-layer"][value="shaded-relief"]').is_checked()
    page.wait_for_function("""() => document.getElementById('vector-map-preflight')
      .textContent.includes('36 x 24 in landscape, CMYK')""")

    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=180_000) as caught:
        page.locator("#btn-vector-map-export").click()
    path = caught.value.path()
    page.locator("#vector-map-preflight.is-measured").wait_for(state="visible", timeout=120_000)
    atlas_page.failures.ignore_navigation_aborts = False
    facts = inspect_pdf(path)
    assert facts["pages"] == 1 and facts["fonts_embedded"]
    assert facts["colour"] == "cmyk" and facts["page_in"] == [36.0, 24.0]
    text = PdfReader(path).pages[0].extract_text()
    assert "Sea chart" in text and "Waterman butterfly" in text and "Compass rose" in text


@pytest.mark.viewports("desktop", "laptop", "compact")
def test_sea_chart_is_findable_from_make_and_search(atlas_page):
    from playwright.sync_api import expect
    from e2e.browser_helpers import search_entry

    page = atlas_page.page
    atlas_page.open_fixture_world()
    projection = page.evaluate('AtlasMapProjection.activeId()')
    atlas_page.open_workspace('make', 'make')
    page.locator('[data-make-guide="artwork"]').click()
    page.get_by_role('button', name='Sea chart poster', exact=True).click()

    modal = page.locator('#vector-map-modal')

    def print_preset():
        expect(modal.get_by_role('heading', name='Sea chart poster')).to_be_visible()
        expect(modal.locator('#vector-map-style')).to_have_value('sea-chart')
        expect(modal.locator('#vector-map-size')).to_have_value('poster-24x36')
        expect(modal.locator('#vector-map-format')).to_have_value('pdf')
        expect(modal.locator('#vector-map-colour')).to_have_value('cmyk')
        expect(modal.locator('#vector-map-projection')).to_contain_text('Cahill butterfly')
        for layer in ('routes', 'harbours', 'soundings', 'sea-depths'):
            expect(modal.locator(f'input[name="vector-map-layer"][value="{layer}"]')).to_be_checked()
        expect(modal.locator('#vector-map-preflight')).to_contain_text('36 x 24 in landscape, CMYK')

    print_preset()
    modal.locator('#vector-map-size').select_option('poster-18x24')
    modal.locator('#btn-vector-map-cancel').click()

    search_entry(page).click()
    field = page.locator('.cmdk-input')
    result = page.locator('.cmdk-section[data-group="Export"] .cmdk-row', has_text='Sea chart poster')
    for query in ('sea chart', 'nautical chart', 'butterfly poster'):
        field.fill(query)
        expect(result).to_be_visible()
        expect(result).to_have_count(1)
    result.click()
    print_preset()
    assert page.evaluate('AtlasMapProjection.activeId()') == projection


def test_sea_chart_export_keeps_the_continent_and_region_views(atlas_page):
    from playwright.sync_api import expect
    from e2e.test_continent_map_flow import _drawn
    from e2e.test_continent_names_flow import _build_world as named_world, WORLD_NAME as NAMED_WORLD
    from world.continent_gazetteer import catalogue
    from world.region_generation import generate
    from world.region_maps import create_region

    world_dir, number = named_world()
    town = next(row for row in catalogue(str(world_dir), number)['places']
                if row['class'] in {'capital', 'city', 'town'})
    region = create_region(str(world_dir), {
        'kind': 'centre', 'lat': town['lat'], 'lon': town['lon'],
        'width': 50, 'height': 50, 'unit': 'mi',
    }, 'Sea chart region')['id']
    generate(str(world_dir), region, 'standard')

    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role('button', name=f'Open {NAMED_WORLD}', exact=True).click()
    atlas_page.wait_for_map_ready()
    for scope in ('continent', 'region'):
        page.evaluate("""([scope, number, region]) => scope === 'region'
          ? AtlasContinentMaps.instance.openRegion(region, 'standard')
          : AtlasContinentMaps.instance.openContinent(number)""", [scope, number, region])
        _drawn(page, 'relief')
        before = page.evaluate('AtlasContinentMaps.instance.captureMap()')
        page.locator('#btn-export-dropdown').click()
        page.get_by_role('menuitem', name='Sea chart poster of the whole world').click()
        modal = page.locator('#vector-map-modal')
        expect(modal.get_by_role('heading', name='Sea chart poster')).to_be_visible()
        expect(modal.locator('#vector-map-projection')).to_contain_text('Cahill butterfly')
        modal.locator('#btn-vector-map-cancel').click()
        assert page.evaluate('AtlasContinentMaps.instance.captureMap()') == before
