"""A printable globe: a closed, outward-facing solid a slicer takes as it is.

The tester, 2026-09-27: "i was very surprised that it did a flat map and not
a globe!! we need a globe option for 3d printing".
"""

from __future__ import annotations

import itertools
import json
import math
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world.print_globe import GLOBE_DEFAULTS, globe_header, globe_mesh, globe_settings
from world.terrain_interchange import (
    MAX_EXPORT_TRIANGLES, export_mesh, globe_bytes, mesh_sample_width,
)


def _world(width=360, height=180):
    rows = np.linspace(-1.0, 1.0, height)[:, None]
    cols = np.linspace(-1.0, 1.0, width)[None, :]
    elevation = np.cos(rows * 3) * np.sin(cols * 4) * 4000.0 - 1500.0
    return elevation, elevation > 0


def _edges_are_manifold(vertices, faces):
    """Every directed edge used once and its reverse once: closed and
    consistently wound, which is what a slicer calls manifold."""
    count = len(vertices)
    edges = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2).astype(np.int64)
    keys = edges[:, 0] * count + edges[:, 1]
    unique, uses = np.unique(keys, return_counts=True)
    reverse = edges[:, 1] * count + edges[:, 0]
    return bool(uses.max() == 1 and np.isin(reverse, unique).all())


def _triangles(vertices, faces):
    corners = vertices[faces]
    return corners, np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])


