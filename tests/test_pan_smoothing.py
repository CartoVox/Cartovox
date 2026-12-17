"""Smoothing while the map moves (FK-10): Auto measures, never guesses alone.

web/pan-smoothing.js decides whether a continent or region map keeps its
best resampling while it pans. The rule is run here under Node with a fake
window: a software renderer, Safe graphics and the Quiet pace draw fast at
once; elsewhere the first moving frames are timed at 'high', kept when they
keep pace, and 'low' is chosen only when it measures quicker. The author's
Always smooth and Fast win over Auto.
"""
import json
from pathlib import Path

from tests.node_helpers import run_node

WEB = Path(__file__).resolve().parents[1] / "web"
MODULE = WEB / "pan-smoothing.js"


def _run(body):
    return run_node(f"""
      const store = new Map();
      globalThis.window = globalThis;
      globalThis.localStorage = {{
        getItem: k => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k)}};
      globalThis.devicePixelRatio = 2;
      let rendererName = 'Apple M3 Pro';
      let choice = 'auto';
      globalThis.atlasAppSettings = {{ get: () => ({{ workspace: {{ panSmoothing: choice }} }}) }};
      globalThis.document = {{
        createElement: () => ({{ getContext: () => rendererName === null ? null : ({{
          getExtension: name => (name === 'WEBGL_debug_renderer_info' ? {{ UNMASKED_RENDERER_WEBGL: 1 }} : null),
          getParameter: () => rendererName, RENDERER: 2 }}) }}),
        getElementById: () => null, addEventListener() {{}} }};
      globalThis.addEventListener = () => {{}};
      globalThis.fetch = () => Promise.resolve({{ ok: true, json: () => ({{ map_pace: globalThis.pace || 'adaptive' }}) }});
      const api = require({json.dumps(str(MODULE))});
      const frames = (quality, n, ms) => {{
        let at = 1000;
        for (let i = 0; i < n; i += 1) {{ api.record({{ quality, cost: 2, at }}); at += ms; }}
      }};
      (async () => {{ {body} }})()
        .then(value => process.stdout.write(JSON.stringify(value)))
        .catch(error => {{ console.error(error); process.exitCode = 1; }});
    """)


def test_the_rule_keeps_high_when_it_keeps_pace_and_low_only_when_quicker():
    out = _run("""
      const ms = v => Array(api.TRIAL_FRAMES).fill(v);
      return {
        early: api.decide(ms(10).slice(1), []),
        quick: api.decide(ms(14), []),
        waiting: api.decide(ms(40), ms(30).slice(1)),
        slower: api.decide(ms(40), ms(20)),
        same: api.decide(ms(40), ms(37)),
      };
    """)
    assert out["early"] is None
    assert out["quick"]["quality"] == "high" and out["quick"]["high_ms"] == 14
    assert out["waiting"] is None
    assert out["slower"] == {"quality": "low", "high_ms": 40, "low_ms": 20}
    # Smoothing is not what is slow: the map stays smooth.
    assert out["same"]["quality"] == "high"


def test_a_software_renderer_safe_graphics_and_quiet_draw_fast_without_measuring():
    out = _run("""
      const seen = {};
      for (const name of ['Google SwiftShader', 'llvmpipe (LLVM 15.0.7, 256 bits)',
                          'ANGLE (Microsoft, Microsoft Basic Render Driver Direct3D11 vs_5_0 ps_5_0)',
                          'ANGLE (Intel, Intel(R) HD Graphics Direct3D9Ex vs_3_0 ps_3_0)']) {
        rendererName = name; api._reset();
        seen[name] = api.state();
      }
      rendererName = 'Apple M3 Pro'; api._reset();
      globalThis.pace = 'quiet';
      api.state();
      await new Promise(r => setTimeout(r, 10));
      seen.quiet = api.state();
      globalThis.pace = 'adaptive'; api._reset();
      seen.hardware = api.state();
      return seen;
    """)
    for name, value in out.items():
        if name == "quiet":
            assert value == {"quality": "low", "source": "auto", "reason": "quiet"}
        elif name == "hardware":
            assert value == {"quality": "high", "source": "auto", "reason": "measuring"}
        else:
            assert value == {"quality": "low", "source": "auto", "reason": "software"}, name


