"""World map panels move by their headers and fold to them (web/map-panel-move.js).

A tester: "when you have an HD region up the ui element blocks the
information box. the ability to resize and/or move either of these ui
elements would resolve the issue." The browser half (the two never cover
each other, a real drag) is tests/e2e/test_map_tool_audit_flow.py; this is
the arithmetic and the remembered state, on a small stand-in DOM.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "map-panel-move.js"
NODE = shutil.which("node")

# Just enough DOM for one panel with a header and a close button, inside a
# 1000x600 map at (100, 50). A panel's box is its home plus its translate.
FAKE_DOM = r"""
const move = require(%(module)s);
function el(tag, box) {
  const node = {
    tagName: tag.toUpperCase(), children: [], attrs: {}, style: {}, listeners: {}, parentElement: null,
    className: '', box, scrollTop: 5,
    classList: {
      set: new Set(),
      add(name) { this.set.add(name); }, remove(name) { this.set.delete(name); },
      contains(name) { return this.set.has(name); },
      toggle(name, on) { if (on === undefined) on = !this.set.has(name); on ? this.set.add(name) : this.set.delete(name); return on; },
    },
    setAttribute(name, value) { this.attrs[name] = String(value); },
    getAttribute(name) { return this.attrs[name] ?? null; },
    hasAttribute(name) { return name in this.attrs; },
    appendChild(child) { child.parentElement = this; this.children.push(child); return child; },
    append(...kids) { kids.forEach(kid => this.appendChild(kid)); },
    before(...kids) {
      const list = this.parentElement.children, at = list.indexOf(this);
      kids.forEach(kid => { kid.parentElement = this.parentElement; });
      list.splice(at, 0, ...kids);
    },
    querySelector(selector) {
      const wanted = selector === '[data-panel-close]' ? n => 'data-panel-close' in n.attrs : () => false;
      const walk = n => { for (const kid of n.children) { if (wanted(kid)) return kid; const hit = walk(kid); if (hit) return hit; } return null; };
      return walk(this);
    },
    closest(selector) {
      for (let n = this; n; n = n.parentElement) if (n.tagName === 'BUTTON' && selector.includes('button')) return n;
      return null;
    },
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
    removeEventListener() {},
    dispatch(type, event) {
      event.target ||= this; event.currentTarget = this;
      event.preventDefault ||= () => {}; event.stopPropagation ||= () => {};
      (this.listeners[type] || []).forEach(fn => fn(event));
    },
    setPointerCapture() {}, releasePointerCapture() {},
    getClientRects() { return this.box ? [1] : []; },
    getBoundingClientRect() {
      const b = this.box || { left: 0, top: 0, width: 0, height: 0 };
      const [x, y] = (this.style.translate || '0px 0px').split(' ').map(parseFloat);
      return { left: b.left + (x || 0), top: b.top + (y || 0), right: b.left + b.width + (x || 0),
               bottom: b.top + b.height + (y || 0), width: b.width, height: b.height };
    },
  };
  return node;
}
const store = {};
const storage = {
  getItem: key => (key in store ? store[key] : null),
  setItem: (key, value) => { store[key] = String(value); },
  removeItem: key => { delete store[key]; },
};
const host = el('div', { left: 100, top: 50, width: 1000, height: 600 });
const doc = {
  createElement: tag => el(tag),
  createElementNS: (_ns, tag) => el(tag),
  getElementById: id => (id === 'map-viewport' ? host : null),
};
const win = { localStorage: storage, matchMedia: () => ({ matches: true }), addEventListener() {}, setTimeout: fn => fn() };
function panel(box) {
  const node = el('aside', box);
  const head = el('div');
  const close = el('button');
  close.setAttribute('data-panel-close', '');
  head.appendChild(close);
  node.appendChild(head);
  return { node, head, close };
}
"""


def _run(script):
    source = FAKE_DOM % {"module": json.dumps(MODULE.as_posix())} + script
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_panel_is_kept_inside_the_map_and_a_long_one_keeps_its_top_in_view():
    result = _run("""
      const bounds = { left: 108, top: 58, right: 1092, bottom: 642 };
      const short = { left: 120, top: 100, right: 520, bottom: 300 };
      const tall = { left: 120, top: 100, right: 520, bottom: 900 };
      process.stdout.write(JSON.stringify({
        inside: move.clampOffset({ x: 50, y: 40 }, short, bounds),
        far: move.clampOffset({ x: 5000, y: 5000 }, short, bounds),
        back: move.clampOffset({ x: -5000, y: -5000 }, short, bounds),
        tall: move.clampOffset({ x: 0, y: 300 }, tall, bounds),
        junk: move.clampOffset({ x: 'a', y: null }, short, bounds),
      }));
    """)
    assert result["inside"] == {"x": 50, "y": 40}
    # Right and bottom edges stop 8px inside the map: 1092 - 520, 642 - 300.
    assert result["far"] == {"x": 572, "y": 342}
    assert result["back"] == {"x": -12, "y": -42}
    # Taller than the map: its top edge stays where it can be read and grabbed.
    assert result["tall"] == {"x": 0, "y": -42}
    assert result["junk"] == {"x": 0, "y": 0}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_only_well_formed_places_are_read_and_an_empty_record_is_removed():
    result = _run("""
      storage.setItem(move.STORE, JSON.stringify({
        'cell-inspector': { x: 40.4, y: -12, folded: true },
        'map-hd-card': { x: 'left', y: 3 },
        'nations-panel': { folded: 'yes' },
        'region-explorer': [1, 2],
      }));
      const read = move.readPlaces(storage);
      storage.setItem(move.STORE, '{not json');
      const broken = move.readPlaces(storage);
      move.writePlaces(storage, { a: {}, b: { x: 0, y: 0 } });
      process.stdout.write(JSON.stringify({ read, broken, left: storage.getItem(move.STORE) }));
    """)
    assert result["read"] == {"cell-inspector": {"x": 40, "y": -12, "folded": True}}
    assert result["broken"] == {}
    assert result["left"] is None


@pytest.mark.skipif(not NODE, reason="node is required")
def test_drag_keys_fold_and_home_move_one_panel_and_are_remembered():
    result = _run("""
      const { node, head, close } = panel({ left: 108, top: 100, width: 360, height: 500 });
      node.id = 'cell-inspector';
      host.appendChild(node);
      const api = move.create(doc, win);
      const entry = api.attach(node, { head });
      const order = head.children.map(kid => kid === close ? 'close' : kid.className.split(' ').pop());
      const grip = entry.grip, fold = entry.fold;
      // A drag on the header: 3px is still a click, 200px across is a move.
      head.dispatch('pointerdown', { button: 0, clientX: 200, clientY: 120, pointerId: 1, target: head });
      head.dispatch('pointermove', { clientX: 202, clientY: 121 });
      const stillHome = node.style.translate || '';
      head.dispatch('pointermove', { clientX: 400, clientY: 160 });
      head.dispatch('pointerup', { clientX: 400, clientY: 160 });
      const dragged = node.style.translate;
      const savedAfterDrag = JSON.parse(storage.getItem(move.STORE));
      // A press on the close button is the button's, not a drag.
      head.dispatch('pointerdown', { button: 0, clientX: 0, clientY: 0, pointerId: 2, target: close });
      head.dispatch('pointermove', { clientX: 300, clientY: 300 });
      head.dispatch('pointerup', { clientX: 300, clientY: 300 });
      const afterClose = node.style.translate;
      // Keys on the grip: Shift+Right is 64px; Escape is left alone.
      let escaped = false;
      grip.dispatch('keydown', { key: 'ArrowRight', shiftKey: true });
      const keyed = node.style.translate;
      grip.dispatch('keydown', { key: 'Escape', preventDefault() { escaped = true; } });
      fold.dispatch('click', {});
      const folded = { cls: node.classList.contains('is-panel-folded'), label: fold.getAttribute('aria-label'),
                       expanded: fold.getAttribute('aria-expanded'), scrollTop: node.scrollTop };
      const savedFolded = JSON.parse(storage.getItem(move.STORE));
      grip.dispatch('keydown', { key: 'Home' });
      const home = { translate: node.style.translate, moved: node.classList.contains('is-panel-moved') };
      fold.dispatch('click', {});
      const left = storage.getItem(move.STORE);
      // A second page reads the remembered place back.
      storage.setItem(move.STORE, JSON.stringify({ 'cell-inspector': { x: 30, y: 0, folded: true } }));
      const again = panel({ left: 108, top: 100, width: 360, height: 500 });
      again.node.id = 'cell-inspector';
      move.create(doc, win).attach(again.node, { head: again.head });
      process.stdout.write(JSON.stringify({
        order, stillHome, dragged, savedAfterDrag, afterClose, keyed, escaped, folded, savedFolded, home, left,
        restored: { translate: again.node.style.translate, folded: again.node.classList.contains('is-panel-folded') },
        gripLabel: grip.getAttribute('aria-label'), keys: grip.getAttribute('aria-keyshortcuts'),
      }));
    """)
    # The fold and grip stand just before the close, which stays last.
    assert result["order"] == ["map-panel-fold", "map-panel-grip", "close"]
    assert result["stillHome"] == ""
    assert result["dragged"] == "200px 40px"
    assert result["savedAfterDrag"] == {"cell-inspector": {"x": 200, "y": 40}}
    assert result["afterClose"] == "200px 40px"
    assert result["keyed"] == "264px 40px"
    assert result["escaped"] is False
    assert result["folded"] == {"cls": True, "label": "Unfold this panel", "expanded": "false", "scrollTop": 0}
    assert result["savedFolded"] == {"cell-inspector": {"x": 264, "y": 40, "folded": True}}
    assert result["home"] == {"translate": "", "moved": False}
    assert result["left"] is None
    assert result["restored"] == {"translate": "30px 0px", "folded": True}
    assert result["gripLabel"] == "Move this panel"
    assert result["keys"] == "ArrowLeft ArrowRight ArrowUp ArrowDown Home"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_below_the_drawer_width_nothing_moves_but_the_fold_still_works():
    result = _run("""
      win.matchMedia = () => ({ matches: false });
      const { node, head } = panel({ left: 108, top: 100, width: 360, height: 500 });
      node.id = 'cell-inspector';
      const entry = move.create(doc, win).attach(node, { head });
      head.dispatch('pointerdown', { button: 0, clientX: 200, clientY: 120, pointerId: 1, target: head });
      head.dispatch('pointermove', { clientX: 400, clientY: 160 });
      head.dispatch('pointerup', { clientX: 400, clientY: 160 });
      entry.grip.dispatch('keydown', { key: 'ArrowRight' });
      entry.fold.dispatch('click', {});
      process.stdout.write(JSON.stringify({ translate: node.style.translate || '',
        folded: node.classList.contains('is-panel-folded') }));
    """)
    assert result == {"translate": "", "folded": True}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_panels_keep_clear_of_the_docked_sculpt_column_and_return_when_it_goes():
    result = _run("""
      // Sculpt docked at the stage's left; a moved HD card, and a pinned
      // companion that stands to the column's left.
      const column = el('details', { left: 108, top: 100, width: 620, height: 500 });
      column.id = 'editor-toolbar'; column.open = false;
      doc.getElementById = id => ({ 'map-viewport': host, 'editor-toolbar': column }[id] || null);
      storage.setItem(move.STORE, JSON.stringify({ 'map-hd-card': { x: -600, y: 0 } }));
      const card = panel({ left: 812, top: 60, width: 280, height: 200 });
      card.node.id = 'map-hd-card';
      const companion = panel({ left: 108, top: 100, width: 300, height: 400 });
      companion.node.id = 'world-context-panel';
      const api = move.create(doc, win);
      api.attach(card.node, { head: card.head });
      api.attach(companion.node, { head: companion.head });
      const closed = card.node.style.translate;
      column.open = true;
      api.sync();
      const open = card.node.style.translate;
      // The companion is pinned in the first slot; the column stands after it.
      column.box = { left: 416, top: 100, width: 300, height: 500 };
      api.sync();
      const pinned = { card: card.node.style.translate, companion: companion.node.style.translate || '' };
      // Where the card cannot fit beside the column it stays in the map.
      column.box = { left: 108, top: 100, width: 800, height: 500 };
      api.sync();
      const tooWide = card.node.style.translate;
      column.box = { left: 108, top: 100, width: 56, height: 500 };
      api.sync();
      const rail = card.node.style.translate;
      column.box = { left: 108, top: 100, width: 620, height: 500 };
      api.sync();
      column.open = false;
      api.sync();
      process.stdout.write(JSON.stringify({ closed, open, pinned, tooWide, rail, back: card.node.style.translate,
        saved: JSON.parse(storage.getItem(move.STORE)) }));
    """)
    # Closed, the card stands where the author left it: 812 - 600 = 212.
    assert result["closed"] == "-600px 0px"
    # Open, it stops 8px right of the column: 108 + 620 + 8 = 736.
    assert result["open"] == "-76px 0px"
    # Beside a column in the second slot (to 716) it stops at 724; the
    # companion to the column's left stays at home.
    assert result["pinned"] == {"card": "-88px 0px", "companion": ""}
    assert result["tooWide"] == "-600px 0px"
    # Folded to its rail the column leaves the card's own place free.
    assert result["rail"] == "-600px 0px"
    # Closed again, it is back where it was left, and nothing was rewritten.
    assert result["back"] == "-600px 0px"
    assert result["saved"] == {"map-hd-card": {"x": -600, "y": 0}}
