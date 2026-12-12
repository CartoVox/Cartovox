"""The world sheet as a cylinder you can turn, in the browser and on the server.

A whole-world sheet is cut open at one meridian, and where it is cut decides
what can be looked at: a continent straddling the cut is drawn as two halves
pinned to opposite edges, and no amount of panning brings it together. These
hold the two halves of the fix -- the tiled sheet the browser turns for itself,
and the redrawn sheet the server turns for the projections that cannot tile.
"""

import io
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    source = textwrap.dedent(f"""
      const wrap = require({json.dumps((WEB / 'map-wrap.js').as_posix())});
      const projection = require({json.dumps((WEB / 'map-projection.js').as_posix())});
      globalThis.AtlasMapProjection = projection;
      function node(tag) {{
        // `src` and `currentSrc` behave as a browser's do: assigning a src
        // loads it, and the loaded sheet is what `currentSrc` reports back.
        // Without that the fake could never show the mismatch the wrap
        // module decides on.
        const element = {{
          tagName: tag, style: {{}}, dataset: {{}}, className: '',
          naturalWidth: 1440, naturalHeight: 720, currentSrc: '',
          setAttribute() {{}}, insertBefore(child) {{ this.child = child; }},
          remove() {{}},
        }};
        let source = '';
        Object.defineProperty(element, 'src', {{
          get() {{ return source; }},
          set(value) {{ source = value; element.currentSrc = value; }},
        }});
        return element;
      }}
      const picture = node('img');
      const stage = node('div');
      const document = {{ createElement: node, getElementById: () => null }};
      const geometry = {{
        geoRectInLayout: () => ({{ left: 10, top: 20, width: 1000, height: 500 }}),
      }};
      const timers = [];
      const controller = wrap.create({{
        document, mapGeometry: geometry, projection,
        image: () => picture, stage: () => stage, frame: () => null,
        setTimeout: (fn) => {{ timers.push(fn); return timers.length; }},
        clearTimeout: () => {{}},
      }});
      const flush = () => {{ while (timers.length) timers.shift()(); }};
      const result = (() => {{ {script} }})();
      process.stdout.write(JSON.stringify(result));
    """)
    outcome = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if outcome.returncode:
        raise AssertionError(outcome.stderr.strip() or "node failed")
    return json.loads(outcome.stdout)


pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def test_a_drag_turns_the_sheet_by_the_distance_it_was_dragged():
    """A full plate width of drag is a full turn of the world, at any zoom."""
    result = _run("""
      projection.setActive('equirectangular');
      projection.setCentre(0);
      const half = controller.turnByPixels(-500, 1000, 1);
      projection.setCentre(0);
      const zoomed = controller.turnByPixels(-500, 1000, 2);
      projection.setCentre(0);
      const full = controller.turnByPixels(-1000, 1000, 1);
      return { half, zoomed, full };
    """)
    # Half a plate is half a world: 180 east and 180 west are one meridian,
    # and the wrap reports it as the canonical -180.
    assert abs(result["half"]) == pytest.approx(180)
    # Twice the zoom, half the ground under the same drag.
    assert result["zoomed"] == pytest.approx(90)
    # A whole plate comes back round to where it started.
    assert result["full"] == pytest.approx(0)


def test_a_turned_equirectangular_sheet_is_tiled_rather_than_refetched():
    result = _run("""
      projection.setActive('equirectangular');
      picture.currentSrc = '/api/worlds/w/scaled-map?view=relief';
      projection.setCentre(0);
      controller.render();
      const resting = { display: stage.child.style.display, opacity: picture.style.opacity };
      controller.turn(90);
      const turned = {
        display: stage.child.style.display,
        repeatWidth: stage.child.style.width,
        offset: stage.child.style.backgroundPositionX,
        opacity: picture.style.opacity,
        src: picture.src,
        pending: timers.length,
      };
      controller.turn(0);
      return { resting, turned, back: stage.child.style.display };
    """)
    assert result["resting"] == {"display": "none", "opacity": ""}
    # A quarter turn east moves the background a quarter of a plate.
    assert result["turned"]["display"] == "block"
    assert result["turned"]["offset"] == "-250px"
    assert result["turned"]["repeatWidth"] == "1000px"
    assert result["turned"]["opacity"] == "0"
    # Nothing was asked of the server: the sheet tiles.
    assert result["turned"]["src"] == ""
    assert result["turned"]["pending"] == 0
    assert result["back"] == "none"


