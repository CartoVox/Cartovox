"""Candidates for an imported or drawn map: the worlds its seed could build.

Generate shows twelve worlds that fit a brief and builds the one the author
picks. An imported or drawn map used to have no such step: Build made the
one world its seed gave, and an author who disliked where its mountains
stood could only replicate the map and confirm the coastline again.

What an import's seed decides is what the author did not supply. Inside a
coastline mask, the relief is the generated tectonic relief ranked onto the
author's land (``terrain_import.borrowed_tone``); a different seed raises
its ranges somewhere else entirely -- on one mask four seeds' land heights
correlate at -0.12 to -0.05 with each other, while one seed drawn at the
card's 240 x 120 and at a Quick 720 x 360 correlate at 0.94 to 0.97. So a
card of the structure alone is a faithful picture of what its build raises,
as Generate's cards are (:mod:`world.preview`).

A card here is the build's own first steps, small: the config the build
composes (``job_runners.compose_config``) from the same request, the files
it writes beside the world (``job_runners.write_terrain_files``), the plates
-- with the author's plate guide when there is one -- and the import itself
(``terrain_import.import_heightfield``), on the card's grid. Everything the
author supplied (the coastline, a heightmap, a plate guide, the river guide,
a biome map, drawn ranges and places, the interview's answers) is read from
those files, so it is the same on every card.

The card's seed is the world's seed: building a card is building that seed
from the same request, through the one pipeline. The build keeps the card's
promise (:mod:`world.candidate_promise`) and the saved world is measured as
the card was (:func:`saved_checks`): its relief, averaged onto the card's
grid, against the card's.

When the author supplied the heights themselves, every seed raises the same
ground and the cards would be one picture twelve times. The plan says so
(:func:`plan`) and the step offers Build instead.
"""
from __future__ import annotations

import base64
import copy
import dataclasses
import hashlib
import json
import math
import os
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any, Dict, List, Optional

import numpy as np

#: The card's grid, Generate's own (studio_routes/actions.post_search).
CARD_WIDTH = 240
CARD_HEIGHT = 120
#: Shortlist sizes the author may ask for; Generate's default is twelve.
COUNTS = (6, 9, 12)
DEFAULT_COUNT = 12
#: When the seed moves only part of the relief (a plate guide holds the
#: plates), half a shortlist already shows what there is to choose from.
LIMITED_COUNT = 6
#: Seeds drawn for each card shown: the shortlist is the most different of
#: them, as Generate's is the most varied of its search.
SEEDS_PER_CARD = 2
#: The relief signature: the card's land heights averaged into this grid,
#: for telling cards apart and for checking the built world against its card.
SIGNATURE_WIDTH = 48
SIGNATURE_HEIGHT = 24
#: Two seeds whose land relief agrees at least this well raise one world:
#: the author's map fixed it.
SAME_RELIEF = 0.9
#: Below this they differ wholly; between the two, the map fixed part of it.
FREE_RELIEF = 0.5
#: The share of the land, by height, that counts as high ground.
HIGH_GROUND_SHARE = 0.12
#: How far inland the distance to the sea is counted.
INLAND_LIMIT_KM = 3000.0
#: A range of high ground smaller than this share of the land is a hill.
RANGE_MIN_SHARE = 0.004

#: The promises a card makes, by stable check id. Each band is how far a
#: measurement moved between a card and its build (packet
#: docs/scientific-evidence/import-candidates-2026-10-23).
RELIEF_AGREEMENT_FLOOR = 0.7
INLAND_BAND_KM = 150.0
INLAND_BAND_SHARE = 0.25

PROMISE_KIND = "import"
SCHEMA_VERSION = 1


# ---------------------------------------------------------------------------
# What a card is drawn from
# ---------------------------------------------------------------------------

