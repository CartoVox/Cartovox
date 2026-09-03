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
    "wetland": {"label": "Wetland and marsh", "colour": (72, 150, 140),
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


def quantise(rgb: np.ndarray, colours: int = QUANTISE_COLOURS
             ) -> Tuple[np.ndarray, np.ndarray]:
    """Cluster labels per pixel and cluster centres in 0..1."""
    image = Image.fromarray(
        np.clip(np.asarray(rgb, dtype=float) * 255.0, 0, 255).astype(np.uint8),
        mode="RGB").quantize(colors=colours, method=Image.Quantize.MEDIANCUT,
                             dither=Image.Dither.NONE)
    labels = np.asarray(image, dtype=np.int16)
    count = int(labels.max()) + 1
    palette = np.asarray(image.getpalette(), dtype=float).reshape(-1, 3)
    return labels, palette[:count] / 255.0


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

def guess_class(centre: Sequence[float], *, land_share: float = 1.0,
                map_light: float = 0.5) -> Tuple[str, float, str]:
    """One cluster's class, confidence, and the reason in plain words.

    `land_share` is how much of the cluster lies inside the detected land;
    `map_light` is the median lightness of the map's land, so a pale
    sepia sheet does not read every tan as desert.
    """
    centre = np.asarray(centre, dtype=float)
    hue, sat, light = (float(v) for v in _hsl(centre))
    # Chroma (the spread between channels) says "how coloured" better than
    # HSL saturation, which inflates for near-white and near-black tints.
    chroma = float(centre.max() - centre.min())
    if land_share < 0.4:
        return "water", 0.9 if land_share < 0.15 else 0.65, \
            "lies in the detected sea"
    # Ice: near-white, almost no colour.
    if light > 0.86 and chroma < 0.12:
        return "ice", 0.8, "near-white with almost no colour"
    # Wetland: teal and blue-green, mid lightness.
    if 150 <= hue < 200 and sat >= 0.15 and 0.28 <= light <= 0.68:
        return "wetland", 0.6, "teal, between green and blue"
    # Forest: green, darker than the map's land.
    if 70 <= hue < 170 and (light < 0.48 or (sat > 0.3 and light < map_light - 0.05)):
        return "forest", 0.8 if light < 0.42 else 0.65, "dark green"
    # Grassland: lighter green and yellow-green.
    if 62 <= hue < 170 and sat >= 0.12:
        return "grassland", 0.7, "light green or yellow-green"
    # Desert and steppe: tan, yellow, orange with real colour.
    if 22 <= hue < 62 and sat >= 0.22 and light >= 0.45:
        return "desert", 0.75 if sat >= 0.35 else 0.6, "tan, yellow or orange"
    # Tundra: pale, greyish, faintly green or blue.
    if light >= 0.6 and chroma < 0.14:
        return "tundra", 0.5, "pale and grey"
    # Mountains: dark or grey-brown, little colour.
    if (light < 0.5 and chroma < 0.2) or (10 <= hue < 45 and light < 0.42):
        return "mountains", 0.6, "dark brown or grey"
    return "unknown", 0.3, "no natural-map convention matches this colour"


def _normalise_legend(legend: Optional[Iterable[Mapping[str, Any]]]
                      ) -> Dict[int, str]:
    out: Dict[int, str] = {}
    for row in legend or ():
        if not isinstance(row, Mapping):
            continue
        try:
            cluster = int(row.get("cluster"))
        except (TypeError, ValueError):
            continue
        class_id = str(row.get("class") or "")
        if class_id in CLASSES and cluster >= 0:
            out[cluster] = class_id
    return out


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------

def read_classes(rgb: np.ndarray, land: np.ndarray, *,
                 legend: Optional[Iterable[Mapping[str, Any]]] = None,
                 colours: int = QUANTISE_COLOURS) -> Dict[str, Any]:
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
    labels, centres = quantise(rgb, colours)
    count = centres.shape[0]
    totals = np.bincount(labels.ravel(), minlength=count).astype(float)
    on_land = np.bincount(labels[land].ravel(), minlength=count).astype(float)
    share = totals / max(float(totals.sum()), 1.0)
    land_share = np.where(totals > 0, on_land / np.maximum(totals, 1.0), 0.0)
    if land.any():
        _hue, _sat, light = _hsl(rgb[land])
        map_light = float(np.median(light))
    else:
        map_light = 0.5
    overrides = _normalise_legend(legend)

    clusters: List[Dict[str, Any]] = []
    cluster_class = np.full(count, CLASS_IDS.index("unknown"), dtype=np.int8)
    for index in range(count):
        if totals[index] <= 0:
            continue
        guessed, confidence, reason = guess_class(
            centres[index], land_share=float(land_share[index]),
            map_light=map_light)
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
        })
    clusters.sort(key=lambda row: -row["share"])

    class_index = cluster_class[labels]
    # A cluster the author or the rules call water, sitting inside detected
    # land, is a lake or inland sea; leave it to the class raster. A land
    # class sitting in the sea (a legend swatch, a compass rose) is noise:
    # the detected coastline wins there.
    water_id = CLASS_IDS.index("water")
    class_index = np.where(~land, water_id, class_index).astype(np.int8)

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
        "legend": [{"cluster": c, "class": k} for c, k in sorted(overrides.items())],
        "labels": labels,
        "class_index": class_index,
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
            if key not in ("labels", "class_index")}
