"""Rivers and lakes from a guide picture, and the ground that carries them.

An author who has drawn their rivers wants those rivers, not the ones a
simulation would have chosen. Drawn straight onto a coastline map they are
read by world/map_rivers.py; this is the separate layer: a picture of the
same area as the main map -- a transparent PNG, or lines on white -- with
the rivers in one colour, lakes as filled areas (in a second colour, or in
the river colour drawn wide) and, if the author has them, drainage-basin
outlines in a third.

**Reading.** The picture's paints are told apart by colour, not hue, so a
river and a lake in two shades of blue are two paints. The river colour is
the author's, or the most line-like of them (a watery hue first), or its
black lines on a light picture. The lake colour is the author's or the paint
that fills most of the land without being the ground itself; wide parts of
the river colour are lakes too. Each pixel goes to the nearest of the
colours and of what lies under them (the land's and the sea's own colour),
within the tolerance; a lake is a filled area inside the coastline or in
water the coastline encloses, and a sea painted in the lakes' blue is not
one. Small gaps
between a river's end and another river, a lake or the coast are bridged.
A network that reaches neither the coast nor a lake is reported, its ends
ringed in red on the preview: its water has nowhere drawn to go. Rivers come
back as polylines in sheet fractions, lakes and basins as polygons, exactly
as a drawn canvas river does, so placement on the world is the same code.

**Ground.** The rivers become river lines (world/recipe_rivers.py), which
the water solve holds (world/river_inclusion.py). A line can only carry
water downhill, and on an imported map the ground under it was invented
without it: a drawn river crossed a generated ridge and stopped there, or
drained back toward a hollow halfway along. So before the climate and the
water are solved, :func:`shape_ground` grades every author river: each
river drains to the mouth it climbs least to reach (world/author_drainage.py),
and every cell of it is cut to just below the cells upstream of it. On the
author's own heights the heights win: no valley is opened beside a river,
and one that would have to be cut through a ridge ends short of it and is
counted. Each drawn lake is cut into a basin at its drawn extent, its level set by the
river that leaves it, and drainage-basin outlines become the divides
between rivers. With "Only my rivers" the author's are the only channels drawn
on their map; ground the world added round a smaller map keeps its own.
"""
from __future__ import annotations

import base64
import hashlib
import io
from collections import deque
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

SCHEMA_VERSION = 1
#: "only-mine": on the author's map theirs are the only channels.
#: "with-tributaries": generated tributaries join them.
MODES = ("only-mine", "with-tributaries")
DEFAULT_MODE = "only-mine"
#: Colours are matched within this RGB distance, as painted plate lines are.
DEFAULT_TOLERANCE = 90
TOLERANCE_RANGE = (10, 220)
#: A river end this close (a share of the sheet's width) to another river, a
#: lake or the coast is joined to it.
DEFAULT_GAP = .015
GAP_RANGE = (0.0, .05)
#: The guide is read at most this wide.
WORK_WIDTH = 2048
#: Drawn wider than this share of the short side, the river colour is a lake.
LAKE_WIDTH_SHARE = .015
#: Ends of a network that reaches neither the coast nor a lake are listed
#: by place, up to this many.
LISTED_ENDS = 6
#: A basin smaller than this share of the land is a gap between two lines.
MIN_BASIN_SHARE = .002
#: Safety ceilings only, far past any drawn guide (a continent painted river
#: by river is about 1,200 lines and 200 lakes): a guide is a whole river
#: system, and every river and lake on it is kept. A scan noisy enough to
#: reach them is told how many were left out, never cut silently.
MAX_LAKES = 20000
MAX_BASINS = 64
MAX_POLYGON_POINTS = 400
from .drawn_rivers import MAX_RIVERS  # noqa: E402  (one limit for all of them)
#: A lake is at least this many pixels of its paint: smaller is a speck of
#: compression noise, not a pond.
MIN_LAKE_PIXELS = 3
#: With more than this share of its rim on a river's paint, a speck of the
#: lakes' shade is that river's antialiased edge.
POND_RIVER_SHARE = .3
#: This share of the open sea in the lakes' colour is a painted sea.
SEA_IN_LAKE_BLUE = .02
#: Lines whose rims, filled in, leave fewer than this share of their pieces
#: were dots of ink to begin with.
DOTTED_SHARE = .6
PREVIEW_WIDTH = 960
#: Watery hues (OpenCV's 0-180 scale): a river colour among these is
#: preferred to a line-like colour of another hue.
WATER_HUES = (75, 135)
#: Two colours nearer than this (RGB distance) are one paint with its
#: antialiasing and noise; farther apart, two paints (a river and a lake in
#: two shades of blue).
SAME_COLOUR = 20
#: Colours this saturated or more are ink; a pale lake blue counts.
INKED_SATURATION = 60
#: The picture's colour groups read, largest first.
MAX_GROUPS = 10
#: A paint covering less of the sheet is noise (a handful of small lakes
#: in their own blue cover about 0.04%).
GROUP_SHARE = .0002
PALETTE_LIMIT = 12
#: A line's full ink is at least this share of its commonest shade.
INK_SHARE = .2
#: A paint within this RGB distance and hue of the ink picked for a role is
#: offered as another shade of it.
SHADE_REACH = 100
SHADE_HUE = 8
PALETTE_ROLES = ("river", "lake", "basin", "land", "sea", "ignore")


class RiverGuideError(ValueError):
    """A guide that needs the author's palette choices before it can build."""

    def __init__(self, message: str, palette: Mapping[str, Any]):
        super().__init__(message)
        self.river_palette = palette
#: A lake colour fills at least the first and less than the second share of
#: the land; filling more, it is the ground the rivers are drawn on.
LAKE_INLAND_FILL = (.0005, .5)

RIVER_RGB = (120, 200, 255)
LAKE_RGB = (60, 150, 220)
BASIN_RGB = (214, 120, 220)
BRIDGE_RGB = (250, 190, 40)
END_RGB = (236, 72, 72)
LAND_RGB = (92, 98, 84)
SEA_RGB = (24, 36, 56)
COAST_RGB = (176, 184, 170)


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