def foundation_digest(terrain: Mapping[str, Any]) -> str:
    """A stable name for an import as the build would receive it.

    The prepared foundation and its sidecars (plates, classes), the guide
    files, and the recipe report the build writes beside the world, which
    carries the drawn rivers, places and interview answers.
    """
    preparation = terrain["preparation"]
    digest = hashlib.sha256()
    from .candidate_import import _feed
    digest.update(_feed(hashlib.sha256(), terrain["bytes"]).digest())
    digest.update(str(terrain.get("filename") or "").encode())
    for key in ("tectonic_guide",):
        guide = preparation.get(key)
        if isinstance(guide, Mapping):
            for name in sorted(guide):
                value = guide[name]
                if isinstance(value, np.ndarray):
                    digest.update(name.encode())
                    digest.update(np.ascontiguousarray(value).tobytes())
                else:
                    digest.update(json.dumps(value, sort_keys=True, default=str).encode())
    classes = preparation.get("class_index")
    if classes is not None:
        digest.update(np.ascontiguousarray(classes).tobytes())
    digest.update(json.dumps([preparation.get("class_ids"), preparation.get("class_flags"),
                              preparation.get("terrain_image_mode"),
                              preparation.get("terrain_sea_level_fraction"),
                              preparation.get("terrain_sea_level_auto"),
                              preparation.get("rebuild_grid")],
                             sort_keys=True, default=str).encode())
    for name, data in preparation.get("guide_files") or ():
        digest.update(str(name).encode())
        if isinstance(data, (str, os.PathLike)):
            h = hashlib.sha256()
            with open(data, "rb") as handle:
                while True:
                    buf = handle.read(1024 * 1024)
                    if not buf:
                        break
                    h.update(buf)
            digest.update(h.digest())
        else:
            digest.update(hashlib.sha256(data).digest())
    digest.update(json.dumps(preparation.get("report") or {}, sort_keys=True,
                             default=str).encode())
    return digest.hexdigest()


def inputs_hash(inputs: Mapping[str, Any], terrain: Mapping[str, Any]) -> str:
    """The structural inputs and the import together: what a card names."""
    from .generation_inputs import inputs_hash as structural_hash
    return hashlib.sha256(
        f"import:{SCHEMA_VERSION}:{structural_hash(inputs)}:{foundation_digest(terrain)}"
        .encode()).hexdigest()[:24]


def card_grid(terrain: Mapping[str, Any]) -> tuple:
    """The card's width and height: Generate's, or the map's own shape."""
    grid = (terrain.get("preparation") or {}).get("rebuild_grid")
    if grid:
        rows, columns = int(grid[0]), int(grid[1])
        return CARD_WIDTH, max(30, int(round(CARD_WIDTH * rows / max(columns, 1))))
    return CARD_WIDTH, CARD_HEIGHT


def _spec(inputs: Mapping[str, Any], terrain: Mapping[str, Any], seed: int,
          out_dir: str, preset: str = "balanced"):
    from .generation_inputs import tectonic_intent
    from .job_runners import GenerationSpec
    return GenerationSpec(
        world_id="card", out_dir=out_dir, seed=int(seed), preset=preset,
        atlas=False, atlas_options={}, tier="quick", world_name="",
        user_overrides=dict(inputs.get("overrides") or {}),
        world_brief=inputs.get("brief"), foundation_history_id="", foundation_path="",
        terrain_bytes=terrain["bytes"], terrain_filename=terrain["filename"],
        terrain_source_bytes=terrain.get("source_bytes"),
        terrain_source_filename=terrain.get("source_filename") or "",
        terrain_preparation=terrain["preparation"], nation_brief=None,
        tectonic_intent=tectonic_intent(inputs.get("tectonic_intent")),
        planet_profile=inputs.get("planet_profile"))


# ---------------------------------------------------------------------------
# One card
# ---------------------------------------------------------------------------

def _signature(elevation: np.ndarray, land: np.ndarray) -> np.ndarray:
    """Land heights averaged onto the signature grid; NaN over open sea."""
    from .card_climate import downsample
    heights = downsample(np.where(land, elevation, 0.0), SIGNATURE_HEIGHT, SIGNATURE_WIDTH)
    share = downsample(np.asarray(land, dtype=float), SIGNATURE_HEIGHT, SIGNATURE_WIDTH)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = heights / share
    return np.where(share >= 0.5, mean, np.nan)


