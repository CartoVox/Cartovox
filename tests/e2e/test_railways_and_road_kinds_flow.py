"""Railways and kinds of road (tester request, Delta V6).

"I also need a rail line option with the road option. Different kinds of
roads would be really helpful too."

This builds seed 993 at Sketch, opens the Sculptor's Road tool, draws a main
line between two towns and a causeway between two others with its Kind
select, applies them (a rebuild that starts at the peoples), and reads them
back: a Railway line and a causeway in the world's GeoJSON, a Railways
category on the live map, "1 railway you drew" on the Realms & settlements
row, and the train in Travel, riding the line far faster than a walker.
The terrain is the same member for member throughout.
"""
from e2e.browser_helpers import wait_for_saved as _wait_for
import dataclasses
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_railways_journey"
GROUND = ("elevation", "temp_annual", "precip_annual", "biome_id", "river_discharge_m3s")


def _build_world():
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=993, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=993,
                        name="Railways Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _ground(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        return {name: hashlib.sha256(saved[name].tobytes()).hexdigest()
                for name in GROUND if name in saved.files}


def _features(world_dir, kind):
    features = json.loads((world_dir / "world_features.geojson").read_text())["features"]
    return [row["properties"] for row in features if row["properties"].get("type") == kind]




def _settle(page):
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=300_000)
    view = page.locator("#btn-view-generated-world")
    if view.is_visible():
        view.click()


def _screen(page, lat, lon):
    point = page.evaluate("""([lat, lon]) => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      return AtlasMapGeometry.latLonToPoint(rect, lat, lon);
    }""", [lat, lon])
    return point["x"], point["y"]