def _volume(vertices, faces):
    a, b, c = (vertices[faces[:, k]] for k in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def _winding(vertices, faces, point):
    """How many times the surface wraps a point: 1 inside the solid, 0 in
    the open or in a cavity. A fold or overlap would show as 2 or -1."""
    a, b, c = (vertices[faces[:, k]] - point for k in range(3))
    la, lb, lc = (np.linalg.norm(v, axis=1) for v in (a, b, c))
    numerator = np.einsum("ij,ij->i", a, np.cross(b, c))
    denominator = (la * lb * lc + np.einsum("ij,ij->i", a, b) * lc
                   + np.einsum("ij,ij->i", a, c) * lb + np.einsum("ij,ij->i", b, c) * la)
    return float(2.0 * np.arctan2(numerator, denominator).sum() / (4.0 * np.pi))


def _parts(vertices, faces, report):
    start = 0
    for part in report["parts"]:
        yield part["name"], faces[start:start + part["triangles"]]
        start += part["triangles"]


VARIANTS = list(itertools.product(("hollow", "solid"), ("flat", "socket", "none"),
                                  (False, True), ("whole", "halves"), ("flat", "floor")))


# Every fifth combination: each value of each setting still appears.
@pytest.mark.parametrize("body, stand, drain, split, sea", VARIANTS[::5])
def test_every_globe_is_a_closed_solid_facing_out(body, stand, drain, split, sea):
    elevation, land = _world()
    vertices, faces, report = globe_mesh(elevation, land, 6371.0, 360, dict(
        body=body, stand=stand, drain=drain, split=split, sea=sea))
    assert _edges_are_manifold(vertices, faces)
    assert len(np.unique(faces)) == len(vertices), "no stray vertices"
    corners, normals = _triangles(vertices, faces)
    areas = np.linalg.norm(normals, axis=1) / 2.0
    assert areas.min() > 1e-3, "no degenerate triangles"
    # Every body is closed on its own and encloses positive volume; a
    # sealed cavity is a closed surface facing inward, so negative on its own.
    for name, part in _parts(vertices, faces, report):
        assert (_volume(vertices, part) < 0) == (name == "inner wall"), name
    assert _volume(vertices, faces) > 0
    assert report["triangles"] == len(faces)
    # What sits on the bed faces the bed: the flat, or the cut faces.
    on_bed = np.all(np.abs(corners[:, :, 2]) < 1e-9, axis=1)
    if stand != "none" or split == "halves" or (drain and body == "hollow"):
        assert on_bed.any()
    assert (normals[on_bed, 2] < 0).all()
    assert vertices[:, 2].min() == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("body, stand, drain", [
    ("hollow", "flat", False), ("hollow", "socket", False), ("hollow", "none", True),
    ("solid", "socket", False), ("solid", "none", False),
])
def test_a_hollow_shell_is_a_solid_wall_round_an_empty_cavity(body, stand, drain):
    elevation, land = _world()
    vertices, faces, report = globe_mesh(elevation, land, 6371.0, 360,
                                         dict(body=body, stand=stand, drain=drain))
    radius = report["diameter_mm"] / 2.0
    centre = np.array(report["centre_mm"])
    # The wall is filled, the cavity and the world outside are not.
    assert _winding(vertices, faces, centre + [0, 0, radius - 1.0]) == pytest.approx(1.0, abs=1e-6)
    assert _winding(vertices, faces, centre + [0, 0, 3 * radius]) == pytest.approx(0.0, abs=1e-6)
    inside = _winding(vertices, faces, centre)
    assert inside == pytest.approx(0.0 if body == "hollow" else 1.0, abs=1e-6)
    if body == "hollow":
        # The thinnest wall is the one asked for: every vertex of the relief
        # is at least that far from the inner sphere. (The north half, where
        # no flat or hole is.)
        distances = np.linalg.norm(vertices - centre, axis=1)
        outer = (distances > report["inner_radius_mm"] + 1e-6) & (vertices[:, 2] > centre[2])
        assert distances[outer].min() - report["inner_radius_mm"] >= report["wall_mm"] - 1e-6
        solid = globe_mesh(elevation, land, 6371.0, 360, dict(body="solid", stand=stand))[2]
        assert report["volume_cm3"] < 0.2 * solid["volume_cm3"]


def test_the_relief_is_a_graph_over_the_sphere_so_it_cannot_fold():
    # The roughest relief allowed: white noise at a hundred times.
    rng = np.random.default_rng(3)
    elevation, _land = _world()
    elevation = elevation + rng.normal(0.0, 2500.0, elevation.shape)
    vertices, faces, _report = globe_mesh(elevation, None, 6371.0, 360, dict(
        body="solid", stand="none", sea="floor", exaggeration=100))
    assert _edges_are_manifold(vertices, faces)
    corners, normals = _triangles(vertices, faces)
    centre = np.array([0.0, 0.0, (vertices[:, 2].max() + vertices[:, 2].min()) / 2.0])
    outward = np.einsum("ij,ij->i", normals, corners.mean(axis=1) - centre)
    assert (outward > 0).all()
    # The same relief cut for halves and a flat still stays closed and flat.
    vertices, faces, report = globe_mesh(elevation, None, 6371.0, 360, dict(
        split="halves", stand="socket", sea="floor", exaggeration=100))
    assert _edges_are_manifold(vertices, faces)
    corners, normals = _triangles(vertices, faces)
    on_bed = np.all(np.abs(corners[:, :, 2]) < 1e-9, axis=1)
    assert (normals[on_bed, 2] < 0).all()


def test_a_mountain_stands_where_it_is_and_as_high_as_the_scale_says():
    elevation = np.zeros((180, 360))
    # A plateau 6,000 m high around 30 N 45 E, wide enough that bilinear
    # sampling inside it reads exactly its height.
    elevation[50:71, 215:236] = 6000.0
    land = elevation > 0
    settings = dict(body="solid", stand="none", exaggeration=25, diameter_mm=160)
    vertices, _faces, report = globe_mesh(elevation, land, 5000.0, 360, settings)
    centre = np.array(report["centre_mm"])
    lat, lon = math.radians(30.0), math.radians(45.0)
    direction = np.array([math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)])
    relative = vertices - centre
    distances = np.linalg.norm(relative, axis=1)
    nearest = np.argmax(relative @ direction / distances)
    expected = 80.0 + 6000.0 * 80.0 / 5_000_000.0 * 25
    assert distances[nearest] == pytest.approx(expected, abs=1e-6)
    assert report["relief_mm"] == [0.0, round(6000.0 * 80.0 / 5_000_000.0 * 25, 2)]
    # East is anticlockwise seen from the north, as on Earth: the mountain is
    # in +X +Y, not mirrored.
    assert relative[nearest, 0] > 0 and relative[nearest, 1] > 0 and relative[nearest, 2] > 0
    # Nothing else rises: the sea is smooth everywhere the plateau is not.
    assert distances.min() == pytest.approx(80.0, abs=1e-9)


