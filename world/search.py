"""Deterministic constraint-scored and diversity-aware candidate search."""

from __future__ import annotations

import bisect
import contextlib
import copy
import hashlib
import json
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional
from collections.abc import Callable

import numpy as np

from .brief import normalize_brief, read_thesis, validate_brief
from .climate_zones import zone_plan
from .generation_inputs import compiled_overrides, inputs_hash, intent_as_built
from .metrics import (describe_brief_contract, evaluate_brief_contract,
                      pack_signature, shape_distance, story_affordances)
from .preview import generate_preview
from .taste import (TASTE_METRICS, assess_candidate_taste,
                    normalize_taste_profile)


_PREVIEW_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_PREVIEW_CACHE_MAX = 384
_PREVIEW_CACHE_LOCK = threading.Lock()


def _preview_options(seed: int, archetype: str, width: int, height: int,
                     overrides: Dict[str, Any], include_image: bool,
                     tectonic_intent: Optional[Dict[str, Any]] = None,
                     zones: Optional[Dict[str, Any]] = None) -> tuple:
    """A card's cache key and its ``generate_preview`` options.

    ``zones`` is the brief's ``climate_zones.zone_plan``: the climates a
    card applies and the zones its checks measure, with the brief's placed
    features and marked mountains (:func:`_card_layers`).
    """
    zones = zones or {}
    key = json.dumps([int(seed), archetype, int(width), int(height),
                      bool(include_image), overrides, tectonic_intent]
                     + ([zones] if _layered(zones) else []),
                     sort_keys=True, default=str)
    options = {"seed": seed, "preset": archetype, "width": width, "height": height,
               "overrides": overrides, "include_image": include_image,
               "tectonic_intent": tectonic_intent,
               "climate_zones": zones.get("applied"),
               "measured_zones": zones.get("measured"),
               "region_briefs": zones.get("region_briefs"),
               **({"mountain_guide": zones["mountain_guide"]}
                  if zones.get("mountain_guide") else {})}
    return key, options


def _cache_get(key: str) -> Optional[Dict[str, Any]]:
    with _PREVIEW_CACHE_LOCK:
        cached = _PREVIEW_CACHE.get(key)
        if cached is None:
            return None
        _PREVIEW_CACHE.move_to_end(key)
        return copy.deepcopy(cached)


def _cache_put(key: str, value: Dict[str, Any]) -> None:
    with _PREVIEW_CACHE_LOCK:
        _PREVIEW_CACHE[key] = copy.deepcopy(value)
        _PREVIEW_CACHE.move_to_end(key)
        while len(_PREVIEW_CACHE) > _PREVIEW_CACHE_MAX:
            _PREVIEW_CACHE.popitem(last=False)


