"""
Curated world archetype presets for fantasy cartography.

Two families live here, and every entry declares which one it belongs to in
its ``family`` key. A ``geography`` preset decides where the cratons sit, how
they cluster and how much ocean there is, on a planet that is otherwise
Earth-like. A ``planet`` preset changes the planet itself and leaves the
geography to whatever those conditions produce.

``family`` is the single source of truth for that split.  ``planet_classes``
derives its geography list and its profile table from it rather than keeping a
second hand-written copy, because the two copies had already drifted: this
module's prose claimed seven of each while the studio shipped five and ten.

The planetary family exists because the simulation already supported it and
nothing exercised it. Obliquity runs to 90 degrees, eccentricity to 0.92,
stellar luminosity across three orders of magnitude, surface pressure from 0.05
to 20 bar, and lunar mass to a thousand Moons. Each planetary preset is chosen
to make one of those levers legible in the finished world rather than to stack
extremes: a reader should be able to look at the map and say what is different
about this planet.

Every value here is applied with ``dataclasses.replace``, which bypasses
``clamp_field`` — so the numbers must already sit inside ``config.LIMITS``.
``tests/test_presets.py`` enforces that, and enforces that every preset but
``balanced`` actually moves a field off its default: an archetype that changes
nothing is a promise the map does not keep.
"""

from dataclasses import replace
from .config import PlanetConfig, CONFIG
from .ui_text import Text

#: The two families a preset can belong to.
GEOGRAPHY_FAMILY = "geography"
PLANET_FAMILY = "planet"

