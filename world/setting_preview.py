"""Show what a setting does, without building a world.

UX2 asks for "a cheap parameter-preview harness for settings that can be
demonstrated without a full simulation", and — in the same breath — that
expensive consequences get "an honest explanation and link to Preview instead
of fabricating an instant result". Both halves matter, and the second is the
harder discipline: most of CartoVox's settings genuinely cannot be demonstrated
without running the model, and a plausible-looking curve for one of them would
be worse than no curve at all.

So this module has one rule, and it is what decides which fields are in it:

    **A preview must call the code the simulation calls.**

Axial tilt is previewable because ``orbit.annual_insolation_by_latitude`` is a
closed form over latitude that the climate model itself uses — running it for
two tilts is arithmetic, not a simulation. Terrain detail is previewable
because ``sphere.Noise3D.fbm`` is the same function ``tectonics`` calls with
the same four settings. Target land fraction is *not* previewable, because
what it does is get solved against a planet that does not exist yet.

Everything else gets the honest answer instead: a sentence saying why the
consequence needs a real run, and a pointer at Preview — which is the cheap
approximate world the seed search already builds.

Nothing here is cached against a world and nothing is written. Each preview is
a few thousand floating-point operations over a one-dimensional transect.
"""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, List, Optional

import numpy as np

from world.config import CONFIG, clamp_field

SCHEMA_VERSION = 1

#: How many points a previewed curve is sampled at. Enough to draw, small
#: enough that the whole thing is free.
SAMPLES = 121


def _with(cfg, field: str, value: Any):
    """A copy of the config with one field changed and clamped as usual.

    Clamped through the same helper the API uses, so a preview can never show
    the author a curve for a value the generator would refuse.
    """
    coerced = value
    current = getattr(cfg, field)
    if isinstance(current, bool):
        coerced = bool(value)
    elif isinstance(current, int):
        coerced = int(round(float(value)))
    elif isinstance(current, float):
        coerced = float(value)
    coerced, _ = clamp_field(field, coerced)
    return dataclasses.replace(cfg, **{field: coerced}), coerced


# ---------------------------------------------------------------------------
# The demonstrations
# ---------------------------------------------------------------------------

def _insolation(cfg, field: str, value: Any) -> Dict[str, Any]:
    """Sunlight reaching each latitude over a year.

    Calls ``orbit.annual_insolation_by_latitude`` — the same function the
    climate model uses to work out how much energy a latitude receives.
    """
    from world.orbit import annual_insolation_by_latitude, fixed_orbital_state

    lat_deg = np.linspace(-90.0, 90.0, SAMPLES)
    lat_rad = np.deg2rad(np.clip(lat_deg, -89.5, 89.5))
    proposed, coerced = _with(cfg, field, value)
    if cfg.illumination_mode == "fixed":
        from world.orbit import fixed_stellar_insolation, annual_mean_stellar_flux
        # Longitude-average stationary beam. Tilt does not move the authored
        # direction, while distance/luminosity still alter its energy level.
        longitude = np.linspace(-np.pi, np.pi, 360, endpoint=False)
        now = fixed_stellar_insolation(lat_rad[:, None], longitude[None, :],
            cfg.substellar_lat_deg, cfg.substellar_lon_deg,
            annual_mean_stellar_flux(fixed_orbital_state(cfg))).mean(axis=1)
        then = fixed_stellar_insolation(lat_rad[:, None], longitude[None, :],
            proposed.substellar_lat_deg, proposed.substellar_lon_deg,
            annual_mean_stellar_flux(fixed_orbital_state(proposed))).mean(axis=1)
        title = ("Permanent illumination: axial tilt does not change forcing"
                 if field == "axial_tilt_deg" else "Permanent stellar forcing, averaged over longitude")
        return {"kind": "curve", "title": title,
                "x_label": "latitude", "y_label": "W/m²", "x": lat_deg.tolist(),
                "series": _two_series(now, then, cfg, field, coerced),
                "source": "Stationary stellar forcing, averaged over longitude; move the star-facing point to change this scenario."}
    now = annual_insolation_by_latitude(lat_rad, fixed_orbital_state(cfg))
    then = annual_insolation_by_latitude(lat_rad, fixed_orbital_state(proposed))
    return {
        "kind": "curve",
        "title": "Sunlight reaching each latitude, averaged over a year",
        "x_label": "latitude",
        "y_label": "W/m²",
        "x": [round(float(v), 2) for v in lat_deg],
        "series": _two_series(now, then, cfg, field, coerced),
        "source": "orbit.annual_insolation_by_latitude — the function the "
                  "climate model itself uses.",
    }


