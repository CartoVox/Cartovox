"""Transparent, bounded structural preference guidance for seed search.

The profile deliberately learns only from measured geography. Rejection notes
and other author text stay in the browser and are never interpreted here.
Hard World Brief constraints are evaluated separately and always determine the
eligible pool before taste can reorder it.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional, Sequence

from .metrics import shape_distance, unpack_signature


SCHEMA_VERSION = 1
MAX_EXAMPLES_PER_KIND = 24
INFLUENCE_WEIGHTS = {"off": 0.0, "gentle": 5.0,
                     "balanced": 10.0, "strong": 16.0}
#: The measurements taste compares, and so what a candidate carries to the
#: browser and back when it becomes a favourite or a rejection.
TASTE_METRICS = (
    "major_continent_count", "land_component_count", "island_count",
    "land_fraction", "land_area_mkm2", "largest_land_share",
    "second_land_share", "twin_mass_ratio", "primary_separation_deg",
    "inland_sea_area_mkm2", "inland_sea_share",
    "coastline_thousand_km", "coast_complexity", "polar_land_share",
    "high_latitude_land_share", "tropical_land_share",
)


def _safe_metrics(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    clean: Dict[str, Any] = {}
    signature = raw.get("shape_signature")
    if isinstance(signature, str):
        # The browser carries it packed (world.metrics.pack_signature).
        signature = unpack_signature(signature)
    if isinstance(signature, Sequence) and not isinstance(signature, (str, bytes)):
        values = []
        for value in list(signature)[:512]:
            try:
                number = int(value)
            except (TypeError, ValueError):
                return None
            values.append(max(0, min(number, 15)))
        if values:
            clean["shape_signature"] = values
    for key in TASTE_METRICS:
        try:
            value = float(raw[key])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(value):
            clean[key] = value
    return clean if clean.get("shape_signature") else None


def normalize_taste_profile(raw: Any) -> Dict[str, Any]:
    """Return an allowlisted, size-bounded profile safe for search ranking."""
    raw = raw if isinstance(raw, Mapping) else {}
    influence = str(raw.get("influence", "balanced")).lower()
    if influence not in INFLUENCE_WEIGHTS:
        influence = "balanced"

    def examples(kind: str, excluded: set[int]) -> list[Dict[str, Any]]:
        clean = []
        seen = set(excluded)
        rows = raw.get(kind, [])
        if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
            return clean
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            try:
                seed = int(row.get("seed"))
            except (TypeError, ValueError):
                continue
            metrics = _safe_metrics(row.get("metrics"))
            if seed in seen or metrics is None:
                continue
            seen.add(seed)
            clean.append({"seed": seed, "metrics": metrics})
            if len(clean) >= MAX_EXAMPLES_PER_KIND:
                break
        return clean

    # A favourite wins if malformed input places the same seed in both sets.
    liked = examples("liked", set())
    rejected = examples("rejected", {row["seed"] for row in liked})
    enabled = bool(INFLUENCE_WEIGHTS[influence] and (liked or rejected))
    return {
        "schema_version": SCHEMA_VERSION,
        "influence": influence,
        "weight": INFLUENCE_WEIGHTS[influence],
        "enabled": enabled,
        "liked": liked,
        "rejected": rejected,
        "summary": {
            "liked_count": len(liked),
            "rejected_count": len(rejected),
            "text_is_private": True,
        },
    }


def _nearest(candidate: Mapping[str, Any], examples: Sequence[Mapping[str, Any]]
             ) -> tuple[Optional[float], Optional[int]]:
    if not examples:
        return None, None
    distances = [
        (float(shape_distance(candidate, row["metrics"])), int(row["seed"]))
        for row in examples
    ]
    return min(distances, key=lambda item: item[0])


def assess_candidate_taste(candidate: Mapping[str, Any],
                           profile: Mapping[str, Any]) -> Dict[str, Any]:
    """Score structural resemblance without superseding brief eligibility."""
    if not profile.get("enabled"):
        return {"applied": False, "affinity": 0.0, "bonus": 0.0,
                "explanation": "Taste guidance is off or has no examples."}

    liked_distance, liked_seed = _nearest(candidate, profile.get("liked", []))
    rejected_distance, rejected_seed = _nearest(
        candidate, profile.get("rejected", []))
    if liked_distance is not None and rejected_distance is not None:
        affinity = max(-1.0, min(
            1.0, (rejected_distance - liked_distance) / 0.35))
        if affinity > 0.12:
            explanation = (
                f"Structurally closer to favourite #{liked_seed} than "
                f"rejected #{rejected_seed}.")
        elif affinity < -0.12:
            explanation = (
                f"Structurally closer to rejected #{rejected_seed} than "
                f"favourite #{liked_seed}.")
        else:
            explanation = "Structurally between your favourite and rejected examples."
    elif liked_distance is not None:
        affinity = max(0.0, 1.0 - liked_distance / 0.45)
        explanation = f"Structurally close to favourite #{liked_seed}."
    else:
        affinity = -max(0.0, 1.0 - float(rejected_distance) / 0.40)
        explanation = (f"Still resembles rejected #{rejected_seed}."
                       if affinity < -0.12 else
                       "Structurally distinct from your rejected examples.")

    weight = float(profile.get("weight", 0.0))
    return {
        "applied": True,
        "affinity": round(affinity, 4),
        "bonus": round(affinity * weight, 2),
        "liked_distance": (round(liked_distance, 4)
                           if liked_distance is not None else None),
        "rejected_distance": (round(rejected_distance, 4)
                              if rejected_distance is not None else None),
        "nearest_liked_seed": liked_seed,
        "nearest_rejected_seed": rejected_seed,
        "explanation": explanation,
    }
