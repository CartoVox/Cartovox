"""The Erosion Lab: show the model working, and show what it is not.

Erosion already changes CartoVox's terrain — every world has been through it —
but an author only ever saw the finished surface. This is a non-destructive
bench: it re-runs the *same* erosion kernel on the saved elevation at reduced
resolution, shows what each of the three processes moved, and only writes
anything if the author accepts and commits to a re-simulation.

The approximation, stated rather than implied
---------------------------------------------

**A pass is not a span of time, and the passes are not a sediment budget.**
Each one solves flow on the current surface and applies one increment of
stream-power incision, one of hillslope diffusion, and a flat build-up where a
large river has lost its gradient. Material removed from a hillside is *not*
tracked downstream to where it lands. The floodplain term adds rock that came
from nowhere.

That is a legitimate way to make terrain look like water has run over it, and
an illegitimate way to answer "how much sediment reached the delta". So the
lab measures the imbalance instead of admitting it in a footnote: every preview
reports how much material each term moved and by how much the three fail to
cancel. A number is harder to skim past than an adjective.

Landscape age is the other place a plain-language label would mislead. In CartoVox
`landscape_erosional_age_myr` sets how *mature the channels look* — meander
sinuosity, braided against confined — and does not deepen a single valley. The
control says so where the author reads it.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .ui_text import Figure, Joined, Text

SCHEMA_VERSION = 1

#: Reduced resolutions the bench will run at. A preview exists to be quick;
#: an author who wants the exact surface runs the re-simulation.
PREVIEW_DIVISORS = (8, 4, 2)
DEFAULT_DIVISOR = 4

MAX_PASSES = 10


# ---------------------------------------------------------------------------
# The controls, in plain language, each with what it actually does
# ---------------------------------------------------------------------------

CONTROLS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "passes", "field": "erosion_passes",
        "label": "Rounds of erosion",
        "plain": "How many times water is routed over the land and allowed to "
                 "cut it.",
        "honest_limit": "A round is not a length of time: two rounds is not "
                        "a landscape twice as old, only one more pass of the "
                        "same cutting.",
        "min": 0, "max": MAX_PASSES, "step": 1, "default": 2,
    },
    {
        "id": "fluvial", "field": "fluvial_erosion_scale",
        "label": "River incision",
        "plain": "How hard rivers cut down. Raise it for deep gorges and "
                 "sharp divides.",
        "honest_limit": "The cut grows with the river's catchment and slope, "
                        "and is capped at 260 m a round so one pass cannot "
                        "cut through a mountain.",
        "min": 0.0, "max": 4.0, "step": 0.05, "default": 1.0,
    },
    {
        "id": "hillslope", "field": "hillslope_diffusion_scale",
        "label": "Slope creep",
        "plain": "How readily steep faces slump into the valleys below them. "
                 "Raise it for rounded hills, lower it for cliffs.",
        "honest_limit": "It smooths slopes by moving rock to the neighbouring "
                        "ground only, and carries it no further.",
        "min": 0.0, "max": 4.0, "step": 0.05, "default": 1.0,
    },
    {
        "id": "glacial", "field": "glacial_history_strength",
        "label": "Glacial scour",
        "plain": "How much the cold phases carved. Raise it for U-valleys, "
                 "fjords and till plains.",
        "honest_limit": "The ice ages carve in a stage of their own, not in "
                        "these rounds, so this preview cannot show it; the "
                        "value is used when you apply and rebuild.",
        "min": 0.0, "max": 3.0, "step": 0.05, "default": 1.0,
        "preview": False,
    },
    {
        "id": "age", "field": "landscape_erosional_age_myr",
        "label": "Landscape age",
        "plain": "How mature the river channels look: older networks wander "
                 "more and braid less.",
        "honest_limit": "This changes how the river channels look, and only "
                        "that: it does not deepen a valley or remove any rock.",
        "min": 0.0, "max": 500.0, "step": 1.0, "default": 18.0,
        "preview": False,
    },
)

CONTROL_IDS = tuple(control["id"] for control in CONTROLS)
PREVIEWABLE = tuple(control["id"] for control in CONTROLS
                    if control.get("preview", True))


def default_settings() -> Dict[str, float]:
    return {control["id"]: control["default"] for control in CONTROLS}


def clean_settings(settings: Optional[Mapping[str, Any]]) -> Dict[str, float]:
    """Bound every control, dropping anything this bench does not offer."""
    given = settings or {}
    out: Dict[str, float] = {}
    for control in CONTROLS:
        raw = given.get(control["id"], control["default"])
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = float(control["default"])
        if not math.isfinite(value):
            value = float(control["default"])
        value = max(float(control["min"]), min(float(control["max"]), value))
        out[control["id"]] = int(round(value)) if control["step"] == 1 else value
    return out


def overrides_for(settings: Mapping[str, Any]) -> Dict[str, Any]:
    """The config fields a re-simulation would need, and nothing else."""
    cleaned = clean_settings(settings)
    return {control["field"]: cleaned[control["id"]] for control in CONTROLS}


# ---------------------------------------------------------------------------
# The surface, at bench resolution
# ---------------------------------------------------------------------------

class _Bench:
    """A reduced-resolution copy of a saved world, with its own grid."""

    def __init__(self, world_dir: str, divisor: int):
        from .render_studio import sample_continuous
        from .sphere import Grid
        from .upsample import load_saved_config

        data_path = os.path.join(world_dir, "world_data.npz")
        if not os.path.isfile(data_path):
            raise FileNotFoundError(
                "world_data.npz is required to run the erosion bench")
        with np.load(data_path, allow_pickle=False) as data:
            source = np.asarray(data["elevation"], dtype=float)
        self.source_rows, self.source_columns = source.shape

        divisor = max(1, int(divisor))
        self.cfg, saved = load_saved_config(world_dir)
        self.radius_km = float(saved.get(
            "radius_km", getattr(self.cfg, "radius_km", 6100.0)))
        from .disc_worlds import disc_map
        plane = disc_map(world_dir, ("elevation",))
        self.disc_cell_km = None
        if plane is not None:
            # A disc world's bench is its own map's ground, ``divisor`` times
            # coarser than the map's cells and no larger than the kernel
            # runs at a preview's pace, laid back on its globe's grid.
            wanted = 2.0 * math.pi * self.radius_km / (plane["cell_km"] * divisor)
            columns = 2 * max(32, min(DISC_BENCH_COLUMNS // 2, int(round(wanted / 2.0))))
        else:
            columns = max(64, self.source_columns // divisor)
        rows = max(32, columns // 2)
        self.elevation = sample_continuous(
            source, (0, 0, self.source_columns, self.source_rows),
            (columns, rows))
        self.grid = Grid(columns, rows, self.radius_km)
        self.divisor = self.source_columns / float(columns)
        self.km_per_cell = 2.0 * math.pi * self.radius_km / columns
        if plane is not None:
            self.elevation = _disc_ground(self.elevation, self.grid, plane, self.km_per_cell)
            self.disc_cell_km = plane["cell_km"]
        # Land is recomputed rather than resampled, exactly as the simulation
        # defines it, so the coastline stays consistent with the terrain.
        self.land = self.elevation > 0.0
        # A bench cell covers this many simulation cells, so every absolute
        # area threshold in the kernel has to be scaled by it.
        self.area_scale = ((self.source_columns / float(columns))
                           * (self.source_rows / float(rows)))


#: The finest bench a disc world's own map is read at: the kernel takes
#: about a second a round at this many columns.
DISC_BENCH_COLUMNS = 720


def _disc_ground(globe: np.ndarray, grid, plane: Mapping[str, Any],
                 km_per_cell: float) -> np.ndarray:
    """The bench's ground inside a disc's rim from the disc's own map
    (world/disc_worlds.py ``disc_map``), each bench cell the mean of the
    map's cells round it; past the rim, its globe's sea as before."""
    import cv2
    from .disc_worlds import plane_km
    fine = np.asarray(plane["fields"]["elevation"], dtype=np.float32)
    factor = max(1, int(round(km_per_cell / plane["cell_km"])))
    small = cv2.resize(fine, (max(1, fine.shape[1] // factor), max(1, fine.shape[0] // factor)),
                       interpolation=cv2.INTER_AREA)
    cell = plane["cell_km"] * fine.shape[1] / small.shape[1]
    left = float(plane["x_km"][0]) - 0.5 * plane["cell_km"]
    top = float(plane["y_km"][0]) + 0.5 * plane["cell_km"]
    x, y = plane_km(plane["disc"], grid.lat2d_deg, grid.lon2d_deg)
    col = ((x - left) / cell - 0.5).astype(np.float32)
    row = ((top - y) / cell - 0.5).astype(np.float32)
    sampled = cv2.remap(small, col, row, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    inside = np.hypot(x, y) <= float(plane["disc"]["rim_km"])
    return np.where(inside, sampled.astype(float), globe)


D8_DX = (0, 1, 1, 1, 0, -1, -1, -1)
D8_DY = (1, 1, 0, -1, -1, -1, 0, 1)


def _max_slope(grid, elevation: np.ndarray) -> np.ndarray:
    """Steepest downhill gradient, in m/m — the simulator's own definition.

    Elevation is metres and the horizontal step is kilometres, so the
    denominator is converted once here. Getting this wrong by a factor of a
    thousand is the exact mistake `hydrology.flow_directions` records having
    made, and the lab must not repeat it.
    """
    from .terrain_metrics import maximum_descent
    return maximum_descent(grid, elevation)


def _routing(bench: _Bench, elevation: np.ndarray):
    """Catchment area through every cell, in square kilometres, and the
    channel each cell is cut toward, as the simulation routes its passes."""
    from .erosion_flow import erosion_routing
    return erosion_routing(bench.grid, elevation, bench.land,
                           seed=int(getattr(bench.cfg, "seed", 0)))


def _drainage(bench: _Bench, elevation: np.ndarray) -> np.ndarray:
    """Catchment area through every cell, in square kilometres."""
    return _routing(bench, elevation)[0]


# ---------------------------------------------------------------------------
# Running the bench
# ---------------------------------------------------------------------------

def run_passes(bench: _Bench, settings: Mapping[str, Any],
               rounds_out: Optional[List[np.ndarray]] = None
               ) -> Dict[str, np.ndarray]:
    """Apply the requested rounds, keeping what each term moved.

    The kernel is `hydrology.erosion_increment` — the same function the real
    run uses — so this is the model rather than a model of the model.
    ``rounds_out`` collects the ground after each round, for the preview's
    round-by-round pictures.
    """
    import dataclasses

    from .hydrology import erosion_increment

    cleaned = clean_settings(settings)
    cfg = dataclasses.replace(
        bench.cfg,
        fluvial_erosion_scale=float(cleaned["fluvial"]),
        hillslope_diffusion_scale=float(cleaned["hillslope"]))

    elevation = bench.elevation.copy()
    totals = {key: np.zeros_like(elevation)
              for key in ("incision", "diffusion", "deposition")}
    for _round in range(int(cleaned["passes"])):
        drainage, receiver = _routing(bench, elevation)
        slope = _max_slope(bench.grid, elevation)
        step = erosion_increment(bench.grid, elevation, bench.land, drainage,
                                 slope, cfg, area_scale=bench.area_scale,
                                 receiver=receiver)
        for key in totals:
            totals[key] += step[key]
        elevation = step["elevation"]
        if rounds_out is not None:
            rounds_out.append(np.array(elevation, dtype=np.float32))

    return {"elevation": elevation, **totals,
            "drainage": _drainage(bench, elevation)}


def mass_balance(bench: _Bench, moved: Mapping[str, np.ndarray]
                 ) -> Dict[str, Any]:
    """How much each term moved, and by how much they fail to cancel.

    This is the number the module exists to publish. "Repeated passes are not
    a sediment budget" is an adjective; "the floodplain term added 41 times
    less rock than incision removed, and none of the removed rock went
    anywhere" is a measurement.
    """
    area = np.asarray(bench.grid.cell_area_km2, dtype=float)

    def volume_km3(field):
        # Metres of rock over square kilometres of ground.
        return float(np.sum(np.asarray(field, dtype=float) * area) / 1000.0)

    removed = volume_km3(moved["incision"])
    added = volume_km3(moved["deposition"])
    # Diffusion is a local exchange: summing the absolute movement counts each
    # transfer at both ends, so halving it gives the material actually shifted.
    shifted = volume_km3(np.abs(moved["diffusion"])) / 2.0
    net = added - removed
    # Direction is measured, not assumed. CartoVox's floodplain term adds far more
    # than stream power removes, so a surface that came out *heavier* is the
    # normal case — and an earlier draft of this sentence said "lighter"
    # regardless, which would have been wrong on essentially every world.
    direction = "heavier" if net > 0 else "lighter"

    # Each sentence is a Text (world/ui_text.py), so the Lab says it in the
    # reader's language; its English is the sentence as it always read.
    if removed > 0.0:
        ratio = added / removed
        comparison = (Text("{ratio} times as much", ratio=Figure(ratio, ",.0f")) if ratio >= 2.0
                      else Text("{share} of it", share=f"{ratio:.0%}"))
        finished = (
            "Nothing cut away is followed to where it settles, so the ground "
            "finished {net} km³ heavier than it started." if net > 0 else
            "Nothing cut away is followed to where it settles, so the ground "
            "finished {net} km³ lighter than it started.")
        statement = Joined([
            Text("Rivers cut away {removed} km³ of rock. Floodplains built up "
                 "{added} km³ — {comparison} — and slope creep moved {shifted} "
                 "km³ to the neighbouring ground without carrying it further.",
                 removed=Figure(removed, ",.0f"), added=Figure(added, ",.0f"),
                 comparison=comparison, shifted=Figure(shifted, ",.0f")),
            Text(finished, net=Figure(abs(net), ",.0f")),
            Text("That gap is the size of the shortcut, not a result about sediment."),
        ])
    elif added > 0.0:
        statement = Text(
            "Rivers cut nothing, and floodplains still built up {added} km³ "
            "from nowhere. At these settings the preview only builds.",
            added=Figure(added, ",.0f"))
    else:
        statement = Text("Nothing moved at these settings.")

    return {
        "incised_km3": round(removed, 1),
        "deposited_km3": round(added, 1),
        "hillslope_shifted_km3": round(shifted, 1),
        "net_km3": round(net, 1),
        "direction": direction if (removed or added) else "unchanged",
        # Not a "conserved fraction": above one it is not a fraction of
        # anything, it is how many times more was built than was cut.
        "deposited_over_incised": round(added / removed, 3) if removed else None,
        "statement": statement,
        # The volumes and even the ratio move with bench resolution — coarser
        # cells clear the floodplain test more easily — so what survives a
        # change of resolution is the sign and the order of magnitude, and
        # that is what a reader should carry away.
        "caveat": Text("These are the preview's own volumes on its coarser "
                       "grid. What holds at any detail is the direction and the "
                       "order of magnitude, not the figures."),
    }


def _describe_field(field: np.ndarray, mask: np.ndarray) -> Dict[str, Any]:
    values = np.asarray(field, dtype=float)[np.asarray(mask, dtype=bool)]
    if not values.size:
        return {"mean_m": 0.0, "max_m": 0.0, "p95_m": 0.0}
    return {"mean_m": round(float(values.mean()), 2),
            "max_m": round(float(values.max()), 1),
            "p95_m": round(float(np.percentile(values, 95)), 2)}


def _relief(grid, elevation, land) -> float:
    """Local relief on land: the spread between neighbouring highs and lows."""
    neighbours = grid.neighbors8(np.asarray(elevation, dtype=float))
    spread = neighbours.max(axis=0) - neighbours.min(axis=0)
    on_land = spread[np.asarray(land, dtype=bool)]
    return round(float(on_land.mean()), 1) if on_land.size else 0.0


#: A channel is a cell carrying at least this many cells' worth of catchment.
#: Deliberately not an absolute area: at bench resolution a single cell already
#: exceeds a 9,000 km² river threshold, so the share came out at 99.7% of land
#: whatever the terrain — a number that cannot discriminate.
CHANNEL_MIN_CATCHMENT_CELLS = 40.0


def _channel_share(grid, drainage, land) -> float:
    land = np.asarray(land, dtype=bool)
    if not land.any():
        return 0.0
    own_area = np.asarray(grid.cell_area_km2, dtype=float)
    catchment_cells = np.asarray(drainage, dtype=float) / np.maximum(own_area, 1e-9)
    channels = land & (catchment_cells >= CHANNEL_MIN_CATCHMENT_CELLS)
    return round(float(channels.sum()) / float(land.sum()), 4)


def preview(world_dir: str, settings: Optional[Mapping[str, Any]] = None, *,
            divisor: int = DEFAULT_DIVISOR) -> Dict[str, Any]:
    """Run the bench and report before, after, and what moved between them.

    Nothing is written. This is the whole point of the lab: an author sees the
    consequence before committing to a re-simulation that rebuilds climate,
    rivers, biomes, settlements, routes, names and lore.
    """
    if divisor not in PREVIEW_DIVISORS:
        divisor = DEFAULT_DIVISOR
    cleaned = clean_settings(settings)
    bench = _Bench(world_dir, divisor)

    before_drainage = _drainage(bench, bench.elevation)
    rounds: List[np.ndarray] = []
    moved = run_passes(bench, cleaned, rounds)
    land = bench.land

    def summarise(elevation, drainage):
        on_land = np.asarray(elevation, dtype=float)[land]
        return {
            "mean_elevation_m": round(float(on_land.mean()), 1) if on_land.size else 0.0,
            "max_elevation_m": round(float(on_land.max()), 1) if on_land.size else 0.0,
            "local_relief_m": _relief(bench.grid, elevation, land),
            "channel_share": _channel_share(bench.grid, drainage, land),
        }

    before = summarise(bench.elevation, before_drainage)
    after = summarise(moved["elevation"], moved["drainage"])

    return {
        "schema_version": SCHEMA_VERSION,
        "settings": cleaned,
        "resolution": {
            "columns": int(bench.grid.w), "rows": int(bench.grid.h),
            "simulation_columns": bench.source_columns,
            "simulation_rows": bench.source_rows,
            "km_per_cell": round(bench.km_per_cell, 1),
            "note": Text(
                "Previewed at {columns} x {rows}, {divisor} times coarser than "
                "the {simulation_columns} x {simulation_rows} simulation. "
                "Coarser ground erodes differently: treat the direction as "
                "reliable and the exact metres as not.",
                columns=bench.grid.w, rows=bench.grid.h,
                divisor=Figure(bench.divisor, ".0f"),
                simulation_columns=bench.source_columns,
                simulation_rows=bench.source_rows)
            if bench.disc_cell_km is None else Text(
                "Previewed on the disc's own map, read at {cell} km cells from "
                "its {disc_cell} km ground and laid on its globe's grid, "
                "{columns} x {rows}. Coarser ground erodes differently: treat "
                "the direction as reliable and the exact metres as not.",
                cell=Figure(bench.km_per_cell, ".1f"), disc_cell=Figure(bench.disc_cell_km, ".1f"),
                columns=bench.grid.w, rows=bench.grid.h),
            **({"disc_map_km_per_cell": round(bench.disc_cell_km, 2)}
               if bench.disc_cell_km is not None else {}),
        },
        "before": before,
        "after": after,
        "change": {
            "mean_elevation_m": round(after["mean_elevation_m"]
                                      - before["mean_elevation_m"], 1),
            "local_relief_m": round(after["local_relief_m"]
                                    - before["local_relief_m"], 1),
            "channel_share": round(after["channel_share"]
                                   - before["channel_share"], 4),
        },
        "moved": {
            "incision": _describe_field(moved["incision"], land),
            "hillslope": _describe_field(np.abs(moved["diffusion"]), land),
            "deposition": _describe_field(moved["deposition"], land),
        },
        "mass_balance": mass_balance(bench, moved),
        "pictures": pictures(bench, [bench.elevation, *rounds]),
        "approximation": approximation(cleaned),
        "not_previewed": [control["id"] for control in CONTROLS
                          if not control.get("preview", True)],
    }


#: The widest round-by-round picture, in pixels: a Full world's finer
#: bench is drawn no larger than a Quick one's, so ten rounds stay small.
PICTURE_MAX_WIDTH = 360


def _relief_png(bench: _Bench, elevation: np.ndarray, step: int) -> str:
    """The bench's ground as a small shaded relief picture, a data URL."""
    import base64
    import io
    from PIL import Image
    from .render import LAND_RAMP_STOPS, SEA_RAMP, hillshade, land_ramp

    ground = np.asarray(elevation, dtype=float)
    land = ground > 0.0
    # A bench cell is tens to hundreds of kilometres wide, so its slopes are
    # shallow: the light is exaggerated with the cell so ridges still read.
    shade = hillshade(bench.grid, ground, vert_exag=max(5.0, bench.km_per_cell / 4.0))
    rgb = np.where(land[..., None], land_ramp(ground, LAND_RAMP_STOPS),
                   SEA_RAMP(np.minimum(ground, 0.0)))
    rgb = rgb * np.where(land, 0.42 + 0.78 * shade, 0.80 + 0.30 * shade)[..., None]
    rgb = np.clip(rgb, 0, 255).astype(np.uint8)[::step, ::step]
    output = io.BytesIO()
    Image.fromarray(rgb).save(output, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def _change_png(before: np.ndarray, after: np.ndarray, step: int) -> Tuple[str, float]:
    """Where the rounds cut (warm) and built (cool) on land, the sea grey,
    full colour at the 99th percentile as the map overlays are; a data URL
    and that ceiling in metres."""
    import base64
    import io
    from PIL import Image

    first = np.asarray(before, dtype=float)
    change = np.asarray(after, dtype=float) - first
    land = first > 0.0
    magnitude = np.abs(change[land])
    ceiling = float(np.percentile(magnitude, 99)) if magnitude.size else 0.0
    strength = np.clip(np.abs(change) / max(ceiling, 1e-6), 0.0, 1.0)[..., None]
    paper = np.array([236.0, 232.0, 222.0])
    tone = np.where((change < 0)[..., None], _REMOVE, _ADD)
    rgb = paper * (1.0 - strength) + tone * strength
    rgb = np.where(land[..., None], rgb, np.array([92.0, 104.0, 116.0]))
    rgb = np.clip(rgb, 0, 255).astype(np.uint8)[::step, ::step]
    output = io.BytesIO()
    Image.fromarray(rgb).save(output, format="PNG", optimize=True)
    return ("data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii"),
            round(ceiling, 1))


