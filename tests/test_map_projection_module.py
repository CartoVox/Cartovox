"""The browser's projection lens, and the overlays that look through it."""
from __future__ import annotations

from app_composition_probe import run_app_section


import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _run(script):
    source = textwrap.dedent(f"""
      const projection = require({json.dumps((WEB / 'map-projection.js').as_posix())});
      const annotations = require({json.dumps((WEB / 'map-annotations.js').as_posix())});
      const geometry = require({json.dumps((WEB / 'map-geometry.js').as_posix())});
      const extras = require({json.dumps((WEB / 'map-extras.js').as_posix())});
      const result = (() => {{ {script} }})();
      process.stdout.write(JSON.stringify(result));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_candidate_preview_maps_latitude_and_keeps_the_equal_earth_limb():
    result = _run("""
      const rows = [];
      const canvas = { getContext: () => ({drawImage: (_, ...row) => rows.push(row)}) };
      const image = {complete: true, naturalWidth: 720, naturalHeight: 360};
      const painted = projection.paintEqualEarthPreview(canvas, image);
      const middle = rows[Math.floor(canvas.height / 2)];
      return {painted, size: [canvas.width, canvas.height], top: rows[0],
        middle, bottom: rows.at(-1),
        rejected: projection.paintEqualEarthPreview(canvas, {...image, naturalHeight: 720})};
    """)
    assert result["painted"] and not result["rejected"]
    assert result["size"] == [720, 350]
    top, middle, bottom = (result[key] for key in ("top", "middle", "bottom"))
    assert 0 <= top[1] < 20 < middle[1] < 181 < bottom[1] <= 359
    assert top[4] == pytest.approx(bottom[4])
    assert top[4] > 100 and middle[4] < 1
    assert top[6] == pytest.approx(720 - 2 * top[4])
    assert all(row[3] == row[7] == 1 for row in (top, middle, bottom))


def test_the_lens_is_off_by_default_and_every_helper_follows_it_when_on():
    result = _run("""
      const rect = { left: 100, top: 50, width: 1000, height: 500 };
      const plain = {
        world: annotations.projectWorld(60, 40), plate: extras.lonLatToPlate(60, 40),
        fraction: geometry.latLonToFraction(40, 60),
        back: geometry.pointToLatLon(rect, 100 + 1000 * (60 + 180) / 360, 50 + 500 * (90 - 40) / 180),
        active: projection.isActive(), id: projection.activeId(),
      };
      projection.setActive('equal-earth');
      const f = projection.toFraction('equal-earth', 60, 40);
      const lens = {
        world: annotations.projectWorld(60, 40), plate: extras.lonLatToPlate(60, 40),
        fraction: geometry.latLonToFraction(40, 60),
        back: geometry.pointToLatLon(rect, 100 + 1000 * f.x, 50 + 500 * f.y),
        sky: geometry.pointToLatLon(rect, 100, 50), plateSky: extras.plateFractionToLonLat(0, 0),
        active: projection.isActive(), id: projection.activeId(), expected: f,
      };
      projection.setActive('nonsense');
      return { plain, lens, reset: projection.activeId() };
    """)
    plain, lens = result["plain"], result["lens"]
    assert plain["active"] is False and plain["id"] == "equirectangular"
    assert plain["world"] == {"x": pytest.approx(666.667, abs=0.01), "y": pytest.approx(138.889, abs=0.01)}
    assert plain["plate"] == plain["world"]
    assert plain["back"] == {"lon": pytest.approx(60), "lat": pytest.approx(40)}
    expected = lens["expected"]
    assert lens["active"] is True and lens["id"] == "equal-earth"
    assert lens["world"] == {"x": pytest.approx(expected["x"] * 1000), "y": pytest.approx(expected["y"] * 500)}
    assert lens["plate"] == lens["world"]
    assert lens["fraction"] == {"x": pytest.approx(expected["x"]), "y": pytest.approx(expected["y"])}
    assert lens["back"] == {"lon": pytest.approx(60, abs=1e-6), "lat": pytest.approx(40, abs=1e-6)}
    # The corner of an Equal Earth sheet is sky, and says so instead of inventing a coordinate.
    assert lens["sky"] is None and lens["plateSky"] is None
    assert lens["world"]["x"] != plain["world"]["x"]
    assert result["reset"] == "equirectangular"


def test_the_viewer_loads_the_lens_before_any_consumer_and_offers_the_choice():
    index = (WEB / 'index.html').read_text(encoding='utf-8')
    lens = index.index('src="map-projection.js"')
    for name in ('map-annotations.js', 'map-geometry.js', 'map-extras.js', 'map-catalog.js', 'map-hover-reading.js'):
        assert lens < index.index(f'src="{name}"'), name
    assert 'id="map-projection-select"' in index and 'id="header-map-projection"' in index
    for option in ('equirectangular', 'equal-earth', 'robinson', 'mollweide', 'gott'):
        assert index.count(f'<option value="{option}"') >= 2, option
    result = run_app_section('world-maps', """
      const select={id:'map-projection-select'};let config;
      document.getElementById=id=>id==='map-projection-select'?select:null;
      document.querySelector=()=>null;document.querySelectorAll=()=>[];
      Object.assign(elements,webModule('app-elements.js').collect(document));
      global.localStorage={};global.sessionStorage={};window.location={origin:'http://localhost'};
      window.AtlasMapCatalog={create:options=>{config=options;return {};}};
      section.composeMapCatalogDomain();return config.elements.mapProjectionSelect===select;
    """)
    assert result is True
    catalog = (WEB / 'map-catalog.js').read_text(encoding='utf-8')
    assert "AtlasMapProjection?.setActive?.(view?.id === 'globes' ? 'equirectangular'" in catalog
    assert ": view?.projection?.id || 'equirectangular'" in catalog
    assert '/presentation`' in catalog and "method: 'PATCH'" in catalog
    controls = (WEB / 'create-generation-controls.js').read_text(encoding='utf-8')
    assert "projection: node('header-map-projection')?.value" in controls and 'mapProjection' in controls


def test_turning_the_sheet_moves_every_helper_with_it():
    """A world map is a cylinder cut open somewhere, and the cut can move.

    The point of turning it through this module rather than in the viewport is
    that every overlay already asks this module where a degree lands, so they
    all turn together. If one of these drifts, markers sit off their features.
    """
    result = _run("""
      const rect = { left: 0, top: 0, width: 1000, height: 500 };
      const at = () => ({
        world: annotations.projectWorld(60, 0).x,
        plate: extras.lonLatToPlate(60, 0).x,
        fraction: geometry.latLonToFraction(0, 60).x,
        middle: geometry.pointToLatLon(rect, 500, 250).lon,
      });
      const before = at();
      projection.setCentre(60);
      const turned = at();
      projection.setCentre(0);
      return { before, turned, back: at(), centre: projection.centreLongitude() };
    """)
    # Untouched: 60E sits five sixths of the way across, and the middle is 0.
    assert result["before"]["middle"] == 0
    # Turned to 60E: that meridian is now the middle, and every helper agrees.
    assert result["turned"]["middle"] == pytest.approx(60)
    assert result["turned"]["world"] == pytest.approx(500)
    assert result["turned"]["plate"] == pytest.approx(500)
    assert result["turned"]["fraction"] == pytest.approx(0.5)
    assert result["back"] == result["before"]
    assert result["centre"] == 0


def test_a_turn_wraps_and_survives_going_round_and_round():
    result = _run("""
      const turns = [];
      projection.setCentre(0);
      for (let i = 0; i < 12; i += 1) turns.push(projection.setCentre(
        projection.centreLongitude() + 30));
      const full = projection.centreLongitude();
      projection.setCentre(170);
      const past = projection.setCentre(projection.centreLongitude() + 20);
      return { turns, full, past, roundTrip: geometry.pointToLatLon(
        { left: 0, top: 0, width: 1000, height: 500 }, 500, 250).lon };
    """)
    # Twelve thirty-degree turns is one full turn, landing back at the start.
    assert result["full"] == 0
    # And past the antimeridian it comes out the other side, not at 190.
    assert result["past"] == pytest.approx(-170)
    assert result["roundTrip"] == pytest.approx(-170)
    assert max(result["turns"]) <= 180 and min(result["turns"]) >= -180


def test_only_a_sheet_that_tiles_may_be_turned_in_the_browser():
    """A shaped sheet has to be redrawn; saying so is what routes it to the
    server instead of tiling a Mollweide ellipse into a row of ellipses."""
    result = _run("""
      const rows = {};
      for (const id of ['equirectangular', 'equal-earth', 'mollweide', 'gott']) {
        projection.setActive(id);
        rows[id] = projection.canTurn();
      }
      projection.setActive('equirectangular');
      projection.setCentre(0);
      return rows;
    """)
    assert result == {"equirectangular": True, "equal-earth": False,
                      "mollweide": False, "gott": False}


def test_the_lens_counts_as_active_once_it_is_turned():
    """Every overlay's fast path is `isActive()`. A turned equirectangular
    sheet that reported inactive would leave markers where they used to be."""
    result = _run("""
      projection.setActive('equirectangular');
      const plain = projection.isActive();
      const resting = projection.turnHint('Hover');
      projection.setCentre(45);
      const turned = projection.isActive();
      const hint = projection.turnHint('Hover');
      projection.setCentre(0);
      return { plain, turned, resting, hint };
    """)
    assert result["plain"] is False and result["turned"] is True
    # A map at its own meridian says nothing about turning: turning is a
    # tool, and the resting HUD must not advertise a gesture that is off.
    assert result["resting"] == "Hover"
    assert result["hint"] == "45\u00b0E at the centre \u00b7 Hover"
