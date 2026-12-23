"""How much of the world an exported mesh actually carries.

The OBJ/STL export sampled a fixed 256 columns whatever the world was. On a
Full 1440 x 720 grid that is 3.2% of the cells the simulation solved, and
nothing in the app said so. The number was never a limit anyone had chosen:
the module's triangle and vertex ceilings guard *imported* meshes, which are
untrusted input, and they permit four times what the export was taking.
"""

from __future__ import annotations

import numpy as np
import pytest

from world.terrain_interchange import (
    MAX_EXPORT_TRIANGLES, MESH_DETAIL, export_mesh, mesh_plan,
    mesh_sample_width, terrain_mesh,
)


def _elevation(width=240, height=120):
    rows = np.linspace(-1.0, 1.0, height)[:, None]
    cols = np.linspace(-1.0, 1.0, width)[None, :]
    return (np.cos(rows * 3) * np.sin(cols * 4) * 2000.0)


def test_full_detail_means_the_grid_the_simulation_solved():
    elevation = _elevation(1440, 720)
    assert mesh_sample_width(elevation, "full") == 1440
    plan = mesh_plan(elevation, "full")
    assert plan["samples"] == [1440, 720]
    assert plan["cell_share"] == 1.0


def test_the_old_fixed_width_is_still_available_and_still_a_tenth_of_nothing():
    elevation = _elevation(1440, 720)
    plan = mesh_plan(elevation, "preview")
    assert plan["samples"] == [256, 128]
    # The measurement that made this item worth doing.
    assert plan["cell_share"] < 0.04


@pytest.mark.parametrize("detail", sorted(MESH_DETAIL))
def test_every_detail_reports_what_it_would_cost_before_anyone_waits(detail):
    plan = mesh_plan(_elevation(1440, 720), detail)
    assert plan["detail"] == detail
    assert plan["vertices"] > 0 and plan["triangles"] > 0
    assert plan["bytes"] > plan["triangles"] * 40
    assert plan["within_limit"] is True


def test_a_coarser_world_is_never_invented_detail_it_does_not_have():
    """A 120-wide world asked for at full detail is 120 wide, not 1440."""
    assert mesh_sample_width(_elevation(120, 60), "full") == 120
    # And the old fixed 256 cannot exceed the grid either.
    assert mesh_sample_width(_elevation(120, 60), "preview") == 120


def test_an_unknown_detail_is_refused_by_name():
    with pytest.raises(ValueError, match="Choose a mesh detail"):
        mesh_sample_width(_elevation(), "exquisite")


def test_the_default_export_is_the_full_grid_rather_than_a_fixed_256():
    elevation = _elevation(300, 150)
    vertices, faces = terrain_mesh(elevation)
    assert len(vertices) == 300 * 150
    assert len(faces) == 2 * 299 * 149


def test_a_mesh_too_large_to_be_sensible_is_refused_rather_than_attempted():
    huge = np.zeros((4000, 8000))
    plan = mesh_plan(huge, "full")
    assert plan["within_limit"] is False
    with pytest.raises(ValueError, match="exceed"):
        terrain_mesh(huge, detail="full")


def test_the_ceiling_admits_a_full_world_at_its_own_resolution():
    """A Full world must not be the thing the limit refuses."""
    plan = mesh_plan(_elevation(1440, 720), "full")
    assert plan["triangles"] <= MAX_EXPORT_TRIANGLES


def test_two_details_of_one_world_are_two_files_not_one_that_changed(tmp_path):
    np.savez(tmp_path / "world_data.npz", elevation=_elevation(64, 32))
    full = export_mesh(str(tmp_path), "stl", "full")
    preview = export_mesh(str(tmp_path), "stl", "preview")
    assert full != preview
    assert full.endswith("terrain.stl")
    assert preview.endswith("terrain-preview.stl")


