"""Author-supplied tectonic inputs: lock the intention, solve the consequences.

CartoVox already had four ways for an author to influence terrain, and none of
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
from typing import Any, Dict, Mapping, Sequence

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

MAX_MARGINS = 64
MAX_HOTSPOTS = 32

#: What an author can ask a margin between two plates to be, and which
#: boundary classes the existing solver would have to produce to satisfy it.
#: CartoVox does not place boundaries; it classifies them from plate motion. So a
#: margin request is a request about *motion*, and whether it was granted is
#: something only the finished world can answer.
MARGIN_KINDS: Dict[str, Dict[str, Any]] = {
    "converge": {
        "label": "Converge",
        "note": "The two plates drive into each other: collision, subduction "
                "or an island arc, depending on what crust each carries.",
        "boundaries": ("collide", "subduct", "arc"),
    },
    "diverge": {
        "label": "Diverge",
        "note": "The two plates pull apart: a continental rift, or a "
                "spreading ridge once there is ocean between them.",
        "boundaries": ("rift", "ridge"),
    },
    "transform": {
        "label": "Slide past",
        "note": "The two plates move along the margin in opposite senses.",
        "boundaries": ("transform",),
    },
}

#: Beyond this, a plate's resolved drift is far enough from what one of its
#: margins asked for that the request should be called unmet rather than
#: approximated.
MARGIN_TOLERANCE_DEG = 45.0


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


def initial_bearing(lat_a: float, lon_a: float,
                    lat_b: float, lon_b: float) -> float:
    """The compass bearing at A of the great circle running to B.

    Zero is north, ninety is east. Great-circle bearings change along the
    route, so this is the bearing *at A* — which is exactly what a plate seed
    at A needs in order to set off towards B.
    """
    phi_a, phi_b = math.radians(float(lat_a)), math.radians(float(lat_b))
    delta = math.radians(float(lon_b) - float(lon_a))
    y = math.sin(delta) * math.cos(phi_b)
    x = (math.cos(phi_a) * math.sin(phi_b)
         - math.sin(phi_a) * math.cos(phi_b) * math.cos(delta))
    if abs(y) < 1e-12 and abs(x) < 1e-12:
        return 0.0
    return math.degrees(math.atan2(y, x)) % 360.0


def _bearing_delta(a: float, b: float) -> float:
    """Smallest angle between two bearings, in degrees."""
    return abs((float(a) - float(b) + 180.0) % 360.0 - 180.0)


def _normalise_margin(value: Mapping[str, Any]) -> Dict[str, Any]:
    between = value.get("between")
    if not isinstance(between, (list, tuple)) or len(between) != 2:
        raise ValueError("a margin names exactly two plates")
    first = anno.text(between[0], 80)
    second = anno.text(between[1], 80)
    if not first or not second or first == second:
        raise ValueError("a margin needs two different plates")
    kind = str(value.get("kind") or "").strip().lower()
    if kind not in MARGIN_KINDS:
        raise ValueError(f"unknown margin kind: {value.get('kind')!r}")
    return {
        "id": anno.text(value.get("id"), 80) or anno.identifier("margin"),
        "name": anno.text(value.get("name"), 80),
        "between": [first, second],
        "kind": kind,
    }


def _normalise_hotspot(value: Mapping[str, Any]) -> Dict[str, Any]:
    hotspot = {
        "id": anno.text(value.get("id"), 80) or anno.identifier("hotspot"),
        "name": anno.text(value.get("name"), 80),
        "lat": anno.latitude(value.get("lat")),
        "lon": anno.longitude(value.get("lon")),
        "chain_length": None,
    }
    if value.get("chain_length") is not None:
        hotspot["chain_length"] = int(anno.number(
            value["chain_length"], 1, 24, "hotspot chain length"))
    return hotspot


def _normalise_plate(value: Mapping[str, Any]) -> Dict[str, Any]:
    plate = {
        "id": anno.text(value.get("id"), 80) or anno.identifier("plate"),
        "name": anno.text(value.get("name"), 80),
        "lat": anno.latitude(value.get("lat")),
        "lon": anno.longitude(value.get("lon")),
        "continental": None,
        "drift_bearing_deg": None,
        "speed_scale": 1.0,
        # An author who set the bearing themselves has said it outright, and
        # a margin request must not quietly overrule them.
        "bearing_is_authored": False,
        "locked": bool(value.get("locked", False)),
    }
    if value.get("continental") is not None:
        plate["continental"] = bool(value.get("continental"))
    if value.get("drift_bearing_deg") is not None:
        plate["drift_bearing_deg"] = round(
            anno.number(value["drift_bearing_deg"], -1.0e6, 1.0e6,
                        "drift bearing") % 360.0, 3)
        plate["bearing_is_authored"] = True
    if value.get("speed_scale") is not None:
        plate["speed_scale"] = round(
            anno.number(value["speed_scale"], MIN_SPEED_SCALE,
                        MAX_SPEED_SCALE, "speed scale"), 4)
    if value.get("speed_cm_yr") is not None and value.get("speed_cm_yr") != "":
        # A speed drawn as an arrow, in cm/yr at the plate's seed: it sets
        # the rate outright, where a speed scale multiplies a drawn one.
        from .plate_motion import MAX_SPEED_CM_YR, MIN_SPEED_CM_YR
        plate["speed_cm_yr"] = round(anno.number(
            value["speed_cm_yr"], MIN_SPEED_CM_YR, MAX_SPEED_CM_YR, "plate speed"), 2)
    if value.get("guide_region") is not None:
        # One region of an imported plate map, by its id there: the map
        # gives the plate its shape, this record only its motion.
        plate["guide_region"] = int(anno.number(
            value["guide_region"], 0, MAX_PLATES - 1, "plate map region"))
    return plate


def guide_compatible(intent: Mapping[str, Any] | None) -> bool:
    """Whether an intent can ride with an imported plate map.

    The map draws every plate it covers, so the only plates an intent may
    name beside it are the map's own regions, given a motion; a free seed or
    an ancient shield would place what the map already placed.
    """
    if not intent:
        return True
    plates = intent.get("plates") or []
    return (not intent.get("cratons")
            and all(plate.get("guide_region") is not None for plate in plates))


def resolve_margins(plates: Sequence[Mapping[str, Any]],
                    margins: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Turn requested margins into drift bearings, and say where they clash.

    This is arithmetic on a sphere, not a constraint solver. For each margin,
    the bearing from one seed towards the other is what "converge" means, its
    reverse is "diverge", and its perpendicular is "slide past". A plate named
    in several margins gets the *sum* of what they asked for, and every margin
    is then told how far the answer sits from its own request.

    Summing rather than choosing is the honest resolution: an author who asks
    one plate to converge east and diverge west has asked for two things, and
    picking one silently would hide that. The residual angle is reported per
    margin so the disagreement is visible before the world is built.
    """
    by_id = {plate["id"]: plate for plate in plates}
    wanted: Dict[str, list] = {}
    requests: list = []
    problems: list = []

    for margin in margins:
        first, second = margin["between"]
        if first not in by_id or second not in by_id:
            missing = [name for name in (first, second) if name not in by_id]
            problems.append({
                "margin": margin["id"], "kind": margin["kind"],
                "severity": "impossible",
                "message": (f"{margin.get('name') or margin['id']} names "
                            f"{' and '.join(missing)}, which "
                            f"{'is' if len(missing) == 1 else 'are'} not a "
                            "plate in this intent."),
                "remedy": "Place that plate seed, or remove the margin.",
            })
            continue
        a, b = by_id[first], by_id[second]
        towards = initial_bearing(a["lat"], a["lon"], b["lat"], b["lon"])
        back = initial_bearing(b["lat"], b["lon"], a["lat"], a["lon"])
        if margin["kind"] == "converge":
            pair = (towards, back)
        elif margin["kind"] == "diverge":
            pair = ((towards + 180.0) % 360.0, (back + 180.0) % 360.0)
        else:
            # Along the margin, in opposite senses. The margin runs across the
            # line joining the seeds, so both plates turn ninety degrees from
            # it — which sends them in opposite directions along it.
            pair = ((towards + 90.0) % 360.0, (back + 90.0) % 360.0)
        label = margin.get("name") or margin["id"]
        for plate_id, bearing in zip((first, second), pair):
            wanted.setdefault(plate_id, []).append(bearing)
            requests.append({"margin": margin["id"], "margin_name": label,
                             "plate": plate_id, "kind": margin["kind"],
                             "bearing": bearing})

    resolved: Dict[str, float] = {}
    for plate_id, bearings in wanted.items():
        plate = by_id[plate_id]
        if plate.get("bearing_is_authored"):
            resolved[plate_id] = float(plate["drift_bearing_deg"])
            continue
        east = sum(math.sin(math.radians(value)) for value in bearings)
        north = sum(math.cos(math.radians(value)) for value in bearings)
        if abs(east) < 1e-9 and abs(north) < 1e-9:
            # Exactly opposed requests cancel; there is no direction that
            # answers both, and inventing one would be a fiction.
            problems.append({
                "margin": "", "plate": plate_id, "severity": "impossible",
                "message": (f"The margins on {plate.get('name') or plate_id} "
                            "ask it to drift in exactly opposite directions, "
                            "which cancels to no motion at all."),
                "remedy": "Drop one of them, or set that plate's bearing by hand.",
            })
            continue
        resolved[plate_id] = math.degrees(math.atan2(east, north)) % 360.0

    for request in requests:
        answer = resolved.get(request["plate"])
        if answer is None:
            continue
        delta = _bearing_delta(request["bearing"], answer)
        request["resolved_bearing"] = round(answer, 3)
        request["off_by_deg"] = round(delta, 1)
        if delta > MARGIN_TOLERANCE_DEG:
            plate = by_id[request["plate"]]
            reason = ("that plate's bearing was set by hand"
                      if plate.get("bearing_is_authored")
                      else "its other margins pull it elsewhere")
            problems.append({
                "margin": request["margin"], "plate": request["plate"],
                "kind": request["kind"], "severity": "compromised",
                "off_by_deg": round(delta, 1),
                # Named, not "this margin": an author with two clashing
                # margins would otherwise read the same sentence twice and
                # have no way to tell which one either line was about.
                "message": (f"{request['margin_name']}: "
                            f"{plate.get('name') or request['plate']} ends up "
                            f"{delta:.0f}° from what this margin asked for, "
                            f"because {reason}."),
                "remedy": ("Move one of the seeds, change the margin, or "
                           "accept the compromise."),
            })

    return {"bearings": {key: round(value, 3) for key, value in resolved.items()},
            "requests": requests, "problems": problems}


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
        "locked": bool(value.get("locked", False)),
    }


