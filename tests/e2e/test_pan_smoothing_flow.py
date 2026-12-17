"""Smoothing while the map moves (FK-10).

On a Sketch world's smallest continent, a pan drawn by the frame:

* Always smooth draws every moving frame at 'high', Fast at 'low';
* Auto on this browser's own renderer either draws fast at once (a software
  renderer: headless Chromium's SwiftShader) or measures, and Settings ›
  Performance says which and why;
* Auto on a graphics processor (its name stood in for by the test) measures
  the first moving frames at 'high'; when they keep pace the next pan stays
  at 'high' while it moves, and the frame times it measured are the ones
  Settings shows;
* Auto's pan is no slower than Fast's (frame time p50/p95, printed), and the
  saved world is untouched. The fieldset fits at 960x640.
"""
import hashlib

import pytest
from playwright.sync_api import expect

from tests.e2e.test_continent_map_flow import WORLD_NAME, _build_world, _nothing_clipped

pytestmark = pytest.mark.e2e

SETTLED = """() => {
  const stage = document.getElementById('continent-stage');
  return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false'
    && !stage.hasAttribute('data-flying');
}"""

# A pan of `steps` frames dragged across the map, one pointer move a frame:
# the frame times and every smoothing the moving frames were drawn with.
PAN = """async ([steps, reach]) => {
  const canvas = document.getElementById('continent-canvas');
  const stage = document.getElementById('continent-stage');
  // Synthetic pointers have no capture to set.
  canvas.setPointerCapture = () => {};
  canvas.releasePointerCapture = () => {};
  const box = canvas.getBoundingClientRect();
  let x = box.left + box.width / 2, y = box.top + box.height / 2;
  const at = type => ({ bubbles: true, clientX: x, clientY: y, button: 0,
    buttons: type === 'pointerup' ? 0 : 1, pointerId: 1, pointerType: 'mouse', isPrimary: true });
  const seen = [];
  canvas.dispatchEvent(new PointerEvent('pointerdown', at('pointerdown')));
  const frames = [];
  let prev = await new Promise(requestAnimationFrame);
  for (let i = 0; i < steps; i += 1) {
    x += reach * Math.cos(i / 9);
    y += reach * 0.4 * Math.sin(i / 7);
    canvas.dispatchEvent(new PointerEvent('pointermove', at('pointermove')));
    const t = await new Promise(requestAnimationFrame);
    frames.push(t - prev);
    prev = t;
    seen.push(stage.dataset.smoothing);
  }
  canvas.dispatchEvent(new PointerEvent('pointerup', at('pointerup')));
  frames.sort((a, b) => a - b);
  return { p50: frames[Math.floor(frames.length / 2)], p95: frames[Math.floor(frames.length * 0.95)],
           seen: [...new Set(seen)] };
}"""

FAKE_GPU = """(() => {
  for (const C of [globalThis.WebGLRenderingContext, globalThis.WebGL2RenderingContext]) {
    if (!C) continue;
    const get = C.prototype.getParameter;
    C.prototype.getParameter = function (p) { return p === 37446 || p === 7937 ? 'Test GPU (FK-10)' : get.call(this, p); };
  }
})();"""


def _open(atlas_page, number):
    page = atlas_page.page
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    page.wait_for_function(SETTLED, timeout=180_000)


def _choose(page, value):
    page.evaluate("v => atlasAppSettings.set({workspace: {panSmoothing: v}})", value)


def _pan(page, steps=48):
    page.wait_for_function(SETTLED, timeout=120_000)
    out = page.evaluate(PAN, [steps, 6])
    page.wait_for_function("() => document.getElementById('continent-stage').dataset.smoothing === 'rest'",
                           timeout=30_000)
    return out


