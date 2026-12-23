"""Real units, height targets and sampling through the sculpting controls."""

import re
import shutil
from contextlib import contextmanager

import numpy as np
import pytest
from playwright.sync_api import expect

from test_continent_map_flow import WORLD_NAME, _build_world
from test_regional_refinement_followups_flow import _child_map
from test_sculpt_protection_flow import raise_sculptor
from tests.e2e.map_shell import SCULPT

pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop")]


def imperial(page):
    page.locator("#app-settings-launcher").click()
    page.locator('[data-settings-section="performance"]').click()
    page.locator('label:has(input[name="unit-system"][value="imperial"])').click()
    page.locator("[data-app-settings-close]").click()
    expect(page.locator("html")).to_have_attribute("data-unit-system", "imperial")


def alt_click(page, x, y):
    page.keyboard.down("Alt")
    try:
        page.mouse.click(x, y)
    finally:
        page.keyboard.up("Alt")


def map_point(page, selector):
    return page.locator(selector).evaluate("""el => {
      const r = el.getBoundingClientRect();
      for (const x of [0.55, 0.50, 0.60, 0.65]) {
        for (const y of [0.49, 0.45, 0.55, 0.4]) {
          const at = [r.x + r.width * x, r.y + r.height * y];
          if (document.elementFromPoint(...at) === el) return at;
        }
      }
      throw Error('The map centre is covered');
    }""")


def test_world_picks_and_saves_a_level_and_stages_each_height_mode(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.locator("#sculpt-tool-select").select_option("raise")
    page.wait_for_function("window.mapEditor.live?.ready")
    mode = page.locator("#editor-height-mode")
    x, y = map_point(page, "#active-map-img")
    height = page.evaluate("""([clientX, clientY]) => {
      const editor = window.mapEditor;
      const at = editor.mapCoordinate({clientX, clientY}, true);
      return editor.live.heightAt(at.lat, at.lon);
    }""", [x, y])
    alt_click(page, x, y)
    expect(mode).to_have_value("set")
    assert float(page.locator("#editor-target-input").input_value()) == pytest.approx(height, abs=.01)
    assert page.evaluate("mapEditor.pendingEdits.elevation_nudges.length") == 0

    target = page.locator("#editor-target-input")
    target.fill("125")
    target.press("Tab")
    palette = page.locator("#editor-sculpt-levels")
    with page.expect_response("**/sculpt-levels") as saved:
        palette.get_by_role("button", name="Save level").click()
    assert saved.value.json()["levels_m"] == [125]

    # Language changes update the displayed mode and saved-level controls.
    page.set_viewport_size({"width": 850, "height": 720})
    for language in ["de", "es", "fr", "pl", "pt", "en"]:
        # set() is fire-and-forget in the app: handing its pending promise
        # back to page.evaluate lets V8's inspector collect it while the
        # catalogue loads, which Playwright words as "Execution context was
        # destroyed" although the page never navigates (tests/
        # test_workspace_loading_browser.py's switch_language). Wait for the
        # controls to say the language changed instead.
        page.evaluate("lang => { void window.__atlasInterfaceLanguage.set(lang); }", language)
        page.wait_for_function("""lang => {
          if (document.documentElement.lang !== lang) return false;
          const wanted = ['Relative', 'Set|height-mode', 'Raise to', 'Lower to']
            .map(key => AtlasInterfaceLanguage.t(key));
          const shown = [...document.querySelectorAll('#editor-height-mode option')]
            .map(option => option.textContent);
          return shown.length === wanted.length && shown.every((text, at) => text === wanted[at]);
        }""", arg=language)
        assert mode.locator("option").all_text_contents() == page.evaluate("""() =>
          ['Relative', 'Set|height-mode', 'Raise to', 'Lower to'].map(key => AtlasInterfaceLanguage.t(key))""")
        assert palette.evaluate("""el => [...el.querySelectorAll('button,select')].every(
          node => node.scrollWidth <= node.clientWidth + 1 && node.scrollHeight <= node.clientHeight + 1)""")
    page.set_viewport_size({"width": 1440, "height": 900})

    for index, choice in enumerate(["set", "raise-to", "lower-to", "relative"], 1):
        mode.select_option(choice)
        page.mouse.click(*map_point(page, "#active-map-img"))
        page.wait_for_function("n => mapEditor.pendingEdits.elevation_nudges.length === n", arg=index)
        record = page.evaluate("mapEditor.pendingEdits.elevation_nudges.at(-1)")
        assert record.get("height_mode") == (None if choice == "relative" else choice)
        if choice != "relative":
            assert record["target_m"] == 125
    x, y = map_point(page, "#active-map-img")
    page.keyboard.down("Alt")
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 20, y, steps=3)
    page.mouse.up()
    page.keyboard.up("Alt")
    page.wait_for_function("mapEditor.pendingEdits.elevation_nudges.length === 5")
    assert page.evaluate("mapEditor.pendingEdits.elevation_nudges.at(-1).tool") == "lower"

    atlas_page.reload()
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.locator("#sculpt-tool-select").select_option("raise")
    mode.select_option("set")
    expect(palette.locator("option[value='125']")).to_have_text("125 m")
    palette.get_by_role("combobox").select_option("125")
    expect(target).to_have_value("125")
    with page.expect_response("**/sculpt-levels") as removed:
        palette.get_by_role("button", name="Remove level").click()
    assert removed.value.json()["levels_m"] == []


