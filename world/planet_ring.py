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
        "axial_tilt_deg": cfg.axial_tilt_deg, "year_length_days": cfg.year_length_days,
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


class Light:
    """Parallel stellar rays, an opaque cylindrical habitat, and a spherical globe.

    Phase zero is northern midwinter, like the globe climate. The ascending
    node lies on the equinox axis. Lengths below are in planet radii.
    """
    def __init__(self, system):
        import numpy as np
        ring = system["rings"][0]
        self.planet = system["planet"]
        self.r = ring["radius_km"] / self.planet["radius_km"]
        self.h = ring["width_km"] / (2 * self.planet["radius_km"])
        inclination = math.radians(ring["plane"]["tilt_deg"])
        node = math.radians(ring["plane"]["node_deg"])
        self.normal = np.array([math.sin(node) * math.sin(inclination),
                                -math.cos(node) * math.sin(inclination), math.cos(inclination)])
        self.tilt = math.radians(self.planet["axial_tilt_deg"])
        self.outside = system["habitat_mode"] == "outside"
        self.hours = ring["spin"]["hours"]
        # Diffuse reflected irradiance, with a mean illuminated fraction.
        self.planetshine = 0.30 / (4 * self.r**2)
        self.ringshine = 0.20 * self.h / (math.pi * self.r)

    def sun(self, phase):
        import numpy as np
        longitude = math.tau * (phase - .25)
        return np.array([math.cos(longitude), math.sin(longitude) * math.cos(self.tilt),
                         math.sin(longitude) * math.sin(self.tilt)])

    def ground_ray(self, latitude, hour_angle, phase):
        """Incidence and occultation where the surface-to-sun ray exits the cylinder."""
        import numpy as np
        sun = self.sun(phase)
        longitude = hour_angle + math.atan2(sun[1], sun[0])
        x = np.cos(latitude) * np.cos(longitude)
        y = np.cos(latitude) * np.sin(longitude)
        z = np.sin(latitude)
        dot = x * sun[0] + y * sun[1] + z * sun[2]
        n = self.normal
        height = x * n[0] + y * n[1] + z * n[2]
        axial = float(sun @ n)
        a = 1 - axial**2
        if a < 1e-12:
            return dot, np.zeros_like(dot)
        b = dot - height * axial
        distance = (np.sqrt(b*b + a * (self.r**2 - 1 + height**2)) - b) / a
        # Solar half-angle (~0.27°) softens the two rim boundaries.
        penumbra = np.maximum(distance * .00465, 1e-8)
        blocked = np.clip(.5 + (self.h - np.abs(height + axial * distance)) / (2 * penumbra), 0, 1)
        return dot, blocked

    def planet_day(self, latitude, phase):
        """Direct energy transmitted, and fraction of a full day spent in shadow."""
        import numpy as np
        hour = (np.arange(144) + .5) * math.tau / 144
        dot, shadow = self.ground_ray(np.asarray(latitude)[..., None], hour, phase)
        daylight = np.maximum(0, dot)
        lost = (daylight * shadow).sum(axis=-1) / np.maximum(daylight.sum(axis=-1), 1e-12)
        return 1 - lost, np.mean((dot > 0) * shadow, axis=-1)

    def eclipse_half_angle(self, phase, y_km):
        """Half the azimuth interval whose ray to the star intersects the planet."""
        import numpy as np
        axial = float(self.sun(phase) @ self.normal)
        y = np.asarray(y_km) / self.planet["radius_km"]
        threshold = (np.sqrt(self.r**2 + y*y - 1) + y * axial)
        return np.arccos(np.clip(threshold / max(self.r * math.sqrt(max(0, 1 - axial**2)), 1e-12), -1, 1))

    def shade_overlay(self, pixels, lat_deg, lon_deg, sun, phase):
        """Darken the daylight shadow and reveal reflected light through the night overlay."""
        import numpy as np
        meridian = math.atan2(sun[1], sun[0])
        incidence, blocked = self.ground_ray(np.deg2rad(lat_deg), np.deg2rad(lon_deg) - meridian, phase)
        dark = pixels[..., 3].astype(float) / 255
        shade = .65 * blocked * np.clip(incidence * 8, 0, 1)
        pixels[..., 3] = np.rint(255 * np.where(incidence > 0, dark + (1-dark)*shade,
                                                 dark * (1 - math.sqrt(self.ringshine)))).astype(np.uint8)

    def ring_sunlight(self, grid, cfg):
        import numpy as np
        from .flat_sun import FlatSunlight, MONTHS
        flux, daylight = [], []
        for month in range(MONTHS):
            phase = (month + .5) / MONTHS
            axial = float(self.sun(phase) @ self.normal)
            angle = self.eclipse_half_angle(phase, grid.y2d_km)
            # A supported highway's external floor faces away from the planet.
            # Its eclipse is on the night side. Inward habitats lose noon light.
            overlap = 0 if self.outside else np.minimum(angle, math.pi / 2)
            fraction = np.broadcast_to(.5 - overlap / math.pi, grid.y2d_km.shape)
            gain = math.sqrt(max(0, 1 - axial**2)) * (1 - np.sin(overlap)) / math.pi
            flux.append(np.broadcast_to(cfg.stellar_irradiance_wm2 * (
                gain + self.planetshine * (1 - fraction)), (grid.h, grid.w)))
            daylight.append(np.broadcast_to(fraction, (grid.h, grid.w)))
        return FlatSunlight(np.stack(flux), np.stack(daylight), "orbital", (0.0,) * MONTHS)


def light_for_sheet(folder):
    from .ring_system import system_for_ring_dir
    ctx = system_for_ring_dir(folder)
    return Light(ctx[1]) if ctx and ctx[1].get("system_mode") == "planet_ring" else None
