"""The central globe, coupled light, and orbital tethers of a planet + ring system.

Built on K11's multi-sheet ring-system store (``ring_system.json`` +
``rings/planet/`` + ``rings/<ring_id>/``) so plain planets, single rings and
multi-ring systems never touch this module.

Three physical habitat modes are supported:

* ``orbit`` — a ring habitat in circular Keplerian orbit round the planet
  (orbital period ``2*pi*sqrt(R^3 / GM) = 2*pi*sqrt(R / g_local)``; floor
  gravity is an engineered local setting; shuttle traffic to the planet).
* ``inside`` — a ring encircling the planet with its habitat on the inner
  surface facing the planet overhead; spin supplies surface gravity via
  :func:`world.ringworld.properties` (``T = 2*pi*sqrt(R / g)``; shuttle traffic).
* ``outside`` — an orbital-ring "floating highway" on the outer surface above
  the planet, co-rotating with the planet's day so gravity comes from the
  planet (``g_p * (R_p / R)^2``) and orbital tethers/elevators anchor to the
  planet's equator as places on both bodies.

Coupled light follows textbook parallel-ray geometry and Heller & Barnes (2013)
Lambertian reflected + thermal-IR planetshine for inward-facing habitats.
"""
from __future__ import annotations

import dataclasses
import math
import os
from collections.abc import Mapping
from typing import Any

from .config import LIMITS
from .ui_text import Figure, Text

HABITAT_MODES = ("orbit", "inside", "outside")
DEFAULT_RADIUS_BY_MODE = {
    "orbit": 18000.0,
    "inside": 10000.0,
    "outside": 6671.0,
}
PLANET_BOND_ALBEDO = 0.30
RING_BOND_ALBEDO = 0.25
SOLAR_HALF_ANGLE_RAD = 0.00465  # ~0.266 deg (Sun at 1 AU)


def _wrap180(deg: float) -> float:
    wrapped = ((float(deg) + 180.0) % 360.0) - 180.0
    return -180.0 if wrapped == 180.0 else wrapped


def planet_record(raw: Any, mode: Any, seed: int, detail: str, *,
                  star_flux: float | None = None) -> dict[str, Any]:
    from .brief import build_refusal, normalize_brief
    from .composition import compose
    from .ring_system import _clean_number, _clean_seed, _clean_text
    if mode not in HABITAT_MODES or not isinstance(raw, Mapping):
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
    flux = (
        _clean_number(star_flux, *LIMITS["stellar_irradiance_wm2"])
        if star_flux is not None
        else _clean_number(raw.get("stellar_irradiance_wm2", cfg.stellar_irradiance_wm2),
                           *LIMITS["stellar_irradiance_wm2"])
    )
    return {
        "id": "planet",
        "role": "planet",
        "sheet_dir": "rings/planet",
        "name": _clean_text(raw.get("name"), fallback="Home"),
        "seed": _clean_seed(raw.get("seed"), (seed + 101) % 2**31),
        "detail": detail,
        "brief": brief,
        "home_fate": fate,
        "radius_km": _clean_number(raw.get("radius_km", cfg.radius_km), *LIMITS["radius_km"]),
        "gravity": _clean_number(raw.get("gravity", cfg.gravity), *LIMITS["gravity"]),
        "day_length_hours": _clean_number(raw.get("day_length_hours", cfg.day_length_hours),
                                          *LIMITS["day_length_hours"]),
        "axial_tilt_deg": _clean_number(raw.get("axial_tilt_deg", cfg.axial_tilt_deg),
                                        *LIMITS["axial_tilt_deg"]),
        "year_length_days": _clean_number(raw.get("year_length_days", cfg.year_length_days),
                                          *LIMITS["year_length_days"]),
        "stellar_irradiance_wm2": flux,
    }


