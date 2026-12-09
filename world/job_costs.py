"""Machine-local quotes for heavy Studio actions, without starting the work."""

from collections.abc import Iterable, Mapping
import math

from .generation_preflight import MIB, PEAK_MEMORY_MARGIN, _duration, _format_bytes, _measured_peak
from .ui_text import Text, sidecars


def machine_room(*, reclaim: bool = True) -> tuple[int, int]:
    if not reclaim:
        from .plate_memory import machine_memory

        return machine_memory()
    from .read_caches import room_for_work

    return room_for_work()


def cost(peak: int, seconds: float, *, room: tuple[int, int],
         smaller: Iterable[tuple[Text, int]] = (), fallback: Text,
         reserve: int = 0) -> dict:
    """Quote peak RAM and elapsed time. Candidates are largest first."""
    available, total = room
    fits = peak + reserve <= available if total or available else None
    time = _duration(max(1, seconds))
    memory = _format_bytes(peak)
    free = _format_bytes(available)
    summary = (Text("On this machine, about {time} and {memory} of memory. {free} free now.",
                    time=time, memory=memory, free=free) if fits is not None else
               Text("About {time} and {memory} of memory. Available memory could not be read.",
                    time=time, memory=memory))
    option = error = None
    if fits is False:
        option = next((label for label, size in smaller if size + reserve <= available), fallback)
        if reserve:
            error = Text("This job needs about {memory} of memory and keeps {reserve} spare. "
                         "{free} is free now. {option}", memory=memory,
                         reserve=_format_bytes(reserve), free=free, option=option)
        else:
            error = Text("This job needs about {memory} of memory and {free} is free now. {option}",
                         memory=memory, free=free, option=option)
    return sidecars({"peak_bytes": peak, "seconds": round(seconds, 1), "available_bytes": available,
                     "total_bytes": total, "fits": fits, "text": summary, "smaller": option,
                     "error": error})


def refinement_cost(cells: int, parent_cells: int) -> tuple[int, float]:
    """A local solve prices its fine cells and the saved fields it reads.

    Use Create's serial peak curve as the ceiling for the fine grid, and
    use the local rebuild phase table for the ground and water work.
    """
    from .build_estimate import PHASE_SHARES, REFERENCE_SECONDS

    quick_cells = 720 * 360
    shares = PHASE_SHARES["local_rebuild"]["quick"]
    ground = sum(shares[phase] for phase in ("sculpt", "climate", "hydrology"))
    seconds = 2 + REFERENCE_SECONDS["local_rebuild"]["quick"] * ground * cells / quick_cells
    return int(_measured_peak(cells, 1) * PEAK_MEMORY_MARGIN + parent_cells * 240), seconds


def render_cost(plan: Mapping, *, room: tuple[int, int] | None = None) -> dict:
    from .large_maps import SECONDS_FIXED, SECONDS_PER_MEGAPIXEL
    from .render_studio import RESOLUTIONS, SINGLE_IMAGE_MAX_WIDTH

    width, height = (plan["resolution"][key] for key in ("width", "height"))
    tile = plan["tile_size"]
    layer_count = len(plan["layer_ids"])
    simulation = plan["honesty"]["simulation"] or {}
    cells = simulation.get("columns", 0) * simulation.get("rows", 0)
    # The renderer walks one tile and one layer at a time. A whole RGBA
    # sheet only exists on the single-image path. Source fields and optional
    # detail noise are retained across the tiles.
    source_bytes = cells * (256 if plan["detail"] else 160)

    def peak(w, h):
        sheet = 4 * w * h if max(w, h) <= SINGLE_IMAGE_MAX_WIDTH else 0
        return 192 * MIB + source_bytes + 64 * min(w, tile) * min(h, tile) + sheet

    # Compare each rendered layer's pixels to the timed large-map raster
    # pass. The layers write in series, so extra cores cannot divide this.
    seconds = SECONDS_FIXED + width * height / 1e6 * layer_count * SECONDS_PER_MEGAPIXEL["png"]
    candidates = ((Text("Choose a render around {width} × {height} px.", width=w, height=h),
                   peak(w, h))
                  for w, h in ((row["width"], max(1, round(height * row["width"] / width)))
                               for row in reversed(RESOLUTIONS) if not row.get("print"))
                  if max(w, h) < max(width, height))
    return cost(peak(width, height), seconds, room=room if room is not None else machine_room(),
                smaller=candidates, fallback=Text("Choose a smaller canvas or free some memory."))


