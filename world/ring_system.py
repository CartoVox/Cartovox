"""Named systems of 2–5 ringworlds orbiting one shared star (K11 Phase 1).

On-disk layout inside one Library world folder (``worlds/<world_id>/``):

* ``world.json`` — Library project manifest (the system's own name, seed,
  revisions and status);
* ``ring_system.json`` — authoritative system record: system name, preset,
  shared star, system clock seam, ``shared_story`` seam (``False`` in
  Phase 1), ``primary_ring_id``, ``active_ring_id`` and the 2–5 ring records;
* ``rings/<ring_id>/`` — one complete, self-contained flat-ringworld folder
  produced by :func:`world.flat_world.build`, with its own ``world_config.json``,
  ``flat_world.json``, ``flat_world.npz``, ``world_data.npz``,
  ``world_summary.json``, ``maps/*.png``, names, nations, cities and lore;
* root ``world_config.json``, ``flat_world.json``, ``world_summary.json``,
  ``01_relief.png`` and ``02_biomes.png`` — lightweight system/primary mirrors
  so Library cards, storage accounting and legacy readers work without
  duplicating large ``.npz`` archives.

Single-ring worlds and planets never write ``ring_system.json`` and stay
byte-identical.

Phase 2 seams defined here (inactive in Phase 1):
* ``shared_story`` & :func:`shared_story_context` (one history across rings);
* :func:`eclipse_context` (intervening sibling shadows into ``ringworld.sunlight``);
* :func:`orbital_season_context` (orbital plane seasons & syzygy clock);
* :func:`cross_ring_records` (cross-ring search, dossier, per-ring exports and
  system overview sheet).
"""

from __future__ import annotations

import copy
import dataclasses
import math
import os
import re
import shutil
import time
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import numpy as np

from .config import LIMITS
from .ringworld import (
    DEFAULT_LAMP_WM2,
    DEFAULT_ORBIT_WM2,
    DEFAULT_RIM_M,
    properties as ring_properties,
    settings as ring_settings,
)
from .ui_text import Text, language
from .windows_safe import replace_file

SCHEMA_VERSION = 1
SYSTEM_FILE = "ring_system.json"
RINGS_DIR = "rings"

MIN_RINGS = 2
MAX_RINGS = 5

#: K7 role vocabulary adopted for system presets (stable per-ring IDs stay
#: authoritative; physical calculations use :func:`rings_by_radius`).
ROLES = ("primary", "inner", "middle", "outer")
PRESETS = ("coplanar", "crossed", "roles")
STAR_TYPES = ("g", "k", "m", "fusion", "diffuse")
DETAILS = ("sketch", "quick", "full")

PLANE_TILT_LIMITS = (0.0, 90.0)
PLANE_NODE_LIMITS = (-180.0, 180.0)
PRECESSION_K_LIMITS = (0, 997)
DEFAULT_SYZYGY_DAYS = 360

_RING_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_LIGHT_SOURCES = ("central", "orbital", "distributed")


