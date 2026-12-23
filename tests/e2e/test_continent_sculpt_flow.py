"""Sculpting both ways, in the browser (docs/continent-maps.md, C9).

On a Sketch world's continent map, Sculpt paints a raise stroke on the
continent's fine cells. Apply reviews it (the review says it was made on the
continent and updates both maps), rebuilds the world and brings the
continent's tiles up to date: the world's cells rise by the stroke's mean over
them, and the continent shows the stroke's full shape. Undo takes the edit
out of the world's list and both maps come back as they were. Move island
then picks up an island only the continent holds, drags it out to sea and
applies it as one world edit: the continent shows it at its new place, its
old site is sea, and Undo takes it back.
"""
from pathlib import Path

import numpy as np
import pytest
from tests.e2e.map_shell import SCULPT

pytestmark = pytest.mark.e2e

WORLD_ID = "world_continent_sculpt_journey"
WORLD_NAME = "Continent Sculpt Journey"


def _build_world():
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=11, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=11,
                        name=WORLD_NAME, project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _site(world_dir, number):
    """A land cell well inside the continent, near its frame's middle."""
    from world import continent_generation as gen
    from world import continents as cn
    cf = cn.frame_continent(str(world_dir), number)
    land = gen.generated_fields(str(world_dir), number, ["land"])["land"] \
        & (gen.tile_owner(str(world_dir), number) >= 0)
    inner = land.copy()
    for _ in range(10):
        inner[1:] &= inner[:-1].copy()
        inner[:-1] &= inner[1:].copy()
        inner[:, 1:] &= inner[:, :-1].copy()
        inner[:, :-1] &= inner[:, 1:].copy()
    rows, cols = np.nonzero(inner)
    k = int(np.argmin((rows - cf.frame.h / 2) ** 2 + (cols - cf.frame.w / 2) ** 2))
    return int(rows[k]), int(cols[k])


def _elevation(world_dir):
    with np.load(world_dir / "world_data.npz", allow_pickle=False) as data:
        return np.asarray(data["elevation"], dtype=float)


def _fine(world_dir, number):
    from world import continent_generation as gen
    from world import continents as cn
    cn._ANALYSES.clear()
    return gen.generated_fields(str(world_dir), number, ["elevation"])["elevation"].astype(float)


def _tiles(world_dir, number):
    from world import continents as cn
    record = cn.continent_record(str(world_dir), number)
    return record["status"], {t["id"]: t["digest"] for t in record["levels"]["standard"]["tiles"]}


