"""Archipelago brush: draw, preview every origin, reroll, apply and move.

The brush is one terrain edit: a dragged arc grows a seeded family of islands
through the engine (world/archipelago.py, web/sculpt-engine.js). This journey
checks the live preview, the four origin looks, Reroll, Undo/Redo, the local
Sculptor controls at every supported desktop size and language, and Move
island on the rebuilt result.
"""
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from test_built_island_flow import (_hide_controls, _on_map, _open_sea,
                                    _screen, _show_controls)
from test_sculpt_protection_flow import raise_sculptor
from world.manifest import atomic_savez_compressed

pytestmark = pytest.mark.e2e

WORLD_ID = "world_archipelago_journey"
WORLD_NAME = "Archipelago Journey"
SHOTS = Path("out/e2e-shots/chain")
# Each action button keeps its word on one line.
ONE_LINE = """keys => keys.every(key => {
  const text = document.createRange(); text.selectNodeContents(key);
  return new Set([...text.getClientRects()].map(r => Math.round(r.top))).size === 1;
})"""


def _fresh_world(world_id=WORLD_ID, world_name=WORLD_NAME):
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.world_collection import ensure

    base = Path(worlds_root()).parent / "archipelago-journey-base"
    if not (base / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        build_world(dataclasses.replace(cfg, seed=11, out_dir=str(base)),
                    atlas_enabled=False, prepare_deferred_atlas=False)
    world_dir = Path(worlds_root()) / world_id
    if world_dir.exists():
        shutil.rmtree(world_dir)
    shutil.copytree(base, world_dir)
    config = read_json(str(world_dir / "world_config.json"), {})
    ensure_manifest(str(world_dir), world_id=world_id, seed=int(config["seed"]),
                    name=world_name, project_status="completed")
    record_revision(str(world_dir), kind="generate", label="Sketch", resolved_config=config)
    rebuild_index()
    ensure(str(world_dir))
    return world_dir


def _checksum(page):
    return page.evaluate("""() => {
      const field = window.mapEditor.live.current();
      let sum = 0;
      for (let i = 0; i < field.length; i += 1) {
        sum = (sum * 31 + Math.round(field[i] * 1000)) % 1000000007;
      }
      return sum;
    }""")


def _draw_arc(page, start, dx=100, dy=-28):
    x0, y0 = start
    x1, y1 = x0 + dx, y0 + dy
    page.mouse.move(x0, y0)
    page.mouse.down()
    for step in range(1, 9):
        t = step / 8
        page.mouse.move(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t - math.sin(math.pi * t) * 16)
    page.wait_for_function("window.mapEditor.live?.draft !== null", timeout=10_000)
    page.mouse.up()


def _open_archipelago(page):
    raise_sculptor(page)
    assert page.locator('.sculpt-palette [data-tool="archipelago"]').count() == 1
    page.get_by_label("Sculpt tool", exact=True).select_option("archipelago")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    assert page.locator("#sculpt-tool-name").inner_text() == "Archipelago"


def _drag_archipelago(page, world_dir):
    sea = _open_sea(world_dir)
    _hide_controls(page)
    start = _screen(page, sea["lat"], sea["lon"])
    box = page.locator('#active-map-img').bounding_box()
    dx = 110 if start[0] < box["x"] + box["width"] * 0.6 else -110
    end = (start[0] + dx, start[1] - 28)
    _on_map(page, start)
    _on_map(page, end)
    _draw_arc(page, start, dx, -28)
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges
      .some(row => row.mode === 'archipelago')""", timeout=30_000)
    _show_controls(page)
    return page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'archipelago')""")


@pytest.mark.viewports("desktop", "laptop", "minimum",
                       reason="the brush preview and Redo are the same at every desktop layout")