def history_work(width: int, height: int, duration: float, step: float, interval: float,
                 *, previous: float = 0, source_cells: int = 0) -> tuple[int, float]:
    """Price the time steps and the snapshots that stay live until saving.

    The default 240 × 120, 420 Myr cycle with 22 eras took 16.1 s and
    175 MiB RSS on the Linux reference laptop, including frame PNGs and its checkpoint.
    Memory includes headroom for the saved arrays and their packing.
    """
    cells = width * height
    snapshots = 1 + math.ceil(duration / interval)
    steps = math.ceil((duration - previous) / step)
    peak = 128 * MIB + cells * (512 + 240 * snapshots) + source_cells * 160
    seconds = 2 + cells / (240 * 120) * (steps * 0.11 + snapshots * 0.22)
    return peak, seconds


def continent_cost(solved_cells: int, tiles: int, *, room: tuple[int, int]) -> dict:
    from .continent_generation import WORKER_BYTES, tile_workers
    from .continents import SECONDS_PER_CELL, SECONDS_TO_READ_WORLD

    tiles = max(1, tiles)
    workers = tile_workers(tiles, WORKER_BYTES, *room)
    seconds = SECONDS_TO_READ_WORLD + solved_cells * SECONDS_PER_CELL * math.ceil(tiles / workers) / tiles
    return cost(WORKER_BYTES * workers, seconds, room=room,
                fallback=Text("Choose a smaller map area or free some memory."))


def seasonal_plates_cost(width: int, height: int, source_cells: int, *,
                         months: int = 12,
                         widths: Iterable[tuple[int, int]] = (),
                         room: tuple[int, int] | None = None) -> dict:
    """Price twelve monthly satellite-look plates plus a looping GIF.

    Twelve monthly scalar grids live on the native simulation grid while
    each plate is painted, projected and streamed into the ZIP and GIF one
    month at a time (no whole-year RGBA stack is kept in memory).
    """
    source_bytes = max(int(source_cells), 1) * 260

    def peak(w: int, h: int) -> int:
        # Output frame buffers: RGB/RGBA plate, optional projection warp,
        # palette quantization for the GIF frame, and Python/Pillow overhead.
        return int(160 * MIB + source_bytes + 28 * int(w) * int(h))

    megapixels = max(int(width) * int(height), 1) / 1e6
    seconds = 2.0 + max(int(source_cells), 1) * 4.5e-6 + max(int(months), 1) * (0.18 + 0.55 * megapixels)
    candidates = (
        (Text("Choose plates {width} px wide.", width=w), peak(w, h))
        for w, h in sorted(widths, key=lambda pair: pair[0], reverse=True)
        if w < width
    )
    return cost(peak(width, height), seconds,
                room=room if room is not None else machine_room(),
                smaller=candidates,
                fallback=Text("Choose a smaller plate width or free some memory."))


#: Reference wall time (seconds) and peak working memory (bytes) per detail
#: tier for one ring sheet built through world/flat_world.py. Rings inside a
#: system run one at a time, so wall time scales with the number of rings
#: while peak memory tracks the finest single ring in the system.
_RING_TIER_SECONDS = {"sketch": 6.0, "quick": 18.0, "full": 55.0}
_RING_TIER_PEAK_BYTES = {"sketch": 220 * MIB, "quick": 420 * MIB, "full": 1150 * MIB}


