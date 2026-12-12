"""Move island: pick an island up, drag it across the globe, apply, rebuild.

The owner asked for "an option to select any island and move it around in
the world in the sculpt". The Sculptor's Move island tool picks the
landmass under the pointer, the live terrain shows it where it is dragged,
releasing adds one record (world/island_moves.py), and the rebuild sinks
the old site and sets the island down at the new one.

The browser fixture's world is drawn rather than simulated, so it cannot be
rebuilt; like the built-island journey this one builds a small Sketch world
once and starts from a fresh copy of it.
"""
import shutil
from pathlib import Path

import numpy as np
import pytest

from test_built_island_flow import _hide_controls, _on_map, _open_sea, _screen, _show_controls
from test_sculpt_protection_flow import raise_sculptor

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e

WORLD_ID = "world_move_island_journey"
WORLD_NAME = "Move Island Journey"


def _fresh_world():
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.world_collection import ensure

    base = Path(worlds_root()).parent / "move-island-journey-base"
    if not (base / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        build_world(dataclasses.replace(cfg, seed=11, out_dir=str(base)),
                    atlas_enabled=False, prepare_deferred_atlas=False)
    world_dir = Path(worlds_root()) / WORLD_ID
    if world_dir.exists():
        shutil.rmtree(world_dir)
    shutil.copytree(base, world_dir)
    config = read_json(str(world_dir / "world_config.json"), {})
    ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=int(config["seed"]),
                    name=WORLD_NAME, project_status="completed")
    record_revision(str(world_dir), kind="generate", label="Sketch", resolved_config=config)
    rebuild_index()
    ensure(str(world_dir))
    return world_dir


def _small_islands(world_dir):
    """Small islands away from the poles, largest first: the middle cell of
    each, and its cells."""
    with np.load(world_dir / "world_data.npz") as saved:
        labels = np.asarray(saved["landmass_id"])
    h, w = labels.shape
    lat = 90.0 - (np.arange(h) + 0.5) * 180.0 / h
    found = []
    for label in np.unique(labels[labels > 0]):
        rows, cols = np.nonzero(labels == label)
        if not 20 <= len(rows) <= 400 or np.abs(lat[rows]).max() > 50:
            continue
        if np.ptp(cols) > w / 2:
            continue  # across the seam: the middle below would miss it
        r, c = int(np.median(rows)), int(np.median(cols))
        if labels[r, c] == label:
            found.append((len(rows), {"lat": float(lat[r]), "lon": -180.0 + (c + 0.5) * 360.0 / w},
                          labels == label))
    assert found, "the Sketch world has no small island to move"
    return [(grip, cells) for _size, grip, cells in sorted(found, key=lambda row: -row[0])]


def _uncovered(page, point):
    x, y = _screen(page, point["lat"], point["lon"])
    return page.evaluate("""([x, y]) => Boolean(document.elementFromPoint(x, y)
      ?.closest('#map-container'))""", [x, y])


def _open_sea_on_screen(page, world_dir):
    """Open sea far from land whose spot on screen is the map's own."""
    with np.load(world_dir / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
    h, w = land.shape
    far = np.zeros(land.shape)
    grow = land.copy()
    for step in range(1, 40):
        wider = grow | np.roll(grow, 1, 1) | np.roll(grow, -1, 1)
        wider[1:] |= grow[:-1]
        wider[:-1] |= grow[1:]
        far[~wider] = step
        grow = wider
    lat = 90.0 - (np.arange(h) + 0.5) * 180.0 / h
    score = np.where((np.abs(lat)[:, None] < 45) & ~land, far, -1)
    for flat in np.argsort(score, axis=None)[::-1][:400]:
        row, col = np.unravel_index(int(flat), score.shape)
        if score[row, col] < 4:
            break
        point = {"lat": float(lat[row]), "lon": -180.0 + (col + 0.5) * 360.0 / w}
        if _uncovered(page, point):
            return point
    return _open_sea(world_dir)


def test_an_island_is_picked_up_dragged_applied_and_rebuilt(atlas_page):
    page = atlas_page.page
    world_dir = _fresh_world()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()

    raise_sculptor(page)
    assert page.locator('.sculpt-palette [data-tool="move-island"]').count() == 1
    page.get_by_label("Sculpt tool", exact=True).select_option("move-island")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    assert page.locator("#sculpt-tool-name").inner_text() == "Move island"

    # Press on the island, drag it out into the open sea, release.
    _hide_controls(page)
    grip, island = next(((grip, cells) for grip, cells in _small_islands(world_dir)
                         if _uncovered(page, grip)), _small_islands(world_dir)[0])
    sea = _open_sea_on_screen(page, world_dir)
    start = _screen(page, grip["lat"], grip["lon"])
    end = _screen(page, sea["lat"], sea["lon"])
    _on_map(page, start)
    _on_map(page, end)
    page.mouse.move(*start)
    page.mouse.down()
    page.wait_for_function("window.mapEditor.islandMove?.record?.mode === 'island_move'")
    page.locator("#sculpt-map-overlay .sculpt-turn-handle").wait_for(state="attached")
    for k in range(1, 11):
        page.mouse.move(start[0] + (end[0] - start[0]) * k / 10,
                        start[1] + (end[1] - start[1]) * k / 10)
    page.mouse.up()
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges
      .some(row => row.mode === 'island_move')""")
    record = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'island_move')""")
    assert len(record["polygon"]) >= 4 and record["rotation_deg"] == 0
    # The live terrain shows it where it went: land under the pointer, sea
    # where it stood.
    dropped = page.evaluate("""(record) => {
      const engine = AtlasSculptEngine;
      const m = engine.moveRotation(record.source, record.target, 0);
      return engine.movePoint(m, %f, %f);
    }""" % (grip["lat"], grip["lon"]), record)
    page.wait_for_function("([lat, lon]) => window.mapEditor.live.heightAt(lat, lon) > 0",
                           arg=[dropped["lat"], dropped["lon"]])
    assert page.evaluate("([lat, lon]) => window.mapEditor.live.heightAt(lat, lon)",
                         [grip["lat"], grip["lon"]]) <= 0

    _show_controls(page)
    page.locator("#sculpt-open-edits").click()
    row = page.locator("#sculpt-pending-list li", has_text="Moved island").first
    row.wait_for()
    assert row.locator('[data-island-move-action="adjust"]').count() == 1

    # Apply: reviewed, then rebuilt whole.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled",
                           timeout=180_000)
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)

    with np.load(world_dir / "world_data.npz") as saved:
        land = np.asarray(saved["land"], dtype=bool)
    h, w = land.shape
    r = int((90.0 - dropped["lat"]) / 180.0 * h)
    c = int((dropped["lon"] + 180.0) / 360.0 * w) % w
    window = land[max(0, r - 1):r + 2, [(c - 1) % w, c, (c + 1) % w]]
    assert window.any(), "the island is not at its new place"
    assert land[island].mean() < 0.15, "the old site is still land"


