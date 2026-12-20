"""Work on a world while it is still being built (FUTURE-WORKS A-23).

A Sketch build of seed 991 is started from the page. The build window offers
"Shape the terrain now" (was "Shape while it builds…") from the start; the workbench says there is nothing
to shape until the relief arrives, then opens the Sculptor's own engine on the
relief the rebuild starts from. A raise is staged, the build finishes
untouched, and the staged edit is applied through the Sculptor's ordinary
review and Review & re-simulate. The saved ground under the raise is higher
afterwards than the world the build produced.
"""
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.e2e

#: Where the raise goes: the middle of the sheet, which is where the click
#: lands. Seed 991 has ocean there, so a raise is plainly visible.
CENTRE = {"lat": 0.0, "lon": 0.0}


def _elevation_at(world_dir, where):
    with np.load(world_dir / "world_data.npz") as saved:
        elevation = saved["elevation"]
    height, width = elevation.shape
    row = min(height - 1, int((90 - where["lat"]) / 180 * height))
    col = int((where["lon"] + 180) / 360 * width) % width
    # A small window, so a cell's own erosion cannot hide a 2 km raise.
    return float(elevation[max(0, row - 2):row + 3, col - 2:col + 3].mean())


def _start_sketch(page, seed):
    """A Sketch build without an atlas, started the way Generate starts one."""
    page.evaluate("""() => {
      const tier = document.querySelector('input[name="header-tier"][value="sketch"]');
      tier.checked = true; tier.dispatchEvent(new Event('change', {bubbles: true}));
      const atlas = document.getElementById('header-atlas');
      atlas.checked = false; atlas.dispatchEvent(new Event('change', {bubbles: true}));
    }""")
    with page.expect_response("**/api/generate") as started:
        page.evaluate(f"triggerFullGeneration({int(seed)}, 'balanced')")
    return started.value.json()["world_id"]


def _click_centre(page):
    box = page.locator("#build-workbench-sheet").bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    return box


@pytest.mark.viewports('desktop', reason='one real build and one real rebuild are the point')
def test_a_raise_staged_while_the_world_builds_is_applied_after_it_is_saved(atlas_page):
    from world.paths import worlds_root

    page = atlas_page.page
    world_id = _start_sketch(page, 991)

    # Offered from the start, honest about there being nothing yet.
    shape = page.locator("#btn-build-workbench")
    shape.wait_for(state="visible")
    # The build window says what is live, in words.
    page.locator("#generation-live-work").wait_for(state="visible")
    artifact = Path("out/test-artifacts/build-workbench")
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / f"build-window-{atlas_page.viewport['name']}.png"))
    shape.click()
    workbench = page.locator("#build-workbench")
    workbench.wait_for(state="visible")
    assert page.locator("#generation-modal").is_hidden()
    lore = page.locator('[data-can="lore"]')
    assert "Not yet" in lore.inner_text()
    assert "Editing them before they exist is not possible" in lore.inner_text()

    # The relief arrives mid-build and the Sculptor's engine takes it.
    page.wait_for_function("window.buildWorkbench.ready()", timeout=120_000)
    assert page.evaluate("window.buildWorkbench.state.status") == "running"
    assert "Now" in page.locator('[data-can="terrain"]').inner_text()
    known = page.locator("#build-workbench-known").inner_text()
    assert "Land" in known and "Highest ground" in known

    page.locator('[data-workbench-tool="raise"]').click()
    page.locator("#build-workbench-height").fill("2500")
    page.locator("#build-workbench-radius").fill("600")
    box = _click_centre(page)
    readout = page.locator("#build-workbench-readout").inner_text()
    assert readout.startswith("Staged:"), readout
    assert page.locator("#build-workbench-staged li").count() == 1
    assert "re-simulates the world once it is saved" in page.locator(
        "#build-workbench-plan").inner_text()
    # Drawn live by the Sculptor's engine over the relief, not sent anywhere.
    summary = page.evaluate("window.buildWorkbench.state.live.summary()")
    assert summary["affected_cells"] > 0 and summary["maximum_change_m"] > 1000
    page.screenshot(path=str(artifact / f"staged-{atlas_page.viewport['name']}.png"))

    # Climate and biomes, once solved, can be read cell by cell.
    page.wait_for_function("window.buildWorkbench.state.biomes !== null", timeout=120_000)
    page.locator("#build-workbench-view").select_option("biomes")
    page.locator('[data-workbench-tool="inspect"]').click()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    reading = page.locator("#build-workbench-readout").inner_text()
    assert "as the plates left it" in reading and "°C mean" in reading, reading
    assert "Mean land temperature" in page.locator("#build-workbench-known").inner_text()
    page.screenshot(path=str(artifact / f"biomes-{atlas_page.viewport['name']}.png"))

    # The build finishes as it would have; the edit waits to be applied.
    apply = page.locator("#btn-build-workbench-apply")
    apply.wait_for(state="visible", timeout=300_000)
    assert apply.inner_text() == "Apply your 1 staged edit"
    # The folder took the world's name when its first build ended
    # (world/world_move.py); the page knows where it went.
    world_id = page.evaluate("id => window.AtlasWorldFolder.current(id)", world_id)
    world_dir = Path(worlds_root()) / world_id
    before = _elevation_at(world_dir, CENTRE)
    # The build's working fields went with it; its pictures stay.
    assert not (world_dir / "previews" / "live-relief.cvlf").exists()
    assert (world_dir / "previews" / "live-relief.png").exists()

    apply.click()
    page.locator("#editor-toolbar[open]").wait_for(state="visible")
    assert page.evaluate("window.mapEditor.currentWorldId") == world_id
    assert page.evaluate("window.mapEditor.pendingEdits.elevation_nudges.length") == 1
    assert page.evaluate("localStorage.getItem('cartovox.stagedEdits.v1')") is None

    # A measured review reads the freshly written world. Wait for its
    # response within the editor's REVIEW_TIMEOUT_MS, then check the dialog.
    with page.expect_response("**/sculpt-review", timeout=180_000) as review:
        page.locator("#btn-apply-resimulate").click()
    assert review.value.ok
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    assert page.locator("#text-input-eyebrow").inner_text() == "Rebuild review"
    with page.expect_response("**/resimulate") as rebuilt:
        page.locator("#text-input-submit").click()
    assert rebuilt.value.ok
    page.wait_for_function(
        "window.mapEditor.pendingEdits.elevation_nudges.length === 0", timeout=300_000)
    # The rebuild never brings the workbench back.
    assert page.locator("#btn-build-workbench").is_hidden()
    page.wait_for_function(
        "document.getElementById('generation-modal').dataset.interactionState === 'completed'",
        timeout=300_000)
    after = _elevation_at(world_dir, CENTRE)
    assert after > before + 500, (before, after)


