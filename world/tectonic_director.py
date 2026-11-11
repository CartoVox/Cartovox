"""The Tectonic Director: constrain the causes, then read what happened.

What this is, and what it deliberately is not
---------------------------------------------

Authors following GPlates or Artifexian-style methods want to constrain
*causes* — where the ancient shields are, which margins close, where a plume
sits — rather than paint the result after the simulation has finished. S5 built
the input half of that. This module is the other half: the part that says
whether the world CartoVox built actually did what was asked.

**There is no constraint solver here, and one must not be smuggled in.** CartoVox
does not place plate boundaries; it classifies them from plate motion. So a
request like "these two converge" is a request about motion, resolved by
arithmetic in `tectonic_intent.resolve_margins`, and whether it was *granted*
is a question only the finished planet can answer. This module asks it.

The conflict report
-------------------

Every audit is a measurement of the saved fields, never a restatement of the
request:

* a **craton** is satisfied when there is continental crust where it was
  pinned, and the elevation there says how much;
* a **plate seed** is satisfied when the cell it was pinned at belongs to that
  plate — the noise-warped Voronoi can and does take a seed's own cell;
* a **margin** is satisfied when the boundary CartoVox classified between those
  two plates is one the requested kind implies, and the report names what it
  got instead when it is not — including the case where the two plates never
  touch at all;
* a **hotspot** is satisfied when there is a volcanic edifice near its root.

An unmet request is not a failure of the author or of the model. It is the
information that makes the next attempt better, which is why every finding
carries what was measured and what to change.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .tectonic_intent import MARGIN_KINDS, is_empty, normalise

SCHEMA_VERSION = 1

INTENT_FILENAME = "tectonic_intent.json"

#: The solver's own boundary codes, named. `tectonics.py` defines these as
#: ``NONE, COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM = range(7)``.
BOUNDARY_NAMES: Tuple[str, ...] = (
    "none", "collide", "subduct", "arc", "rift", "ridge", "transform")

#: A margin is judged over the cells where the two plates actually meet. Fewer
#: than this and the contact is a corner rather than a margin, and calling it
#: satisfied or not would be reading noise.
MIN_CONTACT_CELLS = 6

VERDICTS = ("satisfied", "compromised", "impossible")


# ---------------------------------------------------------------------------
# Staging, for the UI
# ---------------------------------------------------------------------------

#: The six stages the item itself sets out, in order. Held here rather than in
#: the markup so the desktop shell and the web client offer the same thing and
#: a stage naming a control that does not exist fails a test rather than a user.
STAGES: Tuple[Dict[str, Any], ...] = (
    {"id": "cratons", "step": 1, "label": "Ancient shields",
     "what": "Place craton nuclei — the oldest continental crust.",
     "honest_limit": "The oldest crust. Placed, not sized: crust is rescaled "
                     "to the target share."},
    {"id": "plates", "step": 2, "label": "Plate seeds",
     "what": "Place the plates you care about. The rest are filled in.",
     "honest_limit": "A seed sets where a plate starts, not where it ends."},
    {"id": "margins", "step": 3, "label": "Margins",
     "what": "Say which pairs of plates converge, diverge or slide past.",
     "honest_limit": "A margin sets both plates' drift; the boundary is "
                     "checked after the run."},
    {"id": "hotspots", "step": 4, "label": "Hotspots",
     "what": "Pin mantle plumes. Their tracks follow the plate above them.",
     "honest_limit": "Track direction and age follow the plate's motion."},
    {"id": "motion", "step": 5, "label": "Motion and locks",
     "what": "Override a plate's drift bearing or speed by hand, and lock "
             "what must not move.",
     "honest_limit": "A bearing set by hand overrules margins naming that "
                     "plate."},
    {"id": "audit", "step": 6, "label": "Conflict report",
     "what": "Build the world, then read which constraints were met.",
     "honest_limit": "Measured from the finished world, not the request."},
)

STAGE_IDS = tuple(stage["id"] for stage in STAGES)


def catalog() -> Dict[str, Any]:
    """Everything the UI needs to offer the Director, with no world in it."""
    return {
        "stages": [dict(stage) for stage in STAGES],
        "margin_kinds": [
            {"id": key, **{name: (list(value) if isinstance(value, tuple) else value)
                           for name, value in entry.items()}}
            for key, entry in MARGIN_KINDS.items()
        ],
        "verdicts": list(VERDICTS),
        "boundary_names": list(BOUNDARY_NAMES),
        "note": "Sets where the tectonic solver starts, not the terrain.",
    }


# ---------------------------------------------------------------------------
# Reading the finished world
# ---------------------------------------------------------------------------

def _finding(subject: str, subject_id: str, verdict: str, message: str,
             remedy: str = "", measured: Optional[Mapping[str, Any]] = None
             ) -> Dict[str, Any]:
    if verdict not in VERDICTS:
        raise ValueError(f"unknown verdict: {verdict}")
    finding = {"subject": subject, "id": subject_id, "verdict": verdict,
               "message": message}
    if remedy:
        finding["remedy"] = remedy
    if measured:
        finding["measured"] = dict(measured)
    return finding


def _cell_of(latitude: float, longitude: float, rows: int, columns: int
             ) -> Tuple[int, int]:
    row = min(rows - 1, max(0, int((90.0 - float(latitude)) / 180.0 * rows)))
    column = int((float(longitude) + 180.0) / 360.0 * columns) % columns
    return row, column


def _contact(plate_id: np.ndarray, first: int, second: int) -> np.ndarray:
    """Cells of `first` that touch `second`, wrapping in longitude."""
    mine = plate_id == first
    theirs = plate_id == second
    neighbour = np.zeros_like(theirs)
    for shift, axis in ((1, 1), (-1, 1)):
        neighbour |= np.roll(theirs, shift, axis=axis)
    for shift in (1, -1):
        rolled = np.roll(theirs, shift, axis=0)
        # Latitude does not wrap: the row that came round the pole is not a
        # neighbour, so it is dropped rather than counted.
        if shift == 1:
            rolled[0] = False
        else:
            rolled[-1] = False
        neighbour |= rolled
    return mine & neighbour


def audit(world_dir: str, intent: Optional[Mapping[str, Any]] = None
          ) -> Dict[str, Any]:
    """Compare what the author asked for against what the planet did.

    Reads the saved fields. Raises FileNotFoundError when there is nothing to
    read for a directed world. Every world includes its saved tectonic evidence;
    an undirected world has no constraint findings to add to that evidence.
    """
    if intent is None:
        path = os.path.join(world_dir, INTENT_FILENAME)
        try:
            with open(path, encoding="utf-8") as handle:
                intent = normalise(json.load(handle))
        except (OSError, ValueError):
            intent = None

    tectonics = saved_tectonics(world_dir)
    if is_empty(intent):
        return {
            "schema_version": SCHEMA_VERSION,
            "directed": False,
            "summary": "This world was not directed by an authored brief.",
            "tectonics": tectonics,
            "counts": {verdict: 0 for verdict in VERDICTS},
            "findings": [],
        }

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(
            "world_data.npz is required to audit a directed world")

    with np.load(data_path, allow_pickle=False) as data:
        elevation = np.asarray(data["elevation"], dtype=float)
        plate_id = (np.asarray(data["plate_id"], dtype=np.int64)
                    if "plate_id" in data.files else None)
        continental = (np.asarray(data["continental_crust"], dtype=bool)
                       if "continental_crust" in data.files else None)
        boundary = (np.asarray(data["boundary_type"], dtype=np.int64)
                    if "boundary_type" in data.files else None)
    rows, columns = elevation.shape

    findings: List[Dict[str, Any]] = []
    findings += _audit_cratons(intent, elevation, continental, rows, columns)
    findings += _audit_plates(intent, plate_id, rows, columns)
    findings += _audit_margins(intent, plate_id, boundary)
    findings += _audit_hotspots(intent, elevation, rows, columns)
    # The author's own requests can disagree before a world is ever built, and
    # those are already known; carrying them here keeps one report rather than
    # two places to look.
    #
    # A request can be overruled and the outcome still arrive — the drift a
    # margin implies is not the only road to a convergent boundary. Reporting
    # "your instruction was not followed" beside "and the margin converged
    # anyway" without reconciling them would read as a contradiction, so the
    # outcome is allowed to settle the question and the instruction becomes
    # information about *how* rather than *whether*.
    outcome = {finding["id"]: finding["verdict"]
               for finding in findings if finding["subject"] == "margin"}
    for problem in (intent.get("margin_report") or {}).get("problems") or []:
        margin_id = problem.get("margin") or ""
        verdict = problem.get("severity", "compromised")
        message = problem["message"]
        remedy = problem.get("remedy", "")
        if outcome.get(margin_id) == "impossible":
            # The outcome finding already says the stronger thing, with a
            # better remedy. How far off the bearing was does not matter when
            # the two plates never met at all.
            continue
        if outcome.get(margin_id) == "satisfied":
            verdict = "satisfied"
            message += (" The margin came out as asked regardless — the drift "
                        "a margin implies is not the only route to that "
                        "boundary.")
            remedy = ""
        findings.append(_finding(
            "request", margin_id or problem.get("plate") or "",
            verdict, message, remedy))

    # Worst first. VERDICTS runs best-to-worst, so its own index is the rank
    # and the reversal that used to be here put every failure at the bottom of
    # a report whose whole job is to surface failures.
    order = {verdict: index for index, verdict in enumerate(VERDICTS)}
    findings.sort(key=lambda item: order.get(item["verdict"], 0), reverse=True)
    counts = {verdict: sum(1 for item in findings if item["verdict"] == verdict)
              for verdict in VERDICTS}
    return {
        "schema_version": SCHEMA_VERSION,
        "directed": True,
        "tectonics": tectonics,
        "name": intent.get("name") or "Author tectonic intent",
        "counts": counts,
        "summary": _summarise(counts),
        "findings": findings,
    }


def saved_tectonics(world_dir: str) -> Dict[str, Any]:
    """Expose the generator's saved evidence, including undirected worlds.

    Older worlds can lack the provenance sidecar. In that case report only
    plate IDs and boundary counts actually present in their numeric archive.
    Never reconstruct random motions from today's generator or its defaults.
    """
    def read(name):
        try:
            with open(os.path.join(world_dir, name), encoding="utf-8") as stream:
                value = json.load(stream)
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    provenance = read("tectonic_provenance.json")
    config = read("world_config.json")
    report = {
        "source": "provenance" if provenance else "saved_fields",
        "model_scope": provenance.get("model_scope", {}),
        **({"tectonic_guide": provenance["tectonic_guide"]} if provenance.get("tectonic_guide") else {}),
        "plate_motion": provenance.get("plate_motion", {}),
        "plates": provenance.get("plates", []),
        "boundaries": provenance.get("boundaries", []),
        "settings": {key: config[key] for key in (
            "seed", "n_plates", "n_cratons", "n_hotspots") if key in config},
        "map_available": os.path.isfile(os.path.join(world_dir, "04_tectonics.png")),
    }
    path = os.path.join(world_dir, "world_data.npz")
    if not provenance and os.path.isfile(path):
        with np.load(path, allow_pickle=False) as data:
            if "plate_id" in data.files:
                ids = np.unique(data["plate_id"])
                report["plates"] = [{"id": int(value)} for value in ids if value >= 0]
            if "boundary_type" in data.files:
                codes, counts = np.unique(data["boundary_type"], return_counts=True)
                report["boundaries"] = [
                    {"code": int(code), "type": BOUNDARY_NAMES[int(code)],
                     "cells": int(count)}
                    for code, count in zip(codes, counts)
                    if 0 < code < len(BOUNDARY_NAMES)]
    report["available"] = bool(provenance or report["plates"] or report["boundaries"])
    _disc_plates(world_dir, report)
    return report


def _disc_plates(world_dir: str, report: Dict[str, Any]) -> None:
    """On a disc world, each plate's size and continental crust as the
    disc's own map holds them inside its rim (world/disc_worlds.py
    ``disc_map``), not its hidden globe's whole plate; a plate wholly past
    the rim is left out and counted. In place; a globe's are untouched."""
    from .disc_worlds import disc_map
    plane = disc_map(world_dir, ("plate_id", "continental_crust"))
    if plane is None or not report.get("plates"):
        return
    inside = plane["inside"]
    plate = np.asarray(plane["fields"]["plate_id"], dtype=np.int64)[inside]
    crust = np.asarray(plane["fields"]["continental_crust"], dtype=float)[inside]
    cell_km2 = plane["cell_km"] ** 2
    cells = np.bincount(np.maximum(plate, 0), weights=(plate >= 0).astype(float))
    continental = np.bincount(np.maximum(plate, 0), weights=np.where(plate >= 0, crust, 0.0))
    kept = []
    for row in report["plates"]:
        number = int(row.get("id", -1))
        count = float(cells[number]) if 0 <= number < cells.size else 0.0
        if count <= 0.0:
            continue
        kept.append({**row, "area_mkm2": round(count * cell_km2 / 1.0e6, 3),
                     "planet_area_share": round(count / max(int(inside.sum()), 1), 5),
                     "continental_crust_share": round(float(continental[number]) / count, 3)})
    report["disc_map"] = {"km_per_cell": round(plane["cell_km"], 2),
                          "plates_past_rim": len(report["plates"]) - len(kept)}
    report["plates"] = kept


