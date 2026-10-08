"""Deterministic constraint-scored and diversity-aware candidate search."""

from __future__ import annotations

import copy
import json
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional
from collections.abc import Callable

import numpy as np

from .brief import brief_overrides, normalize_brief, read_thesis, validate_brief
from .metrics import (describe_brief_contract, evaluate_brief_contract,
                      shape_distance, story_affordances)
from .preview import generate_preview
from .taste import assess_candidate_taste, normalize_taste_profile


_PREVIEW_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_PREVIEW_CACHE_MAX = 384
_PREVIEW_CACHE_LOCK = threading.Lock()


def _cached_preview(seed: int, archetype: str, width: int, height: int,
                    overrides: Dict[str, Any], include_image: bool) -> Dict[str, Any]:
    """Bounded process cache for repeatable structure searches and variations."""
    key = json.dumps([int(seed), archetype, int(width), int(height),
                      bool(include_image), overrides], sort_keys=True, default=str)
    with _PREVIEW_CACHE_LOCK:
        cached = _PREVIEW_CACHE.get(key)
        if cached is not None:
            _PREVIEW_CACHE.move_to_end(key)
            return copy.deepcopy(cached)
    value = generate_preview(seed, preset=archetype, width=width, height=height,
                             overrides=overrides, include_image=include_image)
    with _PREVIEW_CACHE_LOCK:
        _PREVIEW_CACHE[key] = copy.deepcopy(value)
        _PREVIEW_CACHE.move_to_end(key)
        while len(_PREVIEW_CACHE) > _PREVIEW_CACHE_MAX:
            _PREVIEW_CACHE.popitem(last=False)
    return value


def _quality(candidate: Dict[str, Any]) -> float:
    contract = candidate.get("contract") or {}
    score = float(contract.get("score", 0.0))
    if not contract.get("passed"):
        score -= 28.0
    metrics = candidate.get("metrics") or {}
    # Tiny preference for worlds with enough coast to create regional variety;
    # it is deliberately capped so it cannot overpower the author's contract.
    score += min(float(metrics.get("coast_complexity", 0.0)) / 20.0, 4.0)
    score += float((candidate.get("taste") or {}).get("bonus", 0.0))
    # A count the author asked for ranks by how close each seed comes, not
    # only by whether it lands inside the band: asked for thirty, a seed
    # with twenty-six is a strong near match and a seed with five is not,
    # and pass/fail alone scored them the same.
    for check in contract.get("checks") or []:
        if "count_gap" not in check or check.get("mode") == "avoid":
            continue
        reach = max(2.0, 0.3 * float(check.get("count_target") or 0))
        weight = 30.0 if check.get("mode") == "must" else 12.0
        score -= weight * min(float(check["count_gap"]) / reach, 1.0)
        centre = abs(float(check["value"]) - float(check["count_target"]))
        score -= 2.0 * min(centre / reach, 1.0)
    return score


def _diverse_shortlist(pool: List[Dict[str, Any]], count: int) -> List[Dict[str, Any]]:
    if not pool:
        return []
    remaining = sorted(pool, key=_quality, reverse=True)
    selected = [remaining.pop(0)]
    while remaining and len(selected) < count:
        def rank(candidate):
            nearest = min(shape_distance(candidate, chosen) for chosen in selected)
            return _quality(candidate) + min(nearest, 0.35) * 48.0
        winner = max(remaining, key=rank)
        winner["nearest_selected_distance"] = round(
            min(shape_distance(winner, item) for item in selected), 3)
        selected.append(winner)
        remaining.remove(winner)
    return selected