def test_world_stamp_svg_and_river_width_follow_display_units(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    imperial(page)
    raise_sculptor(page)
    tools = page.locator("#sculpt-tool-select")
    tools.select_option("stamp")
    expect(page.locator("#editor-radius-val")).to_contain_text("mi")
    tools.select_option("land")
    page.locator("#editor-island-shape").select_option("svg")
    expect(page.locator('label[for="editor-island-svg-size"]')).to_contain_text("mi")
    assert float(page.locator("#editor-island-svg-size").input_value()) == pytest.approx(400 / 1.609344)
    tools.select_option("river-line")
    page.locator("#river-draw-valley").check()
    expect(page.locator("#river-valley-width-value")).to_have_text("62 mi")
    page.locator("#editor-river-line-mode").select_option("suggest")
    expect(page.locator("#river-valley-width-value")).to_have_text("62 mi")


def test_continent_and_region_use_miles_and_sample_their_own_ground(atlas_page):
    from world import continent_generation, continents, region_generation, region_maps

    page = atlas_page.page
    work = _build_world()
    smallest = min(continents.analyse(str(work))["continents"],
                   key=lambda row: row["frames"]["standard"].frame.w * row["frames"]["standard"].frame.h)
    number = smallest["number"]
    frame = smallest["frames"]["standard"].frame
    continent_generation.generate(str(work), number, workers=2)
    rid = region_maps.create_region(str(work), {
        "kind": "centre", "lat": frame.lat0, "lon": frame.lon0, "width": 400, "height": 400, "unit": "km",
    }, "Sculpt units")["id"]
    region_generation.generate(str(work), rid, "standard")

    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    atlas_page.wait_for_map_ready()
    imperial(page)
    for subject, target in [("continent", number), ("region", rid)]:
        code = "n => AtlasContinentMaps.instance.openContinent(n)" if subject == "continent" else (
            "r => AtlasContinentMaps.instance.openRegion(r, 'standard')")
        assert page.evaluate(code, target)
        expect(page.locator("#continent-stage")).to_have_attribute("data-subject", subject)
        page.locator(SCULPT).click()
        panel = page.locator("#continent-sculpt")
        expect(panel).to_be_visible()
        expect(panel.locator("#continent-sculpt-size-field")).to_contain_text("mi")
        panel.locator('[data-sculpt-tool="stamp"]').click()
        expect(panel.locator("#continent-sculpt-size-field")).to_contain_text("mi")
        panel.locator('[data-sculpt-tool="raise"]').click()
        expect(panel.locator("#continent-sculpt-height-field")).to_contain_text("ft")
        mode = panel.locator("#continent-sculpt-height-mode")
        mode.select_option("relative")
        page.locator("#btn-zoom-in").click()
        page.wait_for_function("AtlasContinentMaps.instance.sculpt().live()?.ready", timeout=60_000)
        # Sample the exact pointer event the browser dispatched. Mouse clicks
        # can round a fractional screen coordinate onto the next fine cell.
        point = page.evaluate("""() => {
          const viewer = AtlasContinentMaps.instance;
          const canvas = document.querySelector('#continent-canvas');
          const r = canvas.getBoundingClientRect();
          const sample = (x, y) => {
            const {cx, cy, scale} = viewer.camera();
            return viewer.sculpt().liveHeight(cx + (x - r.left - canvas.clientWidth / 2) / scale,
              cy + (y - r.top - canvas.clientHeight / 2) / scale)?.now;
          };
          for (let dy = -.24; dy <= .25; dy += .025) {
            for (let dx = -.24; dx <= .25; dx += .025) {
              const x = Math.round(r.left + r.width * (.5 + dx));
              const y = Math.round(r.top + r.height * (.5 + dy));
              if (document.elementFromPoint(x, y)?.id !== 'continent-canvas' ||
                  !Number.isFinite(sample(x, y))) continue;
              canvas.addEventListener('pointerdown', event => {
                window.expectedPickedHeight = sample(event.clientX, event.clientY);
              }, {capture: true, once: true});
              return {x, y};
            }
          }
        }""")
        assert point, f"no visible ground on the {subject}"
        alt_click(page, point["x"], point["y"])
        expect(mode).to_have_value("set")
        field = panel.locator("#continent-sculpt-target")
        height = page.evaluate("window.expectedPickedHeight")
        assert height is not None
        assert float(field.input_value()) == pytest.approx(height / .3048, abs=.04)
        field.fill("10000")
        mode.select_option("raise-to")
        page.mouse.click(point["x"], point["y"])
        expect(panel).to_have_attribute("data-pending", "1", timeout=60_000)
        record = page.evaluate("AtlasContinentMaps.instance.sculpt().pending()[0]")
        assert record["height_mode"] == "raise-to" and record["target_m"] == pytest.approx(3048)
        assert record["made_on"]["map"] == subject
        panel.locator("#continent-sculpt-undo").click()

        panel.locator('[data-sculpt-tool="river"]').click()
        expect(panel.locator("#continent-sculpt-river-width-field")).to_contain_text("mi")
        panel.locator("#continent-sculpt-river-width").fill("10")
        panel.locator("#continent-sculpt-river-depth").fill("100")
        page.mouse.click(point["x"], point["y"])
        page.mouse.click(point["x"] + 28, point["y"] + 12)
        panel.locator('[data-sculpt-action="finish"]').click()
        expect(panel).to_have_attribute("data-pending", "1", timeout=60_000)
        record = page.evaluate("AtlasContinentMaps.instance.sculpt().pending()[0]")
        assert record["valley_width_km"] == pytest.approx(16.09344)
        assert record["cut_depth_m"] == pytest.approx(30.48)
        panel.locator("#continent-sculpt-undo").click()
        panel.locator("[data-panel-close]").click()


def test_a_refined_working_map_picks_its_simulated_height(atlas_page):
    page = atlas_page.page
    _child_map(atlas_page, "Height targets")
    page.locator("#region-project-refine-factor").select_option("4")
    page.locator("#region-project-refine").click()
    sculpt = page.locator('[data-region-project-tool="sculpt"]')
    expect(sculpt).to_be_enabled(timeout=60_000)
    imperial(page)
    sculpt.click()
    overlay = page.locator("#region-project-overlay")
    overlay.scroll_into_view_if_needed()
    box = overlay.bounding_box()
    expect(page.locator("#region-sculpt-size").locator("..")).to_contain_text("mi")
    with page.expect_response("**/refined-sculpt-height") as sampled:
        alt_click(page, box["x"] + box["width"] * .5, box["y"] + box["height"] * .5)
    assert sampled.value.ok
    expect(page.locator("#region-sculpt-height-mode")).to_have_value("set")
    target = page.locator("#region-sculpt-target")
    assert float(target.input_value()) == pytest.approx(sampled.value.json()["height_m"] / .3048, abs=.04)


@contextmanager
def opened_sheet(atlas_page, atlas_server, kind):
    page = atlas_page.page
    status, answer = page.evaluate("""async kind => {
      const response = await fetch('/api/flat-world/build', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({kind, name: 'Height targets on a sheet', seed: 5, detail: 'sketch',
          civilisation: 'none', generated_languages: 'no'}),
      });
      return [response.status, await response.json()];
    }""", kind)
    assert status == 200, answer
    world = answer["world_id"]
    world_dir = atlas_server.world_dir.parent / world
    try:
        job = page.wait_for_function("""id => {
          const view = window.flatSculptBuildStatus ||= {};
          if (!view.pending) {
            view.pending = true;
            fetch(`/api/generate/status?world_id=${encodeURIComponent(id)}&since=999999`)
              .then(response => response.json()).then(job => { view.job = job; })
              .finally(() => { view.pending = false; });
          }
          return ['completed', 'failed', 'cancelled'].includes(view.job?.status) && view.job;
        }""", arg=world, timeout=300000, polling=500).json_value()
        assert job["status"] == "completed", job
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world}"]').click()
        page.wait_for_function("id => state.activeWorldId === id", arg=world)
        atlas_page.wait_for_map_ready()
        yield world_dir
    finally:
        atlas_page.leave()
        if (world_dir / "flat_world.json").exists():
            shutil.rmtree(world_dir)


