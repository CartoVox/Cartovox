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

from .config import LIMITS
from .ringworld import (
    DEFAULT_LAMP_WM2,
    DEFAULT_ORBIT_WM2,
    DEFAULT_RIM_M,
    properties as ring_properties,
    settings as ring_settings,
)
from .ui_text import Text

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
            "precession_enabled": False,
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
    if not isinstance(raw_rings, list) or not MIN_RINGS <= len(raw_rings) <= MAX_RINGS:
        raise ValueError(Text("A ring system must have between 2 and 5 rings."))

    default_seed = int(time.time()) % 100000
    system_seed = _clean_seed(raw.get("seed"), default_seed)
    system_name = _clean_text(raw.get("name"), max_len=120, fallback=f"Ring system {system_seed}")

    detail = str(raw.get("detail") or "sketch").strip().lower()
    if detail not in DETAILS:
        detail = "sketch"

    preset = str(raw.get("preset") or "custom").strip().lower()
    if preset not in (*PRESETS, "custom"):
        raise ValueError(Text("Unknown ring system preset."))

    raw_star = raw.get("star") if isinstance(raw.get("star"), Mapping) else {}
    light_source = str(raw_star.get("light_source") or raw.get("ring_light_source") or "central")
    if light_source not in _LIGHT_SOURCES:
        raise ValueError(Text("A ring system setting is outside its allowed range."))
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

    raw_clock = raw.get("clock") if isinstance(raw.get("clock"), Mapping) else {}
    syzygy_days = _clean_number(raw_clock.get("syzygy_days", DEFAULT_SYZYGY_DAYS), 1.0, 100000.0)
    precession_enabled = raw_clock.get("precession_enabled", False)
    if not isinstance(precession_enabled, bool):
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    clock = {
        "syzygy_days": syzygy_days,
        "precession_enabled": precession_enabled,
    }

    shared_story = raw.get("shared_story", False)
    if not isinstance(shared_story, bool):
        raise ValueError(Text("A ring system setting is outside its allowed range."))
    # Phase 1: each ring keeps its own peoples, nations, cities and lore.
    # The field is preserved as a Phase 2 seam.
    shared_story = False

    seen_ids: set[str] = set()
    rings: list[dict[str, Any]] = []
    for index, item in enumerate(raw_rings):
        if not isinstance(item, Mapping):
            raise ValueError(Text("Each ring in a ring system must be an object."))
        ring_id = _clean_ring_id(item.get("id"), index)
        if ring_id in seen_ids:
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
        if active_id not in seen_ids:
            raise ValueError(Text("The active ring must belong to this ring system."))
    else:
        active_id = primary_id

    return {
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


def rings_by_radius(system: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Rings ordered from innermost to outermost physical radius.

    Physical calculations (Phase 2 eclipse cones, radiative ordering) use
    radius order while keeping each ring's stable ``id``.
    """
    return sorted(list(system.get("rings") or ()), key=lambda row: (float(row.get("radius_km") or 0.0), str(row.get("id") or "")))


# ---------------------------------------------------------------------------
# Phase 2 seams (documented hooks; inert in Phase 1)
# ---------------------------------------------------------------------------

def shared_story_context(system: Mapping[str, Any]) -> dict[str, Any]:
    """Phase 2 seam: shared history / cross-ring peoples toggle (owner [2])."""
    return {"enabled": False, "mode": "independent", "ring_count": len(system.get("rings") or ())}


def eclipse_context(system: Mapping[str, Any], ring_id: str) -> dict[str, Any] | None:
    """Phase 2 seam: sibling-ring shadow geometry entering ``ringworld.sunlight``."""
    _ = (system, ring_id)
    return None


def orbital_season_context(system: Mapping[str, Any], ring_id: str) -> dict[str, Any] | None:
    """Phase 2 seam: orbital seasons from ring plane tilt and shared star clock."""
    _ = (system, ring_id)
    return None


def cross_ring_records(world_dir: str) -> Iterator[tuple[dict[str, Any], str]]:
    """Phase 2 seam: iterate ``(ring_entry, sheet_dir)`` across every built ring."""
    system = load_system(world_dir)
    if not system:
        return
    for entry in system.get("rings") or ():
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
    rings = list(system.get("rings") or ())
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
    return {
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


def library_summary(world_dir: str) -> dict[str, Any] | None:
    """Compact Library-card metadata for a ring system, or None for any other world."""
    system = load_system(world_dir)
    if system is None:
        return None
    rings = system.get("rings") or []
    return {
        "ring_count": len(rings),
        "preset": str(system.get("preset") or "custom"),
        "primary_ring_id": str(system.get("primary_ring_id") or ""),
        "ring_names": [str(row.get("name") or row.get("id") or "") for row in rings],
    }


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

    persisted = copy.deepcopy(dict(system))
    os.makedirs(os.path.join(out_dir, RINGS_DIR), exist_ok=True)
    save_system(out_dir, persisted)

    rings = persisted["rings"]
    total = len(rings)
    say(f"ring system '{persisted['name']}': {total} rings around one {persisted['star']['light_source']} star")

    primary_id = str(persisted["primary_ring_id"])
    primary_cfg = None
    for index, ring in enumerate(rings):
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
        _seed_ring_name(ring_out, ring["name"])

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
                    os.replace(tmp, dst)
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

    save_system(out_dir, persisted)
    root_summary = sync_primary_root(out_dir, persisted)
    if primary_cfg is None:
        primary_cfg, _ = build_ring_config(rings[0], os.path.join(out_dir, RINGS_DIR, rings[0]["id"]),
                                           memory_profile=memory_profile)
    primary_cfg = dataclasses.replace(primary_cfg, out_dir=out_dir)
    if progress_callback is not None:
        progress_callback(1.0, Text("Ring system built"))
    return root_summary, primary_cfg, persisted
