"""Plate motion: turn a tectonic plate in the Sculptor and rebuild the world.

A tester: "I'd love to be able to change that in the editor, though idk how
that would work with mountains + other geology." The Plate motion tool shows
every plate's arrow; dragging its head stages one record, Reverse turns it
round, Undo steps back, and Apply rebuilds the whole world from its plates
(world/plate_motion.py), so its boundaries are classified again.

Like the Move island journey this builds a small Sketch world once and
starts from a fresh copy of it.
"""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from test_built_island_flow import _hide_controls, _on_map, _screen, _show_controls
from test_sculpt_protection_flow import raise_sculptor

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop')]

WORLD_ID = "world_plate_motion_journey"
WORLD_NAME = "Plate Motion Journey"


def _fresh_world():
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.world_collection import ensure

    base = Path(worlds_root()).parent / "plate-motion-journey-base"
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


def _uncovered(page, point):
    return page.evaluate("""([x, y]) => Boolean(document.elementFromPoint(x, y)
      ?.closest('#map-container'))""", list(point))


def test_a_plate_is_turned_reversed_undone_and_rebuilt(atlas_page, tmp_path):
    page = atlas_page.page
    world_dir = _fresh_world()
    with np.load(world_dir / "world_data.npz") as saved:
        before = np.asarray(saved["boundary_type"])
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()

    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("plate-motion")
    assert page.locator("#sculpt-tool-name").inner_text() == "Plate motion"
    page.wait_for_function("window.mapEditor.plateMotion?.plates?.length > 1", timeout=60_000)
    page.locator("#sculpt-map-overlay .plate-motion-head").first.wait_for(state="attached")
    assert "plates" in page.locator("#editor-plate-motion-status").inner_text()

    # Press on the head of a plate's arrow and drag it somewhere new.
    _hide_controls(page)
    plates = page.evaluate("window.mapEditor.plateMotion.plates")
    tips = page.evaluate("""(plates) => plates.map(plate => AtlasSculptPlateMotion.arrowEnd(
      plate, plate.bearing_deg, plate.speed_cm_yr))""", plates)
    chosen = None
    for plate, tip in sorted(zip(plates, tips), key=lambda row: -row[0]["share"]):
        head = _screen(page, tip["lat"], tip["lon"])
        anchor = _screen(page, plate["lat"], plate["lon"])
        if abs(plate["lat"]) < 55 and _uncovered(page, head) and _uncovered(page, anchor):
            chosen = (plate, head, anchor)
            break
    assert chosen, "no plate's arrow is clear of the controls"
    plate, head, anchor = chosen
    _on_map(page, head)
    # Out the far side of the anchor: roughly the way back.
    end = (anchor[0] - (head[0] - anchor[0]), anchor[1] - (head[1] - anchor[1]))
    page.mouse.move(*head)
    page.mouse.down()
    for k in range(1, 9):
        page.mouse.move(head[0] + (end[0] - head[0]) * k / 8, head[1] + (end[1] - head[1]) * k / 8)
    page.mouse.up()
    page.wait_for_function("""(id) => window.mapEditor.pendingEdits.elevation_nudges
      .some(row => row.mode === 'plate_motion' && row.plate === id)""", arg=plate["id"])
    dragged = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'plate_motion')""")
    turn = (dragged["bearing_deg"] - plate["bearing_deg"]) % 360
    assert 120 < turn < 240, (dragged, plate)

    # Reverse turns it round; Undo steps back to the drag.
    _show_controls(page)
    page.locator("#btn-plate-motion-reverse").click()
    page.wait_for_function("""(bearing) => Math.abs(((window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'plate_motion').bearing_deg - bearing) % 360 + 360) % 360 - 180) < 0.2""",
                           arg=dragged["bearing_deg"])
    page.evaluate("window.mapEditor.undo()")
    assert page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .filter(row => row.mode === 'plate_motion')""") == [dragged]
    # The plain reversal of the plate as built is what is applied.
    page.evaluate("window.mapEditor.undo()")
    assert not page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .some(row => row.mode === 'plate_motion')""")
    page.locator("#btn-plate-motion-reverse").click()
    record = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'plate_motion')""")
    assert abs(((record["bearing_deg"] - plate["bearing_deg"]) % 360) - 180) < 0.2
    assert record["speed_cm_yr"] == pytest.approx(plate["speed_cm_yr"], abs=0.051)

    page.screenshot(path=str(tmp_path / "plate-motion-tool.png"))
    page.locator("#sculpt-open-edits").click()
    page.locator("#sculpt-pending-list li", has_text="drifts").first.wait_for()

    # Apply: reviewed as a whole-world rebuild, then rebuilt.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled",
                           timeout=180_000)
    page.screenshot(path=str(tmp_path / "plate-motion-review.png"))
    assert "every boundary" in page.locator("#text-input-modal").inner_text()
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)

    provenance = json.loads((world_dir / "tectonic_provenance.json").read_text())
    (motion,) = provenance["author_motions"]["plates"]
    assert motion["plate"] == plate["id"]
    assert motion["bearing_deg"] == record["bearing_deg"]
    with np.load(world_dir / "world_data.npz") as saved:
        after = np.asarray(saved["boundary_type"])
        plate_id = np.asarray(saved["plate_id"])
    own = plate_id == plate["id"]
    assert (after[own] != before[own]).any(), "the plate's boundaries were not read again"