PRESETS = {
    "balanced": {
        "name": Text("Balanced Earth-like"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("Diverse mix of 4-6 continents, island chains, varying mountain ranges and varied climate zones."),
        "tip": Text("Four to six mixed continents, island chains and every climate."),
        # Deliberately empty: this *is* the default planet, and the row the
        # other geographies are measured against.
        "config": {}
    },
    "pangaea": {
        "name": Text("Pangaea / Supercontinent"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("A single gargantuan landmass surrounded by a planetary ocean, with vast arid interior deserts."),
        "tip": Text("One giant continent in a world ocean, with dry deserts inland."),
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
        "name": Text("Shattered Archipelago"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("Fragmented microcontinents, extensive island arcs, and shallow seas for seafaring empires."),
        "tip": Text("Small landmasses and island arcs across shallow seas: a sailor's world."),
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
        "name": Text("Inland Sea / Mediterranean"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("Clustered continents encircling a warm, navigable central inland sea with rich trade routes."),
        "tip": Text("Continents round a warm, sheltered inner sea that carries their trade."),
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
        "name": Text("Twin Hemispheres"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("Two distinct major continental landmasses separated by grand oceans on opposite sides of the globe."),
        "tip": Text("Two great continents on opposite sides of the globe."),
        "config": {
            # Fewer, larger nuclei per assembly: two masses that read as
            # continents rather than two clusters of islands. These were the
            # config default before, so the preset asked for nothing here and
            # leaned entirely on n_assemblies to tell them apart.
            "n_cratons": 10,
            "n_assemblies": 2,
            "lone_craton_chance": 0.15,
            "craton_radius_km": 1700.0,
            "craton_warp": 0.12,
            # Shorter arms (default 1.25): long ones welded the two masses
            # into one or sprawled them into five to eight continents on about
            # one twin seed in eight. 1.0 lifts the twin checks from 83% to
            # 92% of its own worlds while keeping coasts less round than 0.8
            # (docs/scientific-evidence/shape-checks-2026-10-15).
            "craton_lobe_reach": 1.0,
            "continental_crust_fraction": 0.36,
            "target_land_fraction": 0.31,
            "n_microcontinents": 5,
            "groundwater_baseflow_fraction": 0.62,
            "landscape_erosional_age_myr": 22.0,
        }
    },
    "rifted": {
        "name": Text("Rifted Continent / Great Rift"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("A landmass tearing itself apart along deep rift valleys, with escarpment walls, chains of long finger lakes and flooded grabens reaching inland as narrow seas."),
        "tip": Text("A continent splitting: rift valleys, long lakes and narrow inland seas."),
        "config": {
            # One assembly, so there is something substantial for the rifts to
            # open *through*: a shattered world has no continent left to tear,
            # and measurably gets no rifts. Welding the cratons into a single
            # mass raised the model's own flooded-rift share from 0.11% of
            # land (indistinguishable from a default world) to 1.24%, and the
            # count of long, narrow inland seas from 1.5 to 4.8.
            "n_cratons": 11,
            "n_assemblies": 1,
            "lone_craton_chance": 0.18,
            "craton_radius_km": 1680.0,
            "continental_crust_fraction": 0.43,
            "target_land_fraction": 0.33,
            "n_microcontinents": 6,
            # More plates means more boundaries, and a rift needs a boundary.
            "n_plates": 19,
            "rift_reach_km": 520.0,
            "rift_floor_m": -2400.0,
            "rift_shoulder_m": 2150.0,
            # Longer grabens (a lower scale is a longer segment) and more of
            # the rift length in them: Albertine and Tanganyika, not potholes.
            "rift_segment_share": 0.62,
            "rift_segment_scale": 29.0,
            "rift_flood_share": 0.55,
            "rift_flood_gain": 2.6,
            "sediment_supply_scale": 1.22,
            "landscape_erosional_age_myr": 11.0,
        }
    },
    "drowned": {
        "name": Text("Drowned Interior / Flooded Lowlands"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("Broad continents whose hearts are shallow seas. Hudson Bay and the Baltic written large: far more continental crust than usual, and much of it under water, so every realm is a coastal realm."),
        "tip": Text("Shallow seas flood the continents' hearts; nearly every realm has a coast."),
        "config": {
            "n_cratons": 10,
            "n_assemblies": 3,
            "lone_craton_chance": 0.16,
            "craton_radius_km": 1860.0,
            # Plenty of continental crust, deliberately not matched by land:
            # the difference is what floods. Measured, land here sits 2.2
            # cells from the nearest water against 4.4 on a default world --
            # "every realm is a coastal realm" is the claim, and it holds.
            "continental_crust_fraction": 0.53,
            "target_land_fraction": 0.28,
            "n_microcontinents": 6,
            "interior_basin_km": 1520.0,
            "interior_basin_depth_m": 1450.0,
            "interior_basin_lobes": 4,
            "interior_basin_wobble": 1.05,
            # The drowned coast every Create world of this shape was built
            # with: its starter brief laid the Coasts control's Drowned table
            # (world/brief.py COAST_OVERRIDES) over this preset as absolutes,
            # and the shape's own check -- shallow seas at least 30% of the
            # land's area -- was calibrated on those worlds (90% of 48 seeds;
            # 50% on the values this preset held alone). Brief choices are
            # steps from the preset now, so the preset carries them itself.
            "n_interior_basins": 6,
            "interior_basin_flood_chance": 0.34,
            "shelf_outer_km": 320.0,
            "coastal_plain_m": 55.0,
            "coastal_transition_km": 245.0,
            "land_break_m": 330.0,
            "land_break_scale": 120.0,
            "floodplain_development": 1.25,
        }
    },
    "fjordland": {
        "name": Text("Fjordland / Long Coasts"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("The most coastline a world can carry: continents pulled into long reaching arms, gulfs cut deep between them, and low necks of land broken into island chains."),
        "tip": Text("As much coastline as possible: long arms, deep gulfs, island chains."),
        "config": {
            # The lobe and gulf levers exist precisely for this and nothing
            # had ever used them: arms that walk further, stay large, and a
            # short-wavelength warp that bites gulfs out between them.
            # Measured, this carries 2.5x the coastline per unit land that a
            # default world does -- the largest single effect of any geography
            # here, and the one a reader sees first.
            "craton_lobe_reach": 2.10,
            "craton_lobe_taper": 0.82,
            "craton_gulf_warp": 0.52,
            "craton_gulf_scale": 8.5,
            "craton_shape_spread": 0.55,
            "craton_warp": 0.19,
            "n_cratons": 13,
            "n_assemblies": 4,
            "craton_radius_km": 1380.0,
            "continental_crust_fraction": 0.37,
            "target_land_fraction": 0.29,
            "n_microcontinents": 12,
            "craton_max_latitude_deg": 68.0,
            # A narrow neck between two arms should read as a strait.
            "land_break_m": 400.0,
            "land_break_reach_km": 265.0,
            "shelf_outer_km": 265.0,
        }
    },
    "equatorial_belt": {
        "name": Text("Equatorial Belt"),
        "family": GEOGRAPHY_FAMILY,
        "description": Text("A girdle of land around the middle of the world and open ocean from there to both poles: no polar continents, no land bridges, and a single circumnavigable southern and northern sea."),
        "tip": Text("A ring of land round the middle; open ocean to both poles."),
        "config": {
            # The craton limit is the whole archetype, and land still reaches
            # about a craton radius further poleward than it. 22° keeps the
            # share of land past 45° at a median 7% over 24 seeds, against 24%
            # on a default world: the belt reads as a belt.
            "craton_max_latitude_deg": 22.0,
            "n_cratons": 13,
            "n_assemblies": 4,
            "lone_craton_chance": 0.30,
            "craton_radius_km": 1450.0,
            "craton_warp": 0.13,
            "continental_crust_fraction": 0.35,
            "target_land_fraction": 0.28,
            # Microcontinents obey the same latitude pull; hotspot chains do
            # not, so a boost to them only scatters volcanic islands into the
            # polar oceans the belt is supposed to leave empty. Measured: it
            # moved nothing else either.
            "n_microcontinents": 5,
            "shelf_outer_km": 255.0,
        }
    },
    "ice_age": {
        "name": Text("Glaciated / Ice Age"),
        "family": PLANET_FAMILY,
        "description": Text("Harsh cold world with massive polar ice sheets, expanded land bridges, and vast tundra steppes."),
        "tip": Text("An ice age: huge polar ice sheets, land bridges and wide tundra."),
        # Earth's last glacial maximum is the yardstick (packet
        # docs/scientific-evidence/ice-age-preset-2026-10-15): on 8 balanced
        # seeds the world is 6.7 °C colder than an Earth-like one, the
        # tropics 2.9 and the land past 60° about 20; ice holds three-fifths
        # of the land past 45°, the land's rain falls 12% and forest halves.
        "config": {
            # Low tilt is the glacial side of the obliquity cycle: cool
            # high-latitude summers let the winter's snow survive.
            "axial_tilt_deg": 22.0,
            "continental_crust_fraction": 0.42,
            "craton_max_latitude_deg": 89.0,
            # The water in the ice sheets: the sea stands 120 m below where
            # the land fraction solves it, so shelves dry into land bridges.
            # Planet-owned, so it lowers every geography's own sea.
            "glacial_sea_level_drop_m": 120.0,
            # Polar amplification: the tropics 2 °C cooler, the poles 12,
            # and a steeper fall through the mid-latitudes.
            "equator_sst_c": 27.5,
            "polar_sst_c": -22.0,
            "temp_profile_exponent": 0.6,
            # A colder ocean evaporates less; the mid-latitudes dry.
            "global_mean_precip_mm": 950.0,
            # Built sheets keep their own summers cold, so they reach the
            # mid-latitudes rather than only the poles.
            "ice_albedo_cooling_c": 11.0,
            "ice_sheet_hold_c": 10.0,
            # A glacial age's low carbon dioxide favours grass over trees:
            # steppe-tundra, not forest, round the ice.
            "forest_cover": 0.7,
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
        "name": Text("Lush Tropical World"),
        "family": PLANET_FAMILY,
        "description": Text("Warm greenhouse planet with minimal polar ice, widespread rainforests, and vibrant shallow coral seas."),
        "tip": Text("Little polar ice, lowland rainforest and shallow coral seas."),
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
        "name": Text("Tilted World / Inverted Seasons"),
        "family": PLANET_FAMILY,
        "description": Text("A planet lying far over on its axis. Past roughly 54 degrees the poles collect more sunlight across the year than the equator does, so the climate bands turn inside out: warm poles, a cold band around the middle, and a savage seasonal swing everywhere."),
        "tip": Text("Tipped far over: warm poles, a cold middle and fierce seasons."),
        "config": {
            "axial_tilt_deg": 62.0,
            # The default craton limit keeps continents off the poles, which on
            # this planet is exactly where the habitable ground has moved to.
            "craton_max_latitude_deg": 84.0,
            "max_seasonal_swing_c": 62.0,
            "heat_transport_passes": 10,
            # The sea temperatures are the default's: a tilt this far reads
            # its sunlight on the default tilt's scale (world/climate.py
            # CALIBRATED_TILT_DEG), which already warms the poles and cools
            # the equator, so narrowing them as well would only tame the
            # seasons this world is for.
            "target_land_fraction": 0.31,
            "snowmelt_factor_mm_c_day": 4.1,
            "glacial_max_cooling_c": 5.0,
        }
    },
    "slow_rotator": {
        "name": Text("Slow Rotator / The Long Day"),
        "family": PLANET_FAMILY,
        "description": Text("A world that turns once a month. Coriolis force nearly vanishes, so the tidy three-cell circulation collapses into enormous overturning bands, winds run almost straight down the pressure gradient, and rainfall organises into a few broad belts instead of many."),
        "tip": Text("Turns once a month, so winds and rain gather into broad belts."),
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
        "name": Text("Eccentric Orbit / The Long Winter"),
        "family": PLANET_FAMILY,
        "description": Text("A markedly elliptical orbit. Kepler's second law does the storytelling: the planet loiters through its distant, cold season and hurries past its close one, so winter is both harder and far longer than summer."),
        "tip": Text("A stretched orbit: winters are harder and far longer than summers."),
        "config": {
            "orbital_eccentricity": 0.52,
            # An orbit this oval gets 1 / sqrt(1 - e^2) = 1.17 times a round
            # one's year of sunlight at the same distance, 11 °C of warming
            # the long winter never had; this distance gives the year back
            # a round orbit's sunlight (world/orbit.py annual_mean_stellar_flux).
            "orbital_distance_au": 1.082,
            "longitude_of_periapsis_deg": 270.0,
            "max_seasonal_swing_c": 58.0,
            "equator_sst_c": 27.0,
            "polar_sst_c": -16.0,
            "snowmelt_factor_mm_c_day": 2.8,
            "glacial_max_cooling_c": 9.0,
            "landscape_erosional_age_myr": 14.0,
        }
    },
    "greenhouse_ocean": {
        "name": Text("Greenhouse Ocean"),
        "family": PLANET_FAMILY,
        "description": Text("A hot, heavy-aired water world with no ice at all. Thick atmosphere carries heat to the poles, the sea covers most of the planet, and what land there is sits in permanent humid warmth with enormous rainfall."),
        "tip": Text("A hot water world: ocean almost everywhere, land drenched in rain."),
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
        "name": Text("Thin Air / Cold Desert World"),
        "family": PLANET_FAMILY,
        "description": Text("A small, dry planet with a quarter of Earth's surface pressure. Little atmosphere means little heat transport and little rain: a cold, high, largely desert world where water is the whole story and the few rivers matter enormously."),
        "tip": Text("Thin air: cold, high and mostly desert; every river matters."),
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
        "name": Text("Great Moon / Macrotidal Coasts"),
        "family": PLANET_FAMILY,
        "description": Text("A moon several times the mass of ours, orbiting closer. Tidal range becomes a defining feature of the coast: broad intertidal flats, tidal races through every strait, and ports that only work for part of the day."),
        "tip": Text("A bigger, closer moon: huge tides, wide flats, part-time harbours."),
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
        "name": Text("Young Violent Planet"),
        "family": PLANET_FAMILY,
        "description": Text("A world still assembling itself. Many small fast plates, doubled relief and volcanism, towering young ranges and volcanic island arcs everywhere, with erosion nowhere near catching up."),
        "tip": Text("Still forming: fast plates, young mountains and volcanoes everywhere."),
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
    "dim_star": {
        "name": Text("Dim Star / Orange Dwarf"),
        "family": PLANET_FAMILY,
        "description": Text("A world huddled close to a small, cool, ember-coloured star. The whole year passes in about four months, the star's disc hangs half again the size of our Sun's, and the habitable ground is a temperate girdle with deep ice reaching down from both poles."),
        "tip": Text("Close to a small, cool star: four-month years, ice from both poles."),
        "config": {
            # The luminosity lever spans three orders of magnitude in LIMITS
            # and nothing had ever moved it. A fifth of a Sun is a K-type
            # orange dwarf -- dim enough to be a different sky, and still
            # inside the habitable class's own 0.2-3.0 band, so the world
            # classifies with high confidence rather than as a marginal case.
            "star_luminosity_solar": 0.21,
            "star_mass_solar": 0.68,
            # 0.49 AU leaves about 0.88 of Earth's flux: cold, not dead.
            "orbital_distance_au": 0.49,
            # Kepler's third law at 0.68 solar masses puts 0.49 AU at roughly
            # 152 Earth days, which is 140 of this world's own 26-hour days.
            # The celestial card checks exactly this and calls out an author
            # who invents a year the orbit cannot produce.
            "year_length_days": 140.0,
            # Close orbits circularise, so seasons are a matter of tilt only,
            # and this planet has little.
            "axial_tilt_deg": 14.0,
            "orbital_eccentricity": 0.03,
            "max_seasonal_swing_c": 19.0,
            "equator_sst_c": 24.0,
            "polar_sst_c": -21.0,
            "ice_albedo_cooling_c": 6.0,
            "global_mean_precip_mm": 720.0,
            "evaporation_rate": 0.042,
            "snowmelt_factor_mm_c_day": 2.2,
        }
    },
}


def get_preset_config(preset_key: str = "balanced", base_cfg: PlanetConfig = None) -> PlanetConfig:
    """Return a new PlanetConfig with the preset's overrides applied."""
    if base_cfg is None:
        base_cfg = CONFIG
    preset = PRESETS.get(preset_key, PRESETS["balanced"])
    return replace(base_cfg, **preset["config"])


#: The Ice age planet's climate, without its geography or its tilt: what a
#: Deep Time era kept in an ice age carries into the world built from it, in
#: proportion to how deep in the ice age the era stood (``glacial_climate``;
#: docs/scientific-evidence/synced-ice-ages-2026-10-15). The lowstand and the
#: sheet hold alone left those worlds' ice where an ordinary world's is.
ICE_AGE_CLIMATE_FIELDS = (
    "glacial_sea_level_drop_m", "ice_sheet_hold_c", "equator_sst_c",
    "polar_sst_c", "temp_profile_exponent", "global_mean_precip_mm",
    "ice_albedo_cooling_c", "forest_cover",
)


def glacial_climate(cfg: PlanetConfig, severity: float, keep=()) -> dict:
    """The settings that move ``cfg`` ``severity`` of the way to an ice age.

    Each field moves by that share of the distance from the default planet
    to the Ice age planet, never past the Ice age's own value and never back
    from a planet already beyond it, so an Ice age planet stays as it is.
    Fields named in ``keep`` (the author's own) are left alone.
    """
    severity = min(max(float(severity), 0.0), 1.0)
    if severity <= 0.0:
        return {}
    ice_age, default = PRESETS["ice_age"]["config"], PlanetConfig()
    changes = {}
    for name in ICE_AGE_CLIMATE_FIELDS:
        if name in keep:
            continue
        current, target = float(getattr(cfg, name)), float(ice_age[name])
        step = severity * (target - float(getattr(default, name)))
        value = current + step
        if step < 0.0:
            value = max(value, min(current, target))
        elif step > 0.0:
            value = min(value, max(current, target))
        if value != current:
            changes[name] = round(value, 4)
    return changes


def list_presets():
    """Return a list of preset descriptors for UI display.

    ``tip`` is the one-line hover explanation on the Create pills: what the
    choice makes, in the author's words. It sits beside the longer
    ``description`` in each entry so the two are written, and corrected,
    together.
    """
    return [
        {
            "id": k,
            "name": v["name"],
            "description": v["description"],
            "tip": v["tip"],
        }
        for k, v in PRESETS.items()
    ]