def test_archipelago_previews_every_look_rerolls_undoes_and_redoes(atlas_page):
    page = atlas_page.page
    world_dir = Path(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    _open_archipelago(page)
    assert page.locator('[data-sculpt-control="archipelago"]').first.is_visible()
    for selector in ('#editor-archipelago-look', '#editor-archipelago-follow',
                     '#editor-archipelago-count', '#editor-archipelago-density',
                     '#editor-archipelago-min', '#editor-archipelago-max',
                     '#editor-archipelago-spacing', '#editor-archipelago-shelf',
                     '#editor-archipelago-seed', '#editor-archipelago-reroll'):
        assert page.locator(selector).count() == 1, selector
    page.locator("#editor-archipelago-look").select_option("volcanic")
    record = _drag_archipelago(page, world_dir)
    assert record["mode"] == "archipelago"
    assert record["group_id"] == record["id"]
    assert record["look"] == "volcanic" and len(record["path"]) >= 2
    assert record["count"] == 7 and record["follow"] == "arc"
    page.wait_for_function("window.mapEditor.live.summary().affected_cells > 0")
    checksum = _checksum(page)
    assert checksum != 0

    for look in ("skerries", "atolls", "fragments"):
        page.locator("#editor-archipelago-look").select_option(look)
        page.wait_for_function("look => window.mapEditor.pendingEdits.elevation_nudges"
                               ".some(row => row.mode === 'archipelago' && row.look === look)", arg=look)
        current = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
          .find(row => row.mode === 'archipelago')""")
        assert current["seed"] == record["seed"]
        assert current["look"] == look
        page.wait_for_timeout(120)
        next_checksum = _checksum(page)
        assert next_checksum != checksum, f"the {look} look did not change the live preview"
        checksum = next_checksum
    # Every look changes the staged record's preview, and the origin is visible
    # as a different land shape by its peak heights / ring geometry.
    seed = page.locator("#editor-archipelago-seed").input_value()
    page.locator("#editor-archipelago-reroll").click()
    page.wait_for_function("old => (document.getElementById('editor-archipelago-seed').value) !== old",
                           arg=seed)
    page.wait_for_timeout(120)
    rerolled = _checksum(page)
    assert rerolled != checksum, "Reroll did not redraw the archipelago"
    assert int(page.locator("#editor-archipelago-seed").input_value()) != int(seed)

    # Undo is one step for the whole brush; Redo restores it with the last
    # look and seed the author saw.
    page.locator("#btn-undo-edit").click()
    page.wait_for_function("!window.mapEditor.pendingEdits.elevation_nudges"
                           ".some(row => row.mode === 'archipelago')")
    page.locator("#btn-redo-edit").click()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges"
                           ".some(row => row.mode === 'archipelago')")
    restored = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'archipelago')""")
    assert restored["look"] == "fragments"
    assert restored["seed"] == int(page.locator("#editor-archipelago-seed").input_value())


def _apply_and_open(atlas_page):
    """Apply the pending edits, wait for the rebuild and open its map."""
    page = atlas_page.page
    revision = page.evaluate("state.activeWorldData.active_revision")
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled",
                           timeout=180_000)
    page.locator("#text-input-submit").click()
    page.wait_for_function("() => typeof state !== 'undefined' && state.isGenerating",
                           timeout=60_000)
    page.wait_for_function("() => typeof state !== 'undefined' && !state.isGenerating",
                           timeout=600_000)
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=120_000)
    page.locator("#btn-view-generated-world").click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=120_000)
    page.wait_for_function("rev => state.activeWorldData?.active_revision !== rev",
                           arg=revision, timeout=120_000)
    atlas_page.wait_for_map_ready()


