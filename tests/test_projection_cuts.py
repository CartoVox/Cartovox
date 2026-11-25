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
    # Nudged off the faces' edges, where the two lenses break a tie between
    # faces each its own way (both draw such a point where they say it is).
    lines = [(line[::4] + (0.0007, 0.0003)).tolist() for line in _lines()]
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
