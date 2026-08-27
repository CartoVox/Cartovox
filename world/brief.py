"""Author-facing World Briefs compiled into low-level simulation settings."""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple

from .config import PlanetConfig, apply_dict_overrides
from .presets import PRESETS, get_preset_config


BRIEF_SCHEMA_VERSION = 2

LANGUAGE_FAMILIES = (
    "vahlen", "aeloria", "qadir", "shen", "motu", "khorash",
)
LANGUAGE_RELATIONS = ("one_family", "related_cluster", "varied_world")

ARCHETYPE_NAMES = {
    "balanced": "Balanced Continents",
    "pangaea": "One Great Continent",
    "archipelago": "Shattered Archipelago",
    "inland_sea": "The Inner Sea",
    "twin_hemispheres": "Twin Worlds",
    "ice_age": "Glacial Age",
    "tropical": "Verdant Tropics",
}

DEFAULT_BRIEF: Dict[str, Any] = {
    "schema_version": BRIEF_SCHEMA_VERSION,
    "title": "Untitled World Brief",
    "thesis": "",
    "story_frame": "epic",
    "topology": {
        "archetype": "balanced",
        "priority": "must",
        "land_fraction": [0.26, 0.36],
    },
    "geology": {"age": "mature", "coasts": "varied", "mountains": "prominent"},
    "climate": {"temperature": "temperate", "seasonality": "varied", "wetness": "varied"},
    "hydrology": {"great_rivers": "several", "lakes": "some"},
    "civilisation": {"density": "balanced", "contact": "old_trade_web", "maritime": "mixed"},
    "magic": {"prevalence": "rare", "source": "geological", "cost": "high"},
    "naming": {
        "readability": "novel_friendly",
        "max_syllables": 4,
        "apostrophes": "rare",
        "family_count": [2, 4],
        "family_relation": "related_cluster",
        "allowed_families": [],
        "forbidden_families": [],
    },
    "must_have": [],
    "prefer": [],
    "avoid": [],
    "author_notes": "",
}


def starter_brief(archetype: str = "balanced") -> Dict[str, Any]:
    archetype = archetype if archetype in PRESETS else "balanced"
    brief = copy.deepcopy(DEFAULT_BRIEF)
    brief["title"] = ARCHETYPE_NAMES.get(archetype, PRESETS[archetype]["name"])
    brief["topology"]["archetype"] = archetype
    land = {
        "pangaea": [0.29, 0.38], "archipelago": [0.18, 0.28],
        "inland_sea": [0.28, 0.38], "twin_hemispheres": [0.25, 0.35],
        "ice_age": [0.28, 0.40], "tropical": [0.22, 0.32],
    }.get(archetype)
    if land:
        brief["topology"]["land_fraction"] = land
    if archetype == "archipelago":
        brief["civilisation"]["maritime"] = "dominant"
    if archetype == "ice_age":
        brief["climate"]["temperature"] = "cold"
        brief["geology"]["coasts"] = "fjorded"
    if archetype == "tropical":
        brief["climate"]["temperature"] = "warm"
        brief["climate"]["wetness"] = "lush"
    return brief