def _confirm(page, alternative=False):
    page.locator("#text-input-modal").wait_for(state="visible", timeout=120_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled")
    if alternative and page.locator("#text-input-alternative").is_visible():
        page.locator("#text-input-alternative").click()
    else:
        page.locator("#text-input-submit").click()


def _updated(page, count):
    page.wait_for_function(
        "n => Number(document.getElementById('continent-stage')?.dataset.updated || 0) >= n"
        " && document.getElementById('continent-stage').getAttribute('aria-busy') === 'false'",
        arg=count, timeout=900_000)


@pytest.mark.viewports('desktop', reason='a real world rebuild and continent update; one viewport is enough')
@pytest.mark.merge_on_demand
def test_a_stroke_painted_on_a_continent_reaches_the_world_and_undo_brings_both_back(atlas_page):
    from world import continent_generation as gen
    from world import continents as cn
    page = atlas_page.page
    world_dir = _build_world()
    listing = cn.list_continents(str(world_dir))["continents"]
    chosen = min((row for row in listing if row["levels"]["standard"]["tile_count"] >= 2),
                 key=lambda row: (row["levels"]["standard"]["tile_count"], row["area_km2"]))
    number = chosen["number"]
    gen.generate(str(world_dir), number)
    world_before = _elevation(world_dir)
    fine_before = _fine(world_dir, number)
    _status, tiles_before = _tiles(world_dir, number)
    row, col = _site(world_dir, number)

    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    atlas_page.open_world_tool("#btn-continents")
    card = page.locator(f'#continents-panel .continent-card[data-continent="{number}"]')
    card.locator('[data-continent-action="open"]').click()
    page.wait_for_function(
        "() => { const s = document.getElementById('continent-stage');"
        " return s && !s.hidden && s.getAttribute('aria-busy') === 'false'; }", timeout=120_000)

    # Sculpt: a raise stroke across the site, on the continent's own cells.
    page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    assert page.locator('[data-sculpt-tool="raise"]').get_attribute("aria-pressed") == "true"
    page.locator("#continent-sculpt-height").fill("600")
    page.locator("#continent-sculpt-size").fill("40")
    for _ in range(2):
        page.locator("#btn-zoom-in").click()
    camera = page.evaluate("() => AtlasContinentMaps.instance.camera()")
    box = page.locator("#continent-canvas").bounding_box()

    def screen(r, c):
        return (box["x"] + (c + 0.5 - camera["cx"]) * camera["scale"] + box["width"] / 2,
                box["y"] + (r + 0.5 - camera["cy"]) * camera["scale"] + box["height"] / 2)

    x0, y0 = screen(row, col - 3)
    x1, y1 = screen(row, col + 3)
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y1, steps=8)
    page.mouse.up()
    page.wait_for_function(
        "() => document.getElementById('continent-sculpt')?.dataset.pending === '1'"
        " && document.getElementById('continent-sculpt').getAttribute('aria-busy') === 'false'",
        timeout=60_000)
    record = page.evaluate("() => AtlasContinentMaps.instance.sculpt().pending()[0]")
    assert record["mode"] == "fold" and record["made_on"]["number"] == number
    cells = np.asarray(record["fold"]["cells"])
    delta = np.asarray(record["fold"]["delta_m"])
    assert cells.size and delta.max() > 1.0
    # Nothing in the panel is cut off, its pending line included.
    clipped = page.evaluate("""() => [...document.querySelectorAll(
        '#continent-sculpt button, #continent-sculpt label, #continent-sculpt li, #continent-sculpt h3')]
      .filter(node => node.offsetParent && getComputedStyle(node).display !== 'inline'
        && (node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1))
      .map(node => node.textContent.trim())""")
    assert clipped == []

    # Apply: the review names where it was made and the maps it updates.
    page.locator("#continent-sculpt-apply").click()
    page.locator("#text-input-modal").wait_for(state="visible", timeout=120_000)
    review = page.locator("#text-input-modal").inner_text().lower()
    assert "made on" in review and "maps updated" in review and chosen["name"].lower() in review
    _confirm(page)
    _updated(page, 1)
    status, tiles_after = _tiles(world_dir, number)
    assert status == "generated"
    saved = (world_dir / "overrides.json").read_text()
    assert record["id"] in saved

    # The world's cells rose by the stroke's mean over them.
    world_after = _elevation(world_dir)
    rose = (world_after - world_before).ravel()[cells]
    assert abs(rose.mean() - delta.mean()) <= max(2.0, 0.25 * delta.mean())
    # The continent holds the stroke's full shape: far more than the mean
    # under its path, only on the tiles it reaches.
    fine_after = _fine(world_dir, number)
    gain = fine_after - fine_before
    assert gain[row, col] > 0.75 * 600.0 and gain[row, col] > 1.5 * delta.max()
    generation = cn.continent_record(str(world_dir), number)["generation"]
    assert generation["edits"] == 1 and generation["measured"]["tiles_built"] >= 1
    assert tiles_after != tiles_before
    # The map shows it: the stage reads the new tiles.
    page.wait_for_function(
        "() => document.getElementById('continent-stage').getAttribute('aria-busy') === 'false'")

    # Undo: the edit leaves the world's list; both maps come back as they were.
    page.locator("#continent-sculpt-undo").click()
    _confirm(page, alternative=True)
    _updated(page, 2)
    assert record["id"] not in (world_dir / "overrides.json").read_text()
    assert np.array_equal(_elevation(world_dir), world_before)
    status, tiles_undone = _tiles(world_dir, number)
    assert status == "generated" and tiles_undone == tiles_before

    _move_an_island(page, world_dir, number, world_before, tiles_before)