def search_candidates(raw_brief: Optional[Dict[str, Any]], *, count: int = 12,
                      budget: int = 30, search_seed: int = 60613,
                      width: int = 240, height: int = 120,
                      expert_overrides: Optional[Dict[str, Any]] = None,
                      taste_profile: Optional[Dict[str, Any]] = None,
                      on_progress: Callable[[Dict[str, Any]], None] | None = None,
                      cancelled: Callable[[], bool] | None = None,
                      ) -> Dict[str, Any]:
    """Search a reproducible seed stream and return a diverse shortlist."""
    brief = normalize_brief(raw_brief)
    archetype, compiled = brief_overrides(brief)
    compiled.update(expert_overrides or {})
    # The standard search asks for twelve (full rows at 2, 3, 4 or 6 across);
    # controlled variations show the complete 24-member neighbourhood rather
    # than evaluating 24 structures and silently discarding twelve.
    count = max(1, min(int(count), 24))
    budget = max(count, min(int(budget), 120))
    rng = np.random.default_rng(int(search_seed))
    seeds = [int(value) for value in rng.integers(1, 2_147_483_647, size=budget)]
    taste = normalize_taste_profile(taste_profile)
    plan = describe_brief_contract(brief)
    reading = read_thesis(brief.get("thesis"), brief)
    plan["unapplied_cue_count"] = reading["conflict_count"]
    if plan["conflicts"]:
        return {"brief": brief, "archetype": archetype, "search_seed": int(search_seed),
                "budget": 0, "requested_budget": budget, "pass_count": 0,
                "result_count": 0, "results": [], "messages": validate_brief(brief),
                "compiled_overrides": compiled, "search_contract": plan}

    # Every seed is drawn on the way: the picture costs about 10 ms against
    # the 0.75 s structure, and drawing only the shortlist later meant
    # solving each of its seeds a second time -- 4.5 s more for twelve
    # matches than for six at Quick depth, for pictures identical to these.
    pool: List[Dict[str, Any]] = []
    for seed in seeds:
        if cancelled and cancelled():
            raise InterruptedError("Candidate search cancelled")
        candidate = _cached_preview(seed, archetype, width, height, compiled,
                                    include_image=True)
        candidate["contract"] = evaluate_brief_contract(brief, candidate["metrics"])
        candidate["contract"]["unapplied_cue_count"] = reading["conflict_count"]
        candidate["story_affordances"] = story_affordances(
            candidate["metrics"], archetype, brief.get("avoid"))
        candidate["taste"] = assess_candidate_taste(candidate, taste)
        candidate["quality_score"] = round(_quality(candidate), 2)
        pool.append(candidate)
        if on_progress:
            # Ranking annotates its winners. Copies keep intermediate choices
            # from changing the final deterministic shortlist.
            passing_now = [item for item in pool if item["contract"]["passed"]]
            on_progress(copy.deepcopy({"brief": brief, "archetype": archetype,
                         "search_seed": int(search_seed), "compiled_overrides": compiled,
                         "search_contract": plan, "completed": len(pool), "budget": budget,
                         "pass_count": len(passing_now),
                         "results": _diverse_shortlist(copy.deepcopy(passing_now), count)}))

    passing = [item for item in pool if item["contract"]["passed"]]
    selected = _diverse_shortlist(passing, count)
    if len(selected) < count:
        alternatives = [item for item in pool if not item["contract"]["passed"]]
        selected.extend(_diverse_shortlist(alternatives, count - len(selected)))
    for candidate in selected:
        candidate.setdefault("thumbnail", None)

    return {
        "brief": brief,
        "archetype": archetype,
        "search_seed": int(search_seed),
        "budget": budget,
        "pass_count": len(passing),
        "result_count": len(selected),
        "messages": validate_brief(brief),
        "search_contract": plan,
        "compiled_overrides": compiled,
        "taste_summary": {
            **taste["summary"],
            "enabled": taste["enabled"],
            "influence": taste["influence"],
            "weight": taste["weight"],
        },
        "results": selected,
    }


def controlled_variations(parent_seed: int, raw_brief: Optional[Dict[str, Any]],
                          *, count: int = 24, width: int = 240, height: int = 120,
                          expert_overrides: Optional[Dict[str, Any]] = None,
                          taste_profile: Optional[Dict[str, Any]] = None,
                          on_progress: Callable[[Dict[str, Any]], None] | None = None,
                          cancelled: Callable[[], bool] | None = None,
                          ) -> Dict[str, Any]:
    """Search a deterministic local seed family and record its lineage."""
    # Every neighbour is useful when the author is deliberately exploring a
    # local family, so the evaluated set and displayed set are the same size.
    result = search_candidates(raw_brief, count=count, budget=max(count, 24),
                               search_seed=int(parent_seed) ^ 0x5F3759DF,
                               width=width, height=height,
                               expert_overrides=expert_overrides,
                               taste_profile=taste_profile,
                               on_progress=on_progress, cancelled=cancelled)
    result["parent_seed"] = int(parent_seed)
    for candidate in result["results"]:
        candidate["parent_seed"] = int(parent_seed)
        candidate["variation_kind"] = "structure"
    return result
