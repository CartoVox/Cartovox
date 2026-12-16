"""Guide layers: extra maps of the same area that steer one part of a world.

An author who sketches by hand often has more than one picture of their
world: a plain land-and-water mask, a heightmap, and a map of forests,
deserts and ice. The import used to take one of them and read everything it
could from it. Guide layers let the main map set the coastline while

* a **height guide** sets the elevation inside that coastline (a grey
  heightmap, a hypsometric colour map, or a grid in metres), and
* a **biome guide** says where forest, grassland, desert, wetland, tundra and
  ice go. It steers the climate the way a colour map's classes always have
  and, with ``follow_biomes`` on, sets those biomes outright,
* a **Köppen guide** is a climate map in the standard Köppen-Geiger colours
  (world/koppen_guide.py): read colour by colour rather than guessed, each
  zone sets cover the way a biome guide's class does and leans the climate
  toward that zone's own warmth and rainfall, and
* a **tectonic guide** draws the plates (world/tectonic_guide.py), and
* a **river guide** draws the rivers, lakes and drainage basins
  (world/river_guide.py): they become the world's river network, and
* a **mountain guide** marks where mountains go (world/mountain_guide.py):
  the generator builds its own ranges there and keeps its own low elsewhere.

A guide is fitted to the main map, not placed on its own: it is stretched to
the main map's full sheet, then given the same crop, turns, flips and seam
roll the author applied to the main map, so the two stay registered. The
main map's coastline always wins; a guide never moves land or sea.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

GUIDE_KINDS = ("height", "biome", "koppen", "tectonic", "rivers", "mountains")
GUIDE_LABELS = {"height": "Heightmap", "biome": "Biome or colour map",
                "koppen": "Köppen climate map", "tectonic": "Tectonic plate map",
                "rivers": "Rivers and lakes", "mountains": "Mountain guide"}
#: Guides whose colours say what grows where. Two would contradict each
#: other, so only the first of these present is used.
COVER_GUIDES = ("koppen", "biome")
#: Guides whose colours are codes: fitted by nearest neighbour, never blended.
CATEGORICAL_GUIDES = ("biome", "koppen")
#: How wide the review's picture of a read guide is drawn.
THUMBNAIL_WIDTH = 480
#: The cleanup steps that move pixels about. Tone steps (invert, threshold,
#: smooth, ink removal) belong to the main map's own reading and are not
#: repeated on a guide.
GEOMETRIC_OPERATIONS = ("crop", "rotate", "flip", "roll")
#: The tone the composed foundation cuts at: well below half, so the land's
#: heights keep most of an 8-bit ramp.
COMPOSED_SEA_LEVEL = 0.2
#: The land/sea step either side of the cut, in 8-bit tones, so no land cell
#: rounds onto the water line.
_TONE_STEP = 2.0 / 255.0


def tectonic_settings(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """How a tectonic guide is read: its format and, for painted lines, the
    line colour, tolerance, gap bridging and placement the author chose."""
    settings: Dict[str, Any] = {"format": str(entry.get("format") or "boundary-lines")}
    if settings["format"] == "painted-lines":
        from .tectonic_painted import options
        settings.update(options(entry))
    return settings


def guide_settings(kind: str, entry: Mapping[str, Any]) -> Dict[str, Any]:
    """How a guide of this kind is read, from its upload or recipe entry."""
    if kind == "tectonic":
        return tectonic_settings(entry)
    if kind == "rivers":
        from .river_guide import options
        return options(entry)
    if kind == "mountains":
        from .mountain_guide import options
        return options(entry)
    return {}


def normalise_guides(raw: Any) -> Dict[str, Dict[str, Any]]:
    """{kind: {data, filename}} from whatever the caller passed; unknown
    kinds and empty entries are dropped."""
    guides: Dict[str, Dict[str, Any]] = {}
    if not isinstance(raw, Mapping):
        return guides
    for kind in GUIDE_KINDS:
        entry = raw.get(kind)
        if not isinstance(entry, Mapping):
            continue
        path = entry.get("path")
        if isinstance(path, (str, os.PathLike)) and os.path.isfile(path):
            guides[kind] = {"path": path,
                            "filename": str(entry.get("filename") or f"{kind}-guide.png"),
                            **guide_settings(kind, entry)}
            continue
        data = entry.get("data")
        if isinstance(data, (bytes, bytearray)) and data:
            guides[kind] = {"data": bytes(data),
                            "filename": str(entry.get("filename") or f"{kind}-guide"),
                            **guide_settings(kind, entry)}
    return guides


def _fit(array: np.ndarray, height: int, width: int, *, nearest: bool) -> np.ndarray:
    """Stretch one channel to (height, width)."""
    values = np.asarray(array, dtype=np.float32)
    if values.shape == (height, width):
        return values.astype(float)
    resample = Image.Resampling.NEAREST if nearest else Image.Resampling.BILINEAR
    return np.asarray(Image.fromarray(values, mode="F").resize((width, height), resample),
                      dtype=float)


def read_guide(data: bytes, filename: str, main_source: Mapping[str, Any],
               operations: Sequence[Mapping[str, Any]] = (), *,
               kind: str, crop_frame: bool = True,
               max_source_bytes: Optional[int] = None) -> Dict[str, Any]:
    """A guide decoded and registered to the main map's cleaned sheet.

    Returns a cleaned-like dict (``field``, ``rgb``, ``alpha``) at the main
    map's cleaned shape, plus what was read and how it was fitted.
    """
    from .import_workshop import MAX_SOURCE_BYTES, apply_operations, detect_kind, read_source
    if kind not in GUIDE_KINDS:
        raise ValueError(f"Unknown guide layer {kind!r}")
    label = GUIDE_LABELS[kind]
    try:
        source = read_source(data, filename,
                             max_source_bytes=max_source_bytes or MAX_SOURCE_BYTES,
                             crop_frame=crop_frame, categorical=(kind == "koppen"))
    except (OSError, ValueError) as exc:
        reason = str(exc).split(": cannot identify")[0].split(" <_io.")[0]
        raise ValueError(f"The {label_in_sentence(label)} guide could not be read ({reason}).") from exc
    if kind == "biome" and source.get("rgb") is None:
        raise ValueError("The biome guide must be a colour picture: its colours are "
                         "what say forest, desert or ice.")
    if kind == "koppen" and source.get("rgb") is None:
        raise ValueError("The Köppen guide must be a colour picture in the standard "
                         "Köppen-Geiger colours; download the colour key to check yours.")
    main_field = np.asarray(main_source["field"])
    height, width = main_field.shape
    guide_shape = np.asarray(source["field"]).shape
    field = _fit(source["field"], height, width, nearest=False)
    rgb = None
    if source.get("rgb") is not None:
        channels = np.asarray(source["rgb"], dtype=float)
        # Colours are classes for a biome guide: never blend two into a third.
        rgb = np.dstack([_fit(channels[..., c], height, width,
                              nearest=(kind in CATEGORICAL_GUIDES))
                         for c in range(3)])
    alpha = None
    if kind == "mountains" and source.get("alpha") is not None:
        # A transparent mountain guide's marks are its opaque pixels.
        alpha = _fit(source["alpha"], height, width, nearest=False)
    fitted = {"field": field, "rgb": rgb, "alpha": alpha}
    moved = [dict(step) for step in operations or []
             if str((step or {}).get("op") or "").lower() in GEOMETRIC_OPERATIONS]
    cleaned = apply_operations(fitted, moved)
    main_ratio = width / max(1, height)
    guide_ratio = guide_shape[1] / max(1, guide_shape[0])
    notes = []
    if abs(np.log(guide_ratio / main_ratio)) > np.log(PROPORTION_WARNING):
        notes.append(f"Its proportions ({guide_ratio:.2f}:1) differ from the main "
                     f"map's ({main_ratio:.2f}:1); it was stretched to cover the "
                     "same area.")
    detected = detect_kind(source)
    return {
        "kind": kind,
        "label": label,
        "source_precision": source.get("source_precision"),
        "field": cleaned["field"],
        "rgb": cleaned["rgb"],
        "alpha": cleaned.get("alpha"),
        "source_kind": source.get("kind"),
        "detected": detected,
        "units": source.get("units"),
        "report": {
            "kind": kind,
            "label": label,
            "filename": str(filename or ""),
            "file_bytes": (os.path.getsize(data)
                           if isinstance(data, (str, os.PathLike))
                           else len(data or b"")),
            # The picture's own pixels, as the author drew it.
            "shape": [int(v) for v in (source.get("shape") or guide_shape)],
            "read_as": detected.get("kind"),
            "units": source.get("units"),
            "fitted_to": [int(height), int(width)],
            "operations_repeated": [step.get("op") for step in moved],
            "notes": notes,
        },
    }


def _land_relief(guide: Mapping[str, Any], land: np.ndarray) -> Tuple[np.ndarray, str]:
    """The guide's heights as one field, and how they were read."""
    detected = (guide.get("detected") or {}).get("kind")
    if guide.get("source_kind") == "elevation-metres" or detected == "elevation-metres":
        return np.asarray(guide["field"], dtype=float), "metres"
    if detected == "hypsometric-map" and guide.get("rgb") is not None:
        from .import_workshop import _hypsometric_field
        field = _hypsometric_field(guide["rgb"], np.asarray(land, dtype=bool))
        if field is not None:
            return np.asarray(field, dtype=float), "hypsometric colours"
    return np.asarray(guide["field"], dtype=float), "grey tones (white is high)"