def relief_agreement(left: Any, right: Any) -> Optional[float]:
    """How alike two relief signatures are: their correlation over shared land."""
    a = np.asarray(left, dtype=float).ravel()
    b = np.asarray(right, dtype=float).ravel()
    if a.shape != b.shape:
        return None
    both = np.isfinite(a) & np.isfinite(b)
    if both.sum() < 8:
        return None
    a, b = a[both], b[both]
    if float(a.std()) < 1e-6 or float(b.std()) < 1e-6:
        # Flat on both sides is one relief; flat on one is none in common.
        return 1.0 if float(a.std()) < 1e-6 and float(b.std()) < 1e-6 else 0.0
    return float(np.corrcoef(a, b)[0, 1])


def _compass(rows: np.ndarray, cols: np.ndarray, land_rows: np.ndarray,
             land_cols: np.ndarray, width: int) -> str:
    """Where the high ground sits within the land, as a compass word."""
    def circular_mean(columns):
        angle = 2 * np.pi * columns / width
        return (np.arctan2(np.sin(angle).mean(), np.cos(angle).mean()) % (2 * np.pi)) * width / (2 * np.pi)
    centre_row, centre_col = land_rows.mean(), circular_mean(land_cols)
    spread_row = max(float(land_rows.std()), 1.0)
    spread_col = max(float(np.std(((land_cols - centre_col + width / 2) % width) - width / 2)), 1.0)
    d_row = (rows.mean() - centre_row) / spread_row
    d_col = ((circular_mean(cols) - centre_col + width / 2) % width - width / 2) / spread_col
    north_south = "north" if d_row < -0.35 else "south" if d_row > 0.35 else ""
    east_west = "east" if d_col > 0.35 else "west" if d_col < -0.35 else ""
    if north_south and east_west:
        return f"{north_south}-{east_west}"
    return north_south or east_west or "centre"


def measure(grid, elevation: np.ndarray, land: np.ndarray) -> Dict[str, Any]:
    """What a card says about its world, measured the same way on the build.

    Where the high ground stands, how it is broken up and how far from the sea
    it rises, and how much of the land drains into the largest river basin.
    The heights themselves are not among them: an import's heights are
    ranked onto one curve, so every seed's tallest peak and high-ground
    share are the same and say nothing to choose by.
    """
    from .analysis import label_components
    from .downscale import accumulate_flow, fill_depressions
    from .terrain_import import coast_distance_cells
    elevation = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    area = np.asarray(grid.cell_area_km2, dtype=float)
    land_area = float(area[land].sum())
    traits: Dict[str, Any] = {"highest_m": round(float(elevation[land].max())) if land.any() else 0}
    if land_area <= 0:
        return {**traits, "ranges": 0, "high_ground_inland_km": 0,
                "largest_basin_pct": 0.0, "high_ground_where": "centre"}
    cut = float(np.quantile(elevation[land], 1.0 - HIGH_GROUND_SHARE))
    high = land & (elevation >= cut)
    _labels, components = label_components(grid, high, min_area_km2=RANGE_MIN_SHARE * land_area)
    traits["ranges"] = len(components)
    km_per_cell = 2.0 * math.pi * float(grid.radius_km) / float(grid.w)
    limit = max(2, int(round(INLAND_LIMIT_KM / km_per_cell)))
    inland = coast_distance_cells(land, limit).astype(float) * km_per_cell
    traits["high_ground_inland_km"] = int(round(
        float((area[high] * inland[high]).sum()) / max(float(area[high].sum()), 1.0), -1))
    rim = np.zeros(land.shape, dtype=bool)
    rim[0, :] = rim[-1, :] = True
    filled = fill_depressions(elevation, (~land) | rim, max_passes=120)
    flow = accumulate_flow(filled, land, np.where(land, area, 0.0))
    traits["largest_basin_pct"] = round(
        100.0 * float(flow["accumulation"][land].max()) / land_area, 1)
    rows, cols = np.nonzero(high)
    land_rows, land_cols = np.nonzero(land)
    traits["high_ground_where"] = _compass(rows, cols, land_rows, land_cols, int(grid.w))
    return traits


