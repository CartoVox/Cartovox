"""Classic lenses through the World map, its output tools and generation controls."""
import json
import re
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image
from playwright.sync_api import expect

from tests.e2e.map_shell import open_world_export_formats
from tests.e2e.test_map_names_flow import SHOWN, _name_the_fixture
from world.presentation import sheet_aspect

pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop")]
PROJECTIONS = ("orthographic", "winkel-tripel", "sinusoidal", "goode-homolosine")


def _open_picker(page):
    summary = page.locator("#map-view-menu > summary")
    if summary.get_attribute("aria-expanded") != "true":
        summary.click()


def _show(atlas_page, projection):
    page = atlas_page.page
    _open_picker(page)
    page.locator("#map-projection-select").select_option(projection)
    page.wait_for_function("""id => {
      const image = document.querySelector('#active-map-img');
      return AtlasMapProjection.activeId() === id
        && image.getAttribute('src')?.includes('projection=' + id)
        && image.complete && image.naturalWidth > 0
        && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true';
    }""", arg=projection, timeout=60_000)


def test_lenses_show_and_download_their_own_picture(atlas_page):
    page = atlas_page.page
    _name_the_fixture(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    for projection in PROJECTIONS:
        _show(atlas_page, projection)
        page.wait_for_function(SHOWN, timeout=30_000)
        page.locator(".map-grid-lines").wait_for(state="visible")
        assert page.evaluate("""() => {
          const grid = document.querySelector('.map-grid-lines').getAttribute('d');
          return grid.length > 0 && !grid.includes('NaN');
        }""")
        assert page.evaluate("""() => {
          const groups = [...document.querySelectorAll('#map-name-layer .map-name')];
          const svg = document.querySelector('#map-name-layer > svg');
          const frame = svg.getBoundingClientRect();
          const lens = AtlasMapProjection;
          return groups.length > 0 && groups.every(group => {
            const b = group.getBoundingClientRect();
            return lens.atlasBoxOnSheet(lens.activeId(), (b.left-frame.left)/frame.width,
              (b.top-frame.top)/frame.height, (b.right-frame.left)/frame.width,
              (b.bottom-frame.top)/frame.height);
          });
        }""")
        if projection == "goode-homolosine":
            assert page.evaluate("""() => {
              const lens = AtlasMapProjection;
              const d = AtlasMapAnnotations.segments([[-70, 50], [-10, 50]]);
              const area = AtlasMapAnnotations.ringRuns([[-70, 48], [-10, 48], [-10, 52], [-70, 52]]);
              return d.length === 2 && area.length === 2
                && !lens.activeFromFraction((d[0].at(-1).x + d[1][0].x) / 2000, d[0].at(-1).y / 500);
            }""")
        page.keyboard.press("Escape")
        open_world_export_formats(page)
        chip = page.locator(f"#btn-dl-{projection}")
        expect(chip).to_have_attribute("aria-current", "true")
        page.select_option("#export-projection", f"btn-dl-{projection}")
        with page.expect_download(timeout=60_000) as result:
            page.locator(".export-projection").get_by_role("button", name="Download").click()
        with Image.open(result.value.path()) as picture:
            assert picture.width / picture.height == pytest.approx(sheet_aspect(projection), abs=.05)
            alpha = np.asarray(picture.convert("RGBA"))[..., 3]
            assert alpha[0, 0] == 0 and alpha[alpha.shape[0] // 2, alpha.shape[1] // 2] == 255
        expect(page.locator("#btn-export-dropdown .busy-spinner")).to_have_count(0)


def test_goode_vector_exports_keep_graticule_and_live_names(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _show(atlas_page, "goode-homolosine")
    page.keyboard.press("Escape")
    atlas_page.failures.ignore_navigation_aborts = True
    for kind in ("svg", "pdf"):
        open_world_export_formats(page)
        page.locator("#btn-dl-vector-map").click()
        expect(page.locator("#vector-map-projection")).to_contain_text("Interrupted Goode homolosine")
        page.locator("#vector-map-format").select_option(kind)
        page.locator('#vector-map-layers input[value="graticule"]').check()
        with page.expect_download(timeout=120_000) as downloaded:
            page.locator("#btn-vector-map-export").click()
        if kind == "svg":
            root = ET.parse(downloaded.value.path()).getroot()
            paths = [node for node in root.iter() if node.tag.endswith("path")]
            assert any(node.get("d", "").count("M") > 5 for node in paths)
            assert any(node.tag.endswith("text") for node in root.iter())
            assert "Graticule" in downloaded.value.path().read_text()
        else:
            assert downloaded.value.path().read_bytes().startswith(b"%PDF-")
    atlas_page.failures.ignore_navigation_aborts = False


def test_large_map_download_uses_the_selected_lens(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-large-map").click()
    picker = page.locator("#large-map-projection")
    picker.select_option("orthographic")
    assert set(PROJECTIONS) <= set(picker.locator("option").evaluate_all("options => options.map(o => o.value)"))
    page.locator("#large-map-size").select_option("custom")
    page.locator("#large-map-custom").fill("1024")
    page.wait_for_function("""() => document.getElementById('world-large-map')?.dataset.plan === 'fits'
      && /1,024/.test(document.getElementById('large-map-estimate')?.textContent || '')""", timeout=60_000)
    page.locator("#large-map-start").click()
    download = page.locator("#large-map-download")
    download.wait_for(state="visible", timeout=120_000)
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=60_000) as result:
        download.click()
    atlas_page.failures.ignore_navigation_aborts = False
    with Image.open(result.value.path()) as picture:
        assert picture.size == (1024, 1024)


def test_atlas_can_draw_a_goode_plate_without_resimulating(atlas_page):
    page = atlas_page.page
    root = atlas_page.server.world_dir
    config_path = root / "world_config.json"
    cfg = json.loads(config_path.read_text())
    cfg.update(plate_width_world=480, atlas_supersample=1, atlas_memory_guard=False)
    config_path.write_text(json.dumps(cfg))
    fields = (root / "world_data.npz").read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("world", "atlas")
    page.locator(".atlas-generate > summary").click()
    page.locator("#atlas-generate-world").check()
    page.locator("#atlas-generate-continents").uncheck()
    page.locator("#atlas-generate-world-format").select_option("projected")
    picker = page.locator("#atlas-generate-projection")
    picker.select_option("goode-homolosine")
    assert set(PROJECTIONS) <= set(picker.locator("option").evaluate_all("options => options.map(o => o.value)"))
    page.locator("#atlas-generate-quality").select_option("draft")
    with page.expect_response(lambda r: "/atlas/render-variants" in r.url and r.request.method == "POST") as started:
        page.locator("#atlas-generate-submit").click()
    assert started.value.status == 200
    assert started.value.request.post_data_json["atlas_options"]["projection"] == "goode-homolosine"
    page.wait_for_function("""() => document.querySelector('#generation-modal').dataset.interactionState === 'completed'
      && !state.isGenerating""", timeout=90_000)
    page.locator("#btn-close-modal").click()
    expect(page.locator("#atlas-plate-img")).to_have_attribute("src", re.compile("00-world"))
    summary = json.loads((root / "world_summary.json").read_text())
    assert any(row["projection"] == "goode-homolosine" for row in summary["atlas_plates"])
    assert (root / "world_data.npz").read_bytes() == fields


@pytest.mark.viewports("desktop", "compact")
def test_projection_text_fits_in_all_interface_languages(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _show(atlas_page, "orthographic")
    check_select = """(el, value) => {
      const style = getComputedStyle(el);
      const width = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight) + 2;
      const ctx = document.createElement('canvas').getContext('2d');
      ctx.font = style.font;
      return ctx.measureText([...el.options].find(o => o.value === value).text).width <= el.clientWidth - width + 1;
    }"""
    for language in ("en", "de", "fr", "es", "pt", "pl"):
        page.evaluate("language => atlasAppSettings.set({appearance: {language}})", language)
        expect(page.locator("html")).to_have_attribute("lang", language)
        picker = page.locator("#map-projection-select")
        assert picker.evaluate(check_select, "orthographic"), (language, atlas_page.viewport["name"])
        page.keyboard.press("Escape")
        open_world_export_formats(page)
        for projection in PROJECTIONS:
            chip = page.locator(f"#btn-dl-{projection}")
            assert chip.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        page.keyboard.press("Escape")
        page.locator("[data-app-settings-launcher]:visible").click()
        page.locator('[data-settings-section="creation"]').click()
        defaults = page.locator('[name="gen-map-projection"]')
        for projection in PROJECTIONS:
            expect(defaults.locator(f'option[value="{projection}"]')).to_have_count(1)
        defaults.select_option("goode-homolosine")
        expect(defaults).to_have_value("goode-homolosine")
        assert defaults.evaluate(check_select, "goode-homolosine"), (language, atlas_page.viewport["name"])
        assert page.locator("#header-map-projection").locator('[value="goode-homolosine"]').text_content() == (
            defaults.locator('[value="goode-homolosine"]').text_content())
        page.locator("[data-app-settings-close]").click()
        _open_picker(page)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