def _summarise(counts: Mapping[str, int]) -> str:
    total = sum(counts.values())
    if not total:
        return "This intent asked for nothing that could be checked."
    if counts["impossible"] == 0 and counts["compromised"] == 0:
        return (f"All {total} constraint{'' if total == 1 else 's'} were met.")
    parts = []
    if counts["satisfied"]:
        parts.append(f"{counts['satisfied']} met")
    if counts["compromised"]:
        parts.append(f"{counts['compromised']} compromised")
    if counts["impossible"]:
        parts.append(f"{counts['impossible']} not met at all")
    return (f"{', '.join(parts)}. An unmet constraint is not a fault — it is "
            "what to change before the next attempt.")


def _audit_cratons(intent, elevation, continental, rows, columns):
    findings = []
    for craton in intent.get("cratons") or []:
        row, column = _cell_of(craton["lat"], craton["lon"], rows, columns)
        height = float(elevation[row, column])
        is_continental = (bool(continental[row, column])
                          if continental is not None else height > 0.0)
        label = craton.get("name") or craton["id"]
        measured = {"elevation_m": round(height, 1),
                    "continental_crust": is_continental}
        if is_continental and height > 0.0:
            findings.append(_finding(
                "craton", craton["id"], "satisfied",
                f"{label} sits on continental crust {height:.0f} m above the "
                "datum.", measured=measured))
        elif is_continental:
            findings.append(_finding(
                "craton", craton["id"], "compromised",
                f"{label} is on continental crust, but it is {abs(height):.0f} m "
                "below sea level — a submerged shelf rather than a shield.",
                "Raise the world's land fraction, or move it inland of the "
                "coast the run produced.", measured))
        else:
            findings.append(_finding(
                "craton", craton["id"], "impossible",
                f"{label} came out on oceanic crust at {height:.0f} m. The "
                "craton inventory is rescaled to hit the world's continental "
                "fraction, and this nucleus lost that competition.",
                "Give it a larger radius, raise the land fraction, or drop a "
                "competing craton.", measured))
    return findings


