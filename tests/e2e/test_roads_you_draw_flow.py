"""Roads on a world built without them (tester request, Delta V5).

"So I generated my world without roads, is it not possible to draw roads
after generation?"

This builds seed 993 at Sketch with roads and sea lanes off, and on the saved
world: reads Roads on the world dashboard's Realms & settlements row ("only
the roads you draw · none drawn yet"), switches generated roads on there --
a rebuild that starts at the peoples -- then draws a road with the
Sculptor's Road tool from one town to another, names it, sees it waiting on
the map and in the pending list, applies it, and reads it back from the
rebuilt world as author canon in every place roads are read. The terrain is
the same member for member throughout.
"""
import dataclasses
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_roads_journey"
GROUND = ("elevation", "temp_annual", "precip_annual", "biome_id", "river_discharge_m3s")


def _build_world():
    from generate import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=993, out_dir=str(world_dir),
                                  build_roads=False, build_sea_lanes=False)
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=993,
                        name="Roads Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _ground(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        return {name: hashlib.sha256(saved[name].tobytes()).hexdigest()
                for name in GROUND if name in saved.files}


def _roads(world_dir):
    """The world's roads as every reader gets them: its GeoJSON's Road lines."""
    features = json.loads((world_dir / "world_features.geojson").read_text())["features"]
    return [row["properties"] for row in features
            if row["properties"].get("type") == "Road"]


