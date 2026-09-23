"""A printable terrain solid: closed, outward-facing, sized in millimetres."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from world.terrain_interchange import (
    MAX_EXPORT_TRIANGLES, export_mesh, print_bytes, print_mesh, print_settings,
)


def _world(width=120, height=60):
    rows = np.linspace(-1.0, 1.0, height)[:, None]
    cols = np.linspace(-1.0, 1.0, width)[None, :]
    elevation = np.cos(rows * 3) * np.sin(cols * 4) * 4000.0 - 1500.0
    return elevation, elevation > 0


def _edges(faces):
    directed = Counter()
    for a, b, c in faces.tolist():
        directed.update(((a, b), (b, c), (c, a)))
    return directed


def test_the_solid_is_closed_and_every_edge_is_met_once_each_way():
    elevation, land = _world()
    vertices, faces, _report = print_mesh(elevation, land, 6371.0, "full")
    directed = _edges(faces)
    # A watertight, consistently wound mesh uses each edge exactly once in
    # each direction, which is what a slicer calls manifold.
    assert all(count == 1 for count in directed.values())
    assert all((b, a) in directed for a, b in directed)
    triangles = vertices[faces]
    areas = np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1)
    assert areas.min() > 0, "no degenerate triangles"


def test_the_normals_face_out_so_the_volume_is_positive_and_matches_the_heights():
    elevation, land = _world()
    vertices, faces, report = print_mesh(elevation, land, 6371.0, "full",
                                         {"width_mm": 200, "relief_mm": 10, "base_mm": 2})
    a, b, c = (vertices[faces[:, i]] for i in range(3))
    volume = float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)
    assert volume > 0
    # The volume of a heightfield prism: the mean height over the footprint,
    # to within the sampling of the top by triangles.
    width, depth, _ = report["size_mm"]
    top = vertices[: 120 * 60, 2].reshape(60, 120)
    expected = float(((top[:-1, :-1] + top[1:, :-1] + top[:-1, 1:] + top[1:, 1:]) / 4.0).mean()) * width * depth
    assert volume == pytest.approx(expected, rel=0.01)


def test_sizes_are_millimetres_and_the_exaggeration_is_reported():
    elevation, land = _world()
    vertices, _faces, report = print_mesh(elevation, land, 6371.0, "full",
                                          {"width_mm": 150, "relief_mm": 12, "base_mm": 3})
    assert report["size_mm"] == [150.0, 75.0, 15.0]
    assert vertices[:, 0].min() == 0 and vertices[:, 0].max() == pytest.approx(150)
    assert vertices[:, 1].max() == pytest.approx(75)
    assert vertices[:, 2].min() == 0.0
    assert vertices[:, 2].max() == pytest.approx(15)
    # Flat sea: the ocean is the plate at the base, and the relief runs from
    # sea level to the highest peak.
    low, high = report["relief_m"]
    assert low == 0 and high == round(float(elevation.max()))
    true_mm = high * 150 / (2 * np.pi * 6371e3)
    assert report["vertical_exaggeration"] == round(12 / true_mm)
    top_ocean = vertices[: 120 * 60, 2].reshape(60, 120)[~land]
    assert np.allclose(top_ocean, 3.0)


def test_the_sea_floor_can_be_kept_and_a_small_world_is_exaggerated_less():
    elevation, land = _world()
    _v, _f, floor = print_mesh(elevation, land, 6371.0, "full", {"sea": "floor"})
    assert floor["relief_m"][0] == round(float(elevation.min()))
    _v, _f, small = print_mesh(elevation, land, 3185.5, "full", {"sea": "floor"})
    assert small["vertical_exaggeration"] == pytest.approx(floor["vertical_exaggeration"] / 2, abs=1)


@pytest.mark.parametrize("values, message", [
    ({"width_mm": 20}, "Model width must be between 50 and 500 mm"),
    ({"relief_mm": "tall"}, "Relief height must be a number"),
    ({"base_mm": 0}, "Base thickness must be between 1 and 20 mm"),
    ({"sea": "wavy"}, "flat sea or the sea floor"),
])
def test_settings_out_of_range_are_refused_by_name(values, message):
    with pytest.raises(ValueError, match=message):
        print_settings(values)
    assert print_settings({"width_mm": "", "sea": None}) == print_settings()


def test_the_triangle_ceiling_counts_the_walls_and_base():
    huge = np.zeros((1600, 3200))
    with pytest.raises(ValueError, match="exceed"):
        print_mesh(huge, None, 6371.0, "full")
    _v, faces, _r = print_mesh(np.zeros((720, 1440)), None, 6371.0, "full")
    assert len(faces) <= MAX_EXPORT_TRIANGLES


def test_the_stl_header_says_what_it_is_and_the_export_is_named_for_print(tmp_path):
    elevation, land = _world()
    data, report = print_bytes(elevation, "stl", land, 6371.0, "full", {"width_mm": 180})
    header = data[:80].rstrip(b"\0").decode("ascii")
    assert header.startswith("CartoVox print; mm; 180x90x15;")
    assert f"{report['vertical_exaggeration']}x vertical" in header
    (count,) = struct.unpack("<I", data[80:84])
    assert count == report["triangles"] and len(data) == 84 + 50 * count
    world = tmp_path / "w"
    world.mkdir()
    np.savez(world / "world_data.npz", elevation=elevation, land=land)
    (world / "world_config.json").write_text(json.dumps({"radius_km": 3000}))
    path = export_mesh(str(world), "stl", "half", {"width_mm": "220"})
    assert path.endswith("exports/terrain-print-220mm-half.stl")
    header = open(path, "rb").read(80).rstrip(b"\0").decode("ascii")
    assert header.startswith("CartoVox print; mm; 220x110x15;")


def test_the_route_serves_a_solid_on_request_and_the_surface_by_default(tmp_path):
    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_exports import dispatch_world_export_route
    elevation, land = _world()
    world = tmp_path / "world_test"
    world.mkdir()
    np.savez(world / "world_data.npz", elevation=elevation, land=land)
    solid = dispatch_world_export_route(
        "/api/worlds/world_test/export/stl",
        query={"print": ["solid"], "width_mm": ["120"], "relief_mm": ["8"], "sea": ["floor"]},
        worlds_root=str(tmp_path))
    assert isinstance(solid, FileResponse)
    assert solid.download_name == "world_test_terrain_print_120mm_half.stl"
    assert open(solid.path, "rb").read(80).startswith(b"CartoVox print; mm; 120x60x11;")
    surface = dispatch_world_export_route("/api/worlds/world_test/export/stl", query={},
                                          worlds_root=str(tmp_path))
    assert surface.download_name == "world_test_terrain.stl"
    assert open(surface.path, "rb").read(20).startswith(b"CartoVox terrain")
    refused = dispatch_world_export_route(
        "/api/worlds/world_test/export/stl", query={"print": ["solid"], "base_mm": ["40"]},
        worlds_root=str(tmp_path))
    assert isinstance(refused, JsonResponse) and refused.status == 400


NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("grid, options", [
    ((720, 360), {"width_mm": 200, "relief_mm": 12, "base_mm": 3, "sea": "flat", "detail": "half"}),
    ((1440, 720), {"width_mm": 300, "relief_mm": 20, "base_mm": 2, "sea": "floor", "detail": "full"}),
    ((360, 180), {"width_mm": 120, "relief_mm": 6, "base_mm": 4, "sea": "flat", "detail": "preview"}),
])
def test_the_setup_says_what_the_download_will_be(grid, options):
    """The browser's plan and the server's solid agree on size, triangles and exaggeration."""
    width, height = grid
    rows = np.linspace(-1.0, 1.0, height)[:, None]
    cols = np.linspace(-1.0, 1.0, width)[None, :]
    elevation = np.cos(rows * 3) * np.sin(cols * 4) * 4000.0 - 1500.0
    elevation[0, 0], elevation[-1, -1] = 7000.0, -9000.0      # extremes on sampled corners
    land = elevation > 0
    settings = {key: options[key] for key in ("width_mm", "relief_mm", "base_mm", "sea")}
    _v, faces, report = print_mesh(elevation, land, 6100.0, options["detail"], settings)
    module = (Path(__file__).resolve().parents[1] / "web" / "map-exports.js").as_posix()
    script = (f"const m=require({json.dumps(module)});process.stdout.write(JSON.stringify(m.printPlan("
              + json.dumps({**options, "grid": [width, height], "radiusKm": 6100,
                            "highest": 7000.0, "deepest": -9000.0}) + ")));")
    plan = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert plan["triangles"] == len(faces)
    assert plan["samples"] == report["samples"]
    assert plan["size_mm"] == report["size_mm"]
    assert plan["exaggeration"] == pytest.approx(report["vertical_exaggeration"], abs=1)
    bad = json.loads(subprocess.run([NODE, "-e", f"const m=require({json.dumps(module)});"
                                     "process.stdout.write(JSON.stringify(m.printPlan({grid:[720,360],"
                                     "width_mm:20,relief_mm:12,base_mm:3})))"],
                                    capture_output=True, text=True, check=True).stdout)
    assert bad == {"error": "Model width must be between 50 and 500 mm"}
    unknown = json.loads(subprocess.run([NODE, "-e", f"const m=require({json.dumps(module)});"
                                         "process.stdout.write(JSON.stringify(m.printPlan({"
                                         "width_mm:200,relief_mm:12,base_mm:3})))"],
                                        capture_output=True, text=True, check=True).stdout)
    # A world whose grid and heights the library does not know still gets its size.
    assert unknown["size_mm"] == [200, 100, 15]
    assert unknown["triangles"] is None and unknown["exaggeration"] is None and unknown["within_limit"]
