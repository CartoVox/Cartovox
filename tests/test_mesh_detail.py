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