def ring_system_cost(rings: Iterable[Mapping], *,
                     room: tuple[int, int] | None = None) -> dict:
    """Price building a system of 2–5 rings (about one ring build per ring).

    Rings are built sequentially inside one world folder, freeing arrays
    between sheets, so peak RAM is the largest single ring's working peak
    plus modest system headroom while elapsed time is the sum across rings.
    """
    ring_list = list(rings)
    if not ring_list:
        raise ValueError("A ring system must have at least one ring.")
    per_ring = []
    peak = 0
    total_seconds = 0.0
    for row in ring_list:
        tier = str(row.get("detail") or "sketch").strip().lower()
        if tier not in _RING_TIER_SECONDS:
            tier = "sketch"
        ring_peak = _RING_TIER_PEAK_BYTES[tier]
        ring_seconds = _RING_TIER_SECONDS[tier]
        if row.get("role") == "planet":
            from .generation_preflight import tier_estimate_bytes
            ring_peak = tier_estimate_bytes(tier)
            ring_seconds = {"sketch": 17.0, "quick": 55.0, "full": 320.0}[tier]
        peak = max(peak, ring_peak)
        total_seconds += ring_seconds
        per_ring.append({
            "id": str(row.get("id") or ""),
            "name": str(row.get("name") or ""),
            "detail": tier,
            "peak_bytes": ring_peak,
            "seconds": ring_seconds,
        })
    # Modest headroom for system metadata and primary-root sync.
    peak += 32 * MIB
    smaller = []
    if peak > _RING_TIER_PEAK_BYTES["quick"] + 32 * MIB:
        smaller.append((Text("Choose Quick detail for each ring."), _RING_TIER_PEAK_BYTES["quick"] + 32 * MIB))
    if peak > _RING_TIER_PEAK_BYTES["sketch"] + 32 * MIB:
        smaller.append((Text("Choose Sketch detail for each ring."), _RING_TIER_PEAK_BYTES["sketch"] + 32 * MIB))
    result = cost(
        peak,
        total_seconds,
        room=room if room is not None else machine_room(),
        smaller=smaller,
        fallback=Text("Choose fewer rings or a lower detail level, or free some memory."),
    )
    result["ring_count"] = len(per_ring)
    result["per_ring"] = per_ring
    return result


def ring_system_rebuild_cost(rings: Iterable[Mapping], *,
                             rebuild_ids: Iterable[str] = (),
                             story_pass: bool = False,
                             room: tuple[int, int] | None = None) -> dict:
    """Price an Edit world setup rebuild on a saved ring system.

    Full ring rebuilds cost about one ring build per affected ring (sequential
    peak memory, summed elapsed time). Toggling ``shared_story`` alone keeps
    every ring's terrain and climate and runs a lightweight cross-ring story
    pass across the system.
    """
    ring_list = list(rings)
    rebuild_set = {str(rid) for rid in rebuild_ids}
    rebuilt = [row for row in ring_list if str(row.get("id") or "") in rebuild_set]
    peak = 0
    total_seconds = 0.0
    for row in rebuilt:
        tier = str(row.get("detail") or "sketch").strip().lower()
        if tier not in _RING_TIER_SECONDS:
            tier = "sketch"
        peak = max(peak, _RING_TIER_PEAK_BYTES[tier])
        total_seconds += _RING_TIER_SECONDS[tier]
    if story_pass:
        peak = max(peak, 128 * MIB)
        total_seconds += max(2.0, 1.5 * len(ring_list))
    if peak == 0:
        peak = 128 * MIB
        total_seconds = 2.0
    peak += 32 * MIB
    smaller = []
    if peak > _RING_TIER_PEAK_BYTES["quick"] + 32 * MIB:
        smaller.append((Text("Rebuild one ring at a time or free some memory."), _RING_TIER_PEAK_BYTES["quick"] + 32 * MIB))
    result = cost(
        peak,
        total_seconds,
        room=room if room is not None else machine_room(),
        smaller=smaller,
        fallback=Text("Free some memory before rebuilding this ring system."),
    )
    result["ring_count"] = len(rebuilt)
    result["story_pass"] = bool(story_pass)
    return result