def _islet(world_dir, number):
    """An island only the continent holds, the cell deepest inside it, and
    the nearest open sea on the stored tiles some way off (frame cells)."""
    import cv2
    from world import continent_generation as gen
    from world import continent_island_moves as cim
    from world import continents as cn
    frame = cn.frame_continent(str(world_dir), number).frame
    z = _fine(world_dir, number)
    stored = gen.tile_owner(str(world_dir), number) >= 0
    land = (stored & (z > 0)).astype(np.uint8)
    _count, labels = cv2.connectedComponents(land, connectivity=4)
    sizes = np.bincount(labels.ravel())
    open_sea = cv2.erode((stored & (z <= 0)).astype(np.uint8), np.ones((21, 21), np.uint8)) > 0
    sea_rows, sea_cols = np.nonzero(open_sea)
    seen = []
    for k in np.argsort(sizes):
        if k == 0 or not 12 <= sizes[k] <= 20000:
            continue
        island = labels == k
        inside = cv2.distanceTransform(island.astype(np.uint8), cv2.DIST_L2, 3)
        row, col = np.unravel_index(int(np.argmax(inside)), inside.shape)
        lat, lon = float(frame.lat_deg[row, col]), float(frame.lon_deg[row, col])
        try:
            kind = cim.pick(str(world_dir), number, lat, lon)["kind"]
        except ValueError as exc:
            kind = str(exc)
        seen.append((int(sizes[k]), kind))
        if kind != "continent":
            continue
        reach = (sea_rows - row) ** 2 + (sea_cols - col) ** 2
        far = reach >= 30 ** 2
        if not far.any():
            continue
        best = int(np.argmin(np.where(far, reach, np.inf)))
        return frame, island, (row, col), (int(sea_rows[best]), int(sea_cols[best]))
    pytest.fail(f"the continent has no island of its own to move: {seen[:20]}")


def _move_an_island(page, world_dir, number, world_before, tiles_before):
    """Move island on the continent: an island only the continent holds is
    picked up, dragged out to sea and applied as one world edit; the
    continent shows it at its new place and its old site is sea. Undo takes
    it back."""
    frame, island, (row, col), (sea_row, sea_col) = _islet(world_dir, number)
    if page.locator("#continent-sculpt").is_hidden():
        page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    page.locator('[data-sculpt-tool="move_island"]').click()
    # Close enough to see the island whole and its new place.
    page.evaluate("([fx, fy]) => AtlasContinentMaps.instance.flyTo(fx, fy, 3)",
                  [(col + sea_col + 1) / 2 / frame.w, (row + sea_row + 1) / 2 / frame.h])
    page.wait_for_function(
        "() => !document.getElementById('continent-stage').hasAttribute('data-flying')")
    camera = page.evaluate("() => AtlasContinentMaps.instance.camera()")
    box = page.locator("#continent-canvas").bounding_box()

    def screen(r, c):
        return (box["x"] + (c + 0.5 - camera["cx"]) * camera["scale"] + box["width"] / 2,
                box["y"] + (r + 0.5 - camera["cy"]) * camera["scale"] + box["height"] / 2)

    x0, y0 = screen(row, col)
    x1, y1 = screen(sea_row, sea_col)
    page.mouse.click(x0, y0)
    page.wait_for_function("() => AtlasContinentMaps.instance.sculpt().held()?.kind === 'continent'",
                           timeout=60_000)
    assert "Picked up an island" in page.locator("#continent-sculpt-status").inner_text()
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y1, steps=10)
    page.mouse.up()
    page.wait_for_function(
        "() => document.getElementById('continent-sculpt')?.dataset.pending === '1'"
        " && document.getElementById('continent-sculpt').getAttribute('aria-busy') === 'false'",
        timeout=60_000)
    record = page.evaluate("() => AtlasContinentMaps.instance.sculpt().pending()[0]")
    assert record["mode"] == "fold" and record["tool"] == "move_island"
    assert record["made_on"]["map"] == "continent" and record["made_on"]["number"] == number
    assert "on the continent" in page.locator("#continent-sculpt-pending").inner_text()

    page.locator("#continent-sculpt-apply").click()
    page.locator("#text-input-modal").wait_for(state="visible", timeout=120_000)
    assert "made on" in page.locator("#text-input-modal").inner_text().lower()
    _confirm(page)
    _updated(page, 3)
    assert record["id"] in (world_dir / "overrides.json").read_text()
    z = _fine(world_dir, number)
    # The old site is sea; the island stands out at sea.
    assert (z[island] <= 0).mean() > 0.9
    near = z[sea_row - 20:sea_row + 21, sea_col - 20:sea_col + 21]
    assert (near > 0).sum() > 0.3 * island.sum()

    # Undo, from the continent's own panel: both maps come back as they were.
    if page.locator("#continent-sculpt").is_hidden():
        page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    page.locator("#continent-sculpt-undo").click()
    _confirm(page, alternative=True)
    _updated(page, 4)
    assert record["id"] not in (world_dir / "overrides.json").read_text()
    assert np.array_equal(_elevation(world_dir), world_before)
    assert _tiles(world_dir, number) == ("generated", tiles_before)


