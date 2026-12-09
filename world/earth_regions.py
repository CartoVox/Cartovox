"""Real Earth as named regions, through the region-world path (K5b).

The named regions and a box the author draws on Earth are framed exactly as
any region world is: a centre and a size in kilometres, built on a host
planet. The host here is Real Earth itself (world/real_earth.py), at the
Quick or Full grid, so the region's climate, rivers and peoples are simulated
on the real ground and its physical features keep their real names when the
author leaves that switch on.

A named region's size is the window
the author sees on Earth's map, not a claim that the continent ends there.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .ui_text import Joined, Text, sidecars

KM_PER_DEG = math.pi * 6371.0 / 180.0
EARTH_RADIUS_KM = 6371.0
MIN_REGION_KM = 10.0
MAX_SIDE_KM = 8000.0

#: The regions Create offers, in the order they are listed. Sizes are the
#: window the region is framed in: wide enough to hold the continent or sea
#: and its islands, never wider than a region map may be. Antarctica is
#: framed off the pole so its plane stays on the sphere.
REGIONS = (
    {"id": "europe", "name": "Europe", "lat": 52.0, "lon": 15.0,
     "width_km": 5000.0, "height_km": 3800.0},
    {"id": "africa", "name": "Africa", "lat": 2.0, "lon": 20.0,
     "width_km": 7600.0, "height_km": 7600.0},
    {"id": "asia", "name": "Asia", "lat": 45.0, "lon": 95.0,
     "width_km": 8000.0, "height_km": 6200.0},
    {"id": "north-america", "name": "North America", "lat": 48.0, "lon": -105.0,
     "width_km": 7200.0, "height_km": 6600.0},
    {"id": "south-america", "name": "South America", "lat": -18.0, "lon": -60.0,
     "width_km": 4800.0, "height_km": 7200.0},
    {"id": "oceania", "name": "Oceania", "lat": -24.0, "lon": 145.0,
     "width_km": 6200.0, "height_km": 4800.0},
    {"id": "antarctica", "name": "Antarctica", "lat": -78.0, "lon": 0.0,
     "width_km": 7000.0, "height_km": 2600.0},
    {"id": "mediterranean", "name": "Mediterranean", "lat": 38.0, "lon": 18.0,
     "width_km": 4200.0, "height_km": 1700.0},
)
BY_ID = {row["id"]: row for row in REGIONS}

#: The detail level a Real Earth region is built at. Quick and Full name the
#: host's grid and data (world/real_earth.py), not the region's detail; the
#: author can build finer detail later through the region map's levels.
LEVEL = "standard"


class EarthRegionError(ValueError):
    """A region request this app cannot make."""


def region_rows() -> list:
    """The named regions as Create's menu reads them."""
    return [{"id": row["id"], "name": row["name"]} for row in REGIONS]


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _centre_size(lat: float, lon: float, width_km: float, height_km: float,
                 *, region_id: str = "box", name: str = "Drawn region") -> Dict[str, Any]:
    short, long_ = min(width_km, height_km), max(width_km, height_km)
    if short < MIN_REGION_KM:
        raise EarthRegionError(Text("Each side of an Earth region must be between 10 and 8,000 km."))
    if long_ > MAX_SIDE_KM:
        raise EarthRegionError(Text("Each side of an Earth region must be between 10 and 8,000 km."))
    if not -90.0 <= lat <= 90.0:
        raise EarthRegionError(Text("Enter latitude from −90 to 90 and longitude from −180 to 180."))
    lon = ((lon + 180.0) % 360.0) - 180.0
    return {"id": region_id, "name": name, "lat": round(lat, 6), "lon": round(lon, 6),
            "width_km": round(width_km, 3), "height_km": round(height_km, 3),
            "width": round(width_km, 3), "height": round(height_km, 3),
            "unit": "km", "level": LEVEL}


