"""How an imported picture's tones become metres, and where its water line is.

A picture carries the *order* of the ground, not its height. An 8-bit export,
a painted silhouette and a colour ramp all say "this ridge stands above that
valley"; none of them says how far above. Reading tone as metres directly —
mid-grey is half of the ceiling — is what turned imported worlds into plateaus:
a land/water mask round-tripped through the importer came back with a median
land height of 2.3 km and 56% of its land above 2,000 m, so every biome above
the shore froze and the whole map read as glacier, ice cap and bare mountain.

So the tone is read as a *rank* and the rank is placed on a hypsometric curve
measured from this program's own generated worlds, which sit where Earth sits:
half the land below 400 m, a tenth of it above 2,000 m, the ceiling reached
only by summits. The mapping is monotone, so every ridge the author drew is
still a ridge and every valley still a valley — what changes is only how tone
spacing becomes metre spacing. `terrain_land_max_m` remains the author's
ceiling and `terrain_height_gamma` still tilts the curve between lowland and
summit.

Numeric imports (.npy/.npz in metres) are never calibrated: those *are* metres.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

import numpy as np

from .config import LIMITS


#: Area rank knots the two curves below are sampled at. Dense near the top
#: because that is where a hypsometric curve bends and where a few cells decide
#: whether a world reads as alpine.
RANKS = np.array([
    0.0, 0.02, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80,
    0.88, 0.93, 0.96, 0.98, 0.99, 0.995, 0.999, 1.0])

#: Land height as a share of the world's summit, at each rank above.
#:
#: Measured, not invented: the area-weighted hypsometry of three generated
#: worlds in this repository (world_0acbaa2bd871, world_90ae45f361f3,
#: world_d5906b99c8ba), averaged after normalising each by its own summit.
#: The three agreed closely — median land at 5.4% of the summit, a tenth of
#: the land above 30% of it — and they agree with Earth, whose median land
#: sits near 330 m against an 8.8 km ceiling.
LAND_SHARE = np.array([
    0.0001, 0.0012, 0.0053, 0.0112, 0.0201, 0.0299, 0.0407, 0.0542, 0.0742,
    0.1095, 0.1775, 0.2801, 0.3930, 0.5013, 0.6368, 0.7408, 0.8105, 0.8993,
    1.0])

#: Sea depth as a share of the deepest trench, by area rank from shallowest to
#: deepest, measured the same way from the same three worlds: a narrow shelf, a
#: short slope, and then most of the floor within a band around half the
#: trench depth.
OCEAN_SHARE = np.array([
    0.0000, 0.0021, 0.0058, 0.0147, 0.0556, 0.1460, 0.2131, 0.2712, 0.3284,
    0.3735, 0.4060, 0.4289, 0.4448, 0.4582, 0.4837, 0.5574, 0.6650, 0.8703,
    1.0])

#: The shallowest water and the lowest shore are not sea level itself: a coast
#: needs a little fall to drain and a little draught to float a hull.
SHORE_FLOOR_M = 12.0
SHALLOWS_FLOOR_M = 18.0

#: How high a sheet may read, as drawn, before its tone curve is treated as a
#: mistake rather than a choice — as a multiple of the average height a real
#: planet's land stands at, which is what `a_real_planet_reads` reports. Under
#: the first, the sheet is used exactly as its author drew it; past the second
#: it is replaced by the reference curve; between, it is pulled part way.
#:
#: The bar is deliberately generous. A deliberately alpine world is somebody's
#: choice and must survive; a mask whose borrowed relief averages half the
#: ceiling is not a choice anyone made.
CORRECTION_TOLERANCE = 1.8
CORRECTION_FULL = 3.0

#: A physical map's tints run from the shore to the foothills; its summits are
#: the ranges it paints, which rise from their own class afterwards. So its
#: ramp is calibrated against this share of the world's ceiling rather than
#: against the ceiling itself — about 1,800 m of the default 6,500 m.
HYPSOMETRIC_CEILING_SHARE = 0.28

TONE_BINS = 256

#: The water lines a reading may return: the setting's own bounds, so a level
#: read here is the level every rebuild loads (config.LIMITS clamps it there).
SEA_LEVEL_BOUNDS = LIMITS["terrain_sea_level_fraction"]


def _latitude_weights(shape) -> np.ndarray:
    """Cell area on an equirectangular sheet, as cos(latitude).

    A rank taken over raw pixels counts a polar pixel as much as an equatorial
    one, which on a whole-world sheet means the ice caps decide the curve.
    """
    height, width = int(shape[0]), int(shape[1])
    latitude = (np.arange(height) + 0.5) / height * np.pi
    return np.repeat(np.sin(latitude)[:, None].astype(np.float64), width, axis=1)


def _tone_histogram(field: np.ndarray, weights: np.ndarray) -> np.ndarray:
    index = np.clip((np.asarray(field) * (TONE_BINS - 1)).round().astype(int),
                    0, TONE_BINS - 1)
    hist = np.bincount(index.ravel(), weights=np.asarray(weights).ravel(),
                       minlength=TONE_BINS)
    return hist / max(float(hist.sum()), 1e-9)


def water_tone(field: np.ndarray, *, weights: Optional[np.ndarray] = None,
               stated: float = 0.5) -> tuple[float, dict[str, Any]]:
    """Where the water line falls in a continuous-tone sheet, and on what evidence.

    Three readings, in order of how much they prove:

    * **A clipped floor.** Terrain tools export the land and clip the sea to
      one flat tone, so the histogram has a spike at the bottom and the land
      spread above it. Read blind at a 50% threshold that export loses all but
      its highest peaks: measured on a round-trip, 1.2% of the sheet survived
      as land against a true 20.9%, which is the "everything came out
      mountains" report in its purest form.
    * **A tone gap.** Water drawn in its own range of tones leaves an empty
      band between the two families. The shoreline is the middle of that band.
    * **Neither.** A sheet whose sea floor ramps continuously up onto its land
      carries no evidence of where the shore is — any threshold is the
      author's choice, so the stated one is kept and the report says why.

    Returns the tone and a report; both are surfaced so the author can see
    which of the three happened and correct it.
    """
    field = np.clip(np.asarray(field, dtype=np.float64), 0.0, 1.0)
    if weights is None:
        weights = _latitude_weights(field.shape)
    hist = _tone_histogram(field, weights)

    floor_limit = int(TONE_BINS * 0.35)
    spike = int(np.argmax(hist[:floor_limit]))
    tail = (float(np.mean(hist[spike + 1:floor_limit]))
            if spike + 1 < floor_limit else 0.0)
    if hist[spike] >= 0.04 and hist[spike] > 6.0 * (tail + 1e-12):
        return float(np.clip((spike + 1.5) / TONE_BINS, *SEA_LEVEL_BOUNDS)), {
            "method": "clipped floor",
            "detail": "one flat tone carries the sea; the land is spread above it",
            "water_tone_share": round(float(hist[spike]), 4),
        }

    occupied = hist[hist > 0.0]
    typical = float(np.median(occupied)) if occupied.size else 0.0
    quiet = hist < 0.12 * typical
    low, high = int(TONE_BINS * 0.06), int(TONE_BINS * 0.94)
    best: Optional[tuple[int, int, int]] = None
    run = 0
    for index in range(low, high + 1):
        if not quiet[index]:
            run = 0
            continue
        run += 1
        if run < 4:
            continue
        start = index - run + 1
        if (float(hist[:start].sum()) >= 0.03
                and float(hist[index + 1:].sum()) >= 0.03
                and (best is None or run > best[0])):
            best = (run, start, index)
    if best is not None:
        run, start, end = best
        return float(np.clip((start + end + 1) / 2.0 / TONE_BINS, *SEA_LEVEL_BOUNDS)), {
            "method": "tone gap",
            "detail": "water and land are drawn in separate tone families",
            "gap_width": round(run / TONE_BINS, 4),
        }

    return float(np.clip(stated, *SEA_LEVEL_BOUNDS)), {
        "method": "stated",
        "detail": ("this sheet's sea floor runs continuously up onto its land, "
                   "so nothing in it marks the shore; the stated sea level is "
                   "kept and worth checking against the preview"),
    }


def _side_heights(values: np.ndarray, mask: np.ndarray, weights: np.ndarray,
                  share: np.ndarray, floor_m: float, ceiling_m: float,
                  gamma: float, correction: str
                  ) -> tuple[np.ndarray, dict[str, Any]]:
    """Metres for one side of the shore: the sheet's own ramp, re-curved as far
    as it needs to be.

    Two readings of the same tones, blended:

    * **As drawn.** The tone's distance from the shore, scaled so the
      brightest ground reaches the ceiling. This is what the author drew, and
      on a sheet that already reads like a planet it is left alone.
    * **Re-curved.** Every tone placed on the reference curve by the share of
      ground below it. This is what a picture with no real heights in it needs:
      a mask's borrowed relief is close to uniform in tone, and read as drawn
      that is a world whose average cell stands half way to the ceiling.

    How far between them depends on how high the sheet reads as drawn. Under
    `CORRECTION_TOLERANCE` times a real planet's average the reading stands;
    past `CORRECTION_FULL` times it is replaced; between, it is pulled. Both
    readings rise with tone, so the blend does too and no ridge or valley is
    reordered.
    """
    sample = np.asarray(values, dtype=np.float64)[mask]
    weight = np.maximum(np.asarray(weights, dtype=np.float64)[mask], 0.0)
    if float(weight.sum()) <= 0.0:
        weight = np.ones_like(sample)
    tones, group = np.unique(sample, return_inverse=True)
    covered = np.bincount(group, weights=weight, minlength=tones.size)
    edges = np.concatenate(([0.0], np.cumsum(covered))) / float(covered.sum())
    # Each distinct tone owns a band of this side's area. Its height on the
    # reference curve is the curve at the middle of its own band, so a plateau
    # of one flat tone lands where that much ground belongs rather than at the
    # top of the ramp.
    middle = 0.5 * (edges[:-1] + edges[1:])
    span = max(ceiling_m - floor_m, 1.0)
    curved_at_tone = span * np.power(
        np.clip(np.interp(middle, RANKS, share), 0.0, 1.0), max(gamma, 0.05))

    values = np.asarray(values, dtype=np.float64)
    if tones.size == 1:
        curved = np.full(values.shape, float(curved_at_tone[0]))
        drawn = np.zeros(values.shape)
    else:
        curved = np.interp(values, tones, curved_at_tone)
        # Robust ends: one stray bright pixel must not become the summit that
        # every other height is measured against.
        base = float(np.interp(0.002, middle, tones))
        top = float(np.interp(0.998, middle, tones))
        unit = np.clip((values - base) / max(top - base, 1e-9), 0.0, 1.0)
        drawn = span * np.power(unit, max(gamma, 0.05))

    as_drawn = float(np.average(drawn[mask], weights=weight)) / span
    reference = float(np.trapezoid(np.interp(
        np.linspace(0.0, 1.0, 512), RANKS, share), np.linspace(0.0, 1.0, 512)))
    excess = as_drawn / max(reference, 1e-6)
    strength = float(np.clip(
        (excess - CORRECTION_TOLERANCE)
        / max(CORRECTION_FULL - CORRECTION_TOLERANCE, 1e-6), 0.0, 1.0))
    if correction == "always" or tones.size == 1:
        strength = 1.0
    elif correction == "never":
        # The author asked for their ground as supplied: the ramp they drew,
        # scaled to the height range, and no planet's curve imposed on it.
        strength = 0.0
    heights = floor_m + (1.0 - strength) * drawn + strength * curved
    return heights, {
        "read_as_drawn_share": round(as_drawn, 4),
        "a_real_planet_reads": round(reference, 4),
        "recurved": round(strength, 3),
    }


def elevation_from_tone(field: np.ndarray, land: np.ndarray, *,
                        summit_m: float, trench_m: float,
                        gamma: float = 1.0,
                        weights: Optional[np.ndarray] = None,
                        within: Optional[np.ndarray] = None,
                        correction: str = "as needed"
                        ) -> tuple[np.ndarray, dict[str, Any]]:
    """Metres for a 0..1 tone field, calibrated against a hypsometric curve.

    ``field`` rises with height on both sides of the shore: bright is high
    ground and bright water is shallow water. ``land`` is the confirmed
    coastline — the calibration never moves it, because each side is ranked
    within its own cells.

    ``correction`` is "as needed" for a sheet whose tones are somebody's
    heights, and "always" for one whose tones are not: a silhouette filled
    with borrowed relief, or a colour ramp read off a printed map, has no
    height data in it to respect. "never" reads the tones as drawn, for an
    author who asked for their ground as supplied.
    """
    field = np.asarray(field, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    if weights is None:
        weights = _latitude_weights(field.shape)
    weights = np.asarray(weights, dtype=np.float64)
    if within is not None:
        weights = np.where(np.asarray(within, dtype=bool), weights, 0.0)
    gamma = float(np.clip(gamma, 0.15, 5.0))
    summit_m = float(summit_m)
    trench_m = float(trench_m)

    elevation = np.zeros(field.shape, dtype=np.float64)
    report: dict[str, Any] = {
        "method": "hypsometric rank calibration",
        "summit_m": round(summit_m, 1),
        "trench_m": round(trench_m, 1),
        "height_gamma": round(gamma, 3),
        "correction": correction,
    }
    ranked = land if within is None else (land & np.asarray(within, dtype=bool))
    if ranked.any():
        heights, land_report = _side_heights(
            field, ranked, weights, LAND_SHARE, SHORE_FLOOR_M, summit_m,
            gamma, correction)
        elevation = np.where(land, heights, elevation)
        sample = elevation[ranked]
        report["land"] = {
            **land_report,
            "median_m": round(float(np.median(sample)), 1),
            "mean_m": round(float(np.mean(sample)), 1),
            "share_above_2000m": round(float(np.mean(sample > 2000.0)), 4),
        }
    sea = ~land if within is None else (~land & np.asarray(within, dtype=bool))
    if sea.any():
        # Rank the water by tone as well, then read the curve from its deep
        # end: the darkest water is the trench, the brightest is the shelf.
        depths, sea_report = _side_heights(
            -field, sea, weights, OCEAN_SHARE, SHALLOWS_FLOOR_M, trench_m,
            gamma, correction)
        elevation = np.where(land, elevation, -depths)
        report["sea"] = {
            **sea_report,
            "median_depth_m": round(float(-np.median(elevation[sea])), 1),
            "mean_depth_m": round(float(-np.mean(elevation[sea])), 1),
        }
    return elevation.astype(np.float32), report


#: Grey levels (of 256) between the water line and the nearest land or sea
#: tone past which a sheet is read as drawing its shore at that tone. A
#: "bright land" export leaves a gap of half the ramp; a real coast of
#: cliffs a few hundred metres high leaves a few levels, and keeps them.
SUPPLIED_SHORE_GAP = 16.0 / 255.0


def supplied_elevation(field: np.ndarray, land: np.ndarray, *, sea_level: float,
                       summit_m: float, trench_m: float, gamma: float = 1.0
                       ) -> tuple[np.ndarray, dict[str, Any]]:
    """Metres for a heightmap read exactly as drawn, measured from its water line.

    The tone at ``sea_level`` is 0 m, white is ``summit_m`` and black is
    ``trench_m`` down; ``gamma`` bends both ramps as it does for a calibrated
    read. No curve is imposed and no tail is clipped, so every tone keeps the
    height its place on the ramp gives it -- the author's ground as supplied.
    ``land`` is the confirmed coastline: a land cell never falls below 1 m nor
    a sea cell rises above -1 m, so the reading cannot move the shore.
    """
    field = np.asarray(field, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    sea = float(np.clip(sea_level, 1e-6, 1.0 - 1e-6))
    gamma = float(np.clip(gamma, 0.15, 5.0))
    # A sheet that draws its land in its own tone family ("bright land":
    # every shore half-way up the ramp) says where its coast stands by the
    # lowest land tone, not by the water line under it. Counted only past a
    # gap of SUPPLIED_SHORE_GAP, so a continuous ramp keeps its water line.
    shore = sea
    if land.any():
        lowest = float(field[land].min())
        if lowest - sea > SUPPLIED_SHORE_GAP:
            shore = lowest
    shelf = sea
    if (~land).any():
        highest = float(field[~land].max())
        if sea - highest > SUPPLIED_SHORE_GAP:
            shelf = highest
    up = np.power(np.clip((field - shore) / max(1.0 - shore, 1e-6), 0.0, 1.0), gamma)
    down = np.power(np.clip((shelf - field) / max(shelf, 1e-6), 0.0, 1.0), gamma)
    elevation = np.where(land, np.maximum(up * float(summit_m), 1.0),
                         np.minimum(-down * float(trench_m), -1.0))
    report: dict[str, Any] = {
        "method": "as supplied: tones read linearly from the water line",
        "sea_level_tone": round(sea, 4), "shore_tone": round(shore, 4),
        "shelf_tone": round(shelf, 4), "summit_m": round(float(summit_m), 1),
        "trench_m": round(float(trench_m), 1), "height_gamma": round(gamma, 3),
    }
    if land.any():
        sample = elevation[land]
        report["land"] = {"median_m": round(float(np.median(sample)), 1),
                          "mean_m": round(float(np.mean(sample)), 1),
                          "share_above_2000m": round(float(np.mean(sample > 2000.0)), 4)}
    if (~land).any():
        report["sea"] = {"median_depth_m": round(float(-np.median(elevation[~land])), 1)}
    return elevation.astype(np.float32), report


#: The height-range choices for a greyscale heightmap, after the File node of
#: Gaea and the File Input of World Machine: "auto" fits the tones to a
#: planet's height curve (every import before this); "raw" reads the tones
#: as stored, white the summit and black the deepest trench; "full" stretches
#: the brightest land to the summit and the darkest sea to the trench, for a
#: file exported in a narrow band of greys; "metres" reads black and white
#: as the two heights the author sets.
HEIGHT_RANGES = ("auto", "raw", "full", "metres")
#: Tones this close to either end are the file's own clipping, not its range.
FULL_RANGE_PERCENTILE = 99.9


def ranged_elevation(field: np.ndarray, land: np.ndarray, *, mode: str,
                     sea_level: float, summit_m: float, trench_m: float,
                     gamma: float = 1.0, low_m: float = -8000.0,
                     high_m: float = 6500.0) -> tuple[np.ndarray, dict[str, Any]]:
    """Metres for a heightmap read in one of the HEIGHT_RANGES other than auto.

    ``land`` is the confirmed coastline and never moves: a land cell stays at
    1 m or above and a sea cell at -1 m or below whatever the numbers say.
    """
    field = np.clip(np.asarray(field, dtype=np.float64), 0.0, 1.0)
    land = np.asarray(land, dtype=bool)
    sea = float(np.clip(sea_level, 1e-6, 1.0 - 1e-6))
    if mode == "metres" and not float(high_m) > float(low_m):
        # White below black says nothing a ramp can read: as stored.
        mode = "raw"
    if mode == "metres":
        elevation = float(low_m) + field * (float(high_m) - float(low_m))
        elevation = np.where(land, np.maximum(elevation, 1.0), np.minimum(elevation, -1.0))
        zero_tone = float(np.clip(-float(low_m) / (float(high_m) - float(low_m)), 0.0, 1.0))
        report: dict[str, Any] = {
            "method": "metres you set: black and white read as the heights given",
            "black_m": round(float(low_m), 1), "white_m": round(float(high_m), 1),
            "zero_tone": round(zero_tone, 4), "sea_level_tone": round(sea, 4),
        }
        if abs(zero_tone - sea) > SUPPLIED_SHORE_GAP:
            # The heights given put 0 m somewhere other than the coastline
            # the author confirmed; the coast holds, so the land between is
            # held at the shore.
            report["note"] = (f"Your heights put sea level at {zero_tone:.0%} grey, "
                              f"the coastline at {sea:.0%}; move Sea level to "
                              f"{zero_tone:.0%} to make them agree.")
    else:
        if mode == "full":
            # The brightest land is the summit and the darkest sea the trench:
            # each side stretched over its own half of the ramp.
            stretched = field.copy()
            if land.any():
                floor = float(field[land].min())
                top = float(np.percentile(field[land], FULL_RANGE_PERCENTILE))
                if top > floor:
                    stretched[land] = sea + np.clip((field[land] - floor) / (top - floor),
                                                    0.0, 1.0) * (1.0 - sea)
            if (~land).any():
                ceiling = float(field[~land].max())
                bottom = float(np.percentile(field[~land], 100.0 - FULL_RANGE_PERCENTILE))
                if ceiling > bottom:
                    stretched[~land] = np.clip((field[~land] - bottom) / (ceiling - bottom),
                                               0.0, 1.0) * sea
            field = stretched
        elevation, report = supplied_elevation(field, land, sea_level=sea,
                                               summit_m=summit_m, trench_m=trench_m,
                                               gamma=gamma)
        report["method"] = ("full range: the brightest land is the summit, the "
                            "darkest sea the trench" if mode == "full" else
                            "raw: tones read as stored, white the summit")
        return elevation, {**report, "height_range": mode}
    report["height_range"] = "metres"
    if land.any():
        sample = elevation[land]
        report["land"] = {"median_m": round(float(np.median(sample)), 1),
                          "mean_m": round(float(np.mean(sample)), 1),
                          "share_above_2000m": round(float(np.mean(sample > 2000.0)), 4)}
    report["summit_m"] = round(float(elevation.max()), 1)
    return elevation.astype(np.float32), report


def describe(report: Mapping[str, Any]) -> str:
    """One line for a build record or a preview caption."""
    land = report.get("land") or {}
    if not land:
        return "No land was calibrated."
    return (f"Half the land lies below {land['median_m']:z.0f} m and "
            f"{land['share_above_2000m']:.0%} of it above 2,000 m, against a "
            f"{report['summit_m']:z.0f} m ceiling.")
