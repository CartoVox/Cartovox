"""The polyhedral (icosahedron) projection: Snyder's equal-area faces on the
Traveller net.

What is held: a point goes to the sheet and comes back; the twenty faces
tile the sheet with no gap and no overlap and cover the globe once; every
world cell has exactly one face; a point on a shared edge lands at the same
place from both faces (and at matching places along a cut edge, so the
folded sheet closes); areas are true and angles bend no more than Snyder's
bound; the browser's copy agrees with this one.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world import icosahedral as ico
from world.presentation import forward_fraction, inverse_fraction, sheet_aspect

ROOT = Path(__file__).resolve().parents[1]


def _sphere(count, seed=1):
    points = np.random.default_rng(seed).normal(size=(count, 3))
    return points / np.linalg.norm(points, axis=1, keepdims=True)


def _side():
    """A face edge on the unit sphere's equal-area sheet."""
    return 2.0 * math.sqrt(3.0) * ico._geometry()[2]


def test_lon_lat_to_face_xy_and_back():
    solid = ico.pole_up()
    lon, lat = ico.degrees(_sphere(50000))
    x, y, faces = solid.forward_net(lon, lat)
    back_lon, back_lat, valid = solid.inverse_net(x, y)
    assert valid.all()
    east = (back_lon - lon + 180.0) % 360.0 - 180.0
    assert np.abs(east * np.cos(np.radians(lat))).max() < 1e-7
    assert np.abs(back_lat - lat).max() < 1e-7
    # Through the presentation's sheet fractions too, as every view is warped.
    fx, fy = forward_fraction("icosahedron", lon[:2000], lat[:2000])
    again_lon, again_lat, ok = inverse_fraction("icosahedron", fx, fy)
    assert ok.all() and np.abs(again_lat - lat[:2000]).max() < 1e-7
    assert sheet_aspect("icosahedron") == pytest.approx(5.5 / (1.5 * math.sqrt(3.0)))


def test_the_net_is_the_traveller_strip_five_ten_five():
    solid = ico.pole_up()
    tops = sorted(round(face.net[:, 1].max() / ico.ROW, 6) for face in solid.faces)
    bottoms = sorted(round(face.net[:, 1].min() / ico.ROW, 6) for face in solid.faces)
    assert tops.count(3.0) == 5 and bottoms.count(0.0) == 5
    middle = [face for face in solid.faces
              if face.net[:, 1].min() == pytest.approx(ico.ROW) and face.net[:, 1].max() == pytest.approx(2 * ico.ROW)]
    assert len(middle) == 10
    # The poles are corners: the North Pole is the apex of the five top faces.
    x, y, _faces = solid.forward_net([0.0, 90.0, -45.0], [90.0, 90.0, -90.0])
    assert y[0] == pytest.approx(3 * ico.ROW) and y[2] == pytest.approx(0.0)
    edges = solid.edges()
    assert len(edges) == 30 and sum(row["joined"] for row in edges) == 19


def test_faces_tile_the_sheet_with_no_gap_or_overlap():
    solid = ico.pole_up()
    # No two faces hold the same triangle of the lattice, and together their
    # flat areas are the globe's area.
    assert len(solid.cells) == 20
    def flat(face):
        (ax, ay), (bx, by), (cx, cy) = face.net
        return 0.5 * abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax))
    flat_area = sum(flat(face) for face in solid.faces)
    assert flat_area * _side() ** 2 == pytest.approx(4.0 * math.pi)
    # Every point strictly inside the net's outline is on exactly one face.
    rng = np.random.default_rng(4)
    x = rng.uniform(ico.NET_LEFT, ico.NET_RIGHT, 40000)
    y = rng.uniform(0.0, ico.NET_TOP, 40000)

    def inside(face, strict):
        sides = []
        for k in range(3):
            a, b = face.net[k], face.net[(k + 1) % 3]
            sides.append((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]))
        sides = np.asarray(sides)
        return (sides > 1e-9).all(axis=0) if strict else (sides >= -1e-9).all(axis=0)

    count = sum(inside(face, strict=True).astype(int) for face in solid.faces)
    assert count.max() == 1
    on_any = sum(inside(face, strict=False).astype(int) for face in solid.faces) > 0
    _lon, _lat, valid = solid.inverse_net(x, y)
    assert (valid == on_any).mean() > 0.9995     # differs only on the outline itself


