"""Author-supplied tectonic inputs: lock the intention, solve the consequences.

Atlas already had four ways for an author to influence terrain, and none of
them was this one:

    Brief ``must_have`` / ``avoid``   soft, scored during seed search
    Sculpt ``elevation_nudges``       applied *after* tectonics, then recascaded
    Terrain import                    replaces terrain wholesale
    Deep-time era promotion           replaces terrain wholesale

The gap is the middle of that table. "There is an ocean here, these two plates
converge along this margin, this shield is ancient — now solve everything
downstream." Scoring a seed until it happens to comply is not the same thing,
and overwriting the finished terrain throws the simulation away.

This module is the *input* half of that idea, and deliberately only the input
half. An author names plate seeds, craton nuclei and drift directions; the
existing tectonic solver then classifies boundaries, raises orogens, opens
rifts, and every downstream stage — climate, hydrology, biomes, civilisation —
runs unchanged on the result. There is no constraint solver here and no
attempt to guarantee an outcome.

Two honest limits, both reported rather than hidden:

* **Cratons are placed, not sized.** The whole craton inventory is rescaled so
  continental crust covers ``continental_crust_fraction`` of the globe. An
  author's radius is therefore a *relative* intention; `applied_scale` in the
  report says what it became.
* **A partial specification is normal.** Naming three plates on a
  sixteen-plate world fills the remaining thirteen procedurally. The author
  constrains what they care about and the generator does the rest.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, Mapping

import numpy as np

from . import annotations as anno

SCHEMA_VERSION = 1

#: An author cannot specify more seeds than the world has slots; these are the
#: outer bounds, and `n_plates` / `n_cratons` bound it further per world.
MAX_PLATES = 64
MAX_CRATONS = 64

#: A craton nucleus smaller than this cannot survive the global rescale as
#: anything an author would recognise; larger than this is a supercontinent
#: in one lobe.
MIN_CRATON_RADIUS_KM = 150.0
MAX_CRATON_RADIUS_KM = 6000.0

#: Multiplier on the plate speed drawn for an unconstrained plate.
MIN_SPEED_SCALE = 0.1
MAX_SPEED_SCALE = 4.0


def seed_xyz(lat_deg: float, lon_deg: float) -> np.ndarray:
    """Unit vector for a latitude/longitude, in the grid's own convention."""
    lat = math.radians(float(lat_deg))
    lon = math.radians(float(lon_deg))
    return np.array([math.cos(lat) * math.cos(lon),
                     math.cos(lat) * math.sin(lon),
                     math.sin(lat)], dtype=float)


def bearing_vector(lat_deg: float, lon_deg: float,
                   bearing_deg: float) -> np.ndarray:
    """A unit tangent at (lat, lon) pointing along a compass bearing.

    Zero is north, ninety is east — the convention an author reading a map
    expects, not the mathematical one.
    """
    position = seed_xyz(lat_deg, lon_deg)
    lat = math.radians(float(lat_deg))
    lon = math.radians(float(lon_deg))
    east = np.array([-math.sin(lon), math.cos(lon), 0.0])
    north = np.array([-math.sin(lat) * math.cos(lon),
                      -math.sin(lat) * math.sin(lon),
                      math.cos(lat)])
    bearing = math.radians(float(bearing_deg))
    tangent = north * math.cos(bearing) + east * math.sin(bearing)
    # At a pole the east/north frame degenerates; any tangent will do.
    norm = float(np.linalg.norm(tangent))
    if norm < 1e-9:
        tangent = np.cross(position, np.array([0.0, 0.0, 1.0]))
        norm = float(np.linalg.norm(tangent))
    return tangent / max(norm, 1e-12)


