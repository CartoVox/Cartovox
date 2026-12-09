"""Real Earth as named regions, through the region-world path (K5b).

The named regions and a box the author draws on Earth are framed exactly as
any region world is: a centre and a size in kilometres, built on a host
planet. The host here is Real Earth itself (world/real_earth.py), at the
Quick or Full grid, so the region's climate, rivers and peoples are simulated
on the real ground and its physical features keep their real names when the
author leaves that switch on.

Nothing here downloads: the finer 15 arc-second tiles are a separate,
explicit offer (world/earth_tiles.py). A named region's size is the window
the author sees on Earth's map, not a claim that the continent ends there.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional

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
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _centre_size(lat: float, lon: float, width_km: float, height_km: float,
                 *, region_id: str = "box", name: str = "Drawn region") -> Dict[str, Any]:
    short, long_ = min(width_km, height_km), max(width_km, height_km)
    if short < MIN_REGION_KM:
        raise EarthRegionError(f"A region world is at least {MIN_REGION_KM:g} km across")
    if long_ > MAX_SIDE_KM:
        raise EarthRegionError(f"A region world is at most {MAX_SIDE_KM:,.0f} km across")
    if not -90.0 <= lat <= 90.0:
        raise EarthRegionError("Choose a latitude between 90°S and 90°N")
    lon = ((lon + 180.0) % 360.0) - 180.0
    return {"id": region_id, "name": name, "lat": round(lat, 6), "lon": round(lon, 6),
            "width_km": round(width_km, 3), "height_km": round(height_km, 3),
            "width": round(width_km, 3), "height": round(height_km, 3),
            "unit": "km", "level": LEVEL}


def named(region_id: Any) -> Dict[str, Any]:
    """One of :data:`REGIONS` as a region request, or an error naming it."""
    row = BY_ID.get(str(region_id or ""))
    if row is None:
        raise EarthRegionError("Choose one of the offered regions")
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
        raise EarthRegionError("Draw a box on Earth first")
    west, south = _number(box.get("west")), _number(box.get("south"))
    east, north = _number(box.get("east")), _number(box.get("north"))
    if None in (west, south, east, north):
        raise EarthRegionError("Draw a box on Earth first")
    if not (-90.0 <= south < north <= 90.0):
        raise EarthRegionError("Draw a box between 90°S and 90°N")
    if not (-180.0 <= west < east <= 180.0):
        raise EarthRegionError("Draw a box that does not cross the date line")
    lat = (south + north) / 2.0
    height_km = (north - south) * KM_PER_DEG
    width_km = (east - west) * KM_PER_DEG * max(0.05, math.cos(math.radians(lat)))
    if height_km > MAX_SIDE_KM or width_km > MAX_SIDE_KM:
        raise EarthRegionError(f"A region world is at most {MAX_SIDE_KM:,.0f} km across")
    return _centre_size(lat, (west + east) / 2.0, width_km, height_km)


def clean(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The region a Real Earth build asks for: a named region, a drawn box,
    or an error."""
    region = body.get("region")
    if isinstance(region, Mapping):
        region = region.get("id")
    if region in (None, "", "whole", "earth"):
        raise EarthRegionError("Choose a region or draw a box on Earth")
    if str(region) == "box":
        found = drawn_box(body.get("box"))
        found.update(id="box", name="Drawn region")
        return found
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


def _quote_floor(row: Mapping[str, Any], tier: str) -> Dict[str, float]:
    """Measured region-stage time and peak memory, when this machine has
    them (MEASURED, filled from Linux reference laptop runs; see the NOTE in the branch)."""
    return MEASURED.get((row["id"], tier), {})


#: Whole-flow figures measured on the Linux reference laptop: seconds and the build's peak memory
#: in bytes, for each named region at Quick and Full Earth. Filled from
#: tools/measure_earth_regions.py; the estimates below remain the floor on a
#: machine that has not run one. A drawn box quotes from the estimate.
MEASURED: Dict[tuple, Dict[str, float]] = {}


def quote(row: Mapping[str, Any], tier: str, profile: str,
          room: Optional[Mapping[str, int]] = None) -> Dict[str, Any]:
    """The cost of building this region on Quick or Full Earth.

    The host is Real Earth at that tier (world/real_earth.build_cost); the
    region is a Standard region map of the framed size plus its peoples. The
    two run one after the other, so the quote is their times added and the
    larger of their peaks, with a little headroom for the handover.
    """
    if tier not in ("quick", "full"):
        raise EarthRegionError("Choose Quick Earth or Full Earth")
    if room is None:
        from .job_costs import machine_room
        room = machine_room()
    from . import real_earth
    from .job_costs import cost
    from .region_maps import machine_room as region_room
    from .region_worlds import PEOPLES_SECONDS, plan as region_plan
    from .ui_text import Text

    host = real_earth.build_cost(tier, profile, room=room)
    planned = region_plan(size(row), region_room(), tier_override=tier)
    level = planned["levels"][LEVEL]
    estimate = level["estimate"]
    measured = _quote_floor(row, tier)
    seconds = max(host["seconds"] + estimate["seconds"] + PEOPLES_SECONDS,
                  float(measured.get("seconds") or 0.0))
    peak = max(int(host["peak_bytes"]), int(estimate["peak_bytes"])) + 256 * 1024 ** 2
    peak = max(peak, int(measured.get("peak_bytes") or 0))
    smaller = [(Text("Choose Quick Earth or a smaller region."), peak // 2)] if tier == "full" else []
    return cost(peak, seconds, room=(int(room[0]), int(room[1])), smaller=smaller,
                fallback=Text("Choose Quick Earth or a smaller region, or free some memory."))


def description(row: Mapping[str, Any]) -> str:
    """The world name Create gives the region: "Real Earth: Europe"."""
    return f"Real Earth: {row['name']}"
