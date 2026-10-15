"""A Köppen climate map as a guide layer beside an imported map.

Tester, Delta V8: "i have no idea how your software is parsing my Koppen
climate map until after i've already uploaded it and seen how it is being
interpreted". Read as a biome map, a Köppen map went through the colour
clustering a painted map gets, so its 30 zone colours were guessed into
forest, desert and the rest by hue. This reader does what an author who
paints a Köppen map expects instead: every pixel is matched to the nearest
colour of the standard Köppen-Geiger palette, and only a close match counts.

The palette is the legend of Beck et al. (2018), "Present and future
Köppen-Geiger climate classification maps at 1-km resolution", Scientific
Data 5:180214 -- the colours most published Köppen maps use, including
Wikipedia's. It has no colour for As (dry-summer savanna); that zone shares
Aw's. CartoVox's own Köppen view (world/koppen.py KOPPEN_CLASSES) draws in
other, family colours and is not read here.

What a zone does, said plainly so the review can say it before an upload:

* **Cover.** Each zone is one of the cover classes a biome map carries
  (forest, grassland, desert, tundra, ice) and, with "follow" on, sets that
  cover outright through the same path a biome guide's classes take
  (world/biomes.py follow_painted). The simulated climate still picks which
  kind: a Cs* forest in a dry, hot summer is Mediterranean woodland.
* **Climate.** Unlike a biome map's class, a zone also knows how warm and how
  wet it is, so its leaning aims at that zone's typical annual mean and
  rainfall (`TYPICAL`) through the same bounded steer every painted class
  gets (world/map_intent.py): rainfall is pulled part of the way, warmth at
  most ten degrees. It never sets a month's temperature or a season's rain,
  so the world's own Köppen map, recomputed from its simulated climate, can
  still differ from the one supplied.

A colour that matches no zone (labels, borders, a legend box, the blend a
resize leaves along an edge) is "not recognised" and left to the simulation;
a thin seam between two zones takes its neighbours' zone first, and both
shares are reported.
"""
from __future__ import annotations

import base64
import io
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .koppen import KOPPEN_CLASSES
from .map_reading import CLASS_IDS, CLASSES

#: Class ids in a class raster that stand for a Köppen zone ("koppen:Cfb").
KOPPEN_PREFIX = "koppen:"

#: The standard palette: Beck et al. (2018) legend, code -> RGB.
STANDARD_PALETTE: Tuple[Tuple[str, Tuple[int, int, int]], ...] = (
    ("Af", (0, 0, 255)),
    ("Am", (0, 120, 255)),
    ("Aw", (70, 170, 250)),
    ("BWh", (255, 0, 0)),
    ("BWk", (255, 150, 150)),
    ("BSh", (245, 165, 0)),
    ("BSk", (255, 220, 100)),
    ("Csa", (255, 255, 0)),
    ("Csb", (200, 200, 0)),
    ("Csc", (150, 150, 0)),
    ("Cwa", (150, 255, 150)),
    ("Cwb", (100, 200, 100)),
    ("Cwc", (50, 150, 50)),
    ("Cfa", (200, 255, 80)),
    ("Cfb", (100, 255, 80)),
    ("Cfc", (50, 200, 0)),
    ("Dsa", (255, 0, 255)),
    ("Dsb", (200, 0, 200)),
    ("Dsc", (150, 50, 150)),
    ("Dsd", (150, 100, 150)),
    ("Dwa", (170, 175, 255)),
    ("Dwb", (90, 120, 220)),
    ("Dwc", (75, 80, 180)),
    ("Dwd", (50, 0, 135)),
    ("Dfa", (0, 255, 255)),
    ("Dfb", (55, 200, 255)),
    ("Dfc", (0, 125, 125)),
    ("Dfd", (0, 70, 95)),
    ("ET", (178, 178, 178)),
    ("EF", (102, 102, 102)),
)
PALETTE_SOURCE = ("Standard Köppen-Geiger palette (Beck et al. 2018, Scientific "
                  "Data 5:180214), as most published Köppen maps use it.")