def named(region_id: Any) -> Dict[str, Any]:
    """One of :data:`REGIONS` as a region request, or an error naming it."""
    row = BY_ID.get(str(region_id or ""))
    if row is None:
        raise EarthRegionError(Text("Choose the whole globe, a named region, or your own bounds."))
    return _centre_size(row["lat"], row["lon"], row["width_km"], row["height_km"],
                        region_id=row["id"], name=row["name"])


def drawn_box(box: Any) -> Dict[str, Any]:
    """A box drawn on Earth's map, as a region request.

    The box is read west to east and south to north. A box over the date
    line is refused rather than silently wrapped: its frame would not be the
    rectangle the author drew. Its centre is the middle of the box and its
    size the kilometres between its edges at that latitude.
    """
    if not isinstance(box, Mapping):
        raise EarthRegionError(Text("Drag between opposite corners or enter the four edges below."))
    west, south = _number(box.get("west")), _number(box.get("south"))
    east, north = _number(box.get("east")), _number(box.get("north"))
    if None in (west, south, east, north):
        raise EarthRegionError(Text("Drag between opposite corners or enter the four edges below."))
    if not (-90.0 <= south < north <= 90.0):
        raise EarthRegionError(Text("Enter latitude from −90 to 90 and longitude from −180 to 180."))
    if not (-180.0 <= west < east <= 180.0):
        raise EarthRegionError(Text("Choose west and east between −180° and 180°, without crossing the date line."))
    lat = (south + north) / 2.0
    height_km = (north - south) * KM_PER_DEG
    width_km = (east - west) * KM_PER_DEG * math.cos(math.radians(lat))
    region = _centre_size(lat, (west + east) / 2.0, width_km, height_km)
    region["box"] = {"west": west, "east": east, "south": south, "north": north}
    return region


