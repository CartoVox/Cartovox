"""Read a coloured map's meaning, not only its coastline.

The import workshop learns where the sea is from the colours that touch the
edge of the picture. That gives a coastline and nothing else, so a painted
forest is simulated as whatever the climate model decides -- often a desert.

This module reads the rest of the palette. The picture is quantised into a
few dozen colour clusters; each cluster is given a *class* -- water, ice,
mountains, forest, grassland, desert, wetland, tundra, or unknown -- from its
hue, saturation and lightness, and from where it sits on the map. The rules
are deliberately broad, because every cartographer's green is different, and
the verdicts are reported per cluster with a confidence so the author can
correct any of them in the workshop. An author's legend outranks every rule.

What comes out is honest raster intent: a class per cell, and from it the
moisture and temperature leanings and the relief hints generation can honour
within bounds. Nothing here claims to recover a climate; it records what the
author drew, so the world built on the map keeps the map's meaning.
"""
from __future__ import annotations

import base64
import io
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

SCHEMA_VERSION = 1

#: Land classes a map can carry, and what each one leans toward. Moisture and
#: temperature are 0..1 leanings, not measurements: 0.5 is "no opinion".
#: `relief` is a hint for the prepared heightfield.
CLASSES: Dict[str, Dict[str, Any]] = {
    "water": {"label": "Water", "colour": (36, 94, 168), "water": True,
              "moisture": None, "temperature": None, "relief": None},
    "ice": {"label": "Ice and snow", "colour": (236, 244, 250), "water": False,
            "moisture": 0.35, "temperature": 0.05, "relief": "high"},
    "mountains": {"label": "Mountains", "colour": (120, 96, 78), "water": False,
                  "moisture": 0.5, "temperature": 0.3, "relief": "ridge"},
    "forest": {"label": "Forest", "colour": (40, 110, 58), "water": False,
               "moisture": 0.82, "temperature": 0.55, "relief": None},
    "grassland": {"label": "Grassland and farmland", "colour": (150, 186, 88),
                  "water": False, "moisture": 0.55, "temperature": 0.55,
                  "relief": None},
    "desert": {"label": "Desert and steppe", "colour": (222, 186, 110),
               "water": False, "moisture": 0.1, "temperature": 0.72,
               "relief": None},
    "wetland": {"label": "Wetland: bog, marsh or swamp", "colour": (72, 150, 140),
                "water": False, "moisture": 0.95, "temperature": 0.6,
                "relief": "low"},
    "tundra": {"label": "Tundra and cold steppe", "colour": (172, 186, 176),
               "water": False, "moisture": 0.35, "temperature": 0.18,
               "relief": None},
    "unknown": {"label": "Plain land (no class)", "colour": (0, 0, 0),
                "water": False, "moisture": None, "temperature": None,
                "relief": None},
}
CLASS_IDS: Tuple[str, ...] = tuple(CLASSES)
QUANTISE_COLOURS = 24


def class_spec(class_id: Any) -> Dict[str, Any]:
    """What one class id in a class raster leans toward.

    A raster's vocabulary is these classes, or -- for a Köppen climate map
    guide -- these plus one id per zone ("koppen:Cfb", world/koppen_guide.py),
    whose leanings are that zone's own and whose cover is one of these.
    """
    name = str(class_id)
    if name in CLASSES:
        return CLASSES[name]
    if name.startswith("koppen:"):
        from .koppen_guide import zone_spec
        spec = zone_spec(name[len("koppen:"):])
        if spec is not None:
            return spec
    return CLASSES["unknown"]


def cover_class(class_id: Any) -> str:
    """The cover class an id stands for: itself, or a Köppen zone's cover."""
    name = str(class_id)
    if name in CLASSES:
        return name
    return str(class_spec(name).get("cover") or "unknown")


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

