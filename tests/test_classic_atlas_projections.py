import json
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from world import atlas_projections, presentation
from world.projection import export_projection_image
from world.vector_map import Lens


PROJECTIONS = tuple(atlas_projections.EXTENTS)


@pytest.mark.parametrize("projection", PROJECTIONS)
def test_browser_and_python_share_projection_geometry(projection):
    if not shutil.which("node"):
        pytest.skip("Node is needed for projection parity")
    # Include the hemisphere's horizon, the Goode cuts and join, polar
    # points, and a fixture of arbitrary sky/ground reads across the sheet.
    ground = [(0, 0), (90, 0), (-90, 0), (0, 90), (-31, -45), (179.9, 3),
              (-40, 64), (-100, -70), (-20, -30), (80, -10), (160, 82),
              (32, 40.736611), (32, 40.736612), (55, -77), (179, -89.99)]
    sky_and_ground = [(x, y) for x in np.linspace(0, 1, 21) for y in np.linspace(0, 1, 17)]
    sky_and_ground.extend([(1.01, 0.5), (0.5, -0.01)])
    for drawn in (projection, presentation.meridian_id(projection, 23.75)):
        result = subprocess.run(["node", "-e", """
          const p = require('./web/map-projection.js');
          const {id, ground, sheet} = JSON.parse(process.argv[1]);
          process.stdout.write(JSON.stringify({
            aspect: p.describe(id).aspect,
            projected: ground.map(pair => p.toFraction(id, ...pair)),
            inverse: sheet.map(pair => p.fromFraction(id, ...pair)),
            cuts: ground.slice(1).map((pair, i) => p.tears(id, ...ground[i], ...pair)),
          }));
        """, json.dumps(dict(id=drawn, ground=ground, sheet=sky_and_ground))],
            check=True, capture_output=True, text=True)
        browser = json.loads(result.stdout)
        assert browser["aspect"] == pytest.approx(presentation.sheet_aspect(drawn))
        for (lon, lat), xy in zip(ground, browser["projected"]):
            fx, fy = presentation.forward_fraction(drawn, lon, lat)
            if not np.isfinite(fx):
                assert xy == {"x": None, "y": None}
                continue
            assert (xy["x"], xy["y"]) == pytest.approx((fx, fy), abs=2e-10)
            back_lon, back_lat, valid = presentation.inverse_fraction(drawn, fx, fy)
            assert valid, (drawn, lon, lat)
            assert back_lat == pytest.approx(lat, abs=2e-7)
            if abs(lat) < 89.999:
                assert presentation.wrap_longitude(back_lon - lon) == pytest.approx(0, abs=2e-5)
        for (x, y), row in zip(sky_and_ground, browser["inverse"]):
            lon, lat, valid = presentation.inverse_fraction(drawn, x, y)
            assert bool(valid) == (row is not None), (drawn, x, y)
            if valid:
                assert (row["lon"], row["lat"]) == pytest.approx((lon, lat), abs=2e-6)
        assert browser["cuts"] == presentation.seam_breaks(drawn, *np.asarray(ground).T).tolist()


@pytest.mark.parametrize("projection", PROJECTIONS)
def test_projection_export_keeps_transparent_sky_and_exact_frame(projection, tmp_path):
    source, target = tmp_path / "source.png", tmp_path / "made.png"
    Image.new("RGB", (240, 120), (249, 62, 31)).save(source)
    metadata = export_projection_image(str(source), str(target), projection=projection)
    with Image.open(target) as image:
        assert image.size == (240, round(240 / presentation.sheet_aspect(projection)))
        assert image.info["Projection"] == metadata["projection"]
        assert image.getpixel((0, 0))[3] == 0
        assert image.getpixel((image.width // 2, image.height // 2)) == (249, 62, 31, 255)


def test_goode_cuts_lines_and_areas_and_keeps_whole_label_boxes():
    projection = "goode-homolosine"
    lens = Lens(projection, 0, (0, 0, 1, 1), 0)
    lines = lens.sheet_lines(np.array([[-70, 50], [-10, 50]]))
    rings = lens.sheet_rings(np.array([[-70, 48], [-10, 48], [-10, 52], [-70, 52]]))
    assert len(lines) == len(rings) == 2
    assert len(lens.outline_rings()) == 6
    (west, east) = sorted(lines, key=lambda line: line[:, 0].min())
    x0, x1 = west[:, 0].max(), east[:, 0].min()
    assert x1 - x0 > 0.08
    y = west[0, 1]
    assert not presentation.inverse_fraction(projection, (x0 + x1) / 2, y)[2]
    assert not lens.whole((x0 - .01, y - .001, x1 + .01, y + .001))
    assert lens.whole((west[0, 0] + .01, y - .001, west[0, 0] + .02, y + .001))
    # A different lobe assignment across the equator is a continuous crossing.
    assert not presentation.crosses_cut(projection, -30, -1, -30, 1)
    # A cut can be reached before crossing the equator.
    assert presentation.crosses_cut(projection, -30, -5, 30, 1)


def test_orthographic_clips_to_the_visible_hemisphere():
    projection = presentation.meridian_id("orthographic", 135)
    lens = Lens(projection, 0, (0, 0, 1, 1), 0)
    line, = lens.sheet_lines(np.array([[135, 0], [-120, 0]]))
    assert line[0] == pytest.approx((.5, .5))
    assert line[-1] == pytest.approx((1, .5))
    assert not lens.visible(0, -120)
    assert not lens.whole((.98, .22, 1, .23))
    assert lens.whole((.46, .43, .54, .57))
