"""Mountain guide: mark where mountains go in the Sculptor and rebuild.

A tester: "here are my mountains, can you base YOUR mountains on my
placement". The Mountain guide tool paints marks, not mountains: every
stroke joins one pending record, Undo steps back a stroke, and Apply
rebuilds the whole world from its plates (world/mountain_guide.py). The
review the rebuild writes then says how much of the marked land stands as
mountains, and the panel shows it.

Like the Plate motion journey this builds a small Sketch world once and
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

WORLD_ID = "world_mountain_guide_journey"
WORLD_NAME = "Mountain Guide Journey"


def _fresh_world():
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.world_collection import ensure

    base = Path(worlds_root()).parent / "mountain-guide-journey-base"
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


def _inland_runs(world_dir):
    """West-to-east runs of points well inside the land, longest first."""
    with np.load(world_dir / "world_data.npz") as saved:
        elevation = np.asarray(saved["elevation"])
    h, w = elevation.shape
    land = elevation > 0
    inland = land.copy()
    for shift in range(1, 5):
        inland &= np.roll(land, shift, 1) & np.roll(land, -shift, 1)
        inland[shift:] &= land[:-shift]
        inland[:-shift] &= land[shift:]
    found = []
    for row in range(int(h * 0.2), int(h * 0.8), 2):
        best, run, start = None, 0, 0
        for col in range(w):
            if inland[row, col]:
                if run == 0:
                    start = col
                run += 1
                if best is None or run > best[1]:
                    best = (start, run)
            else:
                run = 0
        if best and best[1] >= 12:
            found.append((best[1], row, best[0]))
    runs = []
    for run, row, start in sorted(found, reverse=True):
        lat = 90.0 - (row + 0.5) * 180.0 / h
        lons = [-180.0 + (start + run * k / 6 + 0.5) * 360.0 / w for k in range(1, 6)]
        runs.append([(lat, lon) for lon in lons])
    return runs


def _uncovered(page, point):
    return page.evaluate("""([x, y]) => Boolean(document.elementFromPoint(x, y)
      ?.closest('#map-container'))""", list(point))


def _paint(page, points):
    screen = [_screen(page, lat, lon) for lat, lon in points]
    for point in screen:
        _on_map(page, point)
    page.mouse.move(*screen[0])
    page.mouse.down()
    for a, b in zip(screen, screen[1:]):
        for k in range(1, 6):
            page.mouse.move(a[0] + (b[0] - a[0]) * k / 5, a[1] + (b[1] - a[1]) * k / 5)
    page.mouse.up()


def test_mountains_are_marked_undone_and_built_by_the_plates(atlas_page, tmp_path):
    page = atlas_page.page
    world_dir = _fresh_world()
    runs = _inland_runs(world_dir)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()

    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("mountain-guide")
    assert page.locator("#sculpt-tool-name").inner_text() == "Mountain guide"
    page.wait_for_function("window.mapEditor.mountainGuide?.loaded === true", timeout=60_000)
    assert "Nothing marked yet" in page.locator("#editor-mountain-guide-status").inner_text()

    # A wide belt of high peaks across the land.
    page.locator('[data-mountain-guide-strength="high"]').click()
    page.locator("#editor-mountain-guide-width").fill("400")
    assert page.locator('[data-mountain-guide-strength="high"]').get_attribute("aria-pressed") == "true"
    _hide_controls(page)
    # The longest inland run whose points the page's own panels leave clear.
    run = next((candidate for candidate in runs
                if all(_uncovered(page, _screen(page, lat, lon)) for lat, lon in candidate)), None)
    assert run, "no inland run is clear of the controls"
    _paint(page, run)
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges
      .some(row => row.mode === 'mountain_guide' && row.strokes.length === 1)""")
    page.locator("#sculpt-map-overlay .mountain-guide-stroke").first.wait_for(state="attached")
    # A second stroke joins the same record; Undo takes it back off.
    _paint(page, run[1:3])
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges
      .filter(row => row.mode === 'mountain_guide').map(row => row.strokes.length).join() === '2'""")
    page.evaluate("window.mapEditor.undo()")
    record = page.evaluate("""() => window.mapEditor.pendingEdits.elevation_nudges
      .find(row => row.mode === 'mountain_guide')""")
    assert len(record["strokes"]) == 1
    stroke = record["strokes"][0]
    assert stroke["strength"] == "high" and stroke["width_km"] == 400
    assert len(stroke["points"]) >= 3
    assert stroke["points"][0]["lat"] == pytest.approx(run[0][0], abs=2.5)

    _show_controls(page)
    assert "1 strokes in the guide" in page.locator("#editor-mountain-guide-status").inner_text()
    page.screenshot(path=str(tmp_path / "mountain-guide-tool.png"))
    page.locator("#sculpt-open-edits").click()
    page.locator("#sculpt-pending-list li", has_text="Mountain guide").first.wait_for()

    # Apply: reviewed as a whole-world rebuild, then rebuilt.
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled",
                           timeout=180_000)
    assert "rebuilt from its plates up" in page.locator("#text-input-modal").inner_text()
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)

    provenance = json.loads((world_dir / "tectonic_provenance.json").read_text())
    review = provenance["mountain_guide"]
    assert review["sources"] == ["painted"]
    assert review["mountain_share_above_1500m"] >= 0.6, review
    # The panel reads the review back after the rebuild.
    page.get_by_label("Sculpt tool", exact=True).select_option("view")
    page.get_by_label("Sculpt tool", exact=True).select_option("mountain-guide")
    page.wait_for_function("""() => document.getElementById('editor-mountain-guide-status')
      ?.textContent.includes('Last build')""", timeout=60_000)
    shutil.rmtree(world_dir, ignore_errors=True)