def test_every_world_cell_lands_on_exactly_one_face():
    solid = ico.pole_up()
    rows, columns = 180, 360
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon = -180.0 + (np.arange(columns) + 0.5) * 360.0 / columns
    lon2, lat2 = np.meshgrid(lon, lat)
    points = ico.cartesian(lon2, lat2)
    faces = solid.face_of(points)
    strictly = np.stack([np.all(points @ face.normals.T > 1e-12, axis=1) for face in solid.faces], axis=1)
    on_edge = ~strictly.any(axis=1)
    # Off the edges a cell is inside one face only, and it is that one.
    assert (strictly.sum(axis=1)[~on_edge] == 1).all()
    assert (np.argmax(strictly[~on_edge], axis=1) == faces[~on_edge]).all()
    assert np.bincount(faces, minlength=20).min() > 0
    # Every face's share of the cells is its share of the globe: a twentieth.
    weights = np.cos(np.radians(lat2)).ravel()
    shares = np.bincount(faces, weights=weights, minlength=20) / weights.sum()
    assert np.abs(shares - 0.05).max() < 0.003


def test_seams_match_across_every_edge():
    solid = ico.pole_up()
    corners = ico._vertices()
    t = np.linspace(0.02, 0.98, 25)
    for row in solid.edges():
        a, b = (corners[name] for name in row["corners"])
        angle = math.acos(float(a @ b))
        points = (np.sin((1 - t) * angle)[:, None] * a + np.sin(t * angle)[:, None] * b) / math.sin(angle)
        (fa, a0, a1), (fb, b0, b1) = row["sides"]
        on_a = solid.faces[fa].to_net(points)
        on_b = solid.faces[fb].to_net(points)
        # Each copy of the edge holds the points in order at the same
        # fractions along it: the folded sheet closes without a step.
        corner_a = solid.faces[fa].to_net(a[None, :])[0]
        corner_b = solid.faces[fb].to_net(a[None, :])[0]
        along_a = np.linalg.norm(on_a - corner_a, axis=1)
        along_b = np.linalg.norm(on_b - corner_b, axis=1)
        assert np.abs(along_a - along_b).max() < 1e-9
        # Both lie on their face's straight edge on the sheet.
        for net_points, p, q in ((on_a, a0, a1), (on_b, b0, b1)):
            cross = (q[0] - p[0]) * (net_points[:, 1] - p[1]) - (q[1] - p[1]) * (net_points[:, 0] - p[0])
            assert np.abs(cross).max() < 1e-9
        if row["joined"]:
            assert np.abs(on_a - on_b).max() < 1e-9


def test_areas_are_true_and_angles_stay_within_snyders_bound():
    solid = ico.pole_up()
    lon, lat = ico.degrees(_sphere(20000, seed=7))
    keep = np.abs(lat) < 89.0
    lon, lat = lon[keep], lat[keep]
    step = 1e-5
    x0, y0, f0 = solid.forward_net(lon, lat)
    x1, y1, f1 = solid.forward_net(lon + step, lat)
    x2, y2, f2 = solid.forward_net(lon, lat + step)
    same = (f0 == f1) & (f0 == f2)
    side = _side()
    radians = math.radians(step)
    east = np.stack([(x1 - x0), (y1 - y0)], axis=1) * side / (radians * np.cos(np.radians(lat)))[:, None]
    north = np.stack([(x2 - x0), (y2 - y0)], axis=1) * side / radians
    area = np.abs(east[:, 0] * north[:, 1] - east[:, 1] * north[:, 0])
    assert np.abs(area[same] - 1.0).max() < 1e-3
    # Tissot: the largest bend of an angle, which Snyder gives as 17.27°
    # for the icosahedron.
    h = np.hypot(*north.T)
    k = np.hypot(*east.T)
    sine = (east[:, 0] * north[:, 1] - east[:, 1] * north[:, 0]) / (h * k)
    # a' + b' and a' - b', the sum and difference of the ellipse's axes.
    total = np.sqrt(h * h + k * k + 2 * h * k * sine)
    difference = np.sqrt(np.maximum(h * h + k * k - 2 * h * k * sine, 0.0))
    omega = 2.0 * np.degrees(np.arcsin(difference / total))
    assert omega[same].max() < 17.3
    assert omega[same].max() > 15.0


