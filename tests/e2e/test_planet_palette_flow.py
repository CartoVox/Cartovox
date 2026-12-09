"""Choose a planet's colours in the World map and follow them to its outputs."""
import io
from urllib.parse import urljoin

import pytest
from PIL import Image
from playwright.sync_api import expect

from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def _settings(page):
    menu = page.locator("#map-view-menu")
    if menu.get_attribute("open") is None:
        menu.locator("summary").first.click()
    choice = page.locator("#map-planet-palette-select")
    expect(choice).to_be_enabled()
    return choice


def _choose(atlas_page, palette):
    page = atlas_page.page
    with page.expect_response(lambda response: response.request.method == "PATCH"
                              and response.url.endswith("/presentation")) as saved:
        _settings(page).select_option(palette)
    assert saved.value.ok
    page.wait_for_function("""palette => (state.mapPresentation?.planet_palette || 'earth') === palette
      && document.querySelector('#map-planet-palette-select').getAttribute('aria-busy') === 'false'""",
                           arg=palette, timeout=90_000)
    atlas_page.wait_for_map_ready()


def _pixels(atlas_page, href):
    response = atlas_page.page.request.get(urljoin(atlas_page.server.url, href))
    assert response.ok, response.text()
    return Image.open(io.BytesIO(response.body())).convert("RGB").tobytes()


@pytest.mark.viewports("desktop", "compact")
def test_planet_palette_follows_look_and_reopens_in_all_languages(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    choice = _settings(page)
    expect(choice).to_have_value("earth")
    page.locator("#map-style-select").select_option("graphical")
    page.wait_for_function("""() => state.mapPresentation?.map_style === 'graphical'
      && document.querySelector('#map-style-select').getAttribute('aria-busy') === 'false'""")
    atlas_page.wait_for_map_ready()
    image = page.locator("#active-map-img")
    earth = _pixels(atlas_page, image.get_attribute("src"))
    _choose(atlas_page, "red_leaf")
    assert _pixels(atlas_page, image.get_attribute("src")) != earth

    for language, text in (("de", "Rotes Laub"), ("fr", "Feuillage rouge"), ("es", "Follaje rojo"),
                           ("pt", "Folhagem vermelha"), ("pl", "Czerwone liście"), ("en", "Red leaf")):
        page.evaluate("lang => { void __atlasInterfaceLanguage.set(lang); }", language)
        expect(choice.locator("option:checked")).to_have_text(text, timeout=30_000)
        clipped = [row for row in scan(page, "#map-planet-palette-select, label[for='map-planet-palette-select'] > span")
                   if "map-planet-palette" in row["selector"]]
        assert not clipped, format_rows(clipped)

    atlas_page.reload()
    atlas_page.open_fixture_world()
    expect(_settings(page)).to_have_value("red_leaf")
    expect(page.locator("#map-style-select")).to_have_value("graphical")
    _choose(atlas_page, "earth")
    assert _pixels(atlas_page, image.get_attribute("src")) == earth


@pytest.mark.viewports("desktop")
def test_planet_palette_reaches_globe_ground_and_atmosphere(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("world", "studio")
    page.locator("#world-planet").scroll_into_view_if_needed()
    if page.locator("#btn-fold-planet").get_attribute("aria-expanded") == "false":
        page.locator("#btn-unfold-planet").click()
    page.wait_for_function("() => planetGlobe?.material?.map?.image?.src?.includes('globe=1')",
                           timeout=60_000)
    texture = "planetGlobe.material.map.image.src"
    earth = _pixels(atlas_page, page.evaluate(texture))
    _choose(atlas_page, "violet")
    page.locator("#map-view-menu > summary").click()
    page.wait_for_function(f"""() => {texture}.includes('-violet')
      && planetGlobe.sky.atmosphere === '#b48aee'""", timeout=60_000)
    assert _pixels(atlas_page, page.evaluate(texture)) != earth


@pytest.mark.viewports("desktop")
def test_planet_palette_reaches_current_map_download(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    archive = atlas_page.server.world_dir / "world_data.npz"
    before = archive.read_bytes()
    atlas_page.open_map_library()
    page.locator("#map-download-menu > summary").click()
    link = page.locator("#btn-download-current-map")
    earth = _pixels(atlas_page, link.get_attribute("href"))
    page.locator("#map-download-menu > summary").click()
    _choose(atlas_page, "ochre")
    page.locator("#map-view-menu > summary").click()
    atlas_page.open_map_library()
    page.locator("#map-download-menu > summary").click()
    with page.expect_download(timeout=90_000) as download:
        page.locator("#btn-download-current-map").click()
    output = tmp_path / "ochre.png"
    download.value.save_as(output)
    with Image.open(output) as drawn:
        assert drawn.convert("RGB").tobytes() != earth
    assert archive.read_bytes() == before
