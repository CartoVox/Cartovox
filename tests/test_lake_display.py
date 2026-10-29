"""Phase 3.3: cartographic lake selection must never become hydrology."""

from dataclasses import replace
import json
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world.config import CONFIG
from world.deferred_atlas import write_atlas_source
from world.lake_display import (DISPLAY_PROFILES,
                                normalise_lake_display_profile,
                                select_lakes_for_display)
from world.render import render_relief
from world.sphere import Grid


def _display_fixture():
    shape = (3, 7)
    lake_id = np.full(shape, -1, dtype=np.int32)
    lake = np.zeros(shape, dtype=bool)
    salt_pan = np.zeros(shape, dtype=bool)
    regime = np.zeros(shape, dtype=np.int8)
    depth = np.zeros(shape, dtype=np.float32)
    nodes = []
    rows = [
        # id, area, depth, regime, open, residence
        (0, 6000.0, 15.0, "closed_fresh", False, 1.0),
        (1, 30000.0, 25.0, "closed_fresh", False, 2.0),
        (2, 15000.0, 90.0, "closed_fresh", False, 2.0),
        (3, 13000.0, 20.0, "open", True, 1.0),
        (4, 13000.0, 20.0, "closed_fresh", False, 12.0),
        (5, 7000.0, 20.0, "closed_fresh", False, 1.0),
        (6, 30000.0, 20.0, "seasonal_salt_pan", False, 1.0),
    ]
    regime_value = {
        "open": 1, "closed_fresh": 2, "seasonal_salt_pan": 5,
    }
    for identity, area, maximum_depth, kind, is_open, residence in rows:
        row, col = 1, identity
        lake_id[row, col] = identity
        (salt_pan if kind == "seasonal_salt_pan" else lake)[row, col] = True
        regime[row, col] = regime_value[kind]
        depth[row, col] = maximum_depth
        nodes.append(SimpleNamespace(
            id=identity, regime=kind, hydrologically_open=is_open,
            area_km2=area, maximum_depth_m=maximum_depth,
            outlet_cell=0 if is_open else -1,
            residence_time_years=residence,
        ))
    grid = SimpleNamespace(cell_area_km2=np.full(shape, 5000.0))
    hydro = SimpleNamespace(
        lake=lake, salt_pan=salt_pan, lake_id=lake_id,
        lake_regime_id=regime, lake_depth_m=depth,
        lake_outlet=np.zeros(shape, dtype=bool), lake_nodes=nodes,
    )
    names = {"lake_sites": [{"row": 1, "col": 0, "name": "Little Name"}]}
    return grid, hydro, names


def _visible_ids(selection, hydro):
    visible = selection.lake | selection.salt_pan
    return set(int(value) for value in hydro.lake_id[visible])


def test_profiles_are_physical_stable_and_accept_all_as_scientific_alias():
    assert set(DISPLAY_PROFILES) == {"scientific", "balanced", "major"}
    assert normalise_lake_display_profile("all") == "scientific"
    assert normalise_lake_display_profile("unknown") == "balanced"
    assert DISPLAY_PROFILES["balanced"]["area_km2"] == 24000.0
    assert DISPLAY_PROFILES["major"]["area_km2"] == 100000.0


def test_balanced_retains_named_area_depth_outlet_and_residence_significance():
    grid, hydro, names = _display_fixture()
    selected = select_lakes_for_display(
        grid, hydro, names=names, profile="balanced")

    assert _visible_ids(selected, hydro) == {0, 1, 2, 3, 4}
    assert selected.provenance["displayed_count"] == 5
    assert selected.provenance["hidden_count"] == 2
    assert selected.provenance["retention_reasons"] == {
        "named": 1,
        "area": 1,
        "depth": 1,
        "outlet": 1,
        "residence_time": 1,
        "below_threshold": 2,
    }


def test_scientific_keeps_all_and_major_keeps_named_landmarks():
    grid, hydro, names = _display_fixture()
    scientific = select_lakes_for_display(
        grid, hydro, names=names, profile="scientific")
    major = select_lakes_for_display(
        grid, hydro, names=names, profile="major")

    assert _visible_ids(scientific, hydro) == set(range(7))
    assert _visible_ids(major, hydro) == {0}
    assert scientific.provenance["scientific_data_unchanged"] is True


