"""
Curated world archetype presets for fantasy cartography.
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
        }
    }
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
