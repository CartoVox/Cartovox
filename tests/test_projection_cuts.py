"""Lines on the interrupted World-map projections are parted at every cut.

The two butterflies and the icosahedron are cut into faces with sky
between them. A river, road, border, coast, current or name carried
through one of them point by point used to be broken only where it jumped
a tenth of the sheet, so a line stepping across a narrow gap (the V between
two of the icosahedron's top triangles, a Waterman notch) was drawn as a
straight stroke over the sky. Every drawn step must now stay on the world.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import textwrap
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world.presentation import (crosses_cut, forward_fraction, inverse_fraction,
                                polyhedral_shape, seam_breaks)

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
INTERRUPTED = ("cahill", "waterman", "icosahedron")
#: A drawn step longer than this share of the sheet is a stroke over the sky
#: unless it stays on one face.
LONG_STEP = 0.02


def _lines():
    """Lines in degrees (lon, lat) that cross every kind of cut: parallels
    through every lobe, meridians on and beside the folds, a ring round
    the pole and a diagonal across the whole sheet."""
    lines = []
    lon = np.linspace(-180.0, 180.0, 721)
    for lat in (-80.0, -60.0, -45.0, -30.0, -10.0, 0.5, 10.0, 30.0, 45.0, 60.0, 80.0):
        lines.append(np.column_stack([lon, np.full_like(lon, lat)]))
    lat = np.linspace(-89.0, 89.0, 357)
    for meridian in (-179.9, -90.2, -90.0, -45.0, -0.1, 0.0, 0.1, 45.0, 89.9, 90.0, 179.9):
        lines.append(np.column_stack([np.full_like(lat, meridian), lat]))
    angle = np.linspace(-180.0, 180.0, 721)
    lines.append(np.column_stack([angle, 84.0 + np.sin(np.radians(angle) * 3.0)]))
    lines.append(np.column_stack([np.linspace(-170.0, 170.0, 681), np.linspace(-70.0, 70.0, 681)]))
    return lines


def _assert_on_the_world(projection, pieces, solid=None):
    """No drawn step's middle is off the world, and no long step leaves
    its face (pieces in sheet fractions)."""
    checked = 0
    for piece in pieces:
        piece = np.asarray(piece, dtype=float)
        a, b = piece[:-1], piece[1:]
        middle = (a + b) / 2.0
        off = ~_near_world(projection, middle)
        assert not off.any(), (projection, middle[off][:3])
        length = np.hypot(*(b - a).T)
        long = length > LONG_STEP
        if long.any():
            faces = [_face_at(projection, p[long]) for p in (a, middle, b)]
            assert (faces[0] == faces[1]).all() and (faces[1] == faces[2]).all(), projection
        checked += len(a)
    assert checked > 1000


def _near_world(projection, xy, reach=0.0015):
    """Points on the world or within ``reach`` of the sheet of it: a chord
    between two close points of a line hugging a face's edge sags past the
    edge by a hair, which is not a stroke over the sky."""
    near = np.zeros(len(xy), dtype=bool)
    for dx, dy in ((0, 0), (reach, 0), (-reach, 0), (0, reach), (0, -reach)):
        _lon, _lat, valid = inverse_fraction(projection, xy[:, 0] + dx, xy[:, 1] + dy)
        near |= np.asarray(valid, dtype=bool)
    return near


def _face_at(projection, xy):
    lon, lat, _valid = inverse_fraction(projection, xy[:, 0], xy[:, 1])
    return polyhedral_shape(projection).face_index(lon, lat)


@pytest.mark.parametrize("projection", INTERRUPTED)
def test_the_cuts_are_found_where_the_old_jump_rule_missed_them(projection):
    missed = 0
    for line in _lines():
        breaks = seam_breaks(projection, line[:, 0], line[:, 1])
        fx, fy = forward_fraction(projection, line[:, 0], line[:, 1])
        old = (np.abs(np.diff(fx)) > 0.1) | (np.abs(np.diff(fy)) > 0.1)
        # Every jump the old rule saw is a cut; the cuts it did not see are
        # the strokes it drew over the sky.
        assert not (old & ~breaks).any()
        missed += int((breaks & ~old).sum())
    assert missed > 0


def test_steps_on_one_face_or_across_a_joined_fold_never_break():
    lon = np.linspace(-60.0, 60.0, 241)
    # Along the equator in the middle of the sheet: one piece on the
    # unbroken sheets and on Cahill's joined equatorial faces.
    for projection in ("cahill", "robinson", "equirectangular"):
        assert not seam_breaks(projection, lon, np.full_like(lon, 0.5)).any()
    # A small step along the joined fold at 45° E north of the equator.
    assert not crosses_cut("cahill", 44.99, 20.0, 45.01, 20.0)
    # A step across the date line is a cut of both butterflies; the
    # pole-up icosahedron has a top triangle centred on it.
    assert crosses_cut("cahill", 179.9, 30.0, -179.9, 30.0)
    assert crosses_cut("waterman", 179.9, 30.0, -179.9, 30.0)
    assert not crosses_cut("icosahedron", 179.9, 30.0, -179.9, 30.0)
    # Two of the icosahedron's top triangles, either side of a narrow V.
    assert crosses_cut("icosahedron", -1.0, 60.0, 1.0, 60.0) == crosses_cut(
        "icosahedron", 71.0, 60.0, 73.0, 60.0)
    assert crosses_cut("icosahedron", 71.0, 60.0, 73.0, 60.0)
    assert not crosses_cut("equal-earth", 71.0, 60.0, 73.0, 60.0)


@pytest.mark.parametrize("projection", INTERRUPTED)
def test_tile_lines_rivers_roads_borders_and_graticule_stay_on_the_lobes(projection):
    from world.map_tiles import _project_run
    source = SimpleNamespace(columns=720, rows=360)
    whole = {"width": 1.0, "height": 1.0, "x": 0, "y": 0, "clip_width": 1.0, "clip_height": 1.0}
    pieces = []
    for line in _lines():
        cells = np.column_stack([(line[:, 0] + 180.0) / 360.0 * 720.0,
                                 (90.0 - line[:, 1]) / 180.0 * 360.0])
        pieces.extend(_project_run(cells, projection, whole, source))
    _assert_on_the_world(projection, pieces)


@pytest.mark.parametrize("projection", INTERRUPTED)
def test_large_map_and_vector_lines_stay_on_the_lobes(projection):
    from world.vector_map import Lens
    lens = Lens(projection, 0.0, (0.0, 0.0, 1.0, 1.0), 1e-4)
    pieces = [piece for line in _lines() for piece in lens.sheet_lines(line)]
    _assert_on_the_world(projection, pieces)


@pytest.mark.parametrize("projection", INTERRUPTED)
def test_a_sharpened_window_breaks_its_lines_at_the_cuts(projection):
    from world.sharpen_projection import warp_paths
    # A window on the whole world, its lines in its flat pixels.
    extent = (90.0, -90.0, -180.0, 180.0)
    flat = (3600.0, 1800.0)
    paths = []
    for line in _lines():
        x = (line[:, 0] + 180.0) / 360.0 * flat[0]
        y = (90.0 - line[:, 1]) / 180.0 * flat[1]
        paths.append({"d": " ".join(f"{'M' if i == 0 else 'L'}{a:.3f},{b:.3f}"
                                    for i, (a, b) in enumerate(zip(x, y)))})
    size = (1000, 1000)
    out = warp_paths(paths, flat, extent, projection, 0.0, (0.0, 0.0, 1.0, 1.0), size)
    from world.sharpen_projection import _points
    pieces = [run / np.array(size, dtype=float) for path in out for run in _points(path["d"])]
    _assert_on_the_world(projection, pieces)


def test_a_turned_icosahedron_is_parted_at_its_own_cuts():
    from world.icosahedral import Icosahedron, turn_id, _rotation
    turn = turn_id(_rotation(np.array([0.3, 0.4, 0.866]) / np.linalg.norm([0.3, 0.4, 0.866]), 0.7))
    for line in _lines():
        breaks = seam_breaks(turn, line[:, 0], line[:, 1])
        fx, fy = forward_fraction(turn, line[:, 0], line[:, 1])
        step = np.hypot(np.diff(fx), np.diff(fy))
        # Away from the cuts every step is short; at them the line parts.
        assert (step[~breaks] < LONG_STEP).all()
    assert isinstance(Icosahedron().joined, np.ndarray)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_browser_lens_parts_lines_at_the_same_cuts():
    # Not nudged off the faces' edges: the meridians on the folds and the
    # date line are on them, and both lenses break those ties alike.
    lines = [line[::4].tolist() for line in _lines()]
    script = textwrap.dedent(f"""
      const projection = require({json.dumps((ROOT / 'web' / 'map-projection.js').as_posix())});
      const lines = {json.dumps(lines)};
      const out = {{}};
      for (const id of {json.dumps(list(INTERRUPTED))}) {{
        out[id] = lines.map(line => line.slice(1).map((p, k) =>
          projection.tears(id, line[k][0], line[k][1], p[0], p[1])));
      }}
      out.split = projection.splitStep('icosahedron', 50, 60, 100, 60);
      out.plain = projection.tears('robinson', 71, 60, 73, 60);
      process.stdout.write(JSON.stringify(out));
    """)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    found = json.loads(result.stdout)
    for projection in INTERRUPTED:
        for line, browser in zip(lines, found[projection]):
            line = np.asarray(line)
            python = seam_breaks(projection, line[:, 0], line[:, 1])
            assert browser == python.tolist(), projection
    # The step from 50° E to 100° E at 60° N leaves one top triangle for the
    # next at 72° E, drawn up to each triangle's edge.
    (before, after), = found["split"]
    assert before["lon"] == pytest.approx(72.0, abs=1e-5)
    assert after["lon"] == pytest.approx(72.0, abs=1e-5)
    assert found["plain"] is False


def _turned_id():
    from world.icosahedral import turn_id, _rotation
    pole = np.array([0.3, 0.4, 0.866])
    return turn_id(_rotation(pole / np.linalg.norm(pole), 0.7))


def _arc(a, b, count=17):
    """Points (unit vectors) along the great-circle arc from a to b."""
    t = np.linspace(0.0, 1.0, count)[:, None]
    angle = math.acos(float(np.clip(a @ b, -1.0, 1.0)))
    return (np.sin((1.0 - t) * angle) * a + np.sin(t * angle) * b) / math.sin(angle)


def _edge_points(projection):
    """Points in degrees exactly on the faces' edges and corners: along every
    edge of every face, the date line from both sides, the fold and notch
    meridians, the equator, the icosahedron's ring latitudes and the poles."""
    from world.icosahedral import RING_LAT, degrees
    solid = polyhedral_shape(projection)
    arcs = []
    for face in solid.faces:
        if hasattr(face, "corners"):
            corners = solid.unturn(face.corners)
        else:
            corners = np.asarray(face.vertices)
        for k in range(len(corners)):
            arcs.append(_arc(corners[k], corners[(k + 1) % len(corners)]))
    lon, lat = degrees(np.concatenate(arcs))
    points = list(zip(lon.tolist(), lat.tolist()))
    latitudes = np.linspace(-90.0, 90.0, 61).tolist()
    # The date line (both of its names), the butterflies' folds and notches
    # on the octants' meridians and their middles, and the icosahedron's
    # folds: the top row's at -144° + 72°k, the bottom row's at -180° + 72°k.
    meridians = {-180.0, 180.0, *(45.0 * k for k in range(-4, 4)),
                 *(-144.0 + 72.0 * k for k in range(5)), *(-180.0 + 72.0 * k for k in range(5))}
    for meridian in sorted(meridians):
        points += [(meridian, value) for value in latitudes]
    longitudes = np.linspace(-180.0, 180.0, 121).tolist()
    for parallel in (0.0, RING_LAT, -RING_LAT, 90.0, -90.0):
        points += [(value, parallel) for value in longitudes]
    # The middle band's edges cross the equator every 36°.
    points += [(-162.0 + 36.0 * k, 0.0) for k in range(10)]
    return points


