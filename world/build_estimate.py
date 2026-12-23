"""What a build is expected to take, phase by phase, before it starts.

A build's time left is read from its phases (world/progress.py): each phase
counts in the bar by its share of the build, and each finished phase says how
this run's pace compares with the one expected. That needs a figure for every
phase before the first has run, and the figure depends on the kind of build:
a new Full world spends half its time on the climate, a whole rebuild spends
most of its time naming, writing and drawing, and a local rebuild solves the
climate and water again only where the edit reached.

The figures come from this machine's own finished builds of the same grid and
kind when there are any (build_history.json keeps each build's phases), and
otherwise from the reference builds below. The band shown until a phase has
finished is the one the preflight quotes for a new world, so Create and the
build window agree; a rebuild's is built the same way around its own figure.
"""

from __future__ import annotations

import statistics
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from .progress import Prior

#: The kinds of build whose phases are timed alike. A story-only rebuild
#: (it starts at the names), a peoples-only one and one that keeps the
#: terrain and starts at the climate run the later phases of a whole rebuild,
#: so they read its figures for the phases they run.
FAMILY = {
    "generation": "generation",
    "rebuild": "rebuild",
    "names_rebuild": "rebuild",
    "peoples_rebuild": "rebuild",
    "climate_rebuild": "rebuild",
    "local_rebuild": "local_rebuild",
}

# Re-derived 17 November 2026 (generator epoch 193) from the phases today's
# pipeline records in build_history.json, on the reference machine (M5 Pro):
#
# - Quick, every family, measured: Balanced seed 4242 at 720 x 360, the two
#   new worlds, three whole rebuilds and ten local rebuilds of one Paint land
#   stroke that the routing measurements built that day; each
#   phase is the median over the family's runs (new worlds 34.4 and 29.6 s,
#   whole rebuilds 27.2-30.7 s, local rebuilds 22.6-26.4 s).
# - Sketch new world, measured: Studio's starter brief, seed 20260914, one
#   build through scripts/benchmark_generation.py (14.7 s, 14.4 s in phases).
# - Full new world: its two climate phases are the 13 November tier
#   reference's (docs/PERFORMANCE.md: 16.1 and 21.5 s of 95.8 s); every other
#   phase is today's Quick phase times the October ratio of its Full share to
#   its Quick share (how that phase grows from Quick to Full), scaled to fill
#   the rest.
# - Sketch and Full rebuilds and local rebuilds: today's Quick phases times
#   the October ratio of that tier's share to Quick's, normalised; a Full
#   whole rebuild's two climate phases take the Full new world's seconds,
#   since both solve the same climate. The same ratio applied to the Quick
#   new world gives the measured Sketch new world within 0.04 of every share.
#
# Since the 18 October figures these replace (main at 56501422, the record in
# docs/scientific-evidence/estimates-memory-2026-10-18), the compiled kernels
# took the climate from about half of a Full build to two-fifths, and the
# data maps and styles grew while the lore and handbooks shrank, so the bar
# sat on the maps and raced through the climate. Shares of the build's wall
# clock from its first phase to its last; the rebuild pipeline counts dossier,
# lore and handbooks under "names" and the roads and realms under "fantasy",
# as world/progress.py's RESIM_PIPELINE does. A "sculpt" phase is a local
# rebuild's ground read back and worn again before the climate opens.
PHASE_SHARES: Dict[str, Dict[str, Dict[str, float]]] = {
    "generation": {
        "sketch": {"tectonics": .028, "climate": .056, "glaciation": .002, "hydrology": .042,
                   "climate_final": .097, "biomes": .007, "resources": .042,
                   "civilisation": .014, "fantasy": .002, "settlement": .021, "names": .097,
                   "dossier": .007, "lore": .042, "maps": .326, "handbooks": .014,
                   "styles": .203},
        "quick": {"tectonics": .041, "climate": .118, "glaciation": .006, "hydrology": .068,
                  "climate_final": .191, "biomes": .011, "resources": .060,
                  "civilisation": .013, "fantasy": .003, "settlement": .024, "names": .068,
                  "dossier": .005, "lore": .043, "maps": .205, "handbooks": .006,
                  "styles": .138},
        "full": {"tectonics": .044, "climate": .168, "glaciation": .012, "hydrology": .095,
                 "climate_final": .224, "biomes": .014, "resources": .060,
                 "civilisation": .012, "fantasy": .004, "settlement": .027, "names": .042,
                 "dossier": .005, "lore": .022, "maps": .135, "handbooks": .002,
                 "styles": .134},
    },
    "rebuild": {
        "sketch": {"tectonics": .024, "sculpt": .002, "climate": .039, "glaciation": .003,
                   "hydrology": .035, "climate_final": .063, "biomes": .005,
                   "resources": .046, "civilisation": .009, "fantasy": .025, "names": .115,
                   "maps": .467, "styles": .167},
        "quick": {"tectonics": .047, "sculpt": .002, "climate": .134, "glaciation": .007,
                  "hydrology": .072, "climate_final": .199, "biomes": .011,
                  "resources": .065, "civilisation": .014, "fantasy": .036, "names": .083,
                  "maps": .178, "styles": .152},
        "full": {"tectonics": .085, "sculpt": .002, "climate": .144, "glaciation": .009,
                 "hydrology": .119, "climate_final": .192, "biomes": .014, "resources": .068,
                 "civilisation": .014, "fantasy": .050, "names": .051, "maps": .132,
                 "styles": .120},
    },
    # A local rebuild solves no plates and no glaciers and runs the climate
    # once, over the edit's reach.
    "local_rebuild": {
        "sketch": {"sculpt": .150, "climate": .162, "hydrology": .035, "biomes": .009,
                   "resources": .080, "civilisation": .012, "fantasy": .033, "names": .107,
                   "maps": .234, "styles": .178},
        "quick": {"sculpt": .193, "climate": .110, "hydrology": .070, "biomes": .018,
                  "resources": .099, "civilisation": .013, "fantasy": .035, "names": .101,
                  "maps": .179, "styles": .182},
        "full": {"sculpt": .289, "climate": .131, "hydrology": .090, "biomes": .021,
                 "resources": .093, "civilisation": .011, "fantasy": .036, "names": .081,
                 "maps": .098, "styles": .150},
    },
}

