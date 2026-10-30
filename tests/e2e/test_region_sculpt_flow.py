"""Sculpting a region world's region, in the browser (region worlds; continent
maps C9 for regions).

A 50 × 50 mile region world is made as Create makes it. Its home map opens
on the region; Sculpt paints a raise stroke on the region's finest simulated
cells. Apply reviews it (made on the region, updating the world and the
region), rebuilds the world and brings the region up to date: the world's
cells rise by the stroke's mean over them and the region shows the stroke's
full shape. Undo takes the edit out of the world's list and both maps come
back as they were.
"""
import json
import shutil

import numpy as np
import pytest
from test_region_travel_flow import _region_world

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
def test_a_stroke_painted_on_a_region_reaches_the_world_and_undo_brings_both_back(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page, worlds, before)
    finally:
        # The world reopens on its region after the undo's rebuild and keeps
        # reading it: back to the Library before its folder goes.
        atlas_page.reload()
        # The host planet and its region are this journey's own: delete them.
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _journey(atlas_page, worlds, before):
    from world import region_sculpt as rsc
    page = atlas_page.page
    _region_world(atlas_page)
    world_dir = next(path for path in worlds.iterdir() if path.is_dir() and path.name not in before)
    rid = page.evaluate("() => AtlasContinentMaps.instance.current().region")
    world_before = _elevation(world_dir)
    tiles_before = _tiles(world_dir, rid)
    steps, sf, z_before, known = _painted(world_dir, rid)
    # A land cell near the middle of the painted step, in the viewer's cells.
    rows, cols = np.nonzero(known & (z_before > 20.0))
    k = int(np.argmin((rows - sf.frame.h / 2) ** 2 + (cols - sf.frame.w / 2) ** 2))
    row, col = int(rows[k]), int(cols[k])
    row0, col0, span = rsc.finest_offset(steps, sf)

    # Sculpt: a raise stroke across the site, on the region's simulated cells.
    toggle = page.locator("#continent-sculpt-toggle")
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
        page.locator("#continent-sculpt-toggle").click()
    page.locator("#continent-sculpt").wait_for(state="visible")
    page.locator("#continent-sculpt-undo").click()
    _confirm(page, alternative=True)
    _updated(page, 2)
    assert record["id"] not in (world_dir / "overrides.json").read_text()
    assert np.array_equal(_elevation(world_dir), world_before)
    assert _tiles(world_dir, rid) == tiles_before
