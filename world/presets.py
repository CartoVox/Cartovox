"""
Curated world archetype presets for fantasy cartography.

Two families live here. The first seven shape *geography* — where the cratons
sit, how they cluster, how much ocean there is — on a planet that is otherwise
Earth-like. The second seven change the *planet*, and leave the geography to
whatever those conditions produce.

The second family exists because the simulation already supported it and
nothing exercised it. Obliquity runs to 90 degrees, eccentricity to 0.92,
stellar luminosity across three orders of magnitude, surface pressure from 0.05
to 20 bar, and lunar mass to a thousand Moons. Each planetary preset is chosen
to make one of those levers legible in the finished world rather than to stack
extremes: a reader should be able to look at the map and say what is different
about this planet.

Every value here is applied with ``dataclasses.replace``, which bypasses
``clamp_field`` — so the numbers must already sit inside ``config.LIMITS``.
``tests/test_presets.py`` enforces that.
"""

from dataclasses import replace
from .config import PlanetConfig, CONFIG

PRESETS = {
    "balanced": {
        "name": "Balanced Earth-like",
        "description": "Diverse mix of 4-6 continents, island chains, varying mountain ranges and varied climate zones.",
        "config": {}
    },
    "pangaea": {
        "name": "Pangaea / Supercontinent",
        "description": "A single gargantuan landmass surrounded by a planetary ocean, with vast arid interior deserts.",
        "config": {
            "n_cratons": 14,
            "n_assemblies": 1,
            "lone_craton_chance": 0.08,
            "craton_radius_km": 1800.0,
            "craton_warp": 0.09,
            "continental_crust_fraction": 0.38,
            "target_land_fraction": 0.32,
            "n_microcontinents": 3,
            "craton_max_latitude_deg": 50.0,
            "lake_evaporation_scale": 1.28,
            "lake_seepage_mm_yr": 125.0,
            "groundwater_baseflow_fraction": 0.52,
            "river_perennial_min_fraction": 0.18,
            "sediment_supply_scale": 1.15,
            "landscape_erosional_age_myr": 32.0,
        }
    },
    "archipelago": {
        "name": "Shattered Archipelago",
        "description": "Fragmented microcontinents, extensive island arcs, and shallow seas for seafaring empires.",
        "config": {
            "n_cratons": 18,
            "n_assemblies": 8,
            "lone_craton_chance": 0.75,
            "craton_radius_km": 950.0,
            "craton_warp": 0.22,
            "continental_crust_fraction": 0.32,
            "target_land_fraction": 0.23,
            "n_microcontinents": 16,
            "n_hotspots": 15,
            "hotspot_chain_length": 9,
            "shelf_outer_km": 320.0,
            "river_threshold_km2": 12500.0,
            "lake_seepage_mm_yr": 145.0,
            "runoff_infiltration_scale": 0.92,
            "channel_meander_scale": 0.72,
            "floodplain_development": 0.72,
        }
    },
    "inland_sea": {
        "name": "Inland Sea / Mediterranean",
        "description": "Clustered continents encircling a warm, navigable central inland sea with rich trade routes.",
        "config": {
            "n_cratons": 14,
            "n_assemblies": 3,
            "lone_craton_chance": 0.20,
            "craton_radius_km": 1600.0,
            "craton_warp": 0.15,
            "continental_crust_fraction": 0.42,
            "target_land_fraction": 0.34,
            "n_microcontinents": 8,
            "shelf_outer_km": 280.0,
            "lake_evaporation_scale": 0.90,
            "lake_seepage_mm_yr": 55.0,
            "groundwater_baseflow_fraction": 0.70,
            "floodplain_development": 1.16,
        }
    },
    "twin_hemispheres": {
        "name": "Twin Hemispheres",
        "description": "Two distinct major continental landmasses separated by grand oceans on opposite sides of the globe.",
        "config": {
            "n_cratons": 12,
            "n_assemblies": 2,
            "lone_craton_chance": 0.15,
            "craton_radius_km": 1700.0,
            "craton_warp": 0.12,
            "continental_crust_fraction": 0.36,
            "target_land_fraction": 0.30,
            "n_microcontinents": 5,
            "groundwater_baseflow_fraction": 0.62,
            "landscape_erosional_age_myr": 22.0,
        }
    },
    "ice_age": {
        "name": "Glaciated / Ice Age",
        "description": "Harsh cold world with massive polar ice sheets, expanded land bridges, and vast tundra steppes.",
        "config": {
            "axial_tilt_deg": 28.0,
            "target_land_fraction": 0.36,
            "continental_crust_fraction": 0.42,
            "craton_max_latitude_deg": 89.0,
            "equator_sst_c": 22.0,
            "polar_sst_c": -16.0,
            "ice_albedo_cooling_c": 8.0,
            "lapse_rate_c_per_km": 7.2,
            "snowmelt_factor_mm_c_day": 2.5,
            "glacier_melt_mm_yr": 520.0,
            "lake_seepage_mm_yr": 38.0,
            "runoff_infiltration_scale": 0.58,
            "groundwater_recession_per_year": 0.88,
            "sediment_supply_scale": 1.35,
            "bank_cohesion_scale": 0.72,
            "landscape_erosional_age_myr": 6.0,
        }
    },
    "tropical": {
        "name": "Lush Tropical World",
        "description": "Warm greenhouse planet with minimal polar ice, widespread rainforests, and vibrant shallow coral seas.",
        "config": {
            "axial_tilt_deg": 18.0,
            "target_land_fraction": 0.26,
            "craton_max_latitude_deg": 34.0,
            "equator_sst_c": 32.0,
            "polar_sst_c": 4.0,
            "evaporation_rate": 0.075,
            "global_mean_precip_mm": 1600.0,
            "shelf_outer_km": 300.0,
            "reef_max_depth_m": 90.0,
            "groundwater_baseflow_fraction": 0.78,
            "river_min_mean_discharge_m3s": 4.0,
            "river_perennial_min_discharge_m3s": 1.2,
            "river_perennial_min_fraction": 0.08,
            "bank_cohesion_scale": 1.28,
            "floodplain_development": 1.32,
            "channel_meander_scale": 1.22,
            "lake_evaporation_scale": 0.82,
        }
    },

    # ------------------------------------------------------------------
    # Planetary presets. These change the world by changing the planet.
    # ------------------------------------------------------------------

    "high_obliquity": {
        "name": "Tilted World / Inverted Seasons",
        "description": "A planet lying far over on its axis. Past roughly 54 degrees the poles collect more sunlight across the year than the equator does, so the climate bands turn inside out: warm poles, a cold band around the middle, and a savage seasonal swing everywhere.",
        "config": {
            "axial_tilt_deg": 62.0,
            # The default craton limit keeps continents off the poles, which on
            # this planet is exactly where the habitable ground has moved to.
            "craton_max_latitude_deg": 84.0,
            "max_seasonal_swing_c": 62.0,
            "heat_transport_passes": 10,
            "equator_sst_c": 24.0,
            "polar_sst_c": 2.0,
            "target_land_fraction": 0.31,
            "snowmelt_factor_mm_c_day": 4.1,
            "glacial_max_cooling_c": 5.0,
        }
    },
    "slow_rotator": {
        "name": "Slow Rotator / The Long Day",
        "description": "A world that turns once a month. Coriolis force nearly vanishes, so the tidy three-cell circulation collapses into enormous overturning bands, winds run almost straight down the pressure gradient, and rainfall organises into a few broad belts instead of many.",
        "config": {
            "day_length_hours": 760.0,
            "hadley_edge_deg": 48.0,
            "ferrel_edge_deg": 72.0,
            "max_wind_ms": 26.0,
            "itcz_shift_deg": 13.0,
            "heat_transport_passes": 20,
            "continentality_gain": 1.15,
            "max_seasonal_swing_c": 52.0,
            "current_iterations": 1100,
        }
    },
    "eccentric_orbit": {
        "name": "Eccentric Orbit / The Long Winter",
        "description": "A markedly elliptical orbit. Kepler's second law does the storytelling: the planet loiters through its distant, cold season and hurries past its close one, so winter is both harder and far longer than summer.",
        "config": {
            "orbital_eccentricity": 0.52,
            "periapsis_phase_deg": 180.0,
            "max_seasonal_swing_c": 58.0,
            "equator_sst_c": 27.0,
            "polar_sst_c": -16.0,
            "snowmelt_factor_mm_c_day": 2.8,
            "glacial_max_cooling_c": 9.0,
            "landscape_erosional_age_myr": 14.0,
        }
    },
    "greenhouse_ocean": {
        "name": "Greenhouse Ocean",
        "description": "A hot, heavy-aired water world with no ice at all. Thick atmosphere carries heat to the poles, the sea covers most of the planet, and what land there is sits in permanent humid warmth with enormous rainfall.",
        "config": {
            # Greenhouse and pressure both add to the temperature *on top of*
            # the equator/polar calibration, so they compound. Tuned together
            # to land the hottest ground near 40 C rather than past 55.
            "atmospheric_greenhouse_c": 6.0,
            "surface_pressure_bar": 2.0,
            # Demanding *literally* zero ice makes the solver warm the whole
            # planet until the last polar pixel melts, which drove the hottest
            # ground past 50 C. The greenhouse and the 11 C polar calibration
            # already leave no ice; let it be emergent and stay habitable.
            "target_ice_fraction": -1.0,
            "target_land_fraction": 0.14,
            "continental_crust_fraction": 0.22,
            "equator_sst_c": 30.0,
            "polar_sst_c": 11.0,
            "evaporation_rate": 0.082,
            "global_mean_precip_mm": 1950.0,
            "glaciation_enabled": False,
            "reef_max_depth_m": 95.0,
            "shelf_outer_km": 340.0,
            "floodplain_development": 1.4,
        }
    },
    "thin_cold": {
        "name": "Thin Air / Cold Desert World",
        "description": "A small, dry planet with a quarter of Earth's surface pressure. Little atmosphere means little heat transport and little rain: a cold, high, largely desert world where water is the whole story and the few rivers matter enormously.",
        "config": {
            # A quarter-bar atmosphere already subtracts about 11 C through
            # the pressure response. Adding an explicit greenhouse penalty on
            # top of a cold calibration froze the whole planet at 99.9% ice.
            "surface_pressure_bar": 0.26,
            "atmospheric_greenhouse_c": 0.0,
            "radius_km": 4200.0,
            "gravity": 6.4,
            "equator_sst_c": 26.0,
            "polar_sst_c": -26.0,
            "global_mean_precip_mm": 340.0,
            "evaporation_rate": 0.030,
            "target_land_fraction": 0.52,
            "continental_crust_fraction": 0.62,
            "heat_transport_passes": 8,
            "runoff_infiltration_scale": 0.54,
            "river_threshold_km2": 4000.0,
            "lake_evaporation_scale": 1.45,
        }
    },
    "great_moon": {
        "name": "Great Moon / Macrotidal Coasts",
        "description": "A moon several times the mass of ours, orbiting closer. Tidal range becomes a defining feature of the coast: broad intertidal flats, tidal races through every strait, and ports that only work for part of the day.",
        "config": {
            "moon_mass_lunar": 4.6,
            "moon_distance_km": 268000.0,
            "moon_orbital_period_days": 16.0,
            "tidal_amplification": 1.35,
            "max_tidal_range_m": 42.0,
            "target_land_fraction": 0.29,
            "shelf_outer_km": 330.0,
            "coastal_plain_m": 55.0,
            "coastal_transition_km": 240.0,
        }
    },
    "young_violent": {
        "name": "Young Violent Planet",
        "description": "A world still assembling itself. Many small fast plates, doubled relief and volcanism, towering young ranges and volcanic island arcs everywhere, with erosion nowhere near catching up.",
        "config": {
            "n_plates": 26,
            "plate_speed_min": 1.4,
            "plate_speed_max": 6.0,
            "relief_scale": 1.9,
            "volcanism": 2.1,
            "n_hotspots": 17,
            "hotspot_chain_length": 5,
            "max_orogeny_m": 7600.0,
            "summit_soft_ceiling_m": 7400.0,
            "landscape_erosional_age_myr": 3.0,
            "erosion_passes": 1,
            "sediment_supply_scale": 1.6,
            "n_microcontinents": 12,
        }
    },
}


def get_preset_config(preset_key: str = "balanced", base_cfg: PlanetConfig = None) -> PlanetConfig:
    """Return a new PlanetConfig with the preset's overrides applied."""
    if base_cfg is None:
        base_cfg = CONFIG
    preset = PRESETS.get(preset_key, PRESETS["balanced"])
    return replace(base_cfg, **preset["config"])


def list_presets():
    """Return a list of preset descriptors for UI display."""
    return [
        {
            "id": k,
            "name": v["name"],
            "description": v["description"],
        }
        for k, v in PRESETS.items()
    ]