@pytest.mark.parametrize("radius", (1737.4, 6100.0))
def test_a_mesh_is_as_wide_as_its_own_world_with_each_height_at_its_cell(tmp_path, radius):
    """Every world's STL, OBJ and glTF said metres and was as wide as Earth."""
    import json
    elevation = _elevation(64, 32)
    np.savez(tmp_path / "world_data.npz", elevation=elevation)
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": radius}))
    cell = 2 * np.pi * radius * 1000 / 64
    lines = open(export_mesh(str(tmp_path), "obj"), encoding="utf-8").read().splitlines()
    points = np.array([line.split()[1:] for line in lines if line.startswith("v ")], float).reshape(32, 64, 3)
    assert np.allclose(points[0, :, 0], (np.arange(64) + .5) * cell, rtol=1e-6)
    assert np.allclose(points[:, 0, 1], (31.5 - np.arange(32)) * cell, rtol=1e-6)
    assert np.allclose(points[..., 2], elevation, atol=.01)
    with open(export_mesh(str(tmp_path), "glb"), "rb") as stream:
        document, _binary = _glb(stream.read())
    box = document["accessors"][0]
    assert np.allclose([box["min"][0], box["max"][0], box["min"][2], box["max"][2]],
                       np.array([-31.5, 31.5, -15.5, 15.5]) * cell, rtol=1e-6)


def test_the_route_asks_for_full_detail_unless_told_otherwise(tmp_path):
    import struct
    from studio_routes.world_exports import dispatch_world_export_route
    world = tmp_path / "world_test"
    world.mkdir()
    np.savez(world / "world_data.npz", elevation=_elevation(300, 150))
    full = dispatch_world_export_route("/api/worlds/world_test/export/stl", query={},
                                       worlds_root=str(tmp_path))
    with open(full.path, "rb") as stream:
        (count,) = struct.unpack("<I", stream.read(84)[80:])
    assert count == 2 * 299 * 149
    # And the download is named for what it is, so two exports do not collide.
    half = dispatch_world_export_route("/api/worlds/world_test/export/stl",
                                       query={"detail": ["half"]}, worlds_root=str(tmp_path))
    assert (full.download_name, half.download_name) == (
        "world_test_terrain.stl", "world_test_terrain_half.stl")


def _glb(data):
    import json
    import struct
    magic, version, total = struct.unpack("<4sII", data[:12])
    assert (magic, version, total) == (b"glTF", 2, len(data))
    length, kind = struct.unpack("<I4s", data[12:20])
    assert kind == b"JSON" and length % 4 == 0
    document = json.loads(data[20:20 + length])
    blength, bkind = struct.unpack("<I4s", data[20 + length:28 + length])
    assert bkind == b"BIN\0" and blength == document["buffers"][0]["byteLength"]
    return document, data[28 + length:28 + length + blength]


def test_a_glb_carries_the_same_grid_turned_to_gltf_axes():
    from world.terrain_interchange import glb_bytes, terrain_mesh
    elevation = _elevation(40, 20)
    vertices, faces = terrain_mesh(elevation)
    document, binary = _glb(glb_bytes(elevation))
    position, normal, uv, index = document["accessors"]
    assert position["count"] == normal["count"] == uv["count"] == len(vertices)
    assert index["count"] == faces.size and index["componentType"] == 5125
    view = document["bufferViews"][0]
    points = np.frombuffer(binary, "<f4", position["count"] * 3, view["byteOffset"]).reshape(-1, 3)
    # X east and centred; Y is the height; Z runs south.
    assert np.allclose(points[:, 0], vertices[:, 0] - 20_000_000, atol=4)
    assert np.allclose(points[:, 1], vertices[:, 2], atol=0.01)
    assert np.allclose(points[:, 2], 10_000_000 - vertices[:, 1], atol=4)
    assert position["min"] == points.min(axis=0).tolist() and position["max"] == points.max(axis=0).tolist()
    view = document["bufferViews"][3]
    stored = np.frombuffer(binary, "<u4", index["count"], view["byteOffset"])
    assert np.array_equal(stored, faces.ravel()) and stored.max() < position["count"]
    # Without a sheet the material is a plain colour, not a missing texture.
    assert "images" not in document
    assert "baseColorFactor" in document["materials"][0]["pbrMetallicRoughness"]