def _cached_preview(seed: int, archetype: str, width: int, height: int,
                    overrides: Dict[str, Any], include_image: bool,
                    tectonic_intent: Optional[Dict[str, Any]] = None,
                    zones: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Bounded process cache for repeatable structure searches and variations."""
    key, options = _preview_options(seed, archetype, width, height, overrides,
                                    include_image, tectonic_intent, zones)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    value = generate_preview(**options)
    _cache_put(key, value)
    return value


_OWN_CACHED_PREVIEW = _cached_preview


def _cached_previews(calls: List[tuple],
                     cancelled: Callable[[], bool] | None = None):
    """Each call's card (``_cached_preview``'s ``(args, kwargs)``), in order.

    Cards in the cache are taken from it; the rest are drawn side by side
    in worker processes when this machine has room for them now
    (:mod:`world.search_workers`), and otherwise one at a time here, as Low
    memory always draws them. They come back in the calls' order whichever
    finished first, so the ranking reads the cards a one-at-a-time search
    would, in the same order. A stand-in for :func:`_cached_preview` (the
    fixed cards of the tests and browser journeys) is asked for every card,
    one at a time.
    """
    def one_at_a_time(rest):
        for args, kwargs in rest:
            if cancelled and cancelled():
                raise InterruptedError("Candidate search cancelled")
            yield _cached_preview(*args, **kwargs)

    if _cached_preview is not _OWN_CACHED_PREVIEW:
        yield from one_at_a_time(calls)
        return
    from .search_workers import draw_cards, workers_for
    requests = [_preview_options(*args, **kwargs) for args, kwargs in calls]
    cached = [_cache_get(key) for key, _options in requests]
    missing = [index for index, value in enumerate(cached) if value is None]
    workers = 1
    if missing:
        sample = requests[missing[0]][1]
        workers = workers_for(len(missing), sample["width"], sample["height"],
                              climate=bool(sample.get("climate_zones")
                                           or sample.get("measured_zones")))
    if workers <= 1:
        yield from one_at_a_time(calls)
        return
    drawn = draw_cards((requests[index][1] for index in missing), workers, cancelled)
    try:
        for index, (key, _options) in enumerate(requests):
            if cancelled and cancelled():
                raise InterruptedError("Candidate search cancelled")
            value = cached[index]
            if value is None:
                value = next(drawn)
                _cache_put(key, value)
            yield value
    finally:
        drawn.close()


def _card_layers(brief: Dict[str, Any]) -> Dict[str, Any]:
    """What a card lays on its structure from the brief: the placed climates
    and the zones its checks measure (``zone_plan``), the placed features,
    and the marked mountains its plates build."""
    zones = zone_plan(brief)
    if brief.get("region_briefs"):
        zones["region_briefs"] = brief["region_briefs"]
    if (brief.get("mountain_guide") or {}).get("strokes"):
        zones["mountain_guide"] = brief["mountain_guide"]
    return zones


def _layered(zones: Dict[str, Any]) -> bool:
    return bool(zones.get("measured") or zones.get("region_briefs")
                or zones.get("mountain_guide"))


#: What a candidate whose checks all sit two drifts clear of their bounds
#: gains over one whose checks all sit on them (metrics._margin). Less than
#: one preference out of four (25) and less than the shortlist's diversity
#: reach (0.35 x 48 = 16.8), so it orders candidates that pass alike and
#: never outvotes a check or the spread.
MARGIN_POINTS = 8.0


def _range_miss(check: Dict[str, Any]) -> Optional[float]:
    """How far a measured range check misses, 0 (on its bound) to 1.

    Measured against 30% of the bound it misses, as a continent count is
    against 30% of its aim; a count of islands or landmasses gets at least
    two. None for a check that passed, was not measured or is a continent
    count (ranked by its own gap).
    """
    if (check.get("kind") not in ("range", "topology") or check.get("passed") is not False
            or check.get("value") is None):
        return None
    value, low, high = float(check["value"]), check.get("low"), check.get("high")
    if check.get("outside"):
        # Inside a range the author avoids: the way out is the nearer bound.
        ways = ([(value - low, low)] if low is not None else []) + (
            [(high - value, high)] if high is not None else [])
        miss, bound = min(ways, key=lambda way: way[0])
    elif low is not None and value < low:
        miss, bound = low - value, low
    elif high is not None and value > high:
        miss, bound = value - high, high
    else:
        return None
    from .metrics import COUNT_METRICS
    reach = max(0.3 * abs(float(bound)),
                2.0 if check.get("metric") in COUNT_METRICS else 1e-9)
    return min(max(float(miss), 0.0) / reach, 1.0)


def _quality(candidate: Dict[str, Any]) -> float:
    """How well a candidate keeps the brief, for ranking it.

    Its checks passed, then how safely they hold at the build: a card that
    passes by a hair is the card whose build changes its answer. This used
    to add a coast-complexity bonus, so among worlds that passed everything
    -- 39 searches in 40 -- "Best brief match" meant "most ragged
    coastline", the measurement that moves most between card and build.
    """
    contract = candidate.get("contract") or {}
    score = float(contract.get("score", 0.0))
    score += MARGIN_POINTS * float(contract.get("build_margin", 0.0) or 0.0)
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
        importance = check.get('weight',1.) if check.get('mode')=='prefer' else 1.
        weight = 30.0 if check.get("mode") == "must" else 12.0 * importance
        score -= weight * min(float(check["gap"]) / reach, 1.0)
        centre = abs(float(check["value"]) - float(check["aim"]))
        score -= 2.0 * importance * min(centre / reach, 1.0)
    # A measured range the card misses ranks by how far it misses, as a
    # count does. Pass/fail alone scored a size ratio of 1.9 against "graded
    # continent sizes" (at least 2) the same as 1.05, so a shortlist that
    # could keep every wish but one showed twelve cards that all gave up
    # the same one, the furthest from it first.
    for check in contract.get("checks") or []:
        miss = _range_miss(check)
        if miss is None:
            continue
        importance = check.get("weight", 1.) if check.get("mode") == "prefer" else 1.
        score -= (30.0 if check.get("hard") else 12.0 * importance) * miss
    # Marked mountains a card leaves at sea are mountains its build cannot
    # raise (world/mountain_guide.py card_coverage).
    from .mountain_guide import uncovered_penalty
    score -= uncovered_penalty(candidate.get("mountain_guide"))
    # Passing and failing worlds are ranked apart (the failing ones only fill
    # a shortlist the passing ones cannot), so a pass/fail penalty here would
    # move every score in one group by the same amount and order nothing.
    return score


class _Shortlist:
    """A diverse shortlist of a growing pool, kept up to date one world at a time.

    The ranking is greedy: the best world first, then each time the world
    whose quality plus distance from those already picked is highest. A new
    world can only change the picks from the first step it would win, so the
    steps before that are kept and only the rest are ranked again; the result
    is the shortlist a ranking of the whole pool from scratch would give.
    Re-ranking the whole pool after every seed cost 1.6 s over a 36-seed
    search and 23 s over 120. Each pair's distance is measured once.
    """

    def __init__(self, count: int, diversity_weight: float = 48.):
        self.count = count
        self.diversity_weight = diversity_weight
        self.order: List[Dict[str, Any]] = []     # best quality first, stable
        self.keys: List[float] = []               # -quality, for bisect
        self.quality: Dict[int, float] = {}
        # (world, rank it was picked at, distance to the picks before it)
        self.picks: List[tuple] = []
        self.distances: Dict[tuple, float] = {}

    def distance(self, left: Dict[str, Any], right: Dict[str, Any]) -> float:
        key = (id(left), id(right)) if id(left) < id(right) else (id(right), id(left))
        value = self.distances.get(key)
        if value is None:
            value = self.distances[key] = shape_distance(left, right)
        return value

    def _insert(self, candidate: Dict[str, Any]) -> float:
        quality = self.quality[id(candidate)] = _quality(candidate)
        # After every world at least as good: the pool's stable sort order.
        at = bisect.bisect_right(self.keys, -quality)
        self.keys.insert(at, -quality)
        self.order.insert(at, candidate)
        return quality

    def extend(self, candidates: List[Dict[str, Any]]) -> "_Shortlist":
        for candidate in candidates:
            self._insert(candidate)
        self._rank_from(0)
        return self

    def add(self, candidate: Dict[str, Any]) -> bool:
        """Add one world to the pool; True when the shortlist changed."""
        quality = self._insert(candidate)
        if not self.picks or self.order[0] is candidate:
            self._rank_from(0)
            return True
        for step in range(1, len(self.picks)):
            nearest = min(self.distance(candidate, pick[0])
                          for pick in self.picks[:step])
            rank = quality + min(nearest, 0.35) * self.diversity_weight
            winner, winner_rank, _ = self.picks[step]
            # A tie goes to whichever comes first in quality order, and the
            # new world sorts after every world as good as it.
            if rank > winner_rank or (rank == winner_rank
                                      and quality > self.quality[id(winner)]):
                self._rank_from(step)
                return True
        if len(self.picks) < self.count:
            self._rank_from(len(self.picks))
            return True
        return False

    def _rank_from(self, step: int) -> None:
        del self.picks[step:]
        picked = {id(pick[0]) for pick in self.picks}
        remaining = [item for item in self.order if id(item) not in picked]
        if not remaining:
            return
        if not self.picks:
            self.picks.append((remaining.pop(0), None, None))
        nearest = {id(item): min(self.distance(item, pick[0]) for pick in self.picks)
                   for item in remaining}
        while remaining and len(self.picks) < self.count:
            best, best_rank = None, None
            for item in remaining:
                rank = self.quality[id(item)] + min(nearest[id(item)], 0.35) * self.diversity_weight
                if best is None or rank > best_rank:
                    best, best_rank = item, rank
            self.picks.append((best, best_rank, round(nearest[id(best)], 3)))
            remaining.remove(best)
            for item in remaining:
                gap = self.distance(item, best)
                if gap < nearest[id(item)]:
                    nearest[id(item)] = gap

    def rows(self) -> List[Dict[str, Any]]:
        """The picks, each with its distance from the nearest pick before it.

        The first pick has none before it, so it carries its distance from
        the nearest pick after it, and nothing when it stands alone.
        """
        rows = []
        for index, (world, _rank, nearest) in enumerate(self.picks):
            if index == 0:
                nearest = (round(min(self.distance(world, pick[0])
                                     for pick in self.picks[1:]), 3)
                           if len(self.picks) > 1 else None)
            rows.append({**world, "nearest_selected_distance": nearest})
        return rows


def _diverse_shortlist(pool: List[Dict[str, Any]], count: int, diversity_weight: float = 48.) -> List[Dict[str, Any]]:
    return _Shortlist(count, diversity_weight).extend(pool).rows() if pool and count > 0 else []


#: What the browser reads of a candidate, and nothing else: its picture, the
#: figures on its card (stats and the measurements taste sends back when it
#: becomes a favourite or a rejection, the shape signature packed), its
#: contract and the reasons it ranks where it does. A 12-world result was
#: ~212 KB, three quarters of it pictures, and every progress poll resent
#: all of it; the job layer now sends each picture once (search_jobs.py).
WIRE_KEYS = ("seed", "preset", "thumbnail", "quality_score",
             "nearest_selected_distance", "parent_seed", "variation_kind",
             "choice_id", "variation_overrides", "parent_distance",
             "story_affordances",
             # The card's own name, in the brief's naming style
             # (world/preview.py candidate_name).
             "name",
             # The build reads these back from the chosen card to keep its
             # promise (web/app-create-generation.js chosenCandidate,
             # world/candidate_promise.py): the search that found it and
             # the hash of the inputs it was drawn from.
             "search_seed", "inputs_hash", "variation_sampling",
             # How much of the brief's marked mountains the card's land
             # covers, which the card shows over its map.
             "mountain_guide")
WIRE_STATS = ("continent_count", "island_count", "land_fraction_pct")
#: ``planet_profile`` rides along so the build of the chosen card can
#: re-check the planet's own checks on the saved world
#: (candidate_promise.saved_checks). ``left_out`` says which of the land
#: shape's checks a brief with no world ocean leaves out, for Choose.
WIRE_CONTRACT = ("passed", "status", "score", "fully_evaluated",
                 "review_required_count", "unapplied_cue_count",
                 "planet_profile", "left_out")
WIRE_TASTE = ("applied", "explanation")


def wire_candidate(candidate: Dict[str, Any]) -> Dict[str, Any]:
    """A candidate as the browser receives it: fresh containers throughout."""
    row = {key: copy.deepcopy(candidate[key]) for key in WIRE_KEYS if key in candidate}
    stats = candidate.get("stats")
    if isinstance(stats, dict):
        row["stats"] = {key: stats[key] for key in WIRE_STATS if key in stats}
    metrics = candidate.get("metrics")
    if isinstance(metrics, dict):
        row["metrics"] = {key: metrics[key] for key in TASTE_METRICS if key in metrics}
        if metrics.get("shape_signature") is not None:
            row["metrics"]["shape_signature"] = pack_signature(metrics["shape_signature"])
    contract = candidate.get("contract")
    if isinstance(contract, dict):
        row["contract"] = {key: copy.deepcopy(contract[key])
                           for key in WIRE_CONTRACT if key in contract}
        row["contract"]["checks"] = [dict(check) for check in contract.get("checks") or []]
    taste = candidate.get("taste")
    if isinstance(taste, dict):
        row["taste"] = {key: taste[key] for key in WIRE_TASTE if key in taste}
    preview = candidate.get("preview")
    if isinstance(preview, dict) and preview.get("resolution") is not None:
        # The card's resolution, which the saved promise records.
        row["preview"] = {"resolution": copy.deepcopy(preview["resolution"])}
    return row


def wire_result(result: Dict[str, Any]) -> Dict[str, Any]:
    """A search result as the browser receives it."""
    return {**{key: value for key, value in result.items() if key != "results"},
            "results": [wire_candidate(row) for row in result.get("results") or []]}


def search_candidates(raw_brief: Optional[Dict[str, Any]], *, count: int = 12,
                      budget: int = 30, search_seed: int = 60613,
                      width: int = 240, height: int = 120,
                      expert_overrides: Optional[Dict[str, Any]] = None,
                      planet_profile: Optional[str] = None,
                      tectonic_intent: Optional[Dict[str, Any]] = None,
                      taste_profile: Optional[Dict[str, Any]] = None,
                      diversity_weight: float = 48.,
                      seed_plan: Optional[Dict[str, Any]] = None,
                      on_progress: Callable[[Dict[str, Any]], None] | None = None,
                      cancelled: Callable[[], bool] | None = None,
                      ) -> Dict[str, Any]:
    """Search a reproducible seed stream and return a diverse shortlist.

    ``expert_overrides``, ``planet_profile`` and ``tectonic_intent`` are the
    build's own structural inputs (:mod:`world.generation_inputs`): the
    Advanced changes, the planet chosen (composed under the brief by
    :mod:`world.composition`), and the tectonic drawing as the request sent
    it. Every card is drawn from them, and
    stamped with their hash, so the build of a card is the world it showed.
    The planet chosen also brings its own checks (an Ice age needs ground
    for its ice sheets; metrics._PLANET_ROWS).

    ``on_progress`` hears after every seed, with the shortlist of the worlds
    that pass so far as the browser receives it (:func:`wire_candidate`).

    ``seed_plan``, ``count`` and ``budget`` arrive prepared
    (:func:`world.search_seed_plan.prepare`): the route reads them once,
    before a job starts, and the search trusts what it was given. The plan
    rides on the result; each card carries only its own seed.
    """
    inputs = {"brief": raw_brief, "overrides": expert_overrides or {},
              "planet_profile": planet_profile, "tectonic_intent": tectonic_intent}
    brief = normalize_brief(raw_brief)
    archetype, compiled = compiled_overrides(inputs)
    from .composition import compose
    effective_cfg = compose(brief, planet_profile, expert_overrides)["config"]
    intent = intent_as_built(tectonic_intent)
    stamp = inputs_hash(inputs)
    # The climates the author placed are applied to every card, as the build
    # applies them, and measured with the places a rule avoids.
    zones = _card_layers(brief)
    from .search_seed_plan import explicit_seeds
    source_metadata = {"seed_plan": seed_plan} if seed_plan else {}
    if (isinstance(diversity_weight, bool) or not isinstance(diversity_weight, (int, float))
            or not np.isfinite(diversity_weight) or not 0 <= diversity_weight <= 96):
        raise ValueError("Search diversity must be between 0 and 96.")
    seeds = explicit_seeds(seed_plan, budget)
    if seeds is None:
        search_seed = seed_plan["seed"] if seed_plan else int(search_seed)
        rng = np.random.default_rng(search_seed)
        seeds = [int(value) for value in rng.integers(1, 2_147_483_647, size=budget)]
    else:
        search_seed = None
    taste = normalize_taste_profile(taste_profile)
    plan = describe_brief_contract(brief, planet_profile, effective_config=effective_cfg)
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
        return {**source_metadata,"brief": brief, "archetype": archetype, "search_seed": search_seed,
                "budget": 0, "requested_budget": budget, "pass_count": 0,
                "result_count": 0, "results": [], "messages": messages,
                "compiled_overrides": compiled, "search_contract": plan,
                "inputs_hash": stamp}

    # Every seed is drawn on the way: the picture costs about 10 ms against
    # the 0.75 s structure, and drawing only the shortlist later meant
    # solving each of its seeds a second time -- 4.5 s more for twelve
    # matches than for six at Quick depth, for pictures identical to these.
    pool: List[Dict[str, Any]] = []
    shortlist = _Shortlist(count, diversity_weight)
    rows: List[Dict[str, Any]] = []
    # The cards are drawn side by side when the machine has room
    # (world/search_workers.py) and read here in the seeds' order, so the
    # ranking and every progress report are those of a one-at-a-time search.
    layers = {"zones": zones} if _layered(zones) else {}
    calls = [((seed, archetype, width, height, compiled),
              {"include_image": True, "tectonic_intent": intent, **layers})
             for seed in seeds]
    with contextlib.closing(_cached_previews(calls, cancelled)) as cards:
        for candidate in cards:
            # Which search found it and which inputs drew it: the build of this
            # card records both, and says whether it was given the same inputs.
            candidate["search_seed"] = search_seed
            candidate["inputs_hash"] = stamp
            candidate["contract"] = evaluate_brief_contract(brief, candidate["metrics"],
                                                            planet_profile, effective_config=effective_cfg)
            candidate["contract"]["unapplied_cue_count"] = reading["conflict_count"]
            candidate["story_affordances"] = story_affordances(
                candidate["metrics"], archetype, brief.get("avoid"), planet_profile=planet_profile)
            candidate["taste"] = assess_candidate_taste(candidate, taste)
            candidate["quality_score"] = round(_quality(candidate), 2)
            pool.append(candidate)
            if candidate["contract"]["passed"] and shortlist.add(candidate):
                rows = [wire_candidate(row) for row in shortlist.rows()]
            if on_progress:
                # Fresh containers throughout, so nothing a listener does to
                # them can reach the ranking.
                on_progress({**copy.deepcopy({
                    "brief": brief, "archetype": archetype,
                    **source_metadata,"search_seed": search_seed, "compiled_overrides": compiled,
                    "inputs_hash": stamp, "search_contract": plan, "diversity_weight":diversity_weight}),
                    "completed": len(pool), "budget": budget,
                    "pass_count": len(shortlist.order),
                    "results": copy.deepcopy(rows)})

    passing = [item for item in pool if item["contract"]["passed"]]
    selected = shortlist.rows()
    if len(selected) < count:
        alternatives = [item for item in pool if not item["contract"]["passed"]]
        selected.extend(_diverse_shortlist(alternatives, count - len(selected), diversity_weight))
    for candidate in selected:
        candidate.setdefault("thumbnail", None)

    return {
        "brief": brief,
        "archetype": archetype,
        **source_metadata,"search_seed": search_seed,
        "budget": budget,
        "pass_count": len(passing),
        "result_count": len(selected),
        "diversity_weight": diversity_weight,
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
                          *, count: int = 24, budget: int = 48, width: int = 240, height: int = 120,
                          expert_overrides: Optional[Dict[str, Any]] = None,
                          planet_profile: Optional[str] = None,
                          tectonic_intent: Optional[Dict[str, Any]] = None,
                          taste_profile: Optional[Dict[str, Any]] = None,
                          variation_options: Optional[Dict[str, Any]] = None,
                          on_progress: Callable[[Dict[str, Any]], None] | None = None,
                          cancelled: Callable[[], bool] | None = None,
                          ) -> Dict[str, Any]:
    """Author-selected settings on the parent's seed, ranked by likeness or fit.

    The seed, plate count, unselected settings and authored drawing stay
    fixed. Selected terrain dimensions vary within bounded offsets. Every card
    carries its own explicit overrides and identity so its preview and build
    reproduce it, and same-seed cards are never collapsed by progress polls.

    ``variation_options``, ``count`` and ``budget`` arrive prepared
    (:func:`world.variation_controls.prepare`), as the route reads them once
    before a job starts; None is the default options, and the defaults here
    are what preparing them gives.
    """
    from .config import apply_dict_overrides, LIMITS
    from .presets import get_preset_config
    from .variation_controls import EXPLORATION_BOUNDS, normalise, intervals as variation_intervals
    options = variation_options if variation_options is not None else normalise()
    parent_seed = int(parent_seed)
    if not 0 <= parent_seed <= 2_147_483_647:
        raise ValueError("parent_seed must be between 0 and 2147483647")
    inputs = {"brief": raw_brief, "overrides": copy.deepcopy(expert_overrides or {}),
              "planet_profile": planet_profile, "tectonic_intent": tectonic_intent}
    brief = normalize_brief(raw_brief)
    archetype, compiled = compiled_overrides(inputs)
    cfg = apply_dict_overrides(get_preset_config(archetype), compiled)
    zones = _card_layers(brief)
    intent = intent_as_built(tectonic_intent)
    taste = normalize_taste_profile(taste_profile)
    plan = describe_brief_contract(brief, planet_profile, effective_config=cfg)
    reading = read_thesis(brief.get("thesis"), raw_brief,
                          settings=inputs["overrides"], planet_profile=planet_profile)
    plan["unapplied_cue_count"] = reading["conflict_count"]
    metadata = {"brief": brief, "archetype": archetype, "search_seed": parent_seed,
                "parent_seed": parent_seed, "variation_kind": "neighbour",
                "variation_options": options,
                "compiled_overrides": compiled, "inputs_hash": inputs_hash(inputs),
                "search_contract": plan, "messages": validate_brief(raw_brief),
                "taste_summary": {**taste["summary"], "enabled": taste["enabled"],
                                  "influence": taste["influence"], "weight": taste["weight"]}}
    if plan["conflicts"]:
        return {**metadata, "budget": 0, "requested_budget": budget,
                "pass_count": 0, "result_count": 0, "results": []}
    if cancelled and cancelled():
        raise InterruptedError("Candidate search cancelled")
    preview_options = {"tectonic_intent": intent,
                       **({"zones": zones} if _layered(zones) else {})}
    parent = _cached_preview(parent_seed, archetype, width, height, compiled,
                             include_image=True, **preview_options)
    # Deliberate authoring bounds, not new physical parameters. A zero warp
    # stays zero, and no plate or continent-count settings are changed.
    intervals = variation_intervals(options,cfg)
    sequence_seed=options.get('sequence_seed',parent_seed ^ 0x5F3759DF)
    rng = np.random.default_rng(sequence_seed)
    sampling={'trial_budget':budget,'sequence_seed':sequence_seed} if any(
        key in options for key in ('trial_budget','sequence_seed')) else None
    pool = []
    seen = {inputs_hash(inputs)}
    def nearest():
        def rank(row):
            order = (row["parent_distance"], -row["quality_score"]) if options['ranking'] == 'likeness' else (-row["quality_score"], row["parent_distance"])
            return (not row["contract"]["passed"], *order, row["choice_id"])
        return sorted(pool, key=rank)[:count]
    # Every trial's settings are drawn first, in order, from the one stream;
    # their cards are then drawn side by side when the machine has room
    # (world/search_workers.py) and read back in the trials' order.
    trials = []
    for index in range(budget):
        changes = {}
        for name, (delta_low, delta_high) in intervals.items():
            value = float(getattr(cfg, name))
            if not value and options['keep_disabled']:
                changes[name]=0.;continue
            low, high = LIMITS.get(name, EXPLORATION_BOUNDS.get(name,
                (-20000., 0.) if name in ('shelf_depth_outer_m','trench_depth_m') or value < 0 else (0., 20000.)))
            if name=='shelf_outer_km':
                # Keep the shelf bench's distance knots ordered, as used in
                # tectonics' signed-distance elevation profile.
                low=max(low,float(cfg.shelf_inner_km)/.52+.01)
                high=min(high,1400./2.26-.01)
            elif name=='shelf_depth_outer_m':
                high=min(high,float(cfg.shelf_depth_inner_m))
                low=max(low,float(cfg.slope_depth_m))
            # Intersect physical bounds with the requested direction. An
            # impossible offset keeps the input rather than reversing it.
            low,high=max(low,value+delta_low),min(high,value+delta_high)
            offset=value+rng.uniform(delta_low,delta_high)
            changes[name]=round(float(np.clip(offset,low,high)) if low<=high else value,6)
        changed_inputs = {**inputs, "overrides": {**inputs["overrides"], **changes}}
        stamp = inputs_hash(changed_inputs)
        if stamp in seen or all(changes[name] == float(getattr(cfg, name)) for name in changes):
            trials.append((index, None, None, None))
            continue
        seen.add(stamp)
        _, changed = compiled_overrides(changed_inputs)
        trials.append((index, changes, stamp, changed))
    calls = [((parent_seed, archetype, width, height, changed),
              {"include_image": True, **preview_options})
             for _index, _changes, _stamp, changed in trials if changed is not None]
    with contextlib.closing(_cached_previews(calls, cancelled)) as cards:
        for index, changes, stamp, changed in trials:
            if cancelled and cancelled():
                raise InterruptedError("Candidate search cancelled")
            if changed is None:
                if on_progress:
                    on_progress(copy.deepcopy({**metadata, "completed": index + 1,
                                "budget": budget, "pass_count": sum(row["contract"]["passed"] for row in pool),
                                "results": [wire_candidate(row) for row in nearest()]}))
                continue
            candidate = next(cards)
            # Outside the legal seed range, but within JavaScript's exact integer
            # range. This is a browser choice identity, never a simulation seed.
            choice_id = 2_147_483_648 + int(hashlib.sha256(
                f"{parent_seed}:{stamp}".encode()).hexdigest()[:12], 16)
            candidate.update(choice_id=choice_id, parent_seed=parent_seed,
                             variation_kind="neighbour", variation_overrides=changes,
                             search_seed=parent_seed, inputs_hash=stamp,
                             parent_distance=shape_distance(parent, candidate))
            if sampling: candidate['variation_sampling']=copy.deepcopy(sampling)
            changed_cfg = apply_dict_overrides(get_preset_config(archetype), changed)
            candidate["contract"] = evaluate_brief_contract(brief, candidate["metrics"], planet_profile,
                                                            effective_config=changed_cfg)
            candidate["contract"]["unapplied_cue_count"] = reading["conflict_count"]
            candidate["story_affordances"] = story_affordances(candidate["metrics"], archetype, brief.get("avoid"), planet_profile=planet_profile)
            candidate["taste"] = assess_candidate_taste(candidate, taste)
            candidate["quality_score"] = round(_quality(candidate), 2)
            pool.append(candidate)
            if on_progress:
                on_progress(copy.deepcopy({**metadata, "completed": index + 1,
                            "budget": budget, "pass_count": sum(row["contract"]["passed"] for row in pool),
                            "results": [wire_candidate(row) for row in nearest()]}))
    selected = nearest()
    if not selected:
        metadata["messages"].append({"level": "warning", "message":
            "These variation settings leave no nearby variation. Your original shortlist is kept."})
    return {**metadata, "budget": budget,
            "pass_count": sum(row["contract"]["passed"] for row in pool),
            "result_count": len(selected), "results": selected}
