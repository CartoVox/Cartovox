"""Phase 8.2 — ridge skeletons: evidence, centerlines, provenance, honesty."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from world import ridge_skeleton as rs
from world.sphere import Grid
from world.tectonics import ARC, COLLIDE, SUBDUCT


WIDTH, HEIGHT = 96, 48


def _grid() -> Grid:
    return Grid(WIDTH, HEIGHT, 6371.0)


def _continent(margin: int = 6) -> np.ndarray:
    land = np.zeros((HEIGHT, WIDTH), dtype=bool)
    land[margin:HEIGHT - margin, margin:WIDTH - margin] = True
    return land


def _ridge_elevation(rows, cols, height_m=3200.0, half_width=2.0):
    """A gaussian crest through the listed (row, col) points on a 300 m plain."""
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    elevation = np.full((HEIGHT, WIDTH), 300.0)
    points = np.column_stack([rows, cols])
    for row, col in points:
        bump = height_m * np.exp(-((yy - row) ** 2 + (xx - col) ** 2)
                                 / (2 * half_width ** 2))
        elevation = np.maximum(elevation, 300.0 + bump)
    return elevation


def _straight(row=24, c0=20, c1=76):
    cols = np.arange(c0, c1 + 1)
    return _ridge_elevation(np.full(cols.shape, row), cols)


def _analysis(elevation, land=None, **kwargs):
    land = _continent() if land is None else land
    ocean_floor = np.where(land, elevation, -3000.0)
    return rs.build_ridge_skeleton(_grid(), ocean_floor, land, **kwargs)


def test_straight_ridge_yields_one_land_only_system_with_a_centerline():
    analysis = _analysis(_straight())
    report = analysis["report"]
    assert report["system_count"] == 1
    system = report["systems"][0]
    assert system["id"] == 1
    assert system["centerlines"]
    assert system["length_km"] > 0
    assert system["provenance"] == "uplifted_interior"
    assert report["checks"]["skeleton_on_land"] is True
    assert report["checks"]["skeleton_inside_candidate_evidence"] is True
    assert report["checks"]["centerlines_present_for_every_system"] is True
    skeleton = analysis["skeleton"]
    rows = np.nonzero(skeleton)[0]
    assert rows.size and np.all(np.abs(rows - 24) <= 1)
    # Evidence lives on land and never edits the elevation it describes.
    assert analysis["evidence"].dtype == np.float32
    assert float(analysis["evidence"][~_continent()].max()) == 0.0
    assert not np.any(analysis["skeleton"] & ~_continent())


def test_fork_is_reported_and_saddle_keeps_one_system():
    trunk_cols = np.arange(20, 60)
    branch = np.arange(0, 16)
    rows = np.concatenate([np.full(trunk_cols.shape, 24), 24 - branch, 24 + branch])
    cols = np.concatenate([trunk_cols, 60 + branch, 60 + branch])
    fork = _analysis(_ridge_elevation(rows, cols))
    assert fork["report"]["system_count"] == 1
    assert fork["report"]["systems"][0]["fork_count"] >= 1
    assert fork["report"]["systems"][0]["endpoint_count"] >= 3

    cols = np.arange(20, 76)
    heights = np.where(np.abs(cols - 48) < 6, 1900.0, 3200.0)
    saddle = np.full((HEIGHT, WIDTH), 300.0)
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    for col, height in zip(cols, heights):
        saddle = np.maximum(saddle, 300.0 + height * np.exp(
            -((yy - 24) ** 2 + (xx - col) ** 2) / 8.0))
    result = _analysis(saddle)
    assert result["report"]["system_count"] == 1
    assert result["report"]["systems"][0]["length_km"] > 0


def test_parallel_ranges_stay_separate_and_rank_longest_first():
    long_cols = np.arange(14, 82)
    short_cols = np.arange(30, 60)
    elevation = np.maximum(
        _ridge_elevation(np.full(long_cols.shape, 16), long_cols),
        _ridge_elevation(np.full(short_cols.shape, 32), short_cols))
    analysis = _analysis(elevation)
    systems = analysis["report"]["systems"]
    assert len(systems) == 2
    assert systems[0]["length_km"] >= systems[1]["length_km"]
    assert abs(systems[0]["centroid_latitude"]) != abs(systems[1]["centroid_latitude"])
    ids = analysis["skeleton_id"]
    assert set(np.unique(ids[ids > 0]).tolist()) == {1, 2}


def test_island_arc_provenance_and_no_ocean_crossing():
    land = np.zeros((HEIGHT, WIDTH), dtype=bool)
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    centres = [(14 + int(0.35 * (col - 20)), col) for col in range(20, 80, 12)]
    elevation = np.full((HEIGHT, WIDTH), -2500.0)
    for row, col in centres:
        island = (yy - row) ** 2 + (xx - col) ** 2 <= 9
        land |= island
        elevation = np.where(island, 300.0 + 2600.0 * np.exp(
            -((yy - row) ** 2 + (xx - col) ** 2) / 3.0), elevation)
    boundary = np.zeros((HEIGHT, WIDTH), dtype=np.int8)
    boundary[land] = ARC
    analysis = rs.build_ridge_skeleton(
        _grid(), elevation, land, boundary_type=boundary,
        boundary_intensity=np.where(land, 1.0, 0.0))
    assert not np.any(analysis["skeleton"] & ~land)
    assert analysis["report"]["checks"]["skeleton_on_land"] is True
    for system in analysis["report"]["systems"]:
        assert system["provenance"] == "volcanic_island_arc"
    # Islands are separate components: no centerline bridges the sea.
    assert analysis["report"]["system_count"] == len(centres) or (
        analysis["report"]["system_count"] == 0)


def test_collision_and_subduction_boundaries_label_provenance():
    elevation = _straight()
    boundary = np.zeros((HEIGHT, WIDTH), dtype=np.int8)
    boundary[22:27, 20:77] = COLLIDE
    collision = _analysis(elevation, boundary_type=boundary,
                          boundary_intensity=np.where(boundary > 0, 1.0, 0.0))
    assert collision["report"]["systems"][0]["provenance"] == (
        "boundary_driven_collision")
    boundary[boundary == COLLIDE] = SUBDUCT
    subduction = _analysis(elevation, boundary_type=boundary,
                           boundary_intensity=np.where(boundary > 0, 1.0, 0.0))
    assert subduction["report"]["systems"][0]["provenance"] == (
        "boundary_driven_subduction")


def test_broad_massif_and_flat_world_are_honest():
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    massif = np.full((HEIGHT, WIDTH), 300.0)
    plateau = ((yy - 24) ** 2) / 36.0 + ((xx - 48) ** 2) / 400.0 <= 1.0
    massif = np.where(plateau, 2600.0, massif)
    analysis = _analysis(massif)
    assert analysis["report"]["system_count"] >= 1
    assert not np.any(analysis["skeleton"] & ~plateau)

    flat = _analysis(np.full((HEIGHT, WIDTH), 300.0))
    assert flat["report"]["system_count"] == 0
    assert not flat["skeleton"].any()


def test_export_fields_files_and_map_layers(tmp_path):
    analysis = _analysis(_straight())
    fields = rs.ridge_export_fields(analysis)
    assert set(fields) == set(rs.RIDGE_FIELD_NAMES)
    assert fields["ridge_evidence"].dtype == np.float32
    assert fields["ridge_skeleton_id"].dtype == np.int16
    assert fields["ridge_skeleton_schema"].tolist() == [rs.SCHEMA_VERSION]
    report = rs.write_ridge_skeleton(str(tmp_path), analysis)
    saved = json.loads((tmp_path / rs.REPORT_FILENAME).read_text(encoding="utf-8"))
    assert saved["system_count"] == report["system_count"] == 1
    geojson = json.loads((tmp_path / rs.GEOJSON_FILENAME).read_text(encoding="utf-8"))
    assert geojson["type"] == "FeatureCollection"
    assert geojson["features"][0]["geometry"]["type"] == "LineString"
    assert geojson["features"][0]["properties"]["provenance"] == "uplifted_interior"
    layers = rs.ridge_systems_fields({
        "ridge_evidence": fields["ridge_evidence"],
        "ridge_skeleton_id": fields["ridge_skeleton_id"],
        "land": _continent(),
    })
    assert set(layers) == {"ridge_evidence", "ridge_centerline"}
    assert np.nanmax(layers["ridge_centerline"]) == 1.0
    assert np.isnan(layers["ridge_centerline"][0, 0])
    assert rs.saved_skeleton_mask({"elevation": np.zeros((2, 2))}) is None
    mask = rs.saved_skeleton_mask({"ridge_skeleton_id": fields["ridge_skeleton_id"]})
    assert mask.dtype == bool and mask.any()


def test_atlas_symbols_follow_the_centerline_when_a_skeleton_exists():
    from world.atlas import _ridge_points

    elev = _straight().astype(np.float32)
    mask = elev > 780.0
    rng = np.random.default_rng(3)
    baseline = _ridge_points(elev, mask, rng, min_sep_px=3.0, broad_px=6)
    crest = np.zeros_like(mask)
    crest[24, 20:77] = True
    guided = _ridge_points(elev, mask, np.random.default_rng(3),
                           min_sep_px=3.0, broad_px=6, crest=crest)
    assert baseline and guided
    top = [(y, x) for y, x, frac in guided if frac == 1.0]
    assert top and all(y == 24 for y, _x in top)
    # No crest supplied means the historical behaviour, unchanged.
    again = _ridge_points(elev, mask, np.random.default_rng(3),
                          min_sep_px=3.0, broad_px=6)
    assert again == baseline


def test_runtime_systems_hold_their_skeleton_as_cells_not_a_grid_mask():
    """A world has hundreds of systems: a whole-grid mask each was held to the
    end of the build. The numbering reads the same cells either way."""
    analysis = _analysis(_straight())
    system = analysis["systems"][0]
    assert "skeleton_mask" not in system
    cells = system["skeleton_cells"]
    assert cells.ndim == 1 and cells.size
    numbered = np.flatnonzero(analysis["skeleton_id"] == system["id"])
    np.testing.assert_array_equal(np.sort(cells), numbered)
