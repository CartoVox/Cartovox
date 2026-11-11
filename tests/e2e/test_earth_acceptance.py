"""An Earth-like world, built for real, falls inside Earth's bands (T-9).

world/earth_reference.py sets a generated Earth-like world beside the real
Earth in every health report, and its unit tests feed it made-up profiles.
This builds one: the balanced geography on Earth's planet at Sketch, about
45 seconds, through the same pipeline the Studio runs, and reads the
comparison the build published. A model change that moves the rain belts,
dries the land or flattens the continents out of Earth's range fails here.

It runs with the browser suite (the release gate) because of its build time;
it needs no browser.
"""
from __future__ import annotations

import dataclasses
import json

import pytest

pytestmark = pytest.mark.e2e

SEED = 60613


def test_an_earthlike_sketch_world_falls_inside_earths_bands(tmp_path):
    from generate import build_world
    from world import earth_reference as earth
    from world.generation_quality import enforce_studio_quality
    from world.presets import get_preset_config

    cfg = dataclasses.replace(get_preset_config("balanced"), seed=SEED)
    cfg, _ = enforce_studio_quality(cfg, tier="sketch")
    cfg = dataclasses.replace(cfg, out_dir=str(tmp_path / "world"))
    assert earth.is_earthlike(cfg)
    build_world(cfg, atlas_enabled=False)

    health = json.loads((tmp_path / "world" / "simulation_health.json").read_text())
    rows = {row["id"]: row["evidence"] for row in health["checks"]
            if row["id"].startswith("earth.")}
    assert set(rows) == {"earth.land_fraction", "earth.hypsometry", "earth.zonal_rain",
                         "earth.dry_land"}

    # Land: the balanced geography aims at Earth's share.
    assert abs(rows["earth.land_fraction"]["world"] - earth.LAND_FRACTION) <= 0.03
    # Height: Earth's continents, within a factor of two at each height
    # (above 5 km, where Earth has half a percent, none at all is also Earth-like).
    above = rows["earth.hypsometry"]
    for height, share in earth.HYPSOMETRY:
        world = above[f"world_above_{int(height)}_m"]
        low = 0.0 if height >= 5000 else share / 2
        assert low <= world <= share * 2, (height, world)
    # Rain by latitude: the ITCZ, both subtropical minima and both storm-track
    # maxima in Earth's bands, each storm track wetter than its dry belt.
    zonal = rows["earth.zonal_rain"]
    assert zonal["earth_like"], zonal
    assert earth._in_band(zonal["itcz_lat"], earth.ITCZ_BAND)
    for side in ("north", "south"):
        assert earth._in_band(zonal[f"subtropical_min_{side}_lat"], earth.SUBTROPICAL_BAND), side
        assert earth._in_band(zonal[f"midlatitude_max_{side}_lat"], earth.MIDLATITUDE_BAND), side
        assert zonal[f"storm_track_wetter_{side}"], side
    # Dry land: a fifth to three tenths of the land under 250 mm a year.
    low, high = earth.DRY_LAND_SHARE
    assert low <= rows["earth.dry_land"]["world"] <= high, rows["earth.dry_land"]
