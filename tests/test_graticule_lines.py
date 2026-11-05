"""The World map grid's marked lines (Delta V14 tester: "i cant tell where my
polar circle is cus theres no way to draw a specific latitude line").

The world's own parallels come from the tilt its seasons see; the author's
own lines are kept in presentation.json, so they survive a reopen, a backup
and an upgrade, and marking one leaves every map and bound atlas as it was.
The browser half (spacing, thinning, tracing through each projection) is
held in node.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from world import presentation
from world.atlas_freshness import binding_fingerprint
from world.manifest import atomic_write_json

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

LINE = {"id": "line-a", "axis": "lat", "value": 45, "name": "Mid-latitudes", "colour": "blue", "shown": True}


def test_the_tropics_and_polar_circles_follow_the_tilt():
    rows = presentation.special_parallels(23.44)
    assert rows == [{"kind": "equator", "lat": 0.0},
                    {"kind": "tropic", "lat": 23.44}, {"kind": "tropic", "lat": -23.44},
                    {"kind": "polar", "lat": 66.56}, {"kind": "polar", "lat": -66.56}]
    # A planet turned over has the seasons of its folded tilt.
    assert [row["lat"] for row in presentation.special_parallels(97)] == [0.0, 83.0, -83.0, 7.0, -7.0]
    # No tilt, no tropics and no polar circles: only the equator.
    assert presentation.special_parallels(0) == [{"kind": "equator", "lat": 0.0}]


def test_a_world_reads_its_tilt_from_its_settings(tmp_path):
    atomic_write_json(str(tmp_path / "world_config.json"), {"axial_tilt_deg": 32})
    sky = presentation.world_parallels(str(tmp_path))
    assert sky["tilt_deg"] == 32.0
    assert {row["lat"] for row in sky["rows"] if row["kind"] == "polar"} == {58.0, -58.0}


def test_lines_round_trip_and_an_empty_set_writes_nothing(tmp_path):
    world = str(tmp_path)
    saved = presentation.save_presentation(world, {"graticule": {"parallels": True, "lines": [LINE]}})
    assert saved["graticule"] == {"parallels": True, "lines": [{**LINE, "value": 45.0}]}
    assert presentation.load_presentation(world)["graticule"] == saved["graticule"]
    # A projection change keeps them.
    presentation.save_presentation(world, {"projection": "robinson"})
    assert presentation.load_presentation(world)["graticule"] == saved["graticule"]
    presentation.save_presentation(world, {"graticule": {"parallels": False, "lines": []}})
    on_disk = json.loads((tmp_path / "presentation.json").read_text())
    assert "graticule" not in on_disk and "graticule" not in presentation.load_presentation(world)


@pytest.mark.parametrize("bad", [
    {"lines": [{**LINE, "value": 95}]},
    {"lines": [{**LINE, "axis": "lon", "value": 181}]},
    {"lines": [{**LINE, "colour": "#ff0000"}]},
    {"lines": [{**LINE, "value": True}]},
    {"lines": [LINE, LINE]},
    {"lines": [{**LINE, "id": f"l{k}"} for k in range(41)]},
    {"parallels": "yes"},
])
def test_a_bad_line_is_refused_with_a_reason(bad):
    with pytest.raises(ValueError):
        presentation.clean_graticule(bad)


def test_a_damaged_saved_line_is_dropped_and_the_rest_kept(tmp_path):
    atomic_write_json(str(tmp_path / "presentation.json"), {"graticule": {
        "parallels": False, "lines": [LINE, {**LINE, "id": "broken", "value": "north"}]}})
    assert presentation.load_presentation(str(tmp_path))["graticule"]["lines"] == [{**LINE, "value": 45.0}]


def test_the_route_saves_the_set_and_refuses_a_bad_one(tmp_path):
    from studio_routes.world_mutations import patch_presentation
    good = patch_presentation("w", str(tmp_path), {"graticule": {"parallels": True, "lines": [LINE]}}, {})
    assert good.status == 200
    assert good.body["graticule"]["lines"][0]["name"] == "Mid-latitudes"
    bad = patch_presentation("w", str(tmp_path), {"graticule": {"lines": [{**LINE, "value": 120}]}}, {})
    assert bad.status == 400
    assert presentation.load_presentation(str(tmp_path))["graticule"]["lines"][0]["value"] == 45.0


def test_exports_draw_the_parallels_and_the_shown_lines(tmp_path):
    atomic_write_json(str(tmp_path / "world_config.json"), {"axial_tilt_deg": 23.4})
    presentation.save_presentation(str(tmp_path), {"graticule": {"parallels": True, "lines": [
        LINE, {**LINE, "id": "hidden", "shown": False}, {**LINE, "id": "meridian", "axis": "lon", "value": -45,
                                                         "name": "", "colour": "red"}]}})
    rows = presentation.marked_lines(str(tmp_path))
    names = [row["name"] for row in rows]
    assert names == ["Equator", "Tropic 23.4° N", "Tropic 23.4° S", "Polar circle 66.6° N",
                     "Polar circle 66.6° S", "Mid-latitudes", ""]
    assert rows[-1]["axis"] == "lon" and rows[-1]["ink"] == presentation.MARKED_LINE_INKS["red"]


def test_marking_a_line_leaves_a_bound_atlas_and_the_maps_current(tmp_path):
    world = str(tmp_path)
    presentation.save_presentation(world, {"projection": "robinson"})
    before = (binding_fingerprint(world, []), presentation.appearance_revision(world))
    presentation.save_presentation(world, {"graticule": {"parallels": True, "lines": [LINE]}})
    assert (binding_fingerprint(world, []), presentation.appearance_revision(world)) == before


def _node(body):
    source = textwrap.dedent(f"""
      const extras = require({json.dumps((WEB / 'map-extras.js').as_posix())});
      const projection = require({json.dumps((WEB / 'map-projection.js').as_posix())});
      {body}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_fine_lines_thin_when_they_would_crowd():
    result = _node("""
      const fit = (chosen, ppd) => extras.fittedSpacing(chosen, ppd);
      process.stdout.write(JSON.stringify({
        close: fit('1', 10), crowded: fit('1', 2.8), wide: fit('2', 0.5), coarse: fit('30', 0.1),
        majors: [1, 2, 5, 10, 30].map(extras.majorSpacing),
        labels: [extras.labelSpacing(1, 100), extras.labelSpacing(1, 2.8), extras.labelSpacing(10, 2.8)],
        text: [extras.degreesText('lat', 66.56, 1), extras.degreesText('lon', -45), extras.degreesText('lat', 0)],
      }));
    """)
    assert result["close"] == {"step": 1, "thinned": False}
    # A whole world 1,000 px across: 1° lines are under 3 px apart.
    assert result["crowded"] == {"step": 5, "thinned": True}
    assert result["wide"] == {"step": 15, "thinned": True}
    assert result["coarse"] == {"step": 30, "thinned": False}
    assert result["majors"] == [10, 10, 10, 0, 0]
    assert result["labels"] == [1, 30, 30]
    assert result["text"] == ["66.6° N", "45° W", "0°"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_marked_lines_trace_through_every_projection():
    result = _node("""
      const presentationValue = { parallels: { tilt_deg: 23.44, rows: [{ kind: 'equator', lat: 0 },
          { kind: 'tropic', lat: 23.44 }, { kind: 'polar', lat: 66.56 }] },
        graticule: { parallels: true, lines: [
          { id: 'a', axis: 'lat', value: 45, name: '', colour: 'blue', shown: true },
          { id: 'b', axis: 'lon', value: -45, name: 'Sea road', colour: 'red', shown: true },
          { id: 'c', axis: 'lat', value: -10, name: 'Hidden', colour: 'red', shown: false }] } };
      const marked = extras.markedLines(presentationValue);
      const out = { names: marked.map(row => row.name), inks: marked.map(row => row.ink), drawn: {} };
      for (const id of ['equirectangular', 'equal-earth', 'robinson', 'mercator', 'gott', 'cahill', 'icosahedron']) {
        projection.setActive(id); projection.setCentre(0);
        out.drawn[id] = marked.map(row => {
          const d = extras.sheetLine(row.axis, row.value, projection);
          const nums = (d.match(/-?[0-9.]+/g) || []).map(Number);
          return nums.length > 4 && nums.every(n => n >= -0.5 && n <= 1000.5);
        });
      }
      projection.setActive('equirectangular'); projection.setCentre(0);
      out.plain = extras.sheetLine('lat', 45, null).startsWith('M 0.0 125.0');
      out.seam = (extras.sheetLine('lon', 180, null).match(/M/g) || []).length;
      const fine = extras.gridLines('square', '1', 6371, null);
      out.fineMajor = (fine.major.match(/M/g) || []).length;
      projection.setActive('icosahedron');
      out.polyhedralMajor = Boolean(extras.projectedGraticule(2, projection, 10).major);
      process.stdout.write(JSON.stringify(out));
    """)
    assert result["names"] == ["Equator", "Tropic 23.4° N", "Polar circle 66.6° N", "45° N", "Sea road"]
    assert result["inks"][-1] == "#ff6b6b"
    for projection_id, drawn in result["drawn"].items():
        assert all(drawn), projection_id
    assert result["plain"] is True
    assert result["seam"] == 2, "a meridian on the seam is both edges of the sheet"
    # 1° squares on the plain sheet: a heavier line every 10°, 35 meridians
    # and 17 parallels, besides the equator and prime meridian already heavy.
    assert result["fineMajor"] == 2 + 34 + 16
    assert result["polyhedralMajor"] is True