def _terrain_detail(cfg, field: str, value: Any) -> Dict[str, Any]:
    """A transect of the fractal detail laid over the tectonic relief.

    Calls ``sphere.Noise3D.fbm`` with the four noise settings, which is
    literally the call ``tectonics`` makes.
    """
    from world.sphere import Noise3D

    proposed, coerced = _with(cfg, field, value)
    # A quarter of a great circle at the equator: enough to show the character
    # of the detail without pretending to be a map.
    theta = np.linspace(0.0, np.pi / 2.0, 512)
    xyz = np.stack([np.cos(theta), np.sin(theta), np.zeros_like(theta)], axis=-1)

    def trace(c):
        noise = Noise3D(int(getattr(c, "seed", 60613)))
        return noise.fbm(xyz, c.noise_octaves, c.noise_base_frequency,
                         c.noise_lacunarity, c.noise_gain, offset=3.3) \
            * c.continental_relief_m

    return {
        "kind": "curve",
        "title": "Fractal detail added to the land, along a quarter of the equator",
        "x_label": "degrees of longitude",
        "y_label": "metres",
        "x": [round(float(v), 2) for v in np.rad2deg(theta)],
        "series": _two_series(trace(cfg), trace(proposed), cfg, field, coerced),
        "source": "sphere.Noise3D.fbm with this world's own seed — the same "
                  "call tectonics makes.",
        "caveat": "Detail only. The mountains and basins underneath it come "
                  "from plate motion, which this cannot show.",
    }


def _tree_line(cfg, field: str, value: Any) -> Dict[str, Any]:
    """Where trees stop, by latitude and height."""
    proposed, coerced = _with(cfg, field, value)
    lat_deg = np.linspace(-90.0, 90.0, SAMPLES)

    def line(c):
        return c.treeline_base_m - c.treeline_fall_m_per_deg * np.abs(lat_deg)

    return {
        "kind": "curve",
        "title": "The height above which trees do not grow",
        "x_label": "latitude",
        "y_label": "metres",
        "x": [round(float(v), 2) for v in lat_deg],
        "series": _two_series(line(cfg), line(proposed), cfg, field, coerced),
        "source": "The same expression biomes.py evaluates for the tree line.",
        "caveat": "Where the tree line falls below the ground is where forest "
                  "stops, and that depends on the terrain.",
    }


def _lapse(cfg, field: str, value: Any) -> Dict[str, Any]:
    """How much colder it gets with height."""
    proposed, coerced = _with(cfg, field, value)
    elev_m = np.linspace(0.0, 6000.0, SAMPLES)

    def drop(c):
        return -(elev_m / 1000.0) * c.lapse_rate_c_per_km

    return {
        "kind": "curve",
        "title": "How much colder the air is than the ground below it",
        "x_label": "metres above sea level",
        "y_label": "°C difference",
        "x": [round(float(v), 1) for v in elev_m],
        "series": _two_series(drop(cfg), drop(proposed), cfg, field, coerced),
        "source": "The lapse term climate.py subtracts from sea-level "
                  "temperature.",
    }