def normalise(document: Any) -> Dict[str, Any]:
    """Validate an intent document, dropping records it cannot read.

    A malformed plate loses itself, not the whole document — the same rule
    every other author-data surface in CartoVox follows.
    """
    document = document if isinstance(document, Mapping) else {}
    plates, skipped_plates = anno.normalise_all(
        document.get("plates"), _normalise_plate)
    cratons, skipped_cratons = anno.normalise_all(
        document.get("cratons"), _normalise_craton)
    margins, skipped_margins = anno.normalise_all(
        document.get("margins"), _normalise_margin)
    hotspots, skipped_hotspots = anno.normalise_all(
        document.get("hotspots"), _normalise_hotspot)
    plates = plates[:MAX_PLATES]
    margins = margins[:MAX_MARGINS]

    # Derived here rather than in the solver, so every path that reads an
    # intent — the studio's check, the run, the audit afterwards — sees the
    # same bearings and the same disagreements.
    margin_report = resolve_margins(plates, margins)
    for plate in plates:
        derived = margin_report["bearings"].get(plate["id"])
        if derived is not None and not plate["bearing_is_authored"]:
            plate["drift_bearing_deg"] = derived
            plate["bearing_from_margins"] = True

    return {
        "schema_version": SCHEMA_VERSION,
        "name": anno.text(document.get("name"), 120),
        "notes": anno.text(document.get("notes"), 2000),
        # CartoVox normally rotates the finished map so its seam falls in open
        # water. That slides every longitude — a shield pinned at 34W came
        # out at 20E — which defeats the entire point of placing things by
        # hand. An intent therefore holds the author's frame by default, and
        # an author who would rather have a tidy seam can opt back in.
        "recenter_seam": bool(document.get("recenter_seam", False)),
        "plates": plates,
        "cratons": cratons[:MAX_CRATONS],
        "margins": margins,
        "hotspots": hotspots[:MAX_HOTSPOTS],
        "margin_report": margin_report,
        "skipped_records": (skipped_plates + skipped_cratons
                            + skipped_margins + skipped_hotspots),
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


def region_names(world_dir: str) -> Dict[int, str]:
    """The names an author gave an imported plate map's regions, by plate id.

    A plate map's region keeps its id as the world's plate id, so the plate
    legend and the cell reading can say "Western" where they said "Plate 8".
    """
    intent = load_intent(os.path.join(str(world_dir), "tectonic_intent.json"))
    return {int(plate["guide_region"]): plate["name"]
            for plate in (intent or {}).get("plates") or []
            if plate.get("guide_region") is not None and plate.get("name")}


def is_empty(intent: Mapping[str, Any] | None) -> bool:
    """True when an intent asks for nothing and generation is unaffected."""
    if not intent:
        return True
    return not (intent.get("plates") or intent.get("cratons")
                or intent.get("hotspots"))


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
        noun = ("plate map region" if all(row.get("guide_region") is not None
                                          for row in plates) else "plate seed")
        parts.append(f"{len(plates)} {noun}"
                     f"{'' if len(plates) == 1 else 's'}{detail}")
    if cratons:
        parts.append(f"{len(cratons)} craton nucle"
                     f"{'us' if len(cratons) == 1 else 'i'}")
    margins = intent.get("margins") or []
    if margins:
        parts.append(f"{len(margins)} margin"
                     f"{'' if len(margins) == 1 else 's'}")
    hotspots = intent.get("hotspots") or []
    if hotspots:
        parts.append(f"{len(hotspots)} hotspot"
                     f"{'' if len(hotspots) == 1 else 's'}")
    problems = (intent.get("margin_report") or {}).get("problems") or []
    clash = (f"; {len(problems)} request"
             f"{'' if len(problems) == 1 else 's'} could not be met as asked"
             ) if problems else ""
    skipped = int(intent.get("skipped_records") or 0)
    tail = (f"; {skipped} unreadable record"
            f"{'' if skipped == 1 else 's'} skipped") if skipped else ""
    label = intent.get("name") or "Author tectonic intent"
    return f"{label}: {', '.join(parts)} pinned{clash}{tail}."