def test_the_fewest_cuts_turn_keeps_land_off_the_cuts():
    rows, columns = 90, 180
    lat = 90.0 - (np.arange(rows) + 0.5) * 2.0
    lon = -180.0 + (np.arange(columns) + 0.5) * 2.0
    lon2, lat2 = np.meshgrid(lon, lat)
    # One round continent sitting on the North Pole: every top cut runs through it.
    land = lat2 > 55.0
    pole = ico.Icosahedron()
    turned = ico.Icosahedron(ico.fewest_cuts_rotation(land))
    assert ico.land_on_cuts(pole, land) > 0.05
    assert ico.land_on_cuts(turned, land) < ico.land_on_cuts(pole, land) / 3.0
    # A turned solid is still one face per point and a true round trip.
    points = _sphere(3000, seed=9)
    back_lon, back_lat, ok = turned.inverse(*turned.forward(*ico.degrees(points)))
    assert ok.all()
    assert np.abs(ico.cartesian(back_lon, back_lat) - points).max() < 1e-7


def test_the_hex_grid_lines_up_with_every_face_and_the_tabs_sit_on_cut_edges():
    solid = ico.pole_up()
    segments = ico.hex_segments(solid, 10)
    assert len(segments) > 20 * 100
    lengths = np.linalg.norm(segments[:, 1] - segments[:, 0], axis=1)
    assert lengths.max() <= 0.1 / math.sqrt(3.0) + 1e-9
    face = solid.faces[0]
    centres = ico.hex_centres(face, 10)
    assert len(centres) == 66          # rows of 11, 10, ... 1 centres
    assert len(ico.hex_centres(face, 10, inside_only=True)) == 36
    # Every corner of the face is a hex centre: the grid matches when folded.
    for corner in face.net:
        assert min(math.hypot(x - corner[0], y - corner[1]) for _r, _c, x, y in centres) < 1e-9
    tabs = ico.fold_tabs(solid)
    assert len(tabs) == 11
    for tab in tabs:
        # A tab's base is a face edge, and the rest of it is outside every face.
        outside = (tab[2] + tab[3]) / 2.0
        _lon, _lat, valid = solid.inverse_net([outside[0]], [outside[1]])
        assert not valid[0]


def test_latitude_bands_follow_the_worlds_tilt():
    bands = ico.latitude_bands(30.0)
    names = [name for name, _south, _north in bands]
    assert names[0] == "Arctic" and names[-1] == "Antarctic" and names.count("Tropical") == 2
    tropical = dict((name, (south, north)) for name, south, north in bands[:5])
    assert tropical["Tropical"] == (0.0, 30.0) and tropical["Arctic"] == (60.0, 90.0)


@pytest.mark.skipif(not shutil.which("node"), reason="node is required for the browser's copy")
def test_the_browser_draws_the_same_sheet():
    lon, lat = ico.degrees(_sphere(300, seed=11))
    script = f"""
      const p = require({json.dumps(str(ROOT / 'web' / 'map-projection.js'))});
      const pts = {json.dumps(np.column_stack([lon, lat]).tolist())};
      const f = pts.map(([a, b]) => p.toFraction('icosahedron', a, b));
      process.stdout.write(JSON.stringify({{f, back: f.map(q => p.fromFraction('icosahedron', q.x, q.y)),
        faces: p.outlines('icosahedron').length, sky: p.fromFraction('icosahedron', 0.02, 0.02)}}));
    """
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True,
                                    check=True, timeout=60).stdout)
    fx, fy = forward_fraction("icosahedron", lon, lat)
    assert np.abs(np.array([q["x"] for q in out["f"]]) - fx).max() < 1e-12
    assert np.abs(np.array([q["y"] for q in out["f"]]) - fy).max() < 1e-12
    assert np.abs(np.array([q["lat"] for q in out["back"]]) - lat).max() < 1e-9
    assert out["faces"] == 20 and out["sky"] is None
