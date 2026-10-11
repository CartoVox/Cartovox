"""Deterministic constraint-scored and diversity-aware candidate search."""

from __future__ import annotations

import copy
import json
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional
from collections.abc import Callable

import numpy as np

from .brief import normalize_brief, read_thesis, validate_brief
from .generation_inputs import compiled_overrides, inputs_hash, intent_as_built
from .metrics import (describe_brief_contract, evaluate_brief_contract,
                      shape_distance, story_affordances)
from .preview import generate_preview
from .taste import assess_candidate_taste, normalize_taste_profile


_PREVIEW_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_PREVIEW_CACHE_MAX = 384
_PREVIEW_CACHE_LOCK = threading.Lock()


def _cached_preview(seed: int, archetype: str, width: int, height: int,
                    overrides: Dict[str, Any], include_image: bool,
                    tectonic_intent: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Bounded process cache for repeatable structure searches and variations."""
    key = json.dumps([int(seed), archetype, int(width), int(height),
                      bool(include_image), overrides, tectonic_intent],
                     sort_keys=True, default=str)
    with _PREVIEW_CACHE_LOCK:
        cached = _PREVIEW_CACHE.get(key)
        if cached is not None:
            _PREVIEW_CACHE.move_to_end(key)
            return copy.deepcopy(cached)
    value = generate_preview(seed, preset=archetype, width=width, height=height,
                             overrides=overrides, include_image=include_image,
                             tectonic_intent=tectonic_intent)
    with _PREVIEW_CACHE_LOCK:
        _PREVIEW_CACHE[key] = copy.deepcopy(value)
        _PREVIEW_CACHE.move_to_end(key)
        while len(_PREVIEW_CACHE) > _PREVIEW_CACHE_MAX:
            _PREVIEW_CACHE.popitem(last=False)
    return value


def _quality(candidate: Dict[str, Any]) -> float:
    contract = candidate.get("contract") or {}
    score = float(contract.get("score", 0.0))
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
        if (check.get("kind") != "count" or check.get("mode") == "avoid"
                or check.get("gap") is None):
            continue
        reach = max(2.0, 0.3 * float(check.get("aim") or 0))
        weight = 30.0 if check.get("mode") == "must" else 12.0
        score -= weight * min(float(check["gap"]) / reach, 1.0)
        centre = abs(float(check["value"]) - float(check["aim"]))
        score -= 2.0 * min(centre / reach, 1.0)
    # Passing and failing worlds are ranked apart (the failing ones only fill
    # a shortlist the passing ones cannot), so a pass/fail penalty here would
    # move every score in one group by the same amount and order nothing.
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
                      planet_profile: Optional[str] = None,
                      tectonic_intent: Optional[Dict[str, Any]] = None,
                      taste_profile: Optional[Dict[str, Any]] = None,
                      on_progress: Callable[[Dict[str, Any]], None] | None = None,
                      cancelled: Callable[[], bool] | None = None,
                      ) -> Dict[str, Any]:
    """Search a reproducible seed stream and return a diverse shortlist.

    ``expert_overrides``, ``planet_profile`` and ``tectonic_intent`` are the
    build's own structural inputs (:mod:`world.generation_inputs`): the
    planet's settings with the Advanced changes on top, the planet chosen,
    and the tectonic drawing as the request sent it. Every card is drawn from them, and
    stamped with their hash, so the build of a card is the world it showed.
    """
    inputs = {"brief": raw_brief, "overrides": expert_overrides or {},
              "planet_profile": planet_profile, "tectonic_intent": tectonic_intent}
    brief = normalize_brief(raw_brief)
    archetype, compiled = compiled_overrides(inputs)
    intent = intent_as_built(tectonic_intent)
    stamp = inputs_hash(inputs)
    # The standard search asks for twelve (full rows at 2, 3, 4 or 6 across);
    # controlled variations show the complete 24-member neighbourhood rather
    # than evaluating 24 structures and silently discarding twelve.
    count = max(1, min(int(count), 24))
    budget = max(count, min(int(budget), 120))
    rng = np.random.default_rng(int(search_seed))
    seeds = [int(value) for value in rng.integers(1, 2_147_483_647, size=budget)]
    taste = normalize_taste_profile(taste_profile)
    plan = describe_brief_contract(brief)
    # The reading the author sees on Describe: the same brief, Advanced
    # settings and planet, so a cue the author applied is not counted again.
    reading = read_thesis(brief.get("thesis"), raw_brief,
                          settings=dict(expert_overrides or {}),
                          planet_profile=planet_profile)
    plan["unapplied_cue_count"] = reading["conflict_count"]
    # What the brief asks the author to settle, read from the brief as sent,
    # so a value that fell back to its default says so here as on Describe.
    messages = validate_brief(raw_brief)
    if plan["conflicts"]:
        return {"brief": brief, "archetype": archetype, "search_seed": int(search_seed),
                "budget": 0, "requested_budget": budget, "pass_count": 0,
                "result_count": 0, "results": [], "messages": messages,
                "compiled_overrides": compiled, "search_contract": plan,
                "inputs_hash": stamp}

    # Every seed is drawn on the way: the picture costs about 10 ms against
    # the 0.75 s structure, and drawing only the shortlist later meant
    # solving each of its seeds a second time -- 4.5 s more for twelve
    # matches than for six at Quick depth, for pictures identical to these.
    pool: List[Dict[str, Any]] = []
    for seed in seeds:
        if cancelled and cancelled():
            raise InterruptedError("Candidate search cancelled")
        candidate = _cached_preview(seed, archetype, width, height, compiled,
                                    include_image=True, tectonic_intent=intent)
        # Which search found it and which inputs drew it: the build of this
        # card records both, and says whether it was given the same inputs.
        candidate["search_seed"] = int(search_seed)
        candidate["inputs_hash"] = stamp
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
                         "inputs_hash": stamp,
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
        "messages": messages,
        "search_contract": plan,
        "compiled_overrides": compiled,
        "inputs_hash": stamp,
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
                          planet_profile: Optional[str] = None,
                          tectonic_intent: Optional[Dict[str, Any]] = None,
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
                               planet_profile=planet_profile,
                               tectonic_intent=tectonic_intent,
                               taste_profile=taste_profile,
                               on_progress=on_progress, cancelled=cancelled)
    result["parent_seed"] = int(parent_seed)
    for candidate in result["results"]:
        candidate["parent_seed"] = int(parent_seed)
        candidate["variation_kind"] = "structure"
    return result