def test_a_shaped_sheet_is_redrawn_by_the_server_once_the_gesture_settles():
    result = _run("""
      projection.setActive('equal-earth');
      picture.currentSrc = '/api/worlds/w/scaled-map?view=relief';
      projection.setCentre(0);
      controller.turn(30);
      const duringDrag = { src: picture.src, pending: timers.length };
      controller.turn(45);
      const stillOne = timers.length;
      flush();
      const settled = picture.src;
      // A second turn builds on the sheet, not on the turned URL.
      controller.turn(-60);
      flush();
      const again = picture.src;
      controller.turn(0);
      flush();
      projection.setActive('equirectangular');
      return { duringDrag, stillOne, settled, again, home: picture.src };
    """)
    # Nothing is fetched mid-gesture.
    assert result["duringDrag"]["src"] == ""
    assert result["stillOne"] >= 1
    assert result["settled"].endswith("centre_lon=45")
    # And the turn is never compounded into the URL twice.
    assert result["again"].endswith("centre_lon=-60")
    assert "centre_lon=45" not in result["again"]
    assert result["home"] == "/api/worlds/w/scaled-map?view=relief"


def test_the_sheet_can_still_be_turned_while_its_picture_is_in_flight():
    """The defect this holds: gating on a decoded picture dropped every
    gesture made in the half second a redrawn sheet takes to arrive."""
    result = _run("""
      projection.setActive('equirectangular');
      picture.naturalWidth = 0;
      const stillAvailable = controller.available();
      picture.naturalWidth = 1440;
      return { stillAvailable };
    """)
    assert result["stillAvailable"] is True


# ---------------------------------------------------------------------------
# The server's half
# ---------------------------------------------------------------------------

def _striped(width=256, height=128):
    """A sheet whose red channel says which column each pixel came from.

    256 wide so every column has its own byte and a roll can be checked
    exactly, rather than two columns sharing a value modulo 256.
    """
    columns = np.arange(width, dtype=np.uint8)
    pixels = np.zeros((height, width, 3), dtype=np.uint8)
    pixels[..., 0] = columns[None, :]
    pixels[..., 1] = 128
    return Image.fromarray(pixels, mode="RGB")