#: A whole build on the reference machine, wall clock in seconds. The new
#: world figures are the 22 November 2026 median times to world ready at
#: epoch 212. See the matching bands in world/generation_preflight.py.
#: The rebuild figures were measured on 10 November 2026 (epoch 126) on the
#: same machine, busy with other work: Studio's starter brief, seed 20260914,
#: each tier's new world, then rebuilt whole and locally with one 300 m
#: hollow on unglaciated interior lowland. Whole: Sketch 17.7 and 20.9 s,
#: Quick 45.5 s, Full 243.9 and 134.9 s; local: Sketch 22.8, 31.4, 16.6 and
#: 17.2 s, Quick 40.8 and 37.5 s, Full 106.7 s; each scaled by the ratio of
#: the preflight's new worlds to that run's (Sketch 20.0 and 23.4 s, Quick
#: 40.7 s, Full 161.6 s). The 18 October figures these replace were scaled
#: from a slower record and quoted a Quick local rebuild that took 34-40 s as
#: "15-30 sec". A local rebuild's wall clock holds the 2-30 s it spends
#: reading its saved ground back, its "sculpt" phase. When the new worlds were
#: re-measured on 13 November 2026 (Sketch 20.4 -> 14.6 s, Quick 46.2 -> 31.1 s,
#: Full 145.6 -> 95.8 s), the rebuilds moved by the same ratio, as the scaling
#: above says; the rebuilds themselves were not timed again.
REFERENCE_SECONDS: Dict[str, Dict[str, float]] = {
    "generation": {"sketch": 14.9, "quick": 27.4, "full": 81.5},
    "rebuild": {"sketch": 13.0, "quick": 34.7, "full": 111.9},
    "local_rebuild": {"sketch": 13.5, "quick": 30.0, "full": 63.2},
}