def _families(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        return json.loads(saved["island_families"].tobytes())


def _held(page):
    """What the Sculptor holds: its outlines on the map and its record."""
    return page.evaluate("""() => ({
      message: document.querySelector('#map-editor-feedback')?.textContent || '',
      loops: window.mapEditor.moveOutlines(window.mapEditor.islandMove.record).length,
      target: window.mapEditor.islandMove.record.target,
      drawn: [...document.querySelectorAll('.sculpt-island-outline')]
        .reduce((sum, path) => sum + (path.getAttribute('d')?.match(/M/g)
          || path.getAttribute('points') && [1] || []).length, 0) })""")


@pytest.mark.viewports("desktop", reason="two real rebuilds and Move island are the point")
def test_archipelago_rebuilds_as_one_edit_and_moves_as_a_whole_chain(atlas_page):
    page = atlas_page.page
    world_dir = _fresh_world()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()
    _open_archipelago(page)
    page.locator("#editor-archipelago-look").select_option("volcanic")
    page.locator("#editor-archipelago-count").fill("4")
    page.locator("#editor-archipelago-count").dispatch_event("input")
    record = _drag_archipelago(page, world_dir)
    assert record["count"] == 4
    page.wait_for_function("window.mapEditor.live.summary().affected_cells > 0")
    page.locator("#sculpt-open-edits").click()
    row = page.locator("#sculpt-pending-list li", has_text="Archipelago").first
    row.wait_for()
    assert "4 islands" in row.inner_text() and "Volcanic" in row.inner_text()

    _apply_and_open(atlas_page)
    with np.load(world_dir / "world_data.npz") as saved:
        elevation = np.asarray(saved["elevation"])
        land = np.asarray(saved["land"], dtype=bool)
        members = json.loads(saved['island_families'].tobytes())
    assert [m['id'] for m in members] == [f"{record['id']}:{i}" for i in range(1, 5)]
    assert land.any()
    from world.archipelago import generate
    from world.sphere import Grid
    config = json.loads((world_dir / "world_config.json").read_text())
    h, w = elevation.shape
    grid = Grid(w, h, config["radius_km"])
    islands = generate(record, grid.radius_km, cell_km=math.pi * grid.radius_km / h)
    assert len(islands) == 4
    # At least one generated island is now real land, and is pickable by Move island.
    grip = None
    for island in islands:
        r = int((90.0 - island["lat"]) / 180.0 * h)
        c = int((island["lon"] + 180.0) / 360.0 * w) % w
        if elevation[r, c] > 0:
            grip = {"lat": island["lat"], "lon": island["lon"]}
            grip_cell = r * w + c
            break
    assert grip is not None, "the rebuilt world has none of the archipelago islands"

    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("move-island")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    page.locator("#editor-chain-scope").select_option("group")
    sea = _open_sea(world_dir)
    _hide_controls(page)
    start = _screen(page, grip["lat"], grip["lon"])
    end = _screen(page, sea["lat"], sea["lon"])
    _on_map(page, start)
    _on_map(page, end)
    page.mouse.move(*start)
    page.mouse.down()
    page.wait_for_function("window.mapEditor.islandMove?.record?.mode === 'island_move'")
    for k in range(1, 9):
        page.mouse.move(start[0] + (end[0] - start[0]) * k / 8,
                        start[1] + (end[1] - start[1]) * k / 8)
    page.mouse.up()
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges
      .some(row => row.mode === 'island_move')""", timeout=30_000)
    moved = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'island_move')""")
    assert len(moved["polygon"]) >= 4
    assert moved["family_selection"]["id"] == record["id"]
    assert moved["family_selection"]["runs"] == sorted(run for m in members for run in m["runs"])
    _show_controls(page)
    page.locator("#sculpt-open-edits").click()
    row = page.locator("#sculpt-pending-list li", has_text="Moved island chain")
    assert row.count() == 1
    ink = page.locator("#pending-edits-count").evaluate(
        "el => getComputedStyle(el).color.match(/[0-9.]+/g).slice(0, 3).map(Number)")
    assert sum(ink) > 380, f"the pending count is too dark for the Sculptor's panel: {ink}"
    # Its actions stay whole words on one line in the narrow pane.
    assert row.locator(".sculpt-pending-action").evaluate_all(ONE_LINE), "an action in the edit row broke across lines"

    # Every island of the chain is outlined, and any of them is a grip.
    present = [m for m in members if m["runs"]]
    held = _held(page)
    assert held["loops"] >= len(present) >= 2 and held["drawn"] >= held["loops"], held
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / "chain-held.png"))
    other = page.evaluate("""([run, grip]) => {
      const editor = window.mapEditor, engine = window.AtlasSculptEngine, grid = editor.live.grid;
      const cell = run[0] + Math.floor(run[1] / 2), row = Math.floor(cell / grid.w);
      return engine.movePoint(engine.moveOf(editor.islandMove.record),
        grid.latDeg[row], grid.lonDeg[cell - row * grid.w]);
    }""", [next(max(m["runs"], key=lambda run: run[1]) for m in present
               if not any(a <= grip_cell < a + n for a, n in m["runs"])), grip])
    _hide_controls(page)
    x, y = _screen(page, other["lat"], other["lon"])
    _on_map(page, (x, y))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 6, y + 6)
    page.mouse.move(x + 12, y + 10)
    page.mouse.up()
    page.wait_for_function("old => window.mapEditor.islandMove?.record.target.lat !== old.lat",
                           arg=held["target"])
    moves = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .filter(row => row.mode === 'island_move')""")
    assert len(moves) == 1, "a second island of the chain was picked up, not the chain"
    _show_controls(page)

    # Undo takes the chain home in one step each; Redo sets it down again.
    page.locator("#btn-undo-edit").click()
    page.locator("#btn-undo-edit").click()
    page.wait_for_function("!window.mapEditor.pendingEdits.elevation_nudges.some(r => r.mode === 'island_move')")
    page.locator("#btn-redo-edit").click()
    page.locator("#btn-redo-edit").click()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.some(r => r.mode === 'island_move')")
    final = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'island_move')""")
    assert final["target"] == moves[0]["target"]

    # The rebuild carries the same islands, under the same names, and a
    # reopened world still picks up the chain or one island of it.
    _apply_and_open(atlas_page)
    moved_members = _families(world_dir)
    assert [m["id"] for m in moved_members] == [m["id"] for m in members]
    for before, after in zip(members, moved_members):
        if before["runs"]:
            assert after["runs"] and after["runs"] != before["runs"], after["id"]
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("move-island")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    row, col = divmod(moved_members[0]["runs"][0][0] if moved_members[0]["runs"]
                      else next(m for m in moved_members if m["runs"])["runs"][0][0], w)
    point = {"lat": 90 - (row + .5) * 180 / h, "lon": -180 + (col + .5) * 360 / w}
    page.locator("#editor-chain-scope").select_option("one")
    assert page.evaluate("point => window.mapEditor.pickIslandAt(point)", point)
    for scope, whole in (("one", False), ("group", True)):
        # The island in hand becomes its whole chain without another click.
        page.locator("#editor-chain-scope").select_option(scope)
        chosen = page.evaluate("window.mapEditor.islandMove.record.family_selection")
        assert (":" not in chosen["id"]) == whole
        page.screenshot(path=str(SHOTS / f"pick-{scope}.png"))