@pytest.mark.viewports('desktop', reason='one continent stroke and its undo; no rebuild')
def test_a_stroke_repaints_the_continent_under_the_brush_and_undo_takes_it_back(atlas_page):
    """The relief changes as the brush moves, before the stroke is measured:
    the ground under it rises in the browser (sculpt-ground-live.js), a chip
    says it is a preview, and the measured stroke stays drawn as relief.
    Undo of the pending stroke takes it off the map at once. Nothing is
    written to the world."""
    from world import continent_generation as gen
    from world import continents as cn
    page = atlas_page.page
    world_dir = _build_world()
    listing = cn.list_continents(str(world_dir))["continents"]
    chosen = min((row for row in listing if row["levels"]["standard"]["tile_count"] >= 2),
                 key=lambda row: (row["levels"]["standard"]["tile_count"], row["area_km2"]))
    number = chosen["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number)
    row, col = _site(world_dir, number)
    saved = (world_dir / "world_data.npz").read_bytes()

    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    atlas_page.open_world_tool("#btn-continents")
    card = page.locator(f'#continents-panel .continent-card[data-continent="{number}"]')
    card.locator('[data-continent-action="open"]').click()
    page.wait_for_function(
        "() => { const s = document.getElementById('continent-stage');"
        " return s && !s.hidden && s.getAttribute('aria-busy') === 'false'; }", timeout=120_000)
    page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    tools = page.locator('#continent-sculpt [data-sculpt-tool]')
    assert tools.evaluate_all("buttons => buttons.every(b => b.dataset.tip || b.title)")
    page.locator("#continent-sculpt-height").fill("600")
    page.locator("#continent-sculpt-size").fill("40")
    for _ in range(2):
        page.locator("#btn-zoom-in").click()
    # The ground under the view is fetched once the panel draws.
    page.wait_for_function("() => AtlasContinentMaps.instance.sculpt().live()?.ready === true",
                           timeout=60_000)
    camera = page.evaluate("() => AtlasContinentMaps.instance.camera()")
    box = page.locator("#continent-canvas").bounding_box()

    def screen(r, c):
        return (box["x"] + (c + 0.5 - camera["cx"]) * camera["scale"] + box["width"] / 2,
                box["y"] + (r + 0.5 - camera["cy"]) * camera["scale"] + box["height"] / 2)

    height = "([r, c]) => AtlasContinentMaps.instance.sculpt().liveHeight(c + 0.5, r + 0.5)"
    before = page.evaluate(height, [row, col])
    assert before["now"] == before["saved"]
    x0, y0 = screen(row, col - 3)
    x1, y1 = screen(row, col + 3)
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y1, steps=8)
    # Still pressed: the ground has risen and is drawn, marked a preview.
    live = page.evaluate("() => AtlasContinentMaps.instance.sculpt().live()")
    assert live["drawing"] and page.evaluate(height, [row, col])["now"] > before["saved"] + 300.0
    page.wait_for_function("() => AtlasContinentMaps.instance.sculpt().live().tiles > 0")
    chip = page.locator("#continent-sculpt-provisional")
    chip.wait_for(state="visible")
    assert "Preview" in chip.inner_text()
    assert chip.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.mouse.up()
    page.wait_for_function(
        "() => document.getElementById('continent-sculpt')?.dataset.pending === '1'"
        " && document.getElementById('continent-sculpt').getAttribute('aria-busy') === 'false'",
        timeout=60_000)
    # Measured: the measured change is what stays drawn, as relief.
    page.wait_for_function(
        "() => document.getElementById('continent-sculpt').dataset.live === 'drawn'")
    measured = page.evaluate(height, [row, col])
    assert measured["now"] > measured["saved"] + 300.0
    assert not page.evaluate("() => AtlasContinentMaps.instance.sculpt().live().drawing")

    # Undo of the pending stroke: off the map at once, chip gone.
    page.locator("#continent-sculpt-undo").click()
    page.wait_for_function(
        "() => document.getElementById('continent-sculpt').dataset.live === 'ready'")
    undone = page.evaluate(height, [row, col])
    assert undone["now"] == undone["saved"]
    chip.wait_for(state="hidden")
    assert (world_dir / "world_data.npz").read_bytes() == saved

    # The same lasso gesture is measured on the continent rather than
    # turning into a stroke at the much coarser world's resolution.
    from test_sculpt_straight_polygon_flow import _draw_loop

    page.locator('[data-sculpt-tool="coast_lasso"]').click()
    shelf = page.get_by_role("slider", name="Shelf depth", exact=True)
    shelf.fill("200")
    assert "200 m" in page.locator('output[for=continent-sculpt-shelf_depth_m]').inner_text()
    x, y = screen(row, col)
    _draw_loop(page, [(x - 22, y - 22), (x + 22, y - 22),
                      (x + 22, y + 22), (x - 22, y + 22)])
    page.wait_for_function(
        "() => AtlasContinentMaps.instance.sculpt().pending().length === 1", timeout=60_000)
    record = page.evaluate("() => AtlasContinentMaps.instance.sculpt().pending()[0]")
    assert record["tool"] == "coast_lasso" and record["mode"] == "fold"
    assert record["made_on"]["number"] == number and record["shelf_depth_m"] == 200
    page.locator("#continent-sculpt-undo").click()
    assert page.evaluate("() => AtlasContinentMaps.instance.sculpt().pending().length") == 0
    assert (world_dir / "world_data.npz").read_bytes() == saved