#: Ratio of fallback to compiled time across the two climate phases. The
#: 22 November reference measured 4.5 / 2.1 s at Sketch, 33.8 / 8.4 s at Quick
#: and 277.7 / 37.5 s at Full (sum of the two phase medians for each recipe).
CLIMATE_WITHOUT_KERNEL = {"sketch": 2.1, "quick": 4.0, "full": 7.4}
CLIMATE_PHASES = ("climate", "climate_final")
#: The phases a new world and a rebuild run alike, so a new world's timing of
#: them says how fast this machine rebuilds.
SIMULATION_PHASES = ("tectonics", "climate", "glaciation", "hydrology", "climate_final",
                     "biomes", "resources")

#: The plate stage of the twelve-plate set timed on 22 November 2026.
#: Selected plates scale by delivered pixels and supersampling.
PLATE_STAGE_SECONDS = 731.9

#: The band around a reference figure, as the preflight draws its own, and
#: around one read from this machine's builds (the preflight's single-build
#: band is 0.75-1.5; phases from several builds are steadier than one total).
REFERENCE_BAND = (0.8, 1.5)
HISTORY_BAND = (0.85, 1.3)
#: How many of this machine's latest matching builds are read.
HISTORY_ROWS = 5


def reference_seconds(kind: str, tier: str) -> Dict[str, float]:
    """Each phase's seconds on the reference machine for ``kind`` at ``tier``."""
    family = FAMILY.get(kind, "rebuild")
    shares = PHASE_SHARES[family].get(tier) or PHASE_SHARES[family]["full"]
    total = REFERENCE_SECONDS[family].get(tier) or REFERENCE_SECONDS[family]["full"]
    seconds = {key: share * total for key, share in shares.items()}
    from .transport_kernel import available
    if not available():
        factor = CLIMATE_WITHOUT_KERNEL.get(tier, CLIMATE_WITHOUT_KERNEL["full"])
        for key in CLIMATE_PHASES:
            if key in seconds:
                seconds[key] *= factor
    return seconds


def _matching_history(history: Sequence[Mapping[str, Any]], family: str,
                      width: int, height: int) -> list:
    from .build_history import timing_machine
    machine = timing_machine()
    rows = []
    for row in reversed(list(history or [])):
        workload = row.get("workload") if isinstance(row, Mapping) else None
        if (isinstance(workload, Mapping)
                and FAMILY.get(str(workload.get("build_kind"))) == family
                and workload.get("machine") == machine
                and row.get("width") == width and row.get("height") == height
                and isinstance(row.get("phases"), list)):
            rows.append(row)
        if len(rows) >= HISTORY_ROWS:
            break
    return rows


def _history_seconds(rows: Sequence[Mapping[str, Any]]) -> Dict[str, float]:
    """Each phase's median over this machine's matching builds. Plates are
    left out: how long they take is a question of which were drawn."""
    seen: Dict[str, list] = {}
    for row in rows:
        for phase in row["phases"]:
            if not isinstance(phase, Mapping) or phase.get("key") == "plates":
                continue
            seconds = phase.get("seconds")
            if isinstance(seconds, (int, float)) and seconds >= 0:
                seen.setdefault(str(phase.get("key")), []).append(float(seconds))
    return {key: statistics.median(values) for key, values in seen.items()}


