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
        return {{
          tagName: tag, style: {{}}, dataset: {{}}, className: '',
          naturalWidth: 1440, naturalHeight: 720, src: '', currentSrc: '',
          setAttribute() {{}}, insertBefore(child) {{ this.child = child; }},
          remove() {{}},
        }};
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