def test_auto_measures_once_per_renderer_and_remembers():
    out = _run("""
      api._reset();
      const steps = [api.state()];
      frames('high', api.TRIAL_FRAMES, 12);   // keeps pace at 'high'
      steps.push(api.state());
      api._reset();                            // a new page: remembered
      steps.push(api.state());
      rendererName = 'NVIDIA GeForce RTX 4070'; api._reset();
      steps.push(api.state());                 // another GPU measures again
      frames('high', api.TRIAL_FRAMES, 45);    // too slow at 'high' ...
      steps.push(api.state());
      frames('low', api.TRIAL_FRAMES, 16);     // ... and 'low' is quicker
      steps.push(api.state());
      api.forget();
      steps.push(api.state());
      return steps;
    """)
    assert out[0] == {"quality": "high", "source": "auto", "reason": "measuring"}
    assert out[1]["quality"] == "high" and out[1]["reason"] == "measured" and out[1]["high_ms"] == 12
    assert out[2]["quality"] == "high" and out[2]["reason"] == "measured"
    assert out[3] == {"quality": "high", "source": "auto", "reason": "measuring"}
    assert out[4] == {"quality": "low", "source": "auto", "reason": "measuring"}
    assert out[5] == {"quality": "low", "source": "auto", "reason": "measured", "high_ms": 45, "low_ms": 16}
    assert out[6]["reason"] == "measuring"


def test_frames_of_another_quality_or_a_separate_move_do_not_count_as_slow():
    out = _run("""
      api._reset();
      // A pause of seconds between moves is not a slow frame: each frame's
      // own drawing (2 ms) is what counts.
      let at = 0;
      for (let i = 0; i < api.TRIAL_FRAMES; i += 1) { api.record({ quality: 'high', cost: 2, at }); at += 5000; }
      const apart = api.state();
      api.forget();
      // Frames drawn at 'low' while 'high' is being measured are ignored.
      frames('low', 100, 80);
      return { apart, ignored: api.state() };
    """)
    assert out["apart"]["quality"] == "high" and out["apart"]["high_ms"] == 2
    assert out["ignored"] == {"quality": "high", "source": "auto", "reason": "measuring"}


def test_the_authors_choice_wins_over_auto():
    out = _run("""
      rendererName = 'Google SwiftShader'; api._reset();
      choice = 'smooth';
      const smooth = api.state();
      rendererName = 'Apple M3 Pro'; api._reset();
      choice = 'fast';
      const fast = api.state();
      // A chosen quality is never measured or remembered.
      frames('low', api.TRIAL_FRAMES, 10);
      choice = 'auto';
      return { smooth, fast, after: api.state(), describe: api.describe(smooth) };
    """)
    assert out["smooth"] == {"quality": "high", "source": "smooth"}
    assert out["fast"] == {"quality": "low", "source": "fast"}
    assert out["after"]["reason"] == "measuring"
    assert "smooth" in out["describe"]


def test_the_setting_is_registered_and_reset_with_performance():
    settings = (WEB / "app-settings.js").read_text(encoding="utf-8")
    assert "panSmoothing: 'auto'" in settings
    assert "'workspace.panSmoothing': Object.freeze(['auto', 'smooth', 'fast'])" in settings
    assert "'frameRate', 'panSmoothing']" in settings
    html = (WEB / "app-settings.html").read_text(encoding="utf-8")
    for value in ("auto", "smooth", "fast"):
        assert f'name="pan-smoothing" value="{value}"' in html
    maps = (WEB / "continent-maps.js").read_text(encoding="utf-8")
    assert "AtlasPanSmoothing?.movingQuality" in maps and "AtlasPanSmoothing?.record" in maps
    # It loads with the World workspace (only a continent or region map
    # pans with it), so the Library's first paint does not carry it.
    assert ('<script src="pan-smoothing.js" defer type="application/x-cartovox-workspace" '
            'data-workspace-asset="world"></script>') in (WEB / "index.html").read_text(encoding="utf-8")