@pytest.mark.viewports("desktop", reason="a real rebuild of a drawn and moved chain is the point")
def test_a_chain_still_pending_moves_whole_and_an_old_one_is_known_from_its_stroke(atlas_page):
    page = atlas_page.page
    name = "Pending Chain Journey"
    world_dir = _fresh_world("world_pending_chain", name)

    def open_move():
        atlas_page.reload()
        page.get_by_role("button", name=f"Open {name}", exact=True).click()
        page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
        atlas_page.wait_for_map_ready()
        raise_sculptor(page)

    def pick(member, scope, h, w):
        start, count = max(member["runs"], key=lambda run: run[1])
        row, col = divmod(start + count // 2, w)
        point = {"lat": 90 - (row + .5) * 180 / h, "lon": -180 + (col + .5) * 360 / w}
        page.locator("#editor-chain-scope").select_option(scope)
        assert page.evaluate("point => window.mapEditor.pickIslandAt(point)", point)
        return point

    open_move()
    _open_archipelago(page)
    page.locator("#editor-archipelago-count").fill("4")
    page.locator("#editor-archipelago-count").dispatch_event("input")
    record = _drag_archipelago(page, world_dir)

    # Not applied yet: Move together is offered, and the whole chain comes along.
    page.get_by_label("Sculpt tool", exact=True).select_option("move-island")
    page.locator("#editor-chain-options").wait_for(state="visible")
    drawn = page.evaluate("window.mapEditor.live.islandGround().families")
    assert [m["id"] for m in drawn] == [f"{record['id']}:{i}" for i in range(1, 5)]
    h, w = page.evaluate("[window.mapEditor.live.grid.h, window.mapEditor.live.grid.w]")
    present = [m for m in drawn if m["runs"]]
    pick(present[0], "group", h, w)
    held = _held(page)
    assert "chain of" in held["message"] and held["loops"] >= len(present) >= 2, held
    grip = page.evaluate("window.mapEditor.islandMove.at")
    _hide_controls(page)
    start = _screen(page, grip["lat"], grip["lon"])
    _on_map(page, start)
    page.mouse.move(*start)
    page.mouse.down()
    for k in range(1, 7):
        page.mouse.move(start[0] + 10 * k, start[1] + 40 * k / 6)
    page.mouse.up()
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges
      .some(row => row.mode === 'island_move')""", timeout=30_000)
    _show_controls(page)
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / "pending-chain.png"))
    told = page.evaluate("window.mapEditor.live.islandGround().families")
    _apply_and_open(atlas_page)
    built = _families(world_dir)
    # One rebuild draws it and carries it: the islands stand where they were shown.
    assert [m["id"] for m in built] == [m["id"] for m in drawn]
    for before, shown, after in zip(drawn, told, built):
        if before["runs"]:
            assert after["runs"] and after["runs"] != before["runs"]
            a = {i for s, n in shown["runs"] for i in range(s, s + n)}
            b = {i for s, n in after["runs"] for i in range(s, s + n)}
            assert len(a & b) >= 0.8 * len(a | b), after["id"]

    # The same world as one made before chains were kept: the stroke has no
    # chain of its own and the file names no islands.
    path = world_dir / "world_data.npz"
    with np.load(path) as saved:
        fields = {key: saved[key] for key in saved.files if key != "island_families"}
    # Whole, as the app saves it: the open page may be reading it.
    atomic_savez_compressed(str(path), **fields)
    edits = world_dir / "overrides.json"
    overrides = json.loads(edits.read_text())
    for row in overrides["elevation_nudges"]:
        row.pop("group_id", None)
    edits.write_text(json.dumps(overrides))
    open_move()
    page.get_by_label("Sculpt tool", exact=True).select_option("move-island")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    known = page.evaluate("window.mapEditor.live.families")
    # Its islands have moved since, so the stroke cannot tell them: it says so.
    assert known and {m["status"] for m in known} == {"unknown"}
    overrides["elevation_nudges"] = [r for r in overrides["elevation_nudges"] if r["mode"] != "island_move"]
    edits.write_text(json.dumps(overrides))
    open_move()
    page.get_by_label("Sculpt tool", exact=True).select_option("move-island")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    known = page.evaluate("window.mapEditor.live.families")
    assert [m["id"] for m in known] == [m["id"] for m in drawn]
    assert "unknown" not in {m["status"] for m in known}


@pytest.mark.viewports("desktop", reason="all supported desktop sizes and languages are swept in one journey")
def test_archipelago_controls_fit_every_desktop_size_language_and_theme(atlas_page):
    from clipped_text import format_rows, scan

    page = atlas_page.page
    atlas_page.open_fixture_world()
    _open_archipelago(page)
    for language in ("en", "de", "fr", "es", "pt", "pl"):
        page.evaluate("lang => atlasAppSettings.set({appearance: {language: lang}})", language)
        page.wait_for_function("lang => document.documentElement.lang === lang", arg=language)
        for theme in ("light", "dark"):
            atlas_page.set_theme(theme)
            for width, height in ((1440, 1000), (1280, 800), (960, 640)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(50)
                clipped = [row for row in scan(page)
                           if any(token in row["selector"] for token in (
                               "archipelago", "sculpt-", "editor-toolbar"))]
                assert not clipped, (language, theme, width, height, format_rows(clipped))


@pytest.mark.viewports("desktop", "minimum", reason="1440x900 and 960x640")
def test_the_chain_controls_and_edit_row_read_whole_in_german(atlas_page):
    """At 125% text: the scope picker, the pick message and the edit row."""
    from clipped_text import format_rows, scan

    page = atlas_page.page
    if page.viewport_size["width"] == 1440:
        page.set_viewport_size({"width": 1440, "height": 900})
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de', textScale: 1.25}})")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'de'")
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.locator("#sculpt-tool-select").select_option("move-island")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    # The small fixture has no drawn chain: its largest land stands for one,
    # in two halves, as a saved world's families say it.
    page.evaluate("""() => {
      const editor = window.mapEditor, engine = window.AtlasSculptEngine, { grid, saved } = editor.live;
      const runs = [];
      for (let i = 0; i < grid.size; i += 1) if (saved[i] > 0) runs.push([i, 1]);
      const half = Math.ceil(runs.length / 2);
      const member = (id, part) => ({ id, group: 'edit_chain', status: 'present', touching: true, runs: part });
      editor.live.families = [member('edit_chain:1', runs.slice(0, half)), member('edit_chain:2', runs.slice(half))];
      editor.renderChainOptions();
      const cell = runs[0][0], row = Math.floor(cell / grid.w);
      window.chainPoint = { lat: grid.latDeg[row], lon: grid.lonDeg[cell - row * grid.w] };
      editor.pickIslandAt(window.chainPoint);
    }""")
    message = page.locator("#map-editor-feedback")
    assert "„Ganze Inselkette“" in message.inner_text()
    page.locator("#editor-chain-scope").select_option("group")
    assert "Kette aus 2 Inseln" in message.inner_text()
    assert page.evaluate("window.mapEditor.islandMove.record.family_selection.id") == "edit_chain"
    # The larger text leaves the tools room: the sheet scrolls as a whole.
    assert page.locator(".sculpt-workarea").evaluate("el => el.clientHeight") >= 120
    size = page.viewport_size["width"]
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / f"de125-scope-{size}.png"))
    selectors = ("chain", "pending", "feedback")
    clipped = [row for row in scan(page) if any(word in row["selector"] for word in selectors)]
    assert not clipped, format_rows(clipped)
    # A wrapped name stays inside its button.
    assert page.locator("#sculpt-browse-tools").evaluate("""key => {
      const text = document.createRange(); text.selectNodeContents(key);
      const words = text.getBoundingClientRect(), box = key.getBoundingClientRect();
      return words.top >= box.top && words.bottom <= box.bottom;
    }"""), "Browse tools spills out of its button"
    assert page.locator("#btn-apply-resimulate").evaluate(
        "key => getComputedStyle(key, '::after').whiteSpace") == "nowrap"
    page.evaluate("""() => {
      const editor = window.mapEditor, record = structuredClone(editor.islandMove.record);
      record.target = { lat: record.source.lat, lon: record.source.lon - 20 };
      editor.recordOperation('elevation_nudges', record);
      editor.updateToolControls();
    }""")
    page.locator("#sculpt-open-edits").click()
    row = page.locator("#sculpt-pending-list li", has_text="Verschobene Inselkette")
    row.scroll_into_view_if_needed()
    page.screenshot(path=str(SHOTS / f"de125-row-{size}.png"))
    assert row.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    assert row.locator(".sculpt-pending-action").evaluate_all(ONE_LINE)
    clipped = [row for row in scan(page) if any(word in row["selector"] for word in selectors)]
    assert not clipped, format_rows(clipped)