def pictures(bench: _Bench, grounds: Sequence[np.ndarray]) -> Dict[str, Any]:
    """The ground before the first round and after each, drawn the same way,
    so the preview shows before beside after and can play the rounds in turn
    (World Machine shows a node's output by showing the node before it)."""
    step = max(1, int(math.ceil(bench.grid.w / float(PICTURE_MAX_WIDTH))))
    frames = [_relief_png(bench, ground, step) for ground in grounds]
    change, ceiling = _change_png(grounds[0], grounds[-1], step)
    height, width = np.asarray(grounds[0])[::step, ::step].shape
    return {"width": int(width), "height": int(height), "frames": frames,
            "change": change, "change_ceiling_m": ceiling,
            "disc": bench.disc_cell_km is not None}


def approximation(settings: Mapping[str, Any]) -> Dict[str, Any]:
    """The sentence the item asks for, and the reasons behind it."""
    rounds = int(clean_settings(settings)["passes"])
    return {
        "headline": Text(
            "{rounds} round of erosion — not {rounds} unit of time." if rounds == 1
            else "{rounds} rounds of erosion — not {rounds} units of time.",
            rounds=rounds),
        "reasons": [
            Text("A round lets water run over the ground as it is and cuts, "
                 "smooths and builds one step's worth. It is not a step of time "
                 "and lasts no number of years."),
            Text("Rock cut from a hillside is not followed to where it settles, "
                 "and floodplains build up rock that came from nowhere; the "
                 "figures above say by how much."),
            Text("Landscape age changes how mature the channels look — meanders, "
                 "braiding — and removes no rock at all."),
            Text("The ice ages carve in a stage of their own rather than in these "
                 "rounds, so this preview cannot show glacial scour."),
        ],
        "fair_use": Text("Good for: shaping how the ground reads, comparing two "
                         "settings, seeing which process leads. Not good for: "
                         "how much sediment reaches the sea, how fast land wears "
                         "down, or anything measured in years."),
    }