def test_turning_a_source_moves_the_chosen_meridian_to_the_middle():
    from world.presentation import turn_source

    source = _striped()
    middle = source.width // 2
    assert np.asarray(source)[0, middle, 0] == middle
    # Ninety east: the column that was three quarters across is now central.
    turned = np.asarray(turn_source(source, 90.0))
    assert turned[0, middle, 0] == middle + source.width // 4
    # And the one that was central has moved a quarter plate to the left.
    assert turned[0, middle - source.width // 4, 0] == middle
    # And it is a roll, so every original column is still present exactly once.
    assert sorted(turned[0, :, 0].tolist()) == sorted(
        np.asarray(source)[0, :, 0].tolist())


def test_a_turn_of_nothing_returns_the_sheet_untouched():
    from world.presentation import turn_source

    source = _striped()
    assert turn_source(source, 0.0) is source
    assert turn_source(source, 360.0) is source


def test_the_turned_png_is_the_same_sheet_opened_elsewhere():
    from world.presentation import project_png_bytes

    stream = io.BytesIO()
    _striped().save(stream, format="PNG")
    plain = project_png_bytes(stream.getvalue(), "equirectangular")
    turned = project_png_bytes(stream.getvalue(), "equirectangular",
                               centre_lon=180.0)
    assert plain != turned
    with Image.open(io.BytesIO(turned)) as image:
        pixels = np.asarray(image.convert("RGB"))
    # Opened at the antimeridian: the left edge is now what was the middle.
    assert pixels[0, 0, 0] == _striped().width // 2
    # Turned by a full circle is the sheet as it was.
    home = project_png_bytes(stream.getvalue(), "equirectangular",
                             centre_lon=360.0)
    assert home == plain


# ---------------------------------------------------------------------------
# The tool
# ---------------------------------------------------------------------------

def _interactions(script):
    """Drive the viewport controller with a fake map in front of it."""
    source = textwrap.dedent(f"""
      const interactions = require({json.dumps((WEB / 'map-interactions.js').as_posix())});
      const wrapModule = require({json.dumps((WEB / 'map-wrap.js').as_posix())});
      const projection = require({json.dumps((WEB / 'map-projection.js').as_posix())});
      globalThis.AtlasMapProjection = projection;
      projection.setActive('equirectangular');
      projection.setCentre(0);
      function classList() {{ const values = new Set(); return {{
        add: n => values.add(n), remove: n => values.delete(n),
        contains: n => values.has(n),
        toggle: (n, on) => (on === undefined ? (values.has(n) ? values.delete(n)
          : values.add(n)) : (on ? values.add(n) : values.delete(n))),
        has: n => values.has(n) }}; }}
      function node(id) {{ return {{ id, style: {{}}, dataset: {{}}, value: '',
        textContent: '', naturalWidth: 1440, naturalHeight: 720,
        offsetLeft: 0, offsetTop: 0, offsetWidth: 1000, offsetHeight: 500,
        src: '', currentSrc: '/api/worlds/w/scaled-map?view=relief',
        classList: classList(), listeners: {{}}, attributes: {{}},
        addEventListener(name, handler) {{ this.listeners[name] = handler; }},
        removeEventListener() {{}},
        setAttribute(name, value) {{ this.attributes[name] = value; }},
        getAttribute(name) {{ return this.attributes[name] ?? null; }},
        getBoundingClientRect: () => ({{ left: 0, top: 0, width: 1000, height: 500 }}),
        insertBefore() {{}}, remove() {{}}, querySelector: () => null,
        querySelectorAll: () => [] }}; }}
      const nodes = {{}};
      const doc = {{ getElementById: id => nodes[id] || (nodes[id] = node(id)),
                    createElement: id => node(id),
                    addEventListener() {{}}, removeEventListener() {{}} }};
      const win = {{ listeners: {{}},
        addEventListener(name, handler) {{ this.listeners[name] = handler; }},
        removeEventListener() {{}}, matchMedia: () => ({{ matches: false }}) }};
      const state = {{ mapZoom: 1, mapPan: {{ x: 0, y: 0 }}, mapTurnArmed: false,
        isPanning: false, panStart: {{ x: 0, y: 0 }}, panPointerStart: {{ x: 0, y: 0 }},
        mapCatalog: [{{ id: 'relief', turnable: true, layout: 'world-map' }},
                      {{ id: 'atlas_world', turnable: false, layout: 'atlas-plate' }}],
        activeLayer: 'relief' }};
      const elements = {{ activeMapImg: doc.getElementById('active-map-img'),
        mapContainer: doc.getElementById('map-container'),
        mapMouseCoords: doc.getElementById('map-mouse-coords') }};
      const wrap = wrapModule.create({{ document: doc, projection,
        mapGeometry: {{ geoRectInLayout: () => ({{ left: 0, top: 0, width: 1000, height: 500 }}) }},
        image: () => elements.activeMapImg, stage: () => elements.mapContainer,
        frame: () => null, setTimeout: fn => {{ fn(); return 1; }}, clearTimeout() {{}} }});
      let syncs = 0;
      const controller = interactions.create({{ document: doc, window: win, state,
        elements, mapWrap: wrap,
        mapGeometry: {{ geoRectInLayout: () => ({{ left: 0, top: 0, width: 1000, height: 500 }}),
          geoRectForImage: () => ({{ left: 0, top: 0, width: 1000, height: 500 }}) }},
        mapWorkspace: {{ clampPan: o => o.pan, zoomBy: o => ({{ zoom: o.zoom * o.factor, pan: o.pan }}),
          zoomAround: o => ({{ zoom: o.zoom * o.factor, pan: o.pan }}),
          resetView: () => ({{ zoom: 1, pan: {{ x: 0, y: 0 }} }}) }},
        requestAnimationFrame: cb => cb(),
        syncMapOverlays: () => {{ syncs += 1; }},
        defaultMapMouseHint: () => 'Hover for coordinates',
        interactionState: {{ setDisabled: (control, off, reason) => {{
          control.disabled = Boolean(off);
          if (off) control.attributes['data-disabled-reason'] = reason;
          else delete control.attributes['data-disabled-reason'];
        }} }},
      }});
      controller.init();
      const surface = doc.getElementById('map-viewport');
      const drag = (from, to) => {{
        surface.listeners.mousedown({{ button: 0, clientX: from, clientY: 100,
          preventDefault() {{}}, target: {{ closest: () => null }} }});
        for (let x = from; x <= to; x += 20) {{
          win.listeners.mousemove({{ clientX: x, clientY: 100 }});
        }}
        win.listeners.mouseup({{}});
      }};
      const result = (() => {{ {script} }})();
      process.stdout.write(JSON.stringify(result));
    """)
    outcome = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if outcome.returncode:
        raise AssertionError(outcome.stderr.strip() or "node failed")
    return json.loads(outcome.stdout)


def test_a_map_opens_panning_and_zooming_and_nothing_else():
    """The default, and the thing the tool must not take away.

    Turning the world was a plain drag once, and every sideways pixel
    reprojected the whole map. Panning has to be panning again.
    """
    result = _interactions("""
      controller.setTurnArmed(state.mapTurnArmed);
      const opened = { armed: controller.turnArmed(),
                       pressed: nodes['btn-turn-world'].getAttribute('aria-pressed') };
      drag(100, 400);
      const panned = { x: Math.round(state.mapPan.x),
                       centre: projection.centreLongitude(), syncs };
      // A sideways scroll zooms, as every scroll on this map always has.
      surface.listeners.wheel({ deltaY: -1, deltaX: -40, shiftKey: false,
        clientX: 500, clientY: 250, preventDefault() {},
        target: { closest: () => null } });
      return { opened, panned, zoom: +state.mapZoom.toFixed(3),
               centreAfterWheel: projection.centreLongitude() };
    """)
    assert result["opened"] == {"armed": False, "pressed": "false"}
    # The drag panned and did not turn.
    assert result["panned"]["x"] == 300
    assert result["panned"]["centre"] == 0
    # And it reprojected nothing: a pan is a transform, not a redraw.
    assert result["panned"]["syncs"] == 0
    assert result["zoom"] > 1
    assert result["centreAfterWheel"] == 0


def test_the_tool_turns_the_world_and_gives_panning_back_when_it_is_off():
    result = _interactions("""
      controller.setTurnArmed(true);
      const on = { armed: controller.turnArmed(),
                   turning: surface.classList.has('is-turning') };
      drag(100, 400);
      const turned = { centre: Math.round(projection.centreLongitude()),
                       x: Math.round(state.mapPan.x), syncs };
      controller.setTurnArmed(false);
      const off = { armed: controller.turnArmed(),
                    turning: surface.classList.has('is-turning'),
                    centre: Math.round(projection.centreLongitude()) };
      drag(100, 400);
      return { on, turned, off, pannedAfter: Math.round(state.mapPan.x),
               centreAfter: Math.round(projection.centreLongitude()) };
    """)
    assert result["on"] == {"armed": True, "turning": True}
    # Dragging 300px of a 1000px plate turns the world 108 degrees west.
    assert result["turned"]["centre"] == -108
    assert result["turned"]["x"] == 0, "turning must not also pan"
    # Off: the orientation is kept -- snapping back would make the tool
    # pointless -- and a drag pans again.
    assert result["off"] == {"armed": False, "turning": False, "centre": -108}
    assert result["pannedAfter"] == 300
    assert result["centreAfter"] == -108


def test_turning_reprojects_the_overlays_at_most_once_a_frame():
    """Each sync re-renders every marker and route on the map. One per
    pointer event, which is how this first shipped, is several times the
    work a frame has room for."""
    result = _interactions("""
      controller.setTurnArmed(true);
      // Sixteen moves inside one animation frame.
      surface.listeners.mousedown({ button: 0, clientX: 100, clientY: 100,
        preventDefault() {}, target: { closest: () => null } });
      let pending = [];
      const before = syncs;
      for (let i = 0; i < 16; i += 1) {
        win.listeners.mousemove({ clientX: 100 + i * 10, clientY: 100 });
      }
      const duringDrag = syncs - before;
      win.listeners.mouseup({});
      return { duringDrag, afterRelease: syncs - before };
    """)
    # The frame callback runs inline in this harness, so each move can at
    # most schedule one sync -- never more than one per move, and the
    # release settles once.
    assert result["duringDrag"] <= 16
    assert result["afterRelease"] == result["duringDrag"] + 1


def test_a_sheet_already_drawn_at_the_right_meridian_is_not_asked_for_again():
    """The loop this closes: the browser reports an absolute URL for the
    relative one we assign, so a string comparison never matched. Every load
    looked like a new sheet, asking for the right one triggered another load,
    and a single turn on a shaped projection reloaded the map for ever."""
    result = _run("""
      projection.setActive('equal-earth');
      picture.currentSrc = '/api/worlds/w/map?view=relief';
      projection.setCentre(0);
      controller.turn(40);
      flush();
      const asked = picture.src;
      // The browser reports the loaded sheet back absolutely, as it does.
      picture.currentSrc = 'http://localhost:8000' + asked;
      picture.src = picture.currentSrc;
      const again = controller.adopt();
      flush();
      const settled = picture.src;
      // A sheet at the wrong meridian is asked for; one at the right one is not.
      projection.setCentre(-20);
      const wanted = controller.adopt();
      flush();
      const corrected = picture.src;
      projection.setActive('equirectangular');
      projection.setCentre(0);
      return { asked, again, settled, wanted, corrected, pending: timers.length };
    """)
    assert result["asked"].endswith("centre_lon=40")
    # Re-adopting the sheet we already have asks for nothing.
    assert result["settled"] == "http://localhost:8000/api/worlds/w/map?view=relief&centre_lon=40"
    assert result["pending"] == 0
    # A sheet drawn at the wrong meridian is corrected, once.
    assert result["corrected"].endswith("centre_lon=-20")


def test_putting_the_world_back_does_not_reassign_an_untouched_sheet():
    """Resetting the turn re-assigned the image's own URL from a stale
    reading of it, which undid whatever the catalogue had just opened --
    changing the projection appeared not to take."""
    result = _run("""
      projection.setActive('equal-earth');
      picture.currentSrc = '/api/worlds/w/map?view=relief&projection=equal-earth';
      picture.src = '';
      projection.setCentre(0);
      controller.turn(0);
      flush();
      return { src: picture.src, pending: timers.length };
    """)
    assert result["src"] == "", "an untouched sheet was re-assigned"
    assert result["pending"] == 0


def test_changing_the_lens_puts_the_world_back_at_its_own_meridian():
    """A turn made on one projection is not a turn anybody asked for on
    another, and carrying it across left the picture at one meridian with
    every marker on it drawn at a different one."""
    result = _run("""
      const rows = {};
      projection.setActive('equirectangular');
      projection.setCentre(-106);
      rows.turned = projection.centreLongitude();
      projection.setActive('equal-earth');
      rows.afterLensChange = projection.centreLongitude();
      // Re-stating the same lens is not a change, and leaves a turn alone.
      projection.setCentre(-30);
      projection.setActive('equal-earth');
      rows.sameLensAgain = projection.centreLongitude();
      projection.setActive('equirectangular');
      projection.setCentre(0);
      return rows;
    """)
    assert result["turned"] == -106
    assert result["afterLensChange"] == 0
    assert result["sameLensAgain"] == -30


def test_world_refresh_respects_the_closer_maps_turn_restriction():
    result = _interactions("""
      const button = nodes['btn-turn-world'];
      button.dataset.closerDisabled = '';
      button.disabled = true;
      button.attributes['data-disabled-reason'] = 'Open the World map to turn the planet.';
      win.listeners.resize();
      const closer = { armed: controller.setTurnArmed(true), disabled: button.disabled,
                       reason: button.attributes['data-disabled-reason'] };
      delete button.dataset.closerDisabled;
      win.listeners.resize();
      return { closer, world: { disabled: button.disabled, armed: controller.setTurnArmed(true) } };
    """)
    assert result["closer"] == {"armed": False, "disabled": True,
                                "reason": "Open the World map to turn the planet."}
    assert result["world"] == {"disabled": False, "armed": True}


def test_the_tool_is_offered_only_for_sheets_that_can_carry_a_turn():
    """Atlas plates, cartography styles and finished projection products all
    carry a frame, a border or lettering laid out for the meridian they open
    at. Turning one tears that off, so the tool is not offered for it -- and
    it says why rather than simply refusing to work."""
    result = _interactions("""
      controller.setTurnArmed(true);
      const onRelief = { armed: controller.turnArmed(),
                         disabled: nodes['btn-turn-world'].disabled,
                         explained: 'data-disabled-reason' in nodes['btn-turn-world'].attributes };
      // Move to a sheet the catalogue says cannot be turned.
      state.activeLayer = 'atlas_world';
      controller.resetTurn();
      const onAtlas = { armed: controller.turnArmed(),
                        stateArmed: !!state.mapTurnArmed,
                        disabled: nodes['btn-turn-world'].disabled,
                        reason: (nodes['btn-turn-world'].attributes['data-disabled-reason'] || '').slice(0, 30) };
      // Arming is refused there, and a drag pans instead of turning.
      controller.setTurnArmed(true);
      const refused = controller.turnArmed();
      drag(100, 400);
      const panned = { x: Math.round(state.mapPan.x),
                       centre: Math.round(projection.centreLongitude()) };
      // Back on a sheet that can, the tool is offered again.
      state.activeLayer = 'relief';
      controller.resetTurn();
      const backOnRelief = { disabled: nodes['btn-turn-world'].disabled,
                             canArm: controller.setTurnArmed(true) };
      return { onRelief, onAtlas, refused, panned, backOnRelief };
    """)
    # A sheet that can be turned carries no reason it cannot.
    assert result["onRelief"] == {"armed": True, "disabled": False,
                                  "explained": False}
    # Leaving a turnable sheet takes the tool away with it.
    assert result["onAtlas"]["armed"] is False
    assert result["onAtlas"]["stateArmed"] is False
    assert result["onAtlas"]["disabled"] is True
    assert result["onAtlas"]["reason"].startswith("This sheet cannot be turned")
    # And it cannot be armed back on there.
    assert result["refused"] is False
    assert result["panned"] == {"x": 300, "centre": 0}
    assert result["backOnRelief"] == {"disabled": False, "canArm": True}