def _audit_plates(intent, plate_id, rows, columns):
    findings = []
    if plate_id is None:
        return findings
    # Pinned plates take the low ids, in the order they were given. A plate
    # map's region was drawn, not seeded, so there is no seed to audit.
    for index, plate in enumerate(intent.get("plates") or []):
        if plate.get("guide_region") is not None:
            continue
        row, column = _cell_of(plate["lat"], plate["lon"], rows, columns)
        owner = int(plate_id[row, column])
        label = plate.get("name") or plate["id"]
        measured = {"expected_plate": index, "actual_plate": owner}
        if owner == index:
            findings.append(_finding(
                "plate", plate["id"], "satisfied",
                f"{label} owns the cell it was seeded at.", measured=measured))
        else:
            findings.append(_finding(
                "plate", plate["id"], "compromised",
                f"{label} was seeded here but plate {owner} owns the cell. "
                "Plate territory is a noise-warped Voronoi, so a seed near "
                "another seed can lose its own ground.",
                "Move it further from its neighbours, or accept that the "
                "plate exists slightly elsewhere.", measured))
    return findings


def _audit_margins(intent, plate_id, boundary):
    findings = []
    margins = intent.get("margins") or []
    if not margins:
        return findings
    if plate_id is None or boundary is None:
        for margin in margins:
            findings.append(_finding(
                "margin", margin["id"], "compromised",
                "This world saved no plate or boundary fields, so its margins "
                "cannot be checked.",
                "Re-simulate with the numeric archive enabled."))
        return findings

    # The solver's plate id: a plate map's region keeps its own.
    index_of = {plate["id"]: (index if plate.get("guide_region") is None
                              else int(plate["guide_region"]))
                for index, plate in enumerate(intent.get("plates") or [])}
    for margin in margins:
        first_id, second_id = margin["between"]
        label = margin.get("name") or margin["id"]
        wanted = MARGIN_KINDS[margin["kind"]]
        if first_id not in index_of or second_id not in index_of:
            findings.append(_finding(
                "margin", margin["id"], "impossible",
                f"{label} names a plate this intent does not place.",
                "Place both plate seeds, or remove the margin."))
            continue
        first, second = index_of[first_id], index_of[second_id]
        contact = _contact(plate_id, first, second)
        cells = int(contact.sum())
        if cells < MIN_CONTACT_CELLS:
            findings.append(_finding(
                "margin", margin["id"], "impossible",
                f"{label} cannot exist: those two plates never meet "
                f"({cells} touching cell{'' if cells == 1 else 's'}). Another "
                "plate grew between them.",
                "Move the two seeds closer, or remove the plate between them.",
                {"contact_cells": cells}))
            continue

        codes = boundary[contact]
        counts = np.bincount(np.clip(codes, 0, len(BOUNDARY_NAMES) - 1),
                             minlength=len(BOUNDARY_NAMES))
        classified = int(counts[1:].sum())
        share = {BOUNDARY_NAMES[code]: int(counts[code])
                 for code in range(1, len(BOUNDARY_NAMES)) if counts[code]}
        got = float(sum(counts[BOUNDARY_NAMES.index(name)]
                        for name in wanted["boundaries"]))
        fraction = got / max(classified, 1)
        dominant = (max(share, key=share.get) if share else "none")
        measured = {"contact_cells": cells, "classified_cells": classified,
                    "by_boundary": share,
                    "wanted_share": round(fraction, 3)}

        if classified == 0:
            findings.append(_finding(
                "margin", margin["id"], "impossible",
                f"{label}: those plates meet over {cells} cells but the solver "
                "classified no boundary there — their motions are too alike "
                "to register as anything.",
                "Increase the difference between their drift bearings, or "
                "raise one plate's speed.", measured))
        elif fraction >= 0.5:
            findings.append(_finding(
                "margin", margin["id"], "satisfied",
                f"{label} came out {wanted['label'].lower()}: "
                f"{fraction:.0%} of the classified boundary is "
                f"{' or '.join(wanted['boundaries'])}.", measured=measured))
        elif fraction >= 0.2:
            findings.append(_finding(
                "margin", margin["id"], "compromised",
                f"{label} is only partly {wanted['label'].lower()}: "
                f"{fraction:.0%} of the boundary matches, and most of it is "
                f"{dominant}.",
                "Nudge the two seeds so the margin between them runs across "
                "their motion rather than along it.", measured))
        else:
            findings.append(_finding(
                "margin", margin["id"], "impossible",
                f"{label} was asked to {margin['kind']}, and CartoVox classified "
                f"that boundary as {dominant} instead.",
                "The drift the margin implies was overruled — check whether "
                "this plate carries another margin, or a bearing set by hand.",
                measured))
    return findings