def options(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """The river guide settings an upload or recipe entry carries, checked;
    absent ones are left out so the reader picks its own."""
    from .tectonic_painted import hex_colour, parse_colour
    out: Dict[str, Any] = {}
    for key in ("river_colour", "lake_colour", "basin_colour"):
        value = entry.get(key)
        if key != "river_colour" and str(value or "").lower() == "none":
            out[key] = "none"
            continue
        colour = parse_colour(value)
        if colour is not None:
            out[key] = hex_colour(colour)
    for key, (low, high), cast in (("tolerance", TOLERANCE_RANGE, int), ("gap", GAP_RANGE, float)):
        try:
            value = cast(entry[key])
        except (KeyError, TypeError, ValueError):
            continue
        if np.isfinite(value):
            out[key] = min(high, max(low, value))
    try:
        count = int(entry.get("colour_count") or 0)
    except (TypeError, ValueError, OverflowError):
        count = 0
    if 2 <= count <= PALETTE_LIMIT:
        out["colour_count"] = count
    legend = entry.get("legend")
    if isinstance(legend, Mapping) and 0 < len(legend) <= PALETTE_LIMIT:
        colours = [(parse_colour(colour), role) for colour, role in legend.items()
                   if role in PALETTE_ROLES]
        checked = {hex_colour(colour): role for colour, role in colours if colour is not None}
        if checked:
            out["legend"] = checked
    mode = str(entry.get("mode") or "")
    if mode in MODES:
        out["mode"] = mode
    return out


def mode_of(record: Optional[Mapping[str, Any]]) -> str:
    mode = str((record or {}).get("mode") or "")
    return mode if mode in MODES else DEFAULT_MODE


# ---------------------------------------------------------------------------
# Reading the picture
# ---------------------------------------------------------------------------

def _decode(data: bytes) -> Tuple[np.ndarray, List[int]]:
    """The picture as RGB (transparency laid on white), and its own [h, w]."""
    from .tectonic_painted import decode
    try:
        return decode(data)
    except ValueError as exc:
        raise ValueError(str(exc).replace("painted plate map", "river guide")) from exc


def _hue(rgb: Sequence[int]) -> int:
    import cv2
    return int(cv2.cvtColor(np.uint8([[list(rgb)]]), cv2.COLOR_RGB2HSV)[0, 0, 0])


def _hue_apart(a: int, b: int) -> int:
    return min(abs(a - b), 180 - abs(a - b))


def colour_groups(picture: np.ndarray, land: np.ndarray) -> List[Dict[str, Any]]:
    """The picture's inked colours, told apart by colour rather than by hue,
    largest first: two shades of blue are a river and a lake, not one hue.

    Each group is a colour with its antialiasing and noise: ``hex`` the
    median of its pixels, ``share`` of the sheet, ``line_like`` the share
    lying in narrow strokes, ``filled`` the share lying in filled areas and
    ``on_land`` the share inside the main map's coastline (or water it
    encloses); ``inland_fill`` is how much of that inland area its filled
    areas cover, away from the coast, so a sea painted in the lakes' blue
    still shows its lakes."""
    import cv2
    from .tectonic_painted import STROKE_WIDTH_SHARE, VIVID_VALUE, hex_colour, small_keeping_lines
    small = small_keeping_lines(picture, 1024)
    land_small = _fit_land(_inland(np.asarray(land, bool)), small.shape[:2])
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    inked = (hsv[..., 1] >= INKED_SATURATION) & (hsv[..., 2] >= VIVID_VALUE)
    total = inked.size
    if inked.sum() < total * .0005:
        return []
    pixels = small[inked].astype(np.int32)
    keys = (pixels[:, 0] // 8) * 1024 + (pixels[:, 1] // 8) * 32 + pixels[:, 2] // 8
    # Counted with each bin's neighbours: a compressed picture scatters one
    # paint over many nearby shades, none of which alone looks like much.

    def with_beside(counts: np.ndarray) -> np.ndarray:
        cube = np.pad(counts.reshape(32, 32, 32), 1)
        return sum(cube[1 + dr:33 + dr, 1 + dg:33 + dg, 1 + db:33 + db]
                   for dr in (-1, 0, 1) for dg in (-1, 0, 1) for db in (-1, 0, 1)).reshape(-1)

    bins = with_beside(np.bincount(keys, minlength=32768))
    # The colours of each bin's pixels added up, for their mean.
    totals = np.stack([with_beside(np.bincount(keys, weights=pixels[:, channel], minlength=32768))
                       for channel in range(3)], axis=1)
    raw: List[np.ndarray] = []
    for peak in np.argsort(bins, kind="stable")[::-1]:
        if bins[peak] < total * GROUP_SHARE or len(raw) >= 4 * MAX_GROUPS:
            break
        # The paint's own colour, not the bin's middle.
        centre = totals[peak] / bins[peak]
        if any(np.linalg.norm(centre - other) < SAME_COLOUR for other in raw):
            continue
        raw.append(centre)
    radius = [2.0 * SAME_COLOUR] * len(raw)
    shades = len(raw)  # the hue pass's centres follow
    # What no shade claims, grouped by hue: small lakes on a compressed
    # picture are one blue scattered too widely for any shade to count.
    hue = hsv[..., 0][inked].astype(np.int32)
    left = (np.ones(len(pixels), bool) if not raw else
            np.stack([np.sqrt(((pixels - c) ** 2).sum(axis=1)) for c in raw]).min(axis=0) > 2 * SAME_COLOUR)
    for band in np.argsort(np.bincount(hue[left] // 10, minlength=18))[::-1]:
        members = left & (hue // 10 == band)
        if members.sum() < total * GROUP_SHARE or len(raw) >= 4 * MAX_GROUPS:
            break
        centre = pixels[members].mean(axis=0)
        if any(np.linalg.norm(centre - other) < SAME_COLOUR for other in raw):
            continue
        raw.append(centre)
        spread = np.sqrt(((pixels[members] - centre) ** 2).sum(axis=1))
        radius.append(max(2.0 * SAME_COLOUR, float(np.percentile(spread, 90))))
    if not raw:
        return []
    # A thin line's antialiased edge is its paint blended toward the ground
    # (red into pink on white): a shade lying between a backdrop and a
    # stronger paint, in thin runs, belongs to it, so one red is one group.
    # A lake in a paler shade of the rivers' blue fills an area of its own,
    # and stays its own paint.
    backdrops = [np.median(small[part], axis=0).astype(float)
                 for part in (land_small, ~land_small) if part.any()]
    distance = np.stack([np.sqrt(((pixels - centre) ** 2).sum(axis=1)) / (reach / (2 * SAME_COLOUR))
                         for centre, reach in zip(raw, radius)])
    nearest_raw = distance.argmin(axis=0)
    close = distance.min(axis=0) <= 2 * SAME_COLOUR
    raw_masks = []
    for i in range(len(raw)):
        mask = np.zeros(inked.shape, bool)
        mask[inked] = close & (nearest_raw == i)
        raw_masks.append(mask)
    thin = [(cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0).sum()
            < .3 * max(1, int(mask.sum())) for mask in raw_masks]
    order = sorted(range(len(raw)), key=lambda i: (i >= shades, -max(
        (float(np.linalg.norm(raw[i] - b)) for b in backdrops), default=0.0)))
    owner = {}
    kept_raw: List[int] = []
    centres: List[np.ndarray] = []
    for i in order:
        for k, j in enumerate(kept_raw):
            if thin[i] and any(_blend_of(raw[i], raw[j], b) for b in backdrops):
                owner[i] = k
                break
        else:
            if len(centres) < MAX_GROUPS:
                owner[i] = len(centres)
                kept_raw.append(i)
                centres.append(raw[i])
    mapped = np.asarray([owner.get(i, -1) for i in range(len(raw))])
    nearest = mapped[nearest_raw]
    close &= nearest >= 0
    size = max(5, int(round(small.shape[1] * STROKE_WIDTH_SHARE)) | 1)
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    inland_core = cv2.erode(land_small.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    inland_cells = max(1, int(inland_core.sum()))
    found: List[Dict[str, Any]] = []
    for index in range(len(centres)):
        mask = np.zeros(inked.shape, bool)
        mask[inked] = close & (nearest == index)
        count = int(mask.sum())
        if count < total * GROUP_SHARE:
            continue
        opened = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, disc) > 0
        # Small compact blobs (ponds a few pixels across) are filled areas
        # too, though narrower than the opening: roughly round, mostly full.
        parts, blob_labels, blob_stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
        wide = blob_stats[:, cv2.CC_STAT_WIDTH]
        tall = blob_stats[:, cv2.CC_STAT_HEIGHT]
        compact = ((blob_stats[:, cv2.CC_STAT_AREA] >= 9) & (np.minimum(wide, tall) >= 3)
                   & (np.maximum(wide, tall) <= 4 * np.minimum(wide, tall))
                   & (blob_stats[:, cv2.CC_STAT_AREA] >= .4 * wide * tall))
        compact[0] = False
        blobs = compact[blob_labels] & mask
        strokes = mask & ~opened & ~blobs
        # Strokes run some way: a fill's ragged edge is not a line. An
        # antialiased hairline is dotted, so gaps of a pixel or two are bridged.
        joined = cv2.dilate(strokes.astype(np.uint8), np.ones((5, 5), np.uint8))
        pieces, labels, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
        reach = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
        runs = reach >= max(5, .02 * small.shape[1])
        runs[0] = False
        # The paint itself: the group's most colourful fifth, not its
        # antialiased blends into the land or the sea.
        own = small[mask].astype(float)
        chroma = own.max(axis=1) - own.min(axis=1)
        own = own[chroma >= np.percentile(chroma, 80)]
        found.append({"hex": hex_colour(own.mean(axis=0)),
                      "share": round(count / total, 5),
                      "line_like": round(float((runs[labels] & strokes).sum() / count), 3),
                      "filled": round(float(max(opened.sum(), blobs.sum()) / count), 3),
                      "on_land": round(float((mask & land_small).sum() / count), 3),
                      "inland_fill": round(float(((opened | blobs) & inland_core).sum() / inland_cells), 5)})
    found.sort(key=lambda row: row["share"], reverse=True)
    return found


def _blend_of(shade: np.ndarray, paint: np.ndarray, ground: np.ndarray) -> bool:
    """Whether ``shade`` lies between ``ground`` and ``paint``: the paint
    thinned toward the ground, as an antialiased edge is."""
    span = np.asarray(paint, float) - ground
    length = float(np.linalg.norm(span))
    if length < 40:
        return False
    offset = np.asarray(shade, float) - ground
    t = float(offset @ span) / (length * length)
    residual = float(np.linalg.norm(offset - t * span))
    return .1 <= t <= 1.0 and residual <= max(16.0, .15 * length)


def _watery(colour: Sequence[int]) -> bool:
    return WATER_HUES[0] <= _hue(colour) <= WATER_HUES[1]


def _pick_colours(picture: np.ndarray, land: np.ndarray, chosen: Mapping[str, Any]) -> Dict[str, Any]:
    """The river, lake and basin colours, each the author's or detected
    among the picture's colour groups."""
    from .tectonic_painted import LINE_LIKE, dark_lines, parse_colour
    groups = colour_groups(picture, land)
    lined = sorted((row for row in groups if row["line_like"] >= LINE_LIKE),
                   key=lambda row: row["share"] * row["line_like"], reverse=True)
    if not any(_watery(parse_colour(row["hex"])) for row in lined):
        # No blue lines: black rivers on light land come before a line in
        # another colour, which on a river map is the basins drawn round
        # them, a border or a road.
        lined = [row for row in dark_lines(picture, _inland(np.asarray(land, bool)))
                 if row["line_like"] >= LINE_LIKE] + lined
    watery = [row for row in lined if _watery(parse_colour(row["hex"]))]
    picked: Dict[str, Any] = {"candidates": groups}
    if chosen.get("river_colour"):
        picked["river"], picked["river_source"] = parse_colour(chosen["river_colour"]), "chosen"
    elif watery or lined:
        best = (watery or lined)[0]
        # On fine lines most pixels are the ink thinned toward the ground, so
        # the largest shade is a pale one. The ink itself is the shade it is
        # a blend of; read by the pale one, lines a pixel apart run together.
        if np.asarray(land, bool).any():
            ground = np.median(picture[np.asarray(land, bool)], axis=0).astype(float)
            pale = np.asarray(parse_colour(best["hex"]), float)
            full = [row for row in lined if row["share"] >= INK_SHARE * best["share"]
                    and np.linalg.norm(parse_colour(row["hex"]) - ground) > np.linalg.norm(pale - ground)
                    and _blend_of(pale, np.asarray(parse_colour(row["hex"]), float), ground)]
            best = max(full, default=best, key=lambda row: float(
                np.linalg.norm(parse_colour(row["hex"]) - ground)))
        picked["river"], picked["river_source"] = parse_colour(best["hex"]), "detected"
    else:
        raise ValueError("No river colour could be found: no colour on this picture lies in "
                         "narrow lines, and it has no dark lines on a light background. "
                         "Pick the colour your rivers are drawn in.")
    river_hue = _hue(picked["river"])
    # Black or grey rivers have no hue of their own: any vivid line is apart.
    river_grey = max(picked["river"]) - min(picked["river"]) <= 60

    def apart(row: Mapping[str, Any], *others: Optional[Sequence[int]]) -> bool:
        colour = np.asarray(parse_colour(row["hex"]), float)
        return all(other is None or np.linalg.norm(colour - np.asarray(other, float)) >= SAME_COLOUR
                   for other in others)

    if chosen.get("lake_colour") == "none":
        picked["lake"], picked["lake_source"] = None, "none"
    elif chosen.get("lake_colour"):
        picked["lake"], picked["lake_source"] = parse_colour(chosen["lake_colour"]), "chosen"
    else:
        # A painted sea lies outside the coastline, and a lake may share
        # the rivers' hue in another shade.
        # Filled areas inside the coastline in a colour of their own, but
        # not the ground itself (the colour covering most of the land).
        # A blue that is not drawn in lines is the lakes, even when its
        # ponds are too small to count as filled areas: on a compressed
        # picture of a whole continent most lakes are a few pixels across
        # and their edges smear, so only a fifth of the paint reads as fill.
        filled = [row for row in groups if (row["filled"] >= .5
                                            or (row["filled"] >= .1 and row["line_like"] < LINE_LIKE / 2
                                                and row["on_land"] >= .9
                                                and _watery(parse_colour(row["hex"])))
                                            or (row["filled"] >= .25 and row["line_like"] < LINE_LIKE
                                                and _watery(parse_colour(row["hex"]))))
                  and LAKE_INLAND_FILL[0] <= row["inland_fill"] < LAKE_INLAND_FILL[1]
                  # Dots too small to be areas at all, in a blue that is
                  # neither drawn in lines nor a shade of the rivers'.
                  or (row["on_land"] >= .9 and row["line_like"] < .05
                      and row["share"] >= LAKE_INLAND_FILL[0] and _watery(parse_colour(row["hex"]))
                      and (river_grey or _hue_apart(_hue(parse_colour(row["hex"])), river_hue) > 15))]
        filled = [row for row in filled if row["inland_fill"] < LAKE_INLAND_FILL[1]
                  and apart(row, picked["river"])
                  and (_watery(parse_colour(row["hex"]))
                       or max(parse_colour(row["hex"])) - min(parse_colour(row["hex"])) > 60)]
        filled.sort(key=lambda row: (row["inland_fill"], row["share"]), reverse=True)
        picked["lake_candidates"] = filled
        picked["lake"] = parse_colour(filled[0]["hex"]) if filled else None
        picked["lake_source"] = "detected" if filled else "none"
    if chosen.get("basin_colour") == "none":
        picked["basin"], picked["basin_source"] = None, "none"
    elif chosen.get("basin_colour"):
        picked["basin"], picked["basin_source"] = parse_colour(chosen["basin_colour"]), "chosen"
    else:
        # A second line-like colour well away from the water's hue: the
        # outlines of the basins, when the author drew them.
        others = [row for row in lined if apart(row, picked["river"], picked.get("lake"))
                  and (river_grey or _hue_apart(_hue(parse_colour(row["hex"])), river_hue) > 15)
                  and not _watery(parse_colour(row["hex"]))
                  and max(parse_colour(row["hex"])) - min(parse_colour(row["hex"])) > 60]
        picked["basin"] = parse_colour(others[0]["hex"]) if others else None
        picked["basin_source"] = "detected" if others else "none"
    return picked


def _palette_indices(picture: np.ndarray, colours: Sequence[Sequence[int]]
                     ) -> Tuple[np.ndarray, np.ndarray]:
    """Nearest palette paint and squared distance, in bounded row blocks."""
    nearest = np.empty(picture.shape[:2], dtype=np.uint8)
    distances = np.empty(picture.shape[:2], dtype=np.int32)
    for start in range(0, picture.shape[0], 128):
        block = picture[start:start + 128].astype(np.int32)
        row_ids = nearest[start:start + 128]
        best = distances[start:start + 128]
        best.fill(np.iinfo(np.int32).max)
        for index, colour in enumerate(colours):
            squared = ((block - colour) ** 2).sum(axis=2, dtype=np.int32)
            closer = squared < best
            best[closer] = squared[closer]
            row_ids[closer] = index
    return nearest, distances


def _png_url(image: Image.Image) -> str:
    stream = io.BytesIO()
    image.save(stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def _shade_role(colour: Sequence[int], picked: Mapping[str, Any],
                ground: Sequence[int]) -> Optional[str]:
    """The role whose paint ``colour`` is another shade of, or None."""
    def apart(a, b):
        return float(np.linalg.norm(np.subtract(a, b, dtype=float)))

    if max(colour) - min(colour) <= 60:
        return None  # greys, the ground and its rims have no ink's hue
    inks = {role: picked[role] for role in ("river", "lake", "basin") if picked.get(role) is not None}
    near = sorted((apart(colour, ink), role) for role, ink in inks.items()
                  if _hue_apart(_hue(colour), _hue(ink)) <= SHADE_HUE)
    if not near or near[0][0] > SHADE_REACH:
        return None
    distance, role = near[0]
    if len(near) > 1 and near[1][0] < 1.5 * distance:
        return None  # between two paints of one hue: the author's to say
    return role if distance < apart(colour, ground) and distance < apart(colour, (255, 255, 255)) else None


def _review_palette(rgb: np.ndarray, picked: Mapping[str, Any],
                    settings: Mapping[str, Any], *, images: bool = True) -> Dict[str, Any]:
    """The upload and its posterised copy share one set of selectable paints."""
    from .tectonic_painted import hex_colour, parse_colour
    image = Image.fromarray(rgb)
    image.thumbnail((720, 480), Image.Resampling.NEAREST)
    small = np.asarray(image)
    pixels = small.reshape(-1, 3).astype(np.int32)
    keys = (pixels[:, 0] // 8) * 1024 + (pixels[:, 1] // 8) * 32 + pixels[:, 2] // 8
    counts = np.bincount(keys, minlength=32768)
    sums = np.stack([np.bincount(keys, weights=pixels[:, axis], minlength=32768)
                     for axis in range(3)], axis=1)
    order = np.flatnonzero(counts)
    order = order[np.argsort(-counts[order], kind="stable")]
    strongest = tuple(np.rint(sums[order[0]] / counts[order[0]]).astype(int))
    limit = settings.get("colour_count", PALETTE_LIMIT)
    assigned = settings.get("legend", {})
    candidates = [parse_colour(row["hex"]) for row in picked.get("candidates", [])]
    colours: List[Sequence[int]] = []

    def offer(colour, separation):
        if colour is not None and len(colours) < limit and not any(
                np.linalg.norm(np.subtract(colour, other, dtype=float)) < separation for other in colours):
            colours.append(colour)

    for key in assigned:
        offer(parse_colour(key), 1)
    offer(strongest, 1)
    for role in ("river", "lake", "basin"):
        offer(picked.get(role), 1)
    for colour in candidates:
        offer(colour, SAME_COLOUR)
    for index in order:
        if len(colours) >= limit or counts[index] < pixels.shape[0] * .0005:
            break
        offer(tuple(np.rint(sums[index] / counts[index]).astype(int)), SAME_COLOUR)
    if len(colours) < limit and "colour_count" in settings:
        # A paint can still be split into finer shades with an explicit count.
        # A flat picture naturally stops once it has no more distinct colours.
        fallback = image.quantize(colors=limit).convert("RGB")
        for colour in np.unique(np.asarray(fallback).reshape(-1, 3), axis=0):
            offer(tuple(int(channel) for channel in colour), 1)

    indices, _distances = _palette_indices(small, colours)
    guessed: Dict[str, str] = {}
    detected = set()
    if not assigned:
        for role in ("river", "lake", "basin"):
            colour = picked.get(role)
            if colour is not None:
                nearest = min(colours, key=lambda paint: np.linalg.norm(
                    np.subtract(colour, paint, dtype=float)))
                if np.linalg.norm(np.subtract(nearest, colour, dtype=float)) < SAME_COLOUR:
                    key = hex_colour(nearest)
                    if key not in guessed:
                        guessed[key] = role
                        if picked.get(f"{role}_source") == "detected":
                            detected.add(key)
        # A smeared or antialiased picture shows one ink as several paints.
        # Its other shades are offered in its role too: left at Ignore, the
        # body of every river would be dropped as soon as any role is changed.
        # The palest, nearer the ground than the ink, stay out: they are the
        # rims, and would run lines a pixel apart together.
        for colour in colours:
            key = hex_colour(colour)
            if key in guessed:
                continue
            role = _shade_role(colour, picked, strongest)
            if role:
                guessed[key] = role
    rows = []
    for index, colour in enumerate(colours):
        locations = np.flatnonzero(indices == index)
        if not locations.size:
            continue
        hexa = hex_colour(colour)
        row = {"hex": hexa, "share": locations.size / indices.size,
               "role": assigned.get(hexa, guessed.get(hexa, "ignore")),
               "detected": hexa in detected}
        if images:
            cy, cx = divmod(int(locations[locations.size // 2]), small.shape[1])
            crop = image.crop((max(0, cx - 26), max(0, cy - 20),
                               min(image.width, cx + 26), min(image.height, cy + 20)))
            row["crop_data_url"] = _png_url(crop)
        rows.append(row)
    rows.sort(key=lambda row: row["share"], reverse=True)
    if not images:
        return {"rows": rows}
    posterised = np.asarray(colours, dtype=np.uint8)[indices]
    return {"rows": rows, "source_data_url": _png_url(image),
            "posterised_data_url": _png_url(Image.fromarray(posterised))}


def _sheet_picture(rgb: np.ndarray, main_source: Mapping[str, Any],
                   operations: Sequence[Mapping[str, Any]]) -> np.ndarray:
    """The picture stretched over the main map's sheet and given its crop,
    turns, flips and seam roll, at most WORK_WIDTH wide."""
    import cv2
    from .import_guides import GEOMETRIC_OPERATIONS
    from .import_workshop import apply_operations
    height, width = np.shape(main_source["field"])[:2]
    fitted = cv2.resize(rgb, (int(width), int(height)), interpolation=cv2.INTER_AREA
                        if rgb.shape[1] > width else cv2.INTER_LINEAR).astype(float)
    moved = [dict(step) for step in operations or []
             if str((step or {}).get("op") or "").lower() in GEOMETRIC_OPERATIONS]
    if moved:
        fitted = apply_operations({"field": fitted.mean(axis=2), "rgb": fitted, "alpha": None},
                                  moved)["rgb"]
    picture = np.clip(np.asarray(fitted), 0, 255).astype(np.uint8)
    if picture.shape[1] > WORK_WIDTH:
        size = (WORK_WIDTH, max(2, round(picture.shape[0] * WORK_WIDTH / picture.shape[1])))
        picture = cv2.resize(picture, size, interpolation=cv2.INTER_AREA)
    return picture


def _claimed(rgb: np.ndarray, colour: Sequence[int], rivals: Sequence[Optional[Sequence[int]]],
             tolerance: float) -> np.ndarray:
    """Pixels within the tolerance of ``colour`` and nearer it than to any
    rival. A lake picked a few shades off its paint still takes the lake,
    and does not swallow rivers in a neighbouring blue as a plain tolerance
    would; a rival as close as the colour itself (a sea painted in the
    lakes' blue) is that colour, not a rival."""
    target = np.asarray(colour, np.int32)
    others = [np.asarray(other, np.int32) for other in rivals if other is not None
              and np.linalg.norm(np.subtract(other, colour, dtype=float)) >= SAME_COLOUR]
    mask = np.zeros(rgb.shape[:2], bool)
    for start in range(0, rgb.shape[0], 256):
        block = rgb[start:start + 256].astype(np.int32)
        own = ((block - target) ** 2).sum(axis=2)
        claim = own <= int(tolerance) ** 2
        for other in others:
            claim &= own < ((block - other) ** 2).sum(axis=2)
        mask[start:start + 256] = claim
    return mask


#: An antialiased pixel at least this far from the ground toward a line's
#: ink is part of the line (a hairline is mostly such pixels).
INK_BLEND = .3


#: Shades this near the lakes' colour (RGB distance), and of its hue, are its
#: paint smeared by compression: a cyan pond three pixels across is saved as
#: a paler blue than a cyan lake.
LAKE_SMEAR = 130
LAKE_SMEAR_HUE = 12


def _lake_shades(picked: Mapping[str, Any], rivals: Sequence[Optional[Sequence[int]]]
                 ) -> List[Sequence[int]]:
    """The lake colour and the picture's other shades of it: groups of its
    hue, near it, and nearer it than any rival paint."""
    from .tectonic_painted import parse_colour
    lake = picked["lake"]
    shades = [lake]

    def apart(a, b):
        return float(np.linalg.norm(np.subtract(a, b, dtype=float)))

    for row in picked.get("candidates") or []:
        colour = parse_colour(row["hex"])
        if (SAME_COLOUR / 2 < apart(colour, lake) <= LAKE_SMEAR
                and _hue_apart(_hue(colour), _hue(lake)) <= LAKE_SMEAR_HUE
                and row["line_like"] < .3
                and all(other is None or apart(colour, other) > apart(colour, lake) for other in rivals)):
            shades.append(colour)
    return shades


def _ink_blends(rgb: np.ndarray, ground: Sequence[float],
                inks: Mapping[str, Optional[Sequence[int]]]) -> Dict[str, np.ndarray]:
    """Pixels that are a blend of the ground and one of the line inks, at
    least INK_BLEND of the way to the ink and lying close to the line
    between the two: the paler edge and dotted body of a line drawn one pixel
    wide and antialiased, which a colour tolerance takes for the ground. A
    pixel near more than one such blend goes to the nearest."""
    ground = np.asarray(ground, np.float32)
    rows = {name: np.asarray(ink, np.float32) - ground for name, ink in inks.items() if ink is not None}
    rows = {name: span for name, span in rows.items() if float(np.linalg.norm(span)) >= 80}
    out = {name: np.zeros(rgb.shape[:2], bool) for name in inks}
    if not rows:
        return out
    for start in range(0, rgb.shape[0], 256):
        block = rgb[start:start + 256].astype(np.float32) - ground
        best = np.full(block.shape[:2], np.inf, np.float32)
        owner = np.full(block.shape[:2], -1, np.int8)
        names = list(rows)
        for index, name in enumerate(names):
            span = rows[name]
            length = float(np.linalg.norm(span))
            t = (block @ span) / (length * length)
            residual = np.linalg.norm(block - t[..., None] * span, axis=2)
            fits = (t >= INK_BLEND) & (residual <= max(16.0, .12 * length)) & (residual < best)
            best[fits], owner[fits] = residual[fits], index
        for index, name in enumerate(names):
            out[name][start:start + 256] = owner == index
    return out


def _inland(land: np.ndarray) -> np.ndarray:
    """Land and the water it encloses: a lake the main map already shows
    is still a lake, while water reaching the sheet's edge is the sea."""
    import cv2
    pieces, labels = cv2.connectedComponents((~land).astype(np.uint8), connectivity=4)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    sea = np.isin(labels, edge[edge > 0])
    return ~sea


def _inland_fills(painted: np.ndarray, inland: np.ndarray, size: int) -> np.ndarray:
    """The lake colour's filled areas inside the coastline, or in water the
    coastline encloses. Paint that lies mostly in the open sea is a painted
    sea: only what is a lake's width inside the land is kept of it, so the
    slivers along a coast that does not quite meet the main map's go."""
    import cv2
    pieces, labels = cv2.connectedComponents(painted.astype(np.uint8), connectivity=8)
    at_sea = np.bincount(labels[painted & ~inland], minlength=pieces)
    inside = np.bincount(labels[painted & inland], minlength=pieces)
    sea_paint = at_sea > inside
    sea_paint[0] = False
    sliver = max(3, size // 3) | 1
    width = {False: sliver, True: size}
    kept = np.zeros(painted.shape, bool)
    # A lake lying wholly inside the land is kept as drawn, however small:
    # only paint reaching the coast can be a sliver of a misfitting sea.
    coastal = np.zeros(pieces, bool)
    coastal[np.unique(labels[painted & ~(cv2.erode(inland.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)])] = True
    coastal[0] = False
    kept |= painted & inland & ~sea_paint[labels] & ~coastal[labels]
    for is_sea in (False, True):
        part = painted & inland & (sea_paint[labels] == is_sea) & (coastal[labels] | is_sea)
        if part.any():
            disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (width[is_sea], width[is_sea]))
            kept |= cv2.morphologyEx(part.astype(np.uint8), cv2.MORPH_OPEN, disc) > 0
    return kept


def _fit_land(land: np.ndarray, shape: Sequence[int]) -> np.ndarray:
    land = np.asarray(land, bool)
    if land.shape == tuple(shape):
        return land
    return np.asarray(Image.fromarray(land.astype(np.uint8) * 255).resize(
        (int(shape[1]), int(shape[0])), Image.Resampling.NEAREST)) > 127


def _area_specks(mask: np.ndarray, minimum: int) -> np.ndarray:
    import cv2
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    keep = stats[:, cv2.CC_STAT_AREA] >= minimum
    keep[0] = False
    return keep[labels]


def _ponds(lakes: np.ndarray, river: np.ndarray, sea: np.ndarray, sure: int) -> np.ndarray:
    """The lakes of a mask without the specks that are none. A piece of
    ``sure`` pixels, three across somewhere, is a lake. Another, down to MIN_LAKE_PIXELS, is a
    pond unless it lies along a river: a river's antialiased rim passes
    through the lakes' shade on its way to the ground, in slivers that have
    the river down one side, where a pond meets it only at its ends. A
    speck on the coast is the painted sea showing past the coastline."""
    import cv2
    count, labels, stats, _ = cv2.connectedComponentsWithStats(lakes.astype(np.uint8), connectivity=8)
    square = np.ones((3, 3), np.uint8)
    solid = np.zeros(count, bool)
    solid[np.unique(labels[cv2.morphologyEx(lakes.astype(np.uint8), cv2.MORPH_OPEN, square) > 0])] = True
    keep = (stats[:, cv2.CC_STAT_AREA] >= sure) & solid
    keep[0] = False
    coast = cv2.dilate(sea.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    for piece in np.flatnonzero((stats[:, cv2.CC_STAT_AREA] >= MIN_LAKE_PIXELS) & ~keep):
        if piece == 0:
            continue
        left, top, wide, tall, _area = stats[piece]
        window = (slice(max(0, top - 1), top + tall + 1), slice(max(0, left - 1), left + wide + 1))
        own = labels[window] == piece
        if (own & coast[window]).any():
            continue
        ring = _ring8(np.pad(own, 1))[1:-1, 1:-1]
        keep[piece] = (river[window] & ring).sum() < POND_RIVER_SHARE * ring.sum()
    return keep[labels]


def _ring8(mask: np.ndarray) -> np.ndarray:
    """Cells beside ``mask`` (eight-connected), not wrapping."""
    import cv2
    return (cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~mask


#: A network that already reaches a lake is joined on only across a gap this
#: share of the full one: a break in its line, not the space to the next river.
LAKE_GAP_SHARE = 1 / 3


def _join_ends(lines: np.ndarray, lakes: np.ndarray, sea: np.ndarray, gap: float
               ) -> Tuple[np.ndarray, int]:
    """The river lines with each network that stops short of the coast joined
    to the river, lake or coast it stops short of, within ``gap`` of the
    width; and how many were joined.

    Only a network whose water has nowhere to go is joined, at its nearest
    end, once. The other free ends of a network that reaches the coast are
    its springs: on a map drawn river by river they lie a few pixels from
    the springs of the next basin, across the divide, and joining those
    would tie the whole continent into one river running through its
    mountains.
    """
    import cv2
    from .map_rivers import thin
    from .tectonic_painted import line_ends
    height, width = lines.shape
    skeleton = thin(lines)
    out = lines.astype(np.uint8)
    reach = gap * width
    if reach < 1 or not skeleton.any():
        return lines, 0
    drawn = lines | lakes
    count, pieces = cv2.connectedComponents(drawn.astype(np.uint8), connectivity=8)
    # The sea is piece 0 here: every piece touching it has its outlet.
    target = np.where(drawn, pieces, -1)
    target[sea & ~drawn] = 0
    solid = skeleton | lakes | sea
    outlet = np.zeros(count, bool)
    outlet[0] = True
    outlet[np.unique(pieces[_ring8(sea) & drawn])] = True
    outlet[np.unique(pieces[sea & drawn])] = True
    has_lake = np.zeros(count, bool)
    has_lake[np.unique(pieces[lakes])] = True
    has_lake[0] = False
    inset = cv2.distanceTransform(lines.astype(np.uint8), cv2.DIST_L2, 3)
    ways = []
    for (row, column), away in line_ends(skeleton, spur=max(3, width // 100)):
        own = int(pieces[row, column])
        if outlet[own] or not lines[row, column]:
            continue
        # A lake end is where the river meets its water, not a loose end.
        if lakes[max(0, row - 1):row + 2, max(0, column - 1):column + 2].any():
            continue
        edge = float(inset[row, column])
        limit = (reach * LAKE_GAP_SHARE if has_lake[own] else reach) + 2 * edge
        far = int(limit) + 1
        top, left = max(0, row - far), max(0, column - far)
        window = (slice(top, row + far + 1), slice(left, column + far + 1))
        near = np.argwhere(solid[window] & (target[window] >= 0) & (target[window] != own))
        if not len(near):
            continue
        offset = near + (top - row, left - column)
        distance = np.hypot(offset[:, 0], offset[:, 1])
        ahead = (distance <= limit) & (offset @ away >= -.25 * distance)
        # The nearest of every other piece ahead: the nearest may turn out
        # to be this one's own by the time its turn comes.
        indices = np.flatnonzero(ahead)[np.argsort(distance[ahead], kind="stable")]
        cells = near[indices] + (top, left)
        others, first = np.unique(target[cells[:, 0], cells[:, 1]], return_index=True)
        for other, index, cell in zip(others.tolist(), indices[first].tolist(), cells[first]):
            ways.append((float(distance[index]), own, other, (row, column),
                         (int(cell[0]), int(cell[1])), max(1, int(round(edge)))))
    ways.sort()
    parent = list(range(count))

    def find(piece: int) -> int:
        while parent[piece] != piece:
            parent[piece] = parent[parent[piece]]
            piece = parent[piece]
        return piece

    joined = 0
    for _distance, own, other, start, end, thickness in ways:
        a, b = find(own), find(other)
        if a == b or outlet[a]:
            continue
        parent[a] = b
        outlet[b] |= outlet[a]
        cv2.line(out, (start[1], start[0]), (end[1], end[0]), 1, thickness=thickness)
        joined += 1
    return out > 0, joined


#: More line ends than this in one place are a texture (a dithered or noisy
#: picture's speckle), not rivers meeting: none of them runs on into another.
MAX_MEETING = 64


def _merge_at_junctions(lines: List[List[Tuple[int, int]]]) -> List[List[Tuple[int, int]]]:
    """Segments traced between junctions, joined where a river runs straight
    on through one: at each junction the two segments nearest to opposite
    directions become one line, so a trunk stays one river and each
    tributary ends where it joins."""
    def direction(line, at_start):
        a = np.array(line[0] if at_start else line[-1], float)
        b = np.array(line[min(len(line) - 1, 6)] if at_start else line[max(0, len(line) - 7)], float)
        vector = b - a
        norm = float(np.hypot(*vector))
        return vector / norm if norm else vector

    lines = [list(line) for line in lines if len(line) >= 2]
    nodes: Dict[Tuple[int, int], List[Tuple[int, bool]]] = {}
    for index, line in enumerate(lines):
        nodes.setdefault(tuple(line[0]), []).append((index, True))
        nodes.setdefault(tuple(line[-1]), []).append((index, False))
    # Which end each end runs on into; a chain of them is one river.
    on: Dict[Tuple[int, bool], Tuple[int, bool]] = {}
    chain = list(range(len(lines)))

    def find(index: int) -> int:
        while chain[index] != index:
            chain[index] = chain[chain[index]]
            index = chain[index]
        return index

    for meeting in nodes.values():
        if not 3 <= len(meeting) <= MAX_MEETING:
            continue
        ways = [direction(lines[index], at_start) for index, at_start in meeting]
        opposite = sorted((float(a @ b), i, j) for i, a in enumerate(ways)
                          for j, b in enumerate(ways[i + 1:], i + 1))
        free = set(range(len(meeting)))
        for turn, i, j in opposite:
            if turn > -.2 or len(free) < 3:
                break
            a, b = meeting[i], meeting[j]
            if i not in free or j not in free or find(a[0]) == find(b[0]):
                continue
            on[a], on[b] = b, a
            chain[find(a[0])] = find(b[0])
            free -= {i, j}
    merged, used = [], set()
    for index in range(len(lines)):
        for at_start in (True, False):
            if index in used or (index, at_start) in on:
                continue
            # From a free end, along each segment and on into the next.
            path: List[Tuple[int, int]] = []
            here: Optional[Tuple[int, bool]] = (index, at_start)
            while here is not None:
                segment, forward = here
                used.add(segment)
                cells = lines[segment] if forward else lines[segment][::-1]
                path.extend(cells[1:] if path else cells)
                here = on.get((segment, not forward))
            merged.append(path)
    return merged


def _without_stairs(skeleton: np.ndarray) -> np.ndarray:
    """A thinned line with the inside corner of each stair removed, so a
    diagonal is a chain of single steps and only a real fork has three
    neighbours."""
    work = np.asarray(skeleton, bool).copy()
    padded = lambda mask: np.pad(mask, 1)  # noqa: E731
    for dy, dx in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
        p = padded(work)
        here = p[1:-1, 1:-1]
        vertical = p[1 + dy:p.shape[0] - 1 + dy, 1:-1]
        across = p[1:-1, 1 + dx:p.shape[1] - 1 + dx]
        corner = p[1 + dy:p.shape[0] - 1 + dy, 1 + dx:p.shape[1] - 1 + dx]
        back_v = p[1 - dy:p.shape[0] - 1 - dy, 1:-1]
        back_h = p[1:-1, 1 - dx:p.shape[1] - 1 - dx]
        back_c = p[1 - dy:p.shape[0] - 1 - dy, 1 - dx:p.shape[1] - 1 - dx]
        work &= ~(here & vertical & across & ~corner & ~back_v & ~back_h & ~back_c)
    return work


def _trace(skeleton: np.ndarray, spur: int) -> List[List[Tuple[int, int]]]:
    """A thinned network as lines from end or fork to the next end or fork.

    A fork's cells (a little cluster where three lines meet) are one node,
    each line ending at its middle; a burr shorter than ``spur`` cells from
    a fork to a free end is left out. Every step between two cells is walked
    once, so a picture that is all speckle costs no more than its cells."""
    import cv2
    height, width = skeleton.shape
    s = np.pad(np.asarray(skeleton, bool), 1)
    degrees = sum(np.roll(np.roll(s, dy, 0), dx, 1).astype(np.uint8)
                  for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx)
    count, clusters = cv2.connectedComponents((s & (degrees >= 3)).astype(np.uint8), connectivity=8)
    fork = np.flatnonzero(clusters)
    label = clusters.ravel()[fork]
    size = np.maximum(np.bincount(label, minlength=count), 1)
    centre = [(int(round(r)), int(round(c))) for r, c in zip(
        (np.bincount(label, weights=fork // (width + 2) - 1, minlength=count) / size).tolist(),
        (np.bincount(label, weights=fork % (width + 2) - 1, minlength=count) / size).tolist())]
    # Cells by their place in the padded sheet; a step is the cell above or
    # to the left of the other and which of its four ways on it is.
    across = width + 2
    here, degree, node = s.ravel().tobytes(), degrees.ravel().tobytes(), clusters.ravel()
    ways = ((-across - 1, 3), (-across, 2), (-across + 1, 1), (-1, 0),
            (1, 0), (across - 1, 1), (across, 2), (across + 1, 3))
    walked = bytearray(4 * len(here))

    def around(cell):
        """The cells beside one and the step to each."""
        return [(cell + way, 4 * (cell if way > 0 else cell + way) + turn)
                for way, turn in ways if here[cell + way]]

    def place(cell):
        return (cell // across - 1, cell % across - 1)

    lines = []
    ends = s & ((clusters > 0) | (degrees <= 1))
    for start in np.flatnonzero(ends).tolist():
        begins = int(node[start])
        for first, step in around(start):
            if walked[step] or (begins and node[first] == begins):
                continue
            line = [start, first]
            walked[step] = 1
            previous, current = start, first
            while degree[current] == 2:
                onward = next((row for row in around(current) if row[0] != previous), None)
                if onward is None or walked[onward[1]]:
                    break
                walked[onward[1]] = 1
                line.append(onward[0])
                previous, current = current, onward[0]
            finishes = int(node[line[-1]])
            if (begins == 0) != (finishes == 0) and len(line) < spur:
                continue  # a burr
            path = [place(cell) for cell in line]
            if begins:
                path[0] = centre[begins]
            if finishes:
                path[-1] = centre[finishes]
            lines.append(path)
    # Closed loops have no end or fork to start from.
    for cell in np.flatnonzero(s).tolist():
        if any(walked[step] for _other, step in around(cell)):
            continue
        loop, past = [cell], set()
        previous, current = None, cell
        while True:
            onward = next((row for row in around(current)
                           if row[0] != previous and row[0] not in past), None)
            if onward is None or walked[onward[1]]:
                break
            walked[onward[1]] = 1
            loop.append(onward[0])
            past.add(onward[0])
            previous, current = current, onward[0]
        if len(loop) > 2:
            lines.append([place(cell) for cell in loop])
    return lines


def _stroke(lines: np.ndarray) -> float:
    """How wide the lines are drawn, in pixels: 0 without any."""
    import cv2
    count = int(lines.sum())
    if not count:
        return 0.0
    # Area over length. The length is what thinning would leave, near enough
    # the pixels at least as deep in the stroke as all their neighbours.
    depth = cv2.distanceTransform(np.pad(lines, 1).astype(np.uint8), cv2.DIST_L2, 3)
    ridge = (depth > 0) & (depth >= cv2.dilate(depth, np.ones((3, 3), np.uint8)))
    return max(1.0, 2.0 * float(np.median(depth[ridge])) - .5)


def _polylines(lines: np.ndarray, *, minimum: int, spur: int) -> List[Dict[str, Any]]:
    from .map_rivers import MAX_POINTS_PER_RIVER, _simplify, thin
    height, width = lines.shape
    skeleton = _without_stairs(thin(lines))
    traced = _merge_at_junctions(_trace(skeleton, spur=spur))
    tolerance = max(.75, min(height, width) * .0008)
    rivers = []
    for line in traced:
        if len(line) < minimum:
            continue
        simplified = _simplify([(float(x), float(y)) for y, x in line], tolerance)
        if len(simplified) < 2:
            continue
        if len(simplified) > MAX_POINTS_PER_RIVER:
            step = len(simplified) / MAX_POINTS_PER_RIVER
            simplified = [simplified[min(len(simplified) - 1, int(i * step))]
                          for i in range(MAX_POINTS_PER_RIVER)]
        rivers.append({"cells": len(line),
                       "points": [[round((x + .5) / width, 6), round((y + .5) / height, 6)]
                                  for x, y in simplified]})
    rivers.sort(key=lambda row: -row["cells"])
    return rivers


def _polygons(mask: np.ndarray, *, minimum: int) -> List[Dict[str, Any]]:
    """Each piece of ``mask`` of at least ``minimum`` pixels as its outline,
    in sheet fractions, largest first. A piece too small for its outline to
    enclose anything (a pond two or three pixels across) is its pixels'
    bounding box, so it stays a lake rather than a line."""
    import cv2
    height, width = mask.shape
    pieces, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    rows = []
    for piece in range(1, pieces):
        area = int(stats[piece, cv2.CC_STAT_AREA])
        if area < minimum:
            continue
        x0, y0 = int(stats[piece, cv2.CC_STAT_LEFT]), int(stats[piece, cv2.CC_STAT_TOP])
        w, h = int(stats[piece, cv2.CC_STAT_WIDTH]), int(stats[piece, cv2.CC_STAT_HEIGHT])
        ring = None
        if min(w, h) >= 3:
            own = (labels[y0:y0 + h, x0:x0 + w] == piece).astype(np.uint8)
            contours, _ = cv2.findContours(own, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            contour = max(contours, key=cv2.contourArea)
            epsilon = max(.75, .0015 * min(height, width))
            ring = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2).astype(float)
            while len(ring) > MAX_POLYGON_POINTS:
                epsilon *= 1.5
                ring = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2).astype(float)
            ring = ring + (x0, y0) if len(ring) >= 3 and cv2.contourArea(ring.astype(np.float32)) > 0 else None
        if ring is None:
            # The pixels' own box: its corners are pixel edges, not centres.
            ring = np.array([[x0 - .5, y0 - .5], [x0 + w - .5, y0 - .5],
                             [x0 + w - .5, y0 + h - .5], [x0 - .5, y0 + h - .5]])
        rows.append({"area": area, "points": [[round((x + .5) / width, 6), round((y + .5) / height, 6)]
                                              for x, y in ring]})
    rows.sort(key=lambda row: -row["area"])
    for row in rows:
        row.pop("area")
    return rows


def read(data: bytes, filename: str, main_source: Mapping[str, Any],
         operations: Sequence[Mapping[str, Any]], land: np.ndarray,
         settings: Optional[Mapping[str, Any]] = None, *,
         review: bool = False) -> Dict[str, Any]:
    """A river guide read and fitted to the main map's sheet.

    Returns ``record`` (what the recipe keeps: rivers, lakes and basins in
    sheet fractions, the colours and the mode), ``report`` (what the review
    shows) and ``preview`` (the picture of the reading).
    """
    import cv2
    from .tectonic_painted import hex_colour, parse_colour
    chosen = options(settings or {})
    rgb, original = _decode(data)
    tolerance = float(chosen.get("tolerance", DEFAULT_TOLERANCE))
    gap = float(chosen.get("gap", DEFAULT_GAP))
    picture = _sheet_picture(rgb, main_source, operations)
    height, width = picture.shape[:2]
    land = _fit_land(land, (height, width))
    sea = ~land
    inland = _inland(land)
    short = min(height, width)
    legend = chosen.get("legend")
    picked: Dict[str, Any] = {}
    if legend:
        for role in ("river", "lake", "basin"):
            # The fullest of a role's shades is its ink.
            picked[role] = max((parse_colour(key) for key, value in legend.items() if value == role),
                               key=lambda colour: max(colour) - min(colour), default=None)
            picked[f"{role}_source"] = "chosen" if picked[role] is not None else "none"
    else:
        try:
            picked = _pick_colours(picture, land, chosen)
        except ValueError as exc:
            if not review:
                raise
            raise RiverGuideError(str(exc), _review_palette(
                rgb, {"candidates": colour_groups(picture, land)}, chosen)) from exc
    palette = (_review_palette(rgb, picked, chosen, images=review)
               if review or ("colour_count" in chosen and not legend) else {})
    if not legend and "colour_count" in chosen:
        legend = {row["hex"]: row["role"] for row in palette["rows"]}
        for role in ("river", "lake", "basin"):
            picked[role] = max((parse_colour(key) for key, value in legend.items() if value == role),
                               key=lambda colour: max(colour) - min(colour), default=None)
            if picked[role] is None:
                picked[f"{role}_source"] = "none"
    # An explicit legend places each pixel under its nearest paint. The
    # detector keeps its tolerance and the colours behind the ink as rivals.
    if legend:
        paints = [parse_colour(key) for key in legend]
        indices, distances = _palette_indices(picture, paints)
        within = distances <= int(tolerance) ** 2
        roles = np.asarray([PALETTE_ROLES.index(role) for role in legend.values()], dtype=np.uint8)
        pixel_roles = roles[indices]
        river, painted, basin_lines = ((pixel_roles == PALETTE_ROLES.index(role)) & within
                                       for role in ("river", "lake", "basin"))
    else:
        backdrops = [np.median(picture[mask], axis=0) for mask in (land, sea) if mask.any()]
        river = _claimed(picture, picked["river"], backdrops, tolerance)
        if not river.any():
            raise RiverGuideError(f"Nothing on the river guide is within the colour tolerance of "
                                  f"{hex_colour(picked['river'])}. Pick the river colour again or "
                                  "raise the tolerance.", palette)
        painted = np.zeros_like(river)
        if picked.get("lake") is not None:
            rivals = [picked["river"], picked.get("basin"), *backdrops]
            for shade in _lake_shades(picked, rivals):
                painted |= _claimed(picture, shade, rivals, tolerance)
        basin_lines = (_claimed(picture, picked["basin"], [picked["river"], picked.get("lake"), *backdrops],
                                tolerance) if picked.get("basin") is not None else np.zeros_like(river))
    # A hairline drawn antialiased reads as dots of its colour with paler
    # pixels between them, nearer the ground than the ink: those blends are
    # the line too, and the gaps left are closed, so a one-pixel river is one
    # line rather than a row of specks.
    if land.any():
        ground = (parse_colour(next((key for key, value in legend.items() if value == "land"), None))
                  if legend else None)
        if ground is None:
            ground = np.median(picture[land], axis=0)
        blends = _ink_blends(picture, ground, {"river": picked.get("river"), "basin": picked.get("basin")})
        # Not at the coast: there the ground blends into the sea, which on a
        # grey sea is exactly a half-inked black line. Nor in the sea's own
        # colour. A river's mouth is joined to the coast below.
        away = cv2.erode(land.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
        if sea.any():
            sea_colour = np.median(picture[sea], axis=0).astype(np.int32)
            away &= ((picture.astype(np.int32) - sea_colour) ** 2).sum(axis=2) > SAME_COLOUR ** 2
        # Only beside the ink itself: a hairline's dots and their paler
        # neighbours, not the pale rim of a lake that shares the blue.
        beside = np.ones((3, 3), np.uint8)
        off_lakes = ~(cv2.dilate(painted.astype(np.uint8), beside) > 0)
        rims = (blends["river"] & away & off_lakes
                & (cv2.dilate(river.astype(np.uint8), beside) > 0))
        basin_lines |= blends["basin"] & away & ~river
    bridge = np.ones((3, 3), np.uint8)

    def hairline(mask: np.ndarray) -> bool:
        # Lines a pixel or two wide: almost nothing survives a 3 x 3 opening.
        count = int(mask.sum())
        return count > 0 and (cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, bridge) > 0).sum() < .3 * count

    def pieces_of(mask: np.ndarray) -> int:
        return cv2.connectedComponents((mask & land).astype(np.uint8), connectivity=8)[0] - 1

    if land.any():
        whole = river | rims
        if hairline(whole & land):
            whole = (cv2.morphologyEx(whole.astype(np.uint8), cv2.MORPH_CLOSE, bridge) > 0) & ~painted
        # Lines that are whole already are left as they are: filled out, two
        # rivers drawn a few pixels apart would be tied together by rungs.
        if pieces_of(whole) < DOTTED_SHARE * pieces_of(river):
            river = whole
    if hairline(basin_lines & land):
        basin_lines = (cv2.morphologyEx(basin_lines.astype(np.uint8), cv2.MORPH_CLOSE, bridge) > 0) & ~river
    # Drawn wider than any river, the river colour is a lake.
    size = int(np.clip(round(short * LAKE_WIDTH_SHARE), 5, 41)) | 1
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    wide = cv2.morphologyEx(river.astype(np.uint8), cv2.MORPH_OPEN, disc) > 0
    lakes = _area_specks(wide & inland, 2 * size * size)
    if painted.any():
        # Closed, then the river's own pixels taken out again: a river's
        # antialiased edges are nearer a pale lake blue than its paint, and
        # closing would join them into a band along every river.
        painted = (cv2.morphologyEx(painted.astype(np.uint8), cv2.MORPH_CLOSE,
                                    np.ones((3, 3), np.uint8)) > 0) & ~river
        # A lake in its own paint that outlasts the sliver opening is a lake,
        # however small: a map's ponds are a few pixels across.
        # Paint along the coast is doubted only where the sea is in the lakes'
        # blue; on a black or white sea a lake may reach the shore.
        open_sea = ~inland
        blue_sea = bool(open_sea.any()) and float(painted[open_sea].mean()) >= SEA_IN_LAKE_BLUE
        fills = _inland_fills(painted, inland, size) if blue_sea else painted & inland
        lakes |= _ponds(fills, river, sea if blue_sea else np.zeros_like(sea), max(9, size * size))
    # What is too short to be a river is judged by how wide the lines are
    # drawn: twelve pixels are a smudge of a broad brush and a whole river of
    # a fine pen.
    stroke = _stroke(river & land & ~lakes)
    speck = int(np.clip(round(3 * stroke), 4, max(4, round(.006 * width))))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        (river & ~lakes).astype(np.uint8), connectivity=8)
    reach = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    keep = reach >= speck
    keep[0] = False
    lines = keep[labels] & land
    lines, joined = _join_ends(lines, lakes, sea, gap)
    lines &= land
    shortest = int(np.clip(round(2 * stroke), 3, max(3, short // 200)))
    rivers = _polylines(lines & ~lakes, minimum=shortest,
                        spur=int(np.clip(round(2 * stroke), 3, max(4, 2 * shortest))))
    if not rivers and not lakes.any() and not (basin_lines & land).any():
        raise RiverGuideError("No river lines or lakes were found inside your coastline. Check the "
                              "guide shows the same area as the main map, or pick the river colour.",
                              palette)
    # A network that touches neither the coast nor a lake has nowhere drawn
    # for its water to go.
    water = lines | lakes
    pieces, piece_labels = cv2.connectedComponents(water.astype(np.uint8), connectivity=8)
    coast = _ring8(sea) & water
    lake_touch = (_ring8(lakes) | lakes) & lines
    reaching = set(np.unique(piece_labels[coast | lake_touch]).tolist()) - {0}
    # A pond with no river is a lake standing by itself, not a lost network.
    inland = sorted(set(np.unique(piece_labels[lines & ~lakes]).tolist()) - reaching - {0})
    from .map_rivers import thin
    from .tectonic_painted import line_ends
    skeleton = thin(lines & ~lakes)
    open_ends = [((row + .5) / height, (column + .5) / width)
                 for (row, column), _away in line_ends(skeleton, spur=max(3, width // 100))
                 if piece_labels[row, column] in inland]
    basins: List[Dict[str, Any]] = []
    if basin_lines.any():
        basin_lines = _area_specks(basin_lines & ~river, max(3, int(round(.006 * width))))
        divides = cv2.dilate(basin_lines.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        regions = land & ~divides
        minimum = max(16, int(MIN_BASIN_SHARE * land.sum()))
        if basin_lines.any():
            basins = _polygons(regions, minimum=minimum)[:MAX_BASINS]
    lake_rows = _polygons(lakes, minimum=MIN_LAKE_PIXELS)
    # Only a scan far noisier than any drawing reaches these: said, not hidden.
    over_ceiling = {"rivers": max(0, len(rivers) - MAX_RIVERS), "lakes": max(0, len(lake_rows) - MAX_LAKES)}
    rivers, lake_rows = rivers[:MAX_RIVERS], lake_rows[:MAX_LAKES]
    notes = []
    if joined:
        notes.append(f"{joined} river end{'' if joined == 1 else 's'} stopping short of a river, "
                     f"lake or the coast {'was' if joined == 1 else 'were'} joined to it.")
    if inland:
        notes.append(f"{len(inland)} river network{'' if len(inland) == 1 else 's'} reach"
                     f"{'es' if len(inland) == 1 else ''} neither the coast nor a lake; "
                     f"{'its' if len(inland) == 1 else 'their'} water runs to "
                     f"{'its' if len(inland) == 1 else 'their'} lowest end and on by the ground. "
                     "The ends are ringed in red.")
    if picked.get("basin") is not None and not basins:
        notes.append("Basin outlines were looked for in the colour shown, but they divide no "
                     "land; choose None if your guide has none.")
    if (picked.get("basin") is not None and picked["basin_source"] == "detected" and basins):
        notes.append("Lines in a second colour were read as drainage-basin outlines; choose "
                     "None for the basin colour if they are something else.")
    mode = mode_of(chosen)
    record = {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "rivers": rivers, "lakes": lake_rows, "basins": basins,
        "river_colour": hex_colour(picked["river"]) if picked["river"] is not None else "none",
        "river_colour_source": picked["river_source"],
        "lake_colour": hex_colour(picked["lake"]) if picked.get("lake") is not None else "none",
        "lake_colour_source": picked["lake_source"],
        "basin_colour": hex_colour(picked["basin"]) if picked.get("basin") is not None else "none",
        "basin_colour_source": picked["basin_source"],
        "tolerance": round(tolerance, 3), "gap": round(gap, 4),
        **{key: chosen[key] for key in ("colour_count", "legend") if key in chosen},
    }
    land_cells = max(1, int(land.sum()))
    report = {
        "kind": "rivers", "label": "Rivers and lakes", "filename": str(filename),
        "shape": original, "fitted_to": [int(height), int(width)],
        "source_sha256": (__import__("world.upload_stream", fromlist=["sha256_of"]).sha256_of(data)),
        "river_count": len(rivers), "lake_count": len(lake_rows), "basin_count": len(basins),
        "lake_share_of_land": round(float(lakes.sum() / land_cells), 4),
        "river_share_of_land": round(float((lines & ~lakes).sum() / land_cells), 4),
        "left_out": over_ceiling,
        "joined_ends": int(joined), "inland_networks": len(inland),
        "open_ends": [[round(r, 4), round(c, 4)] for r, c in open_ends[:LISTED_ENDS]],
        "open_end_count": len(open_ends),
        "candidates": picked.get("candidates", []),
        "lake_candidates": picked.get("lake_candidates", []),
        **({"palette": palette} if review else {}),
        **{key: record[key] for key in ("mode", "river_colour", "river_colour_source", "lake_colour",
                                        "lake_colour_source", "basin_colour", "basin_colour_source",
                                        "tolerance", "gap")},
        "summary": summary_line(len(rivers), len(lake_rows), len(basins), mode),
        "notes": notes,
    }
    preview = preview_picture(land, lines, river & ~lakes, lakes, basin_lines, open_ends)
    return {"record": record, "report": report, "preview": preview}


def summary_line(rivers: int, lakes: int, basins: int, mode: str) -> str:
    parts = [f"{rivers} river line{'' if rivers == 1 else 's'}",
             f"{lakes} lake{'' if lakes == 1 else 's'}"]
    if basins:
        parts.append(f"{basins} drainage basin{'' if basins == 1 else 's'}")
    tail = ("only your rivers and lakes are drawn on your map" if mode == "only-mine"
            else "generated tributaries may join your rivers")
    return f"{', '.join(parts)}; {tail}."


def preview_picture(land: np.ndarray, lines: np.ndarray, strokes: np.ndarray,
                    lakes: np.ndarray, basin_lines: np.ndarray,
                    open_ends: Sequence[Tuple[float, float]]) -> str:
    """The reading over the coastline: land grey-green, sea dark, rivers
    pale blue, lakes blue, joined gaps amber, basin outlines violet and the
    ends of a network that reaches no coast or lake ringed in red."""
    import cv2
    height, width = land.shape
    size = (PREVIEW_WIDTH, max(2, round(height * PREVIEW_WIDTH / width)))

    def fit(mask, area=True):
        if mask.shape[1] == size[0]:
            return mask
        return cv2.resize(mask.astype(np.uint8) * 255, size,
                          interpolation=cv2.INTER_AREA if area else cv2.INTER_NEAREST) >= 64
    land_small = fit(land, area=False)
    picture = np.empty((size[1], size[0], 3), np.uint8)
    picture[...] = SEA_RGB
    picture[land_small] = LAND_RGB
    coast = land_small & np.logical_or.reduce(
        [np.roll(land_small, shift, axis) != land_small for shift in (-1, 1) for axis in (0, 1)])
    picture[coast] = COAST_RGB
    picture[fit(basin_lines)] = BASIN_RGB
    picture[fit(lakes)] = LAKE_RGB
    picture[fit(lines & ~strokes & ~lakes)] = BRIDGE_RGB
    picture[fit(strokes & ~lakes)] = RIVER_RGB
    radius = max(4, size[0] // 110)
    for row, column in open_ends:
        cv2.circle(picture, (int(column * size[0]), int(row * size[1])), radius, END_RGB,
                   thickness=max(1, radius // 3), lineType=cv2.LINE_AA)
    stream = io.BytesIO()
    Image.fromarray(picture).save(stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def as_geometry(record: Mapping[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Rivers, lakes and basins in whole-sheet longitude and latitude, the
    shape drawn geometry is placed in (world/drawn_rivers.place_geometry)."""
    def lonlat(points):
        return [[round(fx * 360.0 - 180.0, 6), round(90.0 - fy * 180.0, 6)] for fx, fy in points]
    return {
        "rivers": [{"name": f"River {index}", "points": lonlat(row["points"]), "source": "river-guide"}
                   for index, row in enumerate(record.get("rivers") or [], 1)
                   if len(row.get("points") or []) >= 2],
        "lakes": [{"points": lonlat(row["points"])} for row in record.get("lakes") or []
                  if len(row.get("points") or []) >= 3],
        "basins": [{"points": lonlat(row["points"])} for row in record.get("basins") or []
                   if len(row.get("points") or []) >= 3],
    }


# ---------------------------------------------------------------------------
# The ground under the author's rivers
# ---------------------------------------------------------------------------

#: Each cell of an author river is cut at least this far below the cells
#: upstream of it, so the water's way along it is never a flat.
STEP_M = .05
#: Land under a graded river stays this high above the datum, rising a
#: millimetre a cell upstream so even there it falls toward its mouth.
FLOOR_M = 1.0
FLOOR_RISE_M = .001
#: A lake's rim stands at least this far above its level, but where the
#: river leaves it.
RIM_MARGIN_M = .5
#: A drawn lake's floor: this far below its level per cell in from the
#: shore, never deeper than LAKE_MAX_DEPTH_M.
LAKE_DEPTH_M = 12.0
LAKE_MAX_DEPTH_M = 120.0
#: Drainage-basin outlines: the ground rises toward a basin's outline by up
#: to this much, so the divides between rivers lie where they were drawn.
BASIN_LIFT_M = 120.0
#: Beside an author river the ground stands at most VALLEY_FLOOR_M above
#: the river, rising VALLEY_SLOPE_M_PER_KM away from it: a broad valley.
VALLEY_FLOOR_M = 26.0
VALLEY_SLOPE_M_PER_KM = 20.0

_STEPS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def guide_from_recipe(world_dir: str) -> Optional[Dict[str, Any]]:
    """The river guide a world was imported with: its placed lakes and
    basins and its mode, or None."""
    import os
    from .manifest import read_json
    recipe = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), None)
    record = (recipe or {}).get("river_guide") if isinstance(recipe, Mapping) else None
    if not isinstance(record, Mapping):
        return None
    placed = record.get("placed") if isinstance(record.get("placed"), Mapping) else None
    geometry = placed or as_geometry(record)
    return {"mode": mode_of(record), "lakes": list(geometry.get("lakes") or []),
            "basins": list(geometry.get("basins") or [])}


def _neighbours(cell: int, width: int, height: int):
    row, column = divmod(cell, width)
    for dy, dx in _STEPS:
        r = row + dy
        if 0 <= r < height:
            yield r * width + (column + dx) % width


def lake_mask(guide: Optional[Mapping[str, Any]], width: int, height: int) -> np.ndarray:
    from .drawn_rivers import polygon_mask
    mask = np.zeros((height, width), bool)
    for row in (guide or {}).get("lakes") or []:
        mask |= polygon_mask(row.get("points") or [], width, height)
    return mask


def _basin_ids(guide: Optional[Mapping[str, Any]], width: int, height: int) -> np.ndarray:
    from .drawn_rivers import polygon_mask
    ids = np.zeros((height, width), np.int32)
    for index, row in enumerate((guide or {}).get("basins") or [], 1):
        ids[polygon_mask(row.get("points") or [], width, height) & (ids == 0)] = index
    return ids


def author_lines(operations: Sequence[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """The switched-on river lines an import brought (a drawing, a map, a
    river guide): the ones whose ground is graded."""
    from .edit_schema import enabled_operations
    from .recipe_rivers import is_recipe_river
    return [operation for operation in enabled_operations(operations)
            if is_recipe_river(operation)]


def line_mask(lines: Sequence[Mapping[str, Any]], width: int, height: int) -> np.ndarray:
    from .river_inclusion import line_cells
    mask = np.zeros(width * height, bool)
    for operation in lines:
        mask[line_cells(operation, width, height)] = True
    return mask.reshape(height, width)


#: Where the heights are the author's own, a river may be cut through a sill
#: up to this far below the lowest ground beside it. A cell's height is one
#: sample of ground a river was drawn finely across, so small sills are the
#: grid's; past this a cut is a canyon nobody drew, and the river ends short.
CLIMB_M = 300.0


def author_heights(report: Optional[Mapping[str, Any]]) -> bool:
    """Whether an import's land heights are the author's (a heightmap, a file
    of heights in metres, an Azgaar or Merak map), not relief borrowed from
    the generated world into their coastline."""
    from .terrain_import import METRES_KIND
    mapping = (report or {}).get("mapping") or {}
    if mapping.get("kind") == METRES_KIND:
        return True
    source = ((mapping.get("height_sources") or {}).get("land") or {}).get("source")
    return (str(mapping.get("applied_image_mode") or "") == "heightfield"
            and "borrowed_relief_drainage" not in mapping and source != "generated")


def author_network(grid, elevation: np.ndarray, land: np.ndarray,
                   lines: Sequence[Mapping[str, Any]], guide: Optional[Mapping[str, Any]] = None,
                   *, heights_win: bool = False):
    """Which way every author river runs on this ground, and the cells of
    the lakes (world/author_drainage.py). Decided once, on the ground as it
    was imported; every later stage follows it."""
    from .author_drainage import drain, lake_numbers
    from .river_inclusion import line_cells
    width, height = grid.w, grid.h
    land = np.asarray(land, bool)
    ground = np.asarray(elevation, float)
    numbers, lakes = lake_numbers((guide or {}).get("lakes") or [], land.ravel(), width)
    if heights_win:
        # The river's own bed is the lowest ground within a cell of its line.
        from .river_inclusion import _lowest_beside
        ground = _lowest_beside(np.where(land, ground, np.inf))
    paths = [line_cells(operation, width, height) for operation in lines]
    network = drain(ground.ravel(), land.ravel(), paths, numbers, width,
                    climb_m=CLIMB_M if heights_win else np.inf)
    network.lakes = lakes
    network.heights_win = heights_win
    return network


def shape_ground(grid, elevation: np.ndarray, land: np.ndarray,
                 lines: Sequence[Mapping[str, Any]], guide: Optional[Mapping[str, Any]] = None,
                 *, basins: bool = True, lake_depth_m: float = 60.0,
                 levels: Optional[Mapping[int, float]] = None, network=None
                 ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """The ground graded so the author's rivers and lakes hold their water.

    ``lines`` are the import's river lines (:func:`author_lines`); ``guide``
    the river guide's placed lakes and basins (:func:`guide_from_recipe`);
    ``network`` which way they run (:func:`author_network`, found here when
    not given). Every river cell is cut to STEP_M below the cells upstream
    of it (never below FLOOR_M on land). On relief the world made itself the
    land beside the rivers is held under a valley side (:func:`_valleys`),
    so a generated range the river was drawn across opens into a valley; on
    the author's own heights nothing beside a river is touched, and a river
    is not cut through ground CLIMB_M above it.

    Each lake is a basin at its drawn extent. Its level is where the river
    leaves it, or its lowest rim; its rim is held above that, and its floor
    deepens away from the shore to ``lake_depth_m`` in the middle, so it
    counts as a lake. With ``basins`` the ground of each drawn basin that
    holds a river rises toward its outline, so the divides lie there.
    ``levels`` (a lake's ``key`` to its ``level_m``, from an earlier pass)
    holds each lake at that level: its outlet and rim are put back where
    the erosion passes wore them below it.
    Returns the new elevation (a copy) and a report.
    """
    width, height = grid.w, grid.h
    z0 = np.asarray(elevation, dtype=float)
    z = z0.ravel().copy()
    original = z0.ravel()
    land_flat = np.asarray(land, bool).ravel()
    if network is None:
        network = author_network(grid, z0, land, lines, guide)
    down, number = network.down, network.lake
    river = (down != -2) & (number == 0)
    heights_win = bool(getattr(network, "heights_win", False))
    report: Dict[str, Any] = {"line_cells": int(river.sum()), "lake_cells": int((number > 0).sum()),
                              "networks": network.to_sea + network.to_lake + network.inland,
                              "to_sea": network.to_sea, "to_lake": network.to_lake,
                              "inland": network.inland, "joined_ends": network.joined_ends,
                              "heights_win": heights_win,
                              "ended_short": len(network.parted), "lakes": []}
    if not network.order:
        return z0.copy(), report
    distance: Dict[int, int] = {}
    members: Dict[int, List[int]] = {}
    for cell in network.order:
        below = int(down[cell])
        distance[cell] = distance[below] + 1 if below >= 0 else 0
        if number[cell]:
            members.setdefault(int(number[cell]), []).append(cell)

    def floor(cell: int) -> float:
        return FLOOR_M + FLOOR_RISE_M * distance[cell]

    # A lake's outlet is the cell its first-reached cell drains to; its rim
    # the land round it that no river runs over.
    rims: Dict[int, List[int]] = {}
    exits: Dict[int, int] = {}
    for lake, cells in members.items():
        exits[lake] = int(down[cells[0]])
        rims[lake] = sorted({other for cell in cells for other in _neighbours(cell, width, height)
                             if number[other] != lake and land_flat[other] and down[other] == -2})
    level: Dict[int, float] = {}
    lowest_above: Dict[int, float] = {}
    into_lake: Dict[int, float] = {}
    sill: Dict[int, float] = {}
    # From the heads down: every cell below the cells above it.
    for cell in reversed(network.order):
        lake = int(number[cell])
        below = int(down[cell])
        if not lake:
            want = sill[cell] if cell in sill else original[cell]
            if cell in lowest_above:
                want = min(want, lowest_above[cell] - STEP_M)
            if original[cell] > 0:
                want = max(want, floor(cell))
            z[cell] = want
            if below >= 0:
                if number[below]:
                    into = int(number[below])
                    into_lake[into] = min(into_lake.get(into, np.inf), want)
                else:
                    lowest_above[below] = min(lowest_above.get(below, np.inf), want)
            continue
        if cell != members[lake][0]:
            continue
        # The whole lake is upstream of its first cell: its level, now.
        rim = min((original[other] for other in rims[lake]), default=np.inf) - RIM_MARGIN_M
        out = exits[lake]
        held = (levels or {}).get(int(min(members[lake])))
        if held is not None:
            head = float(held)
        else:
            head = min(min(original[other] for other in members[lake]), rim,
                       into_lake.get(lake, np.inf) - STEP_M)
            if out >= 0 and original[out] < head:
                # The ground falls away at the outlet: the lake is let down
                # to it on relief the world made, and meets it half way on
                # the author's.
                head = min(rim, (head + original[out]) / 2 if heights_win else original[out])
            head = max(head, FLOOR_M)
        level[lake] = head
        if out >= 0:
            sill[out] = min(sill.get(out, np.inf), head)
    if not heights_win:
        z = _valleys(grid, z.reshape(height, width), land_flat.reshape(height, width),
                     river.reshape(height, width)).ravel()
    for lake, cells in members.items():
        out, head = exits[lake], level[lake]
        if out >= 0 and z[out] < head:
            # Another river enters the outlet below the lake: down to it.
            if levels is None:
                head = z[out]
            else:
                z[out] = head
        dammed = [other for other in rims[lake] if z[other] < head + RIM_MARGIN_M]
        for other in dammed:
            z[other] = head + RIM_MARGIN_M
        # Deeper away from the shore.
        depth = {}
        ring = deque(cell for cell in cells
                     if any(number[other] != lake for other in _neighbours(cell, width, height)))
        for cell in ring:
            depth[cell] = 1
        while ring:
            cell = ring.popleft()
            for other in _neighbours(cell, width, height):
                if number[other] == lake and other not in depth:
                    depth[other] = depth[cell] + 1
                    ring.append(other)
        # Deep enough in the middle to count as a lake, not a pond
        # (``lake_min_depth_m``), half that at the shore.
        deepest = max(depth.values(), default=1)
        for cell in cells:
            ring_in = depth.get(cell, 1)
            to_floor = max(lake_depth_m * (.5 + .5 * ring_in / deepest), LAKE_DEPTH_M * ring_in)
            z[cell] = min(original[cell], head - min(max(LAKE_MAX_DEPTH_M, lake_depth_m), to_floor))
        pit = min(cells, key=lambda cell: (z[cell], cell))
        report["lakes"].append({
            "key": int(min(cells)), "cells": len(cells), "level_m": round(float(head), 2),
            "lon": round(float(grid.lon2d_deg.ravel()[pit]), 4),
            "lat": round(float(grid.lat2d_deg.ravel()[pit]), 4),
            "outlet": None if out < 0 else {
                "lon": round(float(grid.lon2d_deg.ravel()[out]), 3),
                "lat": round(float(grid.lat2d_deg.ravel()[out]), 3)},
            "rim_cells_raised": len(dammed)})
    if levels is not None:
        # The passes may have worn a river's bed below the lake it feeds.
        surface = {lake: z[exits[lake]] if exits[lake] >= 0 else level[lake] for lake in members}
        for cell in network.order:
            below = int(down[cell])
            if below >= 0 and not number[cell]:
                base = surface[int(number[below])] if number[below] else z[below]
                z[cell] = max(z[cell], base + STEP_M / 10)
    if basins and guide and guide.get("basins"):
        z, report["basins"] = _basin_divides(grid, z.reshape(height, width),
                                             land_flat.reshape(height, width),
                                             (down != -2).reshape(height, width), guide)
        z = z.ravel()
    cut = np.maximum(original - z, 0.0)
    raised = np.maximum(z - original, 0.0)
    report.update(cells_changed=int(np.count_nonzero(z != original)),
                  max_cut_m=round(float(cut[number == 0].max()), 1),
                  mean_cut_on_lines_m=round(float(cut[river].mean()), 1) if river.any() else 0.0,
                  max_raised_m=round(float(raised.max()), 1))
    return z.reshape(z0.shape), report


def _valleys(grid, z: np.ndarray, land: np.ndarray, rivers: np.ndarray) -> np.ndarray:
    """``z`` with the land beside the author's rivers held under a valley
    side: the nearest river cell's level, plus VALLEY_FLOOR_M, plus
    VALLEY_SLOPE_M_PER_KM for every kilometre away from it. Only lowers.

    The surface it holds to falls toward the rivers everywhere, so it opens
    no new hollow: a cell it lowers has a lower neighbour nearer the river,
    and one it leaves keeps the lower neighbour it had."""
    import cv2
    rivers = np.asarray(rivers, bool) & land
    if not rivers.any():
        return z
    height, width = z.shape
    pad = width // 4
    padded = np.pad(~rivers, ((0, 0), (pad, pad)), mode="wrap").astype(np.uint8)
    distance, nearest = cv2.distanceTransformWithLabels(
        padded, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    sources = padded == 0
    levels = np.zeros(int(nearest.max()) + 1, float)
    levels[nearest[sources]] = np.pad(z, ((0, 0), (pad, pad)), mode="wrap")[sources]
    level = levels[nearest][:, pad:pad + width]
    distance = distance[:, pad:pad + width]
    km_per_cell = np.pi * float(grid.radius_km) / height
    side = level + VALLEY_FLOOR_M + VALLEY_SLOPE_M_PER_KM * km_per_cell * distance
    beside = land & ~rivers
    return np.where(beside, np.minimum(z, np.maximum(side, np.minimum(z, FLOOR_M))), z)


def _basin_divides(grid, z: np.ndarray, land: np.ndarray, network: np.ndarray,
                   guide: Mapping[str, Any]) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Each drawn basin holding an author river rises toward its outline,
    by up to BASIN_LIFT_M at the outline and nothing on the river."""
    import cv2
    height, width = z.shape
    ids = _basin_ids(guide, width, height)
    pad = width // 4
    out = z.copy()
    lifted = 0
    for basin in range(1, int(ids.max()) + 1):
        inside = (ids == basin) & land
        rivers = inside & network
        if not rivers.any():
            continue
        wrapped = lambda mask: np.pad(mask, ((0, 0), (pad, pad)), mode="wrap")  # noqa: E731
        to_river = cv2.distanceTransform((~wrapped(rivers)).astype(np.uint8), cv2.DIST_L2, 5)
        to_edge = cv2.distanceTransform(wrapped(inside).astype(np.uint8), cv2.DIST_L2, 5)
        to_river, to_edge = to_river[:, pad:pad + width], to_edge[:, pad:pad + width]
        share = to_river / np.maximum(to_river + to_edge, 1e-9)
        lift = np.where(inside & ~network, BASIN_LIFT_M * share, 0.0)
        out = out + lift
        lifted += int((lift > 0).sum())
    return out, {"basins": int(ids.max()), "cells_lifted": lifted, "lift_max_m": BASIN_LIFT_M}


def only_mine(hydrology, mine: np.ndarray, covered: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """"Only my rivers": no generated channel anywhere on the author's map,
    then the channels traced again. ``mine`` is the cells of the author's
    rivers; ``covered`` the ground their map covers (all of it, when it is
    the whole world): land the world added round a smaller map is not the
    author's, and keeps its own rivers. Water still runs where the rest used
    to be drawn; only the channels go. Returns what was removed."""
    land = np.asarray(hydrology.land, bool)
    mine = np.asarray(mine, bool).reshape(land.shape) & land
    reach = np.ones(land.shape, bool) if covered is None else np.asarray(covered, bool)
    before = np.asarray(hydrology.is_river, bool).copy()
    exclusion = np.asarray(getattr(hydrology, "channel_exclusion_mask",
                                   np.zeros(land.shape, bool)), bool).copy()
    hydrology.channel_exclusion_mask = exclusion | (reach & land & ~mine)
    hydrology.draw_courses = True  # left undrawn in the trace this one replaces
    hydrology.trace_rivers()
    after = np.asarray(hydrology.is_river, bool)
    return {"mode": "only-mine", "cells": int((reach & land).sum()),
            "generated_channel_cells_removed": int((before & ~after).sum())}


def lakes_kept(hydrology, network) -> Dict[str, Any]:
    """How much of each lake the grid holds has standing water in the solved
    world, and what became of every lake drawn."""
    lake = np.asarray(getattr(hydrology, "lake", np.zeros(network.lake.size, bool)), bool).ravel()
    number = network.lake
    cells = np.bincount(number, minlength=int(number.max()) + 1)[1:]
    wet = np.bincount(number, weights=lake, minlength=int(number.max()) + 1)[1:]
    status: Dict[str, int] = {}
    for row in network.lakes:
        status[row["status"]] = status.get(row["status"], 0) + 1
    return {"lakes": [{"cells": int(size), "wet_share": round(float(share / size), 3)}
                      for size, share in zip(cells, wet)],
            "wet_share": round(float(wet.sum() / cells.sum()), 3) if cells.sum() else None,
            "drawn": len(network.lakes), "status": status}


#: The section :func:`ground_section` adds to an imported world's report.
GROUND_HEADING = "## Your rivers and lakes on the ground"


def ground_section(world_dir: str) -> str:
    """What the build made of the author's rivers and lakes, for the world's
    import report: how many it holds, where one had to be cut or end short,
    and which lakes the grid could not hold ('' without any)."""
    import os
    from .manifest import read_json
    record = (read_json(os.path.join(world_dir, "terrain_import.json"), None) or {})
    ground = record.get("author_river_ground") if isinstance(record, Mapping) else None
    if not isinstance(ground, Mapping):
        return ""
    lines = [GROUND_HEADING, ""]
    drawn = record.get("drawn_rivers") or {}
    if drawn.get("count"):
        lines.append(f"- **Rivers.** {drawn.get('followed_count', 0):,} of {drawn['count']:,} run where you "
                     f"drew them; {float(drawn.get('followed_share') or 0):.0%} of their length is on the map.")
    if ground.get("max_cut_m"):
        lines.append(f"- **Cuts.** The ground under them was cut by {ground.get('mean_cut_on_lines_m', 0):,.0f} m "
                     f"on average, {ground['max_cut_m']:,.0f} m at the deepest cell, so their water runs downhill.")
    short = int(ground.get("ended_short") or 0)
    if short:
        lines.append(f"- **Rivers that climb.** {short:,} stretch{'' if short == 1 else 'es'} would have to be "
                     f"cut more than {CLIMB_M:,.0f} m below the ground around them to reach the sea. Your heights "
                     "were kept instead: each is drawn where you drew it, and its water ends at its lowest "
                     "point before the rise.")
    kept = ground.get("lakes_kept") or {}
    status = kept.get("status") or {}
    if kept.get("drawn"):
        held = status.get("held", 0) + status.get("shared", 0)
        text = f"- **Lakes.** {held:,} of {kept['drawn']:,} have a place on this map"
        dry = sum(1 for row in kept.get("lakes") or [] if not row.get("wet_share"))
        text += f"; {dry:,} of them hold no water" if dry else ""
        for key, why in (("small", "smaller than half a cell"),
                         ("shore", "nowhere but on the shore, where a cell cannot hold a lake above the sea")):
            if status.get(key):
                text += f"; {status[key]:,} left out, {why}"
        lines.append(text + "." + (" A finer detail keeps more of them." if len(status) > 1 else ""))
    return "\n".join(lines + [""]) if len(lines) > 2 else ""