def draw_card(inputs: Mapping[str, Any], terrain: Mapping[str, Any], seed: int,
              *, width: int, height: int, include_image: bool = True) -> Dict[str, Any]:
    """One seed's card: the build's own first steps, on the card's grid."""
    from .flat_land import apply_land_relief
    from .job_runners import compose_config, write_terrain_files
    from .preview import image_to_base64, render_fast_relief
    from .sphere import Grid
    from .tectonic_guide import load_sidecar as load_plates
    from .tectonics import Tectonics
    from .terrain_import import _resolve_source, import_heightfield
    started = time.perf_counter()
    out_dir = tempfile.mkdtemp(prefix="cartovox-card-")
    try:
        spec = _spec(inputs, terrain, seed, out_dir)
        cfg, _brief, _messages, _preset = compose_config(spec, out_dir)
        write_terrain_files(out_dir, spec)
        cfg = dataclasses.replace(cfg, width=int(width), height=int(height))
        grid = Grid(cfg.width, cfg.height, cfg.radius_km)
        # In the build's order (override._simulate_terrain): the plates,
        # with the author's plate guide; the import inside them; flat land.
        plate_guide = load_plates(_resolve_source(cfg), grid.w, grid.h)
        tec = Tectonics(grid, cfg, np.random.default_rng(int(cfg.seed)), plate_guide=plate_guide)
        reference = tec.run()
        imported = import_heightfield(cfg, grid, reference_elevation=reference)
        elevation, _levelled = apply_land_relief(cfg, grid, imported.elevation)
        land = imported.land
        # The author's own sheet; a regional map is placed on a world whose
        # surroundings are generated, and those vary with the seed too.
        sheet = (np.ones(land.shape, dtype=bool) if imported.coverage is None
                 else np.asarray(imported.coverage, dtype=bool))
        mapping = imported.report.get("mapping") or {}
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
    card = {
        "seed": int(seed),
        "traits": measure(grid, elevation, land),
        "signature": _signature(elevation, land),
        "sheet_signature": _signature(elevation, land & sheet),
        "relief_basis": str(mapping.get("relief_basis") or ""),
        "preview": {"resolution": [int(width), int(height)]},
        "elapsed_ms": round(1000.0 * (time.perf_counter() - started), 1),
    }
    if include_image:
        card["thumbnail"] = image_to_base64(render_fast_relief(grid, elevation, land),
                                            format="JPEG", quality=82)
    return card


# ---------------------------------------------------------------------------
# What stays and what varies
# ---------------------------------------------------------------------------

def _fixed(terrain: Mapping[str, Any], inputs: Mapping[str, Any],
           heights_fixed: bool) -> List[Dict[str, str]]:
    """What the author supplied, which every card keeps."""
    report = (terrain.get("preparation") or {}).get("report") or {}
    preparation = terrain.get("preparation") or {}
    drawn = report.get("drawn_canvas") or {}
    rows = [{"id": "coastline", "label": "The land you drew" if drawn.get("strokes")
             or drawn.get("canvas_width") else "Your coastline"}]
    layers = ((report.get("guides") or {}).get("layers") or {})
    flags = preparation.get("class_flags") or {}
    if heights_fixed or "height" in layers or flags.get("keep_heights"):
        rows.append({"id": "heights", "label": "Your heightmap" if "height" in layers
                     else "The heights on your map"})
    if preparation.get("tectonic_guide") is not None or "tectonic" in layers:
        rows.append({"id": "plates", "label": "Your plate map"})
    if report.get("river_guide") or drawn.get("rivers") or (report.get("map_rivers") or {}).get("rivers"):
        rows.append({"id": "rivers", "label": "Your rivers and lakes"})
    if flags.get("follow_biomes") or "biome" in layers or "koppen" in layers or drawn.get("cover"):
        rows.append({"id": "biomes", "label": "Your biome map"})
    if (report.get("map_reading") or {}).get("relief") or "ranges" in str(drawn.get("tools_used") or ""):
        rows.append({"id": "ranges", "label": "The ranges you drew"})
    if any(drawn.get(key) for key in ("cities", "labels", "realms", "roads", "sea_lanes")) \
            or report.get("map_labels"):
        rows.append({"id": "places", "label": "Your places and borders"})
    interview = report.get("interview") or {}
    if interview.get("settings") or interview.get("lines"):
        rows.append({"id": "answers", "label": "Your answers about the map"})
    return rows