def _outside_phases(rows: Sequence[Mapping[str, Any]]) -> float:
    """The median of what this machine's matching builds spent outside their
    phases: a local rebuild reads its saved ground back and works out the
    edit's area before its first phase opens, a Full one for half a minute."""
    spent = []
    for row in rows:
        seconds = row.get("seconds")
        phases = [phase.get("seconds") for phase in row["phases"] if isinstance(phase, Mapping)]
        if isinstance(seconds, (int, float)) and all(isinstance(value, (int, float)) for value in phases):
            spent.append(max(0.0, float(seconds) - sum(phases)))
    return statistics.median(spent) if spent else 0.0


def _plate_seconds(cfg: Any, tier: str, request: Mapping[str, Any]) -> float:
    """The reference plate stage for the plates this build was asked for."""
    from .generation_preflight import _reference_plate_work, selected_shape
    options = {**dict(request.get("selection") or {}),
               "quality": request.get("quality") or "publication"}
    if request.get("label_output"):
        options["label_output"] = request["label_output"]
    shape = selected_shape(cfg, tier=tier, atlas=True, atlas_options=options)
    return PLATE_STAGE_SECONDS * _reference_plate_work(cfg, shape)


def plate_pace(history: Sequence[Mapping[str, Any]], width: int, height: int) -> Optional[float]:
    """Seconds this machine took to draw one plate of a world on this grid:
    the median over its latest builds of any kind that drew plates, of the
    plate stage over the plates it drew (not those kept from the last build).
    None when it has drawn none yet."""
    from .build_history import timing_machine
    machine = timing_machine()
    paces = []
    for row in reversed(list(history or [])):
        workload = row.get("workload") if isinstance(row, Mapping) else None
        if (not isinstance(workload, Mapping) or workload.get("machine") != machine
                or row.get("width") != width or row.get("height") != height
                or not row.get("atlas") or not isinstance(row.get("phases"), list)):
            continue
        drawn = row.get("drawn_plate_count")
        if drawn is None and FAMILY.get(str(workload.get("build_kind"))) == "generation":
            drawn = row.get("completed_plate_count")
        seconds = sum(float(phase.get("seconds") or 0.0) for phase in row["phases"]
                      if isinstance(phase, Mapping) and phase.get("key") == "plates")
        if isinstance(drawn, int) and drawn > 0 and seconds > 0:
            paces.append(seconds / drawn)
        if len(paces) >= HISTORY_ROWS:
            break
    return statistics.median(paces) if paces else None


def _band(total: float, measured: bool) -> tuple:
    """A band around a figure, rounded as the preflight rounds its own: the
    reference band, or a narrower one around this machine's own phases."""
    from .generation_preflight import _rounded_duration_range
    low, high = HISTORY_BAND if measured else REFERENCE_BAND
    return tuple(_rounded_duration_range(total * low, total * high))


def _generation_band(cfg: Any, tier: str, request: Mapping[str, Any],
                     history: Sequence[Mapping[str, Any]],
                     memory_profile: str, source_kind: str) -> Optional[tuple]:
    """The band Create's preflight quoted for this new world."""
    from .generation_preflight import memory_estimate, selected_shape, time_estimate
    draw = bool(request.get("draw"))
    options = ({**dict(request.get("selection") or {}),
                "quality": request.get("quality") or "publication",
                **({"label_output": request["label_output"]}
                   if request.get("label_output") else {})} if draw else None)
    workers = memory_estimate(cfg)["climate_workers"]
    shape = selected_shape(cfg, tier=tier, atlas=draw, atlas_options=options,
                           atlas_source=bool(request.get("later")) or None,
                           climate_workers=workers, memory_profile=memory_profile,
                           source_kind=source_kind)
    timing = time_estimate(history, cfg=cfg, shape=shape)
    band = timing.get("range_seconds") or timing.get("reference_range_seconds")
    return tuple(band) if band else None


def _earth_band(earth: str, tier: str, memory_profile: str) -> Optional[tuple]:
    """The band round what Create's Earth card quoted for the globe: read as
    an invented world, one the card said takes ten minutes opened on "about
    30 to 89 seconds left"."""
    if tier not in ("quick", "full"):
        return None
    from .real_earth import build_cost
    mode = "observed" if earth == "observed" else "simulated"
    return _band(float(build_cost(tier, memory_profile, mode)["seconds"]), False)


