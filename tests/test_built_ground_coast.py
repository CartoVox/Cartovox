"""Built ground described on a delta keeps the delta it stands on.

A stone city described around a town on a river's delta (Magusafjordr, on a
720 x 360 seed 7 world) turned the town's own cell into sea and recorded no
built ground: the rebuild grows its deltas out into the sea again from the
undelta'd coast, and the described region held them back as kept ground, so
the fan the town stood on was never built and the region covered only sea.
Built ground is described on the coast the author saw, so the fans grow as
they did and the city stands on its own one.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil

import numpy as np
import pytest

from world.config import CONFIG


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("built-ground-coast")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.override import resimulate_with_overrides
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=192, height=96, out_dir=str(built), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        with np.load(built / "world_data.npz") as saved:
            fan = saved["delta_built_ground"].astype(bool)
        assert fan.any(), "the test world builds no delta"
        h, w = fan.shape
        cell = int(np.flatnonzero(fan.reshape(-1))[0])
        row, col = divmod(cell, w)
        lat, lon = 90.0 - (row + 0.5) * 180.0 / h, -180.0 + (col + 0.5) * 360.0 / w
        edits = {"region_briefs": [{"id": "region_city", "shape": "circle", "lat": lat, "lon": lon,
                                    "radius_km": 30.0, "text": "a walled stone city"}]}
        city = root / "city"
        shutil.copytree(built, city)
        seed = int(json.loads((city / "world_config.json").read_text())["seed"])
        resimulate_with_overrides("probe", seed, "balanced", edits, output_dir=str(city),
                                  register=False, name_continuity=True,
                                  log_callback=lambda *_: None, local=False)
        yield built, city, cell
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_a_city_described_on_a_delta_stands_on_it_and_is_built_ground(worlds):
    built, city, cell = worlds
    with np.load(built / "world_data.npz") as before, np.load(city / "world_data.npz") as after:
        assert bool(after["land"].reshape(-1)[cell]), "the city's cell went back to sea"
        np.testing.assert_array_equal(after["delta_built_ground"], before["delta_built_ground"])
        sealed = after["sealed_runoff_mask"].astype(bool).reshape(-1)
        assert sealed[cell] and int(after["sealed_runoff_schema"]) == 1
    summary = json.loads((city / "world_summary.json").read_text())
    assert any(cell in area["cells"] for area in summary.get("built_ground") or [])