# ---------------------------------------------------------------------------
# Overlays
# ---------------------------------------------------------------------------

OVERLAYS: Tuple[Dict[str, Any], ...] = (
    {"id": "incision", "label": "River incision",
     "note": "Metres cut down by rivers."},
    {"id": "hillslope", "label": "Slope creep",
     "note": "Metres moved downhill by slope creep, either way."},
    {"id": "deposition", "label": "Floodplain build-up",
     "note": "Metres laid down where a large river slowed on flat ground."},
    {"id": "glacial", "label": "Glacial scour",
     "note": "Metres cut by ice in the cold phases, read from the finished "
             "world rather than this preview."},
)

OVERLAY_IDS = tuple(entry["id"] for entry in OVERLAYS)

#: Warm for material removed, cool for material added — the convention every
#: geomorphology figure uses, so an author does not have to learn a new one.
_REMOVE = np.array([232, 118, 74], dtype=float)
_ADD = np.array([96, 156, 214], dtype=float)


def overlay_field(world_dir: str, key: str,
                  settings: Optional[Mapping[str, Any]] = None, *,
                  divisor: int = DEFAULT_DIVISOR) -> Dict[str, Any]:
    """The metres one process moved, as a field plus its own scale."""
    if key not in OVERLAY_IDS:
        raise ValueError(f"no overlay named {key}")

    if key == "glacial":
        data_path = os.path.join(world_dir, "world_data.npz")
        if not os.path.isfile(data_path):
            raise FileNotFoundError("world_data.npz is required")
        with np.load(data_path, allow_pickle=False) as data:
            if "glacial_erosion_m" not in data.files:
                raise ValueError("this world saved no glacial erosion field")
            field = np.asarray(data["glacial_erosion_m"], dtype=float)
            land = np.asarray(data["elevation"], dtype=float) > 0.0
        return {"field": field, "land": land, "signed": False,
                "source": "the finished world's saved glacial erosion"}

    bench = _Bench(world_dir, divisor)
    moved = run_passes(bench, clean_settings(settings))
    field = {"incision": moved["incision"],
             "hillslope": moved["diffusion"],
             "deposition": moved["deposition"]}[key]
    return {"field": np.asarray(field, dtype=float), "land": bench.land,
            "signed": key == "hillslope",
            "source": "this bench, at preview resolution"}


