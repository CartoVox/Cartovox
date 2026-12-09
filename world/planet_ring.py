"""The central globe of a planet + ring system, in K11's sheet store."""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping

from .config import LIMITS
from .ui_text import Text


def planet_record(raw, mode, seed, detail):
    from .brief import build_refusal, normalize_brief
    from .composition import compose
    from .ring_system import _clean_number, _clean_seed, _clean_text
    if mode not in ("orbit", "inside", "outside") or not isinstance(raw, Mapping):
        raise ValueError(Text("Choose a planet and a habitat mode."))
    brief = raw.get("brief", {})
    if not isinstance(brief, Mapping):
        raise ValueError(Text("Choose a planet and a habitat mode."))
    brief = normalize_brief(brief)
    refusal = build_refusal(brief)
    if refusal:
        raise ValueError(refusal)
    cfg = compose(brief)["config"]
    fate = raw.get("home_fate", "")
    if fate not in ("", "ruined", "recovering"):
        raise ValueError(Text("Choose a planet and a habitat mode."))
    return {
        "id": "planet", "role": "planet", "sheet_dir": "rings/planet",
        "name": _clean_text(raw.get("name"), fallback="Home"),
        "seed": _clean_seed(raw.get("seed"), (seed + 101) % 2**31),
        "detail": detail, "brief": brief, "home_fate": fate,
        **{key: _clean_number(raw.get(key, getattr(cfg, key)), *LIMITS[key])
           for key in ("radius_km", "gravity", "day_length_hours")},
        "axial_tilt_deg": cfg.axial_tilt_deg,
    }


def habitat_settings(planet, mode, item, options):
    from .ring_system import _clean_number
    from .ringworld import DEFAULT_ORBIT_WM2
    radius = _clean_number(item.get("radius_km", 10000), *LIMITS["ring_radius_km"])
    if radius <= planet["radius_km"]:
        raise ValueError(Text("The ring radius must exceed the planet radius."))
    settings = dict(options, ring_radius_km=radius,
                    flat_width_km=min(40000.0, math.tau * radius),
                    flat_height_km=item.get("width_km", options.get("flat_height_km", 1000)),
                    ring_light_source="orbital", ring_spin_hours=0)
    settings.setdefault("stellar_irradiance_wm2", DEFAULT_ORBIT_WM2)
    local_g = planet["gravity"] * (planet["radius_km"] / radius) ** 2
    if mode == "outside":
        settings.update(gravity=local_g, ring_spin_hours=planet["day_length_hours"])
    elif mode == "orbit":
        # The habitat follows a circular orbit. Its local floor gravity is an
        # engineered setting, independent of its revolution about the planet.
        settings["ring_spin_hours"] = math.tau * math.sqrt(radius * 1000 / local_g) / 3600
    return settings


def place_elevators(folder, system):
    """Place both ends at the two equatorial nodes of the supported highway."""
    from .override import add_story_pin, get_world_overrides
    from .ui_text import say
    ring = system["rings"][0]
    home = system["planet"]
    at_home = folder.endswith("/" + home["id"])
    other = ring["name"] if at_home else home["name"]
    existing = {pin.get("id") for pin in get_world_overrides(folder).get("custom_pois", [])}
    for index, longitude in enumerate((0.0, -180.0), 1):
        pin_id = f"edit_orbital_elevator_{index}"
        if pin_id not in existing:
            add_story_pin(folder, {"id": pin_id, "lat": 0.0, "lon": longitude,
                                   "name": say(Text("Elevator {number}", number=index), system.get("language", "en")),
                                   "description": say(Text("Passenger and cargo tether to {name}.", name=other),
                                                      system.get("language", "en"))})


def build_planet(record, folder, memory_profile, log, progress, cancel):
    from generate import build_world
    from .composition import compose
    from .generation_quality import enforce_studio_quality
    from .home_fate import apply_created
    from .low_memory import resolve
    from .manifest import ensure_manifest, save_world_brief
    from .ring_system import _seed_ring_name, _stamp_ring_name_in_summary
    cfg = compose(record["brief"])["config"]
    cfg = dataclasses.replace(cfg, out_dir=folder, seed=record["seed"],
                              **{k: record[k] for k in ("radius_km", "gravity", "day_length_hours")})
    cfg, _ = enforce_studio_quality(cfg, tier=record["detail"])
    cfg, _ = resolve(cfg, memory_profile)
    _seed_ring_name(folder, record["name"])
    ensure_manifest(folder, world_id=record["id"], seed=cfg.seed, name=record["name"],
                    resolved_config=cfg)
    save_world_brief(folder, record["brief"])
    build_world(cfg, log_callback=log, progress_callback=progress, cancel_callback=cancel)
    _stamp_ring_name_in_summary(folder, record["name"])
    apply_created(folder, record["home_fate"], name=record["name"])
