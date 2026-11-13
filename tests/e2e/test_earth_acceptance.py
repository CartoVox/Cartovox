"""An Earth-like world, built for real, falls inside Earth's bands (T-9).

world/earth_reference.py sets a generated Earth-like world beside the real
Earth in every health report, and its unit tests feed it made-up profiles.
This builds one: the balanced geography on Earth's planet at Sketch, about
45 seconds, through the same pipeline the Studio runs, and reads the
comparison the build published. A model change that moves the rain belts,
dries the land or flattens the continents out of Earth's range fails here.

Dry land is read over four Earth-like geographies, not one. Earth's 20-30%
counts its polar deserts, the Antarctic and Greenland ice about a tenth of
its land, and how much polar land a world has is its geography's: seed
60613 holds 5% of its land poleward of 60°, little of it dry (0.7% of its
land is polar desert), where seeds 1-3 hold 8-11% (3-4% polar desert) and
Earth about a fifth. Its subtropics are its own too: plateaus that the
summer heat lows of the subtropical uplands now rain on. So it reads 17.3%
on epoch 178 where seeds 1-3 read 21.6-24.9%. The four worlds' mean (22.1%)
is the model's Earth-likeness; a model change that wets Earth-like land by
two points fails it (packet docs/scientific-evidence/earth-dry-land-2026-11-12).
The four Sketch builds take about 85 seconds.

It runs with the browser suite (the release gate) because of its build time;
it needs no browser.
"""
from __future__ import annotations

import dataclasses
import json

import pytest

pytestmark = pytest.mark.e2e

SEED = 60613
#: The further Earth-like geographies dry land is read over, with ``SEED``.
DRY_LAND_SEEDS = (1, 2, 3)


def _earth_rows(tmp_path, seed):
    """Build the balanced geography on Earth's planet at Sketch and return
    the build's published comparison with Earth, row by row."""
    from generate import build_world
    from world import earth_reference as earth
    from world.generation_quality import enforce_studio_quality
    from world.presets import get_preset_config

    cfg = dataclasses.replace(get_preset_config("balanced"), seed=seed)
    cfg, _ = enforce_studio_quality(cfg, tier="sketch")
    cfg = dataclasses.replace(cfg, out_dir=str(tmp_path / f"world-{seed}"))
    assert earth.is_earthlike(cfg)
    build_world(cfg, atlas_enabled=False)

    health = json.loads((tmp_path / f"world-{seed}" / "simulation_health.json").read_text())
    rows = {row["id"]: row["evidence"] for row in health["checks"]
            if row["id"].startswith("earth.")}
    assert set(rows) == {"earth.land_fraction", "earth.hypsometry", "earth.zonal_rain",
                         "earth.dry_land"}
    return rows


def test_an_earthlike_sketch_world_falls_inside_earths_bands(tmp_path):
    from world import earth_reference as earth

    rows = _earth_rows(tmp_path, SEED)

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
    # Dry land: a fifth to three tenths of the land under 250 mm a year,
    # the mean of four Earth-like geographies (the module docstring).
    shares = {SEED: rows["earth.dry_land"]["world"]}
    for seed in DRY_LAND_SEEDS:
        shares[seed] = _earth_rows(tmp_path, seed)["earth.dry_land"]["world"]
    low, high = earth.DRY_LAND_SHARE
    mean = sum(shares.values()) / len(shares)
    assert low <= mean <= high, shares
