"""The ice sheets' surface in Render Studio, the tilted camera, the heightmap,
vector and mesh exports, and coastal dune belts on the painted sheet.

A sheet of ice stands above the ground (world/ice_sheets.py); every picture of
the visible top reads the ice surface, while coasts and water keep the bed. A
world without an ice sheet, or without a coastal dune belt, draws exactly as
it did.
"""
import json
import os
import shutil

import numpy as np
import pytest
from PIL import Image

from world import cartography as cart, map_illustration as ill, render_studio as rs
from world.dune_fields import COASTAL, NO_DRIFT
from world.heightmap import export_heightmap
from world.terrain_interchange import export_mesh
from world.vector_map import build_vector_map
from test_render_studio import _synthetic_fields

THICKNESS_M = 1500.0


def _write_world(directory, *, ice=False, coastal=False):
    fields = _synthetic_fields()
    elevation = fields["elevation"]
    land = elevation > 0.0
    fields["land"] = land
    rows = elevation.shape[0]
    south = (np.arange(rows) >= rows * 3 // 4)[:, None] & land
    fields["ice_thickness_m"] = np.where(south & ice, THICKNESS_M, 0.0).astype(np.float32)
    sea = ~land
    shore = land & (np.roll(sea, 1, 0) | np.roll(sea, -1, 0) | np.roll(sea, 1, 1) | np.roll(sea, -1, 1))
    middle = (np.abs(np.arange(rows) - rows / 2) < rows / 4)[:, None]
    belt = shore & middle & coastal
    fields["dune_type_id"] = np.where(belt, COASTAL, 0).astype(np.int8)
    fields["dune_drift_deg"] = np.where(belt, 270.0, NO_DRIFT).astype(np.float32)
    os.makedirs(directory, exist_ok=True)
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump({"seed": 11, "radius_km": 6100.0, "river_threshold_km2": 20000.0}, handle)
    with open(os.path.join(directory, "world_summary.json"), "w", encoding="utf-8") as handle:
        json.dump({"names": {}}, handle)
    return str(directory)


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("ice-worlds")
    return {
        "bare": _write_world(root / "bare"),
        "ice": _write_world(root / "ice", ice=True),
        "coast": _write_world(root / "coast", coastal=True),
    }


def _layer(world, out, layers, **appearance):
    manifest = rs.render(world, str(out), resolution=384, layers=layers, appearance=appearance)
    return {entry["id"]: np.asarray(Image.open(os.path.join(str(out), entry["file"])))
            for entry in manifest["layers"]}


def test_without_an_ice_sheet_the_surface_is_the_bed_itself(worlds):
    source = rs.Source(worlds["bare"])
    assert source.surface is source.elevation
    plan = rs.plan(worlds["bare"], resolution=256, layers=["land"])
    tile = {"x": 0, "y": 0, "width": 256, "height": 128, "column": 0, "row": 0}
    window = rs._Window(source, plan, tile, None)
    assert window.surface is window.elevation


def test_render_studio_tints_shades_and_tilts_the_ice_surface_but_keeps_the_coast(worlds, tmp_path):
    source = rs.Source(worlds["ice"])
    bed = rs.Source(worlds["bare"])
    on_ice = np.asarray(source.ice_thickness) > 0
    assert np.allclose(source.surface[on_ice], source.elevation[on_ice] + THICKNESS_M)
    assert np.array_equal(source.surface[~on_ice], source.elevation[~on_ice])

    plan = rs.plan(worlds["ice"], resolution=256, layers=["land"])
    elevation, _metres = rs.sheet_elevation(source, plan)
    bare_elevation, _ = rs.sheet_elevation(bed, plan)
    assert elevation.max() > bare_elevation.max() + 0.5 * THICKNESS_M

    layers = ["ocean", "land", "relief", "contours", "coastline"]
    iced = _layer(worlds["ice"], tmp_path / "ice", layers)
    bare = _layer(worlds["bare"], tmp_path / "bare", layers)
    for changed in ("land", "relief", "contours"):
        assert not np.array_equal(iced[changed], bare[changed]), changed
    # Compare snow on occupied land pixels. Transparent ocean carries an unused RGB value.
    south = slice(3 * iced["land"].shape[0] // 4 + 4, None)
    opaque = iced["land"][south, :, 3] == 255
    snow = iced["land"][south, :, :3][opaque]
    ground = bare["land"][south, :, :3][opaque]
    assert snow.mean() > ground.mean() + 20
    assert np.percentile(snow, 99) < 245
    assert np.array_equal(iced["coastline"], bare["coastline"])
    assert np.array_equal(iced["ocean"], bare["ocean"])


def test_contours_follow_the_ice_surface(worlds):
    interval = 500
    iced = cart.contour_lines(rs.Source(worlds["ice"]), interval, {})
    bare = cart.contour_lines(rs.Source(worlds["bare"]), interval, {})
    assert len(iced) > len(bare)


def test_no_mountain_glyph_stands_on_the_ice_sheet_itself(worlds):
    source = rs.Source(worlds["ice"])
    plan = rs.plan(worlds["ice"], resolution=1024, layers=["mountains"])
    placed = ill.relief_placements(source, plan, {})
    row, col = ill._grid_index(source, placed["x"] / 1024.0, placed["y"] / 512.0, plan)
    assert not np.any(np.asarray(source.ice_thickness)[row, col] > 0)


def test_the_heightmap_is_the_ice_surface_and_offers_the_ground_under_it(worlds, tmp_path):
    world = shutil.copytree(worlds["ice"], tmp_path / "ice")
    with np.load(os.path.join(world, "world_data.npz")) as data:
        elevation = np.asarray(data["elevation"], dtype=float)
        thickness = np.asarray(data["ice_thickness_m"], dtype=float)
    surface = export_heightmap(str(world), 16)
    bed = export_heightmap(str(world), 16, "bed")
    assert os.path.basename(surface["path"]) == "heightmap_16bit.png"
    assert os.path.basename(bed["path"]) == "heightmap_16bit_bed.png"
    assert surface["scale"]["ground"] == "surface" and bed["scale"]["ground"] == "bed"
    assert surface["scale"]["high_m"] == pytest.approx((elevation + thickness).max())
    assert bed["scale"]["high_m"] == pytest.approx(elevation.max())
    with Image.open(surface["path"]) as image:
        assert "ice sheets at their surface" in image.text["Description"]
    with pytest.raises(ValueError):
        export_heightmap(str(world), 16, "ice")

    plain = shutil.copytree(worlds["bare"], tmp_path / "bare")
    result = export_heightmap(str(plain), 16)
    assert "ground" not in result["scale"]
    with Image.open(result["path"]) as image:
        assert image.text["Description"].startswith("Elevation, ")


def test_vector_and_mesh_exports_stand_the_ice_up(worlds, tmp_path):
    def highest_contour(world):
        document = build_vector_map(world, layers="contours")
        labels = [item.label for layer in document.layers for item in layer.items]
        return max(int("".join(label.split()[1:-1])) for label in labels if label.startswith("Contour"))
    assert highest_contour(worlds["ice"]) > highest_contour(worlds["bare"])

    def top_z(world):
        world = shutil.copytree(world, tmp_path / os.path.basename(world))
        path = export_mesh(str(world), "obj", "quarter")
        with open(path, encoding="utf-8") as handle:
            return max(float(line.split()[3]) for line in handle if line.startswith("v "))
    assert top_z(worlds["ice"]) > top_z(worlds["bare"]) + 0.5 * THICKNESS_M


def test_painted_sheets_stand_dunes_along_a_coastal_belt_and_only_there(worlds):
    painted = {"stamp_style": "painted"}
    coast = rs.Source(worlds["coast"])
    plan = rs.plan(worlds["coast"], resolution=1024, layers=["mountains"], appearance=painted)
    with_belt = ill.relief_placements(coast, plan, {})
    without = ill.relief_placements(
        rs.Source(worlds["bare"]), rs.plan(worlds["bare"], resolution=1024, layers=["mountains"],
                                           appearance=painted), {})
    added = int((with_belt["kind"] == 3).sum()) - int((without["kind"] == 3).sum())
    assert added > 10
    shore = ill._coastal_dunes(coast, plan, {}, 1024 / ill.MOUNTAIN_WIDTH_DIVISOR)
    row, col = ill._grid_index(coast, shore["x"] / 1024.0, shore["y"] / 512.0, plan)
    # Each stands on the sheet's land, at the belt or a cell from it.
    land = rs._Window(coast, plan, {"x": 0, "y": 0, "width": 1024, "height": 512}, None).land
    assert land[shore["y"].astype(int), shore["x"].astype(int)].all()
    belt = np.asarray(coast.dune_type) == COASTAL
    near = belt | np.roll(belt, 1, 0) | np.roll(belt, -1, 0) | np.roll(belt, 1, 1) | np.roll(belt, -1, 1)
    assert near[row, col].all()
    # The drift runs west, so every dune is drawn turned to it.
    assert shore["mirror"].all()
    # Drawn (inked) sheets have no dune artwork, and a world without a belt
    # carries none along its shore.
    drawn = ill.relief_placements(coast, rs.plan(worlds["coast"], resolution=1024, layers=["mountains"]), {})
    assert not (drawn["kind"] == 3).any()
    assert ill._coastal_dunes(rs.Source(worlds["bare"]), plan, {}, 16.0) is None
