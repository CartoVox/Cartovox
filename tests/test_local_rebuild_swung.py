"""A local rebuild on a world whose channels swing (world/channel_wander.py).

Sketch, Quick and Full worlds swing their channels on even ground; the small
world of tests/test_local_rebuild.py is too coarse for the swing's waves and
routes without it. Here the swing is forced on for a world of that size, and
an edit lowers ground beside a basin divide: the cells across the divide read
their slope off the moved ground, and their runoff runs down channels the
edit's basins never held. Outside the footprint the world is the saved world
to the last bit; inside it the rain is nearer a full rebuild's than the
saved rain is.
"""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world.config import CONFIG
from tests.test_local_rebuild import _fields, _footprint, _rebuild, _ridge_site


@pytest.fixture(scope="module")
def swung(tmp_path_factory):
    from world import channel_wander
    root = tmp_path_factory.mktemp("local-rebuild-swung")
    with pytest.MonkeyPatch.context() as patch:
        # The 192 x 96 grid's cells would stretch the waves 7.3 times.
        patch.setattr(channel_wander, "MAX_COARSE_STRETCH", 8.0)
        patch.setenv("CARTOVOX_DATA_DIR", str(root / "data"))
        from generate import build_world
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=192, height=96, out_dir=str(built), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        lat, lon = _ridge_site(built)
        edits = {"elevation_nudges": [{
            "id": "edit_swung_hollow", "lat": lat + 4.0, "lon": lon, "radius_km": 110.0,
            "mode": "delta", "delta_m": -400.0, "strength": 1.0, "aspect": 2.0,
            "bearing_deg": 0.0}]}
        local, local_log, captured = _rebuild(built, root / "local", edits, True)
        full, _full_log, _captured = _rebuild(built, root / "full", edits, False)
        yield SimpleNamespace(built=built, local=local, local_log=local_log, full=full,
                              edits=edits, influence=_footprint(built, edits, captured))


def test_the_world_swings_its_channels(swung):
    from world.channel_wander import wander_field
    from world.sphere import Grid
    radius = float(json.loads((swung.built / "world_config.json").read_text())["radius_km"])
    assert wander_field(Grid(192, 96, radius), 7) is not None


def test_outside_the_footprint_a_swung_world_is_the_saved_world(swung):
    assert "solves that area again" in swung.local_log
    assert "not possible" not in swung.local_log
    outside = ~swung.influence.masks["ground"]
    names = ("elevation", "precip_annual", "temp_annual", "temp_coldest", "is_river", "lake",
             "drainage_km2", "channel_receiver", "biome_id", "discharge_mean_m3s",
             "runoff_annual_mm", "aridity", "soil_fertility", "terrain_slope_m_m",
             "substrate_permeability", "soil_water_surplus_mm")
    saved, local = _fields(swung.built, *names), _fields(swung.local, *names)
    for name in names:
        assert saved[name][outside].tobytes() == local[name][outside].tobytes(), name


def test_inside_the_footprint_a_swung_world_is_nearer_a_full_rebuild(swung):
    inside = swung.influence.masks["climate"] & _fields(swung.built, "land")["land"]
    saved, local, full = (_fields(world, "precip_annual")["precip_annual"].astype(float)[inside]
                          for world in (swung.built, swung.local, swung.full))

    def relative(a, b):
        return float(np.mean(np.abs(a - b) / np.maximum(b, 50.0)))

    assert relative(local, full) < relative(saved, full)