def compose_heights(land: np.ndarray, guide: Mapping[str, Any]
                    ) -> Tuple[np.ndarray, str, float, Dict[str, Any]]:
    """The foundation a height guide makes inside the main coastline.

    Returns ``(field, output_kind, sea_level, report)``. A guide in metres
    stays in metres (land held at 2 m or more, sea at -20 m or less). A tone
    guide is stretched over the land between its 1st and 99.5th percentile,
    so a heightmap drawn with black sea still uses its whole range for the
    land, and the result is read as a heightmap cut at COMPOSED_SEA_LEVEL.
    The heights generation keeps are then calibrated exactly as a heightmap
    import's are (world/hypsometry.py), which keeps their order.
    """
    land = np.asarray(land, dtype=bool)
    relief, how = _land_relief(guide, land)
    if relief.shape != land.shape:
        raise ValueError("The height guide could not be fitted to the main map")
    if not land.any():
        raise ValueError("The main map has no land for the height guide to shape")
    on_land = relief[land]
    report: Dict[str, Any] = {"read_as": how}
    if how == "metres":
        field = np.where(land, np.maximum(relief, 2.0),
                         np.where(relief < -20.0, relief, -120.0))
        report.update({"land_min_m": round(float(on_land.min()), 1),
                       "land_max_m": round(float(on_land.max()), 1),
                       "sea": "kept where the guide is below sea level, else a shallow shelf"})
        return field.astype(float), "elevation-metres", 0.0, report
    low = float(np.percentile(on_land, 1.0))
    high = float(np.percentile(on_land, 99.5))
    if high - low < 1e-3:
        raise ValueError(
            "The height guide is one flat tone over your land, so it has no heights "
            "to keep. Check it shows the same area as the main map.")
    s = COMPOSED_SEA_LEVEL
    lift = np.clip((relief - low) / (high - low), 0.0, 1.0)
    land_tone = s + _TONE_STEP + (1.0 - s - _TONE_STEP) * lift
    sea_tone = np.full(land.shape, s * 0.5)
    if (~land).any():
        under = relief[~land]
        spread = float(np.percentile(under, 98) - np.percentile(under, 2))
        if spread > 0.04 and float(np.median(under)) < float(np.median(on_land)):
            # The guide draws its sea floor too: keep that shape, below the cut.
            deep = float(np.percentile(under, 2))
            shallow = float(np.percentile(under, 98))
            depth = np.clip((relief - deep) / max(shallow - deep, 1e-6), 0.0, 1.0)
            sea_tone = s * (0.1 + 0.8 * depth)
            report["sea"] = "the guide's own sea floor"
        else:
            # One flat sea: generation lays its own sea floor under it, as it
            # does for any heightmap whose water is a single tone.
            report["sea"] = "generated (the guide's sea is one tone)"
    field = np.where(land, land_tone, np.minimum(sea_tone, s - _TONE_STEP))
    report.update({"land_tone_low": round(low, 4), "land_tone_high": round(high, 4),
                   "distinct_land_tones": int(len(np.unique(np.round(on_land, 3))))})
    return field.astype(float), "heightfield", s, report