#: Every zone CartoVox knows, in its own order, and each zone's name.
CODES: Tuple[str, ...] = tuple(row[0] for row in KOPPEN_CLASSES)
NAMES: Dict[str, str] = {row[0]: row[1] for row in KOPPEN_CLASSES}
#: A zone the standard palette folds into another one's colour.
SHARED_COLOUR = {"As": "Aw"}

#: The cover class each zone is (world/map_reading.py CLASSES).
COVER: Dict[str, str] = {
    "Af": "forest", "Am": "forest", "Aw": "grassland", "As": "grassland",
    "BWh": "desert", "BWk": "desert", "BSh": "grassland", "BSk": "grassland",
    # Mediterranean: sclerophyll woodland. As forest, the simulated climate
    # makes it Mediterranean woodland where its summer is dry and hot.
    "Csa": "forest", "Csb": "forest", "Csc": "forest",
    "Cwa": "forest", "Cwb": "forest", "Cwc": "forest",
    "Cfa": "forest", "Cfb": "forest", "Cfc": "forest",
    "Dsa": "forest", "Dsb": "forest", "Dsc": "forest", "Dsd": "forest",
    "Dwa": "forest", "Dwb": "forest", "Dwc": "forest", "Dwd": "forest",
    "Dfa": "forest", "Dfb": "forest", "Dfc": "forest", "Dfd": "forest",
    "ET": "tundra", "EF": "ice",
}

#: A typical annual mean temperature (°C) and annual rainfall (mm) per zone:
#: what its leaning aims at. Representative values, not thresholds -- Köppen
#: draws its lines on the coldest and warmest months and on dryness.
TYPICAL: Dict[str, Tuple[float, float]] = {
    "Af": (26.0, 2500.0), "Am": (26.0, 2200.0), "Aw": (25.0, 1100.0),
    "As": (25.0, 900.0),
    "BWh": (24.0, 100.0), "BWk": (9.0, 150.0), "BSh": (22.0, 450.0),
    "BSk": (8.0, 350.0),
    "Csa": (17.0, 600.0), "Csb": (13.0, 800.0), "Csc": (7.0, 900.0),
    "Cwa": (19.0, 1200.0), "Cwb": (15.0, 1000.0), "Cwc": (9.0, 900.0),
    "Cfa": (17.0, 1300.0), "Cfb": (10.0, 1000.0), "Cfc": (4.0, 1200.0),
    "Dsa": (10.0, 450.0), "Dsb": (6.0, 500.0), "Dsc": (0.0, 450.0),
    "Dsd": (-8.0, 400.0),
    "Dwa": (10.0, 700.0), "Dwb": (4.0, 600.0), "Dwc": (-4.0, 450.0),
    "Dwd": (-12.0, 300.0),
    "Dfa": (10.0, 900.0), "Dfb": (5.0, 700.0), "Dfc": (-3.0, 550.0),
    "Dfd": (-12.0, 350.0),
    "ET": (-8.0, 300.0), "EF": (-25.0, 150.0),
}

#: How far (straight-line RGB distance, 0..441) a pixel may be from its
#: nearest palette colour and still count as that zone. The two closest
#: standard colours (Aw and Dfb) are 34 apart; a pixel is always given the
#: nearer of two, so this only decides "recognised" or not. JPEG noise in a
#: flat region is a few units; a blend between two zones is tens.
TOLERANCE = 32.0
#: Passes of the seam fill: an unrecognised pixel with recognised
#: neighbours takes their commonest zone, one ring per pass.
SEAM_PASSES = 2
#: Below this share of the land a zone is not listed in the summary.
LISTED_SHARE = 0.005
#: A map with less of the land than this in palette colours is not a Köppen
#: map in the standard colours, and is refused rather than half-read.
MIN_RECOGNISED = 0.25

#: The class raster's vocabulary: the cover classes first (water outside the
#: land, unknown where no zone was recognised, any cover an author chose for
#: a zone), then one id per zone.
VOCABULARY: Tuple[str, ...] = CLASS_IDS + tuple(KOPPEN_PREFIX + code for code in CODES)

