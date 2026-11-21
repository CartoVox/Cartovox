"""Walls you draw (tester request, Delta V12).

"this probably could use its own tool. like wall" -- "mine is pretty much
like the great wall of china but in the ocean".

A Sketch world (seed 993) is built once and copied for each viewport: the
browser suite's saved fixture world is a 24x48 picture of a world with no
recorded build settings, which cannot be rebuilt in a journey's time, and a
wall is only real once a rebuild has laid it. The journey opens the
Sculptor's Wall tool, draws a sea wall from the open sea onto the land with a
name of its own, applies it (a rebuild that starts at the peoples), and
reads it back: its symbol and name on the live map, its row in the Landmarks
overlay's key, the inspector naming it, its Compendium dossier, and the
vector map's Walls layer and key. The ground is the same member for member.
"""
from e2e.browser_helpers import wait_for_saved as _wait_for
import dataclasses
import hashlib
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from e2e.compendium_helpers import open_compendium_section
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

BASE_ID = "world_walls_journey"
NAME = "The Tester's Mole"
GROUND = ("elevation", "temp_annual", "precip_annual", "biome_id", "river_discharge_m3s")


def _build_world(viewport):
    """A fresh Sketch world for this viewport's journey (about half a minute)."""
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_id = f"{BASE_ID}_{viewport}"
    world_dir = Path(worlds_root()) / world_id
    if world_dir.exists():
        shutil.rmtree(world_dir)
    cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
    cfg = dataclasses.replace(cfg, seed=993, out_dir=str(world_dir))
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    ensure_manifest(str(world_dir), world_id=world_id, seed=993,
                    name=f"Walls Journey {viewport}", project_status="completed")
    record_revision(str(world_dir), kind="generate", label="Sketch",
                    resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_id, world_dir


def _wall_points(world_dir):
    """Three points from the open sea onto the land, far enough apart on a
    phone's map to click: (lon, lat) each."""
    with np.load(world_dir / "world_data.npz") as saved:
        land = np.asarray(saved["land"], dtype=bool)
    h, w = land.shape
    for row in range(h // 4, h // 2):
        for col in range(40, w - 20):
            if not land[row, col - 36:col].any() and land[row, col:col + 14].all():
                cells = [(row, col - 32), (row - 1, col - 12), (row + 1, col + 10)]
                return [(-180.0 + (c + 0.5) * 360.0 / w, 90.0 - (r + 0.5) * 180.0 / h)
                        for r, c in cells]
    raise AssertionError("no long straight coast in seed 993")


def _ground(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        return {name: hashlib.sha256(saved[name].tobytes()).hexdigest()
                for name in GROUND if name in saved.files}


def _screen(page, lon, lat):
    point = page.evaluate("""([lat, lon]) => {
      const img = document.getElementById('active-map-img');
      const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
      return AtlasMapGeometry.latLonToPoint(rect, lat, lon);
    }""", [lat, lon])
    return point["x"], point["y"]


def _on_sheet(page, x, y):
    return page.evaluate("""([x, y]) => {
      const img = document.getElementById('active-map-img');
      const el = document.elementFromPoint(x, y);
      return Boolean(el) && (el === img || Boolean(el.closest?.('svg')
        && document.getElementById('map-container')?.contains(el)));
    }""", [x, y])


def _settle(page):
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=300_000)
    view = page.locator("#btn-view-generated-world")
    if view.is_visible():
        view.click()


def test_a_sea_wall_is_drawn_named_built_and_found_everywhere(atlas_page):
    page = atlas_page.page
    viewport = atlas_page.viewport["name"]
    world_id, world_dir = _build_world(viewport)
    ground = _ground(world_dir)
    points = _wall_points(world_dir)
    atlas_page.reload()
    card = page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]')
    card.wait_for(state="visible")
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("id => state.activeWorldId === id", arg=world_id)

    # 1. The Wall tool: a name, three kinds, and what it does not do.
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("wall")
    page.locator("#editor-wall-control").wait_for(state="visible")
    kind = page.locator("#editor-wall-class")
    assert kind.evaluate("el => [...el.options].map(o => o.value)") == [
        "great_wall", "sea_wall", "earthwork"]
    assert page.locator("#editor-wall-travel").inner_text().startswith("Walls change no route")
    for value in ("great_wall", "sea_wall", "earthwork"):
        kind.select_option(value)
        assert kind.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), value
    page.locator("#editor-wall-name").fill(NAME)
    kind.select_option("sea_wall")

    # 2. Drawn from the open sea onto the land, and waiting on the map.
    page.locator("#btn-minimize-sculptor").click()
    # Brought close, as an author on a phone would, so the points are a
    # finger apart rather than a pixel.
    page.evaluate("([lat, lon]) => focusWorldMapCoordinate(lat, lon, 'relief', false)",
                  [points[1][1], points[1][0]])
    page.wait_for_function('state.mapZoom > 1')
    if viewport == "compact":
        # The fitted plate leaves less screen space on a phone. Zoom past
        # the existing handle's 13 px hit radius before placing another.
        zoom_in = page.get_by_role('button', name='Zoom in', exact=True)
        zoom_in.click()
        zoom_in.click()
    # The camera glides there: wait until the plate has held still for a few
    # frames before reading where the points fall.
    page.wait_for_function("""() => new Promise(done => {
      const read = () => getComputedStyle(document.getElementById('map-container')).transform;
      let last = read(), still = 0;
      const tick = () => {
        const now = read();
        still = now === last ? still + 1 : 0;
        last = now;
        if (still >= 6) done(true); else requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    })""")
    screen_points = [_screen(page, lon, lat) for lon, lat in points]
    assert all(math.dist(first, second) > 13 for first, second in zip(
        screen_points, screen_points[1:])), (viewport, screen_points)
    for count, (x, y) in enumerate(screen_points, 1):
        assert _on_sheet(page, x, y), (viewport, x, y)
        page.mouse.click(x, y)
        page.wait_for_function("n => (window.mapEditor.gesture?.points?.length || 0) >= n", arg=count)
    page.keyboard.press("Enter")
    page.wait_for_function("""() => window.mapEditor.pendingEdits.feature_removals
      .some(row => row.feature_type === 'wall')""")
    staged = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
      .find(row => row.feature_type === 'wall')""")
    assert staged["name"] == NAME and staged["road_class"] == "sea_wall"
    assert len(staged["points"]) == 3 and "ends" not in staged
    page.locator("#sculpt-map-overlay .sculpt-road.is-wall .sculpt-road-teeth").first.wait_for(
        state="attached")
    page.screenshot(path=str(Path("/tmp") / f"walls-pending-{viewport}.png"))
    page.locator("#btn-minimize-sculptor").click()
    assert "sea wall" in page.locator("#sculpt-pending-list").inner_text()

    # 3. Applied: only the peoples rebuild, and the wall is laid and saved.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    page.locator("#text-input-submit").click()
    _wait_for(lambda: (world_dir / "walls.json").exists(), "the wall")
    _settle(page)
    row = json.loads((world_dir / "walls.json").read_text())["walls"][0]
    assert (row["name"], row["kind"]) == (NAME, "sea_wall")
    assert row["crosses_coast"], row["land_share"]
    assert _ground(world_dir) == ground

    # 4. On the live map: its symbol, its name, and its row in the key.
    page.evaluate("document.getElementById('btn-lore-overlay').click()")
    page.wait_for_function("""() => (state.loreMapData?.categories || [])
      .some(row => row.id === 'walls' && row.count === 1)""")
    choice = page.locator('#lore-overlay-categories input[data-lore-category="walls"]')
    choice.wait_for(state="attached")
    if not choice.is_checked():
        choice.check()
    page.wait_for_function("""() => [...document.querySelectorAll(
        '#lore-map-overlay .lore-route.is-walls.is-teeth')].some(path => (path.getAttribute('d') || '').length > 20)""")
    assert page.locator("#lore-map-overlay .lore-route.is-walls.is-kind-sea_wall").count() >= 2
    assert page.locator("#lore-map-overlay .lore-wall-name").first.text_content() == NAME
    page.screenshot(path=str(Path("/tmp") / f"walls-built-{viewport}.png"))

    # 5. The inspector names it on the sea and on the land.
    for lon, lat in points[:2]:
        page.evaluate("([lat, lon]) => inspectMapCell(lat, lon)", [lat, lon])
        page.locator("#cell-inspector").wait_for(state="visible")
        named = page.locator("#cell-section-summary [data-cell-wall]")
        named.wait_for()
        assert named.inner_text() == NAME

    # 6. A named place in the Compendium, with its own dossier.
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Mole")
    page.locator("#gazetteer-results").get_by_text(NAME, exact=True).first.click()
    page.get_by_text("over land and sea, crossing the coast", exact=False).first.wait_for(
        state="visible")

    # 7. The vector map: a Walls layer, the wall's name, and its key.
    svg = page.evaluate(f"""async () => (await fetch(
        '/api/worlds/{world_id}/export/vector-map/svg')).text()""")
    assert 'inkscape:label="Walls"' in svg
    assert f"Wall: {NAME}".replace("'", "&#x27;") in svg or f"Wall: {NAME}" in svg \
        or "Wall: The Tester" in svg
    assert ">Sea wall<" in svg