def _audit_hotspots(intent, elevation, rows, columns):
    findings = []
    for hotspot in intent.get("hotspots") or []:
        row, column = _cell_of(hotspot["lat"], hotspot["lon"], rows, columns)
        label = hotspot.get("name") or hotspot["id"]
        # A plume builds an edifice at its root; measure the local maximum
        # rather than the single cell, because the chain drifts off the root.
        window = elevation[max(0, row - 2):row + 3]
        window = np.concatenate(
            [window[:, column - 2:], window[:, :column + 3]], axis=1
        ) if column < 2 else window[:, column - 2:column + 3]
        peak = float(window.max()) if window.size else float(elevation[row, column])
        base = float(np.median(elevation[max(0, row - 8):row + 9]))
        relief = peak - base
        measured = {"peak_m": round(peak, 1), "surrounding_median_m": round(base, 1),
                    "relief_m": round(relief, 1)}
        if relief > 500.0:
            findings.append(_finding(
                "hotspot", hotspot["id"], "satisfied",
                f"{label} built {relief:.0f} m of edifice above the seafloor "
                "around it.", measured=measured))
        elif relief > 100.0:
            findings.append(_finding(
                "hotspot", hotspot["id"], "compromised",
                f"{label} raised only {relief:.0f} m — a swell rather than an "
                "island chain.",
                "Raise the world's volcanism, or move the plume under a "
                "faster-moving plate.", measured))
        else:
            findings.append(_finding(
                "hotspot", hotspot["id"], "impossible",
                f"{label} left no trace at its root ({relief:.0f} m of relief).",
                "This world may have fewer plumes than the intent pins; check "
                "the run's hotspot count.", measured))
    return findings


