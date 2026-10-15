"""Save this view: what it says it holds, and the address it draws from.

The pixels themselves are proved in the browser
(tests/e2e/test_save_this_view_flow.py); these hold the plan to the screen.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(body):
    source = textwrap.dedent(f"""
      const assert = require('assert/strict');
      const picture = require({json.dumps((WEB / 'map-view-picture.js').as_posix())});
      const extras = require({json.dumps((WEB / 'map-extras.js').as_posix())});
      const density = require({json.dumps((WEB / 'map-density.js').as_posix())});
      (async () => {{
      {body}
      }})().catch(error => {{ console.error(error); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else None


def _context(extra=""):
    return """
      const nodes = new Map();
      const option = (value, text) => ({ value, textContent: text });
      nodes.set('map-projection-select', { options: [option('equirectangular', 'Stretched'),
        option('equal-earth', 'Equal Earth'), option('gott', 'Two hemispheres')] });
      nodes.set('active-world-title', { textContent: 'Runwaldestad' });
      const overlay = (id, hidden, count) => ({ id, childElementCount: count,
        classList: { contains: name => name === 'hidden' && hidden } });
      nodes.set('lore-map-overlay', overlay('lore-map-overlay', false, 3));
      nodes.set('deposit-map-overlay', overlay('deposit-map-overlay', true, 2));
      const doc = { getElementById: id => nodes.get(id) || null };
      const view = { id: 'biomes', title: 'Biomes', available: true, layout: 'world-map',
        projection: { id: 'equirectangular', label: 'Equirectangular (Plate Carrée)' },
        resolution: { mode: 'saved_field_rerender', selector: true, current_scale: 1,
          supported_scales: [1, 2, 3, 4], endpoint: '/api/worlds/w/scaled', view: 'biomes' } };
      const state = { activeWorldId: 'w', activeLayer: 'biomes', activeWorldData: {},
        mapPresentation: { projection: 'equirectangular', rivers: false },
        mapDetailActiveUrl: '/api/worlds/w/dynamic-map?view=biomes&projection=equirectangular'
          + '&appearance=natural&include=_none&rivers=0&centre_lon=12&key=1',
        mapDetailActiveScale: 1 };
      let centre = 40.123;
      let grid = { lines: 'M 0 0', label: '10° grid' };
      const plan = picture.create({ document: doc, window: globalThis, state, URL,
        currentMapView: () => view, mapViewUrl: () => state.mapDetailActiveUrl,
        dynamicMapFilter: () => ({ variant: null }), extras: () => ({ gridDrawing: () => grid }),
        projection: { centreLongitude: () => centre }, density });
    """ + extra


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_label_names_every_choice_the_picture_will_hold():
    result = _run(_context() + """
      const first = plan.describe();
      grid = null; centre = 0; state.mapPresentation.rivers = true;
      nodes.get('lore-map-overlay').classList.contains = () => true;
      const plain = plan.describe();
      view.layout = 'atlas-plate';
      const plate = plan.describe();
      state.activeLayer = 'relief';
      process.stdout.write(JSON.stringify({ first: first.label, plain: plain.label,
        plate: plate.parts, none: plan.describe() }));
    """)
    assert result["first"] == ("Save this view · Biomes · Stretched · centred on 40.1° E"
                               " · 10° grid · no rivers · borders and places")
    assert result["plain"] == "Save this view · Biomes · Stretched"
    # A plate keeps its own projection, so it is not named after the world's.
    assert result["plate"] == ["Biomes"]
    assert result["none"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_picture_is_the_viewers_own_address_drawn_denser_and_turned():
    result = _run(_context() + """
      const turned = plan.pictureAddress(view);
      centre = 0;
      const unturned = plan.pictureAddress(view);
      view.turnable = false; centre = 75;
      const fixed = plan.pictureAddress(view);
      view.turnable = true; view.resolution = { mode: 'original_only' };
      const original = plan.pictureAddress(view);
      process.stdout.write(JSON.stringify({ turned, unturned, fixed, original }));
    """)
    turned = result["turned"]
    assert turned["scale"] == 2
    assert turned["url"].startswith("/api/worlds/w/scaled?")
    for kept in ("view=biomes", "scale=2", "projection=equirectangular",
                 "appearance=natural", "include=_none", "rivers=0", "centre_lon=40.12"):
        assert kept in turned["url"], kept
    # The download key and the viewer's old turn are not part of a view.
    assert "key=" not in turned["url"] and "centre_lon=12" not in turned["url"]
    assert "centre_lon" not in result["unturned"]["url"]
    assert "centre_lon" not in result["fixed"]["url"]
    # A map that cannot be drawn denser is saved as it is shown.
    assert result["original"]["url"].startswith("/api/worlds/w/dynamic-map?")
    assert result["original"]["scale"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_file_names_read_world_map_projection():
    result = _run("""
      process.stdout.write(JSON.stringify([
        picture.fileName(['Runwaldestad', 'Biomes', 'Stretched']),
        picture.fileName(['Ash/Vale: "North"', 'Species & varieties', '']),
        picture.fileName(['', '', '']),
        picture.longitudeText(-120.04), picture.longitudeText(0)]));
    """)
    assert result == ["Runwaldestad - Biomes - Stretched.png",
                      "Ash Vale North - Species & varieties.png",
                      "Map view.png", "120° W", "0°"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_saved_grid_is_the_grid_the_screen_tiles():
    """The screen tiles an SVG pattern from the sheet's corner; the saved
    picture lays the same tiles down one by one."""
    result = _run("""
      const square = extras.gridLines('square', '10', 6371, null);
      const verticals = (square.lines.match(/V 500/g) || []).length;
      const horizontals = (square.lines.match(/H 1000/g) || []).length;
      const hex = extras.gridLines('hex', '1000', 6371, null);
      const hexes = (hex.lines.match(/Z/g) || []).length;
      const tile = extras.gridPatternMarkup('hex', '1000', 6371);
      const oval = { isActive: () => true, activeId: () => 'equal-earth', centreLongitude: () => 0,
        activeToFraction: (lon, lat) => ({ x: (lon + 180) / 360, y: (90 - lat) / 180 }),
        activeOutlines: () => null };
      const clipped = extras.gridLines('hex', '1000', 6371, oval);
      const projected = extras.gridLines('square', '30', 6371, oval);
      process.stdout.write(JSON.stringify({ verticals, horizontals, major: square.major,
        hexes, expected: 3 * (Math.ceil(1000 / tile.width) + 1) * (Math.ceil(500 / tile.height) + 1),
        clip: Boolean(clipped.clip && clipped.clip.length), projectedMajor: Boolean(projected.major),
        off: extras.gridLines('off', '10', 6371, null) }));
    """)
    # 10 degree squares: a line every 10 degrees from the sheet's left and
    # top edges, as the pattern's tiles draw them; the equator and the prime
    # meridian heavier.
    assert result["verticals"] == 36 and result["horizontals"] == 18
    assert result["major"] == "M 0 250 H 1000 M 500 0 V 500"
    assert result["hexes"] == result["expected"]
    assert result["clip"] is True and result["projectedMajor"] is True
    assert result["off"] is None
