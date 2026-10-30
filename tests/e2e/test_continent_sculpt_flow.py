"""Sculpting both ways, in the browser (docs/continent-maps.md, C9).

On a Sketch world's continent map, Sculpt paints a raise stroke on the
continent's fine cells. Apply reviews it (the review says it was made on the
continent and updates both maps), rebuilds the world and brings the
continent's tiles up to date: the world's cells rise by the stroke's mean over
them, and the continent shows the stroke's full shape. Undo takes the edit
out of the world's list and both maps come back as they were.
"""
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.e2e

WORLD_ID = "world_continent_sculpt_journey"
WORLD_NAME = "Continent Sculpt Journey"


def _build_world():
    import dataclasses
    from generate import build_world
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
    page.locator("#continent-sculpt-toggle").click()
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