def plan(inputs: Mapping[str, Any], terrain: Mapping[str, Any],
         first: Mapping[str, Any], second: Mapping[str, Any]) -> Dict[str, Any]:
    """What this map leaves to the seed, judged from two seeds' cards.

    Judged on the author's own sheet: ``variety`` is ``full`` when the two
    raise unrelated relief there, ``limited`` when they share part of it (or
    share all of it, and only the generated land around a regional map
    changes), and ``none`` when they raise the same ground everywhere: then
    the cards would be one picture, and the step says so and offers Build.
    """
    agreement = relief_agreement(first["sheet_signature"], second["sheet_signature"])
    agreement = 1.0 if agreement is None else agreement
    completion = ((terrain.get("preparation") or {}).get("report") or {}).get("world_completion") or {}
    surroundings = bool(completion.get("enabled")) and completion.get("fill", "generated") == "generated"
    variety = ("full" if agreement < FREE_RELIEF else
               "limited" if agreement < SAME_RELIEF or surroundings else "none")
    preparation = terrain.get("preparation") or {}
    has_plates = preparation.get("tectonic_guide") is not None
    varies = []
    if agreement < SAME_RELIEF:
        varies.append({"id": "relief", "label": "Where the mountains rise and the land falls away"})
        varies.append({"id": "rivers", "label": "Where the rivers gather"})
    if surroundings:
        varies.append({"id": "surroundings", "label": "The generated land around your map"})
    if not has_plates:
        varies.append({"id": "plates", "label": "The plates beneath the land"})
    varies.append({"id": "story", "label": "Where peoples settle, and their names and stories",
                   "shown": False})
    seconds = (float(first.get("elapsed_ms", 600)) + float(second.get("elapsed_ms", 600))) / 2000.0
    return {
        "schema_version": SCHEMA_VERSION,
        "variety": variety,
        "relief_agreement": round(agreement, 3),
        "fixed": _fixed(terrain, inputs, agreement >= SAME_RELIEF),
        "varies": varies,
        "counts": list(COUNTS),
        "recommended_count": 0 if variety == "none" else
        LIMITED_COUNT if variety == "limited" else DEFAULT_COUNT,
        "seconds_per_card": round(seconds, 2),
    }


# ---------------------------------------------------------------------------
# The shortlist
# ---------------------------------------------------------------------------

