"""The promise a chosen candidate made, kept with the world built from it.

A card on Create's Candidates step is a measured promise: "three
continents, no overwhelming landmass, the high mountains you asked for".
The world built from it used to keep none of that -- not which search found
it, not what the card measured -- and a saved world re-checked only its
continent count. So an author could not tell whether the world they built
kept the promise they chose it for.

The build now records, in ``candidate_promise.json`` beside the world:

* the candidate's seed, the search seed that found it (and the parent seed
  of a variation), and the card's resolution;
* the hash of the inputs the card was drawn from, the hash of the inputs the
  build was given, and whether they are the same
  (:mod:`world.generation_inputs`);
* the card's contract, as the author saw it.

On reading, the whole contract is evaluated again on the saved world's own
land and heights (:func:`saved_checks`), with the same evaluation the search
uses, and each card check is set beside its saved answer
(:func:`promise_report`), so the World panel can say which promises held.
"""

from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from collections.abc import Mapping
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

PROMISE_FILE = "candidate_promise.json"
PROMISE_SCHEMA_VERSION = 1

#: What a card's contract may carry into the saved record. The record is
#: written from the request, so only these keys, only plain values, and
#: only so many checks are kept.
_CONTRACT_KEYS = ("passed", "status", "score", "fully_evaluated",
                  "review_required_count", "archetype", "unapplied_cue_count",
                  "planet_profile")
#: The check shape of :mod:`world.metrics` (CHECK_SCHEMA_VERSION): the
#: stable id the saved world's re-check is matched by, and what the card
#: measured.
_CHECK_KEYS = ("id", "schema", "kind", "mode", "hard", "scored", "metric",
               "label", "target", "low", "high", "unit", "value", "passed",
               "aim", "gap", "method", "unmeasured")
_MAX_CHECKS = 64
_MAX_TEXT = 300


def _plain(value: Any) -> Any:
    """A JSON scalar the record can keep, or None."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value[:_MAX_TEXT]
    return None


def _whole(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 0 <= number <= 2_147_483_647 else None


def _check(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping) or not isinstance(raw.get("label"), str):
        return None
    return {key: _plain(raw[key]) for key in _CHECK_KEYS if key in raw}


def card_contract(raw: Any) -> Optional[Dict[str, Any]]:
    """The card's contract, reduced to what the record keeps."""
    if not isinstance(raw, Mapping):
        return None
    contract = {key: _plain(raw.get(key)) for key in _CONTRACT_KEYS if key in raw}
    checks = raw.get("checks")
    contract["checks"] = [check for check in (
        _check(item) for item in (checks if isinstance(checks, list) else [])[:_MAX_CHECKS])
        if check is not None]
    return contract


def promise_record(candidate: Any, *, seed: int,
                   build_inputs_hash: str) -> Optional[Dict[str, Any]]:
    """The record a build of the chosen candidate keeps, or None.

    ``candidate`` is the request's own account of the card. It names this
    build's seed or it is not this build's candidate, and is dropped.
    """
    if not isinstance(candidate, Mapping) or _whole(candidate.get("seed")) != int(seed):
        return None
    card_hash = candidate.get("inputs_hash")
    card_hash = card_hash[:64] if isinstance(card_hash, str) and card_hash else None
    resolution = candidate.get("resolution")
    if (isinstance(resolution, (list, tuple)) and len(resolution) == 2
            and all(_whole(item) for item in resolution)):
        resolution = [int(resolution[0]), int(resolution[1])]
    else:
        resolution = None
    return {
        "schema_version": PROMISE_SCHEMA_VERSION,
        "seed": int(seed),
        "search_seed": _whole(candidate.get("search_seed")),
        "parent_seed": _whole(candidate.get("parent_seed")),
        "inputs_hash": card_hash,
        "build_inputs_hash": str(build_inputs_hash),
        "inputs_match": card_hash is not None and card_hash == str(build_inputs_hash),
        "resolution": resolution,
        "contract": card_contract(candidate.get("contract")),
    }