@pytest.mark.viewports('desktop', 'minimum', reason='the Settings fieldset must fit at 960x640')
def test_the_map_stays_smooth_while_it_moves_where_this_computer_can_afford_it(atlas_page):
    from world import continent_generation as gen
    from world import continents as cn
    page = atlas_page.page
    world_dir = _build_world()
    rows = cn.analyse(str(world_dir))["continents"]
    number = min(rows, key=lambda c: c["frames"]["standard"].frame.w
                 * c["frames"]["standard"].frame.h)["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number, workers=1)
    archive = world_dir / "world_data.npz"
    before = hashlib.sha256(archive.read_bytes()).hexdigest()

    atlas_page.reload()
    _open(atlas_page, number)
    # Closer in, so a pan crosses tiles.
    info = page.evaluate("""n => fetch(`/api/worlds/${state.activeWorldId}/continent-map?number=${n}`)
      .then(r => r.json())""", number)
    page.evaluate("s => AtlasContinentMaps.instance.flyTo(0.5, 0.5, s, 1)", info["base_pixels_per_cell"] * 2)
    page.wait_for_function(SETTLED, timeout=180_000)

    # The author's choices hold whatever the computer.
    _choose(page, "smooth")
    smooth = _pan(page)
    assert smooth["seen"] == ["high"], smooth
    _choose(page, "fast")
    fast = _pan(page)
    assert fast["seen"] == ["low"], fast

    # Auto on this browser's own renderer: fast at once on a software one,
    # measured on a GPU; either way Settings says which.
    _choose(page, "auto")
    own = page.evaluate("AtlasPanSmoothing.state()")
    auto = _pan(page)
    if own.get("reason") == "software":
        assert auto["seen"] == ["low"], (own, auto)
    else:
        assert auto["seen"][0] == "high", (own, auto)
    print(f"FK-10 pan frame p50/p95 ms on {page.evaluate('AtlasPanSmoothing.renderer()')!r}: "
          f"smooth {smooth['p50']:.1f}/{smooth['p95']:.1f}, fast {fast['p50']:.1f}/{fast['p95']:.1f}, "
          f"auto {auto['p50']:.1f}/{auto['p95']:.1f} ({own})")
    # No regression: Auto's pan is never meaningfully slower than Fast's.
    assert auto["p95"] <= fast["p95"] * 1.25 + 8, (auto, fast)

    page.evaluate("window.atlasAppSettingsSurface.open('performance')")
    box = page.locator("#settings-pan-smoothing")
    box.scroll_into_view_if_needed()
    expect(box.locator('input[value="auto"]')).to_be_checked()
    note = page.locator("#settings-pan-smoothing-status")
    expect(note).not_to_be_empty()
    _nothing_clipped(page, "#settings-pan-smoothing")
    assert page.evaluate("""() => { const b = document.getElementById('settings-pan-smoothing').getBoundingClientRect();
      return b.width > 0 && b.left >= 0 && b.right <= innerWidth; }""")
    # The radios are the setting.
    box.locator('input[value="fast"]').check()
    assert page.evaluate("atlasAppSettings.get().workspace.panSmoothing") == "fast"
    expect(note).to_have_attribute("data-reason", "fast")
    box.locator('input[value="auto"]').check()
    page.evaluate("window.atlasAppSettingsSurface.close()")

    # Auto on a graphics processor: the first moving frames are measured at
    # 'high'; when they keep pace, the next pan stays smooth while it moves.
    page.context.add_init_script(FAKE_GPU)
    atlas_page.reload()
    _open(atlas_page, number)
    assert page.evaluate("AtlasPanSmoothing.renderer()") == "Test GPU (FK-10)"
    # Opening the map flies to it: those are moving frames too, and may
    # already have been measured. Measure again (Settings' button) and pan.
    assert page.evaluate("AtlasPanSmoothing.state().reason") in ("measuring", "measured")
    page.evaluate("AtlasPanSmoothing.forget()")
    assert page.evaluate("AtlasPanSmoothing.state()") == {"quality": "high", "source": "auto", "reason": "measuring"}
    trial = _pan(page, steps=page.evaluate("AtlasPanSmoothing.TRIAL_FRAMES") * 3)
    assert trial["seen"][0] == "high", trial
    decided = page.evaluate("AtlasPanSmoothing.state()")
    assert decided["reason"] == "measured", decided
    page.evaluate("window.atlasAppSettingsSurface.open('performance')")
    expect(note).to_have_attribute("data-quality", decided["quality"])
    expect(note).to_contain_text(f"{round(decided['high_ms'])} ms")
    # Closed as its close button does (Esc would also leave the map).
    page.evaluate("window.atlasAppSettingsSurface.close()")
    again = _pan(page)
    if decided["high_ms"] <= page.evaluate("AtlasPanSmoothing.BUDGET_MS"):
        assert decided["quality"] == "high" and again["seen"] == ["high"], (decided, again)
    else:
        assert again["seen"] == [decided["quality"]], (decided, again)
    print(f"FK-10 Auto on a GPU decided {decided}; next pan {again}")
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before