def test_wrapping_band_previews_without_a_turn_handle_and_undo_restores_it(atlas_page, tmp_path):
    """Use the public Sculptor controls with a deterministic longitude-wide field."""
    import json
    import struct

    page = atlas_page.page

    def band_field(route):
        # Keep the world's real view, editor and controls. Supply ground which
        # has the otherwise rare topology this gesture needs to exercise.
        response = route.fetch()
        assert response.ok
        body = response.body()
        assert body[:4] == b"CVSF"
        length, = struct.unpack_from("<I", body, 4)
        header = json.loads(body[8:8 + length])
        width, height = header["width"], header["height"]
        header["below_sea_land"] = []
        header["protections"] = []
        lat = 90.0 - (np.arange(height)[:, None] + 0.5) * 180.0 / height
        lon = -180.0 + (np.arange(width)[None, :] + 0.5) * 360.0 / width
        edge = 2.0 * np.sin(np.radians(3.0 * lon))
        field = np.where((lat > 19.0 + edge) & (lat < 31.0 + edge), 450.0, -2500.0)
        metadata = json.dumps(header).encode()
        route.fulfill(response=response, body=(
            b"CVSF" + struct.pack("<I", len(metadata)) + metadata
            + field.astype("<f4").tobytes()
        ))

    page.route("**/sculpt-field", band_field)
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("move-island")
    page.wait_for_function("window.mapEditor.live?.ready === true")
    _hide_controls(page)
    # The synthetic band spans every longitude. Keep the same translation
    # and choose a grip and drop clear of the workspace controls.
    for lon in (10.0, -130.0, 125.0, -90.0, 90.0):
        source, destination = (25.0, lon), (4.0, lon + 23.0)
        if all(_uncovered(page, {"lat": lat, "lon": x}) for lat, x in (source, destination)):
            break
    else:
        pytest.fail("No exposed grip and drop pair for the wrapping band")
    start, end = _screen(page, *source), _screen(page, *destination)
    _on_map(page, start)
    _on_map(page, end)
    page.mouse.move(*start)
    page.mouse.down()
    page.wait_for_function("window.mapEditor.islandMove?.record?.wraps === true")
    overlay = page.locator("#sculpt-map-overlay")
    overlay.locator(".sculpt-island-outline").first.wait_for(state="attached", timeout=5000)
    assert overlay.locator(".sculpt-turn-handle").count() == 0
    page.mouse.move(*end, steps=7)
    page.mouse.up()
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges
        .filter(row => row.mode === 'island_move' && row.wraps).length === 1""")
    page.wait_for_function("""([source, destination]) => {
      const live = window.mapEditor.live;
      return live.heightAt(...source) < 0 && live.heightAt(...destination) > 0;
    }""", arg=[source, destination])
    if atlas_page.viewport["name"] == "desktop":
        # The live field changes before the worker paints the hatching. Capture
        # the finished band, clear of the temporary "Moved" message.
        page.wait_for_function("""() => {
          const tiles = document.querySelectorAll('.sculpt-fine-tile');
          return tiles.length > 0 && [...tiles].every(tile => !tile.hidden);
        }""")
        page.locator("#map-editor-feedback").wait_for(state="hidden")
    page.screenshot(path=str(tmp_path / "band-moved.png"), animations="disabled")
    compare_feature(atlas_page, "world-seam-island-move")

    _show_controls(page)
    page.locator("#btn-undo-edit").click()
    page.wait_for_function("""([source, destination]) => {
      const editor = window.mapEditor;
      return !editor.pendingEdits.elevation_nudges.some(row => row.mode === 'island_move')
        && editor.live.heightAt(...source) > 0 && editor.live.heightAt(...destination) < 0;
    }""", arg=[source, destination])
