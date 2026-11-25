"""The world chip follows the open world as it changes (web/atlas-command.js
watchChipFields), not at its 1.2 s poll: audit 2026-11-25 saw it say "No
world open" for a second at launch, then again for 1-2 s beside a map
already drawn. The poll is never run here; every change is seen at once."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

HARNESS = r"""
class El {
  constructor(tag) {
    this.tagName = tag; this.children = []; this.dataset = {}; this.attributes = {};
    this.style = { setProperty() {}, removeProperty() {} };
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
    this.hidden = false; this.textContent = ''; this.className = '';
  }
  append(...c) { this.children.push(...c); }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  insertBefore(c) { this.children.unshift(c); c.parentNode = this; return c; }
  prepend(c) { this.children.unshift(c); }
  setAttribute(k, v) { this.attributes[k] = v; }
  getAttribute(k) { return this.attributes[k]; }
  removeAttribute() {}
  addEventListener() {}
  querySelector(sel) {
    const name = sel.replace(/^\./, '');
    for (const child of this.children) {
      if (String(child.className).split(' ').includes(name)) return child;
      const deep = child.querySelector?.(sel);
      if (deep) return deep;
    }
    return null;
  }
  querySelectorAll() { return []; }
  contains() { return false; }
  closest() { return null; }
}
const slot = new El('div');
const doc = {
  querySelector: sel => (sel === '.context-nav-slot' ? slot : null),
  querySelectorAll: () => [], getElementById: () => null, createElement: tag => new El(tag),
  addEventListener() {}, removeEventListener() {}, readyState: 'complete',
};
const store = { 'fantasymap.activeWorldId': MODE === 'remembered' ? 'w1' : null };
const win = { localStorage: { getItem: k => store[k] ?? null }, setInterval: () => 1, clearInterval() {},
  addEventListener() {}, requestAnimationFrame() {}, innerWidth: 1280 };
globalThis.state = { activeWorldId: null, openingWorldId: null, savedWorlds: [] };
const command = require(MODULE);
const api = command.create(doc, win);
api.init();
const name = () => slot.querySelector('.world-chip-name').textContent;
const seen = { first: name() };
state.savedWorlds = [{ id: 'w1', name: 'Hanahara' }];
Promise.resolve().then(() => {
  seen.listed = name();
  state.quietWorldId = 'w1';
  state.activeWorldId = 'w1';
  return Promise.resolve();
}).then(() => {
  seen.quiet = name();
  state.quietWorldId = null;
  return Promise.resolve();
}).then(() => {
  seen.chosen = name();
  state.activeWorldId = null;
  state.openingWorldId = 'w1';
  return Promise.resolve();
}).then(() => {
  seen.opening = name();
  process.stdout.write(JSON.stringify(seen));
});
"""


def _run(mode):
    script = (f"const MODE = {json.dumps(mode)};\n"
              f"const MODULE = {json.dumps(str(ROOT / 'web' / 'atlas-command.js'))};\n" + HARNESS)
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_the_chip_is_named_as_the_state_changes_without_waiting_for_its_poll():
    seen = _run("none")
    # A first launch with no world: nothing to choose yet.
    assert seen["first"] == "No world open"
    # The Library's list arrives: there is a world to choose, at once.
    assert seen["listed"] == "Choose a world"
    # The quiet reopen names nothing until the author chooses the world.
    assert seen["quiet"] == "Choose a world"
    assert seen["chosen"] == "Hanahara" and seen["opening"] == "Hanahara"


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_the_first_paint_already_asks_for_a_choice_when_a_world_was_opened_before():
    assert _run("remembered")["first"] == "Choose a world"
