"""The rules of the world: one Advanced group, each rule exact at its default.

The defaults are proven byte for byte on a whole Sketch world in
docs/scientific-evidence/rules-of-the-world-2026-11-06; these pin the group,
the kernels' arithmetic at the defaults, and the direction each rule moves.
"""

import dataclasses
from types import SimpleNamespace

import numpy as np

from world.biomes import dry_line, koppen_offset
from world.config import CONFIG, LIMITS, RULE_FIELDS, RULES_GROUP, config_schema
from world.erosion_flow import contributing_area
from world.hydrology import (HILLSLOPE_WEAR_CEILING, STREAM_POWER_K, STREAM_POWER_M,
                             STREAM_POWER_PIVOT_KM2, erosion_increment,
                             stream_power_surface)
from world.setting_help import DEFINITIONS, HINTS, LABEL_OVERRIDES
from world.terrain_metrics import maximum_descent
from tests.test_stream_power import _ground


def test_the_rules_are_one_group_in_their_own_order_each_bounded_and_explained():
    groups = config_schema(CONFIG)
    rules = [group for group in groups if group["id"] == RULES_GROUP]
    assert len(rules) == 1
    assert [field["name"] for field in rules[0]["fields"]] == list(RULE_FIELDS)
    elsewhere = {field["name"] for group in groups if group["id"] != RULES_GROUP
                 for field in group["fields"]}
    assert not elsewhere & set(RULE_FIELDS)
    for name in RULE_FIELDS:
        lo, hi = LIMITS[name]
        assert lo <= getattr(CONFIG, name) <= hi, name
        assert DEFINITIONS[name] and LABEL_OVERRIDES[name], name
    for name in ("wind_strength", "wind_belt_strength", "stream_power_area_exponent",
                 "dry_line_scale"):
        assert HINTS[name], name


def _climate(share):
    return SimpleNamespace(temp_annual=np.array([[-5.0, 10.0, 25.0]]),
                           precip_annual=np.array([[300.0, 600.0, 900.0]]),
                           precip_warm_half_share=np.array([[share, share, share]]))


def test_the_dry_line_is_koppens_at_one_and_scales_whole():
    climate = _climate(0.8)
    koppen = np.maximum(20.0 * climate.temp_annual + koppen_offset(CONFIG, climate), 60.0)
    assert np.array_equal(dry_line(CONFIG, climate), koppen)
    wider = dataclasses.replace(CONFIG, dry_line_scale=1.5)
    assert np.allclose(dry_line(wider, climate), 1.5 * koppen)
    # A steered temperature stands in for the climate's own.
    assert np.array_equal(dry_line(CONFIG, climate, climate.temp_annual + 0.0), koppen)


def test_the_default_exponent_is_the_old_law_and_the_pivot_river_cuts_the_same():
    grid, z, land = _ground()
    slope = maximum_descent(grid, z)
    area = contributing_area(grid, z, land)
    K = STREAM_POWER_K
    default = stream_power_surface(grid, z, land, area, slope, K)
    assert np.array_equal(stream_power_surface(grid, z, land, area, slope, K,
                                               m=STREAM_POWER_M), default)
    # At the pivot catchment every exponent asks for the same cut.
    pivot = np.full(z.shape, STREAM_POWER_PIVOT_KM2)
    at_pivot = stream_power_surface(grid, z, land, pivot, slope, K)
    for m in (0.3, 0.6):
        assert np.allclose(stream_power_surface(grid, z, land, pivot, slope, K, m=m), at_pivot)
    # Past it a larger exponent cuts deeper; under it shallower.
    big = np.full(z.shape, 100.0 * STREAM_POWER_PIVOT_KM2)
    small = np.full(z.shape, STREAM_POWER_PIVOT_KM2 / 100.0)
    cut = lambda A, m: (z - stream_power_surface(grid, z, land, A, slope, K, m=m))[land].sum()
    assert cut(big, 0.6) > cut(big, 0.45) > cut(big, 0.3)
    assert cut(small, 0.6) < cut(small, 0.45) < cut(small, 0.3)


def test_erosion_rate_wears_the_slopes_too_and_the_wear_has_a_ceiling():
    grid, z, land = _ground()
    slope = maximum_descent(grid, z)
    area = contributing_area(grid, z, land)

    def diffusion(**changes):
        cfg = dataclasses.replace(CONFIG, **changes)
        return erosion_increment(grid, z, land, area, slope, cfg)["diffusion"]

    base = diffusion()
    assert np.allclose(diffusion(erosion_strength=2.0), 2.0 * base)
    assert np.allclose(diffusion(erosion_strength=3.0, hillslope_diffusion_scale=4.0),
                       HILLSLOPE_WEAR_CEILING * base)
    # At 1 the hillslope scale alone sets the wear, exactly as before.
    assert np.array_equal(diffusion(hillslope_diffusion_scale=2.5), base * 2.5)