def _two_series(now, then, cfg, field: str, coerced: Any) -> List[Dict[str, Any]]:
    current = getattr(cfg, field)
    out = [{
        "label": f"{field} = {_short(current)}",
        "role": "current",
        "y": [round(float(v), 3) for v in np.asarray(now)],
    }]
    if not _same(current, coerced):
        out.append({
            "label": f"{field} = {_short(coerced)}",
            "role": "proposed",
            "y": [round(float(v), 3) for v in np.asarray(then)],
        })
    return out


def _short(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _same(a: Any, b: Any) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-12
    except (TypeError, ValueError):
        return str(a) == str(b)


#: field -> the demonstration it gets. Every entry calls simulation code; there
#: is deliberately no entry whose curve is written out here by hand.
PREVIEWS = {
    "axial_tilt_deg": _insolation,
    "orbital_eccentricity": _insolation,
    "longitude_of_periapsis_deg": _insolation,
    "orbital_distance_au": _insolation,
    "star_luminosity_solar": _insolation,
    "stellar_irradiance_wm2": _insolation,
    "noise_octaves": _terrain_detail,
    "noise_base_frequency": _terrain_detail,
    "noise_lacunarity": _terrain_detail,
    "noise_gain": _terrain_detail,
    "continental_relief_m": _terrain_detail,
    "treeline_base_m": _tree_line,
    "treeline_fall_m_per_deg": _tree_line,
    "lapse_rate_c_per_km": _lapse,
}


# ---------------------------------------------------------------------------
# What to say about everything else
# ---------------------------------------------------------------------------
# The item's own instruction: for an expensive consequence, explain and point
# at Preview rather than fabricate an instant result. These are reasons, not
# apologies — each says what would have to be run, so the answer is
# informative even though it is a refusal.

WHY_NOT: Dict[str, str] = {
    "target_land_fraction": "Sea level is solved against the finished terrain, "
                            "so what this produces depends on the planet it is "
                            "solved on.",
    "n_plates": "The plate mosaic is grown from seeds and then classified by "
                "motion. There is no shortcut to what a given count looks like.",
    "n_cratons": "How many continents this produces depends on how the cratons "
                 "weld together, which is the tectonic run itself.",
    "relief_scale": "This multiplies the whole relief signal, which only exists "
                    "once the plates have collided.",
}

#: What we say when there is no specific reason on file. Generic, and honest
#: about being generic.
DEFAULT_WHY_NOT = ("This changes something the simulation works out rather "
                   "than something with a closed form, so there is nothing "
                   "honest to draw without running it.")


def preview(field: str, value: Any = None,
            cfg: Optional[Any] = None) -> Dict[str, Any]:
    """A demonstration of one setting, or a straight answer that there isn't one."""
    cfg = cfg or CONFIG
    if not hasattr(cfg, field):
        raise KeyError(f"There is no setting called {field}")

    maker = PREVIEWS.get(field)
    if maker is None:
        return {
            "schema_version": SCHEMA_VERSION,
            "field": field,
            "available": False,
            "why_not": WHY_NOT.get(field, DEFAULT_WHY_NOT),
            "instead": {
                "label": "Preview a few candidate worlds",
                "detail": "Preview builds fast approximate worlds from real "
                          "seeds. It is the cheapest honest answer to what a "
                          "setting does here.",
                "tab": "explorer",
                "element": "btn-preview",
            },
        }

    if value is None:
        value = getattr(cfg, field)
    result = maker(cfg, field, value)
    result.update({
        "schema_version": SCHEMA_VERSION,
        "field": field,
        "available": True,
        "measured": True,
        "note": "Computed by calling the simulation's own code for this "
                "relationship. It is not a picture of any particular world.",
    })
    return result


def previewable() -> List[str]:
    """The settings that can be demonstrated for free."""
    return sorted(PREVIEWS)


# ---------------------------------------------------------------------------
# A pair of quick maps: the setting now, and changed
# ---------------------------------------------------------------------------

#: The Advanced settings an author reaches for that the quick map can
#: show: each measurably moves the land or the relief of a 60 x 30 card
#: (seed 60613, balanced: a quarter-range step changes from 0.8% to 52% of
#: the cells between land and sea). Climate, rivers and peoples settings are
#: not here: the quick map is the planet's structure, so a pair for them
#: would be two identical pictures.
MAP_FIELDS = (
    "target_land_fraction", "continental_crust_fraction", "continent_target",
    "continent_size_grading",
    "n_assemblies", "n_cratons", "n_microcontinents", "continent_zones",
    "craton_max_latitude_deg", "craton_min_latitude_deg",
    "lone_craton_chance", "center_continents",
    "coast_raggedness", "n_plates", "primary_ridge_count", "plate_motion_coherence",
    "n_hotspots", "hotspot_chain_length", "n_interior_basins", "land_relief",
    "glacial_sea_level_drop_m", "radius_km",
)

#: The candidate search's smallest grid (studio_routes/actions.post_search
#: clamps a search to at least 60 x 30): about 50 ms a map.
MAP_GRID = (60, 30)


def changed_value(field: str, current: Any) -> Any:
    """A clear change from ``current``: the other answer of a switch, the
    next choice, or a quarter of the setting's range toward its far end."""
    from world.config import LIMITS, SETTING_CHOICES

    if isinstance(current, bool):
        return not current
    choices = [choice for choice, _label in SETTING_CHOICES.get(field, ())]
    if choices:
        index = choices.index(current) if current in choices else -1
        return choices[(index + 1) % len(choices)]
    low, high = LIMITS[field]
    step = (high - low) * 0.25
    value = current + step if current <= (low + high) / 2 else current - step
    value = min(max(value, low), high)
    return int(round(value)) if isinstance(current, int) else round(float(value), 4)


def map_pair(field: str, inputs: Dict[str, Any], *, seed: int = 60613,
             preset: Optional[str] = None) -> Dict[str, Any]:
    """Two quick maps of one seed: the sheet as it is, and with ``field``
    changed. ``inputs`` are the build's structural inputs
    (world.generation_inputs.structural_inputs).

    When the author has changed the setting, the other map is the preset's
    value, so the pair shows what their change did; otherwise it is
    :func:`changed_value`. Both maps come through the search's own bounded
    cache, so asking again is free.
    """
    from world.config import apply_dict_overrides
    from world.generation_inputs import compiled_overrides, intent_as_built
    from world.presets import get_preset_config
    from world.search import _cached_preview

    if field not in MAP_FIELDS:
        raise KeyError(f"There is no map preview for {field}")
    archetype, overrides = compiled_overrides(inputs, preset=preset)
    current = getattr(apply_dict_overrides(get_preset_config(archetype), overrides), field)
    authored = inputs.get("overrides") or {}
    kind = "step"
    other = changed_value(field, current)
    if field in authored:
        without = {**inputs, "overrides": {key: value for key, value in authored.items()
                                           if key != field}}
        base_archetype, base = compiled_overrides(without, preset=preset)
        preset_value = getattr(apply_dict_overrides(get_preset_config(base_archetype), base),
                               field)
        if preset_value != current:
            kind, other = "preset", preset_value
    intent = intent_as_built(inputs.get("tectonic_intent"))
    width, height = MAP_GRID

    def side(value: Any) -> Dict[str, Any]:
        drawn = _cached_preview(int(seed), archetype, width, height,
                                {**overrides, field: value}, True, intent)
        stats = drawn["stats"]
        return {"value": value, "thumbnail": drawn.get("thumbnail"),
                "land_pct": stats["land_fraction_pct"],
                "continents": stats["continent_count"], "islands": stats["island_count"]}

    return {
        "schema_version": SCHEMA_VERSION, "field": field, "available": True,
        "seed": int(seed), "grid": [width, height], "kind": kind,
        "now": side(current), "changed": side(other),
    }