def test_flat_world_uses_miles_and_places_a_target_mark(atlas_page, atlas_server):
    page = atlas_page.page
    with opened_sheet(atlas_page, atlas_server, "flat"):
        imperial(page)
        toggle = page.locator("#btn-toggle-flat-world")
        if toggle.get_attribute("aria-pressed") == "false":
            toggle.click()
        page.locator("#flat-world-sculpt > summary").click()
        expect(page.locator("#flat-sculpt-radius").locator("..")).to_contain_text("mi")
        page.locator("#flat-sculpt-radius").fill("100")
        page.locator("#flat-sculpt-place").click()
        x, y = map_point(page, "#active-map-img")
        with page.expect_response(re.compile(r"/cell\?")) as sampled:
            alt_click(page, x, y)
        assert sampled.value.ok
        expect(page.locator("#flat-sculpt-height-mode")).to_have_value("set")
        field = page.locator("#flat-sculpt-target")
        assert float(field.input_value()) == pytest.approx(sampled.value.json()["surface"]["elevation_m"] / .3048, abs=.04)
        page.mouse.click(x, y)
        mark = page.evaluate("AtlasFlatWorldMap.instance.state().added[0]")
        assert mark["height_mode"] == "set" and mark["radius_km"] == pytest.approx(160.9344)


