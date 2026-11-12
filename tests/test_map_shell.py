"""One map shell (docs/design/one-map-shell.md): the World map's controls act
on the map that is showing. A closer map attaches an engine; a click on a
routed control calls its verb and reaches no World handler; with no engine,
or one that lacks the verb, the World map's own handler runs. Toggles say
the open map's state and give the World map's back when it lets go. The
browser half is held in node.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

SCRIPT = textwrap.dedent("""
  const shell = require(%(path)s);
  // A document of a few controls, each with a World handler of its own.
  const listeners = [];
  const controls = {};
  const worldClicks = [];
  function control(id) {
    const node = {
      id, attributes: { 'aria-pressed': 'false' },
      getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; },
      setAttribute(name, value) { this.attributes[name] = String(value); },
      removeAttribute(name) { delete this.attributes[name]; },
      closest(selector) { return selector === `#${id}` ? node : null; },
      click() { dispatch(node); },
    };
    controls[id] = node;
    return node;
  }
  function dispatch(target) {
    let stopped = false;
    const event = { target, preventDefault() {}, stopImmediatePropagation() { stopped = true; } };
    for (const listener of listeners) listener(event);
    if (!stopped) worldClicks.push(target.id);
  }
  const doc = {
    addEventListener(type, listener) { if (type === 'click') listeners.push(listener); },
    getElementById: id => controls[id] || null,
  };
  ['btn-map-split', 'btn-zoom-in', 'btn-place-finder', 'btn-map-timeline'].forEach(control);
  const instance = shell.create(doc, {});
  const verbs = [];
  let open = true;
  const engine = {
    isOpen: () => open,
    compare: () => verbs.push('compare'),
    zoomIn: () => verbs.push('zoomIn'),
    offers: id => id === 'relief',
  };
  const out = {};
  // No engine: the World map's handlers.
  controls['btn-zoom-in'].click();
  out.before = { verbs: verbs.slice(), world: worldClicks.slice(), offers: instance.offers('biomes') };
  instance.attach(engine);
  controls['btn-zoom-in'].click();
  controls['btn-map-split'].click();
  // Not routed: the World map's own.
  controls['btn-map-timeline'].click();
  // Routed but not a verb of this engine: the World map's own.
  controls['btn-place-finder'].click();
  instance.press('btn-map-split', true);
  out.open = { verbs: verbs.slice(), world: worldClicks.slice(),
    offers: [instance.offers('relief'), instance.offers('biomes')],
    pressed: controls['btn-map-split'].getAttribute('aria-pressed') };
  // A routed control's World handler, asked for while the map is open.
  instance.worldClick('btn-zoom-in');
  out.passed = worldClicks.slice(-1);
  open = false;
  controls['btn-map-split'].click();
  out.closed = { verbs: verbs.slice(), world: worldClicks.slice(), offers: instance.offers('biomes') };
  instance.release();
  out.released = controls['btn-map-split'].getAttribute('aria-pressed');
  console.log(JSON.stringify(out));
""")


@pytest.mark.skipif(NODE is None, reason="node is needed for the browser half")
def test_the_shell_routes_its_controls_to_the_open_map_and_gives_the_world_its_own_back():
    script = SCRIPT % {"path": json.dumps(str(ROOT / "web" / "map-shell.js"))}
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(result.stdout)
    assert out["before"] == {"verbs": [], "world": ["btn-zoom-in"], "offers": True}
    assert out["open"]["verbs"] == ["zoomIn", "compare"]
    assert out["open"]["world"] == ["btn-zoom-in", "btn-map-timeline", "btn-place-finder"]
    assert out["open"]["offers"] == [True, False]
    assert out["open"]["pressed"] == "true"
    assert out["passed"] == ["btn-zoom-in"]
    # A map that is no longer open routes nothing.
    assert out["closed"]["verbs"] == ["zoomIn", "compare"]
    assert out["closed"]["world"][-1] == "btn-map-split"
    assert out["closed"]["offers"] is True
    assert out["released"] == "false"