_PALETTE_CODES = tuple(code for code, _ in STANDARD_PALETTE)
_PALETTE_RGB = np.asarray([rgb for _, rgb in STANDARD_PALETTE], dtype=np.float64)
SEA_RGB = (28, 44, 66)
UNKNOWN_RGB = ((92, 92, 96), (132, 132, 138))


def palette_hex(code: str) -> str:
    rgb = dict(STANDARD_PALETTE).get(SHARED_COLOUR.get(code, code))
    return "#%02x%02x%02x" % rgb if rgb else ""


def leaning(code: str) -> Tuple[float, float]:
    """(moisture, temperature) on map_intent's 0..1 scales for a zone.

    The inverse of `map_intent.moisture_target_mm` (150 + m^1.5 x 1800 mm)
    and `temperature_target_c` (-12 + 40 t degrees), so a zone's leaning
    asks for exactly its TYPICAL values.
    """
    celsius, millimetres = TYPICAL[code]
    moisture = float(np.clip((max(millimetres - 150.0, 0.0) / 1800.0) ** (2.0 / 3.0), 0.0, 1.0))
    temperature = float(np.clip((celsius + 12.0) / 40.0, 0.0, 1.0))
    return round(moisture, 3), round(temperature, 3)


def zone_spec(code: str) -> Optional[Dict[str, Any]]:
    """A zone as map_reading's CLASSES describe a class: its cover's relief
    and water flags, its own leanings, and the cover it stands for."""
    if code not in COVER:
        return None
    cover = CLASSES[COVER[code]]
    moisture, temperature = leaning(code)
    hex_colour = palette_hex(code)
    return {"label": f"{code} · {NAMES.get(code, code)}",
            "colour": tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5)),
            "water": False, "moisture": moisture, "temperature": temperature,
            "relief": cover["relief"], "cover": COVER[code]}


def guide_key() -> Dict[str, Any]:
    """Everything the review shows about this reader before an upload, and
    what the downloadable colour key prints."""
    rows = []
    for code in CODES:
        hex_colour = palette_hex(code)
        celsius, millimetres = TYPICAL[code]
        rows.append({
            "code": code, "name": NAMES.get(code, code), "hex": hex_colour,
            "rgb": [int(hex_colour[i:i + 2], 16) for i in (1, 3, 5)],
            "cover": COVER[code], "cover_label": CLASSES[COVER[code]]["label"],
            "typical_c": celsius, "typical_mm": millimetres,
            "shares_colour_with": SHARED_COLOUR.get(code),
        })
    return {"source": PALETTE_SOURCE, "tolerance": TOLERANCE, "codes": rows}