@pytest.mark.viewports('desktop', reason='a real rebuild is the point; the controls are covered elsewhere')
@pytest.mark.merge_on_demand
def test_a_rail_line_and_a_causeway_are_drawn_built_and_travelled(atlas_page, tmp_path):
    page = atlas_page.page
    world_dir = _build_world()
    ground = _ground(world_dir)
    assert _features(world_dir, "Railway") == []
    summary = json.loads((world_dir / "world_summary.json").read_text())
    atlas_page.reload()
    card = page.get_by_role("button", name="Open Railways Journey", exact=True)
    card.wait_for(state="visible")
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('Railways Journey')")
    atlas_page.wait_for_map_ready()

    # 1. The Road tool's Kind select: every kind of road, two railway lines
    #    the sea lane, and the canal and dam waterworks (1.0.2), each label
    #    whole on one line.
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('road')
    page.locator("#editor-road-control").wait_for(state="visible")
    kind = page.locator("#editor-road-class")
    assert page.locator('label[for="editor-road-class"]').inner_text().strip() == "Kind"
    values = kind.evaluate("el => [...el.options].map(o => o.value)")
    assert values == ["royal", "trunk", "spur", "cart", "pass", "causeway", "track",
                      "footpath", "old", "mainline", "branch", "sea_lane", "river_service", "canal",
                      "dam"]
    labels = kind.evaluate("el => [...el.options].map(o => o.textContent.trim())")
    assert all("…" not in label and len(label) <= 12 for label in labels), labels
    # The closed select shows its whole label (no clipping).
    for value in ("causeway", "mainline", "branch"):
        kind.select_option(value)
        assert kind.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), value

    places = ([(f"C{i}", row) for i, row in enumerate(summary["cradles"], 1)]
              + [(f"s{i}", row) for i, row in enumerate(summary["secondary_centres"], 1)])
    page.locator("#btn-minimize-sculptor").click()

    def on_sheet(lat, lon):
        x, y = _screen(page, lat, lon)
        return page.evaluate("""([x, y]) => {
          const img = document.getElementById('active-map-img');
          const el = document.elementFromPoint(x, y);
          return Boolean(el) && (el === img || Boolean(el.closest?.('svg')
            && document.getElementById('map-container')?.contains(el)));
        }""", [x, y])

    def apart(a, b):
        ax, ay = _screen(page, a["lat"], a["lon"])
        bx, by = _screen(page, b["lat"], b["lon"])
        return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5

    shown = [(role, row) for role, row in places if on_sheet(row["lat"], row["lon"])]
    pairs = sorted(((apart(a, b), ra, a, rb, b)
                    for i, (ra, a) in enumerate(shown) for rb, b in shown[i + 1:]
                    if apart(a, b) >= 90),
                   key=lambda pair: pair[0])
    pairs = [pair for pair in pairs
             if on_sheet((pair[2]["lat"] + pair[4]["lat"]) / 2,
                         (pair[2]["lon"] + pair[4]["lon"]) / 2)]
    # The line joins two towns a walker can also reach, so the two journeys
    # compare: the nearest such pair on the sheet.
    from world.travel import solve_travel_route

    def walkable(pair):
        try:
            solve_travel_route(str(world_dir), pair[1], pair[3], "foot")
        except ValueError:
            return False
        return True

    rail_pair = next(pair for pair in pairs if walkable(pair))
    road_pair = next(pair for pair in pairs
                     if {pair[1], pair[3]}.isdisjoint({rail_pair[1], rail_pair[3]}))

    def draw(pair, value, name):
        # The Sculptor is folded down while drawing; unfold it for the fields.
        if not page.locator("#editor-road-name").is_visible():
            page.locator("#btn-minimize-sculptor").click()
        page.locator("#editor-road-name").wait_for(state="visible")
        page.locator("#editor-road-name").fill(name)
        page.locator("#editor-road-class").select_option(value)
        page.locator("#btn-minimize-sculptor").click()
        _gap, _ra, first, _rb, second = pair
        bend = {"lat": (first["lat"] + second["lat"]) / 2,
                "lon": (first["lon"] + second["lon"]) / 2}
        for place in (first, bend, second):
            x, y = _screen(page, place["lat"], place["lon"])
            page.mouse.click(x, y)
        page.keyboard.press("Enter")
        page.wait_for_function("""(name) => window.mapEditor.pendingEdits.feature_removals
          .some(row => row.action === 'draw' && row.name === name)""", arg=name)
        return page.evaluate("""(name) => window.mapEditor.pendingEdits.feature_removals
          .find(row => row.name === name)""", name)

    rail = draw(rail_pair, "mainline", "The Iron Way")
    assert rail["feature_type"] == "railway" and rail["road_class"] == "mainline"
    assert all(rail["ends"]), rail["ends"]
    causeway = draw(road_pair, "causeway", "The Dyke")
    assert causeway["feature_type"] == "road" and causeway["road_class"] == "causeway"
    # Waiting on the map: a railway with its ties, a causeway in its own symbol.
    page.locator("#sculpt-map-overlay .sculpt-road.is-railway .sculpt-road-ties").first.wait_for(
        state="attached")
    page.locator("#sculpt-map-overlay .sculpt-road.is-kind-causeway").first.wait_for(
        state="attached")
    page.screenshot(path=str(tmp_path / "railways-pending.png"))
    page.locator("#btn-minimize-sculptor").click()
    pending = page.locator("#sculpt-pending-list").inner_text()
    assert "main line" in pending and "causeway" in pending

    # 2. Applied: only the peoples rebuild, and both are the author's.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    page.locator("#text-input-submit").click()
    _wait_for(lambda: _features(world_dir, "Railway"), "the railway")
    _settle(page)
    rails = _features(world_dir, "Railway")
    assert [(row["name"], row["route_class"]) for row in rails] == [("The Iron Way", "mainline")]
    assert sorted(rails[0]["endpoints"]) == sorted([rail_pair[1], rail_pair[3]])
    roads = [row for row in _features(world_dir, "Road") if row.get("source") == "author"]
    assert [(row["name"], row.get("road_kind")) for row in roads] == [("The Dyke", "causeway")]
    assert _ground(world_dir) == ground
    lore = page.evaluate(
        f"async () => (await fetch('/api/worlds/{WORLD_ID}/lore-map')).json()")
    assert any(route["name"] == "The Iron Way" and route["category"] == "railways"
               for route in lore["routes"])
    assert any(row["id"] == "railways" and row["count"] == 1 for row in lore["categories"])
    page.locator("#world-realms [data-realms-roads]").filter(
        has_text="1 railway you drew").wait_for(state="attached")

    # The live map draws them: the Landmarks overlay's railway and causeway.
    page.evaluate("""() => { state.loreOverlayEnabled = true;
      state.loreOverlayCategories.add('railways'); state.loreOverlayCategories.add('roads');
      window.AtlasWorldExploration?.renderLoreOverlay?.(); }""")
    page.screenshot(path=str(tmp_path / "railways-built.png"))

    # 3. Travel: the train rides the line, far faster than a walker.
    atlas_page.open_fixture_journey_setup()
    start = page.locator("#travel-start")
    start.wait_for(state="visible")
    page.wait_for_function("!document.querySelector('#travel-start').disabled")
    start.select_option(rail_pair[1])
    page.locator("#travel-end").select_option(rail_pair[3])
    mode = page.locator("#travel-mode")
    assert "rail" in mode.evaluate("el => [...el.options].map(o => o.value)")

    def journey(value):
        # Between 1100 and 1520 px a result folds the setup away to give the
        # route map its room (9bae14bc): open it again for the next journey.
        if 'is-panel-collapsed' in (page.locator('#travel-setup').get_attribute('class') or ''):
            page.locator('#travel-setup-toggle').click()
        mode.select_option(value)
        with page.expect_response("**/travel/route") as answer:
            page.get_by_role("button", name="Calculate journey", exact=True).click()
        page.locator("#travel-results").get_by_text(
            "Estimated time", exact=True).wait_for(state="visible")
        return answer.value.json()

    walked = journey("foot")
    ridden = journey("rail")
    assert ridden["mode_label"] == "By rail" and ridden["rail_share"] > 0.5
    assert ridden["travel_days"] < walked["travel_days"] / 4
    page.locator("#travel-report").get_by_text("On the railway", exact=True).wait_for(
        state="visible")
    page.screenshot(path=str(tmp_path / "railways-travel.png"))