@pytest.mark.viewports('desktop', reason='the queue is the point, not the layout')
def test_a_cancelled_build_keeps_what_was_staged_for_the_next_one(atlas_page):
    page = atlas_page.page
    _start_sketch(page, 991)
    page.locator("#btn-build-workbench").click()
    page.wait_for_function("window.buildWorkbench.ready()", timeout=120_000)
    page.locator('[data-workbench-tool="pin"]').click()
    page.locator("#build-workbench-pin-name").fill("The Glass Door")
    _click_centre(page)
    assert "Pins are read after the simulation" in page.locator(
        "#build-workbench-plan").inner_text()

    page.locator("#btn-build-workbench-back").click()
    page.locator("#btn-cancel-generation").click()
    page.wait_for_function(
        "document.getElementById('generation-modal').dataset.interactionState === 'deferred'",
        timeout=120_000)
    page.wait_for_function(
        "document.getElementById('generation-live-work').textContent.includes('kept for the next build')")
    stored = page.evaluate("JSON.parse(localStorage.getItem('cartovox.stagedEdits.v1'))")
    assert [[edit["value"]["name"] for edit in queue["edits"]] for queue in stored["queues"]] \
        == [["The Glass Door"]]
    assert stored["queues"][0]["outcome"] == "cancelled"

    # The next build offers them again, before it has anything to show; a
    # Sketch can reach its relief within the first second, and the line
    # then counts them as staged over this build instead.
    _start_sketch(page, 992)
    page.wait_for_function("""() => {
      const text = document.getElementById('generation-live-work').textContent;
      return text.includes('1 edit kept from an earlier build')
        || text.includes('1 edit staged, applied after the world is saved');
    }""")
    page.locator("#btn-build-workbench").click()
    assert "The Glass Door" in page.locator("#build-workbench-staged").inner_text()
    page.locator("#btn-build-workbench-back").click()
    page.locator("#btn-cancel-generation").click()
    page.wait_for_function(
        "document.getElementById('generation-modal').dataset.interactionState === 'deferred'",
        timeout=120_000)