def habitat_settings(planet: Mapping[str, Any], mode: str, item: Mapping[str, Any],
                     options: Mapping[str, Any], *,
                     star_flux: float | None = None) -> dict[str, Any]:
    from .ring_system import _clean_number
    from .ringworld import EARTH_WM2
    default_r = DEFAULT_RADIUS_BY_MODE.get(mode, 10000.0)
    if default_r <= planet["radius_km"]:
        default_r = float(planet["radius_km"]) + 300.0
    radius = _clean_number(item.get("radius_km", default_r), *LIMITS["ring_radius_km"])
    if radius <= planet["radius_km"]:
        raise ValueError(Text("The ring radius must exceed the planet radius."))
    mapped_length = min(float(LIMITS["flat_width_km"][1]), max(float(LIMITS["flat_width_km"][0]), math.tau * radius))
    raw_width = item.get("width_km", options.get("flat_height_km", 1000.0))
    width_km = _clean_number(raw_width, *LIMITS["flat_height_km"])
    if width_km > mapped_length / 2.0:
        raise ValueError(Text("The belt width must be at most half the mapped length."))
    flux = (
        float(star_flux)
        if star_flux is not None
        else float(planet.get("stellar_irradiance_wm2") or EARTH_WM2)
    )
    settings = dict(
        options,
        ring_radius_km=radius,
        flat_width_km=mapped_length,
        flat_height_km=width_km,
        ring_light_source="orbital",
        ring_spin_hours=0,
        stellar_irradiance_wm2=flux,
    )
    local_g = float(planet["gravity"]) * (float(planet["radius_km"]) / radius) ** 2
    if mode == "outside":
        if local_g < LIMITS["gravity"][0]:
            raise ValueError(Text("An outer highway must sit close enough for planet gravity to reach at least 0.5 m/s²."))
        settings.update(gravity=local_g, ring_spin_hours=float(planet["day_length_hours"]))
    elif mode == "orbit":
        # Circular Keplerian orbit round the planet: period = 2*pi*sqrt(R^3 / GM).
        # Local floor gravity stays the authored setting.
        settings["ring_spin_hours"] = math.tau * math.sqrt(radius * 1000.0 / local_g) / 3600.0
    return settings