#: Pixels changed in a strip of the stage's canvas between two snapshots
#: (device pixels; the strip in CSS pixels from the canvas's corner).
CHANGED_IN_STRIP = """([before, x0, y0, x1, y1]) => {
  const canvas = document.getElementById('continent-canvas');
  const k = canvas.width / canvas.getBoundingClientRect().width;
  const ctx = canvas.getContext('2d');
  const left = Math.floor(Math.min(x0, x1) * k) - 3, top = Math.floor(Math.min(y0, y1) * k) - 3;
  const w = Math.ceil(Math.abs(x1 - x0) * k) + 6, h = Math.ceil(Math.abs(y1 - y0) * k) + 6;
  const now = ctx.getImageData(left, top, w, h).data;
  const then = before ? Uint8ClampedArray.from(atob(before[`${left},${top},${w},${h}`] || ''), ch => ch.charCodeAt(0)) : null;
  if (!then) {
    let text = '';
    for (const value of now) text += String.fromCharCode(value);
    return { key: `${left},${top},${w},${h}`, data: btoa(text) };
  }
  let changed = 0;
  for (let i = 0; i < now.length; i += 4) {
    if (Math.abs(now[i] - then[i]) + Math.abs(now[i + 1] - then[i + 1]) + Math.abs(now[i + 2] - then[i + 2]) > 60) changed += 1;
  }
  return { changed };
}"""




