"""The flat world's card on the World map (web/flat-world-map.js) closes as
the Planet card it stands in for does, and the View bar brings it back."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
NODE = shutil.which("node")


def test_the_card_has_a_close_button_and_a_view_bar_toggle():
    head = INDEX[INDEX.index('id="flat-world-card"'):INDEX.index('id="flat-world-card-facts"')]
    assert 'id="btn-close-flat-world"' in head
    assert 'data-panel-close aria-label="Close flat world"' in head
    assert 'id="btn-toggle-flat-world"' in INDEX


@pytest.mark.skipif(not NODE, reason="node is required")
def test_closing_the_card_puts_it_away_until_the_toggle_brings_it_back():
    module = json.dumps((ROOT / "web" / "flat-world-map.js").as_posix())
    script = f"""
      const element = id => ({{ id, hidden: false, attrs: {{}}, listeners: {{}}, dataset: {{}},
        classList: {{ toggle() {{}} }},
        setAttribute(name, value) {{ this.attrs[name] = String(value); }},
        removeAttribute(name) {{ delete this.attrs[name]; }},
        getAttribute(name) {{ return this.attrs[name]; }},
        addEventListener(type, handler) {{ this.listeners[type] = handler; }},
        replaceChildren() {{}}, append() {{}}, focus() {{}}, getBoundingClientRect: () => ({{width: 0}}) }});
      const nodes = {{}};
      const doc = {{ getElementById: id => (nodes[id] = nodes[id] || element(id)),
        createElement: tag => element(tag), body: {{ classList: {{ toggle() {{}} }} }} }};
      const store = {{}};
      const win = {{ localStorage: {{ getItem: key => (key in store ? store[key] : null),
                                     setItem: (key, value) => {{ store[key] = String(value); }} }},
        addEventListener() {{}} }};
      const api = require({module});
      const map = api.create(doc, win);
      map.init();
      const record = {{ id: 'w', flat_world: {{ sheet_km: [4000, 2000], edge: 'sea', grid: {{}} }} }};
      map.worldOpened(record);
      const out = {{ opened: nodes['flat-world-card'].hidden, toggle: nodes['btn-toggle-flat-world'].hidden }};
      nodes['btn-close-flat-world'].listeners.click();
      out.closed = nodes['flat-world-card'].hidden;
      out.submission = map.comparisonSubmission();
      out.pressed = nodes['btn-toggle-flat-world'].attrs['aria-pressed'];
      out.stored = store['cartovox.worldPlanetVisible'];
      map.worldOpened(record);
      out.reopenedStaysAway = nodes['flat-world-card'].hidden;
      nodes['btn-toggle-flat-world'].listeners.click();
      out.back = nodes['flat-world-card'].hidden;
      map.worldOpened({{ id: 'globe' }});
      out.globeToggle = nodes['btn-toggle-flat-world'].hidden;
      out.globeSubmission = map.comparisonSubmission();
      process.stdout.write(JSON.stringify(out));
    """
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "opened": False, "toggle": False, "closed": True, "pressed": "false", "stored": "false",
        "reopenedStaysAway": True, "back": False, "globeToggle": True, "globeSubmission": None,
        "submission": {"active_revision":"legacy","override_strategy":"replace",
                       "overrides":{"flat_sculpt":[]},"world_id":"w"}}


def test_a_flat_worlds_atlas_form_offers_no_stretched_twin():
    """The flat world's world sheet is the sheet (world/flat_atlas.py forces
    the projected format), so the Atlas form hides the stretched rectangle
    and both-formats choices while a flat world is open."""
    source = (ROOT / "web" / "atlas-browser.js").read_text(encoding="utf-8")
    sync = source[source.index("function syncFlatWorldFormats()"):source.index("function rectangleHint(")]
    assert "flat-world-open" in sync and "disc-world-open" in sync and "option.hidden = sheet" in sync
    assert "format.value = 'projected'" in sync
    assert "syncFlatWorldFormats();" in source[source.index("Helpers.notOnFlatWorld?.(data)"):]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_on_a_phone_the_card_starts_put_away_until_shown():
    """At 390 px the card covered the map, so a tap met the card and the place
    inspector never opened: on the compact layout it starts put away, and an
    author's own choice (either way) still holds."""
    module = json.dumps((ROOT / "web" / "flat-world-map.js").as_posix())
    script = f"""
      const element = id => ({{ id, hidden: false, attrs: {{}}, listeners: {{}}, dataset: {{}},
        classList: {{ toggle() {{}} }},
        setAttribute(name, value) {{ this.attrs[name] = String(value); }},
        removeAttribute(name) {{ delete this.attrs[name]; }},
        getAttribute(name) {{ return this.attrs[name]; }},
        addEventListener(type, handler) {{ this.listeners[type] = handler; }},
        replaceChildren() {{}}, append() {{}}, focus() {{}}, getBoundingClientRect: () => ({{width: 0}}) }});
      const nodes = {{}};
      const doc = {{ getElementById: id => (nodes[id] = nodes[id] || element(id)),
        createElement: tag => element(tag), body: {{ classList: {{ toggle() {{}} }} }} }};
      const store = {{}};
      let compact = true;
      const win = {{ localStorage: {{ getItem: key => (key in store ? store[key] : null),
                                     setItem: (key, value) => {{ store[key] = String(value); }} }},
        matchMedia: query => ({{ matches: compact && query === '(max-width: 899px)' }}),
        addEventListener() {{}} }};
      const api = require({module});
      const map = api.create(doc, win);
      map.init();
      const record = {{ id: 'w', flat_world: {{ sheet_km: [4000, 2000], edge: 'sea', grid: {{}} }} }};
      map.worldOpened(record);
      const out = {{ phone: nodes['flat-world-card'].hidden, toggle: nodes['btn-toggle-flat-world'].hidden }};
      compact = false;
      map.worldOpened(record);
      out.desktop = nodes['flat-world-card'].hidden;
      compact = true;
      store['cartovox.worldPlanetVisible'] = 'true';
      map.worldOpened(record);
      out.shownOnPhone = nodes['flat-world-card'].hidden;
      process.stdout.write(JSON.stringify(out));
    """
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"phone": True, "toggle": False, "desktop": False, "shownOnPhone": False}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_ring_system_picker_switches_rings_and_hides_for_single_rings():
    module = json.dumps((ROOT / "web" / "flat-world-map.js").as_posix())
    script = f"""
      const element = id => ({{ id, hidden: false, attrs: {{}}, listeners: {{}}, dataset: {{}}, children: [],
        classList: {{ toggle() {{}} }},
        setAttribute(name, value) {{ this.attrs[name] = String(value); }},
        removeAttribute(name) {{ delete this.attrs[name]; }},
        getAttribute(name) {{ return this.attrs[name]; }},
        addEventListener(type, handler) {{ this.listeners[type] = handler; }},
        replaceChildren() {{ this.children = []; }},
        append(...items) {{ this.children.push(...items); }},
        focus() {{}}, getBoundingClientRect: () => ({{width: 0}}) }});
      const nodes = {{}};
      const doc = {{ getElementById: id => (nodes[id] = nodes[id] || element(id)),
        createElement: tag => element(tag), body: {{ classList: {{ toggle() {{}} }} }} }};
      const calls = [];
      let reloaded = null;
      const win = {{
        fetch: async (url, init) => {{
          calls.push({{ url, method: init?.method, body: JSON.parse(init?.body || '{{}}') }});
          return {{ ok: true, json: async () => ({{ active_ring_id: 'ring-2' }}) }};
        }},
        AtlasEditorBridge: {{ reloadWorld: async id => {{ reloaded = id; }} }},
        addEventListener() {{}},
      }};
      const api = require({module});
      const map = api.create(doc, win);
      map.init();
      const sys = {{
        name: 'Helios Array', active_ring_id: 'ring-1', ring_count: 2,
        active_ring: {{ id: 'ring-1', name: 'Inner Band', role: 'inner', plane: {{ tilt_deg: 24 }} }},
        rings: [
          {{ id: 'ring-1', name: 'Inner Band', role: 'inner', plane: {{ tilt_deg: 24 }} }},
          {{ id: 'ring-2', name: 'Outer Halo', role: 'outer', plane: {{ tilt_deg: 0 }} }},
        ],
      }};
      const record = {{
        id: 'sys-1', ring_system: sys,
        flat_world: {{
          sheet_km: [12000, 1500], edge: 'ring', grid: {{}},
          ringworld: {{ circumference_km: 12000, mapped_length_km: 12000, physical_circumference_km: 12000,
            width_km: 1500, radius_km: 1909.86, gravity_ms2: 9.81, rotation_hours: 0.77,
            rotation_direction: 'prograde', screens: 1, rim_height_m: 50000, lamp_wm2: 825,
            cycle_hours: 24, daylight_fraction: 0.5 }},
          workshop: {{ settings: {{ flat_width_km: 12000 }} }},
          ring_system: sys,
        }},
      }};
      map.worldOpened(record);
      const buttons = nodes['ring-system-picker-rings'].children;
      const shown = !nodes['ring-system-picker'].hidden;
      const names = buttons.map(b => b.textContent);
      const pressed = buttons.map(b => b.attrs['aria-pressed']);
      const portrait = nodes['ringworld-portrait'].src;
      const recipeHasSystem = Boolean(map.workshopRecipe()?.ring_system);
      nodes['btn-close-flat-world'].listeners.click();
      const pickerStillShownWhenCardClosed = !nodes['ring-system-picker'].hidden;
      Promise.resolve(buttons[1].listeners.click()).then(() => {{
        map.worldOpened({{ id: 'single-ring', flat_world: {{ sheet_km: [12000, 2000], edge: 'ring', grid: {{}} }} }});
        const hiddenForSingle = nodes['ring-system-picker'].hidden;
        process.stdout.write(JSON.stringify({{
          shown, names, pressed, portrait, recipeHasSystem,
          pickerStillShownWhenCardClosed, calls, reloaded, hiddenForSingle,
        }}));
      }});
    """
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["shown"] is True
    assert data["names"] == ["Inner Band", "Outer Halo"]
    assert data["pressed"] == ["true", "false"]
    assert data["portrait"] == "/api/worlds/sys-1/file/maps/ringworld.png?ring=ring-1"
    assert data["recipeHasSystem"] is True
    assert data["pickerStillShownWhenCardClosed"] is True
    assert data["calls"] == [{
        "url": "/api/worlds/sys-1/ring-system",
        "method": "PATCH",
        "body": {"active_ring_id": "ring-2"},
    }]
    assert data["reloaded"] == "sys-1"
    assert data["hiddenForSingle"] is True
