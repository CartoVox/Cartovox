"""A disc's face as the browser draws whole-world pictures on it: the square,
its rim, and what a line or an area does at it (web/continent-maps.js
``discSheet``, web/map-annotations.js ``discProjector``), the Chronicle's
plate and the time strip on it."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

#: A disc 3,000 km across on a globe of 1,307.585 km: its rim is 70 degrees
#: from the hub. With two faces the back is the other cap.
SETUP = """
const maps = require('./continent-maps.js');
const marks = require('./map-annotations.js');
const {discSheet, discPlane} = maps;
const one = {rim_km: 1500, globe_radius_km: 1307.585, rim_deg: 70};
const two = {...one, faces: 'two'};
const rim = 90 - 2 * Math.asin(1500 / (2 * 1307.585)) * 180 / Math.PI;
const round = value => Math.round(value * 1e4) / 1e4;
"""


def run(script):
    done = subprocess.run([NODE, "-e", SETUP + "process.stdout.write(JSON.stringify((() => {" + script + "})()))"],
                          capture_output=True, text=True, timeout=60, cwd=WEB)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_place_and_its_fraction_of_the_square_agree_on_both_faces():
    back, hub, past, other = run("""
      const back = {...two, face: 'back'};
      const at = discSheet.toFraction(back, -60, 40);
      const place = discSheet.fromFraction(back, at.x, at.y);
      return [[round(place.lat), round(place.lon)], discSheet.toFraction(one, 90, 0),
        [discSheet.toFraction(one, rim - 1, 10), discSheet.fromFraction(one, 0.02, 0.5), discSheet.faceOf(one, rim - 1, 0)],
        [discSheet.faceOf(two, 60, 0), discSheet.faceOf(two, -60, 0), discSheet.faceOf(two, 0, 0)]];
    """)
    assert back == [-60, 40]
    assert hub == {"x": 0.5, "y": 0.5}
    assert past == [None, None, None], "nothing is past the rim"
    assert other == ["front", "back", None], "the band between the caps is on neither"


def test_a_line_ends_on_the_rim_at_one_place_on_both_faces():
    front, back, hubward, outside = run("""
      const reach = run => run.map(at => round(discPlane.reading({...two, face: at.lat < 0 ? 'back' : 'front'}, at.lat, at.lon).distance_km));
      const line = [[0, 80], [0, 50], [0, -50], [0, -80]];
      const runs = face => discSheet.lineRuns({...two, face}, line).map(reach);
      return [runs('front'), runs('back'),
        discSheet.lineRuns(one, [[30, 0], [30, 80], [40, 80], [40, 0]]).map(run => run.length),
        discSheet.lineRuns({...two, face: 'back'}, [[0, 80], [90, 70], [180, 60]])];
    """)
    assert [len(run) for run in front] == [3] and front[0][-1] == pytest.approx(1500, abs=0.01)
    assert [len(run) for run in back] == [3] and back[0][0] == pytest.approx(1500, abs=0.01)
    assert hubward == [4], "in over the rim, across, and out again"
    assert outside == [], "a line of the front crosses no part of the back"


def test_marks_on_a_disc_stop_at_its_rim_and_leave_no_corner_marks():
    point, past, area, width = run("""
      const project = marks.discProjector(discSheet, one, 720);
      const wide = [[0, 60], [90, 60], [90, -60], [0, -60]];
      const pieces = marks.ringRuns(wide, project);
      const reach = pieces.flat().map(at => Math.hypot(at.x - 360, at.y - 360));
      return [marks.pointMarkup ? project(0, 90) : null, project(0, rim - 5), Math.max(...reach), project.width];
    """)
    assert point == {"x": 360, "y": 360} and past is None and width == 720
    assert area == pytest.approx(720 / 1.06 / 2, abs=0.01)


def test_a_ringworlds_sheet_has_its_own_length():
    assert run("""
      const project = marks.sheetProjector(1110, 185);
      return [project(-180, 90), project(180, -90), marks.segments([[-60, 0], [0, 0], [60, 0]], project).length];
    """) == [{"x": 0, "y": 0}, {"x": 1110, "y": 185}, 1]


def test_the_open_world_is_a_disc_only_when_its_own_map_is_built():
    assert run("""
      const world = disc => ({id: 'w', region_world: {built: true, disc}});
      const showing = {disc: () => ({...two, face: 'back'})};
      return [discSheet.of(world(two), showing).disc.face, discSheet.of(world(two), null).disc.face,
        discSheet.of(world(one), showing).disc.face ?? null, discSheet.of({id: 'w'}, showing),
        discSheet.of({id: 'w', region_world: {built: false, disc: one}}), discSheet.named(showing), discSheet.named(null)];
    """) == ["back", "front", None, None, None, {"face": "back"}, {}]
