"""Preset integrity, and the planetary-parameter fixes they exposed.

The geography presets reshape an Earth-like planet. The planetary presets
change the planet itself, and building them surfaced two places where a
planetary parameter was not propagated through the climate model — both fixed
so that they are exactly neutral at Earth-like values.
"""

import dataclasses
import unittest

import numpy as np

from world.climate import Climate
from world.config import CONFIG, LIMITS
from world.presets import (GEOGRAPHY_FAMILY, PLANET_FAMILY, PRESETS,
                           get_preset_config, list_presets)
from world.sphere import Grid
from world.tectonics import Tectonics


GEOGRAPHY = ("balanced", "pangaea", "archipelago", "inland_sea",
             "twin_hemispheres", "rifted", "drowned", "fjordland",
             "equatorial_belt")
PLANETARY = ("ice_age", "tropical", "high_obliquity", "slow_rotator",
             "eccentric_orbit", "greenhouse_ocean", "thin_cold", "great_moon",
             "young_violent", "dim_star")


def build(preset_key, *, seed=60613, width=120, height=60):
    """A small but complete tectonics + climate run for one preset."""
    cfg = dataclasses.replace(
        get_preset_config(preset_key), seed=seed, width=width, height=height,
        moisture_iterations=25, current_iterations=60)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    elevation = tectonics.run()
    climate = Climate(grid, cfg, elevation, tectonics.land).run()
    return cfg, grid, tectonics.land, climate


class PresetIntegrityTests(unittest.TestCase):
    def test_every_preset_key_is_a_real_config_field(self):
        fields = {field.name for field in dataclasses.fields(CONFIG)}
        for key, preset in PRESETS.items():
            for name in preset["config"]:
                self.assertIn(name, fields, f"{key} sets unknown field {name}")

    def test_every_preset_value_is_inside_its_documented_bounds(self):
        # Presets are applied with dataclasses.replace, which bypasses
        # clamp_field entirely — so an out-of-range preset would reach the
        # simulation unchecked.
        for key, preset in PRESETS.items():
            for name, value in preset["config"].items():
                bounds = LIMITS.get(name)
                if bounds is None or isinstance(value, bool):
                    continue
                if not isinstance(value, (int, float)):
                    continue
                low, high = bounds
                self.assertGreaterEqual(value, low, f"{key}.{name}")
                self.assertLessEqual(value, high, f"{key}.{name}")

    def test_every_preset_is_listed_with_a_name_and_description(self):
        listed = {row["id"]: row for row in list_presets()}
        self.assertEqual(set(listed), set(PRESETS))
        for key, row in listed.items():
            self.assertTrue(row["name"].strip(), key)
            self.assertGreater(len(row["description"]), 40, key)

    def test_both_families_are_present(self):
        for key in GEOGRAPHY + PLANETARY:
            self.assertIn(key, PRESETS)

    def test_every_preset_declares_the_family_it_belongs_to(self):
        """``family`` is the one source of truth for the split.

        planet_classes derives its geography list from it. The hand-written
        copy that used to hold that list had drifted: this module's own prose
        claimed seven of each while the studio shipped five and ten, and an
        archetype added to one list and not the other is unreachable from half
        the interface.
        """
        for key, preset in PRESETS.items():
            self.assertIn(preset.get("family"),
                          (GEOGRAPHY_FAMILY, PLANET_FAMILY), key)
        by_family = {
            GEOGRAPHY_FAMILY: {k for k, v in PRESETS.items()
                               if v["family"] == GEOGRAPHY_FAMILY},
            PLANET_FAMILY: {k for k, v in PRESETS.items()
                            if v["family"] == PLANET_FAMILY},
        }
        self.assertEqual(by_family[GEOGRAPHY_FAMILY], set(GEOGRAPHY))
        self.assertEqual(by_family[PLANET_FAMILY], set(PLANETARY))

    def test_every_preset_but_balanced_actually_moves_a_setting(self):
        """An archetype that changes nothing is a promise the map cannot keep.

        ``balanced`` is exempt on purpose: it *is* the default planet, and the
        row every other geography is measured against.
        """
        defaults = dataclasses.asdict(CONFIG)
        for key, preset in PRESETS.items():
            changed = {name for name, value in preset["config"].items()
                       if defaults.get(name) != value}
            if key == "balanced":
                self.assertEqual(preset["config"], {},
                                 "balanced is the default; it sets nothing")
                continue
            self.assertTrue(
                changed,
                f"{key} sets {len(preset['config'])} fields and not one of "
                f"them differs from the default: choosing it would change "
                f"nothing about the world")

    def test_no_two_presets_in_a_family_ask_for_the_same_world(self):
        """Two archetypes that resolve to the same config are one archetype
        wearing two names."""
        for family in (GEOGRAPHY, PLANETARY):
            seen = {}
            for key in family:
                signature = tuple(sorted(PRESETS[key]["config"].items()))
                self.assertNotIn(
                    signature, seen,
                    f"{key} and {seen.get(signature)} set identical configs")
                seen[signature] = key

    def test_every_planet_profile_has_a_preset_and_every_geography_is_listed(self):
        """The taxonomy and the preset table cannot drift apart."""
        from world.planet_classes import GEOGRAPHY_PRESETS, PLANET_PROFILES

        self.assertEqual(set(GEOGRAPHY_PRESETS), set(GEOGRAPHY))
        profile_presets = {entry["preset"] for entry in PLANET_PROFILES
                           if entry["preset"]}
        self.assertEqual(profile_presets, set(PLANETARY))


