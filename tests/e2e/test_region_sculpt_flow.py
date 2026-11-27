"""Sculpting a region world's region, in the browser (region worlds; continent
maps C9 for regions).

A 50 × 50 mile region world of islands is made as Create makes it. Its home
map opens on the region; Sculpt paints a raise stroke on the region's finest simulated
cells. Apply reviews it (made on the region, updating the world and the
region), rebuilds the world and brings the region up to date: the world's
cells rise by the stroke's mean over them and the region shows the stroke's
full shape. Undo takes the edit out of the world's list and both maps come
back as they were. Move island then picks up an island only the region
holds, drags it out to sea and applies it as one world edit: the region
shows it at its new place, its old site is sea, and Undo takes it back.
"""
import json
import shutil

import numpy as np
import pytest
from test_region_travel_flow import _region_world
from tests.e2e.map_shell import SCULPT

pytestmark = pytest.mark.e2e


def _elevation(world_dir):
    with np.load(world_dir / "world_data.npz", allow_pickle=False) as data:
        return np.asarray(data["elevation"], dtype=float)


def _tiles(world_dir, rid):
    record = json.loads((world_dir / "regions" / rid / "standard" / "build.json").read_text())
    return [[(t["id"], t.get("digest"), t.get("water_digest")) for t in s["tiles"]]
            for s in record["steps"]]


def _painted(world_dir, rid):
    """The finest simulated step: its frame and stored heights."""
    from world import region_maps as rm
    from world import region_sculpt as rsc
    steps = rm.plan_level(str(world_dir), rm.read_spec(str(world_dir), rid), "standard")["steps"]
    sf = steps[rsc.paint_step(steps)]
    z, known = rsc.stored_ground(str(world_dir), rid, "standard", sf, (0, sf.frame.h, 0, sf.frame.w))
    return steps, sf, z, known


def _updated(page, count):
    page.wait_for_function(
        "n => Number(document.getElementById('continent-stage')?.dataset.updated || 0) >= n"
        " && AtlasContinentMaps.instance.current()?.home === true"
        " && document.getElementById('continent-stage').getAttribute('aria-busy') === 'false'",
        arg=count, timeout=900_000)