def test_the_date_line_is_not_a_seam():
    elevation, land = _world()
    elevation = elevation + np.sin(np.linspace(0.0, 14.0, 360))[None, :] * 900.0
    turned = np.roll(elevation, 180, axis=1)
    settings = dict(body="solid", stand="flat")
    a, faces_a, _ra = globe_mesh(elevation, None, 6371.0, 360, settings)
    b, faces_b, _rb = globe_mesh(turned, None, 6371.0, 360, settings)
    # Half a turn round the pole: the world whose date line is the other's
    # prime meridian is the same globe turned, vertex for vertex.
    assert np.array_equal(faces_a, faces_b)
    b_turned = b * np.array([-1.0, -1.0, 1.0])
    # Matched by position rounded well above the arithmetic's noise and
    # well below the spacing of vertices.
    order_a = np.lexsort(np.round(a, 3).T)
    order_b = np.lexsort(np.round(b_turned, 3).T)
    assert np.allclose(a[order_a], b_turned[order_b], atol=1e-6)


def test_settings_are_checked_by_name():
    assert globe_settings() == GLOBE_DEFAULTS
    assert globe_settings({"diameter_mm": "", "drain": "1"})["drain"] is True
    for values, message in [
        ({"diameter_mm": 40}, "Globe diameter must be between 50 and 300 mm"),
        ({"exaggeration": 0}, "Relief exaggeration must be between 1 and 100 times"),
        ({"wall_mm": "thick"}, "Wall thickness must be a number"),
        ({"body": "foam"}, "hollow or a solid"),
        ({"stand": "legs"}, "flat, a socket or no stand"),
        ({"split": "thirds"}, "whole globe or two halves"),
    ]:
        with pytest.raises(ValueError, match=message):
            globe_settings(values)
    trench, _land = _world()
    trench[80:100, :40] = -12000.0
    with pytest.raises(ValueError, match="too thick"):
        globe_mesh(trench, None, 2000.0, 360, {"diameter_mm": 50, "wall_mm": 10, "exaggeration": 100,
                                               "sea": "floor"})


def test_the_largest_globe_stays_within_the_export_ceiling():
    elevation, land = _world(1440, 720)
    columns = mesh_sample_width(elevation, "full")
    _v, faces, report = globe_mesh(elevation, land, 6371.0, columns, dict(
        diameter_mm=300, split="halves", stand="socket", drain=True))
    assert len(faces) <= MAX_EXPORT_TRIANGLES
    assert report["edge_mm"] >= 0.3


def test_the_file_says_what_it_is_and_is_named_for_the_globe(tmp_path):
    elevation, land = _world()
    data, report = globe_bytes(elevation, "stl", land, 6371.0, "half", {"shape": "globe"})
    assert data[:80].rstrip(b"\0").decode("ascii") == globe_header(report)
    assert data.startswith(b"CartoVox globe; 150 mm; 20x relief; flat sea; hollow, 2.4 mm wall\0")
    (count,) = struct.unpack("<I", data[80:84])
    assert count == report["triangles"] and len(data) == 84 + 50 * count
    obj, _report = globe_bytes(elevation, "obj", land, 6371.0, "half", {"shape": "globe"})
    assert obj.count(b"\nf ") == count
    world = tmp_path / "w"
    world.mkdir()
    np.savez(world / "world_data.npz", elevation=elevation, land=land)
    path = export_mesh(str(world), "stl", "quarter", {"shape": "globe", "diameter_mm": "120",
                                                      "split": "halves", "body": "solid"})
    assert path.endswith("exports/terrain-globe-120mm-solid-halves-quarter.stl")
    assert open(path, "rb").read(80).startswith(b"CartoVox globe; 120 mm; 20x relief; flat sea; solid; two halves")
    with pytest.raises(ValueError, match="flat print or a globe"):
        export_mesh(str(world), "stl", "half", {"shape": "cube"})


