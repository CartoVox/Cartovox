"""A what-if prevailing wind on a region world (world/whatif_wind.py, TP-7).

A 50 × 50 mile region world is made as Create makes it. In the Weather
panel's What-if wind fold the author types a wind and previews it: the
region's rain now, under the what-if wind and the change, labelled as a
preview, and nothing about the world written. Apply makes it the world's
wind over the region and rebuilds the world from its climate, keeping the
terrain; the region's map is built again on it. Undo puts the planet's own
wind back the same way, and the region's rain with it.

At the minimum window the fold, its pictures and its buttons fit the panel.
"""
import hashlib
import json
import shutil

import numpy as np
import pytest
from playwright.sync_api import expect
from test_region_travel_flow import _region_world

pytestmark = pytest.mark.e2e

BRIEF = "a green coast of hills and river valleys"


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rain(world_dir, rid):
    from world.region_generation import level_fields
    from world.whatif_wind import preview_step
    from world.region_views import _plan
    plan, _record = _plan(str(world_dir), rid, "standard")
    sf = preview_step(plan["steps"])
    return np.asarray(level_fields(str(world_dir), rid, "standard", ["precip_annual"],
                                   step=sf.step, plan=plan)["precip_annual"], dtype=float)


def _confirm(page):
    page.locator("#text-input-modal").wait_for(state="visible", timeout=120_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled")
    page.locator("#text-input-submit").click()


def _finished(page, world_dir, wanted):
    """The rebuild the fold started has ended with ``wanted`` as the wind
    (written once the rebuild commits) and the region built again on it."""
    import time
    deadline = time.monotonic() + 900

    def status():
        return page.evaluate("""async id => {
          const answer = await fetch(`/api/generate/status?world_id=${encodeURIComponent(id)}`);
          return (await answer.json()).status;
        }""", world_dir.name)

    while time.monotonic() < deadline:
        saved = json.loads((world_dir / "world_config.json").read_text())
        if saved.get("region_wind", []) == wanted and status() in ("completed", "failed", "cancelled"):
            break
        page.wait_for_timeout(2000)
    assert status() == "completed"
    assert json.loads((world_dir / "world_config.json").read_text()).get("region_wind", []) == wanted
    # The build window says the rebuild is done; closing it shows the region again.
    page.wait_for_function("!state.isGenerating", timeout=300_000)
    completed = page.locator('#generation-modal[data-interaction-state="completed"]')
    if completed.is_visible():
        completed.locator("#btn-close-modal").click()
    page.locator("#generation-modal").wait_for(state="hidden", timeout=60_000)


def _open_fold(atlas_page):
    page = atlas_page.page
    if page.locator("#weather-year-panel").is_hidden():
        atlas_page.open_world_tool("#btn-weather-year")
    fold = page.locator("#region-wind")
    expect(fold).to_be_visible(timeout=120_000)
    if not fold.evaluate("node => node.open"):
        fold.locator("summary").click()
    return fold


def _fits(page):
    """Nothing in the fold is cut off or runs past the panel."""
    clipped = page.evaluate("""() => {
      const panel = document.getElementById('weather-year-panel').getBoundingClientRect();
      const out = [];
      for (const node of document.querySelectorAll('#region-wind button, #region-wind label, #region-wind img, #region-wind summary')) {
        if (node.offsetParent === null) continue;
        const box = node.getBoundingClientRect();
        if (box.right > panel.right + 1 || box.left < panel.left - 1) out.push(node.id || node.textContent);
        if (node.scrollWidth > node.clientWidth + 1 && node.tagName === 'BUTTON') out.push(node.id);
      }
      return out;
    }""")
    assert clipped == []


@pytest.mark.viewports('desktop', 'minimum', reason='a real region build and two rebuilds; the fold is checked at the minimum window')
def test_a_what_if_wind_is_previewed_applied_and_undone_on_a_region_world(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page, worlds, before)
    finally:
        atlas_page.leave()
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _journey(atlas_page, worlds, before):
    page = atlas_page.page
    _region_world(atlas_page, BRIEF)
    world_dir = next(path for path in worlds.iterdir() if path.is_dir() and path.name not in before)
    rid = page.evaluate("() => AtlasContinentMaps.instance.current().region")
    config_before = _digest(world_dir / "world_config.json")
    data_before = _digest(world_dir / "world_data.npz")
    rain_before = _rain(world_dir, rid)

    # The fold is on the region world's Weather panel.
    fold = _open_fold(atlas_page)
    page.locator("#region-wind-direction").fill("south-east")
    page.locator("#region-wind-speed").fill("9")
    page.locator("#btn-region-wind-preview").click()
    result = page.locator("#region-wind-result")
    # The result, or a word in the status line that is not "Solving…".
    page.wait_for_function(
        """() => !document.getElementById('region-wind-result').hidden
              || (!document.getElementById('btn-region-wind-preview').disabled
                  && document.getElementById('region-wind-status').textContent.trim() !== '')""",
        timeout=600_000)
    assert page.locator("#region-wind-status").text_content().strip() == ""
    expect(result).to_be_visible()
    expect(result).to_contain_text("What-if preview · not saved")
    expect(page.locator("#region-wind-title")).to_contain_text("SE")
    for name in ("saved", "what-if", "change"):
        assert page.locator(f"#region-wind-{name}").get_attribute("src").startswith("data:image/png;base64,")
        page.wait_for_function(f"document.getElementById('region-wind-{name}').naturalWidth > 0")
    expect(page.locator("#region-wind-facts")).to_contain_text("Rain over the land now")
    expect(page.locator("#region-wind-present")).to_contain_text("The planet’s own winds")
    _fits(page)
    # A preview writes nothing.
    assert _digest(world_dir / "world_config.json") == config_before
    assert _digest(world_dir / "world_data.npz") == data_before
    expect(page.locator("#btn-region-wind-undo")).to_be_disabled()

    # Apply: the world is rebuilt from its climate with the wind over the region.
    page.locator("#btn-region-wind-apply").click()
    _confirm(page)
    _finished(page, world_dir, [135.0, 9.0, *json.loads(
        (world_dir / "world.json").read_text())["region_world"]["centre"],
        *[json.loads((world_dir / "world.json").read_text())["region_world"]["size"][k]
          for k in ("width_km", "height_km")]])
    rain_applied = _rain(world_dir, rid)
    assert rain_applied.shape == rain_before.shape
    assert not np.allclose(rain_applied, rain_before)

    # Undo: the planet's own wind back, and the region's rain with it.
    fold = _open_fold(atlas_page)
    page.wait_for_function("!document.getElementById('btn-region-wind-undo').disabled",
                           timeout=120_000)
    page.locator("#btn-region-wind-undo").click()
    _confirm(page)
    _finished(page, world_dir, [])
    assert "region_wind" not in json.loads((world_dir / "world_config.json").read_text())
    # A climate-only rebuild is not the full build to the byte (true on main
    # for any climate change and its reversal: about 0.1-1.5 per cent of the
    # mean moves), so the undone rain is held to the saved rain's mean, not
    # cell for cell.
    rain_undone = _rain(world_dir, rid)
    assert abs(rain_undone.mean() - rain_before.mean()) <= 0.03 * rain_before.mean()
    assert (np.abs(rain_undone - rain_before).mean()
            < 0.5 * np.abs(rain_applied - rain_before).mean())
    _fits(page)
    assert fold.is_visible()
