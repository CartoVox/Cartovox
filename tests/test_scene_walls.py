"""Physical faces share a spine with sight, including after sheet transforms."""
import json
import math
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from world import map_objects as objects
from world.scene_walls import wall_geometry


GAPS = [{"kind": "door", "start": .1, "end": .2},
        {"kind": "window", "start": .7, "end": .8}]
ELBOW = [[0, 0], [10, 0], [10, 10]]
ARC = dict(centre=[2, 1], radius=17, start_deg=20, sweep_deg=360)


@pytest.mark.skipif(not shutil.which("node"), reason="Node required")
def test_wall_geometry_matches_the_editor():
    specs = [dict(line=ELBOW), dict(line=ELBOW, openings=GAPS),
             dict(line=ELBOW, rim=32, openings=GAPS),
             dict(arc=ARC), dict(arc=ARC, openings=GAPS),
             dict(arc={**ARC, "sweep_deg": -200}, rim=0),
             dict(line=[[0, 1], [0, 1], [1, 10], [2, 0], [-4, 1]], rim=9999)]
    for spec in specs:
        spec["thickness_ft"] = 1.6
    script = """const walls=require(process.argv[1]);
        console.log(JSON.stringify(JSON.parse(process.argv[2]).map(s=>walls.wallGeometry(s,1.5))));"""
    api = Path(__file__).parents[1] / "web" / "cartovox-walls.js"
    result = subprocess.check_output(["node", "-e", script, str(api), json.dumps(specs)])
    for spec, actual in zip(specs, json.loads(result), strict=True):
        expected = wall_geometry(spec, units_per_ft=1.5)
        for name in ("centreline", "polygons"):
            for a, b in zip(actual[name], expected[name], strict=True):
                np.testing.assert_allclose(a, b, atol=1e-8)


def test_mitres_rock_rims_arcs_and_openings():
    elbow = wall_geometry(dict(line=ELBOW, thickness_ft=2))
    np.testing.assert_allclose(elbow["polygons"][0], [[0, 1], [9, 1], [9, 10], [11, 10], [11, -1], [0, -1]])
    cave = wall_geometry(dict(line=ELBOW, thickness_ft=2, rim=0))
    assert cave["centreline"] == elbow["centreline"]
    assert len(set(y for x, y in cave["polygons"][0] if x < 6)) > 8
    tower = wall_geometry(dict(arc=ARC, thickness_ft=2))
    assert len(tower["centreline"][0]) == 181
    assert all(math.dist(p, ARC["centre"]) == pytest.approx(17) for p in tower["centreline"][0])
    gapped = wall_geometry(dict(line=ELBOW, thickness_ft=2, openings=GAPS))
    assert gapped["centreline"] == [[[0, 0], [2, 0]], [[4, 0], [10, 0], [10, 4]], [[10, 6], [10, 10]]]


def test_wall_cleaner_rejects_bad_dimensions_materials_and_overlapping_openings():
    item = dict(kind='path', id='a', points=[[-1, 0], [1, 0]], wall=dict(thickness_ft=1))
    for invalid in (dict(material='ground.grass'), dict(material='wall.missing'), dict(rim=True),
                    dict(openings=GAPS[::-1]), dict(openings=[GAPS[0]]*2), dict(thickness_ft=math.nan),
                    dict(thickness_ft=0), dict(openings=[dict(kind='door', start=0, end=1)])):
        with pytest.raises(ValueError):
            objects.clean_object({**item, 'wall': {**item['wall'], **invalid}}, set(), [])
    for invalid in (dict(kind='rectangle'), dict(points=[[1, 1], [1, 1]]), dict(points=[])):
        with pytest.raises(ValueError):
            objects.clean_object({**item, **invalid}, set(), [])


def test_scale_and_openings_follow_the_same_transformed_path_in_svg_and_sight():
    item = objects.clean_object(dict(kind='path', id='w', size=40, aspect=1.5, angle=90,
                                     points=[[-1, 0], [1, 0]], wall=dict(thickness_ft=2, openings=GAPS)), set(), [])
    appearance = dict(objects=[item], object_layers=objects.DEFAULT_LAYERS, assets=[],
                      scene=dict(columns=20, cell_size=5, unit='ft'))
    sight = objects.geometry(item, 1000, 1000)
    faces = objects.painted_paths(item, appearance, 1000, 1000)
    svg = ET.fromstring(objects.svg_document(appearance, 1000, 1000))
    polygons = svg.findall('.//{*}polygon')
    assert len(sight) == len(faces) == len(polygons) == 3
    for (line, _), (points, _), polygon in zip(sight, faces, polygons):
        assert np.ptp(points[:, 0]) == pytest.approx(20)
        assert np.ptp(points[:, 1]) == pytest.approx(np.ptp(line[:, 1]))
        np.testing.assert_allclose([[float(v) for v in p.split(',')] for p in polygon.get('points').split()], points)