def _browser_faces(points_by_id):
    script = textwrap.dedent(f"""
      const projection = require({json.dumps((ROOT / 'web' / 'map-projection.js').as_posix())});
      const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));
      const out = {{}};
      for (const id of Object.keys(data)) {{
        out[id] = data[id].map(([lon, lat]) => {{
          const at = projection.toFraction(id, lon, lat);
          return [projection.faceOf(id, lon, lat), at.x, at.y];
        }});
      }}
      process.stdout.write(JSON.stringify(out));
    """)
    result = subprocess.run([NODE, "-e", script], input=json.dumps(points_by_id),
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_point_on_an_edge_lands_on_the_same_face_in_both_lenses():
    ids = list(INTERRUPTED) + [_turned_id()]
    points = {projection: _edge_points(projection) for projection in ids}
    browser = _browser_faces(points)
    for projection in ids:
        degrees = np.asarray(points[projection])
        found = np.asarray(browser[projection], dtype=float)
        solid = polyhedral_shape(projection)
        faces = solid.face_index((degrees[:, 0] + 180.0) % 360.0 - 180.0, degrees[:, 1])
        assert (faces >= 0).all(), projection
        assert (faces == found[:, 0]).all(), (projection, degrees[faces != found[:, 0]][:5])
        fx, fy = forward_fraction(projection, degrees[:, 0], degrees[:, 1])
        assert np.abs(fx - found[:, 1]).max() < 1e-9, projection
        assert np.abs(fy - found[:, 2]).max() < 1e-9, projection


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_tie_between_faces_goes_to_the_lowest_numbered_face():
    from world.icosahedral import RING_LAT
    cases = {
        # The date line on the icosahedron's bottom row: faces 15 and 19,
        # which sit at the two ends of the sheet.
        "icosahedron": [(-180.0, -60.0), (180.0, -60.0), (0.0, 90.0), (0.0, -90.0),
                        (-144.0, RING_LAT), (-144.0, 60.0)],
        # The date line on Cahill's northern lobes, and the North Pole where
        # four faces meet.
        "cahill": [(180.0, 30.0), (-180.0, 30.0), (0.0, 90.0), (90.0, 0.0)],
        "waterman": [(180.0, 30.0), (-180.0, -30.0), (0.0, 90.0), (0.0, -90.0)],
    }
    browser = _browser_faces(cases)
    for projection, points in cases.items():
        solid = polyhedral_shape(projection)
        degrees = np.asarray(points)
        faces = solid.face_index((degrees[:, 0] + 180.0) % 360.0 - 180.0, degrees[:, 1])
        assert faces.tolist() == [int(row[0]) for row in browser[projection]], projection
        # Each point is on every face that claims it within the tie, and the
        # lowest of those is the one chosen.
        unit = np.stack([np.cos(np.radians(degrees[:, 1])) * np.cos(np.radians(degrees[:, 0])),
                         np.cos(np.radians(degrees[:, 1])) * np.sin(np.radians(degrees[:, 0])),
                         np.sin(np.radians(degrees[:, 1]))], axis=1)
        if projection == "icosahedron":
            closeness = unit @ solid.centres.T
            claims = closeness >= closeness.max(axis=1, keepdims=True) - 1e-9
        else:
            claims = np.stack([face.contains(unit) for face in solid.faces], axis=1)
        assert (claims.sum(axis=1) >= 2).all(), projection
        assert faces.tolist() == np.argmax(claims, axis=1).tolist(), projection
    assert browser["icosahedron"][0][0] == browser["icosahedron"][1][0] == 15
    assert browser["icosahedron"][2][0] == 0


def test_both_lenses_name_the_same_tie():
    from world.polyhedral import FACE_TIE
    source = (ROOT / "web" / "map-projection.js").read_text(encoding="utf-8")
    found = re.search(r"const FACE_TIE = ([0-9.e+-]+);", source)
    assert found and float(found.group(1)) == FACE_TIE


def _rings():
    """Filled areas in degrees (lon, lat) over every kind of cut: a band
    round each hemisphere's middle latitudes, boxes over the folds and the
    date line, and a cap round the North Pole."""
    def box(west, east, south, north):
        # Corners every 40° along the parallels, so a wide box is read the
        # way it is drawn and not the short way round.
        along = np.linspace(west, east, max(2, int(math.ceil((east - west) / 40.0)) + 1)).tolist()
        return ([[lon, south] for lon in along] + [[lon, north] for lon in reversed(along)])
    rings = [box(-170.0, 170.0, 20.0, 50.0), box(-170.0, 170.0, -55.0, -25.0)]
    for west in (-200.0, -110.0, -60.0, -20.0, 30.0, 60.0, 120.0, 160.0):
        rings.append(box(west, west + 50.0, -40.0, 75.0))
    rings.append([[lon, 78.0] for lon in range(-180, 180, 10)])
    return rings


def _run_overlay_builders(projection, lines, rings):
    """The Landmarks overlay's own path builders (web/world-exploration.js)
    run in node on a sheet one unit square, the lens set to ``projection``."""
    script = textwrap.dedent(f"""
      const lens = require({json.dumps((ROOT / 'web' / 'map-projection.js').as_posix())});
      const overlay = require({json.dumps((ROOT / 'web' / 'world-exploration.js').as_posix())});
      lens.setActive({json.dumps(projection)});
      const toFraction = (lat, lon) => lens.activeToFraction(lon, lat);
      const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));
      const runs = data.lines.flatMap(line => overlay.linePlateRuns(line, 1, 1, toFraction)
        .map(run => run.map(point => [point.x, point.y])));
      const pieces = data.rings.map(ring => overlay.ringPlatePieces(ring, 1, 1, toFraction));
      process.stdout.write(JSON.stringify({{ runs, pieces, active: lens.activeId() }}));
    """)
    result = subprocess.run([NODE, "-e", script], input=json.dumps({"lines": lines, "rings": rings}),
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _in_polygon(points, polygon):
    """Even-odd test of each point against one polygon (both sheet xy)."""
    x, y = points[:, 0][:, None], points[:, 1][:, None]
    ax, ay = polygon[:, 0][None, :], polygon[:, 1][None, :]
    bx, by = np.roll(polygon[:, 0], -1)[None, :], np.roll(polygon[:, 1], -1)[None, :]
    crosses = ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / np.where(by == ay, 1e-30, by - ay) + ax)
    return crosses.sum(axis=1) % 2 == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("projection", [*INTERRUPTED, "turned"])
def test_overlay_lines_and_areas_stay_on_the_lobes(projection):
    """Roads, sea lanes, walls and borders of the Landmarks overlay are
    parted at every cut; its filled areas are clipped to each face, never one
    ring spanning the gap between two lobes, and still cover their ground."""
    projection = _turned_id() if projection == "turned" else projection
    lines = [line[::2].tolist() for line in _lines()]
    # Sparse lines too: a step of many degrees across a cut, as a saved
    # route's corners are.
    lines += [[[-170.0, lat], [-60.0, lat], [50.0, lat], [170.0, lat]] for lat in (-70.0, 0.0, 40.0, 75.0)]
    rings = _rings()
    found = _run_overlay_builders(projection, lines, rings)
    assert found["active"] == projection
    _assert_on_the_world(projection, found["runs"])
    solid = polyhedral_shape(projection)
    for ring, pieces in zip(rings, found["pieces"]):
        assert pieces, (projection, ring)
        for piece in pieces:
            piece = np.asarray(piece, dtype=float)
            # Each piece is one face's: shrunk a hair toward its middle, every
            # corner reads back to the same face.
            middle = piece.mean(axis=0)
            inner = middle + (piece - middle) * 0.98
            lon, lat, valid = inverse_fraction(projection, inner[:, 0], inner[:, 1])
            assert valid.all(), projection
            assert len(set(solid.face_index(lon, lat).tolist())) == 1, projection
        # The pieces still cover the area: ground inside the ring lands in one.
        west, east = min(p[0] for p in ring), max(p[0] for p in ring)
        south, north = min(p[1] for p in ring), max(p[1] for p in ring)
        if ring[0][1] == ring[1][1] == 78.0:
            continue
        # Off the fold meridians, where two pieces share an edge.
        grid_lon, grid_lat = np.meshgrid(np.linspace(west + 1.37, east - 1.0, 23),
                                         np.linspace(south + 1.0, north - 1.0, 11))
        fx, fy = forward_fraction(projection, grid_lon.ravel(), grid_lat.ravel())
        inside = np.zeros(fx.size, dtype=bool)
        for piece in pieces:
            inside |= _in_polygon(np.column_stack([fx, fy]), np.asarray(piece, dtype=float))
        assert inside.mean() > 0.99, (projection, ring, inside.mean())


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_annotation_and_measurement_shapes_are_clipped_at_the_cuts():
    """Shared builders other overlays draw through: an annotation area
    (map-annotations.js ringRuns) and geographic segments drawn through
    latLonToPoint (map-geometry.js splitAtAntimeridian) part at the cuts."""
    script = textwrap.dedent(f"""
      const lens = require({json.dumps((ROOT / 'web' / 'map-projection.js').as_posix())});
      const marks = require({json.dumps((ROOT / 'web' / 'map-annotations.js').as_posix())});
      const geometry = require({json.dumps((ROOT / 'web' / 'map-geometry.js').as_posix())});
      const out = {{}};
      for (const id of {json.dumps(list(INTERRUPTED))}) {{
        lens.setActive(id);
        const area = marks.ringRuns([[-120, 10], [100, 10], [100, 60], [-120, 60]])
          .map(run => run.map(p => [p.x / marks.PLATE_WIDTH, p.y / marks.PLATE_HEIGHT]));
        const line = geometry.greatCircleSegments([{{lat: 50, lon: -150}}, {{lat: 55, lon: 150}}], 2)
          .map(run => run.map(p => {{ const f = lens.activeToFraction(p.lon, p.lat); return [f.x, f.y]; }}));
        out[id] = {{ area, line }};
      }}
      lens.setActive('equirectangular');
      out.plain = geometry.splitAtAntimeridian([{{lat: 0, lon: 10}}, {{lat: 0, lon: 20}}]).length;
      process.stdout.write(JSON.stringify(out));
    """)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    found = json.loads(result.stdout)
    for projection in INTERRUPTED:
        solid = polyhedral_shape(projection)
        assert len(found[projection]["area"]) > 1, projection
        for piece in found[projection]["area"]:
            piece = np.asarray(piece, dtype=float)
            middle = piece.mean(axis=0)
            inner = middle + (piece - middle) * 0.98
            lon, lat, valid = inverse_fraction(projection, inner[:, 0], inner[:, 1])
            assert valid.all() and len(set(solid.face_index(lon, lat).tolist())) == 1, projection
        _assert_on_the_world(projection, found[projection]["line"] * 200)
    assert found["plain"] == 1


def _name_script(body):
    return textwrap.dedent(f"""
      const lens = require({json.dumps((ROOT / 'web' / 'map-projection.js').as_posix())});
      const names = require({json.dumps((ROOT / 'web' / 'map-names.js').as_posix())});
      const W = 2000, H = 1000;
      const out = {{}};
    """) + textwrap.dedent(body) + "\nprocess.stdout.write(JSON.stringify(out));"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_name_over_a_gap_is_parted_and_stepped_onto_one_lobe():
    """A straight name whose letters straddle the V between two of the
    icosahedron's top triangles, or a Waterman notch, is parted even where a
    letter falls in the gap itself (it reads no ground there); it steps onto
    one lobe nearby or is left out, never drawn across."""
    script = _name_script("""
      for (const id of ['icosahedron', 'waterman', 'cahill']) {
        lens.setActive(id);
        const ground = (x, y) => lens.activeFromFraction(x / W, y / H);
        const parted = names.partedOn(lens, ground);
        // Letters 12 px apart along a row, centred on each sheet's gaps.
        const rows = [];
        for (let gy = 0.05; gy < 0.95; gy += 0.01) {
          for (let gx = 0.05; gx < 0.95; gx += 0.01) {
            const glyphs = Array.from({ length: 9 }, (_, i) => ({ ch: 'N', x: (gx * W) + (i - 4) * 12, y: gy * H, advance: 12 }));
            const shape = { size: 12, glyphs, boxes: [] };
            const onEnds = ground(glyphs[0].x, glyphs[0].y) && ground(glyphs[8].x, glyphs[8].y);
            if (!onEnds || !names.broken(shape, parted)) continue;
            const stepped = names.stepClear(shape, parted);
            rows.push({ glyphs: glyphs.map(g => [g.x / W, g.y / H]),
              stepped: stepped ? stepped.glyphs.map(g => [g.x / W, g.y / H]) : null,
              steppedBroken: stepped ? names.broken(stepped, parted) : null });
          }
        }
        out[id] = rows;
      }
      lens.setActive('robinson');
      out.plain = names.partedOn(lens, () => null);
    """)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    found = json.loads(result.stdout)
    assert found["plain"] is None
    for projection in ("icosahedron", "waterman", "cahill"):
        rows = found[projection]
        # The gaps exist on every sheet, and names with both ends on the
        # world are caught across them.
        assert rows, projection
        gap_letters = 0
        stepped = 0
        for row in rows:
            letters = np.asarray(row["glyphs"], dtype=float)
            _lon, _lat, valid = inverse_fraction(projection, letters[:, 0], letters[:, 1])
            gap_letters += int((~valid).any())
            if row["stepped"] is not None:
                stepped += 1
                assert row["steppedBroken"] is False
                moved = np.asarray(row["stepped"], dtype=float)
                lon, lat, valid = inverse_fraction(projection, moved[:, 0], moved[:, 1])
                assert valid.all(), projection
                assert not seam_breaks(projection, lon, lat).any(), projection
        # The old rule passed a name whose letters fell in the gap itself.
        assert gap_letters > 0, projection
        assert stepped > 0, projection


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_name_set_along_a_line_reads_upright_on_every_lobe():
    """A name whose letters run leftward on a turned lobe (Michinushi on
    the butterflies and the icosahedron) is set along its line from the
    other end, so its baseline runs within (-90°, 90°]."""
    script = _name_script("""
      const ids = ['cahill', 'waterman', 'icosahedron'];
      for (const id of ids) {
        lens.setActive(id);
        const rows = [];
        for (let lon = -175; lon < 175; lon += 25) {
          for (const lat of [-60, -35, -10, 10, 35, 60]) {
            const glyphs = Array.from({ length: 8 }, (_, i) => {
              const f = lens.activeToFraction(lon + i * 1.2, lat);
              return { ch: 'M', x: f.x * W, y: f.y * H, advance: 10 };
            });
            const d = names.namePath({ size: 10, glyphs }, 1, 0);
            // The letters' own points, in the order the line runs through them.
            const xy = [...d.matchAll(/Q (-?[0-9.]+) (-?[0-9.]+)/g)].map(m => [Number(m[1]), Number(m[2])]);
            rows.push({ first: glyphs[0].x, last: glyphs[7].x, from: xy[0], to: xy[xy.length - 1] });
          }
        }
        out[id] = rows;
      }
    """)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    found = json.loads(result.stdout)
    for projection, rows in found.items():
        leftward = [row for row in rows if row["last"] < row["first"]]
        # Turned lobes run some names leftward on every one of these sheets.
        assert leftward, projection
        for row in rows:
            dx = row["to"][0] - row["from"][0]
            dy = row["to"][1] - row["from"][1]
            angle = math.degrees(math.atan2(dy, dx))
            assert -90.0 < angle <= 90.0, (projection, row)


@pytest.mark.parametrize("projection", [*INTERRUPTED, "turned"])
def test_server_projected_names_read_upright(projection):
    """A large-map export carries each letter through the projection
    (world/large_maps._projected_glyphs): a name on a turned lobe is set
    again from its other end, its run within (-90°, 90°] and its letters
    in reading order."""
    from world.large_maps import _projected_glyphs
    projection = _turned_id() if projection == "turned" else projection
    frame = SimpleNamespace(projection=projection,
                            forward_km=lambda lat, lon: forward_fraction(projection, lon, lat))
    layout = SimpleNamespace(frame=frame, px=lambda plane: plane * np.array([2000.0, 1000.0]))
    shape = (360, 720)
    cell = 4.0
    flipped = 0
    for lon in range(-175, 175, 25):
        for lat in (-60, -35, -10, 10, 35, 60):
            col = (lon + 180.0) / 360.0 * shape[1]
            row = (90.0 - lat) / 180.0 * shape[0]
            glyphs = [(ch, (col + i * 1.2) * cell, row * cell, 0.0, 10.0) for i, ch in enumerate("MICHINU")]
            fx, _fy = forward_fraction(projection, lon + np.arange(7) * 0.6, np.full(7, float(lat)))
            placed = _projected_glyphs(glyphs, cell, shape, layout, 10.0)
            if placed is None:
                continue
            flipped += int(fx[-1] < fx[0])
            assert [g[0] for g in placed] == list("MICHINU")
            # The run is upright end to end; a letter on a near-upright run
            # may lean a hair past it with the line's own curve.
            chord = math.degrees(math.atan2(-(placed[-1][2] - placed[0][2]), placed[-1][1] - placed[0][1]))
            assert -90.0 < chord <= 90.0, (projection, lon, lat, chord)
            for _ch, _x, _y, angle, _advance in placed:
                assert -95.0 < angle <= 95.0, (projection, lon, lat, angle)
    # The butterflies' lobes are turned; the pole-up icosahedron's faces
    # all keep east rightward.
    if projection in ("cahill", "waterman"):
        assert flipped, projection


@pytest.mark.parametrize("projection", INTERRUPTED)
def test_vector_export_names_stand_on_one_lobe(projection):
    """The SVG/PDF export's names are only set where their box stands on one
    piece of the sheet (world/vector_map Lens.whole)."""
    from world.vector_map import Lens
    lens = Lens(projection, 0.0, (0.0, 0.0, 1000.0, 500.0), 1e-4)
    whole = parted = 0
    for y in np.linspace(20.0, 480.0, 47):
        for x in np.linspace(20.0, 940.0, 93):
            box = (x, y - 6.0, x + 60.0, y + 3.0)
            # Read finer than the export reads it, along the name's middle.
            xs = np.linspace(box[0], box[2], 121)
            lon, lat, valid = inverse_fraction(projection, xs / 1000.0, np.full_like(xs, (y - 1.5) / 500.0))
            if lens.whole(box):
                whole += 1
                assert valid.all(), (projection, box)
                assert not seam_breaks(projection, lon, lat).any(), (projection, box)
            elif valid[0] and valid[-1] and not valid.all():
                parted += 1
    # Names are set across most of each sheet, and refused where both ends
    # stand on the world with a gap between.
    assert whole > 500 and parted, (projection, whole, parted)
    plain = Lens("robinson", 0.0, (0.0, 0.0, 1000.0, 500.0), 1e-4)
    assert plain.whole((0.0, 0.0, 1000.0, 500.0))
