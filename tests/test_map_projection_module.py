"""The browser's projection lens, and the overlays that look through it."""
from __future__ import annotations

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
    index = (WEB / "index.html").read_text(encoding="utf-8")
    lens = index.index('src="map-projection.js"')
    for name in ("map-annotations.js", "map-geometry.js", "map-extras.js", "map-catalog.js",
                 "map-hover-reading.js"):
        assert lens < index.index(f'src="{name}"'), name
    assert 'id="map-projection-select"' in index and 'id="header-map-projection"' in index
    for option in ("equirectangular", "equal-earth", "robinson", "mollweide", "gott"):
        assert index.count(f'<option value="{option}"') >= 2, option
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "mapProjectionSelect: document.getElementById('map-projection-select')" in app
    assert "mapProjectionSelect: elements.mapProjectionSelect" in app
    catalog = (WEB / "map-catalog.js").read_text(encoding="utf-8")
    assert "AtlasMapProjection?.setActive?.(view?.projection?.id" in catalog
    assert "/presentation`" in catalog and "method: 'PATCH'" in catalog
    controls = (WEB / "create-generation-controls.js").read_text(encoding="utf-8")
    assert "projection: node('header-map-projection')?.value" in controls
    assert "mapProjection" in controls