def test_the_route_serves_a_globe_on_request(tmp_path):
    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_exports import dispatch_world_export_route
    elevation, land = _world()
    world = tmp_path / "world_test"
    world.mkdir()
    np.savez(world / "world_data.npz", elevation=elevation, land=land)
    globe = dispatch_world_export_route(
        "/api/worlds/world_test/export/stl",
        query={"print": ["solid"], "shape": ["globe"], "diameter_mm": ["100"], "exaggeration": ["30"],
               "body": ["solid"], "stand": ["socket"], "detail": ["preview"]},
        worlds_root=str(tmp_path))
    assert isinstance(globe, FileResponse)
    assert globe.download_name == "world_test_terrain_globe_100mm_solid_preview.stl"
    assert open(globe.path, "rb").read(80).startswith(b"CartoVox globe; 100 mm; 30x relief;")
    obj = dispatch_world_export_route(
        "/api/worlds/world_test/export/obj", query={"print": ["solid"], "shape": ["globe"]},
        worlds_root=str(tmp_path))
    assert obj.download_name == "world_test_terrain_globe_150mm_hollow_half.obj"
    refused = dispatch_world_export_route(
        "/api/worlds/world_test/export/stl",
        query={"print": ["solid"], "shape": ["globe"], "diameter_mm": ["900"]},
        worlds_root=str(tmp_path))
    assert isinstance(refused, JsonResponse) and refused.status == 400
    assert "Globe diameter" in refused.body["error"]


NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("grid, detail, settings", [
    ((720, 360), "half", {}),
    ((720, 360), "half", {"body": "solid", "split": "halves", "stand": "socket"}),
    ((720, 360), "full", {"split": "halves", "sea": "floor", "exaggeration": 60}),
    ((1440, 720), "full", {"diameter_mm": 300, "body": "solid"}),
    ((360, 180), "preview", {"diameter_mm": 60, "wall_mm": 1.6, "stand": "none", "drain": True}),
])
def test_the_setup_says_how_big_the_globe_file_will_be(grid, detail, settings):
    width, height = grid
    elevation, land = _world(width, height)
    cfg = {**GLOBE_DEFAULTS, **settings}
    _v, faces, report = globe_mesh(elevation, land, 6100.0, mesh_sample_width(elevation, detail), cfg)
    module = (Path(__file__).resolve().parents[1] / "web" / "map-exports.js").as_posix()
    options = {**cfg, "detail": detail, "grid": [width, height], "radiusKm": 6100,
               "highest": float(elevation.max()), "deepest": float(elevation.min())}
    script = (f"const m=require({json.dumps(module)});"
              f"process.stdout.write(JSON.stringify(m.globePlan({json.dumps(options)})));")
    plan = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                     check=True).stdout)
    assert plan["triangles"] == pytest.approx(len(faces), rel=0.05)
    assert plan["edge_mm"] == pytest.approx(report["edge_mm"], abs=1e-3)
    assert plan["peak_mm"] == pytest.approx(report["relief_mm"][1], abs=0.01)
    bad = subprocess.run([NODE, "-e", f"const m=require({json.dumps(module)});process.stdout.write("
                          "JSON.stringify(m.globePlan({diameter_mm:400,exaggeration:20,wall_mm:2})))"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(bad) == {"error": "Globe diameter must be between 50 and 300 mm"}