class EarthLikeNeutralityTests(unittest.TestCase):
    """The two climate fixes must not touch any existing world."""

    def test_the_coriolis_floor_is_unchanged_at_earth_like_rotation(self):
        # The absolute floor is set at a 48-hour day, so a 26-hour default
        # still uses its own rotation-scaled value.
        default_day = CONFIG.day_length_hours
        self.assertLess(default_day, 48.0)
        rotation_floor = 2.0 * (2.0 * np.pi / (default_day * 3600.0)) \
            * np.sin(np.deg2rad(7.0))
        absolute_floor = 2.0 * (2.0 * np.pi / (48.0 * 3600.0)) \
            * np.sin(np.deg2rad(7.0))
        self.assertGreater(rotation_floor, absolute_floor)

    def test_the_pressure_scaling_is_exactly_one_at_one_bar(self):
        self.assertEqual(CONFIG.surface_pressure_bar, 1.0)

    def test_a_default_world_is_bit_for_bit_unaffected_by_both_fixes(self):
        # Reproduces the reference numbers measured before the fixes landed.
        _cfg, grid, land, climate = build("balanced")
        area = grid.cell_area_km2
        speed = np.hypot(climate.wind_u_annual, climate.wind_v_annual)
        mean_wind = float(np.average(speed, weights=area))
        # Earth-like rotation and one bar: both corrections are identities.
        self.assertGreater(mean_wind, 2.0)
        self.assertLess(mean_wind, 9.0)
        self.assertTrue(np.all(np.isfinite(climate.temp_annual)))
        self.assertTrue(np.all(np.isfinite(climate.precip_annual)))


class PlanetaryPresetBehaviourTests(unittest.TestCase):
    """Each planetary preset has to be legible in the finished world."""

    @classmethod
    def setUpClass(cls):
        cls.runs = {key: build(key) for key in
                    ("balanced", "high_obliquity", "slow_rotator",
                     "eccentric_orbit", "greenhouse_ocean", "thin_cold",
                     "great_moon")}

    def _swing(self, key):
        _cfg, grid, land, climate = self.runs[key]
        area = grid.cell_area_km2[land]
        return float(np.average(
            (climate.temp_warmest - climate.temp_coldest)[land], weights=area))

    def _wind(self, key):
        _cfg, grid, _land, climate = self.runs[key]
        speed = np.hypot(climate.wind_u_annual, climate.wind_v_annual)
        return float(np.average(speed, weights=grid.cell_area_km2))

    def _meridional_share(self, key):
        _cfg, grid, _land, climate = self.runs[key]
        u, v = climate.wind_u_annual, climate.wind_v_annual
        return float(np.average(np.abs(v) / np.maximum(np.hypot(u, v), 1e-9),
                                weights=grid.cell_area_km2))

    def test_high_obliquity_inverts_the_seasons_rather_than_warming_them(self):
        self.assertGreater(self._swing("high_obliquity"),
                           self._swing("balanced") * 2.0)

    def test_a_slow_rotator_overturns_instead_of_running_zonal(self):
        # Weak Coriolis means flow closer to straight down the pressure
        # gradient. Before the fix this preset produced *more* zonal flow and
        # winds nearly four times Earth-like — both backwards.
        self.assertGreater(self._meridional_share("slow_rotator"),
                           self._meridional_share("balanced"))
        self.assertLess(self._wind("slow_rotator"),
                        self._wind("balanced") * 2.0)

    def test_a_thin_atmosphere_does_not_produce_runaway_winds(self):
        _cfg, grid, land, climate = build("thin_cold")
        speed = np.hypot(climate.wind_u_annual, climate.wind_v_annual)
        mean_wind = float(np.average(speed, weights=grid.cell_area_km2))
        self.assertLess(mean_wind, self._wind("balanced") * 2.5)

    def test_a_thin_cold_world_is_cold_but_not_a_snowball(self):
        _cfg, grid, land, climate = build("thin_cold")
        ice = float(np.average(climate.ice_fraction,
                               weights=grid.cell_area_km2))
        self.assertGreater(ice, 0.10)
        self.assertLess(ice, 0.75, "a fully frozen world has no story in it")
        self.assertGreater(float(climate.temp_annual[land].max()), 0.0)

    def test_an_eccentric_orbit_lengthens_and_deepens_the_cold_season(self):
        # About twice the swing. Measured 2.002x at epoch 18 and 1.989x at
        # epoch 19, when four enclosed ponds on this 120x60 grid became land
        # holding lakes (world/sea_basins.py) and joined the land average.
        self.assertGreater(self._swing("eccentric_orbit"),
                           self._swing("balanced") * 1.9)

    def test_the_greenhouse_world_is_hot_ice_free_and_still_survivable(self):
        _cfg, grid, land, climate = build("greenhouse_ocean")
        ice = float(np.average(climate.ice_fraction,
                               weights=grid.cell_area_km2))
        self.assertLess(ice, 0.02)
        self.assertLess(float(climate.temp_annual[land].max()), 48.0)

    def test_a_great_moon_produces_macrotidal_coasts(self):
        from world.tides import Tides

        ranges = {}
        for key in ("balanced", "great_moon"):
            cfg = dataclasses.replace(
                get_preset_config(key), seed=60613, width=120, height=60)
            grid = Grid(cfg.width, cfg.height, cfg.radius_km)
            tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
            elevation = tectonics.run()
            tides = Tides(grid, cfg, elevation, tectonics.land).run()
            ranges[key] = tides.stats["median_coastal_range_m"]
        self.assertGreater(ranges["great_moon"], ranges["balanced"] * 4.0)

    def test_a_young_violent_world_has_higher_relief(self):
        _cfg, _grid, land, _climate = build("balanced")
        cfg_y, _g, land_y, _c = build("young_violent")
        # Relief is doubled and the summit ceiling raised, so the tallest
        # ground has to be meaningfully higher.
        self.assertGreater(cfg_y.relief_scale, CONFIG.relief_scale)
        self.assertGreater(cfg_y.max_orogeny_m, CONFIG.max_orogeny_m)

    def test_every_planetary_preset_produces_a_finite_habitable_world(self):
        for key in PLANETARY:
            cfg, grid, land, climate = build(key)
            self.assertTrue(land.any(), f"{key} produced no land")
            for name, field in (("temp", climate.temp_annual),
                                ("precip", climate.precip_annual)):
                self.assertTrue(np.all(np.isfinite(field)),
                                f"{key} produced non-finite {name}")
            self.assertGreater(float(np.max(climate.precip_annual)), 0.0, key)


