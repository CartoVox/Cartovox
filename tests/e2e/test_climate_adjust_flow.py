"""More rain over the whole planet of a built world, applied, and reviewed.

A Delta V14 tester asked "is there any way to adjust climate post-build, like
add in rainfall onto the entire globe". The Climate panel (climate-adjust.js)
asks for a change of the planet's rainfall in per cent and of its temperature
in degrees; applying it rebuilds the world from the climate on the terrain it
has (world/climate_rebuild.py) and shows what changed. This journey opens the
panel from the Tools menu on a small Sketch world, asks for half as much rain
again, applies it and reads the review; the heights are the same to the byte.

The browser fixture's world is drawn rather than simulated, so it cannot be
rebuilt; like the crater journey this one builds a small Sketch world once and
starts from a fresh copy of it.
"""
import shutil
from pathlib import Path

import numpy as np
import pytest

from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e

WORLD_ID = "world_climate_adjust_journey"
WORLD_NAME = "Climate Adjust Journey"


def _fresh_world():
    """A pristine copy of a Sketch world, registered in the library."""
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.world_collection import ensure

    base = Path(worlds_root()).parent / "climate-adjust-journey-base"
    world_dir = Path(worlds_root()) / WORLD_ID
    if not (base / "world_data.npz").exists():
        # Built where it is opened: the saved ground answers for its folder.
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        build_world(dataclasses.replace(cfg, seed=4343, out_dir=str(world_dir)),
                    atlas_enabled=False, prepare_deferred_atlas=False)
        shutil.copytree(world_dir, base)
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


def _elevation(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        return saved["elevation"].tobytes()


@pytest.mark.viewports("desktop", reason="the climate change does not depend on the layout")
def test_more_rain_over_the_whole_planet_keeps_the_terrain_and_shows_what_changed(atlas_page):
    page = atlas_page.page
    world_dir = _fresh_world()
    before = _elevation(world_dir)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()

    # In the Tools menu's Simulation group, beside the Climate Lab.
    atlas_page.open_world_tool("#btn-climate-adjust")
    panel = page.locator("#climate-adjust-panel")
    panel.wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('climate-adjust-rain-note').textContent.includes('mm')")
    assert page.locator("#btn-climate-adjust-apply").is_disabled()
    page.locator("#climate-adjust-rain").fill("50")
    assert page.locator("#climate-adjust-rain-value").inner_text() == "+50%"
    note = page.locator("#climate-adjust-rain-note").inner_text()
    assert "→" in note and "mm of rain a year" in note
    assert page.locator("#btn-climate-adjust-apply").is_enabled()
    clipped = [row for row in scan(page) if "climate-adjust" in str(row)]
    assert not clipped, format_rows(clipped)

    # Asked first: the terrain is kept, and nothing is written until then.
    page.locator("#btn-climate-adjust-apply").click()
    dialog = page.locator("#text-input-modal:not(.hidden)")
    dialog.wait_for(state="visible", timeout=60_000)
    description = page.locator("#text-input-description").inner_text()
    assert "Climate: global rainfall +50%." in description
    assert "terrain stays exactly as it is" in description
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)

    # The review: what changed, and that the ground did not.
    if not panel.is_visible():
        atlas_page.open_world_tool("#btn-climate-adjust")
    review = page.locator("#climate-adjust-review")
    page.wait_for_function(
        "document.getElementById('climate-adjust-review').textContent.includes('What changed')",
        timeout=60_000)
    text = review.inner_text()
    assert "Mean rainfall over land" in text and "Desert" in text
    assert "The terrain is exactly as it was." in text
    # The sliders start again from the world as it now is.
    assert page.locator("#climate-adjust-rain").input_value() == "0"
    assert _elevation(world_dir) == before
    shutil.rmtree(world_dir, ignore_errors=True)
    shutil.rmtree(world_dir.parent.parent / "climate-adjust-journey-base", ignore_errors=True)