def png_data_url(rgba: np.ndarray, width: Optional[int] = None) -> str:
    image = Image.fromarray(np.asarray(rgba, dtype=np.uint8),
                            mode="RGBA" if rgba.shape[-1] == 4 else "RGB")
    if width and image.width > width:
        image = image.resize((width, max(1, round(image.height * width / image.width))),
                             Image.Resampling.NEAREST)
    stream = io.BytesIO()
    image.save(stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def _seam_fill(codes: np.ndarray, land: np.ndarray) -> np.ndarray:
    """Unrecognised land pixels beside recognised ones take their neighbours'
    commonest zone, SEAM_PASSES rings deep: the blend a resize leaves where
    two zones meet, and thin lettering painted over one zone. Two or more
    of the eight neighbours must agree; a lone stray pixel decides nothing."""
    codes = np.asarray(codes, dtype=np.int16).copy()
    zones = len(_PALETTE_CODES)
    for _ in range(SEAM_PASSES):
        ys, xs = np.nonzero(land & (codes < 0))
        if not len(ys):
            break
        padded = np.pad(codes, 1, mode="constant", constant_values=-1)
        around = np.stack([padded[ys + 1 + dy, xs + 1 + dx]
                           for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx], axis=1)
        counts = np.zeros((len(ys), zones), dtype=np.int16)
        rows, slots = np.nonzero(around >= 0)
        np.add.at(counts, (rows, around[rows, slots]), 1)
        support = counts.max(axis=1)
        chosen = support >= 2
        if not chosen.any():
            break
        codes[ys[chosen], xs[chosen]] = counts.argmax(axis=1)[chosen]
    return codes


def _legend(legend: Optional[Iterable[Mapping[str, Any]]]) -> Dict[str, str]:
    """{zone code: cover class} an author chose in the reading table."""
    chosen: Dict[str, str] = {}
    for row in legend or ():
        if not isinstance(row, Mapping):
            continue
        try:
            index = int(row.get("cluster"))
        except (TypeError, ValueError):
            continue
        cover = str(row.get("class") or "")
        if 0 <= index < len(CODES) and cover in CLASSES:
            chosen[CODES[index]] = cover
    return chosen


def read(rgb: np.ndarray, land: np.ndarray,
         legend: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """Read a Köppen map: a zone per land pixel from the standard palette.

    ``rgb`` is 0..1 at the size it is read at, ``land`` the main map's land
    at the same size. Returns a reading shaped like `map_reading.read_classes`
    (``classes``, ``clusters``, ``readable``, ``_class_index`` into
    ``class_ids``) plus the zones found (``codes``, shares of the land), the
    share not recognised and the share a seam fill settled.
    """
    rgb = np.asarray(rgb, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    pixels = np.clip(np.rint(rgb * 255.0), 0, 255).astype(np.int32)
    packed = (pixels[..., 0] << 16) | (pixels[..., 1] << 8) | pixels[..., 2]
    colours, inverse = np.unique(packed.ravel(), return_inverse=True)
    unique_rgb = np.stack([(colours >> 16) & 255, (colours >> 8) & 255, colours & 255],
                          axis=1).astype(np.float64)
    nearest = np.empty(len(colours), dtype=np.int16)
    close = np.empty(len(colours), dtype=bool)
    # A photographed or JPEG map has hundreds of thousands of distinct
    # colours; measured in slices, the distances stay a few megabytes.
    for start in range(0, len(colours), 32768):
        chunk = unique_rgb[start:start + 32768]
        distance = np.linalg.norm(chunk[:, None, :] - _PALETTE_RGB[None, :, :], axis=2)
        best = distance.argmin(axis=1)
        nearest[start:start + len(chunk)] = best
        close[start:start + len(chunk)] = distance[np.arange(len(chunk)), best] <= TOLERANCE
    matched = np.where(close, nearest, -1)[inverse.reshape(-1)].reshape(land.shape).astype(np.int16)
    matched = np.where(land, matched, -1)
    land_total = max(int(land.sum()), 1)
    raw_unknown = float((land & (matched < 0)).sum() / land_total)
    filled = _seam_fill(matched, land)
    unknown_mask = land & (filled < 0)
    unrecognised = float(unknown_mask.sum() / land_total)

    overrides = _legend(legend)
    water_id = VOCABULARY.index("water")
    unknown_id = VOCABULARY.index("unknown")
    class_index = np.full(land.shape, unknown_id, dtype=np.uint8)
    class_index[~land] = water_id
    rows: List[Dict[str, Any]] = []
    shares_of_land: Dict[str, float] = {}
    for palette_index, code in enumerate(_PALETTE_CODES):
        cells = land & (filled == palette_index)
        count = int(cells.sum())
        if not count:
            continue
        cover = overrides.get(code, COVER[code])
        target = (VOCABULARY.index(cover) if code in overrides
                  else VOCABULARY.index(KOPPEN_PREFIX + code))
        class_index[cells] = target
        share = count / land_total
        shares_of_land[code] = share
        rgb_row = [int(v) for v in _PALETTE_RGB[palette_index]]
        rows.append({
            "cluster": CODES.index(code), "code": code, "name": NAMES.get(code, code),
            "colour": rgb_row, "hex": "#%02x%02x%02x" % tuple(rgb_row),
            "share": round(count / land.size, 5), "land_share": 1.0,
            "share_of_land": round(share, 5),
            "class": cover, "guessed": COVER[code], "confidence": 1.0,
            "reason": (f"Köppen {code} ({NAMES.get(code, code).lower()}), set by you to "
                       f"{CLASSES[cover]['label'].lower()}" if code in overrides else
                       f"Köppen {code}: {NAMES.get(code, code).lower()}"),
            "from_legend": code in overrides,
        })
    rows.sort(key=lambda row: -row["share_of_land"])
    if unrecognised > 0:
        rows.append({
            "cluster": -1, "code": "", "name": "Not recognised", "colour": [128, 128, 132],
            "hex": "#808084", "share": round(float(unknown_mask.sum()) / land.size, 5),
            "land_share": 1.0, "share_of_land": round(unrecognised, 5),
            "class": "unknown", "guessed": "unknown", "confidence": 1.0,
            "reason": "no palette colour within reach; left to the simulation",
            "from_legend": False, "locked": True,
        })

    counts = np.bincount(class_index.ravel(), minlength=len(VOCABULARY)).astype(float)
    total = max(float(counts.sum()), 1.0)
    covers: Dict[str, float] = {}
    for index, class_id in enumerate(VOCABULARY):
        if counts[index] <= 0:
            continue
        cover = class_id if class_id in CLASSES else COVER[class_id[len(KOPPEN_PREFIX):]]
        covers[cover] = covers.get(cover, 0.0) + counts[index] / total
    classes = {cid: round(share, 5) for cid, share in covers.items()}
    land_classes = [cid for cid, share in classes.items()
                    if cid not in ("water", "unknown") and share >= 0.005]
    listed = [(code, share) for code, share in sorted(
        shares_of_land.items(), key=lambda item: -item[1]) if share >= LISTED_SHARE]
    zones = len(listed)
    summary = (f"Read {zones} Köppen zone{'' if zones == 1 else 's'}: "
               + ", ".join(f"{code} {share:.0%}" for code, share in listed[:8])
               + (" and more" if zones > 8 else "")
               + f"; {unrecognised:.0%} not recognised." if zones else
               "No Köppen colours were recognised.")
    return {
        "schema_version": 1,
        "guide": "koppen",
        "palette": "standard",
        "clusters": rows,
        "classes": classes,
        "land_classes": land_classes,
        "readable": bool(zones),
        "legend": [{"cluster": CODES.index(code), "class": cover}
                   for code, cover in sorted(overrides.items())],
        "codes": [{"code": code, "name": NAMES.get(code, code), "hex": palette_hex(code),
                   "share_of_land": round(share, 5), "cover": COVER[code]}
                  for code, share in listed],
        "unrecognised": round(unrecognised, 5),
        "seams_filled": round(max(raw_unknown - unrecognised, 0.0), 5),
        "summary": summary,
        "class_ids": list(VOCABULARY),
        "_class_index": class_index,
        "_codes": filled,
    }


def picture(codes: np.ndarray, land: np.ndarray, *, width: int = 480,
            alpha: Optional[int] = None) -> str:
    """How the map was read: each zone in its palette colour, unrecognised
    land checkered grey, the sea dark (or clear, as an ``alpha`` overlay)."""
    codes = np.asarray(codes)
    land = np.asarray(land, dtype=bool)
    height, width_px = codes.shape
    rgba = np.zeros((height, width_px, 4), dtype=np.uint8)
    if alpha is None:
        rgba[...] = (*SEA_RGB, 255)
    yy, xx = np.mgrid[0:height, 0:width_px]
    checker = ((yy // 3 + xx // 3) % 2).astype(bool)
    unknown = land & (codes < 0)
    rgba[unknown & checker] = (*UNKNOWN_RGB[0], alpha or 255)
    rgba[unknown & ~checker] = (*UNKNOWN_RGB[1], alpha or 255)
    for index, colour in enumerate(_PALETTE_RGB):
        rgba[land & (codes == index)] = (*[int(v) for v in colour], alpha or 255)
    return png_data_url(rgba, width)