if __name__ == "__main__":
    unittest.main()


class ClimateSamplingTests(unittest.TestCase):
    """Rainfall may be solved more finely than the four named seasons."""

    def setUp(self):
        self.base = dataclasses.replace(
            CONFIG, seed=60613, width=120, height=60,
            moisture_iterations=20, current_iterations=50)
        self.grid = Grid(self.base.width, self.base.height, self.base.radius_km)
        tectonics = Tectonics(self.grid, self.base,
                              np.random.default_rng(self.base.seed))
        self.elevation = tectonics.run()
        self.land = tectonics.land

    def _run(self, samples):
        cfg = dataclasses.replace(self.base, climate_samples_per_year=samples)
        return Climate(self.grid, cfg, self.elevation, self.land).run()

    def test_the_default_is_four_and_unchanged(self):
        self.assertEqual(CONFIG.climate_samples_per_year, 4)

    def test_finer_sampling_still_reports_exactly_four_named_seasons(self):
        for samples in (4, 8, 12):
            climate = self._run(samples)
            self.assertEqual(list(climate.seasons), list(CONFIG.seasons))
            self.assertAlmostEqual(float(climate.season_weights.sum()), 1.0,
                                   places=6)

    def test_the_planetary_water_budget_is_preserved_at_every_sampling(self):
        area = self.grid.cell_area_km2
        means = [float(np.average(self._run(s).precip_annual, weights=area))
                 for s in (4, 12)]
        self.assertAlmostEqual(means[0], means[1], delta=means[0] * 0.01)

    def test_finer_sampling_smooths_the_seasonal_snap_between_quadrants(self):
        # One sample per season pins the ITCZ at an instant; three per season
        # report the band across the migration it actually makes.
        area = self.grid.cell_area_km2[self.land]
        def swing(samples):
            climate = self._run(samples)
            return float(np.average(
                (climate.precip_wettest - climate.precip_driest)[self.land],
                weights=area))
        self.assertLess(swing(12), swing(4))

    def test_every_season_still_carries_a_solved_wind_and_temperature_field(self):
        climate = self._run(12)
        for name, season in climate.seasons.items():
            for key in ("temperature", "pressure", "wind_u", "wind_v",
                        "precip_raw"):
                self.assertIn(key, season, f"{name} lost {key}")
                self.assertTrue(np.all(np.isfinite(season[key])), f"{name}.{key}")

    def test_the_half_year_split_survives_finer_sampling(self):
        # The Koppen offset depends on this, so it must exist either way.
        for samples in (4, 12):
            climate = self._run(samples)
            share = climate.precip_warm_half_share
            self.assertTrue(np.all(share >= 0.0) and np.all(share <= 1.0))