def _rebuild_skips(kind: str) -> tuple:
    """The phases ``kind`` of rebuild does not run, as world/override.py skips them."""
    from .override import LOCAL_SKIPPED_PHASES
    from .stage_checkpoint import (CLIMATE_SKIPPED_PHASES, SKIPPED_PHASES,
                                   TERRAIN_SKIPPED_PHASES)
    return {"names_rebuild": SKIPPED_PHASES, "peoples_rebuild": TERRAIN_SKIPPED_PHASES,
            "climate_rebuild": CLIMATE_SKIPPED_PHASES,
            "local_rebuild": LOCAL_SKIPPED_PHASES}.get(kind, ())


def plates_to_draw(summary: Optional[Mapping[str, Any]], ground: Any = None
                   ) -> Optional[Tuple[int, int]]:
    """How many plates a rebuilt world has (its last ``world_summary.json``'s
    ``atlas_plates``) and how many a rebuild is expected to draw again: all
    of them, or with ``ground`` (a local rebuild's ground footprint) only
    those it reaches, as the rebuild keeps each plate framed away from the
    area it solves (world/override.py ``_render_plates``). None when the
    world has no plates."""
    plates: Dict[str, Mapping[str, Any]] = {}
    for row in (summary or {}).get("atlas_plates") or []:
        if isinstance(row, Mapping) and (row.get("source_file") or row.get("file")):
            plates.setdefault(str(row.get("source_file") or row.get("file")), row)
    if not plates:
        return None
    if ground is None:
        return len(plates), len(plates)
    import numpy as np
    from types import SimpleNamespace
    from .local_peoples import MARGIN_CELLS, _dilate
    from .stage_checkpoint import plate_reach
    ground = np.asarray(ground, dtype=bool)
    grid = SimpleNamespace(h=ground.shape[0], w=ground.shape[1])
    reached = _dilate(ground, MARGIN_CELLS)
    drawn = sum(1 for row in plates.values() if (reached & plate_reach(row, grid)).any())
    return len(plates), drawn


def quote(kind: str, *, width: int, height: int, atlas: bool = False,
          history: Optional[Sequence[Mapping[str, Any]]] = None,
          plates: Optional[Tuple[int, int]] = None,
          finish: Optional[Mapping[str, Any]] = None,
          skip: Optional[Sequence[str]] = None) -> Optional[Dict[str, Any]]:
    """The band a rebuild's window will open with, for the review before it:
    ``{"range_seconds", "range_text", "basis", "text"}``, or None. The texts
    are ``Text`` (world/ui_text.py); a route sends them with ``sidecars()``.
    ``plates`` (:func:`plates_to_draw`) prices only the plates the rebuild
    draws again, as its own bar counts them (:func:`prior`). ``finish`` is
    the world's last ``atlas_render`` (its quality and sheets), which the
    rebuild draws its plates to again (world/override.py)."""
    from dataclasses import replace
    from .config import CONFIG
    from .generation_preflight import _duration, _range_text
    skip = (_rebuild_skips(kind) if skip is None else tuple(skip)) + (() if atlas else ("plates",))
    from .generation_quality import apply_atlas_finish
    finish = finish if isinstance(finish, Mapping) else {}
    quality = str(finish.get("quality") or "publication")
    # Without the world's own finish the plates were priced at publication
    # size and supersampling: the example world (Quick, draft plates) on a
    # machine that had timed no plate yet was quoted "about 8-13 min" for an
    # 84-second rebuild.
    request = {"draw": bool(atlas), "selection": dict(finish.get("selection") or {}),
               "quality": quality}
    cfg = apply_atlas_finish(replace(CONFIG, width=int(width), height=int(height)), quality)
    expected = prior(kind, cfg, skip=skip, atlas_request=request, history=history,
                     plates=plates)
    if expected is None:
        return None
    band = [int(expected.band[0]), int(expected.band[1])]
    from .ui_text import Text
    text = _range_text(band, _duration)
    said = (Text("About {time} on this machine, from its own rebuilds.", time=text)
            if expected.basis == "history" else
            Text("About {time} on the reference machine; this one has not timed a rebuild "
                 "like it yet.", time=text))
    return {"range_seconds": band, "range_text": text, "basis": expected.basis,
            "text": said}