def test_a_glb_wears_the_relief_sheet_when_given_one():
    import io
    from PIL import Image
    from world.terrain_interchange import glb_bytes
    stream = io.BytesIO()
    Image.new("RGB", (64, 32), (90, 140, 80)).save(stream, format="JPEG")
    document, binary = _glb(glb_bytes(_elevation(40, 20), texture=stream.getvalue()))
    image = document["images"][0]
    view = document["bufferViews"][image["bufferView"]]
    assert image["mimeType"] == "image/jpeg"
    assert binary[view["byteOffset"]:view["byteOffset"] + 3] == b"\xff\xd8\xff"
    material = document["materials"][0]["pbrMetallicRoughness"]
    assert material["baseColorTexture"] == {"index": 0}
    uv = document["accessors"][2]
    coords = np.frombuffer(binary, "<f4", uv["count"] * 2,
                           document["bufferViews"][2]["byteOffset"]).reshape(-1, 2)
    # Each height stands at the middle of its cell, so the picture is read there too.
    assert np.allclose([coords.min(), coords.max()], [.5 / 40, 1 - .5 / 40])


def test_the_glb_route_names_its_file_and_a_printed_glb_is_refused(tmp_path):
    from studio_routes.world_exports import dispatch_world_export_route
    world = tmp_path / "world_test"
    world.mkdir()
    np.savez(world / "world_data.npz", elevation=_elevation(60, 30))
    response = dispatch_world_export_route("/api/worlds/world_test/export/glb", query={},
                                           worlds_root=str(tmp_path))
    assert response.download_name == "world_test_terrain.glb"
    with open(response.path, "rb") as stream:
        assert stream.read(4) == b"glTF"
    refused = dispatch_world_export_route("/api/worlds/world_test/export/glb",
                                          query={"print": ["solid"]}, worlds_root=str(tmp_path))
    assert refused.status == 400


def test_flat_surface_exports_measure_cell_centres_and_exclude_void(tmp_path):
    import json
    from pathlib import Path
    from studio_routes.world_exports import dispatch_world_export_route
    from world.terrain_interchange import mesh_triangles

    folder = tmp_path / 'world_test'
    folder.mkdir()
    shape = (12, 24)
    (folder / 'world_config.json').write_text(json.dumps({
        'world_shape': 'flat', 'flat_width_km': 2400, 'flat_height_km': 1200}))
    inside = np.ones(shape, dtype=bool)
    inside[:, 5] = False
    elevation = np.where(inside, 20, -9999)
    np.savez(folder / 'world_data.npz', elevation=elevation, flat_inside=inside)

    def export(kind, **query):
        return dispatch_world_export_route(f'/api/worlds/world_test/export/{kind}',
            query={k: [v] for k, v in query.items()}, worlds_root=str(tmp_path))

    for kind in ('obj', 'stl'):
        terrain = mesh_triangles(Path(export(kind, detail='half').path).read_bytes(), '.' + kind)
        assert np.all(terrain[:, :, 2] == 20)
        assert np.all((terrain[:, :, 0].max(axis=1) < 550000)
                      | (terrain[:, :, 0].min(axis=1) > 550000))
        assert list(terrain.min(axis=(0, 1))) == [50000, 50000, 20]
        assert list(terrain.max(axis=(0, 1))) == [2350000, 1150000, 20]

    document, binary = _glb(Path(export('glb').path).read_bytes())
    position, _, uv, _ = document['accessors']
    assert position['min'] == [-1150000, 20, -550000]
    assert position['max'] == [1150000, 20, 550000]
    coords = np.frombuffer(binary, '<f4', uv['count'] * 2,
                           document['bufferViews'][2]['byteOffset']).reshape(-1, 2)
    assert np.allclose(coords.min(axis=0), [.5 / 24, .5 / 12])
    assert export('stl', print='solid', shape='globe').status == 400