@pytest.mark.parametrize("kind", ["ringworld", "torus", "flat"])
def test_flat_sculpt_geometry(atlas_page, atlas_server, kind):
    """A round dab stays under the pointer and survives review and rebuild."""
    from test_sculpt_review_flow import wait_review
    from world.flat_hydrology import LEVEL_GROUND_M

    page = atlas_page.page
    with opened_sheet(atlas_page, atlas_server, kind) as world_dir:
        if page.locator("#btn-close-flat-world").is_visible():
            page.locator("#btn-close-flat-world").click()
        raise_sculptor(page)
        page.locator("#sculpt-tool-select").select_option("raise")
        page.wait_for_function("mapEditor.live?.ready")
        with np.load(world_dir / "world_data.npz") as saved:
            old = saved["elevation"]
        h, w = old.shape
        sheet = page.evaluate("mapEditor.live.grid.sheet")
        assert sheet["edge"] == {"ringworld": "ring", "torus": "torus", "flat": "sea"}[kind]
        radius = sheet["height_km"] * .075
        page.evaluate("km => mapEditor.setBrushRadiusKm(km)", radius)
        rect = page.evaluate("""AtlasMapGeometry.geoRectForImage(
            document.querySelector('#active-map-img'), null)""")
        for row in (h // 2, round(.15 * h)):
            x = rect["left"] + rect["width"] * .5
            y = rect["top"] + rect["height"] * row / h
            page.mouse.click(x, y)
            page.mouse.move(x + 1, y)
            page.mouse.move(x, y)
            ring = page.locator(".sculpt-brush-ring").first
            expect(ring).to_be_visible()
            box = ring.bounding_box()
            assert box["width"] / box["height"] == pytest.approx(1, abs=.02)
            assert box["x"] + box["width"] / 2 == pytest.approx(x, abs=1)
            assert box["y"] + box["height"] / 2 == pytest.approx(y, abs=1)
        def live_delta():
            return np.array(page.evaluate("""() => {
              const l = mapEditor.live;
              return Array.from(l.committed, (z, i) => z - l.saved[i]);
            }""")).reshape(h, w)

        live = live_delta()
        for dab in (live[:h // 3], live[h // 3:]):
            rows, cols = np.where(dab > .01)
            assert np.ptp(cols) + 1 == pytest.approx(h * .15, abs=1)
            assert np.ptp(rows) + 1 == pytest.approx(h * .15, abs=1)
        # A long edge-parallel stroke must stay straight on the belt.
        y = rect["top"] + rect["height"] * .8
        page.mouse.move(rect["left"] + rect["width"] * .32, y)
        page.mouse.down()
        page.mouse.move(rect["left"] + rect["width"] * .68, y, steps=16)
        page.mouse.up()
        live = live_delta()
        rows, cols = np.where(live[round(.66 * h):] > .01)
        assert np.ptp(rows) + 1 == pytest.approx(h * .15, abs=2)
        assert np.ptp(cols) + 1 == pytest.approx(w * .36 + h * .15, abs=2)
        page.locator("#btn-apply-resimulate").click()
        wait_review(page)
        with page.expect_response("**/resimulate") as job:
            page.locator("#text-input-submit").click()
        assert job.value.ok
        page.wait_for_function("!state.isGenerating", timeout=90000)
        with np.load(world_dir / "world_data.npz") as saved:
            # The rebuild lifts hollows of up to 10 cm to level ground, so that
            # they drain (flat_hydrology.LEVEL_GROUND_M). Nothing else moves.
            lifted = saved["elevation"] - old - live
            assert lifted.min() >= -.002 and lifted.max() <= LEVEL_GROUND_M + .002
            assert np.count_nonzero(lifted > .002) <= 10