# ---------------------------------------------------------------------------
# Before the run
# ---------------------------------------------------------------------------

def preflight(document: Any, *, n_plates: int = 0, n_cratons: int = 0,
              n_hotspots: int = 0) -> Dict[str, Any]:
    """What this intent would do, and what it already cannot do.

    Answered before a world exists, from the request alone. The point is that
    an author should not have to run a ten-minute simulation to discover they
    pinned twenty plates on a sixteen-plate world.
    """
    intent = normalise(document if isinstance(document, Mapping) else {})
    problems = [dict(problem) for problem in
                ((intent.get("margin_report") or {}).get("problems") or [])]

    for kind, singular, plural, rows, slots in (
            ("plates", "plate seed", "plate seeds",
             intent.get("plates") or [], n_plates),
            ("cratons", "craton nucleus", "craton nuclei",
             intent.get("cratons") or [], n_cratons),
            ("hotspots", "hotspot", "hotspots",
             intent.get("hotspots") or [], n_hotspots)):
        if slots and len(rows) > slots:
            over = len(rows) - slots
            problems.append({
                "severity": "impossible",
                "message": (f"{len(rows)} {plural if len(rows) != 1 else singular} "
                            f"pinned but this world has only {slots} "
                            f"slot{'' if slots == 1 else 's'}; the last {over} "
                            "would be dropped."),
                "remedy": f"Remove {over}, or raise the world's count.",
                "subjects": [
                    {"kind": kind, "id": row["id"]}
                    for row in rows[-over:]
                ],
            })

    # Two seeds in the same cell is one plate, not two.
    seeds = [(plate["id"], plate["lat"], plate["lon"])
             for plate in intent.get("plates") or []
             if plate.get("guide_region") is None]
    for index, (first_id, lat_a, lon_a) in enumerate(seeds):
        for second_id, lat_b, lon_b in seeds[index + 1:]:
            separation = _degrees_apart(lat_a, lon_a, lat_b, lon_b)
            if separation < 3.0:
                problems.append({
                    "severity": "compromised",
                    "message": (f"{first_id} and {second_id} are "
                                f"{separation:.1f}° apart, which is close "
                                "enough that one may swallow the other's "
                                "ground."),
                    "remedy": "Move them further apart.",
                    "subjects": [
                        {"kind": "plates", "id": first_id},
                        {"kind": "plates", "id": second_id},
                    ],
                })

    # Margin arithmetic predates the map editor and names its records with
    # flat keys. Add one common subject shape at the API boundary so the same
    # report can highlight the exact map marker and precise form row without
    # teaching the browser every historical problem variant.
    for problem in problems:
        subjects = list(problem.get("subjects") or [])
        if problem.get("margin"):
            subjects.append({"kind": "margins", "id": problem["margin"]})
        if problem.get("plate"):
            subjects.append({"kind": "plates", "id": problem["plate"]})
        seen = set()
        unique_subjects = []
        for subject in subjects:
            key = (subject["kind"], subject["id"])
            if key in seen:
                continue
            seen.add(key)
            unique_subjects.append(subject)
        problem["subjects"] = unique_subjects

    return {
        "intent": intent,
        "empty": is_empty(intent),
        "problems": problems,
        "stages": [dict(stage) for stage in STAGES],
    }


def _degrees_apart(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    phi_a, phi_b = math.radians(lat_a), math.radians(lat_b)
    d_phi = phi_b - phi_a
    d_lambda = math.radians(lon_b - lon_a)
    h = (math.sin(d_phi / 2.0) ** 2
         + math.cos(phi_a) * math.cos(phi_b) * math.sin(d_lambda / 2.0) ** 2)
    return math.degrees(2.0 * math.asin(min(1.0, math.sqrt(h))))