def _hsl(rgb: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Hue in degrees, saturation and lightness in 0..1, for N x 3 in 0..1."""
    rgb = np.asarray(rgb, dtype=float)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    high = rgb.max(axis=-1)
    low = rgb.min(axis=-1)
    light = (high + low) / 2.0
    chroma = high - low
    sat = np.where(chroma <= 1e-9, 0.0,
                   chroma / np.maximum(1e-9, 1.0 - np.abs(2.0 * light - 1.0)))
    hue = np.zeros_like(light)
    safe = chroma > 1e-9
    red_max = safe & (high == r)
    green_max = safe & (high == g) & ~red_max
    blue_max = safe & ~red_max & ~green_max
    hue[red_max] = ((g - b)[red_max] / chroma[red_max]) % 6.0
    hue[green_max] = ((b - r)[green_max] / chroma[green_max]) + 2.0
    hue[blue_max] = ((r - g)[blue_max] / chroma[blue_max]) + 4.0
    return (hue * 60.0) % 360.0, np.clip(sat, 0.0, 1.0), light


def quantise(rgb: np.ndarray, colours: int = QUANTISE_COLOURS,
             mask: Optional[np.ndarray] = None
             ) -> Tuple[np.ndarray, np.ndarray]:
    """Cluster labels per pixel and cluster centres in 0..1.

    With a mask, only the pixels inside it are clustered and the rest are
    labelled -1. The sea of a painted map is a dozen shades of textured blue
    that would otherwise take most of the palette, leaving the land a handful
    of clusters too coarse to tell a canopy from a range.
    """
    pixels = np.clip(np.asarray(rgb, dtype=float) * 255.0, 0, 255).astype(np.uint8)
    if mask is None:
        image = Image.fromarray(pixels, mode="RGB").quantize(
            colors=colours, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        labels = np.asarray(image, dtype=np.int16)
        count = int(labels.max()) + 1
        palette = np.asarray(image.getpalette(), dtype=float).reshape(-1, 3)
        return labels, palette[:count] / 255.0
    mask = np.asarray(mask, dtype=bool)
    chosen = pixels[mask]
    labels = np.full(mask.shape, -1, dtype=np.int16)
    if chosen.shape[0] == 0:
        return labels, np.zeros((0, 3), dtype=float)
    # The chosen pixels are laid out as a strip image; the padding repeats a
    # real pixel so it cannot seed a phantom cluster.
    width = 1024
    rows = (chosen.shape[0] + width - 1) // width
    strip = np.empty((rows * width, 3), dtype=np.uint8)
    strip[:chosen.shape[0]] = chosen
    strip[chosen.shape[0]:] = chosen[-1]
    image = Image.fromarray(strip.reshape(rows, width, 3), mode="RGB").quantize(
        colors=colours, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    strip_labels = np.asarray(image, dtype=np.int16).ravel()[:chosen.shape[0]]
    labels[mask] = strip_labels
    count = int(strip_labels.max()) + 1
    palette = np.asarray(image.getpalette(), dtype=float).reshape(-1, 3)
    return labels, palette[:count] / 255.0


def cluster_texture(rgb: np.ndarray, labels: np.ndarray, land: np.ndarray,
                    count: int) -> np.ndarray:
    """How much each cluster's pixels vary from their neighbours, relative
    to the land's median cluster: 1 is ordinary, well above 1 is hatching or
    stamped symbols. Colour says what a patch is painted as; texture says
    whether it is drawn relief.

    Only a region's deep interior is measured -- pixels a few steps away
    from any boundary between majority labels -- so a thin flat band is not
    mistaken for hatching by its own edges, while the hatch lines inside a
    drawn range still count against the fill between them. A flat map has
    no interior texture and every cluster reads as 1, so the rules fall
    back to colour alone.
    """
    colour = np.asarray(rgb, dtype=float)
    labels = np.asarray(labels)
    land = np.asarray(land, dtype=bool)
    luminance = colour[..., 0] * 0.299 + colour[..., 1] * 0.587 + colour[..., 2] * 0.114
    detail = np.abs(luminance - _box_blur(luminance, 2))
    majority = coherent_classes(labels, land, radius=2)
    boundary = np.zeros(labels.shape, dtype=bool)
    boundary[1:, :] |= majority[1:, :] != majority[:-1, :]
    boundary[:, 1:] |= majority[:, 1:] != majority[:, :-1]
    interior = land & (labels >= 0) & (_box_blur(boundary.astype(float), 3) <= 1e-9)
    inside = labels[interior].ravel()
    totals = np.bincount(inside, minlength=count).astype(float)
    summed = np.bincount(inside, weights=detail[interior].ravel(), minlength=count)
    per_cluster = np.where(totals > 0, summed / np.maximum(totals, 1.0), np.nan)
    measured = ~np.isnan(per_cluster)
    reference = float(np.median(per_cluster[measured])) if measured.any() else 0.0
    if reference < 1e-4:
        return np.ones(count, dtype=float)
    return np.where(measured, per_cluster / reference, 1.0)


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

#: A cluster whose pixels vary this many times more than the land's median
#: cluster is drawn relief (hatching, stamped peaks), whatever its colour.
DRAWN_RELIEF_TEXTURE = 1.5


def guess_class(centre: Sequence[float], *, land_share: float = 1.0,
                map_light: float = 0.5, texture: float = 1.0,
                sea_colour: Optional[Sequence[float]] = None
                ) -> Tuple[str, float, str]:
    """One cluster's class, confidence, and the reason in plain words.

    `land_share` is how much of the cluster lies inside the detected land;
    `map_light` is the median lightness of the map's land, so a pale
    sepia sheet does not read every tan as desert; `texture` is the
    cluster's grain relative to the land's median (see `cluster_texture`).
    The rules cover both the natural-map convention (green low, tan dry,
    brown high, white cold) and the illustrated one, where forests are
    stamped olive or pink canopies and ranges are hatched tan and white.
    """
    centre = np.asarray(centre, dtype=float)
    hue, sat, light = (float(v) for v in _hsl(centre))
    red, green, blue = (float(v) for v in centre)
    # Chroma (the spread between channels) says "how coloured" better than
    # HSL saturation, which inflates for near-white and near-black tints.
    chroma = float(centre.max() - centre.min())
    hatched = texture >= DRAWN_RELIEF_TEXTURE
    if land_share < 0.4:
        return "water", 0.9 if land_share < 0.15 else 0.65, \
            "lies in the detected sea"
    # The sea's own colour inside the land: a lake or inland sea.
    if sea_colour is not None and float(np.linalg.norm(
            centre - np.asarray(sea_colour, dtype=float))) < 0.12:
        return "water", 0.75, "the sea's own colour, inside the land: a lake"
    # Blue inside the land: a lake, an inland sea, or a drawn river.
    if 195 <= hue < 250 and sat >= 0.12 and chroma >= 0.08 and light < 0.72:
        return "water", 0.7, "blue inside the land: a lake or river"
    # Ice: near-white, almost no colour; hatched, it is a drawn peak.
    if light > 0.86 and chroma < 0.12:
        if hatched:
            return "mountains", 0.6, "near-white with strong hatching: drawn peaks"
        return "ice", 0.8, "near-white with almost no colour"
    # Pale cream: bare parchment, or drawn peaks when hatched.
    if light >= 0.85 and chroma < 0.2:
        if hatched:
            return "mountains", 0.6, "pale cream with strong hatching: drawn peaks"
        return "unknown", 0.3, "pale cream: bare parchment"
    # Wetland: teal and blue-green, mid lightness.
    if 150 <= hue < 200 and sat >= 0.15 and 0.28 <= light <= 0.68:
        return "wetland", 0.6, "teal, between green and blue"
    # Forest: green, darker than the map's land.
    if 70 <= hue < 170 and (light < 0.48 or (sat > 0.3 and light < map_light - 0.05)):
        return "forest", 0.8 if light < 0.42 else 0.65, "dark green"
    # Grassland: lighter green and yellow-green.
    if 62 <= hue < 170 and sat >= 0.12:
        return "grassland", 0.7, "light green or yellow-green"
    if 50 <= hue < 62 and sat >= 0.12 and red - green <= 0.03 and light >= 0.45:
        return "grassland", 0.6, "yellow-green, no red in it"
    # Pink and magenta: blossom, the flowering woodland of illustrated maps.
    if (hue >= 290 or hue < 25) and sat >= 0.2 and chroma >= 0.12 \
            and 0.45 <= light <= 0.9 and blue >= 0.95 * green:
        return "forest", 0.55, "pink: flowering woodland, as illustrated maps draw it"
    # Warm brown, darker than tan: the highland of a physical map and the
    # fill of a drawn range alike.
    if 15 <= hue < 35 and light < 0.55 and sat >= 0.25:
        return "mountains", 0.55, "warm brown: highland"
    # Desert and steppe: tan, yellow, orange with real colour; hatched, it is
    # a drawn range in the warm brown physical maps and illustrations use.
    if 22 <= hue < 62 and sat >= 0.22 and light >= 0.45:
        if hatched:
            return "mountains", 0.6, "tan with strong hatching: drawn relief"
        return "desert", 0.75 if sat >= 0.35 else 0.6, "tan, yellow or orange"
    # Dark olive and khaki: the canopy colour illustrated maps stamp forests in.
    if 30 <= hue < 80 and light < 0.5 and green - blue >= 0.08 and red - green <= 0.1:
        return "forest", 0.6, "dark olive: a stamped canopy"
    # Pale and grey: tundra when faintly tinted, bare rock or drawn peaks when not.
    if light >= 0.6 and chroma < 0.14:
        if chroma < 0.05 or hatched:
            return "mountains", 0.5, "pale grey: bare rock or drawn peaks"
        return "tundra", 0.5, "pale and grey"
    # Mountains: dark or grey-brown, little colour.
    if (light < 0.5 and chroma < 0.2) or (10 <= hue < 45 and light < 0.42):
        return "mountains", 0.6, "dark brown or grey"
    return "unknown", 0.3, "no natural-map convention matches this colour"


#: `guess_class` in plain words, one line per class, for the review to show
#: before a biome map is uploaded. Keep in step with the rules above.
CLASS_RULES: Dict[str, str] = {
    "forest": ("Green darker than the rest of your land (hue 70–170°), dark olive "
               "or khaki canopy stamps, and pink or magenta blossom."),
    "grassland": "Lighter green and yellow-green with some colour (hue 62–170°).",
    "desert": ("Tan, yellow and orange with real colour, lighter than half "
               "(hue 22–62°); hatched, the same tan is drawn mountains."),
    "mountains": ("Warm brown darker than tan, dark grey-brown, bare grey with no "
                  "tint, and any colour drawn with strong hatching."),
    "wetland": "Teal and blue-green at mid lightness (hue 150–200°).",
    "tundra": "Pale grey with a faint tint, lighter than 60%.",
    "ice": "Near-white with almost no colour, lighter than 86%.",
    "water": ("Blue inside your land (hue 195–250°), or the sea's own colour: "
              "a lake or a river. Outside your coastline everything is water."),
    "unknown": ("Pale cream or parchment, and any colour no rule matches: plain "
                "land, left to the simulation."),
}
#: How a biome map is read, step by step, in the review's words.
READING_STEPS = (
    "Only the land inside your main map's coastline is read; outside it is water.",
    f"Your land's colours are grouped into {QUANTISE_COLOURS} colours (median cut), "
    "so a painted texture counts as one colour.",
    "Each group is given the class its hue, saturation and lightness match, judged "
    "against how light the rest of your land is.",
    "Where one colour could be two things (the dark ink of hatching and of tree "
    "stamps), the colours around it decide.",
    "Classes are then smoothed by majority at the size of a stamp, so a forest of "
    "drawn trees reads as one forest.",
)


#: How near (0..1 RGB distance) a legend row's colour must lie to a
#: cluster's centre to name it. A row carries the colour of the swatch the
#: author named; once the coastline moves the land's palette is cut again
#: and its clusters renumber, so the colour, not the number, says which
#: cluster the author meant. Near enough to follow a centre that shifted
#: when the palette was recut; nearer than two distinct colours of a map.
LEGEND_MATCH_TOLERANCE = 0.08
#: How near a pixel must lie to a named colour no cluster carries to be it.
LEGEND_PIXEL_TOLERANCE = 0.07
#: A row whose own cluster still has its colour keeps that cluster.
LEGEND_SAME_COLOUR = 0.01


def legend_colour(value: Any) -> Optional[np.ndarray]:
    """A legend row's colour, 0..1 RGB, from "#rrggbb" or [r, g, b] 0..255."""
    if isinstance(value, str):
        text = value.strip().lstrip("#")
        if len(text) == 6:
            try:
                return np.array([int(text[i:i + 2], 16) for i in (0, 2, 4)],
                                dtype=float) / 255.0
            except ValueError:
                return None
        return None
    if isinstance(value, (list, tuple)) and len(value) == 3:
        try:
            colour = np.array([float(v) for v in value], dtype=float)
        except (TypeError, ValueError):
            return None
        if np.all(np.isfinite(colour)) and np.all((colour >= 0) & (colour <= 255)):
            return colour / 255.0
    return None


def legend_rows(legend: Optional[Iterable[Mapping[str, Any]]]
                ) -> List[Dict[str, Any]]:
    """The author's legend as rows: cluster number (or None), class, colour
    (0..1 RGB, or None for a row saved before rows carried one) and whether
    the row names the detected sea's own cluster."""
    rows: List[Dict[str, Any]] = []
    for row in legend or ():
        if not isinstance(row, Mapping):
            continue
        class_id = str(row.get("class") or "")
        if class_id not in CLASSES:
            continue
        try:
            cluster: Optional[int] = int(row.get("cluster"))
        except (TypeError, ValueError):
            cluster = None
        colour = legend_colour(row.get("hex", row.get("colour")))
        sea = row.get("sea") is True
        if cluster is not None and cluster < 0:
            cluster = None
        if cluster is None and colour is None and not sea:
            continue
        rows.append({"cluster": cluster, "class": class_id, "colour": colour, "sea": sea})
    return rows


def match_legend(legend: Optional[Iterable[Mapping[str, Any]]],
                 centres: np.ndarray, sea_index: Optional[int] = None,
                 unmatched: Optional[List[Dict[str, Any]]] = None
                 ) -> Dict[int, str]:
    """{cluster: class} for the author's legend against this palette.

    A row that names the sea names the sea's cluster. A row with a colour
    names its own cluster while that cluster still has the colour, else
    the land cluster nearest the colour within LEGEND_MATCH_TOLERANCE, else
    nothing. A row with only a number (a recipe saved before rows carried
    colours) names that cluster, as it always did. Later rows win.

    Rows with a colour that name no cluster are added to ``unmatched``."""
    centres = np.asarray(centres, dtype=float).reshape(-1, 3)
    count = centres.shape[0]
    land_count = count if sea_index is None else min(count, int(sea_index))
    out: Dict[int, str] = {}
    for row in legend_rows(legend):
        target: Optional[int] = None
        if row["sea"]:
            target = sea_index if sea_index is not None and sea_index < count else None
        elif row["colour"] is not None:
            own = row["cluster"]
            if own is not None and own < land_count and float(np.linalg.norm(
                    centres[own] - row["colour"])) <= LEGEND_SAME_COLOUR:
                target = own
            elif land_count:
                distance = np.linalg.norm(centres[:land_count] - row["colour"], axis=1)
                nearest = int(np.argmin(distance))
                if float(distance[nearest]) <= LEGEND_MATCH_TOLERANCE:
                    target = nearest
        elif row["cluster"] is not None:
            target = row["cluster"]
        if target is not None:
            out[int(target)] = row["class"]
        elif unmatched is not None and row["colour"] is not None and not row["sea"]:
            unmatched.append(row)
    return out


def _box_blur(field: np.ndarray, radius: int) -> np.ndarray:
    """Separable box mean with edge padding; small and dependency-free."""
    radius = max(0, int(radius))
    if radius < 1:
        return np.asarray(field, dtype=float)
    out = np.asarray(field, dtype=float)
    window = 2 * radius + 1
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (radius, radius)
        padded = np.pad(out, pad, mode="edge")
        summed = np.cumsum(padded, axis=axis)
        summed = np.concatenate([np.zeros_like(np.take(summed, [0], axis=axis)), summed], axis=axis)
        upper = np.take(summed, np.arange(window, window + out.shape[axis]), axis=axis)
        lower = np.take(summed, np.arange(0, out.shape[axis]), axis=axis)
        out = (upper - lower) / window
    return out


def coherent_classes(class_index: np.ndarray, land: np.ndarray,
                     radius: Optional[int] = None) -> np.ndarray:
    """The majority class around each land cell, at the scale of a stamp.

    An illustrated forest is hundreds of tree symbols with the ground
    showing between them; read pixel by pixel it is salt and pepper, and
    once each grain drives relief the ground between two trees is a pit.
    Voting over a window a little larger than one symbol turns the stamps
    back into the region the author painted. The sea is never voted over.
    """
    raster = np.asarray(class_index, dtype=np.int16)
    land = np.asarray(land, dtype=bool)
    height, width = raster.shape
    radius = int(radius) if radius is not None else max(1, min(height, width) // 80)
    if radius < 1:
        return raster.astype(np.int8)
    present = [int(v) for v in np.unique(raster[land])] if land.any() else []
    if len(present) < 2:
        return raster.astype(np.int8)
    best = np.full(raster.shape, -1.0)
    winner = raster.copy()
    for class_id in present:
        votes = _box_blur(((raster == class_id) & land).astype(float), radius)
        better = votes > best
        winner = np.where(better, class_id, winner)
        best = np.where(better, votes, best)
    out = np.where(land, winner, raster)
    return out.astype(np.int8)


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------

def read_classes(rgb: np.ndarray, land: np.ndarray, *,
                 legend: Optional[Iterable[Mapping[str, Any]]] = None,
                 colours: int = QUANTISE_COLOURS,
                 coherence: bool = True) -> Dict[str, Any]:
    """Classify a colour map's palette and return the class raster.

    Returns a dict with:
      * ``clusters``: one row per palette cluster, sorted by share, each with
        its colour, share of the map, the guessed class and confidence, the
        reason, and whether the author's legend set it;
      * ``classes``: share of the map per class;
      * ``labels``: int16 raster of cluster indices;
      * ``class_index``: int8 raster of class indices into CLASS_IDS;
      * ``readable``: whether the map carries at least two land classes.
    """
    rgb = np.asarray(rgb, dtype=float)
    land = np.asarray(land, dtype=bool)
    # The land gets the whole palette; the detected sea is one cluster.
    labels, centres = quantise(rgb, colours, mask=land)
    sea_index = centres.shape[0]
    sea_colour = (rgb[~land].mean(axis=0) if (~land).any()
                  else np.array([0.14, 0.37, 0.66]))
    labels = np.where(land, labels, sea_index).astype(np.int16)
    centres = np.vstack([centres, sea_colour[None, :]]) if centres.size else sea_colour[None, :]
    count = centres.shape[0]
    texture = cluster_texture(rgb, labels, land, count)
    totals = np.bincount(labels.ravel(), minlength=count).astype(float)
    on_land = np.bincount(labels[land].ravel(), minlength=count).astype(float)
    share = totals / max(float(totals.sum()), 1.0)
    land_share = np.where(totals > 0, on_land / np.maximum(totals, 1.0), 0.0)
    if land.any():
        _hue, _sat, light = _hsl(rgb[land])
        map_light = float(np.median(light))
    else:
        map_light = 0.5
    loose: List[Dict[str, Any]] = []
    overrides = match_legend(legend, centres, sea_index, loose)

    clusters: List[Dict[str, Any]] = []
    cluster_class = np.full(count, CLASS_IDS.index("unknown"), dtype=np.int8)
    for index in range(count):
        if totals[index] <= 0:
            continue
        guessed, confidence, reason = guess_class(
            centres[index], land_share=float(land_share[index]),
            map_light=map_light, texture=float(texture[index]),
            sea_colour=sea_colour if (~land).any() else None)
        chosen = overrides.get(index, guessed)
        cluster_class[index] = CLASS_IDS.index(chosen)
        colour = [int(round(v * 255.0)) for v in centres[index]]
        clusters.append({
            "cluster": index,
            "colour": colour,
            "hex": "#%02x%02x%02x" % tuple(colour),
            "share": round(float(share[index]), 5),
            "land_share": round(float(land_share[index]), 3),
            "class": chosen,
            "guessed": guessed,
            "confidence": round(float(1.0 if index in overrides else confidence), 2),
            "reason": ("set by you" if index in overrides else reason),
            "from_legend": index in overrides,
            "texture": round(float(texture[index]), 2),
            **({"sea": True} if index == sea_index else {}),
        })
    # Second pass, by neighbourhood. On a drawn map one colour serves two
    # things: the dark ink of a range's hatching also draws the trunks and
    # shade of stamped trees, and the peach between hatch lines is also the
    # blossom of a flowering wood. Colour cannot tell them apart; company
    # can. Confident pixels anchor each side -- canopy (forest, grassland,
    # marsh) and range (warm brown, hatched peaks, ice) -- and each
    # ambiguous cluster is measured against them at the scale of a stamp.
    # A cluster with members on both sides is split pixel by pixel; one
    # that lies almost wholly among ranges is their fill; the rest keep
    # their colour's class. The author's legend wins over all of it.
    mountain_id = CLASS_IDS.index("mountains")
    forest_id = CLASS_IDS.index("forest")
    pixel_class = cluster_class[labels]
    by_cluster = {row["cluster"]: row for row in clusters}
    ambiguous_rows = [row for row in clusters if not row["from_legend"] and (
        row["reason"] == "dark brown or grey" or row["class"] in ("unknown", "desert", "tundra"))]
    ambiguous = np.isin(labels, [row["cluster"] for row in ambiguous_rows]) & land
    canopy_ids = [CLASS_IDS.index(name) for name in ("forest", "grassland", "wetland")]
    range_ids = [mountain_id, CLASS_IDS.index("ice")]
    canopy_anchor = land & ~ambiguous & np.isin(pixel_class, canopy_ids)
    range_anchor = land & ~ambiguous & np.isin(pixel_class, range_ids)
    split = np.zeros(labels.shape, dtype=np.int8)      # 0 keep, 1 forest, 2 mountains
    if ambiguous.any() and (canopy_anchor.any() or range_anchor.any()):
        reach = max(3, min(labels.shape) // 60)
        canopy_votes = _box_blur(canopy_anchor.astype(float), reach)
        range_votes = _box_blur(range_anchor.astype(float), reach)
        canopy_side = ambiguous & (canopy_votes > range_votes) & (canopy_votes > 0.02)
        range_side = ambiguous & (range_votes > canopy_votes) & (range_votes > 0.02)
        for row in ambiguous_rows:
            member = labels == row["cluster"]
            total = max(int(member.sum()), 1)
            canopy_share = float((member & canopy_side).sum() / total)
            range_share = float((member & range_side).sum() / total)
            if canopy_share >= 0.2 and range_share >= 0.2:
                split[member & canopy_side] = 1
                split[member & range_side] = 2
                row.update({"reason": row["reason"] + "; split by company: forest among canopies, range among hatching",
                            "canopy_share": round(canopy_share, 2), "range_share": round(range_share, 2)})
            elif range_share >= 0.6:
                cluster_class[row["cluster"]] = mountain_id
                row.update({"class": "mountains", "guessed": "mountains", "confidence": 0.6,
                            "reason": "lies among the hatching of a drawn range",
                            "range_share": round(range_share, 2)})
            elif canopy_share >= 0.6 and row["class"] == "unknown":
                cluster_class[row["cluster"]] = forest_id
                row.update({"class": "forest", "guessed": "forest", "confidence": 0.5,
                            "reason": "lies among stamped canopies",
                            "canopy_share": round(canopy_share, 2)})
    clusters.sort(key=lambda row: -row["share"])

    class_index = cluster_class[labels]
    class_index = np.where(split == 1, forest_id, class_index)
    class_index = np.where(split == 2, mountain_id, class_index)
    if loose and land.any():
        # A colour the author named that no cluster carries any more -- a
        # few lake pixels the palette merged into a neighbour once the
        # coastline moved -- still names its own pixels.
        pixels = rgb[land]
        own = np.linalg.norm(pixels - centres[labels[land]], axis=1)
        named = class_index[land].copy()
        for row in loose:
            gap = np.linalg.norm(pixels - row["colour"], axis=1)
            near = (gap <= LEGEND_PIXEL_TOLERANCE) & (gap < own)
            named[near] = CLASS_IDS.index(row["class"])
            own = np.where(near, gap, own)
        class_index = class_index.copy()
        class_index[land] = named
    # A cluster the author or the rules call water, sitting inside detected
    # land, is a lake or inland sea; leave it to the class raster. A land
    # class sitting in the sea (a legend swatch, a compass rose) is noise:
    # the detected coastline wins there.
    water_id = CLASS_IDS.index("water")
    class_index = np.where(~land, water_id, class_index).astype(np.int8)
    # Kept before the vote. Coherence exists to turn a field of tree stamps
    # back into a forest, and it is right to: it votes over a window wider
    # than any symbol. A drawn river is three pixels across and loses every
    # one of those votes, so the reading that decides regions is exactly the
    # reading that cannot see a river. `map_rivers` reads this one instead.
    fine_index = class_index.copy()
    if coherence:
        class_index = coherent_classes(class_index, land)

    counts = np.bincount(class_index.ravel(), minlength=len(CLASS_IDS)).astype(float)
    total = max(float(counts.sum()), 1.0)
    classes = {CLASS_IDS[i]: round(float(counts[i] / total), 5)
               for i in range(len(CLASS_IDS)) if counts[i] > 0}
    land_classes = [cid for cid, value in classes.items()
                    if cid not in ("water", "unknown") and value >= 0.005]
    return {
        "schema_version": SCHEMA_VERSION,
        "clusters": clusters,
        "classes": classes,
        "land_classes": land_classes,
        "readable": len(land_classes) >= 2,
        "legend": [{"cluster": c, "class": k,
                    "hex": "#%02x%02x%02x" % tuple(int(round(v * 255.0)) for v in centres[c])}
                   for c, k in sorted(overrides.items()) if c < count],
        "labels": labels,
        "class_index": class_index,
        "class_index_fine": fine_index,
        "map_lightness": round(map_light, 3),
    }


def overlay_png_data_url(class_index: np.ndarray, *, alpha: int = 170) -> str:
    """A translucent class overlay for the workshop preview."""
    class_index = np.asarray(class_index, dtype=np.int16)
    height, width = class_index.shape
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    for i, cid in enumerate(CLASS_IDS):
        spec = CLASSES[cid]
        mask = class_index == i
        if not mask.any():
            continue
        if cid in ("unknown", "water"):
            continue
        rgba[mask, :3] = np.array(spec["colour"], dtype=np.uint8)
        rgba[mask, 3] = alpha
    buffer = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def intent_fields(class_index: np.ndarray, land: np.ndarray
                  ) -> Dict[str, np.ndarray]:
    """Raster leanings from the class raster.

    ``moisture`` and ``temperature`` are 0..1 with NaN where the map has no
    opinion; ``ridge`` marks painted mountains; ``ice`` marks painted ice.
    Generation blends these within bounds; they are never a climate.
    """
    class_index = np.asarray(class_index, dtype=np.int16)
    land = np.asarray(land, dtype=bool)
    moisture = np.full(class_index.shape, np.nan, dtype=np.float32)
    temperature = np.full(class_index.shape, np.nan, dtype=np.float32)
    ridge = np.zeros(class_index.shape, dtype=bool)
    ice = np.zeros(class_index.shape, dtype=bool)
    for i, cid in enumerate(CLASSES):
        spec = CLASSES[cid]
        mask = (class_index == i) & land
        if not mask.any():
            continue
        if spec["moisture"] is not None:
            moisture[mask] = spec["moisture"]
        if spec["temperature"] is not None:
            temperature[mask] = spec["temperature"]
        if spec["relief"] == "ridge":
            ridge[mask] = True
        if spec["relief"] == "high":
            ice[mask] = True
    return {"moisture": moisture, "temperature": temperature,
            "ridge": ridge, "ice": ice}


def describe(reading: Mapping[str, Any]) -> str:
    """One sentence for the workshop and the dossier."""
    classes = reading.get("classes") or {}
    land = [(cid, share) for cid, share in classes.items()
            if cid not in ("water", "unknown")]
    if not land:
        return ("No natural-map classes were read from this picture; only its "
                "coastline is carried.")
    land.sort(key=lambda row: -row[1])
    parts = [f"{CLASSES[cid]['label'].lower()} {share * 100:.0f}%"
             for cid, share in land[:5]]
    return "Read from the colours: " + ", ".join(parts) + "."


def json_safe(reading: Mapping[str, Any]) -> Dict[str, Any]:
    """The reportable part: rows and shares, never the rasters."""
    return {key: value for key, value in reading.items()
            if key not in ("labels", "class_index", "class_index_fine")}
