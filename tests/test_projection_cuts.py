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