def _confirm(page, alternative=False):
    page.locator("#text-input-modal").wait_for(state="visible", timeout=120_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled")
    if alternative and page.locator("#text-input-alternative").is_visible():
        page.locator("#text-input-alternative").click()
    else:
        page.locator("#text-input-submit").click()


@pytest.mark.viewports('desktop', reason='a real region world build and rebuild; one viewport is enough')
@pytest.mark.merge_on_demand
def test_a_stroke_painted_on_a_region_reaches_the_world_and_undo_brings_both_back(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page, worlds, before)
    finally:
        # The world reopens on its region after the undo's rebuild, and a
        # reload would open it again from the Library and read it while its
        # folder goes (404s): leave the app before deleting it.
        atlas_page.leave()
        # The host planet and its region are this journey's own: delete them.
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


#: A coast of islands, so the region holds islands of its own to move.
BRIEF = "a rocky coast of small islands and fishing villages"
#: The host planet is pinned: a fresh seed each run sometimes gave a coast
#: with no island too small for the planet's cells (8 to 61% land, the land
#: one mass), so none was the region's own to move. A generator epoch can
#: take this seed's islands too (555 held one at epoch 176, not at 177):
#: then find another that fails no sooner than Move island.
SEED = 101


def _journey(atlas_page, worlds, before):
    from world import region_sculpt as rsc
    page = atlas_page.page
    # At epoch 215 the first site (44.4814 N, 108.8538 E) contains a
    # 151-cell island. The second site's island meets the region edge.
    _region_world(atlas_page, BRIEF, seed=SEED, site_index=0)
    world_dir = next(path for path in worlds.iterdir() if path.is_dir() and path.name not in before)
    rid = page.evaluate("() => AtlasContinentMaps.instance.current().region")
    world_before = _elevation(world_dir)
    tiles_before = _tiles(world_dir, rid)
    # The island Move island takes, found on the region as built (each undo
    # below brings this ground back), so a region without one fails here.
    islet = _islet(world_dir, rid)
    steps, sf, z_before, known = _painted(world_dir, rid)
    # A land cell near the middle of the painted step, in the viewer's cells.
    rows, cols = np.nonzero(known & (z_before > 20.0))
    k = int(np.argmin((rows - sf.frame.h / 2) ** 2 + (cols - sf.frame.w / 2) ** 2))
    row, col = int(rows[k]), int(cols[k])
    row0, col0, span = rsc.finest_offset(steps, sf)

    # Sculpt: a raise stroke across the site, on the region's simulated cells.
    toggle = page.locator(SCULPT)
    toggle.wait_for(state="visible")
    toggle.click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    assert page.locator("#continent-sculpt-title").inner_text() == "Sculpt the region"
    page.locator("#continent-sculpt-height").fill("400")
    # The brush starts about four simulated cells across: it paints there.
    assert float(page.locator("#continent-sculpt-size").input_value()) == pytest.approx(
        4 * sf.frame.cell_km, abs=0.1)
    camera = page.evaluate("() => AtlasContinentMaps.instance.camera()")
    box = page.locator("#continent-canvas").bounding_box()

    def screen(r, c):
        fr, fc = row0 + (r + 0.5) * span, col0 + (c + 0.5) * span
        return (box["x"] + (fc - camera["cx"]) * camera["scale"] + box["width"] / 2,
                box["y"] + (fr - camera["cy"]) * camera["scale"] + box["height"] / 2)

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
    assert record["mode"] == "fold" and record["made_on"]["map"] == "region"
    # The stroke's line is said once, in the pending list; and an unnamed
    # region is called by its number in the bar, as in the region list.
    assert " m on " in page.locator("#continent-sculpt-pending").inner_text()
    assert " m on " not in page.locator("#continent-sculpt-status").inner_text()
    assert page.locator("#continent-scope-here").inner_text() != "Region"
    assert record["made_on"]["region"] == rid and record["made_on"]["step"] == sf.step
    cells = np.asarray(record["fold"]["cells"])
    delta = np.asarray(record["fold"]["delta_m"])
    assert cells.size and delta.max() > 0.0

    # Apply: the review names the region and the maps it updates.
    page.locator("#continent-sculpt-apply").click()
    page.locator("#text-input-modal").wait_for(state="visible", timeout=120_000)
    review = page.locator("#text-input-modal").inner_text().lower()
    assert "made on" in review and "maps updated" in review and "the world" in review
    _confirm(page)
    _updated(page, 1)
    assert record["id"] in (world_dir / "overrides.json").read_text()

    # The world's cells rose by the stroke's mean over them.
    rose = (_elevation(world_dir) - world_before).ravel()[cells]
    assert abs(rose.mean() - delta.mean()) <= max(1.0, 0.5 * delta.mean())
    # The region shows the stroke's full shape: far more than the world's mean.
    _steps, _sf, z_after, _known = _painted(world_dir, rid)
    gain = z_after - z_before
    assert gain[row, col] > 0.5 * 400.0 and gain[row, col] > 10.0 * delta.max()
    assert _tiles(world_dir, rid) != tiles_before

    # Undo: the edit leaves the world's list; both maps come back as they were.
    # The world reopened on its region after the rebuild: Sculpt again.
    if page.locator("#continent-sculpt").is_hidden():
        page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    page.locator("#continent-sculpt-undo").click()
    _confirm(page, alternative=True)
    _updated(page, 2)
    assert record["id"] not in (world_dir / "overrides.json").read_text()
    assert np.array_equal(_elevation(world_dir), world_before)
    assert _tiles(world_dir, rid) == tiles_before

    _move_an_island(page, world_dir, rid, world_before, tiles_before, islet)


def _islet(world_dir, rid):
    """An island only the region holds, the finest cell deepest inside it,
    and the nearest open sea a few kilometres off (all in finest cells)."""
    import cv2
    from world import region_island_moves as rim
    from world import region_maps as rm
    from world import region_sculpt as rsc
    steps = rm.plan_level(str(world_dir), rm.read_spec(str(world_dir), rid), "standard")["steps"]
    sf = steps[-1]
    z, known = rsc.stored_ground(str(world_dir), rid, "standard", sf, (0, sf.frame.h, 0, sf.frame.w))
    land = (known & (z > 0)).astype(np.uint8)
    count, labels = cv2.connectedComponents(land, connectivity=4)
    sizes = np.bincount(labels.ravel())
    open_sea = cv2.erode(((z <= 0) & known).astype(np.uint8), np.ones((41, 41), np.uint8)) > 0
    # The destination and its inspection window must both fit inside the map.
    open_sea[:40] = open_sea[-40:] = False
    open_sea[:, :40] = open_sea[:, -40:] = False
    sea_rows, sea_cols = np.nonzero(open_sea)
    seen = []
    for k in np.argsort(sizes):
        if k == 0 or not 30 <= sizes[k] <= 20000:
            continue
        island = labels == k
        inside = cv2.distanceTransform(island.astype(np.uint8), cv2.DIST_L2, 3)
        row, col = np.unravel_index(int(np.argmax(inside)), inside.shape)
        lat, lon = float(sf.frame.lat_deg[row, col]), float(sf.frame.lon_deg[row, col])
        try:
            kind = rim.pick(str(world_dir), rid, "standard", lat, lon)["kind"]
        except ValueError as exc:
            kind = str(exc)
        seen.append((int(sizes[k]), kind))
        if kind != "region":
            continue
        reach = (sea_rows - row) ** 2 + (sea_cols - col) ** 2
        near = reach >= 60 ** 2
        if not near.any():
            continue
        best = int(np.argmin(np.where(near, reach, np.inf)))
        return sf, island, (row, col), (int(sea_rows[best]), int(sea_cols[best]))
    pytest.fail(f"the region has no island of its own to move: {seen[:20]}, "
                f"land {land.mean():.2f}, open sea {open_sea.mean():.3f}")


def _move_an_island(page, world_dir, rid, world_before, tiles_before, islet):
    """Move island: an island only the region holds is picked up, dragged
    out to sea and applied as one world edit; the region shows it at its new
    place and the old site is sea. Undo takes it back."""
    sf, island, (row, col), (sea_row, sea_col) = islet
    if page.locator("#continent-sculpt").is_hidden():
        page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    page.locator('[data-sculpt-tool="move_island"]').click()
    # Close enough to see the island whole and its new place.
    frame = sf.frame
    page.evaluate("([fx, fy]) => AtlasContinentMaps.instance.flyTo(fx, fy, 1.5)",
                  [(col + sea_col + 1) / 2 / frame.w, (row + sea_row + 1) / 2 / frame.h])
    page.wait_for_function("() => Math.abs(AtlasContinentMaps.instance.camera().scale - 1.5) < 1e-6")
    camera = page.evaluate("() => AtlasContinentMaps.instance.camera()")
    box = page.locator("#continent-canvas").bounding_box()

    def screen(r, c):
        return (box["x"] + (c + 0.5 - camera["cx"]) * camera["scale"] + box["width"] / 2,
                box["y"] + (r + 0.5 - camera["cy"]) * camera["scale"] + box["height"] / 2)

    x0, y0 = screen(row, col)
    x1, y1 = screen(sea_row, sea_col)
    page.mouse.click(x0, y0)
    page.wait_for_function("() => AtlasContinentMaps.instance.sculpt().held()?.kind === 'region'",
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
    assert record["made_on"]["map"] == "region" and record["made_on"]["region"] == rid
    assert "Move island" in page.locator("#continent-sculpt-pending").inner_text()

    page.locator("#continent-sculpt-apply").click()
    page.locator("#text-input-modal").wait_for(state="visible", timeout=120_000)
    assert "made on" in page.locator("#text-input-modal").inner_text().lower()
    _confirm(page)
    _updated(page, 3)
    assert record["id"] in (world_dir / "overrides.json").read_text()
    from world import region_sculpt as rsc
    z, _known = rsc.stored_ground(str(world_dir), rid, "standard", sf, (0, frame.h, 0, frame.w))
    # The old site is sea; the island stands out at sea.
    assert (z[island] <= 0).mean() > 0.9
    near = z[sea_row - 40:sea_row + 41, sea_col - 40:sea_col + 41]
    assert (near > 0).sum() > 0.3 * island.sum()

    # Undo, from the region's own panel: both maps come back as they were.
    if page.locator("#continent-sculpt").is_hidden():
        page.locator(SCULPT).click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    page.locator("#continent-sculpt-undo").click()
    _confirm(page, alternative=True)
    _updated(page, 4)
    assert record["id"] not in (world_dir / "overrides.json").read_text()
    assert np.array_equal(_elevation(world_dir), world_before)
    assert _tiles(world_dir, rid) == tiles_before