def _normalise_plate(value: Mapping[str, Any]) -> Dict[str, Any]:
    plate = {
        "id": anno.text(value.get("id"), 80) or anno.identifier("plate"),
        "name": anno.text(value.get("name"), 80),
        "lat": anno.latitude(value.get("lat")),
        "lon": anno.longitude(value.get("lon")),
        "continental": None,
        "drift_bearing_deg": None,
        "speed_scale": 1.0,
    }
    if value.get("continental") is not None:
        plate["continental"] = bool(value.get("continental"))
    if value.get("drift_bearing_deg") is not None:
        plate["drift_bearing_deg"] = round(
            anno.number(value["drift_bearing_deg"], -1.0e6, 1.0e6,
                        "drift bearing") % 360.0, 3)
    if value.get("speed_scale") is not None:
        plate["speed_scale"] = round(
            anno.number(value["speed_scale"], MIN_SPEED_SCALE,
                        MAX_SPEED_SCALE, "speed scale"), 4)
    return plate


def _normalise_craton(value: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": anno.text(value.get("id"), 80) or anno.identifier("craton"),
        "name": anno.text(value.get("name"), 80),
        "lat": anno.latitude(value.get("lat")),
        "lon": anno.longitude(value.get("lon")),
        "radius_km": round(anno.number(
            value.get("radius_km") if value.get("radius_km") is not None
            else 1400.0,
            MIN_CRATON_RADIUS_KM, MAX_CRATON_RADIUS_KM, "craton radius"), 1),
    }


def normalise(document: Any) -> Dict[str, Any]:
    """Validate an intent document, dropping records it cannot read.

    A malformed plate loses itself, not the whole document — the same rule
    every other author-data surface in Atlas follows.
    """
    document = document if isinstance(document, Mapping) else {}
    plates, skipped_plates = anno.normalise_all(
        document.get("plates"), _normalise_plate)
    cratons, skipped_cratons = anno.normalise_all(
        document.get("cratons"), _normalise_craton)
    return {
        "schema_version": SCHEMA_VERSION,
        "name": anno.text(document.get("name"), 120),
        "notes": anno.text(document.get("notes"), 2000),
        # Atlas normally rotates the finished map so its seam falls in open
        # water. That slides every longitude — a shield pinned at 34W came
        # out at 20E — which defeats the entire point of placing things by
        # hand. An intent therefore holds the author's frame by default, and
        # an author who would rather have a tidy seam can opt back in.
        "recenter_seam": bool(document.get("recenter_seam", False)),
        "plates": plates[:MAX_PLATES],
        "cratons": cratons[:MAX_CRATONS],
        "skipped_records": skipped_plates + skipped_cratons,
    }


def load_intent(path: str, base_dir: str = None) -> Dict[str, Any] | None:
    """Read and validate an intent file, or None when there is nothing to read.

    An unreadable or empty file returns None rather than raising: a missing
    intent means "generate normally", which is the overwhelmingly common case
    and must never be able to fail a run.
    """
    path = str(path or "").strip()
    if not path:
        return None
    candidate = path
    if not os.path.isabs(candidate) and base_dir:
        joined = os.path.join(str(base_dir), candidate)
        if os.path.isfile(joined):
            candidate = joined
    try:
        with open(candidate, "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError):
        return None
    intent = normalise(document)
    if not intent["plates"] and not intent["cratons"]:
        return None
    return intent


def is_empty(intent: Mapping[str, Any] | None) -> bool:
    """True when an intent asks for nothing and generation is unaffected."""
    if not intent:
        return True
    return not (intent.get("plates") or intent.get("cratons"))


def describe(intent: Mapping[str, Any] | None) -> str:
    """One line naming what the author pinned, for the run log and dossier."""
    if is_empty(intent):
        return ""
    plates = intent.get("plates") or []
    cratons = intent.get("cratons") or []
    parts = []
    if plates:
        directed = sum(1 for row in plates
                       if row.get("drift_bearing_deg") is not None)
        detail = f" ({directed} with a set drift)" if directed else ""
        parts.append(f"{len(plates)} plate seed"
                     f"{'' if len(plates) == 1 else 's'}{detail}")
    if cratons:
        parts.append(f"{len(cratons)} craton nucle"
                     f"{'us' if len(cratons) == 1 else 'i'}")
    skipped = int(intent.get("skipped_records") or 0)
    tail = (f"; {skipped} unreadable record"
            f"{'' if skipped == 1 else 's'} skipped") if skipped else ""
    label = intent.get("name") or "Author tectonic intent"
    return f"{label}: {', '.join(parts)} pinned{tail}."