def _ring_template(ring_id: str, name: str, role: str, *,
                   circumference_km: float, width_km: float,
                   tilt_deg: float = 0.0, node_deg: float = 0.0,
                   precession_k: int = 0,
                   irradiance_wm2: float = DEFAULT_LAMP_WM2,
                   landform: str = "continental",
                   land_fraction: float = 0.35,
                   rim_height_m: float = DEFAULT_RIM_M,
                   extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    ring_cfg: dict[str, Any] = {
        "flat_width_km": float(circumference_km),
        "flat_height_km": float(width_km),
        "ring_rim_height_m": float(rim_height_m),
        "ring_light_source": "central",
        "stellar_irradiance_wm2": float(irradiance_wm2),
        "ring_landform": landform,
        "target_land_fraction": float(land_fraction),
    }
    if extra:
        ring_cfg.update(extra)
    return {
        "id": ring_id,
        "name": name,
        "role": role,
        "plane": {
            "tilt_deg": float(tilt_deg),
            "node_deg": float(node_deg),
            "precession_k": int(precession_k),
        },
        "settings": ring_cfg,
    }


#: Built-in system presets: coplanar nested, crossed gimbal (Helios-like),
#: and K7 role-based.
_PRESET_RINGS: dict[str, tuple[dict[str, Any], ...]] = {
    "coplanar": (
        _ring_template("ring-1", "Inner Band", "inner",
                       circumference_km=12000, width_km=1500,
                       irradiance_wm2=980, landform="spine", land_fraction=0.42),
        _ring_template("ring-2", "Primary Ring", "primary",
                       circumference_km=22000, width_km=2400,
                       irradiance_wm2=825, landform="continental", land_fraction=0.35),
        _ring_template("ring-3", "Outer Halo", "outer",
                       circumference_km=36000, width_km=3000,
                       irradiance_wm2=740, landform="archipelago", land_fraction=0.24),
    ),
    "crossed": (
        _ring_template("ring-1", "First Band", "inner",
                       circumference_km=16000, width_km=1000,
                       tilt_deg=54, node_deg=0, precession_k=31,
                       irradiance_wm2=960, landform="braided", land_fraction=0.48),
        _ring_template("ring-2", "Second Band", "middle",
                       circumference_km=21000, width_km=1000,
                       tilt_deg=40, node_deg=72, precession_k=23,
                       irradiance_wm2=890, landform="strait", land_fraction=0.40),
        _ring_template("ring-3", "Third Band", "primary",
                       circumference_km=26500, width_km=1000,
                       tilt_deg=26, node_deg=144, precession_k=17,
                       irradiance_wm2=825, landform="continental", land_fraction=0.35),
        _ring_template("ring-4", "Fourth Band", "middle",
                       circumference_km=32075, width_km=1000,
                       tilt_deg=14, node_deg=-144, precession_k=11,
                       irradiance_wm2=780, landform="archipelago", land_fraction=0.28),
        _ring_template("ring-5", "Fifth Band", "outer",
                       circumference_km=38000, width_km=1000,
                       tilt_deg=0, node_deg=0, precession_k=0,
                       irradiance_wm2=730, landform="spine", land_fraction=0.30),
    ),
    "roles": (
        _ring_template("ring-1", "Inner Ring", "inner",
                       circumference_km=10000, width_km=1400,
                       tilt_deg=8, node_deg=0,
                       irradiance_wm2=980, landform="spine", land_fraction=0.45),
        _ring_template("ring-2", "Primary Ring", "primary",
                       circumference_km=18000, width_km=2200,
                       tilt_deg=0, node_deg=0,
                       irradiance_wm2=825, landform="continental", land_fraction=0.35),
        _ring_template("ring-3", "Middle Ring", "middle",
                       circumference_km=27000, width_km=2600,
                       tilt_deg=12, node_deg=90,
                       irradiance_wm2=775, landform="braided", land_fraction=0.32),
        _ring_template("ring-4", "Outer Ring", "outer",
                       circumference_km=38000, width_km=3000,
                       tilt_deg=18, node_deg=-90,
                       irradiance_wm2=725, landform="archipelago", land_fraction=0.22),
    ),
}


def preset_spec(preset: str, count: int | None = None) -> dict[str, Any]:
    """Return a validated starting ring-system specification for ``preset``."""
    if preset not in _PRESET_RINGS:
        raise ValueError(Text("Unknown ring system preset."))
    base = [copy.deepcopy(row) for row in _PRESET_RINGS[preset]]
    if count is not None:
        if type(count) is not int or not MIN_RINGS <= count <= MAX_RINGS:
            raise ValueError(Text("A ring system must have between 2 and 5 rings."))
        while len(base) < count:
            idx = len(base) + 1
            prev = base[-1]
            prev_len = float(prev["settings"]["flat_width_km"])
            next_len = min(40000.0, round(prev_len * 1.25))
            if next_len <= prev_len:
                next_len = 40000.0
            next_w = min(float(prev["settings"]["flat_height_km"]), next_len / 2.0)
            base.append(_ring_template(
                f"ring-{idx}",
                f"Outer Ring {idx}",
                "outer",
                circumference_km=next_len,
                width_km=next_w,
                tilt_deg=0.0 if preset == "coplanar" else min(60.0, idx * 10.0),
                node_deg=0.0 if preset == "coplanar" else ((idx * 60.0 + 180.0) % 360.0 - 180.0),
                irradiance_wm2=max(700.0, float(prev["settings"]["stellar_irradiance_wm2"]) - 40.0),
                landform="archipelago",
                land_fraction=0.28,
            ))
        base = base[:count]
        # Ensure one ring holds the primary role when trimmed to 2 rings.
        if not any(row["role"] == "primary" for row in base):
            base[0]["role"] = "primary"
    return {
        "preset": preset,
        "star": {
            "light_source": "central",
            "stellar_irradiance_wm2": float(DEFAULT_LAMP_WM2),
            "star_type": "g",
        },
        "clock": {
            "syzygy_days": DEFAULT_SYZYGY_DAYS,
            "precession_enabled": preset == "crossed",
            "eclipses_enabled": True,
        },
        "shared_story": False,
        "rings": base,
    }


def preset_definitions() -> dict[str, dict[str, Any]]:
    """All built-in system presets, ready for JSON serialisation."""
    return {key: preset_spec(key) for key in PRESETS}


# ---------------------------------------------------------------------------
# Validation and normalisation
# ---------------------------------------------------------------------------

def _clean_text(value: Any, *, max_len: int = 120, fallback: str = "") -> str:
    if value is None:
        return fallback
    if not isinstance(value, str):
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    cleaned = " ".join(value.split())[:max_len]
    return cleaned or fallback


def _clean_number(value: Any, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    number = float(value)
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    return number


def _clean_seed(value: Any, default: int) -> int:
    if value is None or value == "":
        return int(default)
    if isinstance(value, bool):
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(Text("A ring system setting is outside its allowed range.")) from None
    return max(0, min(parsed, 2 ** 31 - 1))


def _clean_ring_id(raw_id: Any, index: int) -> str:
    if raw_id is None or raw_id == "":
        return f"ring-{index + 1}"
    if not isinstance(raw_id, str):
        raise ValueError(Text("A ring identifier is not valid."))
    cleaned = raw_id.strip().lower()
    if not _RING_ID_RE.fullmatch(cleaned):
        raise ValueError(Text("A ring identifier is not valid."))
    return cleaned


def _ring_geometry(norm_settings: Mapping[str, Any]) -> tuple[float, float, float, dict[str, Any]]:
    """Canonical radius, width, mapped length and spin summary for one ring."""
    from .config import PlanetConfig
    cfg = dataclasses.replace(
        PlanetConfig(),
        **{key: norm_settings[key] for key in norm_settings if hasattr(PlanetConfig, key)},
    )
    props = ring_properties(cfg)
    radius_km = float(props["radius_km"])
    width_km = float(props["width_km"])
    mapped_length_km = float(props["circumference_km"])
    overridden = bool(
        norm_settings.get("ring_radius_km", 0)
        or norm_settings.get("ring_spin_hours", 0)
        or norm_settings.get("ring_physics_note", "")
    )
    spin = {
        "hours": float(props["rotation_hours"]),
        "gravity_ms2": float(props["gravity_ms2"]),
        "spin_gravity_ms2": float(props["spin_gravity_ms2"]),
        "speed_kms": float(props["speed_kms"]),
        "rpm": float(props["rpm"]),
        "direction": str(props["rotation_direction"]),
        "override": overridden,
    }
    return radius_km, width_km, mapped_length_km, spin


def validate_system(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalise a ring system specification (2–5 named rings).

    Every ring's terrain/climate/habitat settings are validated through
    :func:`world.ringworld.settings`, ensuring parity with single-ring builds.
    """
    if not isinstance(raw, Mapping):
        raise ValueError(Text("A ring system request must be an object."))

    raw_rings = raw.get("rings")
    paired = raw.get("system_mode") == "planet_ring"
    if paired and (not isinstance(raw_rings, list) or len(raw_rings) != 1):
        raise ValueError(Text("Choose one habitat ring for the planet."))
    if not paired and (not isinstance(raw_rings, list) or not MIN_RINGS <= len(raw_rings) <= MAX_RINGS):
        raise ValueError(Text("A ring system must have between 2 and 5 rings."))

    default_seed = int(time.time()) % 100000
    system_seed = _clean_seed(raw.get("seed"), default_seed)
    system_name = _clean_text(raw.get("name"), max_len=120, fallback=f"Ring system {system_seed}")

    detail = str(raw.get("detail") or "sketch").strip().lower()
    if detail not in DETAILS:
        detail = "sketch"

    planet = None

    preset = str(raw.get("preset") or "custom").strip().lower()
    if preset not in (*PRESETS, "custom"):
        raise ValueError(Text("Unknown ring system preset."))

    raw_star = raw.get("star") if isinstance(raw.get("star"), Mapping) else {}
    light_source = str(raw_star.get("light_source") or raw.get("ring_light_source") or "central")
    if paired:
        light_source = "orbital"
    if light_source not in _LIGHT_SOURCES:
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    if paired:
        from .ringworld import EARTH_WM2
        default_flux = EARTH_WM2
    else:
        default_flux = DEFAULT_ORBIT_WM2 if light_source == "orbital" else DEFAULT_LAMP_WM2
    star_flux = _clean_number(
        raw_star.get("stellar_irradiance_wm2", default_flux),
        *LIMITS["stellar_irradiance_wm2"],
    )
    star_type = str(raw_star.get("star_type") or "g").strip().lower()
    if star_type not in STAR_TYPES:
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    star = {
        "light_source": light_source,
        "stellar_irradiance_wm2": star_flux,
        "star_type": star_type,
    }
    if paired:
        from .planet_ring import planet_record
        planet = planet_record(raw.get("planet"), raw.get("habitat_mode"), system_seed, detail,
                               star_flux=star_flux)

    raw_clock = raw.get("clock") if isinstance(raw.get("clock"), Mapping) else {}
    syzygy_days = _clean_number(raw_clock.get("syzygy_days", DEFAULT_SYZYGY_DAYS), 1.0, 100000.0)
    default_precession = preset == "crossed"
    precession_enabled = raw_clock.get("precession_enabled", default_precession)
    if not isinstance(precession_enabled, bool):
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    eclipses_enabled = raw_clock.get("eclipses_enabled", True)
    if not isinstance(eclipses_enabled, bool):
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    clock = {
        "syzygy_days": syzygy_days,
        "precession_enabled": precession_enabled,
        "eclipses_enabled": eclipses_enabled,
    }

    shared_story = raw.get("shared_story", False)
    if not isinstance(shared_story, bool):
        raise ValueError(Text("A ring system setting is outside its allowed range."))

    seen_ids: set[str] = set()
    rings: list[dict[str, Any]] = []
    for index, item in enumerate(raw_rings):
        if not isinstance(item, Mapping):
            raise ValueError(Text("Each ring in a ring system must be an object."))
        ring_id = _clean_ring_id(item.get("id"), index)
        if ring_id in seen_ids or (paired and ring_id == "planet"):
            raise ValueError(Text("Each ring in a ring system must have a unique identifier."))
        seen_ids.add(ring_id)

        role = str(item.get("role") or "").strip().lower()
        if role and role not in ROLES:
            raise ValueError(Text("A ring role must be primary, inner, middle or outer."))

        ring_name = _clean_text(item.get("name"), max_len=120, fallback=f"Ring {index + 1}")

        raw_plane = item.get("plane") if isinstance(item.get("plane"), Mapping) else {}
        tilt_val = raw_plane.get("tilt_deg", item.get("tilt_deg", item.get("plane_tilt_deg", 0.0)))
        node_val = raw_plane.get("node_deg", item.get("node_deg", item.get("plane_node_deg", 0.0)))
        prec_val = raw_plane.get("precession_k", item.get("precession_k", 0))
        tilt_deg = _clean_number(tilt_val, *PLANE_TILT_LIMITS)
        node_deg = _clean_number(node_val, *PLANE_NODE_LIMITS)
        if isinstance(prec_val, bool) or not isinstance(prec_val, int) or not PRECESSION_K_LIMITS[0] <= prec_val <= PRECESSION_K_LIMITS[1]:
            raise ValueError(Text("A ring system setting is outside its allowed range."))
        plane = {
            "tilt_deg": tilt_deg,
            "node_deg": node_deg,
            "precession_k": prec_val,
        }

        ring_detail = str(item.get("detail") or detail).strip().lower()
        if ring_detail not in DETAILS:
            ring_detail = detail

        ring_seed = _clean_seed(item.get("seed"), (system_seed + index * 101) % (2 ** 31))

        options = dict(item.get("settings") if isinstance(item.get("settings"), Mapping) else {})
        # All rings in one system share the star's light source.
        options["ring_light_source"] = light_source
        if "stellar_irradiance_wm2" not in options:
            options["stellar_irradiance_wm2"] = star_flux
        # Convenience top-level geometry overrides if passed directly on the ring entry.
        if "width_km" in item and "flat_height_km" not in options:
            options["flat_height_km"] = item["width_km"]
        if "mapped_length_km" in item and "flat_width_km" not in options:
            options["flat_width_km"] = item["mapped_length_km"]
        if "radius_km" in item and "ring_radius_km" not in options and "flat_width_km" not in options:
            rad = _clean_number(item["radius_km"], *LIMITS["ring_radius_km"])
            if rad <= 40000.0 / math.tau:
                options["flat_width_km"] = rad * math.tau
            else:
                options["flat_width_km"] = 40000.0
                options["ring_radius_km"] = rad
        if isinstance(item.get("spin"), Mapping):
            spin_in = item["spin"]
            if "gravity_ms2" in spin_in and "gravity" not in options:
                options["gravity"] = spin_in["gravity_ms2"]
            if "hours" in spin_in and spin_in.get("override") and "ring_spin_hours" not in options:
                options["ring_spin_hours"] = spin_in["hours"]
            if "direction" in spin_in and "rotation_direction" not in options:
                options["rotation_direction"] = spin_in["direction"]

        if paired:
            from .planet_ring import habitat_settings
            options = habitat_settings(planet, raw["habitat_mode"], item, options, star_flux=star_flux)
        norm_settings = ring_settings(options)
        radius_km, width_km, mapped_length_km, spin = _ring_geometry(norm_settings)

        rings.append({
            "id": ring_id,
            "name": ring_name,
            "role": role,
            "radius_km": round(radius_km, 3),
            "width_km": round(width_km, 3),
            "mapped_length_km": round(mapped_length_km, 3),
            "plane": plane,
            "spin": spin,
            "seed": ring_seed,
            "detail": ring_detail,
            "settings": norm_settings,
            "sheet_dir": f"{RINGS_DIR}/{ring_id}",
        })

    primary_id = str(raw.get("primary_ring_id") or "").strip().lower()
    if primary_id:
        if primary_id not in seen_ids:
            raise ValueError(Text("The primary ring must belong to this ring system."))
    else:
        primary_id = next((r["id"] for r in rings if r["role"] == "primary"), rings[0]["id"])

    active_id = str(raw.get("active_ring_id") or "").strip().lower()
    if active_id:
        if active_id not in seen_ids and not (paired and active_id == "planet"):
            raise ValueError(Text("The active ring must belong to this ring system."))
    else:
        active_id = primary_id

    result = {
        **({"system_mode": "planet_ring", "habitat_mode": raw["habitat_mode"], "planet": planet, "language": language(raw.get("lang", "en"))} if paired else {}),
        "schema_version": SCHEMA_VERSION,
        "name": system_name,
        "seed": system_seed,
        "detail": detail,
        "preset": preset,
        "star": star,
        "clock": clock,
        "shared_story": shared_story,
        "primary_ring_id": primary_id,
        "active_ring_id": active_id,
        "rings": rings,
    }
    if paired:
        from .planet_ring import tether_specs
        tethers = tether_specs(result)
        if tethers:
            result["tethers"] = tethers
    return result


def system_members(system):
    """Map/search/export members; only physical rings participate in ring geometry."""
    rings = system.get("rings") or []
    return [system["planet"], *rings] if system.get("system_mode") == "planet_ring" else rings


def rings_by_radius(system: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Rings ordered from innermost to outermost physical radius.

    Physical calculations (Phase 2 eclipse cones, radiative ordering) use
    radius order while keeping each ring's stable ``id``.
    """
    return sorted(list(system.get("rings") or ()), key=lambda row: (float(row.get("radius_km") or 0.0), str(row.get("id") or "")))


# ---------------------------------------------------------------------------
# Phase 2 living-system physics: gimbal geometry, eclipses, syzygy & seams
# ---------------------------------------------------------------------------

#: Peak shadow dimming inside an inclined inner ring's umbra (allows faint
#: ringshine/corona light rather than zero flux).
ECLIPSE_UMBRA_DEPTH = 0.78
#: Peak shadow dimming along a coplanar outer ring's equatorial belt, bounded
#: by the central star's finite angular diameter so nested coplanar rings keep
#: a cool shadow belt without freezing solid.
COPLANAR_PEAK_DEPTH = 0.28
#: Minimum angular penumbra half-width (degrees) from the finite star disc.
PENUMBRA_MIN_DEG = 1.5
#: Maximum combined attenuation from multiple overlapping inner rings.
MAX_ECLIPSE_DEPTH = 0.90


def _smoothstep(edge0: float, edge1: float, x: Any) -> Any:
    diff = float(edge1) - float(edge0)
    if abs(diff) < 1e-12:
        return np.where(np.asarray(x) >= edge1, 1.0, 0.0) if np.ndim(x) else (1.0 if x >= edge1 else 0.0)
    t = np.clip((np.asarray(x, dtype=np.float64) - edge0) / diff, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def plane_basis(tilt_deg: float, node_deg: float, precession_k: int = 0, *,
                day: float = 0.0, syzygy_days: float = DEFAULT_SYZYGY_DAYS,
                precession_enabled: bool = False) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Orthonormal basis ``(u, v, n)`` of a ring's plane at ``day``.

    ``u`` points along the instantaneous ascending node, ``v`` lies 90° past
    ``u`` inside the ring plane, and ``n = u × v`` is the ring's spin axis.
    When ``precession_enabled`` is True and ``precession_k`` is non-zero, the
    ascending node advances by ``precession_k`` full revolutions every
    ``syzygy_days`` days, so all rings realign simultaneously at syzygy.
    """
    tilt = math.radians(float(tilt_deg))
    omega = math.radians(float(node_deg))
    if precession_enabled and precession_k and syzygy_days > 0.0:
        omega += math.tau * int(precession_k) * (float(day) / float(syzygy_days))
    ci, si = math.cos(tilt), math.sin(tilt)
    co, so = math.cos(omega), math.sin(omega)
    u = np.array([co, so, 0.0], dtype=np.float64)
    v = np.array([-so * ci, co * ci, si], dtype=np.float64)
    n = np.array([so * si, -co * si, ci], dtype=np.float64)
    return u, v, n


def mutual_tilt_deg(n_a: np.ndarray, n_b: np.ndarray) -> float:
    """Acute angle (degrees, 0..90) between two ring planes."""
    cos_a = min(1.0, abs(float(np.dot(n_a, n_b))))
    return math.degrees(math.acos(cos_a))


def system_for_ring_dir(sheet_dir: str | None) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    """Resolve ``(system_root, system, ring_entry)`` when ``sheet_dir`` is a
    ring sheet inside a ring system, or None for any single-ring world / globe."""
    if not sheet_dir:
        return None
    norm = os.path.normpath(os.path.abspath(sheet_dir))
    parent = os.path.dirname(norm)
    if os.path.basename(parent) != RINGS_DIR:
        return None
    root = os.path.dirname(parent)
    system = load_system(root)
    if system is None:
        return None
    rid = os.path.basename(norm)
    for row in system_members(system):
        if str(row.get("id") or "") == rid:
            return root, system, row
    return None


def shared_story_context(system: Mapping[str, Any]) -> dict[str, Any]:
    """Shared history / cross-ring peoples configuration (owner decision [2])."""
    enabled = bool(system.get("shared_story", False))
    rings = list(system.get("rings") or ())
    clock = system.get("clock") if isinstance(system.get("clock"), Mapping) else {}
    return {
        "enabled": enabled,
        "mode": "shared" if enabled else "independent",
        "system_name": str(system.get("name") or ""),
        "seed": int(system.get("seed") or 0),
        "ring_count": len(rings),
        "syzygy_days": float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS),
        "rings": [
            {
                "id": str(row.get("id") or ""),
                "name": str(row.get("name") or row.get("id") or ""),
                "role": str(row.get("role") or ""),
                "radius_km": float(row.get("radius_km") or 0.0),
            }
            for row in rings
        ],
    }


def eclipse_context(system: Mapping[str, Any], ring_id: str) -> dict[str, Any] | None:
    """Sibling-ring shadow geometry entering ``ringworld.sunlight`` and the almanac.

    Every ring strictly inside ``ring_id`` (smaller physical radius) casts a
    moving eclipse band onto ``ring_id`` according to the gimbal planes and
    system clock. Returns None when eclipses are disabled, when the star model
    is distributed floor lighting, or when ``ring_id`` is the innermost ring.
    """
    clock = system.get("clock") if isinstance(system.get("clock"), Mapping) else {}
    if not bool(clock.get("eclipses_enabled", True)):
        return None
    if system.get("system_mode") == "planet_ring":
        return None
    star = system.get("star") if isinstance(system.get("star"), Mapping) else {}
    light_source = str(star.get("light_source") or "central")
    if light_source == "distributed":
        return None
    try:
        target = resolve_ring(system, ring_id)
    except KeyError:
        return None
    target_r = float(target.get("radius_km") or 0.0)
    target_w = float(target.get("width_km") or 0.0)
    if target_r <= 0.0 or target_w <= 0.0:
        return None
    syzygy_days = float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
    precession_enabled = bool(clock.get("precession_enabled", False))
    target_plane = dict(target.get("plane") or {})
    t_tilt = float(target_plane.get("tilt_deg", 0.0))
    t_node = float(target_plane.get("node_deg", 0.0))
    t_k = int(target_plane.get("precession_k", 0))
    _, _, n_target_0 = plane_basis(t_tilt, t_node, t_k, day=0.0,
                                   syzygy_days=syzygy_days, precession_enabled=precession_enabled)

    casters: list[dict[str, Any]] = []
    for row in rings_by_radius(system):
        if row.get("id") == target.get("id"):
            continue
        r_j = float(row.get("radius_km") or 0.0)
        w_j = float(row.get("width_km") or 0.0)
        if r_j <= 0.0 or w_j <= 0.0 or r_j >= target_r - 1e-3:
            continue
        c_plane = dict(row.get("plane") or {})
        c_tilt = float(c_plane.get("tilt_deg", 0.0))
        c_node = float(c_plane.get("node_deg", 0.0))
        c_k = int(c_plane.get("precession_k", 0))
        _, _, n_caster_0 = plane_basis(c_tilt, c_node, c_k, day=0.0,
                                       syzygy_days=syzygy_days, precession_enabled=precession_enabled)
        rel_k = abs(c_k - t_k) if precession_enabled else 0
        syz_tilt = mutual_tilt_deg(n_target_0, n_caster_0)
        max_tilt = min(90.0, t_tilt + c_tilt) if rel_k > 0 else syz_tilt
        casters.append({
            "id": str(row["id"]),
            "name": str(row.get("name") or row["id"]),
            "radius_km": r_j,
            "width_km": w_j,
            "plane": {
                "tilt_deg": c_tilt,
                "node_deg": c_node,
                "precession_k": c_k,
            },
            "relative_k": rel_k,
            "cycle_days": round(syzygy_days / rel_k, 3) if rel_k > 0 else round(syzygy_days, 3),
            "mutual_tilt_syzygy_deg": round(syz_tilt, 2),
            "mutual_tilt_max_deg": round(max_tilt, 2),
        })
    if not casters:
        return None
    return {
        "enabled": True,
        "ring_id": str(target["id"]),
        "ring_name": str(target.get("name") or target["id"]),
        "radius_km": target_r,
        "width_km": target_w,
        "mapped_length_km": float(target.get("mapped_length_km") or (math.tau * target_r)),
        "plane": {"tilt_deg": t_tilt, "node_deg": t_node, "precession_k": t_k},
        "light_source": light_source,
        "syzygy_days": syzygy_days,
        "precession_enabled": precession_enabled,
        "casters": casters,
    }


def _single_caster_attenuation(x_km: np.ndarray, y_km: np.ndarray, mapped_length_km: float,
                               ctx: Mapping[str, Any], caster: Mapping[str, Any],
                               day: float) -> np.ndarray:
    """Instantaneous shadow fraction (0..1) cast by one inner ring onto ``(x_km, y_km)``."""
    syz = float(ctx.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
    prec = bool(ctx.get("precession_enabled", False))
    r_i = float(ctx["radius_km"])
    h_i = 0.5 * float(ctx["width_km"])
    t_plane = ctx["plane"]
    u_i, v_i, n_i = plane_basis(t_plane["tilt_deg"], t_plane["node_deg"], t_plane["precession_k"],
                                day=day, syzygy_days=syz, precession_enabled=prec)

    r_j = float(caster["radius_km"])
    h_j = 0.5 * float(caster["width_km"])
    c_plane = caster["plane"]
    _, _, n_j = plane_basis(c_plane["tilt_deg"], c_plane["node_deg"], c_plane["precession_k"],
                            day=day, syzygy_days=syz, precession_enabled=prec)

    phi = math.tau * (x_km / max(float(mapped_length_km), 1e-6))
    cphi = np.cos(phi)
    sphi = np.sin(phi)
    # 3D floor coordinates on the target cylinder.
    px = r_i * (cphi * u_i[0] + sphi * v_i[0]) + y_km * n_i[0]
    py = r_i * (cphi * u_i[1] + sphi * v_i[1]) + y_km * n_i[1]
    pz = r_i * (cphi * u_i[2] + sphi * v_i[2]) + y_km * n_i[2]

    if ctx.get("light_source") == "orbital":
        # Parallel rays from the orbiting distant star (45 deg above system plane).
        star_angle = math.tau * (float(day) / max(syz, 1.0))
        c45 = math.cos(math.pi / 4.0)
        s45 = math.sin(math.pi / 4.0)
        sx, sy, sz = c45 * math.cos(star_angle), c45 * math.sin(star_angle), s45
        # Project P and star direction S perpendicular to caster axis n_j.
        p_par = px * n_j[0] + py * n_j[1] + pz * n_j[2]
        s_par = sx * n_j[0] + sy * n_j[1] + sz * n_j[2]
        rx, ry, rz = px - p_par * n_j[0], py - p_par * n_j[1], pz - p_par * n_j[2]
        dx, dy, dz = sx - s_par * n_j[0], sy - s_par * n_j[1], sz - s_par * n_j[2]
        a = dx * dx + dy * dy + dz * dz
        if a < 1e-12:
            return np.zeros_like(px, dtype=np.float64)
        b = 2.0 * (rx * dx + ry * dy + rz * dz)
        c = (rx * rx + ry * ry + rz * rz) - r_j * r_j
        disc = b * b - 4.0 * a * c
        hit = disc >= 0.0
        sqrt_disc = np.sqrt(np.maximum(disc, 0.0))
        s1 = (-b - sqrt_disc) / (2.0 * a)
        s2 = (-b + sqrt_disc) / (2.0 * a)
        # Keep the nearest positive ray intersection toward the star.
        s_hit = np.where(s1 > 0.0, s1, np.where(s2 > 0.0, s2, -1.0))
        hit &= s_hit > 0.0
        z_j = np.where(hit, p_par + s_hit * s_par, 1e12)
        delta_j = max(0.15 * h_j, r_j * math.tan(math.radians(PENUMBRA_MIN_DEG)))
        geom = np.where(hit, _smoothstep(h_j + delta_j, h_j - delta_j, np.abs(z_j)), 0.0)
        # Orbital rays only strike the sunlit half facing the star; average
        # effect over the ring's spin scales by geometric overlap.
        return np.clip(0.55 * ECLIPSE_UMBRA_DEPTH * geom, 0.0, ECLIPSE_UMBRA_DEPTH)

    # Central star at origin: ray from origin to floor point P crosses inner
    # cylinder R_j at axial height z_j = R_j * (d . n_j) / sqrt(1 - (d . n_j)^2).
    dist = np.sqrt(np.maximum(px * px + py * py + pz * pz, 1e-12))
    d_par = (px * n_j[0] + py * n_j[1] + pz * n_j[2]) / dist
    d_perp = np.sqrt(np.maximum(1.0 - d_par * d_par, 1e-12))
    z_j = r_j * (d_par / d_perp)
    delta_j = max(0.15 * h_j, r_j * math.tan(math.radians(PENUMBRA_MIN_DEG)))
    geom = _smoothstep(h_j + delta_j, h_j - delta_j, np.abs(z_j))

    alpha = math.acos(min(1.0, abs(float(np.dot(n_i, n_j)))))
    theta_j = math.atan2(h_j, r_j)
    coplanar_weight = float(1.0 - _smoothstep(0.0, max(theta_j, math.radians(1.0)), alpha))
    if coplanar_weight > 1e-6:
        mid_sigma = max(0.32 * h_i, 1.0)
        core = np.exp(-0.5 * (y_km / mid_sigma) ** 2)
        coplanar_atten = COPLANAR_PEAK_DEPTH * geom * (0.35 + 0.65 * core)
        inclined_atten = ECLIPSE_UMBRA_DEPTH * geom
        return (1.0 - coplanar_weight) * inclined_atten + coplanar_weight * coplanar_atten
    return ECLIPSE_UMBRA_DEPTH * geom


def eclipse_attenuation_at_day(x_km: Any, y_km: Any, mapped_length_km: float,
                               ctx: Mapping[str, Any] | None, day: float) -> np.ndarray:
    """Combined instantaneous eclipse fraction (0..MAX_ECLIPSE_DEPTH) at ``day``."""
    x_arr, y_arr = np.broadcast_arrays(np.asarray(x_km, dtype=np.float64),
                                       np.asarray(y_km, dtype=np.float64))
    if not ctx or not ctx.get("casters"):
        return np.zeros(x_arr.shape, dtype=np.float64)
    transmission = np.ones(x_arr.shape, dtype=np.float64)
    for caster in ctx["casters"]:
        atten = _single_caster_attenuation(x_arr, y_arr, mapped_length_km, ctx, caster, day)
        transmission *= (1.0 - np.clip(atten, 0.0, ECLIPSE_UMBRA_DEPTH))
    return np.clip(1.0 - transmission, 0.0, MAX_ECLIPSE_DEPTH)


def eclipse_monthly_transmission(grid: Any, ctx: Mapping[str, Any] | None, *,
                                 months: int = 12, year_days: float = 365.25) -> np.ndarray:
    """Monthly sunlight transmission factor ``(months, h, w)`` in ``(0, 1]``."""
    shape = (months, grid.h, grid.w)
    if not ctx or not ctx.get("casters"):
        return np.ones(shape, dtype=np.float64)
    out = np.ones(shape, dtype=np.float64)
    prec = bool(ctx.get("precession_enabled", False))
    orbital = ctx.get("light_source") == "orbital"
    month_days = float(year_days) / float(months)
    if not prec and not orbital:
        # Stationary tilted crossing bands or steady coplanar equatorial band.
        atten = eclipse_attenuation_at_day(grid.x2d_km, grid.y2d_km, grid.width_km, ctx, 0.0)
        out[:] = 1.0 - atten
        return out
    max_rel_k = max((int(c.get("relative_k") or 0) for c in ctx["casters"]), default=0)
    # Sample each month finely enough to integrate precessing bands cleanly.
    subsamples = 8 if max_rel_k <= 12 else 12
    for month in range(months):
        acc = np.zeros((grid.h, grid.w), dtype=np.float64)
        for s in range(subsamples):
            day = (month + (s + 0.5) / subsamples) * month_days
            acc += 1.0 - eclipse_attenuation_at_day(grid.x2d_km, grid.y2d_km, grid.width_km, ctx, day)
        out[month] = acc / subsamples
    return out


def syzygy_dates(year_days: float, syzygy_days: float) -> list[dict[str, Any]]:
    """Syzygy realignment dates (1-based days) falling within one year."""
    year = max(1.0, float(year_days))
    period = max(1.0, float(syzygy_days))
    events: list[dict[str, Any]] = []
    cycle = 0
    while cycle * period < year - 1e-6:
        day = cycle * period + 1.0
        events.append({
            "day": round(day, 2),
            "cycle": cycle,
            "period_days": round(period, 2),
            "label": Text("System syzygy · all rings realign"),
        })
        cycle += 1
    return events


def place_eclipse_events(x_km: float, y_km: float, mapped_length_km: float,
                         ctx: Mapping[str, Any] | None, year_days: float = 365.25) -> dict[str, Any]:
    """Sample a place's year for sibling-ring eclipse band passages."""
    if not ctx or not ctx.get("casters"):
        return {"events": [], "casters": [], "max_loss_percent": 0.0, "annual_loss_percent": 0.0}
    year = max(1.0, float(year_days))
    steps = max(180, min(720, int(round(year))))
    days = np.linspace(0.0, year, steps, endpoint=False)
    x_pt = np.array([float(x_km)], dtype=np.float64)
    y_pt = np.array([float(y_km)], dtype=np.float64)
    total_trans = np.ones(steps, dtype=np.float64)
    caster_summaries: list[dict[str, Any]] = []
    raw_events: list[dict[str, Any]] = []

    for caster in ctx["casters"]:
        series = np.array([
            float(_single_caster_attenuation(x_pt, y_pt, mapped_length_km, ctx, caster, float(d))[0])
            for d in days
        ], dtype=np.float64)
        total_trans *= (1.0 - np.clip(series, 0.0, ECLIPSE_UMBRA_DEPTH))
        peak = float(series.max()) if series.size else 0.0
        mean = float(series.mean()) if series.size else 0.0
        persistent = bool(series.min() >= 0.04) if series.size else False
        caster_summaries.append({
            "id": caster["id"],
            "name": caster["name"],
            "max_loss_percent": round(peak * 100.0, 1),
            "mean_loss_percent": round(mean * 100.0, 1),
            "cycle_days": caster["cycle_days"],
            "persistent": persistent,
        })
        if peak < 0.04:
            continue
        if persistent:
            raw_events.append({
                "day": 1.0,
                "kind": "ring_eclipse_band",
                "caster_id": caster["id"],
                "caster_name": caster["name"],
                "loss_percent": round(peak * 100.0, 1),
                "persistent": True,
                "label": Text("Steady eclipse band from {ring} ({loss}% dimmed)",
                              ring=caster["name"], loss=round(peak * 100.0)),
            })
            continue
        # Local peak passages of this moving eclipse band across (x_km, y_km).
        peaks_for_caster: list[tuple[float, float]] = []
        for idx in range(steps):
            val = series[idx]
            if val < 0.05:
                continue
            prev_v = series[(idx - 1) % steps]
            next_v = series[(idx + 1) % steps]
            if val >= prev_v and val > next_v:
                peaks_for_caster.append((float(days[idx]) + 1.0, float(val)))
        if not peaks_for_caster and peak >= 0.05:
            best_idx = int(np.argmax(series))
            peaks_for_caster.append((float(days[best_idx]) + 1.0, peak))
        # Keep up to 8 evenly spaced / strongest passages per caster so fast
        # prime precession ladders stay legible in the almanac.
        if len(peaks_for_caster) > 8:
            stride = len(peaks_for_caster) / 8.0
            peaks_for_caster = [peaks_for_caster[int(i * stride)] for i in range(8)]
        for day_val, loss in peaks_for_caster:
            raw_events.append({
                "day": round(day_val, 1),
                "kind": "ring_eclipse",
                "caster_id": caster["id"],
                "caster_name": caster["name"],
                "loss_percent": round(loss * 100.0, 1),
                "label": Text("Eclipse band from {ring} ({loss}% dimmed)",
                              ring=caster["name"], loss=round(loss * 100.0)),
            })

    total_loss = np.clip(1.0 - total_trans, 0.0, MAX_ECLIPSE_DEPTH)
    raw_events.sort(key=lambda row: (row["day"], -row["loss_percent"]))
    return {
        "events": raw_events[:18],
        "casters": caster_summaries,
        "max_loss_percent": round(float(total_loss.max()) * 100.0, 1),
        "annual_loss_percent": round(float(total_loss.mean()) * 100.0, 1),
    }


#: Maximum effective axial seasonal excursion (degrees) for a 90°-tilted ring
#: plane. Scales as ``MAX_ORBITAL_SEASON_SWING_DEG * sin(tilt)`` so a 0°
#: coplanar ring has no orbital seasons, a 24° ring gets ~10° temperate swing,
#: and a 54° Helios ring gets ~19° pronounced seasons without collapsing into
#: a snowball.
MAX_ORBITAL_SEASON_SWING_DEG = 24.0


def orbital_season_context(system: Mapping[str, Any], ring_id: str) -> dict[str, Any] | None:
    """Orbital seasons from a ring's plane tilt through ``ringworld.sunlight``.

    Returns None for coplanar rings (``tilt_deg == 0``) or distributed floor
    lighting. For any tilted ring under a central or orbital star, the ring's
    inclination produces a yearly north-south seasonal swing shifted by its
    ascending node longitude.
    """
    if system.get("system_mode") == "planet_ring":
        return None
    star = system.get("star") if isinstance(system.get("star"), Mapping) else {}
    light_source = str(star.get("light_source") or "central")
    if light_source == "distributed":
        return None
    try:
        target = resolve_ring(system, ring_id)
    except KeyError:
        return None
    plane = dict(target.get("plane") or {})
    tilt_deg = float(plane.get("tilt_deg", 0.0))
    if tilt_deg <= 1e-6:
        return None
    node_deg = float(plane.get("node_deg", 0.0))
    swing_deg = MAX_ORBITAL_SEASON_SWING_DEG * math.sin(math.radians(tilt_deg))
    return {
        "enabled": True,
        "ring_id": str(target["id"]),
        "ring_name": str(target.get("name") or target["id"]),
        "light_source": light_source,
        "tilt_deg": round(tilt_deg, 3),
        "node_deg": round(node_deg, 3),
        "seasonal_swing_deg": round(swing_deg, 3),
        "radius_km": float(target.get("radius_km") or 0.0),
        "width_km": float(target.get("width_km") or 0.0),
    }


def orbital_season_declination_deg(ctx: Mapping[str, Any] | None, phase_rad: float) -> float:
    """Seasonal solar declination (degrees off the ring plane) at year phase ``phase_rad``."""
    if not ctx:
        return 0.0
    swing = float(ctx.get("seasonal_swing_deg") or 0.0)
    if swing <= 0.0:
        return 0.0
    node_rad = math.radians(float(ctx.get("node_deg") or 0.0))
    return swing * math.sin(float(phase_rad) - node_rad)


def orbital_season_marks(ctx: Mapping[str, Any] | None, year_days: float) -> list[dict[str, Any]]:
    """The four orbital seasonal turning points of a tilted ring (0-based days)."""
    if not ctx or float(ctx.get("seasonal_swing_deg") or 0.0) <= 0.0:
        return []
    year = max(1.0, float(year_days))
    node_share = (float(ctx.get("node_deg") or 0.0) / 360.0) % 1.0
    marks = (
        ("ring_north_spring", 0.0, Text("North rim spring equinox")),
        ("ring_north_midsummer", 0.25, Text("North rim midsummer")),
        ("ring_north_autumn", 0.5, Text("North rim autumn equinox")),
        ("ring_north_midwinter", 0.75, Text("North rim midwinter")),
    )
    out = [
        {"id": key, "label": label, "day_of_year": ((node_share + share) % 1.0) * year}
        for key, share, label in marks
    ]
    out.sort(key=lambda row: row["day_of_year"])
    return out


def lighting_context_for_ring_dir(sheet_dir: str | None) -> dict[str, Any] | None:
    """System lighting contexts (eclipses + orbital seasons) for a ring sheet,
    or None for single-ring worlds, planets, or rings with neither active."""
    found = system_for_ring_dir(sheet_dir)
    if found is None:
        return None
    _root, system, ring = found
    if system.get("system_mode") == "planet_ring":
        return {"planet_ring": system}
    rid = str(ring["id"])
    ecl = eclipse_context(system, rid)
    seas = orbital_season_context(system, rid)
    if ecl is None and seas is None:
        return None
    clock = system.get("clock") if isinstance(system.get("clock"), Mapping) else {}
    return {
        "system_name": str(system.get("name") or ""),
        "ring_id": rid,
        "ring_name": str(ring.get("name") or rid),
        "syzygy_days": float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS),
        "precession_enabled": bool(clock.get("precession_enabled", False)),
        "eclipse": ecl,
        "orbital_season": seas,
    }


def cross_ring_records(world_dir: str) -> Iterator[tuple[dict[str, Any], str]]:
    """Phase 2 seam: iterate ``(ring_entry, sheet_dir)`` across every built ring."""
    system = load_system(world_dir)
    if not system:
        return
    for entry in system_members(system):
        folder = ring_dir(world_dir, entry["id"])
        if os.path.isdir(folder):
            yield entry, folder


# ---------------------------------------------------------------------------
# On-disk inspection and active-ring resolution
# ---------------------------------------------------------------------------

def is_ring_system(world_dir: str | None) -> bool:
    """Whether ``world_dir`` is a multi-ring system folder."""
    return bool(world_dir) and os.path.isfile(os.path.join(world_dir, SYSTEM_FILE))


def load_system(world_dir: str) -> dict[str, Any] | None:
    """Read ``ring_system.json``, or None if ``world_dir`` is not a system."""
    if not is_ring_system(world_dir):
        return None
    from .manifest import read_json
    data = read_json(os.path.join(world_dir, SYSTEM_FILE), None)
    return data if isinstance(data, dict) and isinstance(data.get("rings"), list) else None


def save_system(world_dir: str, system: Mapping[str, Any]) -> dict[str, Any]:
    """Atomically write ``ring_system.json``."""
    from .manifest import atomic_write_json
    payload = dict(system)
    atomic_write_json(os.path.join(world_dir, SYSTEM_FILE), payload)
    return payload


def resolve_ring(system: Mapping[str, Any], ring_id: str | None = None) -> dict[str, Any]:
    """Look up ``ring_id`` (or the active/primary ring when omitted)."""
    rings = system_members(system)
    if not rings:
        raise KeyError(Text("This ring system has no rings."))
    target = str(ring_id or "").strip().lower()
    if target:
        for row in rings:
            if row.get("id") == target:
                return row
        raise KeyError(Text("Ring not found in this ring system."))
    active = str(system.get("active_ring_id") or system.get("primary_ring_id") or "")
    for row in rings:
        if row.get("id") == active:
            return row
    return rings[0]


def ring_dir(world_dir: str, ring_id: str | None = None) -> str:
    """Resolve the active (or specified) ring's sheet directory.

    Returns ``world_dir`` unchanged for single-ring worlds and other shapes.
    """
    system = load_system(world_dir)
    if system is None:
        return world_dir
    chosen = resolve_ring(system, ring_id)
    rid = str(chosen["id"])
    if not _RING_ID_RE.fullmatch(rid):
        raise ValueError(Text("A ring identifier is not valid."))
    root = os.path.realpath(world_dir)
    rings_root = os.path.realpath(os.path.join(root, RINGS_DIR))
    candidate = os.path.realpath(os.path.join(rings_root, rid))
    if os.path.dirname(candidate) != rings_root:
        raise ValueError(Text("A ring identifier is not valid."))
    return candidate


def primary_ring_dir(world_dir: str) -> str:
    """Resolve the primary ring's sheet directory (for Library cards & covers)."""
    system = load_system(world_dir)
    if system is None:
        return world_dir
    return ring_dir(world_dir, str(system.get("primary_ring_id") or ""))


def set_active_ring(world_dir: str, ring_id: str) -> dict[str, Any]:
    """Persist ``active_ring_id`` in ``ring_system.json`` and return its public record."""
    system = load_system(world_dir)
    if system is None:
        raise ValueError(Text("This world is not a ring system."))
    chosen = resolve_ring(system, ring_id)
    updated = dict(system, active_ring_id=chosen["id"])
    save_system(world_dir, updated)
    return public_record(world_dir, updated, ring_id=chosen["id"])


def public_record(world_dir: str, system: Mapping[str, Any] | None = None,
                  *, ring_id: str | None = None) -> dict[str, Any] | None:
    """Compact system descriptor exposed to the World map, Library and Create variants."""
    from .flat_relief_tiles import level_offsets
    data = dict(system) if system is not None else load_system(world_dir)
    if not data:
        return None
    active = resolve_ring(data, ring_id)
    rings_out: list[dict[str, Any]] = []
    for row in data.get("rings") or ():
        entry = {
            "id": row["id"],
            "name": row["name"],
            "role": row.get("role", ""),
            "tile_offsets": level_offsets(ring_dir(world_dir, row["id"])),
            "radius_km": row.get("radius_km"),
            "width_km": row.get("width_km"),
            "mapped_length_km": row.get("mapped_length_km"),
            "plane": dict(row.get("plane") or {}),
            "spin": dict(row.get("spin") or {}),
            "seed": row.get("seed"),
            "detail": row.get("detail", "sketch"),
            "settings": dict(row.get("settings") or {}),
        }
        if "summary" in row and isinstance(row["summary"], Mapping):
            entry["summary"] = dict(row["summary"])
        rings_out.append(entry)
    from .ring_system_story import story_summary
    story = story_summary(world_dir) if data.get("shared_story") else None
    out = {
        "schema_version": int(data.get("schema_version") or SCHEMA_VERSION),
        "name": str(data.get("name") or ""),
        "seed": data.get("seed"),
        "detail": str(data.get("detail") or "sketch"),
        "preset": str(data.get("preset") or "custom"),
        "star": dict(data.get("star") or {}),
        "clock": dict(data.get("clock") or {}),
        "shared_story": bool(data.get("shared_story", False)),
        "ring_count": len(rings_out),
        "primary_ring_id": str(data.get("primary_ring_id") or rings_out[0]["id"]),
        "active_ring_id": str(active["id"]),
        "active_ring": {
            "id": active["id"],
            "name": active["name"],
            "role": active.get("role", ""),
            "radius_km": active.get("radius_km"),
            "width_km": active.get("width_km"),
            "mapped_length_km": active.get("mapped_length_km"),
            "plane": dict(active.get("plane") or {}),
            "spin": dict(active.get("spin") or {}),
        },
        "rings": rings_out,
    }
    if data.get("system_mode") == "planet_ring":
        from .planet_ring import physics_summary, tether_specs
        tethers = list(data.get("tethers") or tether_specs(data))
        out.update(
            system_mode="planet_ring",
            habitat_mode=data["habitat_mode"],
            planet=dict(data["planet"]),
            physics=physics_summary(data),
        )
        if tethers:
            out["tethers"] = tethers
    if story is not None:
        out["shared_story_summary"] = story
    return out


#: A ring's card figures by its summary's (path, mtime, size): every Library
#: listing asked for them and parsed each ring's multi-MB summary again
#: (45 ms a ring, 0.14 s a three-ring system per listing; 1.3.1).
_RING_CARD_STATS: dict[tuple[str, int, int], dict] = {}


def _ring_card_stats(folder):
    """Read the published sheet, including the names and peoples added at publication."""
    path = os.path.join(folder, "world_summary.json")
    try:
        stat = os.stat(path)
        key = (os.path.abspath(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = None
    if key is not None and key in _RING_CARD_STATS:
        return dict(_RING_CARD_STATS[key])
    stats = _read_ring_card_stats(path)
    if key is not None:
        if len(_RING_CARD_STATS) >= 512:
            _RING_CARD_STATS.clear()
        _RING_CARD_STATS[key] = dict(stats)
    return stats


def _read_ring_card_stats(path):
    from .analysis import landmass_counts
    from .manifest import read_shared_json
    summary = read_shared_json(path, {}) or {}
    planet = summary.get("planet") or {}
    if "land_area_km2" not in planet or "landmasses" not in summary:
        return {}
    areas = [row["area_km2"] for row in summary["landmasses"] if "area_km2" in row]
    continents, islands = landmass_counts(areas)
    flat = summary.get("flat_world") or {}
    counts = summary.get("peoples") or (flat.get("peoples") or {}).get("counts") or {}
    stats = {
        "land_area_km2": planet["land_area_km2"],
        "world_area_km2": planet.get("world_area_km2", 0),
        "highest_peak_m": planet.get("highest_point_m", 0),
        "continents": continents, "landmasses": len(areas), "islands": islands,
        "biome_keys": tuple(flat.get("biome_shares") or ()),
    }
    peoples = (summary.get("names") or {}).get("peoples")
    if peoples is None:
        peoples = (summary.get("lore") or {}).get("cultures")
    if peoples is not None and all(key in counts for key in ("realms", "capitals", "regional_centres", "towns")):
        stats.update(peoples=len(peoples), nations=counts["realms"],
                     cities=sum(counts[key] for key in ("capitals", "regional_centres", "towns")))
    return stats


def library_summary(world_dir: str) -> dict[str, Any] | None:
    """Read every member of a saved system for Library cards and the title
    screen, including systems built before this card."""
    from .flat_relief_tiles import level_offsets
    system = load_system(world_dir)
    if system is None:
        return None
    rows = []
    biomes = set()
    for ring in system_members(system):
        folder = ring_dir(world_dir, ring["id"])
        try:
            stats = _ring_card_stats(folder)
        except (OSError, ValueError, KeyError, TypeError):
            stats = {}
        built = bool(stats)
        if not system.get("planet") or ring["id"] != "planet":
            stats["tile_offsets"] = level_offsets(folder)
        if system.get("planet") and ring["id"] != "planet":
            stats.update({key: ring[key] for key in ("role", "radius_km", "width_km", "mapped_length_km", "plane", "spin")})
        biomes.update(stats.pop("biome_keys", ()))
        rows.append({
            "id": str(ring.get("id") or ""),
            "name": str(ring.get("name") or ring.get("id") or ""),
            "role": str(ring.get("role") or ""),
            "radius_km": ring.get("radius_km"),
            "width_km": ring.get("width_km"),
            "mapped_length_km": ring.get("mapped_length_km"),
            "plane": dict(ring.get("plane") or {}),
            "spin": dict(ring.get("spin") or {}),
            "built": built,
            **stats,
        })
    totals = None
    if rows and all(row["built"] for row in rows):
        keys = ["continents", "landmasses", "islands", "land_area_km2", "world_area_km2"]
        if all("peoples" in row for row in rows):
            keys.extend(("peoples", "nations", "cities"))
        totals = {key: sum(row[key] for row in rows) for key in keys}
        totals["biomes"] = len(biomes)
        totals["highest_peak_m"] = max(row["highest_peak_m"] for row in rows)
    planet_card = None
    if system.get("system_mode") == "planet_ring":
        planet_row = next((r for r in rows if r["id"] == "planet"), {})
        planet_card = {**dict(system["planet"]), **planet_row}
    out = {
        "name": str(system.get("name") or ""),
        **({
            "system_mode": "planet_ring",
            "habitat_mode": system["habitat_mode"],
            "planet": planet_card,
        } if system.get("system_mode") == "planet_ring" else {}),
        "ring_count": len(system["rings"]),
        "preset": str(system.get("preset") or "custom"),
        "primary_ring_id": str(system.get("primary_ring_id") or ""),
        "shared_story": bool(system.get("shared_story", False)),
        "star": dict(system.get("star") or {}),
        "clock": dict(system.get("clock") or {}),
        "ring_names": [row["name"] for row in rows],
        "rings": [r for r in rows if not system.get("planet") or r["id"] != "planet"],
        "totals": totals,
    }
    if system.get("system_mode") == "planet_ring":
        from .planet_ring import tether_specs
        tethers = list(system.get("tethers") or tether_specs(system))
        if tethers:
            out["tethers"] = tethers
    return out


def system_dossier_markdown(world_dir: str) -> str:
    """Physical dossier Markdown for a ring system, with a Ring system section."""
    from .manifest import read_json
    from .ring_system_story import load_shared_story
    system = load_system(world_dir)
    if system is None:
        return ""
    star = system.get("star") or {}
    clock = system.get("clock") or {}
    rings = system.get("rings") or []
    syz = float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
    eclipses_on = bool(clock.get("eclipses_enabled", True))
    prec_on = bool(clock.get("precession_enabled", False))
    shared = bool(system.get("shared_story", False))
    lines = [
        f"# {system.get('name') or 'Ring System'}",
        "",
        "## Ring system",
        "",
        f"- **Preset:** {system.get('preset') or 'custom'}",
        f"- **Rings:** {len(rings)}",
        f"- **Shared star:** {star.get('light_source') or 'central'} · {float(star.get('stellar_irradiance_wm2') or DEFAULT_LAMP_WM2):,.0f} W/m²",
        f"- **Syzygy cycle:** every {syz:g} days" + (" (gimbal precession active)" if prec_on else ""),
        f"- **Eclipse bands:** {'Active' if eclipses_on else 'Off'}",
        f"- **Story:** {'Shared across all rings' if shared else 'Independent per ring'}",
        "",
        "| Ring | Role | Radius (km) | Width (km) | Tilt (°) | Precession k | Spin (h) | Land |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    if system.get("planet"):
        from .planet_ring import physics_summary, tether_specs
        planet = system["planet"]
        phys = physics_summary(system)
        mode_labels = {
            "orbit": "Orbiting habitat",
            "inside": "Inner surface · spin gravity",
            "outside": "Outer highway · planet gravity",
        }
        mode_str = mode_labels.get(str(system.get("habitat_mode") or ""), str(system.get("habitat_mode") or ""))
        lines = [
            f"# {system['name']}",
            "",
            "## Planet + ring",
            "",
            f"- **Habitat mode:** {mode_str}",
            f"- **Shared star:** {float(star.get('stellar_irradiance_wm2') or 1361.0):,.0f} W/m²",
            f"- **Story:** {'Shared across both bodies' if shared else 'Independent per body'}",
            "",
            f"## {planet['name']}",
            "",
            f"- **Radius:** {planet['radius_km']:,.1f} km · **Gravity:** {planet['gravity']:.2f} m/s² · "
            f"**Day:** {planet['day_length_hours']:g} h · **Axial tilt:** {planet['axial_tilt_deg']:g}°",
            f"- **Ringshine (equatorial):** {phys['ringshine_wm2']:.1f} W/m²",
            "",
            "| Ring | Role | Radius (km) | Width (km) | Tilt (°) | Day (h) | Gravity (m/s²) | Land |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for row in rings_by_radius(system):
            plane = row.get("plane") or {}
            spin = row.get("spin") or {}
            folder = ring_dir(world_dir, row["id"])
            flat = read_json(os.path.join(folder, "flat_world.json"), {}) or {}
            land_pct = flat.get("land_share")
            land_str = f"{float(land_pct) * 100:.1f}%" if isinstance(land_pct, (int, float)) else "—"
            lines.append(
                f"| {row['name']} | {row.get('role') or '—'} | {float(row.get('radius_km') or 0):,.1f} "
                f"| {float(row.get('width_km') or 0):,.0f} | {float(plane.get('tilt_deg') or 0):.1f} "
                f"| {float(spin.get('hours') or 0):.2f} | {float(spin.get('gravity_ms2') or 0):.2f} | {land_str} |"
            )
        if phys["habitat_mode"] == "outside":
            tethers = list(system.get("tethers") or tether_specs(system))
            if tethers:
                lines.extend(["", "## Orbital tethers", ""])
                for t_row in tethers:
                    lines.append(f"- **{t_row['name']}:** 0°N, {t_row['lon']:g}° · {t_row['altitude_km']:,.0f} km tether")
        else:
            lines.extend([
                "",
                f"- **Planet eclipse:** {phys['eclipse_min_hours']:.2f}–{phys['eclipse_max_hours']:.2f} h per ring-day "
                f"(equinox {phys['eclipse_equinox_hours']:.2f} h; planet {phys['planet_angular_diameter_deg']:.1f}° across)",
                f"- **Planetshine:** {phys['planetshine_wm2']:.1f} W/m² visible (peak {phys['planetshine_peak_wm2']:.1f} W/m²) · "
                f"{phys['planet_ir_wm2']:.1f} W/m² thermal IR",
            ])
        story = load_shared_story(world_dir) if shared else None
        if story:
            lines.extend(["", "## Shared story", ""])
            for sp in story.get("spanning_peoples") or ():
                lines.append(f"- **{sp['name']}:** {sp['summary']}")
            for rt in story.get("inter_ring_routes") or ():
                lines.append(f"- **{rt['name']}:** {rt['description']}")
        return "\n".join(lines) + "\n"
    for row in rings_by_radius(system):
        plane = row.get("plane") or {}
        spin = row.get("spin") or {}
        folder = ring_dir(world_dir, row["id"])
        flat = read_json(os.path.join(folder, "flat_world.json"), {}) or {}
        land_pct = flat.get("land_share")
        land_str = f"{float(land_pct) * 100:.1f}%" if isinstance(land_pct, (int, float)) else "—"
        lines.append(
            f"| {row['name']} | {row.get('role') or '—'} | {float(row.get('radius_km') or 0):,.1f} "
            f"| {float(row.get('width_km') or 0):,.0f} | {float(plane.get('tilt_deg') or 0):.1f} "
            f"| {int(plane.get('precession_k') or 0)} | {float(spin.get('hours') or 0):.2f} | {land_str} |"
        )
    story = load_shared_story(world_dir) if shared else None
    if story:
        lines.extend(["", "## Shared story", ""])
        for sp in story.get("spanning_peoples") or ():
            lines.append(f"- **{sp['name']}:** {sp['summary']}")
        for rt in story.get("inter_ring_routes") or ():
            lines.append(f"- **{rt['name']}:** {rt['description']}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Building a ring system into one world folder
# ---------------------------------------------------------------------------

def sync_primary_root(world_dir: str, system: Mapping[str, Any]) -> dict[str, Any]:
    """Mirror lightweight system/primary files to ``world_dir`` root.

    Large numerical archives (``world_data.npz``, ``flat_world.npz``) stay only
    inside each ring's ``rings/<ring_id>/`` folder; root keeps ``world_config.json``,
    ``flat_world.json``, ``world_summary.json`` and the two small card PNGs.
    """
    from .manifest import atomic_write_json, read_json
    primary_id = str(system.get("primary_ring_id") or system["rings"][0]["id"])
    primary_folder = os.path.join(world_dir, RINGS_DIR, primary_id)

    primary_cfg = read_json(os.path.join(primary_folder, "world_config.json"), {}) or {}
    if primary_cfg:
        root_cfg = dict(primary_cfg, out_dir=world_dir)
        atomic_write_json(os.path.join(world_dir, "world_config.json"), root_cfg)

    primary_flat = read_json(os.path.join(primary_folder, "flat_world.json"), {}) or {}
    root_flat = dict(primary_flat)
    root_flat["ring_system"] = {
        "schema_version": SCHEMA_VERSION,
        "name": system["name"],
        "preset": system["preset"],
        "ring_count": len(system["rings"]),
        "primary_ring_id": primary_id,
        "shared_story": bool(system.get("shared_story", False)),
        "clock": dict(system.get("clock") or {}),
        **({
            "system_mode": "planet_ring",
            "habitat_mode": system["habitat_mode"],
            "planet": {
                "id": system["planet"]["id"],
                "name": system["planet"]["name"],
                "radius_km": system["planet"]["radius_km"],
            },
        } if system.get("system_mode") == "planet_ring" else {}),
    }
    atomic_write_json(os.path.join(world_dir, "flat_world.json"), root_flat)

    primary_summary = read_json(os.path.join(primary_folder, "world_summary.json"), {}) or {}
    root_summary = copy.deepcopy(primary_summary)
    root_summary["world_name"] = system["name"]
    names = dict(root_summary.get("names") or {})
    names["world"] = system["name"]
    root_summary["names"] = names
    root_summary["flat_world"] = root_flat
    root_summary["ring_system"] = {
        "name": system["name"],
        "preset": system["preset"],
        "ring_count": len(system["rings"]),
        "primary_ring_id": primary_id,
        "shared_story": bool(system.get("shared_story", False)),
        "clock": dict(system.get("clock") or {}),
        **({
            "system_mode": "planet_ring",
            "habitat_mode": system["habitat_mode"],
            "planet": {
                "id": system["planet"]["id"],
                "name": system["planet"]["name"],
                "radius_km": system["planet"]["radius_km"],
            },
        } if system.get("system_mode") == "planet_ring" else {}),
        "rings": [
            {
                "id": row["id"],
                "name": row["name"],
                "role": row.get("role", ""),
                "radius_km": row.get("radius_km"),
                "width_km": row.get("width_km"),
                "sheet_dir": row.get("sheet_dir"),
            }
            for row in system["rings"]
        ],
    }
    atomic_write_json(os.path.join(world_dir, "world_summary.json"), root_summary)

    for png in ("01_relief.png", "02_biomes.png"):
        src = os.path.join(primary_folder, png)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(world_dir, png))

    return root_summary


def build_ring_config(ring: Mapping[str, Any], ring_out_dir: str,
                      *, memory_profile: str = "standard"):
    """Compose the ``PlanetConfig`` for one ring in a system."""
    from .composition import compose
    from .generation_quality import enforce_studio_quality
    from .low_memory import resolve as resolve_memory

    cfg = compose(None, None, dict(ring["settings"]), preset="balanced")["config"]
    cfg = dataclasses.replace(cfg, seed=int(ring["seed"]), out_dir=ring_out_dir)
    context = system_for_ring_dir(ring_out_dir)
    if context and context[1].get("system_mode") == "planet_ring":
        planet = context[1]["planet"]
        # One common orbital year, counted in the local days of each body.
        # Keep day_length_hours and year_length_days consistent so flat_climate's
        # year_seconds() equals the planet's real orbital period.
        day_lo, day_hi = LIMITS["day_length_hours"]
        yr_lo, yr_hi = LIMITS["year_length_days"]
        ring_day_h = min(max(float(ring["spin"]["hours"]), float(day_lo)), float(day_hi))
        planet_year_h = float(planet["year_length_days"]) * float(planet["day_length_hours"])
        ring_year_d = min(max(planet_year_h / ring_day_h, float(yr_lo)), float(yr_hi))
        cfg = dataclasses.replace(cfg, day_length_hours=ring_day_h, year_length_days=ring_year_d)
    cfg, adjustments = enforce_studio_quality(cfg, tier=str(ring.get("detail") or "sketch"))
    cfg, mem_adjustments = resolve_memory(cfg, memory_profile)
    adjustments.update(mem_adjustments)
    return cfg, adjustments


def _seed_ring_name(ring_out_dir: str, ring_name: str) -> None:
    """Give a ring sheet its own authored name before ``flat_world.build`` runs."""
    from .lore_override import get_lore_overrides, save_lore_overrides
    os.makedirs(ring_out_dir, exist_ok=True)
    author = get_lore_overrides(ring_out_dir)
    renames = dict(author.get("renames") or {})
    renames["world"] = ring_name
    author["renames"] = renames
    save_lore_overrides(ring_out_dir, author)


def _stamp_ring_name_in_summary(ring_out_dir: str, ring_name: str) -> None:
    """Ensure ``world_summary.json`` carries the ring's name even with no peoples."""
    from .manifest import atomic_write_json, read_json
    path = os.path.join(ring_out_dir, "world_summary.json")
    summary = read_json(path, None)
    if not isinstance(summary, dict):
        return
    names = dict(summary.get("names") or {})
    if summary.get("world_name") != ring_name or names.get("world") != ring_name:
        summary["world_name"] = ring_name
        names["world"] = ring_name
        summary["names"] = names
        atomic_write_json(path, summary)


def build_system(system: Mapping[str, Any], out_dir: str, *,
                 workshop_shapes: Mapping[str, Any] | None = None,
                 memory_profile: str = "standard",
                 log_callback: Callable[[str], None] | None = None,
                 progress_callback: Callable[[float, Any], None] | None = None,
                 cancel_callback: Callable[[], None] | None = None,
                 preview_callback: Callable[[dict[str, Any]], None] | None = None,
                 ) -> tuple[dict[str, Any], Any, dict[str, Any]]:
    """Build every ring of ``system`` into ``out_dir/rings/<ring_id>/``.

    Returns ``(root_world_summary, primary_cfg, persisted_system)``.
    """
    from . import flat_world
    from .manifest import read_json

    def say(line: str) -> None:
        if log_callback is not None:
            log_callback(line)

    if workshop_shapes:
        from .workshop_shape import validate_bands
        validate_bands(system, workshop_shapes)
    persisted = copy.deepcopy(dict(system))
    os.makedirs(os.path.join(out_dir, RINGS_DIR), exist_ok=True)
    save_system(out_dir, persisted)

    rings = persisted["rings"]
    planet = persisted.get("planet") if persisted.get("system_mode") == "planet_ring" else None
    total = len(rings) + int(bool(planet))
    if planet:
        from .planet_ring import build_planet, place_elevators
        step_planet = Text("Building planet {name}…", name=planet["name"])
        if progress_callback is not None:
            progress_callback(0.0, step_planet)
        if persisted["habitat_mode"] == "outside":
            place_elevators(ring_dir(out_dir, planet["id"]), persisted)
        build_planet(planet, ring_dir(out_dir, planet["id"]), memory_profile, log_callback,
                     (lambda frac, _stage: progress_callback(max(0.0, min(1.0, float(frac))) / total, step_planet))
                     if progress_callback else None,
                     cancel_callback)
        say(f"planet + ring '{persisted['name']}': {planet['name']} + {rings[0]['name']} ({persisted['habitat_mode']})")
    else:
        say(f"ring system '{persisted['name']}': {total} rings around one {persisted['star']['light_source']} star")

    primary_id = str(persisted["primary_ring_id"])
    primary_cfg = None
    for index, ring in enumerate(rings, start=int(bool(planet))):
        if cancel_callback is not None:
            cancel_callback()
        rid = ring["id"]
        ring_out = os.path.join(out_dir, RINGS_DIR, rid)
        step_label = Text("Building ring {current} of {total}: {name}…",
                          current=index + 1, total=total, name=ring["name"])
        if progress_callback is not None:
            progress_callback(index / total, step_label)
        say(f"[ring {index + 1}/{total}] {ring['name']} ({rid}, {ring['detail']}, seed {ring['seed']})")

        ring_cfg, _adjustments = build_ring_config(ring, ring_out, memory_profile=memory_profile)
        if workshop_shapes and rid in workshop_shapes:
            from .workshop_shape import install
            install(ring_out, {'sheet': workshop_shapes[rid]})
        _seed_ring_name(ring_out, ring["name"])
        if planet and persisted["habitat_mode"] == "outside":
            place_elevators(ring_out, persisted)

        def ring_progress(frac: float, _stage: Any, *, idx: int = index, label: Any = step_label) -> None:
            if progress_callback is not None:
                progress_callback((idx + max(0.0, min(1.0, float(frac)))) / total, label)

        def ring_preview(frame: Mapping[str, Any], *, src_root: str = ring_out) -> None:
            if preview_callback is None:
                return
            forwarded = dict(frame)
            rel = forwarded.get("file")
            if isinstance(rel, str) and rel and not os.path.isabs(rel):
                src = os.path.join(src_root, rel)
                dst = os.path.join(out_dir, rel)
                if os.path.isfile(src):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    tmp = f"{dst}.tmp.{os.getpid()}"
                    shutil.copy2(src, tmp)
                    replace_file(tmp, dst)
            preview_callback(forwarded)

        flat_world.build(
            ring_cfg,
            log_callback=log_callback,
            progress_callback=ring_progress,
            preview_callback=ring_preview if preview_callback is not None else None,
        )
        _stamp_ring_name_in_summary(ring_out, ring["name"])
        ring_flat = read_json(os.path.join(ring_out, "flat_world.json"), {}) or {}
        ring["summary"] = {
            "sheet_km": ring_flat.get("sheet_km"),
            "grid": ring_flat.get("grid"),
            "land_share": ring_flat.get("land_share"),
            "world_area_km2": ring_flat.get("world_area_km2"),
            "land_area_km2": ring_flat.get("land_area_km2"),
        }
        if rid == primary_id:
            primary_cfg = ring_cfg

    if cancel_callback is not None:
        cancel_callback()

    if persisted.get("shared_story"):
        if progress_callback is not None:
            progress_callback(0.95, Text("Weaving shared story across rings…"))
        from .ring_system_story import weave_shared_story
        weave_shared_story(out_dir, persisted, log_callback=log_callback)

    save_system(out_dir, persisted)
    root_summary = sync_primary_root(out_dir, persisted)
    if primary_cfg is None:
        primary_cfg, _ = build_ring_config(rings[0], os.path.join(out_dir, RINGS_DIR, rings[0]["id"]),
                                           memory_profile=memory_profile)
    primary_cfg = dataclasses.replace(primary_cfg, out_dir=out_dir)
    if progress_callback is not None:
        progress_callback(1.0, Text("Ring system built"))
    return root_summary, primary_cfg, persisted