def _chain_world():
    """The journey's world with two of its islands, both on one continent's
    map, kept as one authored chain."""
    import json
    import shutil
    from types import SimpleNamespace

    import cv2
    from world import continent_generation as gen
    from world import continent_island_moves as cim
    from world import continents as cn
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision

    source = _build_world()
    world_dir = source.parent / "world_continent_chain_journey"
    if not world_dir.exists():
        shutil.copytree(source, world_dir, ignore=shutil.ignore_patterns("continents", "world.json"))
        ensure_manifest(str(world_dir), world_id=world_dir.name, seed=11, name=CHAIN_WORLD,
                        project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    path = world_dir / "world_data.npz"
    with np.load(path) as saved:
        fields = {key: saved[key] for key in saved.files if key != "island_families"}
    height, width = fields["elevation"].shape
    land = fields["elevation"] > 0
    left = land.copy()
    from world.region_island_moves import _world_component
    islands = []
    while left.any():
        cells = _world_component(left, int(np.flatnonzero(left)[0]))
        left.reshape(-1)[cells] = False
        alone = np.zeros(land.shape, dtype=np.uint8)
        alone.reshape(-1)[cells] = 1
        # Standing in open sea, so the fine coast there is this island's own.
        round_it = cv2.dilate(alone, np.ones((5, 5), np.uint8)) > 0
        if 3 <= cells.size <= 300 and land[round_it].sum() == cells.size:
            islands.append(np.sort(cells))
    for number in [row["number"] for row in cn.list_continents(str(world_dir))["continents"]
                   if row["levels"]["standard"]["tile_count"] <= 12]:
        frame = cn.frame_continent(str(world_dir), number).frame
        near = []
        for cells in islands:
            row, col = divmod(int(cells[cells.size // 2]), width)
            lat, lon = 90 - (row + .5) * 180 / height, -180 + (col + .5) * 360 / width
            x, y = frame.forward_km(np.array([lat]), np.array([lon]))
            at = ((frame.y_max_km - float(y[0])) / frame.cell_km, (float(x[0]) - frame.x_min_km) / frame.cell_km)
            if 40 < at[0] < frame.h - 40 and 40 < at[1] < frame.w - 40:
                near.append(SimpleNamespace(cells=cells, at=at, lat=lat, lon=lon))
        if len(near) < 2:
            continue
        pairs = sorted(((a, b) for i, a in enumerate(near) for b in near[i + 1:]),
                       key=lambda pair: np.hypot(*np.subtract(pair[0].at, pair[1].at)))
        rows = []
        for i, island in enumerate(pairs[0], 1):
            runs = [[int(part[0]), int(part.size)] for part in
                    np.split(island.cells, np.flatnonzero(np.diff(island.cells) != 1) + 1)]
            rows.append({"id": f"edit_isles:{i}", "group": "edit_isles", "runs": runs,
                         "touching": False, "status": "present"})
        np.savez_compressed(path, **fields,
                            island_families=np.frombuffer(json.dumps(rows).encode(), dtype=np.uint8))
        cn._ANALYSES.clear()
        gen.generate(str(world_dir), number)
        try:
            told = [cim.pick(str(world_dir), number, i.lat, i.lon).get("chain") for i in pairs[0]]
        except ValueError:
            continue
        if told != [{"count": 2, "scope": "one"}] * 2:
            continue
        rebuild_index()
        return world_dir, number, frame, pairs[0], rows
    pytest.fail("no continent of this world has two world islands on its map")


CHAIN_WORLD = "Continent Chain Journey"


@pytest.mark.viewports('desktop', reason='one pick-up and drag on a continent map; no rebuild')
def test_a_whole_chain_is_picked_up_and_moved_on_a_continent_map(atlas_page):
    page = atlas_page.page
    _world_dir, number, frame, (first, second), rows = _chain_world()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {CHAIN_WORLD}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    atlas_page.open_world_tool("#btn-continents")
    page.locator(f'#continents-panel .continent-card[data-continent="{number}"] '
                 '[data-continent-action="open"]').click()
    page.wait_for_function(
        "() => { const s = document.getElementById('continent-stage');"
        " return s && !s.hidden && s.getAttribute('aria-busy') === 'false'; }", timeout=120_000)
    page.locator(SCULPT).click()
    page.locator('[data-sculpt-tool="move_island"]').click()
    together = page.locator("#continent-sculpt-chain")
    assert together.is_hidden()
    apart = float(np.hypot(*np.subtract(first.at, second.at)))
    page.evaluate("([fx, fy, scale]) => AtlasContinentMaps.instance.flyTo(fx, fy, scale)",
                  [(first.at[1] + second.at[1]) / 2 / frame.w,
                   (first.at[0] + second.at[0]) / 2 / frame.h, min(3, 380 / max(apart, 60))])
    page.wait_for_function("() => !document.getElementById('continent-stage').hasAttribute('data-flying')")
    camera = page.evaluate("() => AtlasContinentMaps.instance.camera()")
    box = page.locator("#continent-canvas").bounding_box()
    x = box["x"] + (first.at[1] - camera["cx"]) * camera["scale"] + box["width"] / 2
    y = box["y"] + (first.at[0] - camera["cy"]) * camera["scale"] + box["height"] / 2

    # One of a chain picked up: the panel says so and offers the rest.
    page.mouse.click(x, y)
    page.wait_for_function("() => AtlasContinentMaps.instance.sculpt().held()?.kind === 'world'", timeout=60_000)
    together.wait_for(state="visible")
    status = page.locator("#continent-sculpt-status")
    assert "chain of 2" in status.inner_text()
    together.select_option("group")
    page.wait_for_function("() => document.getElementById('continent-sculpt-status')"
                           ".textContent.startsWith('Picked up a chain of 2 islands')", timeout=60_000)
    SHOTS = Path("out")
    SHOTS.mkdir(exist_ok=True)
    page.screenshot(path=str(SHOTS / "continent-chain-held.png"))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 50, y + 30, steps=8)
    page.mouse.up()
    page.wait_for_function(
        "() => document.getElementById('continent-sculpt')?.dataset.pending === '1'"
        " && document.getElementById('continent-sculpt').getAttribute('aria-busy') === 'false'", timeout=60_000)
    record = page.evaluate("() => AtlasContinentMaps.instance.sculpt().pending()[0]")
    assert record["mode"] == "island_move" and record["family_selection"]["id"] == "edit_isles"
    assert record["family_selection"]["runs"] == sorted(run for row in rows for run in row["runs"])
    assert "Moved island chain" in page.locator("#continent-sculpt-pending").inner_text()
    page.screenshot(path=str(SHOTS / "continent-chain-moved.png"))
    clipped = page.evaluate("""() => [...document.querySelectorAll(
        '#continent-sculpt button, #continent-sculpt label, #continent-sculpt li, #continent-sculpt-status')]
      .filter(node => node.offsetParent && getComputedStyle(node).display !== 'inline'
        && (node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1))
      .map(node => node.textContent.trim())""")
    assert clipped == []