def _wait_for(predicate, what, timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    raise AssertionError(f"{what} did not happen in {timeout} s")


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


def test_roads_switched_on_and_a_drawn_road_is_built(atlas_page):
    if atlas_page.viewport["name"] != "desktop":
        pytest.skip("two real rebuilds are the point; the controls are covered elsewhere")
    page = atlas_page.page
    world_dir = _build_world()
    ground = _ground(world_dir)
    assert _roads(world_dir) == []
    summary = json.loads((world_dir / "world_summary.json").read_text())
    assert len(summary["cradles"]) >= 2
    atlas_page.reload()
    card = page.get_by_role("button", name="Open Roads Journey", exact=True)
    card.wait_for(state="visible")
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('Roads Journey')")

    # 1. The dashboard row says the world has none, and switches them on.
    row = page.locator('#world-realms[data-realms-host="row"]')
    atlas_page.open_world_panel()
    row.wait_for(state="visible")
    row.locator("[data-realms-roads]").filter(
        has_text="Roads: only your own · none drawn yet · only your own sea lanes · none yet").wait_for()
    row.locator('[data-realms-action="change"]').click()
    row.locator(".realms-form").wait_for(state="visible")
    assert row.locator('[data-realms-field="roads"]').input_value() == "authored"
    assert row.locator('[data-realms-field="lanes"]').input_value() == "authored"
    row.locator('[data-realms-field="roads"]').select_option("generated")
    row.locator("[data-realms-cost]").filter(has_text="Rebuilds from the peoples onward").wait_for()
    with page.expect_response(lambda response:
            response.url.endswith('/civilisation')
            and response.request.method == 'POST'
            and not response.request.post_data_json.get('preview')) as started:
        row.locator('[data-realms-action="apply"]').click()
    body = started.value.json()
    assert started.value.ok and body["label"] == "Roads: Generated roads"
    assert body["price"]["starts_at"] == "peoples"
    _wait_for(lambda: _roads(world_dir), "the generated roads")
    _settle(page)
    generated = len(_roads(world_dir))
    config = json.loads((world_dir / "world_config.json").read_text())
    assert config["build_roads"] is True and config["build_sea_lanes"] is False
    assert _ground(world_dir) == ground
    page.locator("#world-realms [data-realms-roads]").filter(
        has_text="Roads: generated · only your own sea lanes").wait_for(state="attached")

    # 2. The Sculptor's Road tool: whose roads head it, then a road is drawn
    #    from one town to another, named, and waits on the map.
    page.keyboard.press("Escape")
    atlas_page.open_workspace("world", "studio")
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('road')
    page.locator("#editor-road-control").wait_for(state="visible")
    page.locator('#editor-road-source[data-realms-host="roads"] [data-realms-line]').filter(
        has_text="Roads: generated").wait_for()
    page.locator("#editor-road-name").fill("The Salt Road")
    page.locator("#editor-road-class").select_option("trunk")
    page.locator("#btn-minimize-sculptor").click()
    # Two towns near each other, both on the open sheet (not under a panel).
    places = ([(f"C{i}", row) for i, row in enumerate(summary["cradles"], 1)]
              + [(f"s{i}", row) for i, row in enumerate(summary["secondary_centres"], 1)])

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

    # Far enough apart on screen that the middle point is not taken for a town.
    shown = [(role, row) for role, row in places if on_sheet(row["lat"], row["lon"])]
    pairs = sorted(((apart(a, b), ra, a, rb, b)
                    for i, (ra, a) in enumerate(shown) for rb, b in shown[i + 1:]
                    if apart(a, b) >= 90),
                   key=lambda pair: pair[0])
    pair = next(pair for pair in pairs
                if on_sheet((pair[2]["lat"] + pair[4]["lat"]) / 2,
                            (pair[2]["lon"] + pair[4]["lon"]) / 2))
    _gap, first_role, first, second_role, second = pair
    bend = {"lat": (first["lat"] + second["lat"]) / 2, "lon": (first["lon"] + second["lon"]) / 2}
    for place in (first, bend, second):
        x, y = _screen(page, place["lat"], place["lon"])
        page.mouse.click(x, y)
    page.keyboard.press("Enter")
    page.wait_for_function("""() => window.mapEditor.pendingEdits.feature_removals
      .some(row => row.action === 'draw' && row.name === 'The Salt Road')""")
    staged = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
      .find(row => row.action === 'draw')""")
    assert staged["road_class"] == "trunk" and len(staged["points"]) == 3
    # Both ends were shown joined to their towns, and put on them.
    assert all(staged["ends"]), staged["ends"]

    # The rule the tool shows a join by is the rebuild's: an end a cell and a
    # half from a town, aimed nowhere near its dot, joins nothing; half a
    # cell off, it joins the town (studio_routes/jobs.road_join_km).
    join_km = page.evaluate("() => window.mapEditor.roadJoinKm()")
    saved = json.loads((world_dir / "world_config.json").read_text())
    radius = float(saved["radius_km"])
    cell_km = 3.141592653589793 * radius / saved["height"]
    assert join_km == pytest.approx(max(30.0, cell_km), rel=1e-3)
    probe = page.evaluate("""([lat, lon, km, radius]) => {
      const editor = window.mapEditor;
      const api = window.AtlasSculptLandmarks;
      const far = {clientX: -9999, clientY: -9999};
      const towns = api.targets(state.loreMapData, ['capitals', 'settlements', 'ports', 'drawn_cities']);
      const degree = Math.PI * radius / 180;
      const at = (distance, bearing) => ({
        lat: lat + distance / degree * Math.cos(bearing),
        lon: lon + distance / degree * Math.sin(bearing) / Math.cos(lat * Math.PI / 180)});
      // A bearing on which no town stands within the join distance of the
      // point a join and a half out, so only the rule decides.
      const clear = [...Array(16).keys()].map(i => i * Math.PI / 8).find(bearing => towns.every(
        town => api.groundKm(at(km * 1.5, bearing).lon, at(km * 1.5, bearing).lat,
                             town.lon, town.lat, radius) > km * 1.05));
      if (clear === undefined) return null;
      return [editor.roadTown(far, at(km * 0.5, clear))?.name || null,
              editor.roadTown(far, at(km * 1.5, clear))?.name || null];
    }""", [first["lat"], first["lon"], join_km, radius])
    if probe is not None:
        assert probe[0] is not None and probe[1] is None, probe
    page.locator("#sculpt-map-overlay .sculpt-road").first.wait_for(state="attached")
    assert "The Salt Road" in page.locator("#sculpt-map-overlay").inner_html()
    page.locator("#btn-minimize-sculptor").click()
    assert "Draw The Salt Road" in page.locator("#sculpt-pending-list").inner_text()

    # 3. Applied: only the peoples are rebuilt, and the road is the author's.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    assert page.locator("#text-input-eyebrow").inner_text() == "Rebuild review"
    page.locator("#text-input-submit").click()
    _wait_for(lambda: any(row.get("source") == "author" for row in _roads(world_dir)),
              "the drawn road")
    _settle(page)
    roads = _roads(world_dir)
    drawn = [row for row in roads if row.get("source") == "author"]
    assert [(row["name"], row["route_class"]) for row in drawn] == [("The Salt Road", "trunk")]
    # Joined to the two towns it was drawn between.
    assert sorted(drawn[0]["endpoints"]) == sorted([first_role, second_role])
    assert len(roads) == generated + 1
    assert _ground(world_dir) == ground
    lore = page.evaluate(
        f"async () => (await fetch('/api/worlds/{WORLD_ID}/lore-map')).json()")
    assert any(route["name"] == "The Salt Road" and route["category"] == "roads"
               for route in lore["routes"])
    overrides = json.loads((world_dir / "overrides.json").read_text())
    assert [row["name"] for row in overrides["feature_removals"]
            if row.get("action") == "draw"] == ["The Salt Road"]
    page.locator("#world-realms [data-realms-roads]").filter(
        has_text="Roads: generated · 1 you drew").wait_for(state="attached")