def biome_reading(land: np.ndarray, guide: Mapping[str, Any],
                  legend: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """The classes a biome guide carries, read as a colour map is read."""
    from .import_workshop import read_map_meaning
    reading = read_map_meaning({"rgb": guide["rgb"]}, np.asarray(land, dtype=bool),
                               "colour-map", legend)
    index = reading.get("_class_index")
    if index is not None:
        reading["preview_data_url"] = class_picture(
            index, reading_land(land, np.shape(index)))
    return reading


def reading_land(land: np.ndarray, shape: Sequence[int]) -> np.ndarray:
    """The main map's land at a reading's size."""
    land = np.asarray(land, dtype=bool)
    if land.shape == tuple(int(v) for v in shape):
        return land
    return np.asarray(Image.fromarray(land.astype(np.uint8) * 255).resize(
        (int(shape[1]), int(shape[0])), Image.Resampling.NEAREST)) > 127


def koppen_reading(land: np.ndarray, guide: Mapping[str, Any],
                   legend: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """The zones a Köppen guide carries, matched to the standard palette at
    the size a colour map is read at (world/koppen_guide.py)."""
    from . import koppen_guide
    from .import_workshop import _reading_shape
    land = np.asarray(land, dtype=bool)
    height, width = _reading_shape(land.shape)
    rgb = np.dstack([_fit(np.asarray(guide["rgb"])[..., c], height, width, nearest=True)
                     for c in range(3)])
    small_land = reading_land(land, (height, width))
    reading = koppen_guide.read(rgb, small_land, legend)
    codes = reading.pop("_codes")
    reading["reading_shape"] = [int(height), int(width)]
    reading["preview_data_url"] = koppen_guide.picture(codes, small_land,
                                                       width=THUMBNAIL_WIDTH)
    # "What the colours mean" lays this over the guide itself.
    reading["overlay_data_url"] = koppen_guide.picture(codes, small_land, width=width,
                                                       alpha=200)
    return reading


def class_picture(class_index: np.ndarray, land: np.ndarray) -> str:
    """A biome guide as it was read: each class in its colour over a dark sea,
    unclassed land checkered grey (it is left to the simulation)."""
    from .koppen_guide import UNKNOWN_RGB, SEA_RGB, png_data_url
    from .map_reading import CLASS_IDS, CLASSES
    index = np.asarray(class_index)
    land = np.asarray(land, dtype=bool)
    rgba = np.zeros((*index.shape, 4), dtype=np.uint8)
    rgba[...] = (*SEA_RGB, 255)
    yy, xx = np.mgrid[0:index.shape[0], 0:index.shape[1]]
    checker = ((yy // 3 + xx // 3) % 2).astype(bool)
    for position, class_id in enumerate(CLASS_IDS):
        cells = land & (index == position)
        if class_id == "unknown":
            rgba[cells & checker] = (*UNKNOWN_RGB[0], 255)
            rgba[cells & ~checker] = (*UNKNOWN_RGB[1], 255)
        else:
            rgba[cells] = (*CLASSES[class_id]["colour"], 255)
    return png_data_url(rgba, THUMBNAIL_WIDTH)


def height_picture(field: np.ndarray, land: np.ndarray) -> str:
    """A height guide as it was composed: the land grey with white highest,
    inside the main map's coastline; the sea blue, darker deeper."""
    from .koppen_guide import png_data_url
    values = np.asarray(field, dtype=float)
    land = np.asarray(land, dtype=bool)
    rgba = np.zeros((*values.shape, 4), dtype=np.uint8)
    rgba[..., 3] = 255
    if land.any():
        low = float(np.percentile(values[land], 1))
        high = float(np.percentile(values[land], 99.5))
        tone = (70 + 185 * np.clip((values - low) / max(high - low, 1e-9), 0.0, 1.0))
        rgba[land, :3] = tone[land, None].astype(np.uint8)
    if (~land).any():
        under = values[~land]
        low, high = float(under.min()), float(under.max())
        depth = np.clip((values - low) / max(high - low, 1e-9), 0.0, 1.0)[~land]
        rgba[~land, 0] = (18 + 20 * depth).astype(np.uint8)
        rgba[~land, 1] = (32 + 40 * depth).astype(np.uint8)
        rgba[~land, 2] = (60 + 70 * depth).astype(np.uint8)
    return png_data_url(rgba, THUMBNAIL_WIDTH)


def guide_summary(reports: Mapping[str, Mapping[str, Any]], follow_biomes: bool) -> str:
    """One line for the review panel and the import report."""
    parts = []
    if "height" in reports:
        parts.append("heights inside the coastline come from "
                     f"{reports['height'].get('filename') or 'the heightmap'}")
    if "biome" in reports:
        parts.append(("biomes follow " if follow_biomes else "the climate leans toward ")
                     + (reports["biome"].get("filename") or "the biome map"))
    if "koppen" in reports:
        parts.append(("cover follows the Köppen zones of " if follow_biomes
                      else "the climate leans toward the Köppen zones of ")
                     + (reports["koppen"].get("filename") or "the Köppen map"))
    if "tectonic" in reports:
        parts.append(f"plate geometry follows {reports['tectonic'].get('filename') or 'the tectonic map'}; motion is simulated")
    if "rivers" in reports:
        parts.append("rivers and lakes follow "
                     f"{reports['rivers'].get('filename') or 'the river guide'}")
    if "mountains" in reports:
        parts.append("mountain ranges are built where "
                     f"{reports['mountains'].get('filename') or 'the mountain guide'} marks them")
    if not parts:
        return ""
    text = "; ".join(parts)
    # Only the first letter: the rest holds the author's own file names.
    return text[0].upper() + text[1:] + "."


#: A guide whose proportions differ from the main map's by more than this
#: is still stretched over the same area, and the review says so.
PROPORTION_WARNING = 1.08


def guide_keys() -> Dict[str, Any]:
    """What the review shows before a guide is uploaded, from the readers'
    own tables: the Köppen palette and what each zone becomes, the biome
    classes with the colour to paint each and the rule that reads it."""
    from . import koppen_guide
    from .map_reading import CLASS_RULES, CLASSES, READING_STEPS, class_spec
    from .map_intent import moisture_target_mm, temperature_target_c

    def typical(class_id: str) -> Dict[str, Any]:
        spec = class_spec(class_id)
        out: Dict[str, Any] = {}
        if spec.get("moisture") is not None:
            out["typical_mm"] = round(float(moisture_target_mm(spec["moisture"])))
        if spec.get("temperature") is not None:
            out["typical_c"] = round(float(temperature_target_c(spec["temperature"])))
        return out

    biome = []
    for class_id in ("forest", "grassland", "desert", "wetland", "tundra", "ice",
                     "mountains", "water"):
        rgb = [int(v) for v in CLASSES[class_id]["colour"]]
        biome.append({"id": class_id, "label": CLASSES[class_id]["label"],
                      "hex": "#%02x%02x%02x" % tuple(rgb), "rgb": rgb,
                      "rule": CLASS_RULES[class_id], **typical(class_id)})
    return {
        "schema_version": 1,
        "kinds": {kind: GUIDE_LABELS[kind] for kind in GUIDE_KINDS},
        "proportion_warning": PROPORTION_WARNING,
        "koppen": koppen_guide.guide_key(),
        "biome": {"classes": biome, "steps": list(READING_STEPS),
                  "plain": CLASS_RULES["unknown"]},
    }


def label_in_sentence(label: str) -> str:
    """A guide's label inside a sentence: lower case, but Köppen is a name."""
    return label.lower().replace("köppen", "Köppen")


def guide_filename(kind: str, filename: str) -> str:
    """Where a guide's original is kept in the world folder."""
    extension = os.path.splitext(str(filename or ""))[1].lower() or ".png"
    return f"source_guide_{kind}{extension}"


def decode_guides(raw: Any, max_bytes: int) -> Tuple[Dict[str, Dict[str, Any]], bool]:
    """Guide layers as the browser sends them, resolved by upload_id or decoded from base64.

    ``raw`` is ``{"height": {"name", "upload_id" | "data_url"}, "biome": {...},
    "follow_biomes": bool}``; any part may be missing. Returns
    ``({kind: {"path" | "data", "filename"}}, follow_biomes)``.
    """
    import base64
    import binascii
    from .upload_stream import UploadError, resolve_upload
    guides: Dict[str, Dict[str, Any]] = {}
    if not isinstance(raw, Mapping):
        return guides, True
    for kind in GUIDE_KINDS:
        entry = raw.get(kind)
        if not isinstance(entry, Mapping) or (not entry.get("upload_id") and not entry.get("data_url")):
            continue
        label = label_in_sentence(GUIDE_LABELS[kind])
        if entry.get("upload_id"):
            try:
                uploaded = resolve_upload(str(entry["upload_id"]))
            except UploadError as exc:
                raise ValueError(f"The {label} guide could not be read: {exc}") from exc
            if uploaded.size > int(max_bytes):
                raise ValueError(f"The {label} guide is larger than the "
                                 f"{int(max_bytes) // (1024 * 1024)} MB limit")
            guides[kind] = {"path": uploaded.path,
                            "upload_id": uploaded.upload_id,
                            "filename": str(entry.get("name") or uploaded.filename or f"{kind}-guide.png")[:160],
                            **guide_settings(kind, entry)}
            continue
        header, _, encoded = str(entry.get("data_url") or "").partition(",")
        if not header.startswith("data:") or not header.endswith(";base64"):
            raise ValueError(f"The {label} guide must be sent as base64 file data")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError(f"The {label} guide could not be decoded") from exc
        if len(data) > int(max_bytes):
            raise ValueError(f"The {label} guide is larger than the "
                             f"{int(max_bytes) // (1024 * 1024)} MB limit")
        guides[kind] = {"data": data,
                        "filename": str(entry.get("name") or f"{kind}-guide.png")[:160],
                        **guide_settings(kind, entry)}
    return guides, raw.get("follow_biomes") is not False