def overlay_image(overlay: Mapping[str, Any]):
    """Paint the unprojected transparent sheet, warm for cut and cool for fill."""
    from PIL import Image

    field = np.asarray(overlay["field"], dtype=float)
    land = np.asarray(overlay["land"], dtype=bool)
    magnitude = np.abs(field)
    on_land = magnitude[land]
    ceiling = float(np.percentile(on_land, 99)) if on_land.size else 0.0
    if ceiling <= 0.0:
        ceiling = 1.0
    strength = np.clip(magnitude / ceiling, 0.0, 1.0)

    if overlay.get("signed"):
        rgb = np.where((field < 0)[..., None], _REMOVE, _ADD)
    else:
        rgb = np.broadcast_to(_REMOVE, field.shape + (3,)).astype(float)

    pixels = np.zeros(field.shape + (4,), dtype=np.uint8)
    pixels[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    pixels[..., 3] = np.clip(
        np.where(land, strength, 0.0) * 235.0, 0, 255).astype(np.uint8)

    return Image.fromarray(pixels, mode="RGBA")


def render_overlay(overlay: Mapping[str, Any], out_path: str) -> str:
    """Draw an overlay as a transparent PNG, warm for cut and cool for fill."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".",
                exist_ok=True)
    overlay_image(overlay).save(out_path)
    return out_path


def overlay_scale(overlay: Mapping[str, Any]) -> Dict[str, Any]:
    field = np.asarray(overlay["field"], dtype=float)
    land = np.asarray(overlay["land"], dtype=bool)
    on_land = np.abs(field)[land]
    if not on_land.size:
        return {"ceiling_m": 0.0, "max_m": 0.0, "source": overlay["source"]}
    return {
        "ceiling_m": round(float(np.percentile(on_land, 99)), 1),
        "max_m": round(float(on_land.max()), 1),
        "note": "Full colour is the 99th percentile, so one extreme cell does "
                "not wash the rest of the map out.",
        "source": overlay["source"],
    }


# ---------------------------------------------------------------------------
# Accepting the result
# ---------------------------------------------------------------------------

def world_settings(world_dir: str) -> Dict[str, float]:
    """This world's own value of every control, so the bench starts from
    the world as built and an untouched Apply changes nothing. A tester's
    world built with three rounds opened at the catalogue's two, and an
    Apply rebuilt it with two."""
    from .upsample import load_saved_config

    cfg, _saved = load_saved_config(world_dir)
    return clean_settings({control["id"]: getattr(cfg, control["field"], control["default"])
                           for control in CONTROLS})


def _shown(control: Mapping[str, Any], value: float) -> str:
    if control["id"] == "age":
        return f"{value:g} Myr"
    return f"{int(value)}" if control["step"] == 1 else f"x{value:g}"


#: Each control's name inside a restore point's name, lowercase as the name
#: has it ("Erosion: river incision x1 → x1.5").
_CONTROL_WORDS = {"passes": Text("rounds of erosion"), "fluvial": Text("river incision"),
                  "hillslope": Text("slope creep"), "glacial": Text("glacial scour"),
                  "age": Text("landscape age")}


def revision_label(settings: Mapping[str, Any],
                   current: Optional[Mapping[str, Any]] = None) -> str:
    """A name that says what was changed, not merely that something was.

    With ``current`` (the world's own settings) each change reads from the
    world's value to the new one; without it, from the catalogue default.
    """
    cleaned = clean_settings(settings)
    base = clean_settings(current) if current is not None else None
    parts = []
    for control in CONTROLS:
        value = cleaned[control["id"]]
        was = base[control["id"]] if base is not None else control["default"]
        if value == was:
            continue
        # A message of its parts, said in the reader's language in the
        # World panel's history (world/ui_text.py).
        setting = _CONTROL_WORDS.get(control["id"]) or control["label"].lower()
        if base is not None:
            parts.append(Text("{setting} {before} → {after}", setting=setting,
                              before=_shown(control, was), after=_shown(control, value)))
        elif control["step"] == 1:
            parts.append(Text("{setting} {value}", setting=setting, value=str(int(value))))
        else:
            parts.append(Text("{setting} x{value}", setting=setting, value=f"{value:g}"))
    if not parts:
        return Text("Erosion re-run at the world's own settings")
    return Text("Erosion: {changes}", changes=Joined(parts, ", "))


def catalog() -> Dict[str, Any]:
    """Everything the UI needs, with nothing world-specific in it."""
    return {
        "controls": [dict(control) for control in CONTROLS],
        "overlays": [dict(entry) for entry in OVERLAYS],
        "divisors": list(PREVIEW_DIVISORS),
        "default_divisor": DEFAULT_DIVISOR,
        "note": ("Nothing here changes the world until you accept it. A "
                 "preview runs the same erosion the simulation uses, on a "
                 "coarser copy of the saved ground."),
    }