def normalize_brief(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Merge a partial JSON brief with defaults while preserving author notes."""
    out = copy.deepcopy(DEFAULT_BRIEF)
    raw = raw or {}
    for key, value in raw.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(copy.deepcopy(value))
        else:
            out[key] = copy.deepcopy(value)
    archetype = out.get("topology", {}).get("archetype", "balanced")
    if archetype not in PRESETS:
        out["topology"]["archetype"] = "balanced"

    # Schema-1 briefs only recorded a boolean hint. Preserve its intent while
    # filling the new bounded controls: related=True becomes the coherent
    # cluster default; False asks for the deliberately varied assignment.
    raw_naming = raw.get("naming") if isinstance(raw.get("naming"), dict) else {}
    naming = out["naming"]
    if "family_relation" not in raw_naming and "related_languages" in raw_naming:
        naming["family_relation"] = (
            "related_cluster" if raw_naming.get("related_languages")
            else "varied_world")
    relation = str(naming.get("family_relation") or "related_cluster")
    naming["family_relation"] = (
        relation if relation in LANGUAGE_RELATIONS else "related_cluster")
    count = naming.get("family_count", [2, 4])
    try:
        if not isinstance(count, (list, tuple)) or len(count) != 2:
            raise ValueError
        lo, hi = int(count[0]), int(count[1])
    except (TypeError, ValueError):
        lo, hi = 2, 4
    lo = max(1, min(len(LANGUAGE_FAMILIES), lo))
    hi = max(lo, min(len(LANGUAGE_FAMILIES), hi))
    if naming["family_relation"] == "one_family":
        lo = hi = 1
    naming["family_count"] = [lo, hi]
    allowed = [str(key) for key in naming.get("allowed_families") or []
               if str(key) in LANGUAGE_FAMILIES]
    forbidden = [str(key) for key in naming.get("forbidden_families") or []
                 if str(key) in LANGUAGE_FAMILIES]
    naming["allowed_families"] = list(dict.fromkeys(allowed))
    naming["forbidden_families"] = list(dict.fromkeys(forbidden))
    naming.pop("related_languages", None)
    out["schema_version"] = BRIEF_SCHEMA_VERSION
    return out


def validate_brief(raw: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    brief = normalize_brief(raw)
    messages: List[Dict[str, str]] = []
    land = brief["topology"].get("land_fraction", [0.26, 0.36])
    if not isinstance(land, (list, tuple)) or len(land) != 2:
        messages.append({"level": "error", "field": "topology.land_fraction",
                         "message": "Land fraction must be a minimum and maximum."})
        land_values = None
    else:
        try:
            lo, hi = float(land[0]), float(land[1])
            land_values = (lo, hi)
        except (TypeError, ValueError):
            land_values = None
            messages.append({"level": "error", "field": "topology.land_fraction",
                             "message": "Land fraction bounds must be numbers."})
    if land_values is not None:
        lo, hi = land_values
        if lo > hi:
            messages.append({"level": "error", "field": "topology.land_fraction",
                             "message": "Minimum land fraction cannot exceed maximum."})
        if lo < 0.08 or hi > 0.65:
            messages.append({"level": "warning", "field": "topology.land_fraction",
                             "message": "Extreme land coverage may overwhelm other requested features."})
    archetype = brief["topology"]["archetype"]
    if archetype == "archipelago" and land_values is not None and land_values[0] > 0.4:
        messages.append({"level": "warning", "field": "topology.land_fraction",
                         "message": "High land coverage conflicts with a shattered archipelago."})
    if archetype == "pangaea" and brief["civilisation"].get("maritime") == "dominant":
        messages.append({"level": "warning", "field": "civilisation.maritime",
                         "message": "A single compact continent offers fewer independent maritime theatres."})
    naming = brief["naming"]
    available = (set(naming.get("allowed_families") or LANGUAGE_FAMILIES)
                 - set(naming.get("forbidden_families") or []))
    if not available:
        messages.append({
            "level": "error", "field": "naming.allowed_families",
            "message": "At least one language family must remain available.",
        })
    family_max = int((naming.get("family_count") or [2, 4])[1])
    if available and family_max > len(available):
        messages.append({
            "level": "warning", "field": "naming.family_count",
            "message": ("The family range is wider than the allowed pool; "
                        "Atlas will use every available family at most."),
        })
    return messages


def brief_overrides(raw: Optional[Dict[str, Any]]) -> Tuple[str, Dict[str, Any]]:
    """Compile creative choices into conservative, existing engine controls."""
    brief = normalize_brief(raw)
    archetype = brief["topology"]["archetype"]
    overrides: Dict[str, Any] = {}
    land = brief["topology"].get("land_fraction", [0.26, 0.36])
    if isinstance(land, (list, tuple)) and len(land) == 2:
        try:
            overrides["target_land_fraction"] = (float(land[0]) + float(land[1])) / 2.0
        except (TypeError, ValueError):
            pass

    geology = brief.get("geology", {})
    age = geology.get("age", "mature")
    if age == "young":
        overrides.update(relief_scale=1.28, erosion_strength=0.72, erosion_passes=1,
                         volcanism=1.35)
    elif age == "old":
        overrides.update(relief_scale=0.74, erosion_strength=1.35, erosion_passes=3,
                         volcanism=0.65)
    mountains = geology.get("mountains")
    if mountains == "subtle":
        overrides["relief_scale"] = min(overrides.get("relief_scale", 1.0), 0.78)
    elif mountains == "towering":
        overrides["relief_scale"] = max(overrides.get("relief_scale", 1.0), 1.45)
    coasts = geology.get("coasts")
    if coasts in ("broken", "fjorded", "drowned"):
        overrides.update(land_break_m=390.0, land_break_scale=155.0,
                         n_interior_basins=5)
    elif coasts == "smooth":
        overrides.update(land_break_m=120.0, craton_warp=0.08)

    climate = brief.get("climate", {})
    temperature = climate.get("temperature")
    if temperature == "cold":
        overrides.update(equator_sst_c=23.0, polar_sst_c=-18.0)
    elif temperature == "warm":
        overrides.update(equator_sst_c=32.0, polar_sst_c=-3.0)
    wetness = climate.get("wetness")
    if wetness == "arid":
        overrides["global_mean_precip_mm"] = 720.0
    elif wetness == "lush":
        overrides["global_mean_precip_mm"] = 1450.0
    seasonality = climate.get("seasonality")
    if seasonality == "gentle":
        overrides["axial_tilt_deg"] = 14.0
    elif seasonality == "extreme":
        overrides["axial_tilt_deg"] = 38.0

    hydrology = brief.get("hydrology", {})
    rivers = hydrology.get("great_rivers")
    if rivers == "few":
        overrides["river_threshold_km2"] = 15000.0
    elif rivers == "many":
        overrides["river_threshold_km2"] = 5500.0

    civilisation = brief.get("civilisation", {})
    density = civilisation.get("density")
    if density == "sparse":
        overrides.update(n_cradles=4, n_secondary=7, n_minor_realms=4)
    elif density == "dense":
        overrides.update(n_cradles=10, n_secondary=28, n_minor_realms=18)
    maritime = civilisation.get("maritime")
    if maritime == "dominant":
        overrides.update(build_sea_lanes=True, port_share=0.78,
                         sea_lane_max_km=4200.0)
    elif maritime == "inland":
        overrides.update(port_share=0.22, sea_lane_max_km=2200.0)

    magic = brief.get("magic", {})
    prevalence = magic.get("prevalence", "rare")
    if prevalence == "absent":
        overrides["fantasy_enabled"] = False
    elif prevalence in ("whispered", "rare"):
        overrides.update(fantasy_enabled=True, n_themes=2 if prevalence == "whispered" else 3)
    elif prevalence == "regional":
        overrides.update(fantasy_enabled=True, n_themes=5)
    elif prevalence in ("common", "world_defining"):
        overrides.update(fantasy_enabled=True, n_themes=7)
    overrides["magic_source"] = str(magic.get("source") or "geological")
    overrides["magic_cost"] = str(magic.get("cost") or "high")

    naming = brief.get("naming", {})
    overrides["name_max_syllables"] = int(naming.get("max_syllables") or 4)
    overrides["name_apostrophe_policy"] = str(
        naming.get("apostrophes") or "rare")
    count = naming.get("family_count") or [2, 4]
    overrides["name_family_min"] = int(count[0])
    overrides["name_family_max"] = int(count[1])
    overrides["name_family_relation"] = str(
        naming.get("family_relation") or "related_cluster")
    overrides["name_allowed_families"] = tuple(
        naming.get("allowed_families") or ())
    overrides["name_forbidden_families"] = tuple(
        naming.get("forbidden_families") or ())
    return archetype, overrides


def compile_brief(raw: Optional[Dict[str, Any]], *, seed: int,
                  width: Optional[int] = None, height: Optional[int] = None,
                  expert_overrides: Optional[Dict[str, Any]] = None
                  ) -> Tuple[PlanetConfig, Dict[str, Any], List[Dict[str, str]]]:
    brief = normalize_brief(raw)
    archetype, overrides = brief_overrides(brief)
    cfg = get_preset_config(archetype)
    overrides.update(expert_overrides or {})
    cfg = apply_dict_overrides(cfg, overrides)
    dimensions = {"seed": seed}
    if width is not None:
        dimensions["width"] = int(width)
    if height is not None:
        dimensions["height"] = int(height)
    cfg = apply_dict_overrides(cfg, dimensions)
    return cfg, brief, validate_brief(brief)


def list_starter_briefs() -> List[Dict[str, Any]]:
    return [{"id": key, "name": ARCHETYPE_NAMES.get(key, value["name"]),
             "description": value["description"], "brief": starter_brief(key)}
            for key, value in PRESETS.items()]