def tether_specs(system: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Equatorial tether/elevator anchor coordinates for an outside orbital ring.

    A tilted highway meets the planet's equator at its two ascending/descending
    nodes; an equatorial highway (< 1 deg tilt) anchors at four quarter-points.
    Returns an empty list for ``orbit`` and ``inside`` modes.
    """
    if system.get("system_mode") != "planet_ring" or system.get("habitat_mode") != "outside":
        return []
    planet = system.get("planet") or {}
    rings = system.get("rings") or []
    if not planet or not rings:
        return []
    ring = rings[0]
    plane = ring.get("plane") or {}
    tilt = abs(float(plane.get("tilt_deg") or 0.0))
    node = float(plane.get("node_deg") or 0.0)
    altitude_km = round(max(0.0, float(ring.get("radius_km") or 0.0) - float(planet.get("radius_km") or 0.0)), 1)
    offsets = (0.0, 180.0) if tilt >= 1.0 else (0.0, 90.0, 180.0, 270.0)
    from .ui_text import say
    lang = str(system.get("language") or "en")
    out: list[dict[str, Any]] = []
    for index, delta in enumerate(offsets, 1):
        lon = round(_wrap180(node + delta), 2)
        out.append({
            "id": f"edit_orbital_elevator_{index}",
            "number": index,
            "name": say(Text("Elevator {number}", number=index), lang),
            "lat": 0.0,
            "lon": lon,
            "altitude_km": altitude_km,
        })
    return out


def place_elevators(folder: str, system: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Place paired tether/elevator anchors on the planet and the outside highway."""
    specs = tether_specs(system)
    if not specs:
        return []
    from .override import add_story_pin, get_world_overrides
    from .ui_text import say
    ring = system["rings"][0]
    home = system["planet"]
    lang = str(system.get("language") or "en")
    at_home = os.path.basename(os.path.normpath(folder)) == str(home["id"])
    other = ring["name"] if at_home else home["name"]
    existing = {pin.get("id") for pin in get_world_overrides(folder).get("custom_pois", [])}
    kind_label = say(Text("Orbital tether"), lang)
    placed: list[dict[str, Any]] = []
    for spec in specs:
        pin_id = spec["id"]
        if pin_id not in existing:
            alt_text = Figure(spec["altitude_km"], ",.0f")
            desc = say(Text("Passenger and cargo tether to {name} ({altitude} km).",
                            name=other, altitude=alt_text), lang)
            add_story_pin(folder, {
                "id": pin_id,
                "lat": spec["lat"],
                "lon": spec["lon"],
                "kind": kind_label,
                "name": spec["name"],
                "description": desc,
            })
            placed.append(spec)
    return placed


def build_planet(record: Mapping[str, Any], folder: str, memory_profile: str,
                 log, progress, cancel) -> None:
    from generate import build_world
    from .composition import compose
    from .generation_quality import enforce_studio_quality
    from .home_fate import apply_created
    from .low_memory import resolve
    from .manifest import ensure_manifest, save_world_brief
    from .ring_system import _seed_ring_name, _stamp_ring_name_in_summary
    cfg = compose(record["brief"])["config"]
    replacements = {
        "out_dir": folder,
        "seed": record["seed"],
        "radius_km": record["radius_km"],
        "gravity": record["gravity"],
        "day_length_hours": record["day_length_hours"],
        "axial_tilt_deg": record.get("axial_tilt_deg", cfg.axial_tilt_deg),
        "year_length_days": record.get("year_length_days", cfg.year_length_days),
    }
    if record.get("stellar_irradiance_wm2") is not None:
        replacements["stellar_irradiance_wm2"] = float(record["stellar_irradiance_wm2"])
    cfg = dataclasses.replace(cfg, **replacements)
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

    Phase zero is northern midwinter, matching :mod:`world.climate`. The
    ascending node lies on the equinox axis. Internal lengths are in planet
    radii.
    """

    def __init__(self, system: Mapping[str, Any]):
        import numpy as np
        ring = system["rings"][0]
        self.system = system
        self.ring = ring
        self.planet = system["planet"]
        self.mode = str(system.get("habitat_mode") or "inside")
        self.outside = self.mode == "outside"
        self.r = float(ring["radius_km"]) / float(self.planet["radius_km"])
        self.h = float(ring["width_km"]) / (2.0 * float(self.planet["radius_km"]))
        self.tilt_deg = float((ring.get("plane") or {}).get("tilt_deg") or 0.0)
        self.node_deg = float((ring.get("plane") or {}).get("node_deg") or 0.0)
        inclination = math.radians(self.tilt_deg)
        node = math.radians(self.node_deg)
        self.normal = np.array([
            math.sin(node) * math.sin(inclination),
            -math.cos(node) * math.sin(inclination),
            math.cos(inclination),
        ], dtype=np.float64)
        self.tilt = math.radians(float(self.planet["axial_tilt_deg"]))
        self.hours = float((ring.get("spin") or {}).get("hours") or 24.0)
        self.planet_albedo = PLANET_BOND_ALBEDO
        self.ring_albedo = RING_BOND_ALBEDO
        # Reflected visible planetshine (Heller & Barnes 2013 equatorial Lambertian
        # sphere mean over one orbit, fraction of stellar irradiance S). Zero on an
        # outside deck whose sky faces away from the planet.
        self.planetshine = 0.0 if self.outside else (8.0 / (3.0 * math.pi ** 2)) * self.planet_albedo / (self.r ** 2)
        self.planetshine_peak = 0.0 if self.outside else (2.0 / 3.0) * self.planet_albedo / (self.r ** 2)
        # Planet thermal IR emitted onto the inward floor (solar-equivalent TOA
        # flux fraction S / (4 r^2), since (1 - A_p) / (1 - A_ring) ~ 1).
        self.planet_ir_eq = 0.0 if self.outside else 0.25 / (self.r ** 2)
        # Equatorial reflected visible ringshine on the planet's night hemisphere.
        self.ringshine = self.ring_albedo * self.h / (math.pi * self.r)

    def sun(self, phase: float):
        import numpy as np
        longitude = math.tau * (float(phase) - 0.25)
        return np.array([
            math.cos(longitude),
            math.sin(longitude) * math.cos(self.tilt),
            math.sin(longitude) * math.sin(self.tilt),
        ], dtype=np.float64)

    def ringshine_visibility(self, latitude_rad):
        """Horizon visibility weight (0..1) of the ring arch at ``latitude_rad``.

        Beyond ``arccos(1 / r) + ring_tilt`` the ring sits permanently below the
        local horizon and contributes zero ringshine.
        """
        import numpy as np
        lat = np.abs(np.asarray(latitude_rad, dtype=np.float64))
        effective = np.maximum(0.0, lat - math.radians(self.tilt_deg))
        horizon = 1.0 / max(self.r, 1.0001)
        span = max(1.0 - horizon, 1e-6)
        return np.clip((np.cos(effective) - horizon) / span, 0.0, 1.0)

    def ringshine_at(self, latitude_rad):
        """Visible reflected ringshine (fraction of stellar flux) at ``latitude_rad``."""
        return self.ringshine * self.ringshine_visibility(latitude_rad)

    def ground_ray(self, latitude, hour_angle, phase: float):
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
        a = 1.0 - axial ** 2
        if a < 1e-12:
            return dot, np.zeros_like(dot)
        b = dot - height * axial
        distance = (np.sqrt(np.maximum(0.0, b * b + a * (self.r ** 2 - 1.0 + height ** 2))) - b) / a
        penumbra = np.maximum(distance * SOLAR_HALF_ANGLE_RAD, 1e-8)
        blocked = np.clip(0.5 + (self.h - np.abs(height + axial * distance)) / (2.0 * penumbra), 0.0, 1.0)
        return dot, blocked

    def planet_day(self, latitude, phase: float):
        """Direct energy transmitted, and fraction of a full day spent in shadow."""
        import numpy as np
        hour = (np.arange(144) + 0.5) * math.tau / 144.0
        dot, shadow = self.ground_ray(np.asarray(latitude)[..., None], hour, phase)
        daylight = np.maximum(0.0, dot)
        lost = (daylight * shadow).sum(axis=-1) / np.maximum(daylight.sum(axis=-1), 1e-12)
        return 1.0 - lost, np.mean((dot > 0.0) * shadow, axis=-1)

    def planet_shadow_spans(self, latitude_rad: float, phase: float, day_hours: float,
                            steps: int = 288) -> dict[str, Any]:
        """Local-solar-time spans when the ring hides the risen sun at ``latitude_rad``."""
        import numpy as np
        clock = (np.arange(steps) + 0.5) / steps
        hour_angle = math.tau * (clock - 0.5)
        dot, shadow = self.ground_ray(float(latitude_rad), hour_angle, phase)
        behind = (dot > 0.0) & (shadow >= 0.25)
        spans: list[list[float]] = []
        start = None
        for idx, flag in enumerate(behind):
            if flag and start is None:
                start = idx
            if (not flag or idx == steps - 1) and start is not None:
                end = idx if not flag else idx + 1
                spans.append([round(start / steps * day_hours, 3), round(end / steps * day_hours, 3)])
                start = None
        plain = float(np.maximum(dot, 0.0).sum())
        kept = float((np.maximum(dot, 0.0) * (1.0 - shadow)).sum())
        lost = 0.0 if plain <= 1e-12 else max(0.0, 1.0 - kept / plain)
        shadow_hours = float(np.mean((dot > 0.0) * shadow)) * day_hours
        return {
            "spans_hours": spans,
            "sunlight_lost": round(lost, 3),
            "shadow_hours": round(shadow_hours, 2),
        }

    def eclipse_half_angle(self, phase: float, y_km):
        """Half the azimuth interval whose ray to the star intersects the planet."""
        import numpy as np
        axial = float(self.sun(phase) @ self.normal)
        y = np.asarray(y_km, dtype=np.float64) / float(self.planet["radius_km"])
        threshold = np.sqrt(np.maximum(0.0, self.r ** 2 + y * y - 1.0)) + y * axial
        denom = max(self.r * math.sqrt(max(0.0, 1.0 - axial ** 2)), 1e-12)
        return np.arccos(np.clip(threshold / denom, -1.0, 1.0))

    def planet_view_factor(self, y_km):
        """Radiative view factor (R_p/R)^2 * (1 + (y/R)^2)^(-3/2) from inward floor."""
        import numpy as np
        y = np.asarray(y_km, dtype=np.float64) / float(self.ring["radius_km"])
        return (1.0 / (self.r ** 2)) * np.power(1.0 + y * y, -1.5)

    def shade_overlay(self, pixels, lat_deg, lon_deg, sun, phase: float) -> None:
        """Darken the daylight shadow band and gently lift night where the ring is visible."""
        import numpy as np
        meridian = math.atan2(sun[1], sun[0])
        lat_rad = np.deg2rad(lat_deg)
        incidence, blocked = self.ground_ray(lat_rad, np.deg2rad(lon_deg) - meridian, phase)
        dark = pixels[..., 3].astype(np.float64) / 255.0
        shade = 0.65 * blocked * np.clip(incidence * 8.0, 0.0, 1.0)
        # Keep daytime shadow a cool umbra even near the dusk/dawn terminator.
        day_mask = (incidence > 0.0) & (shade > 0.01)
        if np.any(day_mask):
            shadow_rgb = np.array([10.0, 16.0, 32.0], dtype=np.float64)
            blend = np.clip(shade / np.maximum(dark + (1.0 - dark) * shade, 1e-6), 0.0, 1.0)[..., None]
            rgb = pixels[..., :3].astype(np.float64)
            rgb = np.where(day_mask[..., None], rgb * (1.0 - blend) + shadow_rgb * blend, rgb)
            pixels[..., :3] = np.clip(np.rint(rgb), 0, 255).astype(np.uint8)
        night_lift = np.sqrt(np.maximum(0.0, self.ringshine_at(lat_rad)))
        night_alpha = dark * np.clip(1.0 - night_lift, 0.55, 1.0)
        pixels[..., 3] = np.clip(
            np.rint(255.0 * np.where(incidence > 0.0, dark + (1.0 - dark) * shade, night_alpha)),
            0, 255,
        ).astype(np.uint8)

    def ring_sunlight(self, grid, cfg):
        """Monthly floor insolation and daylight fraction for the paired ring."""
        import numpy as np
        from .flat_sun import FlatSunlight, MONTHS
        flux_months, daylight_months = [], []
        s_star = float(cfg.stellar_irradiance_wm2)
        fp = None if self.outside else self.planet_view_factor(grid.y2d_km)
        for month in range(MONTHS):
            phase = (month + 0.5) / MONTHS
            axial = float(self.sun(phase) @ self.normal)
            s_perp = math.sqrt(max(0.0, 1.0 - axial ** 2))
            if self.outside:
                # Outward-facing orbital highway: unobstructed daytime sun; the
                # planet sits underfoot so no sky-side planetshine reaches the deck.
                fraction = np.full(grid.y2d_km.shape, 0.5, dtype=np.float64)
                monthly_flux = np.full((grid.h, grid.w), s_star * s_perp / math.pi, dtype=np.float64)
            else:
                # Inward-facing habitat: planet eclipses local noon and fills the
                # sky with reflected visible planetshine + thermal IR (Heller & Barnes 2013).
                angle = self.eclipse_half_angle(phase, grid.y2d_km)
                overlap = np.minimum(angle, math.pi / 2.0)
                fraction = 0.5 - overlap / math.pi
                q_sun = s_star * s_perp * (1.0 - np.sin(overlap)) / math.pi
                q_vis = s_star * (8.0 / (3.0 * math.pi ** 2)) * self.planet_albedo * fp
                q_ir_eq = s_star * 0.25 * fp
                monthly_flux = np.broadcast_to(q_sun + q_vis + q_ir_eq, (grid.h, grid.w)).copy()
            flux_months.append(monthly_flux)
            daylight_months.append(np.broadcast_to(fraction, (grid.h, grid.w)).copy())
        return FlatSunlight(np.stack(flux_months), np.stack(daylight_months), "orbital", (0.0,) * MONTHS)

    def ring_night_brightness(self, lit, hour_fraction: float, phase_offset,
                              month: float, y_km):
        """Relative brightness (0..1) across the ring for the Day & night map overlay."""
        import numpy as np
        if self.outside:
            return np.where(lit > 0.0, 1.0, 0.0)
        angle = math.tau * ((hour_fraction + phase_offset) % 1.0 - 0.5)
        separation = np.arccos(np.clip(np.cos(angle), -1.0, 1.0))
        eclipsed = separation < self.eclipse_half_angle(0.25 + (month + 0.5) / 12.0, y_km)
        # Planet phase: NEW (0) at noon (angle = 0), FULL (1) at midnight (angle = ±pi).
        fullness = 0.5 * (1.0 - np.cos(angle))
        night_glow = np.clip(math.sqrt(max(0.0, self.planetshine_peak)) * fullness, 0.0, 0.55)
        eclipse_umbra = 0.06
        return np.where(lit > 0.0, np.where(eclipsed, eclipse_umbra, 1.0), night_glow)


def physics_summary(system: Mapping[str, Any]) -> dict[str, Any]:
    """Measured physical and radiative summary of a planet + ring system."""
    light = Light(system)
    planet = system["planet"]
    ring = system["rings"][0]
    spin = ring.get("spin") or {}
    r_p = float(planet["radius_km"])
    r_ring = float(ring["radius_km"])
    g_p = float(planet["gravity"])
    local_g = g_p * (r_p / r_ring) ** 2
    s_star = float((system.get("star") or {}).get("stellar_irradiance_wm2")
                   or planet.get("stellar_irradiance_wm2") or 1361.0)
    day_h = float(spin.get("hours") or light.hours)
    orbital_h = math.tau * math.sqrt(r_ring * 1000.0 / local_g) / 3600.0
    ang_diam_deg = 2.0 * math.degrees(math.asin(min(1.0, r_p / r_ring)))
    monthly_ecl = [
        float(light.eclipse_half_angle((m + 0.5) / 12.0, 0.0)) * day_h / math.pi
        for m in range(12)
    ]
    eq_ecl = float(light.eclipse_half_angle(0.25, 0.0)) * day_h / math.pi
    sol_ecl = float(light.eclipse_half_angle(0.0, 0.0)) * day_h / math.pi
    tethers = tether_specs(system)
    return {
        "habitat_mode": light.mode,
        "planet_name": str(planet.get("name") or "Home"),
        "ring_name": str(ring.get("name") or "Habitat"),
        "planet_radius_km": round(r_p, 1),
        "radius_km": round(r_ring, 1),
        "altitude_km": round(max(0.0, r_ring - r_p), 1),
        "width_km": round(float(ring.get("width_km") or 0.0), 1),
        "tilt_deg": round(light.tilt_deg, 2),
        "node_deg": round(light.node_deg, 2),
        "planet_gravity_ms2": round(local_g, 4),
        "floor_gravity_ms2": round(float(spin.get("gravity_ms2") or local_g), 4),
        "spin_gravity_ms2": round(float(spin.get("spin_gravity_ms2") or 0.0), 4),
        "ring_day_hours": round(day_h, 4),
        "orbital_period_hours": round(orbital_h, 4),
        "rim_speed_kms": round(float(spin.get("speed_kms") or 0.0), 4),
        "rpm": round(float(spin.get("rpm") or 0.0), 6),
        "planet_angular_diameter_deg": round(ang_diam_deg, 1),
        "eclipse_equinox_hours": 0.0 if light.outside else round(eq_ecl, 3),
        "eclipse_solstice_hours": 0.0 if light.outside else round(sol_ecl, 3),
        "eclipse_min_hours": 0.0 if light.outside else round(min(monthly_ecl), 3),
        "eclipse_max_hours": 0.0 if light.outside else round(max(monthly_ecl), 3),
        "night_shadow_equinox_hours": round(eq_ecl, 3) if light.outside else 0.0,
        "planetshine_wm2": round(light.planetshine * s_star, 2),
        "planetshine_peak_wm2": round(light.planetshine_peak * s_star, 2),
        "planet_ir_wm2": round(light.planet_ir_eq * s_star, 2),
        "ringshine_wm2": round(light.ringshine * s_star, 2),
        "tether_count": len(tethers),
        "transport_mode": "tether" if light.outside else "shuttle",
    }


def light_for_sheet(folder: str | None) -> Light | None:
    if not folder:
        return None
    from .ring_system import system_for_ring_dir
    ctx = system_for_ring_dir(folder)
    return Light(ctx[1]) if ctx and ctx[1].get("system_mode") == "planet_ring" else None