def clean(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The region a Real Earth build asks for: a named region, a drawn box,
    or an error."""
    region = body.get("region")
    if isinstance(region, Mapping):
        region = region.get("id")
    if region in (None, "", "whole", "earth"):
        raise EarthRegionError(Text("Choose the whole globe, a named region, or your own bounds."))
    if str(region) == "box":
        return drawn_box(body.get("box"))
    return named(region)


def size(row: Mapping[str, Any]) -> Dict[str, Any]:
    """The size in the shape world/region_worlds.clean_size returns."""
    return {"width": row["width"], "height": row["height"], "unit": "km",
            "width_km": row["width_km"], "height_km": row["height_km"],
            "preset": None}


def label(row: Mapping[str, Any]) -> str:
    def number(value: float) -> str:
        return f"{value:,.0f}" if abs(value - round(value)) < 1e-6 else f"{value:,.1f}"
    return f"{number(row['width'])} × {number(row['height'])} km"


def extent(row: Mapping[str, Any]) -> dict:
    """Preserve all four geographic edges of a drawn box at high latitudes."""
    if "box" in row:
        return {"kind": "rectangle", **row["box"]}
    return {"kind": "centre", **{key: row[key] for key in ("lat", "lon", "width", "height", "unit")}}


# Standard region stage on the Linux reference laptop, wall seconds and peak process-tree GiB.
# The globe and region run in sequence. A box uses its own tile/worker plan.
REGION_MEASUREMENTS = {
    "quick": {
        "europe": (174.5, 6.53), "africa": (272.8, 7.57), "asia": (246.5, 6.61),
        "north-america": (307.3, 6.39), "south-america": (237.4, 5.08),
        "oceania": (210.7, 5.52), "antarctica": (140.2, 3.30),
        "mediterranean": (151.0, 3.02),
    },
}
# Host measurements here used the fallback transport kernel. Native builds
# have their own end-to-end reference and machine-local history in real_earth.
FALLBACK_HOST = {"quick": (343.6, 3.10)}


def quote(row: Mapping[str, Any], tier: str, profile: str, room=None, *, host=None, worlds_root=None,
          earth_mode="simulated") -> dict:
    """Price one globe and one regional build on the chosen machine."""
    from . import real_earth, region_maps
    from .generation_performance import RESERVE_BYTES
    from .generation_preflight import _duration
    from .generation_quality import TIER_MINIMUMS
    from .job_costs import cost
    from .region_worlds import PEOPLES_SECONDS
    from .transport_kernel import available

    if tier not in ("quick", "full"):
        raise EarthRegionError(Text("Choose Quick Earth or Full Earth."))
    if host is None:
        host = real_earth.build_cost(tier, profile)
    if room is None:
        room = host["available_bytes"], host["total_bytes"]
    disk = Path(worlds_root) if worlds_root else None
    while disk is not None and not disk.exists() and disk != disk.parent:
        disk = disk.parent
    machine = {**region_maps.machine_room(str(disk) if disk else None), "memory_available_bytes": room[0],
               "memory_total_bytes": room[1]}
    if profile == "low_memory":
        machine["cpus"] = 1
    try:
        shape = region_maps.region_shape(region_maps.clean_extent(extent(row)), EARTH_RADIUS_KM)
    except region_maps.RegionError as exc:
        raise EarthRegionError(Text("Each side of an Earth region must be between 10 and 8,000 km.")) from exc
    cell = math.pi * EARTH_RADIUS_KM / TIER_MINIMUMS[tier]["height"]
    steps = region_maps.frame_steps(shape, region_maps.level_chain(cell, shape.side_km, LEVEL))
    estimate = region_maps.estimate(steps, machine)
    region_seconds, region_gib = REGION_MEASUREMENTS.get(tier, {}).get(row["id"], (0, 0))
    fallback_run = earth_mode == "simulated" and profile == "standard" and not available()
    host_seconds, host_gib = FALLBACK_HOST.get(tier, (0, 0)) if fallback_run else (0, 0)
    globe_time = max(host["seconds"], host_seconds)
    region_time = estimate["seconds"] + PEOPLES_SECONDS
    if region_seconds:
        # Calibrate the tile model on the measured reference, then use its
        # worker scaling on a machine with a different core or memory budget.
        reference_room = {**machine, "cpus": 24, "memory_available_bytes": 24 << 30,
                          "memory_total_bytes": 32 << 30}
        reference = region_maps.estimate(steps, reference_room)
        region_time = region_seconds * region_time / (reference["seconds"] + PEOPLES_SECONDS)
        region_gib *= estimate["peak_bytes"] / reference["peak_bytes"]
    seconds = globe_time + region_time
    peak = max(host["peak_bytes"], estimate["peak_bytes"], int(max(host_gib, region_gib) * 1024**3))
    peak += 256 * 1024**2
    fallback = (Text("Choose Quick Earth or a smaller region, or free some memory.") if tier == "full"
                else Text("Choose a smaller region or free some memory."))
    forecast = cost(peak, seconds, room=room, fallback=fallback,
                    reserve=max(0, estimate["peak_bytes_per_worker"] + RESERVE_BYTES - peak))
    forecast["text"] = Joined([forecast["text"], Text("Globe {globe}, then region {region}.",
                                                       globe=_duration(globe_time), region=_duration(region_time))])
    forecast["stages"] = {"host_seconds": round(globe_time, 1), "region_seconds": round(region_time, 1),
                          "region_workers": estimate["workers"], "region_disk_bytes": estimate["disk_bytes"]}
    refusal = estimate.get("refusal") or {}
    if refusal.get("reason") == "disk":
        error = Text("Free disk space before building this Earth region. It needs {size} for the region tiles.",
                     size=region_maps._gb(refusal["needed_bytes"]))
        forecast.update(fits=False, error=str(error))
        forecast["i18n"]["error"] = error.message()
    return sidecars(forecast)


def description(row: Mapping[str, Any]) -> str:
    """The world name Create gives the region: "Real Earth: Europe"."""
    return f"Real Earth: {row['name']}"