def card_checks(card: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The promises a card makes, in the check shape the saved world answers.

    The relief agreement is the card's own: the built world's land heights,
    averaged onto the card's grid, correlate with the card's at least this
    well. How far inland the high ground rises has a band wider than its
    card-to-build drift. The largest river basin is shown and not promised:
    two basins that meet on the finer grid double it.
    """
    traits = card["traits"]
    inland = float(traits["high_ground_inland_km"])
    reach = max(INLAND_BAND_KM, INLAND_BAND_SHARE * inland)
    inland_low, inland_high = max(0.0, inland - reach), inland + reach
    return [
        {"id": "import:relief_agreement", "schema": SCHEMA_VERSION, "kind": "range",
         "mode": "must", "hard": False, "scored": True, "metric": "relief_agreement",
         "label": "The ranges stand where the card shows them",
         "target": f"agreement of at least {RELIEF_AGREEMENT_FLOOR:.2f}",
         "low": RELIEF_AGREEMENT_FLOOR, "high": 1.0, "unit": "", "value": 1.0, "passed": True,
         "method": "Land heights averaged onto the card's grid, correlated with the card's"},
        {"id": "import:high_ground_inland_km", "schema": SCHEMA_VERSION, "kind": "range",
         "mode": "must", "hard": False, "scored": True, "metric": "high_ground_inland_km",
         "label": "High ground inland",
         "target": f"{inland_low:,.0f}–{inland_high:,.0f} km from the sea",
         "low": inland_low, "high": inland_high, "unit": " km", "value": inland, "passed": True,
         "method": f"Mean distance from the sea of the highest {HIGH_GROUND_SHARE:.0%} of the land"},
    ]


def _shortlist(pool: List[Dict[str, Any]], count: int) -> List[Dict[str, Any]]:
    """The most different cards of the pool, in the order they were picked.

    The first seed first, then each time the card whose relief agrees least
    with the nearest of those already picked.
    """
    if not pool:
        return []
    picks = [pool[0]]
    nearest = {id(card): 1.0 - (relief_agreement(card["signature"], pool[0]["signature"]) or 0.0)
               for card in pool[1:]}
    remaining = list(pool[1:])
    while remaining and len(picks) < count:
        best = max(remaining, key=lambda card: nearest[id(card)])
        picks.append(best)
        remaining.remove(best)
        for card in remaining:
            gap = 1.0 - (relief_agreement(card["signature"], best["signature"]) or 0.0)
            nearest[id(card)] = min(nearest[id(card)], gap)
    return picks


def wire_card(card: Mapping[str, Any]) -> Dict[str, Any]:
    """A card as the browser receives it."""
    row = {key: copy.deepcopy(card[key]) for key in
           ("seed", "search_seed", "inputs_hash", "thumbnail", "traits", "preview",
            "contract", "variation_kind") if key in card}
    return row


def _stamped(card: Dict[str, Any], *, search_seed: int, stamp: str) -> Dict[str, Any]:
    card["search_seed"] = int(search_seed)
    card["inputs_hash"] = stamp
    card["variation_kind"] = PROMISE_KIND
    card["contract"] = {"passed": True, "status": "import", "fully_evaluated": True,
                        "checks": card_checks(card)}
    return card


def seed_stream(search_seed: int, budget: int) -> List[int]:
    """The seeds a search tries, as Generate draws its own."""
    rng = np.random.default_rng(int(search_seed))
    return [int(value) for value in rng.integers(1, 2_147_483_647, size=int(budget))]


_CARDS: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_CARDS_MAX = 96
_CARDS_LOCK = threading.Lock()


def _cached_card(inputs, terrain, stamp, seed, width, height):
    key = (stamp, int(seed), int(width), int(height))
    with _CARDS_LOCK:
        cached = _CARDS.get(key)
        if cached is not None:
            _CARDS.move_to_end(key)
            return copy.deepcopy(cached)
    card = draw_card(inputs, terrain, seed, width=width, height=height)
    with _CARDS_LOCK:
        _CARDS[key] = copy.deepcopy(card)
        while len(_CARDS) > _CARDS_MAX:
            _CARDS.popitem(last=False)
    return card


def search(inputs: Mapping[str, Any], terrain: Mapping[str, Any], *,
           count: int = DEFAULT_COUNT, search_seed: int = 60613, plan_only: bool = False,
           on_progress: Callable[[Dict[str, Any]], None] | None = None,
           cancelled: Callable[[], bool] | None = None) -> Dict[str, Any]:
    """Draw a seed stream's cards for this map and keep the most different.

    The first two seeds decide the plan (:func:`plan`); ``plan_only`` stops
    there. A map that leaves the relief to nobody but its author returns
    the plan and no cards.
    """
    if count not in COUNTS:
        raise ValueError("Choose 6, 9 or 12 candidates.")
    stamp = inputs_hash(inputs, terrain)
    width, height = card_grid(terrain)
    seeds = seed_stream(search_seed, max(2, count * SEEDS_PER_CARD))
    pool: List[Dict[str, Any]] = []
    metadata = {"search_seed": int(search_seed), "inputs_hash": stamp,
                "resolution": [width, height], "requested_count": count}
    budget = 2 if plan_only else len(seeds)

    def report(results):
        if on_progress:
            on_progress(copy.deepcopy({**metadata, "completed": len(pool), "budget": budget,
                                       "plan": planned, "results": results}))

    planned = None
    for index, seed in enumerate(seeds[:budget]):
        if cancelled and cancelled():
            raise InterruptedError("Candidate search cancelled")
        card = _stamped(_cached_card(inputs, terrain, stamp, seed, width, height),
                        search_seed=search_seed, stamp=stamp)
        pool.append(card)
        if index == 1:
            planned = plan(inputs, terrain, pool[0], pool[1])
            if planned["variety"] == "none" or plan_only:
                break
        if planned is not None:
            report([wire_card(row) for row in _shortlist(pool, count)])
        else:
            report([])
    selected = [] if planned is None or planned["variety"] == "none" or plan_only \
        else _shortlist(pool, count)
    return {**metadata, "plan": planned, "budget": budget, "completed": len(pool),
            "result_count": len(selected), "results": [wire_card(row) for row in selected]}


# ---------------------------------------------------------------------------
# The promise, kept and checked
# ---------------------------------------------------------------------------

def promise_extra(inputs: Mapping[str, Any], terrain: Mapping[str, Any],
                  candidate: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """What the build of a chosen card records beyond Generate's promise.

    The card is drawn again from the build's own request, so the record is
    the server's measurement, not the browser's account of it.
    """
    if not isinstance(candidate, Mapping) or candidate.get("variation_kind") != PROMISE_KIND:
        return None
    width, height = card_grid(terrain)
    card = _stamped(_cached_card(inputs, terrain, inputs_hash(inputs, terrain),
                                 int(candidate["seed"]), width, height),
                    search_seed=int(candidate.get("search_seed") or 0),
                    stamp=inputs_hash(inputs, terrain))
    signature = card["signature"]
    return {
        "kind": PROMISE_KIND,
        "traits": card["traits"],
        "signature": [[None if not math.isfinite(value) else round(float(value), 1)
                       for value in row] for row in signature],
        "contract": card["contract"],
        "resolution": [width, height],
    }


def saved_checks(world_dir: str, record: Optional[Mapping[str, Any]]
                 ) -> Optional[List[Dict[str, Any]]]:
    """The chosen card's promises, answered by the saved world.

    The saved land and heights are averaged onto the card's grid and
    measured there exactly as the card was.
    """
    if not isinstance(record, Mapping) or record.get("kind") != PROMISE_KIND:
        return None
    from .card_climate import downsample
    from .config import CONFIG
    from .manifest import read_json
    from .sphere import Grid
    resolution = record.get("resolution") or [CARD_WIDTH, CARD_HEIGHT]
    try:
        width, height = int(resolution[0]), int(resolution[1])
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as fields:
            elevation = np.asarray(fields["elevation"], dtype=float)
            land_saved = np.asarray(fields["land"], dtype=bool)
    except (OSError, KeyError, ValueError, TypeError, IndexError):
        return None
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius = float(saved.get("radius_km") or CONFIG.radius_km)
    land = downsample(land_saved.astype(float), height, width) >= 0.5
    heights = downsample(np.where(land_saved, elevation, 0.0), height, width)
    share = downsample(land_saved.astype(float), height, width)
    with np.errstate(invalid="ignore", divide="ignore"):
        heights = np.where(share > 0, heights / np.maximum(share, 1e-9),
                           downsample(elevation, height, width))
    grid = Grid(width, height, radius)
    traits = measure(grid, heights, land)
    card_signature = np.array([[np.nan if value is None else value for value in row]
                               for row in record.get("signature") or []], dtype=float)
    agreement = relief_agreement(card_signature, _signature(heights, land))
    values = {"relief_agreement": None if agreement is None else round(agreement, 3),
              "high_ground_inland_km": traits["high_ground_inland_km"]}
    from .candidate_promise import _actual
    checks = []
    for card in ((record.get("contract") or {}).get("checks") or []):
        value = values.get(card.get("metric"))
        passed = value is not None and float(card["low"]) <= value <= float(card["high"])
        check = {**card, "value": value, "passed": bool(passed),
                 "basis": "saved_simulation"}
        check["actual"] = _actual(check)
        checks.append(check)
    return checks


def thumbnail_bytes(card: Mapping[str, Any]) -> bytes:
    """A card's picture as JPEG bytes (for tests and evidence)."""
    return base64.b64decode(str(card["thumbnail"]).split(",", 1)[1])