def test_selecting_display_profiles_does_not_mutate_hydrology_fields():
    grid, hydro, names = _display_fixture()
    fields = ("lake", "salt_pan", "lake_id", "lake_regime_id",
              "lake_depth_m", "lake_outlet")
    before = {field: getattr(hydro, field).tobytes() for field in fields}

    for profile in ("scientific", "balanced", "major"):
        select_lakes_for_display(grid, hydro, names=names, profile=profile)

    assert {field: getattr(hydro, field).tobytes() for field in fields} == before


def test_relief_profile_changes_pixels_not_authoritative_lake_cells(tmp_path):
    grid = Grid(14, 7, 6371.0)
    shape = (7, 14)
    land = np.ones(shape, dtype=bool)
    elevation = np.full(shape, 300.0)
    lake = np.zeros(shape, dtype=bool)
    lake[3, 7] = True
    lake_id = np.full(shape, -1, dtype=np.int32)
    lake_id[lake] = 0
    hydro = SimpleNamespace(
        lake=lake, salt_pan=np.zeros(shape, dtype=bool), lake_id=lake_id,
        lake_regime_id=np.where(lake, 2, 0).astype(np.int8),
        lake_depth_m=np.where(lake, 20.0, 0.0),
        lake_outlet=np.zeros(shape, dtype=bool),
        lake_nodes=[SimpleNamespace(
            id=0, regime="closed_fresh", hydrologically_open=False,
            area_km2=7000.0, maximum_depth_m=20.0, outlet_cell=-1,
            residence_time_years=1.0)],
        is_river=np.zeros(shape, dtype=bool),
        drainage_km2=np.zeros(shape), river_reaches=[], rivers=[], deltas=[],
    )
    before = lake.tobytes()
    common = dict(draw_graticule=False, draw_titles=False,
                  data_map_detail_scale=1, data_map_coast_detail=0.0)
    render_relief(
        grid, replace(CONFIG, lake_display_profile="scientific", **common),
        elevation, land, hydro, tmp_path / "scientific.png")
    render_relief(
        grid, replace(CONFIG, lake_display_profile="major", **common),
        elevation, land, hydro, tmp_path / "major.png")

    scientific = np.asarray(Image.open(tmp_path / "scientific.png"))
    major = np.asarray(Image.open(tmp_path / "major.png"))
    assert not np.array_equal(scientific, major)
    assert lake.tobytes() == before


def test_deferred_atlas_source_persists_light_lake_measurements(tmp_path):
    _grid, hydro, _names = _display_fixture()
    empty = SimpleNamespace()
    path = write_atlas_source(str(tmp_path), hydro, empty, empty, empty)
    payload = json.loads(open(path, encoding="utf-8").read())

    assert payload["schema_version"] == 2
    assert payload["hydrology"]["lake_nodes"][0] == {
        "id": 0,
        "regime": "closed_fresh",
        "hydrologically_open": False,
        "area_km2": 6000.0,
        "maximum_depth_m": 15.0,
        "outlet_cell": -1,
        "residence_time_years": 1.0,
    }
    assert "cells" not in payload["hydrology"]["lake_nodes"][0]


def test_generation_controls_explain_that_lake_detail_is_presentation_only():
    markup = open("web/index.html", encoding="utf-8").read()
    script = open("web/app.js", encoding="utf-8").read()
    script += open(
        "web/create-generation-controls.js", encoding="utf-8").read()

    assert 'id="header-lake-display-profile"' in markup
    assert "Scientific · show every solved lake" in markup
    assert "lake data stays complete" in markup
    assert "lakeDisplayProfile" in script
    assert "lake_profile" in script


def test_a_closed_lake_a_river_ends_in_is_drawn_however_small():
    # Lake 5 (7,000 km2, shallow, closed) is hidden; once a river's worth of
    # land drains into it, it is where that river ends, and is drawn.
    grid, hydro, names = _display_fixture()
    terminus = DISPLAY_PROFILES["balanced"]["terminus_catchment_km2"]
    hydro.drainage_km2 = np.zeros(hydro.lake.shape)
    hydro.drainage_km2[1, 5] = terminus
    # An open lake gathering as much is not a river's end: it is crossed.
    hydro.drainage_km2[1, 3] = 10 * terminus
    selected = select_lakes_for_display(grid, hydro, names=names, profile="balanced")
    assert _visible_ids(selected, hydro) == {0, 1, 2, 3, 4, 5}
    assert selected.provenance["retention_reasons"]["river_terminus"] == 1
    assert selected.provenance["retention_reasons"]["outlet"] == 1
    # A major map keeps only the ends of the largest rivers.
    major = select_lakes_for_display(grid, hydro, names=names, profile="major")
    assert 5 not in _visible_ids(major, hydro)