def prior(kind: str, cfg: Any, *, skip: Sequence[str] = (),
          atlas_request: Optional[Mapping[str, Any]] = None,
          history: Optional[Sequence[Mapping[str, Any]]] = None,
          memory_profile: str = "standard",
          source_kind: str = "procedural",
          plates: Optional[Tuple[int, int]] = None) -> Optional[Prior]:
    """What ``kind`` of build on ``cfg``'s grid is expected to take, phase by
    phase, on this machine. None when it cannot be worked out: the bar then
    keeps its fixed weights and the time left its straight line.

    ``plates``, for a rebuild of a world with plates: how many it has and how
    many this rebuild is expected to draw again (a local rebuild keeps those
    its edit does not reach). The plate stage is then that many plates at
    this machine's own pace (:func:`plate_pace`), or the reference stage's
    share of them."""
    from .build_history import load
    from .generation_quality import tier_for_grid
    try:
        tier = tier_for_grid(cfg.width)
        family = FAMILY.get(kind, "rebuild")
        if history is None:
            history = load()
        request = dict(atlas_request or {})
        reference = reference_seconds(kind, tier)
        rows = _matching_history(history, family, int(cfg.width), int(cfg.height))
        measured = _history_seconds(rows)
        # A phase this machine has not timed yet is the reference phase at
        # the pace of the phases it has.
        shared = [key for key in measured if reference.get(key)]
        ratio = (sum(measured[key] for key in shared)
                 / sum(reference[key] for key in shared)) if shared else 1.0
        local = bool(measured)
        if not shared and family != "generation":
            # No rebuild of this kind timed yet: this machine's new worlds of
            # the grid give its pace on the simulation phases they share.
            # Their "names" is only the naming, so it is not compared.
            built = _history_seconds(_matching_history(
                history, "generation", int(cfg.width), int(cfg.height)))
            new_world = reference_seconds("generation", tier)
            common = [key for key in built if new_world.get(key) and key in SIMULATION_PHASES]
            if common:
                ratio = (sum(built[key] for key in common)
                         / sum(new_world[key] for key in common))
                local = True
        seconds = {key: measured.get(key, value * ratio)
                   for key, value in reference.items() if key not in skip}
        each = None
        if "plates" not in skip and request.get("draw"):
            seconds["plates"] = _plate_seconds(cfg, tier, request) * ratio
            if plates is not None and plates[0] > 0:
                total_plates, to_draw = int(plates[0]), max(0, int(plates[1]))
                pace = plate_pace(history, int(cfg.width), int(cfg.height))
                each = pace if pace is not None else seconds["plates"] / total_plates
                seconds["plates"] = each * to_draw
        total = sum(seconds.values())
        if total <= 0:
            return None
        # The reference figures are wall clock; phases timed on this machine
        # leave out what its builds spent outside them, so that is added back.
        if measured:
            total += _outside_phases(rows)
        band = None
        earth = str(getattr(cfg, "real_earth", "") or "")
        if family == "generation" and earth:
            band = _earth_band(earth, tier, memory_profile)
        elif family == "generation":
            band = _generation_band(cfg, tier, request, history, memory_profile, source_kind)
        if band is None:
            band = _band(total, local)
        return Prior(seconds=seconds, band=(float(band[0]), float(band[1])),
                     basis="history" if local else "reference", plate_seconds=each)
    except Exception:  # noqa: BLE001 - an estimate never fails a build
        return None