def write(world_dir: str, record: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    os.makedirs(world_dir, exist_ok=True)
    atomic_write_json(os.path.join(world_dir, PROMISE_FILE), dict(record))


def read(world_dir: str) -> Optional[Dict[str, Any]]:
    from .manifest import read_json
    record = read_json(os.path.join(world_dir, PROMISE_FILE), None)
    return record if isinstance(record, dict) else None


# ---------------------------------------------------------------------------
# The saved world, measured the way the search measures a card
# ---------------------------------------------------------------------------

_METRICS_CACHE: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_METRICS_CACHE_MAX = 16
_METRICS_LOCK = threading.Lock()


def saved_metrics(world_dir: str) -> Optional[Dict[str, Any]]:
    """The search's structural metrics, measured on the saved land and heights.

    Kept in memory per archive file, so reopening a world does not measure it
    again; a rebuild writes a new archive and is measured afresh.
    """
    import numpy as np

    from .config import CONFIG
    from .manifest import read_json
    from .metrics import structural_metrics
    from .sphere import Grid

    archive = os.path.join(world_dir, "world_data.npz")
    try:
        stat = os.stat(archive)
    except OSError:
        return None
    key = (os.path.realpath(archive), stat.st_mtime_ns, stat.st_size)
    with _METRICS_LOCK:
        cached = _METRICS_CACHE.get(key)
        if cached is not None:
            _METRICS_CACHE.move_to_end(key)
            return dict(cached)
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not isinstance(saved, Mapping):
        return None
    try:
        radius_km = float(saved.get("radius_km") or CONFIG.radius_km)
        with np.load(archive, allow_pickle=False) as fields:
            elevation = np.asarray(fields["elevation"], dtype=np.float64)
            raw_land = fields["land"]
            if not np.isin(raw_land, (0, 1)).all():
                return None
            land = np.asarray(raw_land, dtype=bool)
    except (OSError, KeyError, ValueError, TypeError):
        return None
    if (elevation.ndim != 2 or elevation.shape != land.shape or min(elevation.shape) < 1
            or not math.isfinite(radius_km) or not radius_km > 0):
        return None
    height, width = elevation.shape
    metrics = structural_metrics(Grid(int(width), int(height), radius_km), land, elevation)
    with _METRICS_LOCK:
        _METRICS_CACHE[key] = dict(metrics)
        _METRICS_CACHE.move_to_end(key)
        while len(_METRICS_CACHE) > _METRICS_CACHE_MAX:
            _METRICS_CACHE.popitem(last=False)
    return metrics


def _finite_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _actual(check: Mapping[str, Any]) -> str:
    """What a check measured, in the words the World panel prints."""
    if check.get("not_applicable"):
        return "not applicable"
    value = check.get("value")
    if not _finite_number(value):
        return "not measured"
    if check.get("kind") == "count" and check.get("metric") == "major_continent_count":
        count = int(round(value))
        return f"{count} major continent{'' if count == 1 else 's'}"
    unit = str(check.get("unit") or "")
    if unit == "%":
        # toFixed uses the ordinary exponential spelling above this limit;
        # huge but finite legacy card values must not fail Decimal's context.
        if abs(value) >= 1e21:
            return str(float(value)) + unit
        digits = 0 if abs(value) >= 100 else 1 if abs(value) >= 10 else 2
        # Match JavaScript Number.toFixed: round the exact binary float,
        # with an exact halfway tie away from zero (0.125 -> 0.13).
        rounded = Decimal.from_float(float(value)).quantize(
            Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
        text = str(rounded).rstrip("0").rstrip(".") if digits else str(rounded)
        if rounded == 0:
            text = "0"
        return text + unit
    text = f"{value:.0f}" if abs(value) >= 10 or float(value).is_integer() else f"{value:.1f}"
    return f"{text}{unit}"


def _shaped_by_the_brief(world_dir: str) -> bool:
    """Whether the brief's land shape made this world's land.

    An imported or drawn map, or a promoted deep-time era, brings its own
    land; the shape a brief names was never asked of it.
    """
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not isinstance(saved, Mapping):
        return False
    return not (saved.get("terrain_heightmap_path")
                or saved.get("geologic_foundation_path"))


def saved_checks(world_dir: str, brief: Optional[Mapping[str, Any]],
                 continent_count: Optional[int]) -> Optional[List[Dict[str, Any]]]:
    """The whole contract, evaluated on the saved world; None when it cannot be.

    That is a world with no brief, no archive, or land the brief did not
    shape. Continents are the saved world's own landmasses of 2 million km²
    or more, the count the World panel shows, so the two never disagree.
    """
    from .brief import normalize_brief
    from .metrics import (evaluate_brief_contract, observed_no_ocean_band,
                          topology_check_specs, LEFT_OUT_WITHOUT_OCEAN, LEFT_OUT_REASONS)
    if not isinstance(brief, Mapping) or not brief or not _shaped_by_the_brief(world_dir):
        return None
    metrics = saved_metrics(world_dir)
    if metrics is None:
        return None
    if continent_count is not None:
        metrics["major_continent_count"] = int(continent_count)
    normalised = normalize_brief(dict(brief))
    from .manifest import read_json
    saved_config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    # Each placed climate's share of its zone, on the saved world's own
    # climate, as its card measured it on the card's.
    from .climate_zones import saved_zone_metrics
    metrics.update(saved_zone_metrics(world_dir, normalised))
    # The planet the chosen card was searched under, so its own checks are
    # asked of the saved world too.
    card = ((read(world_dir) or {}).get("contract") or {})
    profile = card.get("planet_profile")
    profile = profile if isinstance(profile, str) else None
    contract = evaluate_brief_contract(normalised, metrics,
                                       profile if isinstance(profile, str) else None,
                                       effective_config=saved_config,
                                       measured_applicability=True)
    checks = [{**check, "actual": _actual(check), "basis": "saved_simulation"}
              for check in contract["checks"] if check.get("scored", True)]
    band = observed_no_ocean_band(metrics, saved_config)
    if band:
        # Old cards promised rows that today's no-ocean contract omits. Only
        # recognized topology rows earn N/A, from actual saved land evidence;
        # author rules and unknown/missing measurements keep their meaning.
        archetype = normalised["topology"]["archetype"]
        specs = {row["id"]: row for row in topology_check_specs(archetype, profile)}
        # A retained planet row with a missing observation is still retained,
        # even when its scoring is unavailable. It cannot become a dropped
        # land-shape row just because both rows measure the same metric.
        kept = {check["id"] for check in contract["checks"]}
        for card_check in card.get("checks") or []:
            if not isinstance(card_check, Mapping):
                continue
            spec = specs.get(card_check.get("id"))
            if (spec and spec["id"] not in kept
                    and spec["metric"] in LEFT_OUT_WITHOUT_OCEAN[band]):
                checks.append({**spec, "actual": "not applicable", "passed": None,
                               "scored": False, "not_applicable": True,
                               "reason": LEFT_OUT_REASONS[band], "basis": "saved_simulation"})
                kept.add(spec["id"])
    return checks


def promise_report(record: Optional[Mapping[str, Any]],
                   checks: Optional[List[Mapping[str, Any]]]) -> Optional[Dict[str, Any]]:
    """Each card check beside the saved world's answer to it.

    A promise *held* when the card passed it and the saved world passes it
    too; *changed* when the two answers differ either way.
    """
    if not record:
        return None
    # A card check and its saved answer share the check's stable id.
    by_id = {check.get("id"): check for check in checks or [] if check.get("id")}
    rows, review_checks = [], []
    for card in (record.get("contract") or {}).get("checks") or []:
        if card.get("scored") is False:
            review_checks.append({key: card.get(key) for key in
                                  ("id", "label", "target", "unmeasured")})
            continue
        answer = by_id.get(card.get("id"))
        not_applicable = bool(answer and answer.get("not_applicable"))
        # Passing a range is different from retaining the measured value:
        # 27% and 56% both pass <=82%. Report their movement even when the
        # threshold held, but suppress differences below displayed precision.
        def numeric(check):
            value = check.get("value") if check else None
            return _finite_number(value)
        comparable = bool(not not_applicable and answer and numeric(card) and numeric(answer)
                          and card.get("metric") == answer.get("metric")
                          and card.get("unit", "") == answer.get("unit", ""))
        moved = comparable and _actual(card) != _actual(answer)
        rows.append({
            "id": card.get("id"),
            "label": card.get("label"),
            "target": card.get("target"),
            "on_card": _actual(card),
            "card_passed": card.get("passed"),
            "saved": _actual(answer) if answer else None,
            "saved_passed": answer.get("passed") if answer else None,
            "not_applicable": not_applicable,
            "measurement_changed": moved,
            "card_value": card.get("value") if comparable else None,
            "saved_value": answer.get("value") if comparable else None,
            "delta": round(answer["value"] - card["value"], 3) if comparable else None,
            "delta_unit": "percentage points" if comparable and card.get("unit") == "%" else card.get("unit") if comparable else None,
            "method": answer.get("method") if answer else None,
            "held": bool(not not_applicable and answer and card.get("passed") and answer.get("passed")),
            "changed": bool(not not_applicable and answer) and bool(card.get("passed")) != bool(answer.get("passed")),
        })
    return {
        "seed": record.get("seed"),
        "search_seed": record.get("search_seed"),
        "parent_seed": record.get("parent_seed"),
        "resolution": record.get("resolution"),
        "inputs_match": bool(record.get("inputs_match")),
        "checks": rows,
        "review_checks": review_checks,
        "review_required_count": len(review_checks),
        "held": sum(1 for row in rows if row["held"]),
        "promised": sum(1 for row in rows if row["card_passed"] and not row["not_applicable"]),
        "not_applicable": sum(1 for row in rows if row["not_applicable"]),
        "changed": sum(1 for row in rows if row["changed"]),
        "measurement_changed": sum(1 for row in rows if row["measurement_changed"]),
        "comparison_note": ("Card values are structural preview estimates. "
                            "Saved values measure the finished simulation; finer "
                            "grids can join or split landmasses and move area shares. "
                            "A held check means its requested bound still passes."),
    }
