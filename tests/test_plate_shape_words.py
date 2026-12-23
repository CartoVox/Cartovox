"""A disc has a hub; a flat sheet has a middle. Plate readings say so."""

from __future__ import annotations

import json
import re

import numpy as np

from tests.professionalization_world import build_professionalization_world
from world.hover_reading import read_point
from world.manifest import atomic_write_json

WORDS = re.compile(r"latitude|equator|hemisphere|longitude|polar|poleward", re.I)


def _plates(world):
    with np.load(world / "world_data.npz", allow_pickle=False) as saved:
        fields = {name: saved[name] for name in saved.files}
    shape = fields["land"].shape
    fields.update(
        plate_id=np.zeros(shape, dtype=np.int16),
        plate_velocity_east=np.full(shape, 0.01),
        plate_velocity_north=np.zeros(shape),
        boundary_type=np.zeros(shape, dtype=np.int8),
    )
    np.savez_compressed(world / "world_data.npz", **fields)
    atomic_write_json(str(world / "tectonic_provenance.json"), {"plates": [dict(
        id=0, area_mkm2=1.2, oceanic_crust_reference_age_myr=40,
        angular_speed_deg_per_myr=0.5,
        euler_pole={"latitude_deg": 22, "longitude_deg": -35})]})
    return world


def _line(world):
    reading = read_point(str(world), 20.0, 10.0, layer="tectonics")
    return str((reading.get("layer_reading") or {}).get("line") or "")


def test_a_globe_plate_reading_still_names_an_euler_pole_in_degrees(tmp_path):
    world = _plates(build_professionalization_world(tmp_path))
    line = _line(world)
    assert "Euler pole 22°, -35°" in line


def test_a_disc_plate_reading_names_the_hub_not_degrees(tmp_path):
    world = _plates(build_professionalization_world(tmp_path))
    manifest = json.loads((world / "world.json").read_text(encoding="utf-8"))
    manifest["region_world"] = {"shape": "disc", "region": "disc-home",
                                "disc": {"diameter_km": 2000, "rim_km": 1000,
                                         "globe_radius_km": 871.723, "rim_deg": 70}}
    (world / "world.json").write_text(json.dumps(manifest), encoding="utf-8")
    line = _line(world)
    assert "hub" in line.lower()
    assert "22°" not in line
    assert not WORDS.search(line), line


def test_a_flat_plate_reading_names_the_middle_not_degrees(tmp_path):
    world = _plates(build_professionalization_world(tmp_path))
    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    config["world_shape"] = "flat"
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    line = _line(world)
    assert "middle" in line.lower()
    assert "22°" not in line
    assert not WORDS.search(line), line
