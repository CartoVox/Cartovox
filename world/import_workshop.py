"""Bring your own map: see what CartoVox read before it builds a world on it.

Importing a map already works. What it does not do is *show its working*. An
author picks a file and the next thing they see is a finished planet, so if
CartoVox read their coastline wrongly — took the label ink for mountains, or the
sea for land because the image was inverted — they discover it several minutes
later in the shape of a world they did not draw.

This module is the bench between those two moments:

* **Read it and say what it looks like.** Greyscale height, a coloured
  reference map, or numeric metres — detected, with a reason and a confidence
  rather than a silent guess.
* **Clean it.** Invert, threshold, crop, rotate, flip, roll the seam, smooth,
  drop specks, and lift label ink out of a coloured map before any of it is
  treated as terrain.
* **Show the coastline and the drainage that follow**, before committing.
* **Say exactly what will be rebuilt**, and — the part that is easy to skip —
  say plainly which of the author's intentions this file cannot carry.

That last point is the honest one. A PNG holds a coastline and a surface. It
does not hold the names of towns, the borders of realms or the roads between
them, so an author who asks to preserve those from an image is told the file
cannot carry them and pointed at the export that can.
"""

from __future__ import annotations

import base64
from collections import deque
import colorsys
import io
import json
import math
import os
import struct
import zipfile
import zlib
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from .windows_safe import atomic_write_text

SCHEMA_VERSION = 1

#: Working size for a preview. Large enough to judge a coastline, small
#: enough to answer while the author is still looking at it.
PREVIEW_WIDTH = 480
PREVIEW_HEIGHT = 240

# The tester's 9,401 x 4,419 reference map occupied nearly half a gigabyte
# when it was immediately expanded to float RGB.  The simulation itself does
# not use that many cells, and the import workshop certainly does not need
# them, so inspect a bounded working copy while retaining the original shape
# in the report.
MAX_WORKING_WIDTH = 2048
MAX_WORKING_HEIGHT = 1024
#: The largest island or lake Remove small artifacts may clear, in working
#: cells (the review offers 8, 64, 256 and 1024).
MAX_SPECK_CELLS = 4096
#: The most pixels an imported picture may have. PNG and TIFF are read in
#: bands (world/import_picture.py), so this is 32768 x 16384 (537 MP); WebP,
#: GIF, BMP and Photoshop files are decoded whole and keep 80 MP
#: (``WHOLE_DECODE_PIXELS``). Measured in docs/design/im1-tiled-decode.md.
from .import_picture import MAX_PICTURE_PIXELS as MAX_SOURCE_PIXELS  # noqa: E402
from .import_picture import WHOLE_DECODE_PIXELS  # noqa: E402

#: Compatibility floor. Installed/browser clients receive a disk-aware limit.
MAX_SOURCE_BYTES = 24 * 1024 * 1024

#: How much of a map's own painted ocean is carried onto the world by
#: default: all of it. The author's sheet is placed as they drew it until
#: they ask for the water around their coast to be trimmed away.
DEFAULT_OCEAN_MARGIN = 1.0

#: The map width the placement controls can span, as a fraction of the world.
MIN_COVERAGE_FRACTION = 0.05
#: A sheet wider than 2:1 can go the whole way round (see `aspect_report`).
MAX_COVERAGE_FRACTION = 1.0

#: How far a sheet's proportions may be from a planet's 2:1 before stretching
#: it over the globe is called out rather than done quietly.
ASPECT_TOLERANCE = 0.075

#: The global canvas a region is placed on, and how much of its height a
#: placed map may occupy: a sheet stretched to the poles is a sheet whose
#: top row has become a point.
CANVAS_SHAPE = (512, 1024)
MAX_CANVAS_HEIGHT_SHARE = 0.86

SUPPORTED_SOURCE_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".gif",
    ".npy", ".npz", ".csv", ".tsv", ".txt", ".asc", ".geojson", ".json", ".warmap", ".stl", ".obj",
    # A shapefile is a set of files, so it arrives either as the geometry on
    # its own or as the zip it is normally shared in.
    ".shp", ".zip",
)
NUMERIC_SOURCE_EXTENSIONS = (".npy", ".npz", ".csv", ".tsv", ".txt", ".asc")

#: What an author may ask to keep, and whether an image can carry it.
INTENTS = {
    "coastline": {"label": "The coastline",
                  "from_image": True,
                  "note": "The land/water boundary is read directly."},
    "elevation": {"label": "The elevation",
                  "from_image": True,
                  "note": "Greyscale is read as height; a flat colour mask "
                          "has no height and borrows relief from a generated "
                          "world inside your coastline."},
    "names": {"label": "Place names",
              "from_image": False,
              "note": "An image holds pixels, not text. Names written on "
                      "the picture can be read on this computer and reviewed "
                      "one by one (Read the names on this map); otherwise they "
                      "need a data export — the interoperability adapters."},
    "settlements": {"label": "Settlements",
                    "from_image": False,
                    "note": "A dot on a map is not a settlement record. "
                            "These need a data export."},
    "borders": {"label": "Realm borders",
                "from_image": False,
                "note": "CartoVox grows realms from travel cost and hearths. "
                        "Imported borders need a data export."},
    "routes": {"label": "Roads and routes",
               "from_image": False,
               "note": "CartoVox routes roads over the terrain it ends up with. "
                       "Roads in a data export (GeoJSON, Azgaar) come in as "
                       "yours; the Sculptor's Road tool draws more."},
}

#: Every layer CartoVox rebuilds on top of an imported surface, in pipeline
#: order. Listed so an author knows what is theirs and what is derived.
REBUILT_LAYERS = (
    ("climate", "Insolation, winds, currents, temperature and rainfall"),
    ("glaciation", "Ice extent, flow and glacial legacy"),
    ("hydrology", "Depressions, rivers, lakes and discharge"),
    ("tides", "Tidal range and intertidal ground"),
    ("biomes", "Köppen classification and canopy"),
    ("surface", "Bedrock, soil depth, fertility and rockiness"),
    ("resources", "Prospectivity and resource families"),
    ("physiography", "The world's natural regions"),
    ("aquifers", "Water-bearing bodies and their geometry"),
    ("domestication", "Wild crop packages and cradles of agriculture"),
    ("civilisation", "Settlement suitability, hearths and realms"),
    ("settlement", "Roads and realm frontiers"),
    ("names", "Every generated name"),
    ("lore", "Realms, cultures, religions and history"),
)

#: Catchment a cell needs before it counts as a channel, in cells. Absolute
#: rather than a percentile so the reported share means something.
CHANNEL_MIN_CATCHMENT_CELLS = 25.0

#: Operations a source may be cleaned with, applied in the order given.
OPERATIONS = ("invert", "threshold", "crop", "rotate", "flip", "roll",
              "smooth", "despeckle", "remove_ink", "white_sea")

#: Why "Remove small artifacts" does nothing to a GeoJSON or a shapefile.
#: That cleanup takes scale bars, graticule lines and lettering off a
#: *picture* by shape: anything a few pixels thick is a pen stroke. A vector
#: file's land is drawn from polygons, and at the 1024 x 512 its outlines are
#: read at, a continent under about three degrees wide is "a few pixels
#: thick" -- a tester's thin S-shaped continent vanished that way.
VECTOR_OUTLINES_KEPT = ("the land in a GeoJSON or shapefile is drawn from its "
                        "polygons, not read off a picture, so it has no stray "
                        "marks to remove: every landmass, island and lake is "
                        "kept as the file draws it")

#: The world-extent reason for a vector file, by source.
VECTOR_SOURCE_NAMES = {"geojson": "GeoJSON file", "shapefile": "shapefile"}


# ---------------------------------------------------------------------------
# Reading a source
# ---------------------------------------------------------------------------

#: Files that look like pictures by name but are read some other way, or not
#: at all, and what to do instead.
_UNREADABLE_BY_EXTENSION = {
    ".psd": "Save it from Photoshop again with Maximize Compatibility on, "
            "or export the map as a PNG.",
    ".psb": "Large documents (.psb) cannot be read; save an 8-bit .psd or "
            "export the map as a PNG.",
    ".svg": "Save it again from your drawing program as a plain SVG, or "
            "export the map as a PNG.",
    ".heic": "Export the photo as a JPEG or PNG first.",
    ".heif": "Export the photo as a JPEG or PNG first.",
    ".pdf": "Export the page as a PNG or JPEG first.",
    ".ai": "Export the artwork as a PNG or SVG first.",
    # The files map makers save their own projects in: say which export to use.
    ".map": "If it is a save from Azgaar's Fantasy Map Generator, open it there, "
            "choose Export, then Export to JSON (Full), and bring that file here: "
            "it carries the towns, states, rivers and roads too.",
    ".wonderdraft_map": "That is a Wonderdraft project. In Wonderdraft choose "
                        "Export and save the map as a PNG, then bring the PNG here.",
    ".r16": "Save the heights as a 16-bit PNG or TIFF.",
    ".raw": "Save the heights as a 16-bit PNG or TIFF.",
    ".exr": "Save the heights as a 16-bit PNG or a 32-bit TIFF.",
    ".hgt": "Convert the elevation tile to a GeoTIFF first.",
    ".kml": "Export the layer as GeoJSON or a shapefile first.",
    ".kmz": "Export the layer as GeoJSON or a shapefile first.",
    ".gpkg": "Export the layer as GeoJSON or a shapefile first.",
    ".dbf": "It holds a shapefile's names. Choose the .shp together with it.",
    ".shx": "It is a shapefile's index. Choose the .shp, with its .dbf and .prj.",
    ".prj": "It says where a shapefile lies. Choose the .shp together with it.",
    ".xcf": "Export the map from GIMP as a PNG first.",
    ".kra": "Export the map from Krita as a PNG first.",
}


def unreadable_image_message(exc: BaseException, extension: str = "") -> str:
    """Plain words for a picture the decoder refused.

    The decoder's own message names a byte stream at a memory address, or a
    truncated read, which tells a map-maker nothing they can act on. Our own
    refusals (too many pixels, a bad heightmap scale) are already written for
    people and pass through as they are.
    """
    text = str(exc)
    lowered = text.lower()
    advice = _UNREADABLE_BY_EXTENSION.get(str(extension or "").lower(),
                                          "Save it as a PNG or JPEG and try again.")
    if "cannot identify image file" in lowered:
        return f"That file is not a picture CartoVox can read. {advice}"
    if "truncated" in lowered or "broken data stream" in lowered or "unexpected end" in lowered:
        return ("That picture ends early: the file is damaged or was not "
                f"copied completely. {advice}")
    if "decompression bomb" in lowered:
        return ("That image has too many pixels to decode safely; resize it "
                "below 80 megapixels first")
    if isinstance(exc, ValueError) and "object at 0x" not in text:
        return text
    return f"Could not read that picture. {advice}"


def _bounded_numeric(array: np.ndarray) -> Tuple[np.ndarray, List[int]]:
    """Bound a numeric preview before downstream float copies multiply RAM."""
    values = np.asarray(array, dtype=float)
    original_shape = [int(v) for v in values.shape]
    scale = min(
        1.0,
        MAX_WORKING_HEIGHT / max(values.shape[0], 1),
        MAX_WORKING_WIDTH / max(values.shape[1], 1),
    )
    if scale < 1.0:
        width = max(2, int(round(values.shape[1] * scale)))
        height = max(2, int(round(values.shape[0] * scale)))
        image = Image.fromarray(values.astype(np.float32), mode="F")
        values = np.asarray(image.resize(
            (width, height), Image.Resampling.BILINEAR), dtype=float)
    return values, original_shape

def _refuse_vast_grid(stream: Any) -> None:
    """Read a saved grid's own header and refuse one with more cells than the
    largest picture CartoVox reads: a few packed kilobytes can ask for more
    memory than any computer has."""
    try:
        version = np.lib.format.read_magic(stream)
        shape, _order, _dtype = (np.lib.format.read_array_header_1_0(stream) if version == (1, 0)
                                 else np.lib.format.read_array_header_2_0(stream))
    except Exception as exc:  # noqa: BLE001 - a damaged header is parsed as Python and fails in many ways
        raise ValueError(f"its header is damaged ({exc})") from exc
    if math.prod(shape) > MAX_SOURCE_PIXELS:
        raise ValueError(f"that grid has more cells than CartoVox can read "
                         f"({MAX_SOURCE_PIXELS / 1e6:,.0f} million)")


def _blank_cells(missing: Any, filled: int = 0, unit: str = "cell") -> str:
    """How the review says a grid's blank cells were read, or nothing."""
    sea = int(np.count_nonzero(missing) if isinstance(missing, np.ndarray) else missing) - filled
    words = lambda count: f"; {count:,} no-data {unit}{'' if count == 1 else 's'}"
    return ((words(sea) + " read as sea" if sea else "")
            + (words(filled) + " inside high ground filled from the heights around" if filled else ""))


#: A number grid saved as a TIFF without coordinates is heights in metres when
#: it crosses zero, or leaves cells blank, and spans at least this much. Greys
#: have no negative side and no blanks.
METRES_SPAN = 20.0


def _no_height(values: np.ndarray) -> np.ndarray:
    """The cells holding a sentinel for "no data" rather than a height."""
    return ~np.isfinite(values) | (np.abs(values) >= 20_000.0) | (values == -9999.0)


def _tiff_metres(picture: Any) -> Optional[Dict[str, Any]]:
    """A plain TIFF of signed or float heights as metres, or None for greys.

    Read as a picture, its lowest cell became black and its highest white,
    and the zero the file marks its coast with was thrown away for a guess.
    """
    if str(picture.mode) not in {"F", "I"}:
        return None
    lowest, highest, holes = np.inf, -np.inf, False
    for _top, band in picture.bands():
        values = np.asarray(band, dtype=np.float64)
        real = ~_no_height(values)
        holes = holes or bool(np.any(~real & ~(values >= 20_000.0)))
        values = values[real]
        if values.size:
            lowest, highest = min(lowest, float(values.min())), max(highest, float(values.max()))
    if not ((lowest < 0.0 or holes) and highest > 0.0 and highest - lowest >= METRES_SPAN):
        return None
    field = np.vstack([np.asarray(band, dtype=np.float32) for _top, band in picture.bands()])
    missing, filled = _no_height(field), 0
    if missing.any():
        from .terrain_interchange import sea_where_missing
        field, filled = sea_where_missing(field, missing)
    field, shape = _bounded_numeric(field)
    return {"kind": "elevation-metres", "field": field, "rgb": None, "shape": shape,
            "working_shape": [int(v) for v in field.shape],
            "units": "metres, from the heights stored in a TIFF"
                     + _blank_cells(missing, filled)}


def _bounded_heightmap(picture: Any, low: float, step: float) -> Tuple[np.ndarray, List[int]]:
    """``_bounded_numeric(low + greys * step)`` of a CartoVox heightmap PNG,
    read in bands: each band is turned into metres exactly as the whole was,
    then the one BILINEAR resize runs band-wise (world/import_picture.py)."""
    from .import_picture import resize_bands
    original_shape = [int(picture.height), int(picture.width)]
    scale = min(1.0, MAX_WORKING_HEIGHT / max(picture.height, 1),
                MAX_WORKING_WIDTH / max(picture.width, 1))

    def metres(band: Image.Image) -> Image.Image:
        values = low + np.asarray(band, dtype=np.float64) * step
        return Image.fromarray(values.astype(np.float32), mode="F")

    if scale >= 1.0:
        parts = [low + np.asarray(band, dtype=np.float64) * step
                 for _, band in picture.bands()]
        return np.asarray(np.concatenate(parts, axis=0), dtype=float), original_shape
    width = max(2, int(round(picture.width * scale)))
    height = max(2, int(round(picture.height * scale)))
    image = resize_bands(lambda rows: ((top, metres(band)) for top, band in picture.bands(rows)),
                         picture.size, "F", (width, height), Image.Resampling.BILINEAR,
                         band_rows=lambda multiple=1, **_: picture.band_rows(multiple, bytes_per_pixel=8))
    return np.asarray(image, dtype=float), original_shape


def _thumbnail_target(picture: Any) -> Tuple[int, int]:
    from .import_picture import thumbnail_size
    return thumbnail_size(picture.size, (MAX_WORKING_WIDTH, MAX_WORKING_HEIGHT)) or picture.size


def _scalar_thumbnail(picture: Any, categorical: bool) -> Image.Image:
    """A high-bit greyscale picture at working size, as ``thumbnail`` made it.

    Pillow cannot ``reduce`` a 16-bit greyscale, so a smooth read of one
    over twice the working size (a 16K heightmap) failed with "image has
    wrong mode". Those bands are widened to 32-bit integers first; every
    picture that read before reads exactly as before."""
    from .import_picture import resize_bands, thumbnail_size
    resample = Image.Resampling.NEAREST if categorical else Image.Resampling.BILINEAR
    gap = None if categorical else 2.0
    target = thumbnail_size(picture.size, (MAX_WORKING_WIDTH, MAX_WORKING_HEIGHT))
    if (target is not None and gap is not None and picture.mode.startswith("I;16")
            and (int(picture.width / target[0] / gap) > 1
                 or int(picture.height / target[1] / gap) > 1)):
        return resize_bands(
            lambda rows: ((top, band.convert("I")) for top, band in picture.bands(rows)),
            picture.size, "I", target, resample, reducing_gap=gap,
            band_rows=picture.band_rows)
    return picture.thumbnail((MAX_WORKING_WIDTH, MAX_WORKING_HEIGHT), resample,
                             reducing_gap=gap)


def _reprojected_words(found: Mapping[str, Any]) -> str:
    """How a source's units text says it was reprojected, or moved onto
    WGS 84 from another datum's longitude/latitude."""
    if not found.get("reprojected"):
        return f", moved from {found.get('label')} onto WGS 84"
    return f", reprojected from {found.get('label')} to longitude/latitude"


def _crs_record(found: Mapping[str, Any], *,
                reprojected: Optional[Mapping[str, Any]] = None,
                refused: str = "") -> Dict[str, Any]:
    """The source's coordinate system, for the review, when it has news.

    Nothing for a file already in WGS 84 longitude/latitude or one that
    names no system, so its review reads exactly as it always did.
    """
    if not (found.get("reprojected") or found.get("note") or refused):
        return {}
    record = {key: found[key] for key in ("label", "kind", "datum", "note", "reprojected",
                                          "shift")
              if key in found}
    if reprojected:
        record["grid"] = {"source_size": reprojected.get("source_size"),
                          "outside_footprint_pixels":
                              int(reprojected.get("outside_footprint_pixels") or 0)}
    if refused:
        record["refused"] = refused
    return {"crs": record}


def _is_source_path(data: Any) -> bool:
    return isinstance(data, (str, os.PathLike))


def _source_size(data: Any) -> int:
    return os.path.getsize(data) if _is_source_path(data) else len(data)


def _source_bytes(data: Any) -> bytes:
    """Read bytes only for small non-image formats (vectors, CSV, meshes)."""
    if _is_source_path(data):
        with open(data, "rb") as handle:
            return handle.read()
    return bytes(data)


#: The colour a picture's transparent sea is read as.
CLEAR_SEA = (70, 120, 190)
#: The lowest tone land keeps above a transparent sea.
CLEAR_SEA_LAND = 0.03


def _sunk_sea(tones: np.ndarray, clear: np.ndarray) -> np.ndarray:
    """A picture's tones with its transparent part at the very bottom.

    Land drawn in black would meet the water there, so it is lifted just clear
    of it, unless the picture has a black sea of its own inside the edge."""
    land = tones[~clear]
    if float(land.min()) < CLEAR_SEA_LAND and float((land <= CLEAR_SEA_LAND).mean()) < 0.04:
        tones = CLEAR_SEA_LAND + tones * (1.0 - CLEAR_SEA_LAND)
    return np.where(clear, 0.0, tones)


def _inside_clear_sea(source: Mapping[str, Any], alpha: np.ndarray) -> Optional[Dict[str, Any]]:
    """What the land of a picture with a transparent sea is drawn in: heights,
    or ground colours; None when it is a plain silhouette."""
    land = np.asarray(alpha) >= 0.5
    colours, tones = np.asarray(source["rgb"])[land], np.asarray(source["field"])[land]
    if float(np.ptp(colours, axis=1).mean()) < 0.03:
        histogram, _edges = np.histogram(tones, bins=32, range=(0.0, 1.0))
        bands = int((histogram > 0.005 * max(len(tones), 1)).sum())
        if bands <= 6:
            return None
        return {"kind": "heightfield", "confidence": 0.86, "reason": (
            f"The sea is transparent and the land is shaded in {bands} bands of grey, "
            "read as height."), "transparent_share": round(float(1.0 - land.mean()), 4)}
    inner = detect_kind({**source, "alpha": None})
    if inner["kind"] not in ("colour-map", "hypsometric-map"):
        return None
    return {**inner, "reason": "The sea is transparent. " + inner["reason"],
            "transparent_share": round(float(1.0 - land.mean()), 4)}


def read_source(data: bytes | os.PathLike[str], filename: str = "", *,
                max_source_bytes: int = MAX_SOURCE_BYTES,
                crop_frame: bool = True,
                categorical: bool = True) -> Dict[str, Any]:
    """Decode an uploaded file (Path on disk or raw bytes) into a normalised working field.

    Returns the field scaled to 0..1 for images, or metres for numeric data,
    with enough about the original to describe it honestly. A main picture
    supplies a coastline: keep real source pixels when bounding the review
    sheet, before its water line or palette is chosen. Continuous guide
    layers can request filtered samples with ``categorical=False``.
    """
    is_path = _is_source_path(data)
    if not data or (is_path and not os.path.isfile(data)):
        raise ValueError("No file was supplied")
    size = _source_size(data)
    if size <= 0:
        raise ValueError("No file was supplied")
    if size > max_source_bytes:
        raise ValueError(
            f"That file is larger than the {max_source_bytes // (1024*1024)} "
            "MB limit")

    extension = os.path.splitext(str(filename or (os.fspath(data) if is_path else "")))[1].lower()
    if extension in (".shp", ".zip"):
        from world.terrain_interchange import shapefile_field
        field, meta = shapefile_field(_source_bytes(data), filename)
        projection = meta.get("projection")
        found = meta.get("crs") or {}
        return {"kind": "numeric-grid", "field": field, "rgb": None,
                "shape": list(field.shape), "working_shape": list(field.shape),
                "shapefile": meta, "vector": "shapefile", **_crs_record(found),
                "units": ("land mask, from a shapefile of "
                          f"{meta['outlines']:,} outline"
                          f"{'' if meta['outlines'] == 1 else 's'}"
                          + (_reprojected_words(found) if found.get("reprojected")
                             else f" in {projection}" if projection else ""))}
    if extension in (".geojson", ".json", ".warmap", ".stl", ".obj"):
        from world.terrain_interchange import (azgaar_field, looks_like_azgaar,
                                               mesh_field)
        raw_vec = _source_bytes(data)
        if extension in (".stl", ".obj"):
            field = mesh_field(raw_vec, extension)
            return {"kind": "elevation-metres", "field": field,
                    "rgb": None, "shape": list(field.shape),
                    "working_shape": list(field.shape),
                    "units": "mesh source units (Z up; assumed metres)"}
        # A `.json` is two different files. Azgaar's Fantasy Map Generator
        # writes its whole world to one, and the coastline reader's refusal
        # ("Unsupported GeoJSON geometry") said nothing about the file the
        # author actually chose -- so the shape is checked before the read.
        document = None
        if extension in (".json", ".warmap"):
            try:
                document = json.loads(raw_vec)
            except RecursionError as exc:
                raise ValueError('That JSON document is nested too deeply.') from exc
            except (ValueError, UnicodeDecodeError):
                document = None
        from .merak_import import looks_like_merak, field as merak_field
        if extension == '.warmap' or looks_like_merak(document):
            field, meta = merak_field(raw_vec)
            return {"kind": "elevation-metres", "field": field, "rgb": None,
                    "shape": list(field.shape), "working_shape": list(field.shape),
                    "merak": meta, "units": "metres, from a Merak terrain document"}
        if document is not None and looks_like_azgaar(document):
            field, meta = azgaar_field(raw_vec)
            extent = meta.get("extent") or {}
            span = extent.get("longitude_span_deg")
            return {"kind": "elevation-metres", "field": field, "rgb": None,
                    "shape": list(field.shape),
                    "working_shape": list(field.shape),
                    "azgaar": meta,
                    "units": ("metres, from an Azgaar Fantasy Map Generator "
                              f"grid of {meta['cells'][0]}x{meta['cells'][1]} cells"
                              + (f" spanning {span:g} degrees of longitude"
                                 if span else ""))}
        from world.crs import CRSError
        from world.terrain_interchange import geojson_land
        try:
            field, meta = geojson_land(raw_vec)
        except CRSError:
            # The file is GeoJSON; what it is in is the whole problem.
            raise
        except ValueError as exc:
            if extension == ".json":
                raise ValueError(
                    "That .json is neither a GeoJSON coastline, Merak map nor an Azgaar "
                    "Fantasy Map Generator export. From Azgaar, use Save to "
                    f"machine or Export to JSON; the reader said: {exc}") from exc
            raise
        found = meta.get("crs") or {}
        return {"kind": "numeric-grid", "field": field, "rgb": None,
                "shape": list(field.shape), "working_shape": list(field.shape),
                "vector": "geojson", **_crs_record(found),
                "units": "land mask" + (_reprojected_words(found)
                                        if found.get("reprojected") or found.get("shift")
                                        else "")
                         + (f"; {meta['water']:,} water area{'' if meta['water'] == 1 else 's'} "
                            "in the file kept as water" if meta.get("water") else "")}
    if extension in (".npy", ".npz"):
        authored_land = None
        rebuild = None
        snapshot_plates = None
        world_reproduction = None
        try:
            if extension == ".npy":
                with (open(data, "rb") if is_path else io.BytesIO(data)) as stream:
                    if stream.read(6) == np.lib.format.MAGIC_PREFIX:
                        stream.seek(0)
                        _refuse_vast_grid(stream)
            loaded = np.load(data if is_path else io.BytesIO(data), allow_pickle=False)
            if isinstance(loaded, np.lib.npyio.NpzFile):
                for name in loaded.zip.namelist():
                    if name.endswith(".npy"):
                        with loaded.zip.open(name) as stream:
                            _refuse_vast_grid(stream)
                from .terrain_snapshot import read_metadata
                rebuild = read_metadata(loaded)
                if rebuild and 'cartovox_world' in loaded.files:
                    world = loaded['cartovox_world']
                    from .world_reproduction import MAX_BUNDLE
                    if world.ndim != 1 or world.dtype != np.uint8 or world.nbytes > MAX_BUNDLE:
                        raise ValueError('Invalid saved-world rebuild data')
                    world_reproduction = world.tobytes()
                if rebuild is not None and "plate_id" in loaded.files:
                    snapshot_plates = np.asarray(loaded["plate_id"]).copy()
                keys = [key for key in loaded.files
                        if key not in {'cartovox_world', 'cartovox_rebuild'}
                        if np.asarray(loaded[key]).ndim == 2]
                preferred = [key for key in (
                    "elevation", "height", "heightfield", "dem", "terrain")
                    if key in keys]
                candidates = preferred + [key for key in keys
                                           if key not in preferred]
                if not candidates:
                    raise ValueError("the archive contains no 2D numeric grid")
                array_key = candidates[0]
                array = np.asarray(loaded[array_key])
                if rebuild and (array_key != "elevation" or "authored_land" not in loaded.files):
                    raise ValueError("A rebuild map needs elevation and authored_land grids")
                if "authored_land" in loaded.files:
                    mask = loaded["authored_land"]
                    if mask.shape != array.shape or not np.isin(mask, (0, 1)).all():
                        loaded.close()
                        raise ValueError("Invalid authored land mask")
                    authored_land = np.asarray(mask, dtype=bool)
                    if rebuild and snapshot_plates is not None:
                        from .terrain_snapshot import plate_guide
                        plate_guide(snapshot_plates, authored_land)
                loaded.close()
            else:
                array_key, array = None, loaded
        except (OSError, ValueError, EOFError, NotImplementedError, zipfile.BadZipFile, zlib.error) as exc:
            raise ValueError(
                f"Could not read that {extension} file: {exc}") from exc
        array = np.asarray(array, dtype=float)
        if array.ndim != 2:
            raise ValueError("A numeric heightfield must be two-dimensional")
        missing, filled = np.isnan(array), 0
        if missing.all() or not np.isfinite(array[~missing]).all():
            raise ValueError("A numeric heightfield must be finite throughout")
        if missing.any():
            if rebuild is not None:
                raise ValueError("A numeric heightfield must be finite throughout")
            from .terrain_interchange import sea_where_missing
            array, filled = sea_where_missing(array, missing)
        if rebuild is not None and array.size > 16_777_216:
            raise ValueError("This rebuild map exceeds the supported saved-world grid limit")
        array, original_shape = _bounded_numeric(array)
        if authored_land is not None:
            authored_land = np.asarray(Image.fromarray(authored_land).resize(
                (array.shape[1], array.shape[0]), Image.Resampling.NEAREST), dtype=bool)
        return {"kind": "elevation-metres", "field": array, "rgb": None,
                "shape": original_shape,
                "working_shape": [int(v) for v in array.shape],
                "units": "metres" + _blank_cells(missing, filled), "array_key": array_key,
                **({"rebuild_snapshot": rebuild, "snapshot_plates": snapshot_plates, "world_reproduction": world_reproduction} if rebuild else {}),
                **({"authored_land": authored_land} if authored_land is not None else {})}

    if extension in (".csv", ".tsv", ".txt", ".asc"):
        try:
            text = _source_bytes(data).decode("utf-8-sig")
            nodata = None
            blank, filled = np.zeros(1, dtype=bool), 0
            if extension == ".asc":
                lines = text.splitlines()
                header = {}
                while lines and len(header) < 6:
                    parts = lines[0].strip().split(None, 1)
                    if len(parts) != 2 or parts[0].lower() not in {
                            "ncols", "nrows", "xllcorner", "yllcorner",
                            "xllcenter", "yllcenter", "cellsize", "nodata_value"}:
                        break
                    header[parts[0].lower()] = float(parts[1])
                    lines.pop(0)
                # The format's own default, for a header that names none.
                nodata = header.get("nodata_value", -9999.0)
                text = "\n".join(lines)
                delimiter = None
            else:
                delimiter = "," if extension == ".csv" else None
            array = np.genfromtxt(io.StringIO(text), delimiter=delimiter)
            array = np.asarray(array, dtype=float)
            if array.ndim != 2 or min(array.shape) < 2:
                raise ValueError("the file does not contain a 2D numeric grid")
            if nodata is not None:
                blank = np.isclose(array, nodata)
                if blank.any():
                    if not (~blank & np.isfinite(array)).any():
                        raise ValueError("the grid contains only NODATA cells")
                    from .terrain_interchange import sea_where_missing
                    array, filled = sea_where_missing(array, blank)
            if not np.isfinite(array).all():
                raise ValueError("the grid contains blank or non-numeric cells")
        except (UnicodeError, ValueError) as exc:
            raise ValueError(
                f"Could not read that {extension} numeric grid: {exc}") from exc
        array, original_shape = _bounded_numeric(array)
        return {"kind": "numeric-grid", "field": array, "rgb": None,
                "shape": original_shape,
                "working_shape": [int(v) for v in array.shape],
                "units": "numeric source units" + _blank_cells(blank, filled), "nodata_value": nodata}

    # A GeoTIFF is a TIFF that says where it sits and how big its pixels
    # are. Read as a picture -- which is where every `.tif` went -- a DEM
    # keeps only how bright each pixel looked and throws its metres away, so
    # the tags are checked first. A TIFF without them is still a picture and
    # still goes below.
    if extension in (".tif", ".tiff"):
        from world.crs import CRSError
        from world.terrain_interchange import geotiff_field, geotiff_reference
        try:
            from PIL import TiffImagePlugin
            # The tags are read without Pillow's 179-megapixel refusal: a
            # big picture TIFF goes on to the banded reader below, and only a
            # georeferenced one is read whole, under the whole-decode cap.
            with TiffImagePlugin.TiffImageFile(data if is_path else io.BytesIO(data)) as probe:
                reference = geotiff_reference(probe)
                if reference:
                    from .import_picture import (WHOLE_DECODE_PIXELS, PictureTooLarge,
                                                 too_large_message)
                    if probe.width * probe.height > WHOLE_DECODE_PIXELS:
                        raise PictureTooLarge(too_large_message(
                            probe.width, probe.height, WHOLE_DECODE_PIXELS))
                    field, meta = geotiff_field(probe)
        except CRSError:
            # Georeferenced, but the reprojection could not be made: read as
            # a picture it would be placed nowhere and say nothing.
            raise
        except ValueError as exc:
            if type(exc).__name__ == "PictureTooLarge":
                raise
            # A georeferenced colour image: a picture with coordinates, and
            # the image path below reads pictures.
            reference = None
        except (OSError, SyntaxError, IndexError, TypeError, KeyError, EOFError,
                struct.error):
            reference = None
        if reference:
            pixel = meta.get("pixel_size") or [0, 0]
            span = (f"{meta['size'][0] * pixel[0]:g} by "
                    f"{meta['size'][1] * pixel[1]:g} degrees"
                    if meta.get("degrees") else
                    f"{pixel[0]:g} by {pixel[1]:g} per pixel")
            found = meta.get("crs") or {}
            reprojected = meta.get("reprojected") or {}
            return {"kind": "elevation-metres", "field": field, "rgb": None,
                    "shape": [int(field.shape[0]), int(field.shape[1])],
                    "working_shape": [int(field.shape[0]), int(field.shape[1])],
                    "geotiff": meta,
                    **_crs_record(found, reprojected=reprojected,
                                  refused=meta.get("crs_refused") or ""),
                    "units": ("metres, from a georeferenced GeoTIFF spanning "
                              + span
                              + (_reprojected_words(found) if reprojected else "")
                              + _blank_cells(meta.get("nodata_pixels") or 0,
                                             meta.get("filled_pixels") or 0, "pixel")
                              + ("; its coordinate system cannot be reprojected "
                                 "yet, so it is read in its own grid"
                                 if meta.get("crs_refused") else ""))}

    # The picture is read in bands, never decoded whole (world/import_picture.py),
    # so a 16384x8192 map costs the working image and one band, not 512 MB.
    from .import_picture import open_picture, PictureTooLarge
    try:
        picture = open_picture(data)
    except PictureTooLarge:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(unreadable_image_message(exc, extension)) from exc
    try:
        shape = [int(picture.height), int(picture.width)]
        if picture.header_info.get("cartovox:heightmap"):
            try:
                scale = json.loads(picture.header_info["cartovox:heightmap"])
                low, step = float(scale["low_m"]), float(scale["metres_per_step"])
            except (KeyError, TypeError, ValueError, RecursionError) as exc:
                raise ValueError("Invalid CartoVox heightmap elevation scale") from exc
            if not np.isfinite([low, step]).all() or step < 0 or picture.mode not in {"L", "I", "I;16", "I;16B", "I;16L"}:
                raise ValueError("Invalid CartoVox heightmap elevation scale")
            values, original_shape = _bounded_heightmap(picture, low, step)
            # The lakes the world had, for the build to hold.
            from . import held_lakes
            return {"kind": "elevation-metres", "field": values, "rgb": None,
                    "shape": original_shape, "working_shape": list(values.shape),
                    "units": "metres, from the CartoVox PNG scale", "cartovox_heightmap": True,
                    "sheet": heightmap_sheet(scale),
                    **held_lakes.read_sheet(picture.header_info.get(held_lakes.KEY), original_shape,
                                            values.shape)}
        original_mode = str(picture.mode)
        if extension in (".tif", ".tiff"):
            measured = _tiff_metres(picture)
            if measured is not None:
                return measured
        if original_mode in {"I", "I;16", "I;16B", "I;16L", "F"}:
            transparent = picture.info.get("transparency")
            if isinstance(transparent, int):
                # A placed 16-bit foundation stores its coverage as PNG
                # transparency. Ignore that sample when stretching tones.
                from .terrain_import import scalar_height_samples_bands
                target = _thumbnail_target(picture)
                _, values, alpha = scalar_height_samples_bands(
                    picture, target, smooth=not categorical)
            else:
                scalar = _scalar_thumbnail(picture, categorical)
                values = np.asarray(scalar, dtype=np.float64)
                alpha = np.ones(values.shape, dtype=bool)
            finite = values[alpha & np.isfinite(values)]
            if not finite.size:
                raise ValueError("A heightmap must contain finite values")
            lo, hi = np.percentile(finite, [0.1, 99.9])
            values = np.where(np.isfinite(values), values, lo)
            luminance = np.clip(
                (values - lo) / max(float(hi - lo), 1e-12), 0.0, 1.0)
            luminance[~alpha] = 0.0
            rgb = np.repeat(luminance[..., None], 3, axis=2)
            return {
                "kind": "image", "field": luminance, "rgb": rgb,
                "alpha": alpha, "shape": shape,
                "working_shape": [int(v) for v in luminance.shape],
                "units": "0 to 1", "source_mode": original_mode,
                "source_precision": "high-bit-depth grayscale",
                # Where the stretch to 0..1 began and ended in the file's
                # own scale, so a heightmap read raw or in metres can be
                # read from its stored greys (_stored_tones).
                **({"tone_span": [float(lo) / 65535.0, float(hi) / 65535.0]}
                   if original_mode.startswith("I;16") else {}),
            }
        # Several map files combined into one picture (world/import_mosaic.py):
        # its transparency is "no section here", not a land silhouette.
        from .import_mosaic import read_marker
        mosaic = read_marker(picture.header_info)
        if categorical:
            image = picture.thumbnail((MAX_WORKING_WIDTH, MAX_WORKING_HEIGHT),
                                      Image.Resampling.NEAREST, reducing_gap=None)
        else:
            image = picture.thumbnail((MAX_WORKING_WIDTH, MAX_WORKING_HEIGHT),
                                      Image.Resampling.LANCZOS)
        working = picture.upright(image).convert("RGBA")
        if picture.orientation in {5, 6, 7, 8}:
            shape.reverse()
        from .outline_detection import map_content_bounds
        bounds = map_content_bounds(np.asarray(working)[..., :3])
        frame = None
        if bounds and np.asarray(working)[..., 3].min() == 255:
            left, top, right, bottom = bounds
            frame = {
                "bounds": [round(left * shape[1] / working.width),
                           round(top * shape[0] / working.height),
                           round(right * shape[1] / working.width),
                           round(bottom * shape[0] / working.height)],
                "applied": bool(crop_frame),
            }
            if crop_frame:
                working = working.crop(bounds)
        elif not bounds and np.asarray(working)[..., 3].min() == 255:
            # A photograph of a sheet of paper: the sheet is squared up
            # and the table around it left behind (world/drawn_outline.py).
            from .drawn_outline import prepare_photo
            photo = prepare_photo(np.asarray(working)[..., :3])
            if photo is not None:
                frame = _sheet_frame(photo, shape, working.size, crop_frame)
                if crop_frame:
                    working = Image.fromarray(photo["rgb"]).convert("RGBA")
        rgba = np.asarray(working, dtype=np.float32) / 255.0
        rgb = rgba[..., :3]
        alpha = rgba[..., 3]
        clear = alpha < 0.5
        if categorical and mosaic is None and clear.any() and not clear.all():
            # What a file stores under full transparency is arbitrary, often
            # white or black. It is the sea, so every reading sees a sea there.
            rgb = np.where(clear[..., None], np.float32(CLEAR_SEA) / 255.0, rgb)
    except PictureTooLarge:
        raise
    except (OSError, ValueError, SyntaxError) as exc:
        raise ValueError(unreadable_image_message(exc, extension)) from exc

    luminance =(rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587
                 + rgb[..., 2] * 0.114).astype(float)
    if categorical and mosaic is None and clear.any() and not clear.all():
        luminance = _sunk_sea(luminance, clear)
    return {"kind": "image", "field": luminance, "rgb": rgb,
            "alpha": alpha, "shape": shape,
            "working_shape": [int(v) for v in luminance.shape],
            "units": "0 to 1", "source_mode": original_mode,
            "frame": frame, **({"mosaic": mosaic} if mosaic else {})}


def _sheet_frame(photo: Mapping[str, Any], shape, working_size,
                 crop_frame: bool) -> Dict[str, Any]:
    """The frame record of a photographed sheet, in the upload's own pixels.

    ``homography`` maps an upload pixel to a fraction of the squared-up sheet,
    so a point read on the photograph (a name, a town) lands where it was
    written on the sheet generation receives.
    """
    sx, sy = shape[1] / working_size[0], shape[0] / working_size[1]
    corners = [[round(float(x) * sx, 1), round(float(y) * sy, 1)] for x, y in photo["corners"]]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    out_w, out_h = photo["size"]
    to_fraction = (np.diag([1.0 / out_w, 1.0 / out_h, 1.0]) @ np.asarray(photo["matrix"], float)
                   @ np.diag([1.0 / sx, 1.0 / sy, 1.0]))
    return {"bounds": [round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys))],
            "applied": bool(crop_frame), "kind": "sheet", "corners": corners,
            "homography": [[float(v) for v in row] for row in to_fraction],
            "holes": int(photo.get("holes") or 0)}


def _colour_complexity(rgb: np.ndarray) -> Tuple[float, int]:
    """Entropy and significant-colour count on a coarse RGB cube.

    A two-colour coastline mask and a fully illustrated political map can both
    be blue and white.  Luminance cannot tell them apart; colour complexity
    can, and it is cheap enough to report before a build.
    """
    buckets = np.clip((np.asarray(rgb) * 8).astype(np.int16), 0, 7)
    index = buckets[..., 0] * 64 + buckets[..., 1] * 8 + buckets[..., 2]
    histogram = np.bincount(index.ravel(), minlength=512).astype(float)
    share = histogram / max(float(histogram.sum()), 1.0)
    occupied = share[share > 0]
    entropy = float(-(occupied * np.log2(occupied)).sum())
    return entropy, int((share > 0.005).sum())


#: A flat colour filling this share of the land is a cover or a realm of its
#: own, not a border line or the blend along a coast.
LAND_COLOUR_SHARE = 0.03


#: How near a pixel lies to a flat fill once compression has speckled it, how
#: far apart two fills lie, and the share of the sheet the fills must cover.
FILL_RADIUS = 0.035
FILL_GAP = 0.12
FILL_SHARE = 0.90


def _speckled_fills(rgb: np.ndarray) -> Optional[np.ndarray]:
    """The flat colours of a map a JPEG or WebP has speckled, or None.

    The speckle is small steps of colour everywhere, which is also what a
    shaded relief map looks like. But its pixels stay in a few tight clusters
    far from each other, and a relief map's ramp fills the ground between:
    the clusters hold over 90% of the one and under 80% of the other."""
    step = max(1, max(np.shape(rgb)[:2]) // 512)
    pixels = np.asarray(rgb, dtype=np.float32)[::step, ::step].reshape(-1, 3)
    left = np.ones(len(pixels), dtype=bool)
    fills: List[np.ndarray] = []
    covered = 0
    while len(fills) < 12 and left.any():
        bins = np.floor(pixels[left] * 20).astype(np.int64) @ np.array([1024, 32, 1])
        values, counts = np.unique(bins, return_counts=True)
        if counts.max() < 0.005 * len(pixels):
            break
        centre = pixels[left][bins == values[counts.argmax()]].mean(axis=0)
        for _pass in range(2):
            near = np.linalg.norm(pixels - centre, axis=1) < FILL_RADIUS
            centre = pixels[near].mean(axis=0) if near.any() else centre
        distance = np.linalg.norm(pixels - centre, axis=1)
        fills.append(centre)
        covered += int((distance[left] < FILL_RADIUS).sum())
        left &= distance >= FILL_GAP
    return np.array(fills) if len(fills) >= 3 and covered >= FILL_SHARE * len(pixels) else None


def _flat_land_colours(rgb: np.ndarray) -> Optional[Dict[str, int]]:
    """How many flat colours the land of a map painted in a few holds, and
    how many of them are green ground and warm ground; None for a picture of
    many shades. Water, and lines of ink, are none of them.

    Pink, red, violet or a second blue on the land is a realm's fill, not
    ground: ``realms`` counts those, and a map that has any is political."""
    palette = _flat_palette(rgb)
    if palette is None:
        palette = _speckled_fills(rgb)
    if palette is None or len(palette) < 3:
        return None
    step = max(1, max(np.shape(rgb)[:2]) // 512)
    pixels = np.asarray(rgb)[::step, ::step].reshape(-1, 3)
    nearest = np.argmin(((pixels[:, None, :] - palette[None]) ** 2).sum(axis=2), axis=1)
    share = np.bincount(nearest, minlength=len(palette)) / max(len(nearest), 1)
    red, green, blue = palette[:, 0], palette[:, 1], palette[:, 2]
    land = ~((blue - red > 0.12) & (blue - green > 0.02)) & (palette.max(axis=1) > 0.2)
    land &= share >= LAND_COLOUR_SHARE * max(float(share[land].sum()), 1e-9)
    spread = np.ptp(palette, axis=1)
    hue = np.zeros(len(palette))
    for index in np.nonzero(spread > 0.1)[0]:
        hue[index] = colorsys.rgb_to_hsv(*(float(v) for v in palette[index]))[0] * 360.0
    realms = land & (spread > 0.1) & ((hue < 14.0) | (hue > 185.0))
    return {"colours": int(land.sum()), "realms": int(realms.sum()),
            "green": int((land & (green > red * 1.04) & (green > blue * 1.05)).sum()),
            "warm": int((land & (red > green * 1.08) & (green > blue * 1.04)).sum())}


def detect_kind(source: Mapping[str, Any]) -> Dict[str, Any]:
    """Say what this source looks like, and why.

    A silent guess is the thing that goes wrong. An inverted heightfield and
    a land-water mask look nothing alike once measured, so the measurement is
    reported alongside the verdict and the author can override it.
    """
    if source["kind"] in ("elevation-metres", "numeric-grid"):
        field = source["field"]
        unique = np.unique(field)
        if source["kind"] == "numeric-grid" and unique.size <= 4:
            return {
                "kind": "land-water",
                "confidence": 0.92,
                "reason": (
                    f"A numeric grid with {unique.size} distinct values, read "
                    "as an explicit land and water mask."),
                "range": [round(float(field.min()), 3),
                          round(float(field.max()), 3)],
            }
        return {
            "kind": "elevation-metres",
            "confidence": 1.0 if source["kind"] == "elevation-metres" else 0.8,
            "reason": (
                "A numeric array, read as metres."
                if source["kind"] == "elevation-metres" else
                "A continuous numeric grid, provisionally read as elevation; "
                "confirm its units and sea level in the preview."),
            "range": [round(float(field.min()), 1), round(float(field.max()), 1)],
        }

    rgb = source["rgb"]
    field = source["field"]
    # A combined picture's transparency is where no section reached; its
    # kind comes from the sections' own colours.
    alpha = None if source.get("mosaic") else source.get("alpha")
    transparent_share = float(np.mean(alpha < 0.5)) if alpha is not None else 0.0
    opaque_share = float(np.mean(alpha >= 0.5)) if alpha is not None else 1.0
    if transparent_share < 0.01:
        # Pencil or ink lines on one colour of paper: land and sea are the
        # same colour, so the reading has to come from the drawn lines.
        from .drawn_outline import drawn_evidence, sheets_evidence
        sheet = source.get("frame") or {}
        pixels = np.clip(np.asarray(rgb) * 255, 0, 255).astype(np.uint8)
        gaps = mosaic_gaps(source, pixels.shape[:2])
        if gaps is not None:
            # Several files combined: each sheet judged on its own, and
            # where no file reached (a photographed sheet's table, too) is
            # part of none of them.
            evidence = sheets_evidence(pixels, gaps, photographed=mosaic_photographed(source))
        else:
            evidence = drawn_evidence(
                pixels, photographed=sheet.get("kind") == "sheet" and bool(sheet.get("applied")))
        if evidence["drawn"]:
            several = int(evidence.get("sheets") or 0)
            return {
                "kind": "land-water",
                "reading": "drawn-outline",
                "reading_label": "Drawn outline map (pencil or ink lines on paper)",
                "confidence": 0.7,
                "reason": (
                    (f"{several} sheets of paper, each read on its own. " if several > 1 else "")
                    + "Lines drawn on plain paper: land and sea are the same paper, so "
                    "the coast is the drawn line. Land is what the coasts enclose, "
                    "judged by the names and borders drawn inside it. Zoom & inspect "
                    "to swap any region between land and sea."),
                "plain_paper_share": evidence["plain_share"],
                "ink_share": evidence["ink_share"],
                **({"sheets": several} if gaps is not None else {}),
            }
    if transparent_share >= 0.01 and opaque_share >= 0.01:
        shaded = _inside_clear_sea(source, alpha)
        if shaded is not None:
            return shaded
        return {
            "kind": "transparent-mask",
            "confidence": 0.98,
            "reason": (
                f"Transparency outlines {opaque_share * 100:.0f}% of the "
                "canvas, read as the supplied land silhouette."),
            "transparent_share": round(transparent_share, 4),
        }
    saturation = float(np.mean(rgb.max(axis=2) - rgb.min(axis=2)))
    # Mean saturation misses muted maps and coloured land on a neutral sea:
    # paper/sea texture then looks like continuous height even though the
    # shared Auto coastline reader recognises substantial colour regions.
    # Match that reader's 18/255 chroma evidence, requiring it across at
    # least a fifth of the sheet; isolated labels/compression tints cannot
    # change a grayscale heightmap into a colour-map interpretation. Also
    # require both additive and intensity-normalised chroma variation, so
    # continuous height with a uniform additive or scaled tint stays height.
    chromatic_share = float(np.mean(np.ptp(rgb, axis=2) > 18 / 255))
    chroma_spread = 0.0
    relative_chroma_spread = 0.0
    if saturation <= 0.12 and chromatic_share > 0.20:
        sample = rgb[::max(1, rgb.shape[0] // 256), ::max(1, rgb.shape[1] // 512)]
        intensity = sample.mean(axis=2, keepdims=True)
        chroma = sample - intensity
        low, high = np.percentile(chroma.reshape(-1, 3), [10, 90], axis=0)
        chroma_spread = float(np.linalg.norm(high - low))
        relative = chroma / np.maximum(intensity, 1 / 255)
        low, high = np.percentile(relative.reshape(-1, 3), [10, 90], axis=0)
        relative_chroma_spread = float(np.linalg.norm(high - low))
    muted_colour = (chromatic_share > 0.20 and chroma_spread > 12 / 255
                    and relative_chroma_spread > 12 / 255)
    blue_water = float(np.mean(((rgb[..., 2] - rgb[..., 0]) > 0.12)
                               & ((rgb[..., 2] - rgb[..., 1]) > 0.02)))
    whiteness = float(np.mean(
        ((rgb.max(axis=2) - rgb.min(axis=2)) < 0.13) & (field > 0.72)))
    histogram, _edges = np.histogram(field, bins=32, range=(0.0, 1.0))
    share = histogram / max(histogram.sum(), 1)
    # A drawn map lives in a few flat colours; a heightfield is continuous.
    # Peaks count the tones that each hold a large share; a heightfield
    # spread evenly over its range has none, so the tones it occupies at
    # all are what tell it from a mask (a mask's anti-aliased edge leaves
    # only a trace in the bins between its two tones).
    peaks = int((share > 0.08).sum())
    occupied = int((share > 0.005).sum())
    colour_entropy, significant_colours = _colour_complexity(rgb)
    green_land = float(np.mean(
        (rgb[..., 1] > rgb[..., 0] * 1.04)
        & (rgb[..., 1] > rgb[..., 2] * 1.05)))
    warm_relief = float(np.mean(
        (rgb[..., 0] > rgb[..., 1] * 1.08)
        & (rgb[..., 1] > rgb[..., 2] * 1.04)))
    horizontal_change = np.sqrt(np.sum(np.diff(rgb, axis=1) ** 2, axis=2))
    vertical_change = np.sqrt(np.sum(np.diff(rgb, axis=0) ** 2, axis=2))
    smooth_colour_steps = max(
        float(np.mean((horizontal_change > 0.001)
                      & (horizontal_change < 0.20))),
        float(np.mean((vertical_change > 0.001)
                      & (vertical_change < 0.20))),
    )
    hard_colour_edges = float(
        (np.mean(horizontal_change > 0.25)
         + np.mean(vertical_change > 0.25)) / 2.0)

    relief_continuity = smooth_colour_steps > 0.04 or (
        colour_entropy > 1.8 and hard_colour_edges < 0.02)
    if (blue_water > 0.02 and green_land > 0.025 and warm_relief > 0.012
            and relief_continuity and _speckled_fills(rgb) is None):
        return {
            "kind": "hypsometric-map",
            "confidence": 0.72,
            "reason": (
                "Blue water plus green lowlands and warm/brown highlands read "
                "as a hypsometric or physical-relief map. Check both the "
                "coastline and inferred elevation."),
            "blue_water_share": round(blue_water, 4),
            "green_lowland_share": round(green_land, 4),
            "warm_highland_share": round(warm_relief, 4),
            "smooth_colour_step_share": round(smooth_colour_steps, 4),
            "hard_colour_edge_share": round(hard_colour_edges, 4),
            "colour_entropy": round(colour_entropy, 3),
            "significant_colours": significant_colours,
        }

    if saturation > 0.12 and blue_water > 0.02:
        confidence = min(1.0, 0.55 + blue_water * 2.0 + saturation)
        painted = _flat_land_colours(rgb)
        political = bool(painted) and painted["realms"] * 2 >= painted["colours"]
        if (colour_entropy > 1.8 or significant_colours > 6) and not political:
            return {
                "kind": "colour-map",
                "confidence": round(confidence, 3),
                "reason": (
                    f"A finished colour map with {significant_colours} major "
                    "colour families. CartoVox will infer the ocean palette and "
                    "ignore political fills, labels and drawn detail."),
                "saturation": round(saturation, 3),
                "blue_water_share": round(blue_water, 4),
                "colour_entropy": round(colour_entropy, 3),
                "significant_colours": significant_colours,
            }
        if painted and not painted["realms"] and (painted["colours"] >= 3 or painted["green"] and painted["warm"]):
            # Forest, desert and mountains filled in with a paint bucket: few
            # colours, but the land is more than one of them, so they are read.
            return {
                "kind": "colour-map",
                "confidence": round(confidence, 3),
                "reason": (
                    f"A map painted in flat colours, {painted['colours']} of them on "
                    "land. The coastline comes from the water colour and the land "
                    "colours are read as ground cover."),
                "saturation": round(saturation, 3),
                "blue_water_share": round(blue_water, 4),
                "colour_entropy": round(colour_entropy, 3),
                "significant_colours": significant_colours,
            }
        return {
            "kind": "land-water",
            "confidence": round(confidence, 3),
            "reason": (f"Coloured, with {blue_water * 100:.0f}% of it reading "
                       "as water. Treated as a land and water mask."),
            "saturation": round(saturation, 3),
            "blue_water_share": round(blue_water, 4),
            "white_share": round(whiteness, 4),
            "colour_entropy": round(colour_entropy, 3),
            "significant_colours": significant_colours,
        }
    if saturation > 0.12 or muted_colour:
        return {
            "kind": "colour-map",
            "confidence": 0.55,
            "reason": (
                (f"A complex illustrated map with {significant_colours} major "
                 "colour families, but no strong blue-water convention. "
                 if saturation > 0.12 else
                 f"Muted colour regions cover {chromatic_share:.0%} of the sheet; "
                 "their shading is read as map colour rather than terrain height. ")
                + "CartoVox will start from the dominant edge colour; check the preview."),
            "saturation": round(saturation, 3),
            "chromatic_share": round(chromatic_share, 4),
            "chroma_spread": round(chroma_spread, 4),
            "relative_chroma_spread": round(relative_chroma_spread, 4),
            "blue_water_share": round(blue_water, 4),
            "colour_entropy": round(colour_entropy, 3),
            "significant_colours": significant_colours,
        }
    if peaks <= 3 and occupied <= 6 and saturation < 0.06:
        return {
            "kind": "land-water",
            "confidence": 0.5,
            "reason": (f"Nearly greyscale but only {peaks} tones carry the "
                       "image, so it reads as a flat mask rather than a "
                       "surface."),
            "saturation": round(saturation, 3),
        }
    return {
        "kind": "heightfield",
        "confidence": round(min(1.0, 0.5 + (max(peaks, occupied // 3) / 12.0)), 3),
        "reason": (f"Continuous tone across {max(peaks, occupied)} bands, read as height."),
        "saturation": round(saturation, 3),
    }


# ---------------------------------------------------------------------------
# Cleaning
# ---------------------------------------------------------------------------

def _blur(field: np.ndarray, radius: int) -> np.ndarray:
    """Separable box blur, wrapping in longitude and edging at the poles."""
    radius = max(0, int(radius))
    if radius < 1:
        return field
    window = 2 * radius + 1
    out = np.asarray(field, dtype=float)
    padded = np.pad(out, ((radius, radius), (0, 0)), mode="edge")
    out = sum(padded[i:i + out.shape[0], :] for i in range(window)) / window
    padded = np.pad(out, ((0, 0), (radius, radius)), mode="wrap")
    return sum(padded[:, i:i + out.shape[1]] for i in range(window)) / window


def remove_ink(rgb: np.ndarray, field: np.ndarray, *,
               darkness: float = 0.28,
               saturation: float = 0.16) -> Dict[str, Any]:
    """Lift label and border ink out of a coloured map.

    Printed maps carry text and boundary lines in near-neutral dark ink laid
    over the colour beneath. Left in place that ink becomes terrain — a
    caption reads as a mountain range, a border as a trench. The ink is found
    by darkness and low saturation, then filled from the colour around it, so
    what is left is the map without its writing.
    """
    rgb = np.asarray(rgb, dtype=float)
    field = np.asarray(field, dtype=float)
    neutral = (rgb.max(axis=2) - rgb.min(axis=2)) < saturation
    ink = neutral & (field < darkness)
    share = float(ink.mean())
    if not ink.any():
        return {"field": field, "rgb": rgb, "removed_share": 0.0,
                "mask": ink}

    # Fill from the surroundings: repeated blur of the un-inked field, kept
    # only where the ink was. Cheap, and it borrows the local colour rather
    # than inventing a value.
    filled = np.where(ink, np.nan, field)
    working = np.where(ink, float(np.nanmedian(filled)), field)
    for _ in range(6):
        smoothed = _blur(working, 2)
        working = np.where(ink, smoothed, field)
    colour = np.asarray(rgb, dtype=float).copy()
    for channel in range(3):
        plane = colour[..., channel]
        replacement = np.where(ink, float(np.median(plane[~ink])), plane)
        for _ in range(6):
            replacement = np.where(ink, _blur(replacement, 2), plane)
        colour[..., channel] = replacement
    return {"field": working, "rgb": colour,
            "removed_share": round(share, 5), "mask": ink}


def _sheet_components(mask: np.ndarray) -> Dict[str, np.ndarray]:
    """The four-connected pieces of ``mask``, longitude wrapping, as arrays.

    The same pieces ``analysis.label_components`` finds on a sheet-sized
    grid, read in one compiled pass. The cleanups below asked that flood
    fill for every piece's cell list and then cleared each piece with a
    whole-sheet comparison, so their time grew with the number of islands
    times the size of the sheet: a tester's map of some nine hundred specks
    and three hundred islands spent seconds there on every reading, and
    again when the build prepared it.

    ``labels`` numbers the pieces from 1 in the order the sheet is read (0
    is outside the mask); each per-piece array is indexed by that number,
    with index 0 unused.
    """
    import cv2

    inside = np.ascontiguousarray(mask, dtype=np.uint8)
    height, width = inside.shape
    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(
        inside, connectivity=4, ltype=cv2.CV_32S)
    top = stats[:, cv2.CC_STAT_TOP].astype(np.int64)
    left = stats[:, cv2.CC_STAT_LEFT].astype(np.int64)
    bottom = top + stats[:, cv2.CC_STAT_HEIGHT] - 1
    right = left + stats[:, cv2.CC_STAT_WIDTH] - 1
    cells = stats[:, cv2.CC_STAT_AREA].astype(np.int64)
    # A piece crossing the seam is one piece: join the labels either side
    # of it, row by row, each into the smaller (earlier read) number.
    parent = np.arange(count)

    def root(label: int) -> int:
        while parent[label] != label:
            parent[label] = parent[parent[label]]
            label = parent[label]
        return int(label)

    seam = np.flatnonzero(inside[:, 0] & inside[:, -1])
    touched = set()
    for row in seam.tolist():
        a, b = root(int(labels[row, 0])), root(int(labels[row, -1]))
        touched.update((int(labels[row, 0]), int(labels[row, -1])))
        if a != b:
            parent[max(a, b)] = min(a, b)
    roots = parent.astype(np.int64)
    for label in touched:
        roots[label] = root(label)
    # Renumbered 1.. in reading order; the outside stays 0.
    kept, number = np.unique(roots, return_inverse=True)
    number = number.astype(np.int32)
    total = len(kept)
    joined = {
        "cells": np.bincount(number, weights=cells, minlength=total).astype(np.int64),
        "top": np.full(total, height, dtype=np.int64),
        "bottom": np.full(total, -1, dtype=np.int64),
        "left": np.full(total, width, dtype=np.int64),
        "right": np.full(total, -1, dtype=np.int64),
    }
    np.minimum.at(joined["top"], number, top)
    np.maximum.at(joined["bottom"], number, bottom)
    np.minimum.at(joined["left"], number, left)
    np.maximum.at(joined["right"], number, right)
    for name in joined:
        joined[name][0] = 0
    joined["labels"] = number[labels]
    joined["count"] = np.int64(total - 1)
    return joined


def _clear_pieces(out: np.ndarray, labels: np.ndarray, chosen: np.ndarray,
                  value: bool) -> None:
    """Set every cell of the chosen pieces to ``value``, in one pass."""
    chosen = np.asarray(chosen, dtype=bool).copy()
    chosen[0] = False
    if chosen.any():
        out[chosen[labels]] = value


def _despeckle(mask: np.ndarray, min_cells: int) -> Tuple[np.ndarray, int]:
    """Drop islands and lakes below `min_cells`, both ways round."""
    removed = 0
    out = np.asarray(mask, dtype=bool).copy()
    for value in (True, False):
        pieces = _sheet_components(out == value)
        small = (pieces["cells"] > 0) & (pieces["cells"] < min_cells)
        _clear_pieces(out, pieces["labels"], small, not value)
        removed += int(small[1:].sum())
    return out, removed


def _remove_label_marks(mask: np.ndarray) -> Tuple[np.ndarray, int]:
    """Drop map lettering that was read as land.

    A finished map carries names in open water -- "ITHOS" across a strait,
    "ELANDRIS" under a coast -- and a colour reading takes their strokes for
    islets. Lettering has a shape islets do not: a row of small marks of the
    same height sitting on one baseline, or a single short wide block where
    the letters merged. Both are removed; a lone round islet, a cluster of
    islets at different heights, and anything the size of a real island are
    left alone.
    """
    from .sphere import Grid

    out = np.asarray(mask, dtype=bool).copy()
    height, width = out.shape
    pieces = _sheet_components(out)
    limit = max(64, int(out.size * 0.0006))
    cells = pieces["cells"]
    h_all = pieces["bottom"] - pieces["top"] + 1
    candidates = np.flatnonzero((cells > 0) & (cells <= limit) & (h_all <= 6))
    # Pieces whose marks tie on row and left edge keep the order they had
    # when they came largest-first from the grid's flood fill: by measured
    # area, then the order the sheet is read.
    area_km2 = np.zeros(len(cells))
    if len(candidates):
        row_area = Grid(width, height, 6100.0, drawing=True).cell_area_km2[:, 0]
        rows, cols = np.nonzero(out)
        area_km2 = np.bincount(pieces["labels"][rows, cols], weights=row_area[rows],
                               minlength=len(cells))
    glyphs = []
    for piece in candidates.tolist():
        h = int(h_all[piece])
        w = int(pieces["right"][piece] - pieces["left"][piece] + 1)
        glyphs.append({"id": piece, "n": int(cells[piece]), "h": h, "w": w,
                       "fill": int(cells[piece]) / float(w * h),
                       "centre": (int(pieces["top"][piece]) + int(pieces["bottom"][piece])) / 2.0,
                       "left": int(pieces["left"][piece]), "right": int(pieces["right"][piece]),
                       "area": float(area_km2[piece])})
    doomed = set()
    # A single word whose letters merged: short, wide, solid.
    for g in glyphs:
        if g["h"] <= 5 and g["w"] >= 9 and g["w"] >= 2.0 * g["h"] and g["fill"] >= 0.6:
            doomed.add(g["id"])
    # A row of marks on one baseline with matching heights. The marks are
    # in row order, so the search for a mark's neighbours stops at the first
    # one more than a row and a half below it: on a sheet of thousands of
    # specks, asking every later speck made this the slowest part of a
    # reading.
    glyphs.sort(key=lambda g: (g["centre"], g["left"], -g["area"], g["id"]))
    used = set()
    for index, g in enumerate(glyphs):
        if g["id"] in used:
            continue
        row = [g]
        reach = g["right"]
        tallest = shortest = g["h"]
        for other in glyphs[index + 1:]:
            if other["centre"] - g["centre"] > 1.5:
                break
            if other["id"] in used:
                continue
            gap = other["left"] - reach
            high, low = max(tallest, other["h"]), min(shortest, other["h"])
            if 0 <= gap <= 2.5 * high and high <= 1.6 * low:
                row.append(other)
                reach = max(reach, other["right"])
                tallest, shortest = high, low
        if len(row) >= 3:
            for item in row:
                doomed.add(item["id"])
                used.add(item["id"])
    chosen = np.zeros(len(cells), dtype=bool)
    chosen[list(doomed)] = True
    _clear_pieces(out, pieces["labels"], chosen, False)
    return out, len(doomed)


def _remove_thin_land_artifacts(mask: np.ndarray,
                                min_length: int = 12) -> Tuple[np.ndarray, int]:
    """Remove long pen strokes in the ocean without deleting round islands.

    A scale bar or graticule can contain hundreds of pixels and therefore is
    not a "speck". Its component is nevertheless only a few pixels thick. The
    cleanup option treats that geometry as cartographic ink; authors can turn
    the option off when a deliberately needle-thin island matters more.
    """
    out = np.asarray(mask, dtype=bool).copy()
    pieces = _sheet_components(out)
    cells = pieces["cells"]
    cell_limit = max(64, int(out.size * 0.004))
    y_span = pieces["bottom"] - pieces["top"] + 1
    x_span = pieces["right"] - pieces["left"] + 1
    longest = np.maximum(y_span, x_span)
    average_thickness = cells / np.maximum(longest.astype(float), 1.0)
    # A component touching both longitude edges may be a real seam-crossing
    # island whose naive bounding box looks long and thin.
    crosses_seam = (pieces["left"] == 0) & (pieces["right"] == out.shape[1] - 1)
    thin = ((cells > 0) & (cells <= cell_limit) & ~crosses_seam
            & (longest >= min_length) & (average_thickness <= 8.0))
    _clear_pieces(out, pieces["labels"], thin, False)
    return out, int(thin[1:].sum())


def apply_operations(source: Mapping[str, Any],
                     operations: Sequence[Mapping[str, Any]]
                     ) -> Dict[str, Any]:
    """Apply cleanup steps in order, reporting what each one did."""
    field = np.asarray(source["field"], dtype=float).copy()
    rgb = source.get("rgb")
    alpha = source.get("alpha")
    authored_land = source.get("authored_land")
    # A CartoVox heightmap's own lakes (world/held_lakes.py SHEET).
    held = {name: source[name] for name in ("lakes", "lakes_fresh") if source.get(name) is not None}
    applied: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []

    for step in operations or []:
        name = str((step or {}).get("op") or "").strip().lower()
        if name not in OPERATIONS:
            rejected.append({"op": name or "(unnamed)",
                             "reason": "not a cleanup this workshop performs"})
            continue
        if name == "despeckle" and source.get("vector"):
            rejected.append({"op": name, "reason": VECTOR_OUTLINES_KEPT})
            continue
        try:
            if name == "invert":
                span = float(field.max() - field.min())
                field = float(field.max()) - field + float(field.min()) \
                    if span > 0 else field
                if authored_land is not None:
                    authored_land = ~authored_land
                held = {}  # Their hollows are hills now.
                applied.append({"op": name})
            elif name == "white_sea":
                from .import_white_sea import apply as sink_white_sea
                field = sink_white_sea(field)
                applied.append({"op": name})
            elif name == "threshold":
                at = float(step.get("at", 0.5))
                field = np.where(field >= at, 1.0, 0.0)
                authored_land = None  # This explicit rereading replaces the saved coastline.
                held = {}
                applied.append({"op": name, "at": at})
            elif name == "crop":
                top = max(0, int(step.get("top", 0)))
                left = max(0, int(step.get("left", 0)))
                bottom = min(field.shape[0], int(step.get(
                    "bottom", field.shape[0])))
                right = min(field.shape[1], int(step.get(
                    "right", field.shape[1])))
                if bottom - top < 2 or right - left < 2:
                    raise ValueError("the crop leaves nothing behind")
                field = field[top:bottom, left:right]
                if authored_land is not None:
                    authored_land = authored_land[top:bottom, left:right]
                held = {name: grid[top:bottom, left:right] for name, grid in held.items()}
                if rgb is not None:
                    rgb = rgb[top:bottom, left:right]
                if alpha is not None:
                    alpha = alpha[top:bottom, left:right]
                applied.append({"op": name, "shape": list(field.shape)})
            elif name == "rotate":
                turns = int(step.get("quarter_turns", 1)) % 4
                field = np.rot90(field, turns)
                if authored_land is not None:
                    authored_land = np.rot90(authored_land, turns)
                held = {name: np.rot90(grid, turns) for name, grid in held.items()}
                if rgb is not None:
                    rgb = np.rot90(rgb, turns)
                if alpha is not None:
                    alpha = np.rot90(alpha, turns)
                applied.append({"op": name, "quarter_turns": turns})
            elif name == "flip":
                axis = 0 if str(step.get("axis", "vertical")) == "vertical" else 1
                field = np.flip(field, axis=axis)
                if authored_land is not None:
                    authored_land = np.flip(authored_land, axis=axis)
                held = {name: np.flip(grid, axis=axis) for name, grid in held.items()}
                if rgb is not None:
                    rgb = np.flip(rgb, axis=axis)
                if alpha is not None:
                    alpha = np.flip(alpha, axis=axis)
                applied.append({"op": name, "axis": int(axis)})
            elif name == "roll":
                # Moving the seam, which is what an author wants when their
                # map is centred on a different meridian from CartoVox's.
                by = int(step.get("columns", 0))
                field = np.roll(field, by, axis=1)
                if authored_land is not None:
                    authored_land = np.roll(authored_land, by, axis=1)
                held = {name: np.roll(grid, by, axis=1) for name, grid in held.items()}
                if rgb is not None:
                    rgb = np.roll(rgb, by, axis=1)
                if alpha is not None:
                    alpha = np.roll(alpha, by, axis=1)
                applied.append({"op": name, "columns": by})
            elif name == "smooth":
                radius = int(step.get("radius", 1))
                field = _blur(field, radius)
                if radius > 0:
                    authored_land = None  # Smoothing asks the preview to read a changed surface.
                applied.append({"op": name, "radius": radius})
            elif name == "remove_ink":
                if rgb is None:
                    raise ValueError(
                        "there is no colour to tell ink from ground")
                outcome = remove_ink(
                    rgb, field,
                    darkness=float(step.get("darkness", 0.28)),
                    saturation=float(step.get("saturation", 0.16)))
                field = outcome["field"]
                rgb = outcome.get("rgb", rgb)
                applied.append({"op": name,
                                "removed_share": outcome["removed_share"]})
            elif name == "despeckle":
                # Deferred: it works on the land mask, which only exists once
                # a sea level is chosen, so it runs during the preview.
                applied.append({"op": name,
                                "min_cells": int(step.get("min_cells", 6))})
        except (TypeError, ValueError) as exc:
            rejected.append({"op": name, "reason": str(exc)})

    return {"field": field, "rgb": rgb, "alpha": alpha, "applied": applied,
            "source_precision": source.get("source_precision"),
            "rejected": rejected,
            **({"authored_land": authored_land} if authored_land is not None else {}),
            **held,
            **({"mosaic": source["mosaic"]} if source.get("mosaic") else {}),
            **({"vector": source["vector"]} if source.get("vector") else {})}


# ---------------------------------------------------------------------------
# The preview
# ---------------------------------------------------------------------------

def _resize(field: np.ndarray, width: int, height: int) -> np.ndarray:
    image = Image.fromarray(np.asarray(field, dtype=np.float32), mode="F")
    return np.asarray(image.resize((width, height), Image.BILINEAR),
                      dtype=float)


def _resize_rgb(rgb: Optional[np.ndarray], width: int,
                height: int) -> Optional[np.ndarray]:
    if rgb is None:
        return None
    image = Image.fromarray(
        np.clip(np.asarray(rgb) * 255.0, 0, 255).astype(np.uint8), mode="RGB")
    return np.asarray(image.resize((width, height), Image.Resampling.BILINEAR),
                      dtype=float) / 255.0


def _colour_map_land(rgb: np.ndarray, alpha: Optional[np.ndarray] = None,
                     ocean_sensitivity: float = 0.22
                     ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Use the same bounded colour reader as Draw your world."""
    from .outline_detection import segment_land
    pixels = np.clip(np.asarray(rgb) * 255, 0, 255).astype(np.uint8)
    opacity = None if alpha is None else np.clip(alpha * 255, 0, 255).astype(np.uint8)
    sensitivity = min(100, max(0, (float(ocean_sensitivity) - 0.08) * 250))
    land, details = segment_land(pixels, opacity, {
        "mode": "colour", "sensitivity": sensitivity, "min_area": 1})
    return land, {**details, "method": "shared coastline reader",
                  "ocean_sensitivity": round(float(ocean_sensitivity), 3)}


def _categorical_blue_white(cleaned: Mapping[str, Any]) -> bool:
    """A bounded flat-mask convention, not a general photograph classifier.

    A nearly pure white/blue silhouette can contain long, thin white islands.
    Colour-map ink removal must not erase them. Require opaque pixels and
    both plateaus across almost the entire sheet; tinted heights, political
    fills, alpha silhouettes and combined sheets keep their existing readers.
    """
    rgb = cleaned.get("rgb")
    if rgb is None or cleaned.get("mosaic") or cleaned.get("vector"):
        return False
    alpha = cleaned.get("alpha")
    if alpha is not None and not np.all(np.asarray(alpha) >= 1.0):
        return False
    rgb = np.asarray(rgb)
    white = (rgb.min(axis=2) > 0.90) & (np.ptp(rgb, axis=2) < 0.05)
    blue = (rgb[..., 0] < 0.15) & (rgb[..., 1] < 0.15) & (rgb[..., 2] > 0.70)
    return (float(white.mean()) >= 0.02 and float(blue.mean()) >= 0.02
            and float((white | blue).mean()) >= 0.95)


def _land_for_kind(cleaned: Mapping[str, Any], kind: str,
                   sea_level: float, ocean_sensitivity: float,
                   operations: Sequence[Mapping[str, Any]], *, auto_mask: bool = False
                   ) -> Tuple[np.ndarray, Dict[str, Any]]:
    if kind == "elevation-metres" and cleaned.get("authored_land") is not None:
        return np.asarray(cleaned["authored_land"], dtype=bool).copy(), {
            "method": "confirmed numeric land/water mask"}
    if cleaned.get("mosaic") and cleaned.get("alpha") is not None:
        # Several map files combined: the parts no file covers are read as
        # neither land nor sea here -- not land -- and placed or generated
        # later by `mosaic_known`. The readers see the sections' colours only.
        rgb = cleaned.get("rgb")
        gaps = None if rgb is None else mosaic_gaps(cleaned, np.shape(rgb)[:2])
        if gaps is not None and (kind == "contour-map" or kind == "land-water" and (
                auto_mask or np.mean(np.ptp(rgb, axis=2)) > 0.06
                or _drawn_sheet(rgb, gaps, mosaic_photographed(cleaned)))):
            # The coastline reader is told where the gaps are, so a sheet of
            # paper is read on its own, as a single photographed sheet is,
            # rather than the gaps' smeared colours joining every sheet's sea.
            land, details = _mosaic_sheet_land(cleaned, gaps, {"mode": "auto", "min_area": 1})
            if any((step or {}).get("op") == "invert" for step in operations or []):
                land = ~land
            return land & ~gaps, details
        land, details = _land_for_kind(
            {**cleaned, "mosaic": None, "alpha": None}, kind, sea_level,
            ocean_sensitivity, operations, auto_mask=auto_mask)
        return land & mosaic_known(cleaned, land.shape), details
    if kind in ("colour-map", "hypsometric-map"):
        land, diagnostics = _colour_map_land(
            cleaned.get("rgb"), cleaned.get("alpha"), ocean_sensitivity)
        alpha = cleaned.get("alpha")
        if alpha is not None and float(np.mean(np.asarray(alpha) < 0.5)) >= 0.01:
            # The transparency is the coastline; only blue inside it is water.
            from .outline_detection import _blue
            pixels = np.clip(np.asarray(cleaned["rgb"]) * 255, 0, 255).astype(np.uint8)
            land = (np.asarray(alpha) >= 0.5) & (land | ~_blue(pixels))
        # Inversion happens to luminance in apply_operations. A colour map is
        # classified from RGB instead, so apply that author choice here.
        if any(str((step or {}).get("op") or "") == "invert"
               for step in operations or []):
            land = ~land
        return land, diagnostics
    rgb = cleaned.get("rgb")
    if rgb is not None and (kind == "contour-map" or kind == "land-water" and (
            auto_mask or np.mean(np.ptp(rgb, axis=2)) > 0.06 or _drawn_sheet(rgb))):
        from .outline_detection import segment_land
        pixels = np.clip(rgb * 255, 0, 255).astype(np.uint8)
        categorical = kind == "land-water" and _categorical_blue_white(cleaned)
        land, details = segment_land(pixels, options={
            "mode": "auto", "min_area": 1, "cleanup": not categorical})
        if categorical and details.get("method") == "colour":
            details["categorical_coastline"] = True
            details["reading_label"] = "Flat blue and white coastline"
        if any((step or {}).get("op") == "invert" for step in operations or []):
            land = ~land
        return land, details
    if kind == "transparent-mask":
        alpha = cleaned.get("alpha")
        if alpha is None:
            raise ValueError(
                "A transparent-mask interpretation needs an image with alpha")
        land = np.asarray(alpha, dtype=float) >= 0.5
        if any(str((step or {}).get("op") or "") == "invert"
               for step in operations or []):
            land = ~land
        return land, {
            "method": "image transparency silhouette",
            "opaque_share": round(float(land.mean()), 4),
        }
    return _land_from(np.asarray(cleaned["field"], dtype=float),
                      kind, sea_level), {
        "method": ("brightness above sea level" if kind == "heightfield"
                   else "explicit land and water mask")}


def _drawn_sheet(rgb: np.ndarray, gaps: Optional[np.ndarray] = None,
                 photographed: bool = False) -> bool:
    """Is this pencil or ink lines on plain paper? (world/drawn_outline.py)

    ``gaps`` marks where a combined picture has no file; each sheet is then
    judged on its own."""
    from .drawn_outline import drawn_evidence, sheets_evidence
    pixels = np.clip(np.asarray(rgb) * 255, 0, 255).astype(np.uint8)
    if gaps is not None:
        return bool(sheets_evidence(pixels, gaps, photographed)["drawn"])
    return bool(drawn_evidence(pixels)["drawn"])


def reading_regions(cleaned: Mapping[str, Any], interpretation: Mapping[str, Any],
                    land: np.ndarray) -> np.ndarray:
    """The regions an author can swap between land and sea in the review.

    A drawn outline map is read region by region, so those regions are the
    ones offered; any other reading offers each landmass and each body of
    water. Numbered from 1, at the land mask's size.
    """
    from .drawn_outline import regions_from_mask
    land = np.asarray(land, dtype=bool)
    rgb = cleaned.get("rgb")
    gaps = None if rgb is None else mosaic_gaps(cleaned, np.shape(rgb)[:2])
    if (interpretation or {}).get("method") == "drawn-outline" and rgb is not None \
            and (gaps is not None or not cleaned.get("mosaic")):
        from .outline_detection import segment_land
        options = {"mode": "auto", "min_area": 1, "regions": True}
        if gaps is not None:
            # Several sheets combined: their regions, each sheet's numbered
            # on from the last, with none where no file reached.
            _land, details = _mosaic_sheet_land(cleaned, gaps, options)
        else:
            pixels = np.clip(np.asarray(rgb) * 255, 0, 255).astype(np.uint8)
            _land, details = segment_land(pixels, options=options)
        regions = details.get("_regions")
        if regions is not None:
            if regions.shape != land.shape:
                regions = np.asarray(Image.fromarray(regions.astype(np.int32), mode="I").resize(
                    (land.shape[1], land.shape[0]), Image.Resampling.NEAREST), dtype=np.int32)
            return regions
    return regions_from_mask(land)


def render_regions_data_url(regions: np.ndarray) -> str:
    """Region numbers as an RGB PNG (low byte red) the review decodes."""
    from .drawn_outline import encode_regions
    buffer = io.BytesIO()
    Image.fromarray(encode_regions(regions), mode="RGB").save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def mosaic_known(cleaned: Mapping[str, Any], shape) -> np.ndarray:
    """Where a combined picture has a section, at ``shape``; all True for
    any other picture (world/import_mosaic.py)."""
    alpha = cleaned.get("alpha")
    if not cleaned.get("mosaic") or alpha is None:
        return np.ones(tuple(shape), dtype=bool)
    known = np.asarray(alpha, dtype=float) >= 0.5
    if known.shape != tuple(shape):
        known = _resize(known.astype(float), int(shape[1]), int(shape[0])) >= 0.5
    return known


def mosaic_gaps(cleaned: Mapping[str, Any], shape) -> Optional[np.ndarray]:
    """Where a combined picture has no file, at ``shape``; None for any other
    picture or one the files cover entirely."""
    if not cleaned.get("mosaic") or cleaned.get("alpha") is None:
        return None
    known = mosaic_known(cleaned, shape)
    return None if known.all() or not known.any() else ~known


def mosaic_photographed(cleaned: Mapping[str, Any]) -> bool:
    """Whether a combined picture's files were photographed sheets of paper."""
    from .import_mosaic import photographed_sheets
    return photographed_sheets(cleaned.get("mosaic")) > 0


def _mosaic_sheet_land(cleaned: Mapping[str, Any], gaps: np.ndarray,
                       options: Mapping[str, Any]) -> Tuple[np.ndarray, Dict[str, Any]]:
    """The shared coastline reader on a combined picture, told that its gaps
    are where no file reached (outline_detection.segment_land ``gaps``)."""
    from .outline_detection import segment_land
    pixels = np.clip(np.asarray(cleaned["rgb"]) * 255, 0, 255).astype(np.uint8)
    alpha = np.where(gaps, 0, 255).astype(np.uint8)
    return segment_land(pixels, alpha, {**options, "gaps": True,
                                        "photographed": mosaic_photographed(cleaned)})


def mosaic_gaps_unknown(cleaned: Mapping[str, Any]) -> bool:
    """A combined picture whose uncovered parts the author left unknown."""
    marker = cleaned.get("mosaic") or {}
    return bool(marker) and marker.get("gaps", "unknown") == "unknown"


#: What to do with the rivers drawn on an imported map.
#:
#: `author`    -- keep them: the world is cut to carry the lines as drawn.
#: `generated` -- lift them out of the coastline, then let the simulation
#:                decide where water runs. The lines are still recorded, so
#:                the world can say how close its own rivers came to them.
#: `water`     -- they are not rivers. The blue stays water in the coastline,
#:                which is right for a map whose narrow blue is straits and
#:                fjords rather than a river system.
#: `auto`      -- not answered yet: the reading's own recommendation, which
#:                keeps the water as water unless the lines read as rivers
#:                someone drew (map_rivers.read_rivers, ``confidence``).
RIVER_MODES = ("author", "generated", "water")
DEFAULT_RIVER_MODE = "auto"


def river_mode(value: Any) -> str:
    """One of RIVER_MODES or "auto", from whatever the client or a recipe
    supplied. Anything unreadable is "auto": the reading decides, and on thin
    evidence it leaves the author's water alone."""
    if value is True:
        return "author"
    if value is False:
        return "water"
    text = str(value if value is not None else "").strip().lower()
    return text if text in RIVER_MODES else DEFAULT_RIVER_MODE


def read_map_rivers(cleaned: Mapping[str, Any], land: np.ndarray,
                    mode: Any = DEFAULT_RIVER_MODE, *, categorical: bool = False
                    ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """The rivers drawn on the sheet, and the coastline with them filled in.

    Returns the repaired land mask first, because that is the part every
    later step depends on, and it is the part both river modes share: a river
    left in the coastline is a sea-level inlet through the middle of the
    author's continent whether or not they want that river simulated.

    The sheet is read whatever the answer, so the review can show what
    keeping the rivers would change before anyone keeps them; "water" then
    leaves the coastline exactly as drawn. "auto" takes the reading's
    ``recommended_mode``; the answer used is ``mode``, the one asked ``chosen``.
    Keys starting with "_" are working rasters (see river_reading_public).
    """
    from . import map_rivers
    chosen = river_mode(mode)
    if cleaned.get("vector"):
        # A GeoJSON or shapefile draws its water exactly: a narrow inlet
        # between two polygons is a fjord the author drew, not a river to
        # fill in as land. Its rivers arrive as lines (drawn_canvas).
        return np.asarray(land, dtype=bool), {
            "mode": "water", "chosen": chosen, "enabled": False, "count": 0,
            "rivers": [], "found": 0,
            "reason": "A vector file's water is kept exactly as drawn."}
    reading = map_rivers.read_from_map(
        land, cleaned.get("rgb"), preserve_separate_banks=categorical)
    resolved = reading["recommended_mode"] if chosen == "auto" else chosen
    found = {"found": int(reading.get("count") or 0),
             "found_cells": int(reading.get("cells") or 0),
             "_river_mask": reading.get("river_mask"),
             "_found_rivers": reading.get("rivers") or []}
    if resolved == "water":
        measured = {key: value for key, value in map_rivers.json_safe(reading).items()
                    if key not in ("rivers", "count", "cells")}
        return np.asarray(land, dtype=bool), {
            **measured, **found, "mode": "water", "chosen": chosen,
            "enabled": False, "count": 0, "cells": 0, "rivers": []}
    return map_rivers.repaired_land(land, reading), {
        **map_rivers.json_safe(reading), **found, "mode": resolved,
        "chosen": chosen, "enabled": True, "forced": resolved == "author"}


def river_reading_public(reading: Mapping[str, Any]) -> Dict[str, Any]:
    """The river reading without its working rasters, for JSON and recipes."""
    return {key: value for key, value in reading.items()
            if not str(key).startswith("_")}


def river_change(land_as_drawn: np.ndarray, reading: Mapping[str, Any],
                 width: int, height: int) -> Optional[Dict[str, Any]]:
    """What keeping the read rivers does to the coastline, at the size the
    review counts landmasses at: the sheet share that turns from water to
    land and the landmasses before and after. None when nothing was read."""
    mask = reading.get("_river_mask")
    if mask is None or not np.asarray(mask).any():
        return None
    from .outline_detection import _resize_mask
    drawn = np.asarray(land_as_drawn, dtype=bool)
    kept = drawn | np.asarray(mask, dtype=bool)
    small_drawn, _ = _resize_mask(drawn, width, height)
    small_kept, _ = _resize_mask(kept, width, height)
    return {
        "filled_cells": int((kept & ~drawn).sum()),
        "land_share_points": round(float(kept.mean() - drawn.mean()) * 100.0, 2),
        "landmasses_as_drawn": _landmass_count(small_drawn),
        "landmasses_with_rivers": _landmass_count(small_kept),
    }


def _river_ambiguity_note(interpretation: Dict[str, Any],
                          reading: Mapping[str, Any]) -> None:
    if reading.get("ambiguous_water_cells"):
        note = ("Narrow blue water touches separate land bodies and could be "
                "an ocean channel, river loop or delta. It was kept as water; "
                "review the coastline or supply named river guides.")
        if not reading.get("count"):
            note += " No rivers were inferred from this image."
        interpretation.setdefault("warnings", []).append(note)


def preview(source: Mapping[str, Any],
            operations: Sequence[Mapping[str, Any]] = (),
            *, kind: str = "", sea_level: Optional[float] = None,
            ocean_sensitivity: float = 0.22,
            import_rivers: Any = DEFAULT_RIVER_MODE,
            width: int = PREVIEW_WIDTH,
            height: int = PREVIEW_HEIGHT,
            legend: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """What CartoVox would read from this file, before it builds anything.

    Reports the coastline it infers and the drainage that would run on it, so
    an inverted image or a mistaken sea level is caught here rather than
    several minutes into a world.
    """
    detected = detect_kind(source)
    resolved_kind = kind if kind in (
        "heightfield", "land-water", "colour-map", "elevation-metres",
        "transparent-mask", "hypsometric-map", "contour-map") \
        else detected["kind"]

    cleaned = apply_operations(source, operations)
    sea_level, sea_level_source = resolve_sea_level(
        cleaned, resolved_kind, sea_level)
    trace_land, interpretation, despeckled = _confirmed_land(
        cleaned, resolved_kind, sea_level, ocean_sensitivity, operations,
        auto_mask=kind in ("", "auto"), legend=legend)
    drawn_land = trace_land
    from .import_presets import suggest as suggest_style
    style_suggestion = (suggest_style(detected, cleaned.get("rgb"), drawn_land)
                        if not source.get("vector") else None)
    trace_land, river_reading = read_map_rivers(
        cleaned, trace_land, import_rivers,
        categorical=bool(interpretation.get("categorical_coastline")))
    _river_ambiguity_note(interpretation, river_reading)
    # What keeping the rivers changes, counted as the review counts, so the
    # choice can be judged before it is made.
    river_reading["change"] = river_change(drawn_land, river_reading, width, height)
    before_land, _before_diagnostics = _land_for_kind(
        source, resolved_kind, sea_level, ocean_sensitivity, (),
        auto_mask=kind in ("", "auto"))
    from .outline_detection import _resize_mask
    land, _ = _resize_mask(trace_land, width, height)
    before_land, _ = _resize_mask(before_land, width, height)
    cleaned = dict(cleaned)
    cleaned["field"] = _resize(cleaned["field"], width, height)
    cleaned["rgb"] = _resize_rgb(cleaned.get("rgb"), width, height)
    # Drainage on the surface the author would actually get. A coastline that
    # routes no water is usually a coastline read the wrong way round.
    elevation_field = cleaned["field"]
    if resolved_kind == "hypsometric-map":
        elevation_field = _hypsometric_field(cleaned.get("rgb"), land)
    elevation = _elevation_from(elevation_field, resolved_kind,
                                sea_level, land)
    drainage = _drainage(elevation, land)

    return {
        "schema_version": SCHEMA_VERSION,
        "detected": detected,
        "using_kind": resolved_kind,
        "sea_level": round(float(sea_level), 4),
        "sea_level_source": sea_level_source,
        "interpretation": interpretation,
        "shape": [height, width],
        "applied": cleaned["applied"],
        "rejected": cleaned["rejected"],
        "before": {
            "land_share": round(float(before_land.mean()), 4),
            "coastline_cells": int(_coast(before_land).sum()),
        },
        "after": {
            "land_share": round(float(land.mean()), 4),
            "coastline_cells": int(_coast(land).sum()),
            "specks_removed": despeckled,
            "landmasses": _landmass_count(land),
        },
        "drainage": drainage,
        "map_rivers": river_reading,
        # The reading preset this picture looks like (world/import_presets.py).
        "style_suggestion": style_suggestion,
        "land_mask": land,
        "_trace_land": trace_land,
        "elevation": elevation,
        "note": ("This is what CartoVox reads, not what it will build. Every "
                 "layer below the surface is re-simulated on it. The land "
                 "share and landmass count below are the two numbers worth "
                 "checking before you commit."),
    }


#: Where the water line sits when nothing else says. Mid-grey is the export
#: convention of most heightfield tools, so it is the right thing to fall back
#: on -- but only as a fallback: see `resolve_sea_level`.
DEFAULT_SEA_LEVEL = 0.5

#: The kinds whose coastline comes from a threshold on tone. Every other kind
#: reads its coastline from colour or from transparency, and a sea level would
#: only be able to disagree with it.
TONE_KINDS = ("heightfield", "land-water")


def resolve_sea_level(cleaned: Mapping[str, Any], kind: str,
                      sea_level: Optional[float]
                      ) -> Tuple[float, Dict[str, Any]]:
    """The tone this sheet is cut at, and on what evidence.

    ``sea_level`` of None means "read it from the sheet". A number means the
    author moved the slider, and an author's number is never overruled.
    """
    if kind == "elevation-metres" and sea_level is None:
        return 0.0, {"method": "metre datum", "detail": "zero metres is world sea level"}
    if sea_level is not None:
        return float(sea_level), {
            "method": "author", "detail": "you set this sea level"}
    if kind not in TONE_KINDS or cleaned.get("field") is None:
        return DEFAULT_SEA_LEVEL, {
            "method": "not used",
            "detail": ("this reading takes its coastline from the map's "
                       "colours, not from a brightness threshold")}
    from .hypsometry import water_tone
    return water_tone(np.asarray(cleaned["field"], dtype=float),
                      stated=DEFAULT_SEA_LEVEL)


def _land_from(field: np.ndarray, kind: str, sea_level: float) -> np.ndarray:
    if kind == "elevation-metres":
        return field > 0.0
    return field > float(sea_level)


def _elevation_from(field: np.ndarray, kind: str, sea_level: float,
                    land: np.ndarray) -> np.ndarray:
    if kind == "elevation-metres":
        return np.asarray(field, dtype=float)
    if kind in ("land-water", "colour-map", "transparent-mask", "contour-map"):
        # A flat mask has no surface to route water over, so the preview
        # gives it a gentle slope inland. The real import borrows generated
        # relief instead; this is only enough to show a drainage pattern.
        from .sphere import Grid, jump_flood_distance
        grid = Grid(land.shape[1], land.shape[0], 6100.0)
        inland, _seed = jump_flood_distance(grid, ~land)
        offshore, _seed2 = jump_flood_distance(grid, land)
        return np.where(land, inland * 0.6, -offshore * 0.6)
    # The same calibration generation uses, so the drainage the author checks
    # here is the drainage they get. See world/hypsometry.py.
    from .hypsometry import HYPSOMETRIC_CEILING_SHARE, elevation_from_tone
    summit = 6500.0 * (HYPSOMETRIC_CEILING_SHARE
                       if kind == "hypsometric-map" else 1.0)
    elevation, _report = elevation_from_tone(
        field, land, summit_m=summit, trench_m=8000.0)
    return np.asarray(elevation, dtype=float)


def _hypsometric_field(rgb: Optional[np.ndarray], land: np.ndarray, *,
                       smooth_radius: Optional[int] = None) -> np.ndarray:
    """Approximate a conventional physical-map colour ramp as 0..1 relief.

    Green is conventionally low, yellow and tan mid, brown high and near-white
    the highest. The ramp is read per pixel and then smoothed *over the land
    alone*, at a radius of a few percent of the sheet, because on a drawn map
    every stamped tree, hatch line and outline is darker or lighter than its
    surroundings: read raw, each one became a hill and the ground between two
    of them a hollow that hydrology filled with a lake. The sheet's own spread
    of tints is laid between the shore and the foothills; painted ranges rise
    above that from their class, not from their pixels. This is an
    approximation surfaced in the report, never a claim to recover the
    cartographer's DEM.
    """
    if rgb is None:
        raise ValueError("A hypsometric interpretation needs a colour image")
    colour = np.asarray(rgb, dtype=float)
    land = np.asarray(land, dtype=bool)
    red, green, blue = (colour[..., index] for index in range(3))
    warmth = np.clip(red - blue, 0.0, 1.0)
    brown = np.clip(red - green, 0.0, 1.0)
    pale = np.clip(colour.min(axis=2) - 0.72, 0.0, 0.28) / 0.28
    vegetation = np.clip(green - np.maximum(red, blue), 0.0, 1.0)
    ramp = warmth * 0.25 + brown * 0.38 + pale * 0.24 - vegetation * 0.10
    depth = np.clip(blue - red, 0.0, 1.0)

    height, width = land.shape
    radius = (int(smooth_radius) if smooth_radius is not None
              else max(2, min(height, width) // 40))

    def masked_blur(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
        weight = _blur(mask.astype(float), radius)
        total = _blur(np.where(mask, values, 0.0), radius)
        return np.where(weight > 1e-6, total / np.maximum(weight, 1e-6), 0.0)

    ramp_land = masked_blur(ramp, land)
    if land.any():
        low, high = np.percentile(ramp_land[land], [5, 98])
    else:
        low, high = 0.0, 1.0
    unit = np.clip((ramp_land - low) / max(float(high - low), 1e-6), 0.0, 1.0) ** 2
    land_height = HYPSOMETRIC_SHORE + unit * (HYPSOMETRIC_FOOTHILLS - HYPSOMETRIC_SHORE)
    ocean_depth = 0.30 - masked_blur(depth, ~land) * 0.18
    return np.where(land, np.clip(land_height, HYPSOMETRIC_SHORE, 1.0),
                    np.clip(ocean_depth, 0.02, 0.49))


def _coast(land: np.ndarray) -> np.ndarray:
    neighbours = (np.roll(land, 1, 0) & np.roll(land, -1, 0)
                  & np.roll(land, 1, 1) & np.roll(land, -1, 1))
    return land & ~neighbours


def _landmass_count(land: np.ndarray) -> int:
    from .analysis import label_components
    from .sphere import Grid
    grid = Grid(land.shape[1], land.shape[0], 6100.0)
    _labels, components = label_components(grid, land)
    return len(components)


def _drainage(elevation: np.ndarray, land: np.ndarray) -> Dict[str, Any]:
    """A cheap flow solution, to show the water this coastline would carry."""
    from .downscale import accumulate_flow, fill_depressions

    if not land.any():
        return {"available": False,
                "note": "There is no land, so there is nothing to drain."}
    rim = np.zeros(land.shape, dtype=bool)
    rim[0, :] = rim[-1, :] = True
    drains = (~land) | rim
    filled = fill_depressions(elevation, drains, max_passes=120)
    flow = accumulate_flow(filled, land, np.where(land, 1.0, 0.0))
    accumulation = flow["accumulation"]
    # An absolute threshold, in cells of catchment. A percentile made the
    # channel share come out at three per cent of land whatever the terrain,
    # because that is what a ninety-seventh percentile *is* — a number that
    # cannot discriminate is worse than no number.
    channels = land & (accumulation >= CHANNEL_MIN_CATCHMENT_CELLS)
    land_cells = max(int(land.sum()), 1)
    return {
        "available": True,
        "channel_cells": int(channels.sum()),
        "channel_share_of_land": round(float(channels.sum() / land_cells), 4),
        "largest_catchment_cells": int(accumulation[land].max()),
        "largest_catchment_share_of_land": round(
            float(accumulation[land].max() / land_cells), 4),
        "note": ("Drainage on the surface as read. CartoVox cannot tell an "
                 "inverted heightfield from a correct one — both drain "
                 "perfectly well — so check the coastline below is the way "
                 "round you drew it."),
    }


# ---------------------------------------------------------------------------
# What is kept, and what is rebuilt
# ---------------------------------------------------------------------------

def intent_report(requested: Sequence[str],
                  source_kind: str = "image") -> Dict[str, Any]:
    """Which of the author's intentions this file can actually carry.

    Asked to preserve names or borders from a PNG, CartoVox must say that the
    file does not contain them rather than accepting the request and
    generating its own.
    """
    honoured, unavailable, unknown = [], [], []
    for name in requested or []:
        key = str(name).strip().lower()
        spec = INTENTS.get(key)
        if spec is None:
            unknown.append(key)
        elif spec["from_image"] or source_kind == "elevation-metres":
            honoured.append({"intent": key, "label": spec["label"],
                             "note": spec["note"]})
        else:
            unavailable.append({"intent": key, "label": spec["label"],
                                "note": spec["note"]})
    return {
        "honoured": honoured,
        "unavailable": unavailable,
        "unknown": unknown,
        "note": ("An image holds a surface and a coastline. Anything else "
                 "you want carried across needs a structured export, which "
                 "the interoperability adapters will read."),
    }


def rebuild_plan(source_kind: str = "image") -> Dict[str, Any]:
    """Exactly what CartoVox keeps from the file and what it re-simulates."""
    kept = ["The coastline you supplied"]
    if source_kind == "elevation-metres":
        kept.append("Your elevations, in metres")
    elif source_kind in ("heightfield", "hypsometric-map"):
        kept.append("Your surface, mapped onto CartoVox's height range")
    else:
        kept.append("Nothing else — a flat mask has no surface, so relief is "
                    "borrowed from a generated world inside your coastline")
    return {
        "kept": kept,
        "rebuilt": [{"stage": stage, "detail": detail}
                    for stage, detail in REBUILT_LAYERS],
        "note": ("Everything in the second list is solved on your terrain "
                 "rather than carried over. That is the point of importing "
                 "into CartoVox rather than drawing on top of it."),
    }


COLOUR_KINDS = ("colour-map", "hypsometric-map", "contour-map")
#: The classes are read at one size for the workshop table and for the
#: sidecar generation honours, so the row an author corrects is the row the
#: world gets. It is about a simulation grid's width: finer buys nothing the
#: grid can carry, coarser blurs a stamped forest into its neighbours.
READING_WIDTH = 1024


def _reading_shape(shape) -> Tuple[int, int]:
    height, width = int(shape[0]), int(shape[1])
    if width <= READING_WIDTH:
        return height, width
    return max(1, int(round(height * READING_WIDTH / width))), READING_WIDTH


def coastline_legend(legend: Optional[Sequence[Mapping[str, Any]]], guides: Any
                     ) -> Optional[Sequence[Mapping[str, Any]]]:
    """The legend that may move the coastline: the author's colour key for
    the main map, never a Köppen or biome guide's, which names that guide's
    colours (and the review sends it in the same place)."""
    if not legend:
        return None
    from .import_guides import COVER_GUIDES, normalise_guides
    if any(kind in normalise_guides(guides) for kind in COVER_GUIDES):
        return None
    return legend


def _confirmed_land(cleaned: Mapping[str, Any], resolved: str, sea_level: float,
                    ocean_sensitivity: float,
                    operations: Sequence[Mapping[str, Any]], *, auto_mask: bool = False,
                    legend: Optional[Sequence[Mapping[str, Any]]] = None
                    ) -> Tuple[np.ndarray, Dict[str, Any], int]:
    """The land mask the author confirms: the kind's reading, the author's
    colour key (`author_coastline`), then despeckling.

    With a legend, ``interpretation["author_legend"]`` is the legend with
    every row's colour filled in: the one to read the map's meaning with,
    since the reading's clusters renumber when the coastline moves.

    A vector file's polygons are never despeckled (VECTOR_OUTLINES_KEPT).
    """
    land, interpretation = _land_for_kind(
        cleaned, resolved, sea_level, ocean_sensitivity, operations, auto_mask=auto_mask)
    if legend:
        land, author_legend, moved = author_coastline(cleaned, land, resolved, legend)
        interpretation = {**interpretation, "author_legend": author_legend}
        if moved is not None:
            interpretation["author_water"] = moved
    specks_removed = 0
    for step in operations or []:
        if str((step or {}).get("op") or "") == "despeckle" and not cleaned.get("vector"):
            land, specks_removed = _despeckle(
                land, min(MAX_SPECK_CELLS, max(1, int(step.get("min_cells", 6)))))
            if interpretation.get("categorical_coastline"):
                # Honor the requested size cutoff, but white island shapes
                # on this flat silhouette are not inferred label/pen ink.
                continue
            land, thin_removed = _remove_thin_land_artifacts(land)
            land, label_removed = _remove_label_marks(land)
            specks_removed += thin_removed + label_removed
    return land, interpretation, specks_removed
#: Where a hypsometric sheet's land sits in the prepared 0..1 surface: just
#: above the sea-level half for the lowest tint, the foothills for the highest.
#: With the default 6,500 m ceiling that is roughly 65 m to 1,800 m, and the
#: square in between keeps most land low; painted ranges rise beyond it by class.
HYPSOMETRIC_SHORE = 0.505
HYPSOMETRIC_FOOTHILLS = 0.64


#: A picture painted in at most this many flat colours is read as that
#: palette, its in-between shades as the blend of two of them.
FEW_COLOURS = 8
#: The least share of the pixels a flat colour holds; anything rarer is an
#: edge shade, or the picture is not flat.
FEW_COLOUR_MIN_SHARE = 0.002
#: How near (0..1 RGB distance) an edge shade lies to the blend of two flat
#: colours, and the share of all pixels that must be flat or such a blend.
BLEND_TOLERANCE = 0.06
FLAT_SHARE = 0.995


def _blend_gap(colours: np.ndarray, palette: np.ndarray) -> np.ndarray:
    """Each colour's distance to the nearest blend of two palette colours
    (or to one of them)."""
    nearest = np.full(colours.shape[0], np.inf)
    for a in range(palette.shape[0]):
        for b in range(a, palette.shape[0]):
            start, span = palette[a], palette[b] - palette[a]
            length = float(span @ span)
            along = (np.clip(((colours - start) @ span) / length, 0.0, 1.0)
                     if length > 0 else np.zeros(colours.shape[0]))
            gap = np.linalg.norm(colours - (start + along[:, None] * span), axis=1)
            nearest = np.minimum(nearest, gap)
    return nearest


def _flat_palette(rgb: np.ndarray) -> Optional[np.ndarray]:
    """The few flat colours a mask or paletted map is painted in (0..1), or
    None for a picture of many colours.

    Resampling blends the edges of such a picture into a run of shades, and
    counted as colours they made a black-and-white mask read as sixteen,
    one of them guessed a forest. A flat picture's pixels are each one of a
    handful of exact colours or a blend of two of them; a painted map's are
    not."""
    rgb = np.asarray(rgb)
    # A large sheet is judged on an even sample of its pixels.
    step = max(1, int(math.ceil(math.sqrt(rgb.shape[0] * rgb.shape[1] / 4_000_000))))
    pixels = np.clip(np.rint(np.asarray(rgb[::step, ::step], dtype=float) * 255.0), 0, 255).astype(np.int32)
    packed = (pixels[..., 0] << 16) | (pixels[..., 1] << 8) | pixels[..., 2]
    values, counts = np.unique(packed.ravel(), return_counts=True)
    order = np.argsort(-counts)
    values, counts = values[order], counts[order]
    colours = np.stack([(values >> 16) & 255, (values >> 8) & 255, values & 255], axis=1) / 255.0
    total = max(int(counts.sum()), 1)
    # The commonest colours are the flat ones, except a shade a long
    # straight edge repeats, which is a blend of two already found.
    chosen: List[int] = []
    for index in np.nonzero(counts >= FEW_COLOUR_MIN_SHARE * total)[0]:
        if len(chosen) >= 2 and _blend_gap(colours[index:index + 1], colours[chosen])[0] <= BLEND_TOLERANCE:
            continue
        chosen.append(int(index))
        if len(chosen) > FEW_COLOURS:
            return None
    if not chosen:
        return None
    palette = colours[chosen]
    rest = np.ones(len(values), dtype=bool)
    rest[chosen] = False
    stray = int(counts[rest][_blend_gap(colours[rest], palette) > BLEND_TOLERANCE].sum())
    return None if stray > (1.0 - FLAT_SHARE) * total else palette


def _snap_to_palette(rgb: np.ndarray, palette: np.ndarray) -> np.ndarray:
    """Every pixel as the nearest of the palette's flat colours."""
    rgb = np.asarray(rgb, dtype=float)
    distance = ((rgb[..., None, :] - palette[None, None, :, :]) ** 2).sum(axis=-1)
    return palette[np.argmin(distance, axis=-1)]


def _drawn_symbols(rgb: np.ndarray, land: np.ndarray) -> Optional[Dict[str, Any]]:
    """The pen symbols on the sheet at its working size, or None when none
    gather into a range or a forest."""
    from .map_ink import read_symbols
    rgb = np.asarray(rgb)
    height, width = rgb.shape[:2]
    land = np.asarray(land, dtype=bool)
    if land.shape != (height, width):
        land = _resize(land.astype(float), width, height) >= 0.5
    found = read_symbols(rgb, land)
    return found if found["found"] else None


def _stamp_symbols(class_index: np.ndarray, symbols: Mapping[str, Any],
                   land: np.ndarray) -> np.ndarray:
    """Mountains and forests from the symbols, laid on the class raster's
    land: a range over any cover, a forest over any but ice."""
    from .map_reading import CLASS_IDS
    height, width = class_index.shape
    out = np.asarray(class_index).copy()
    land = np.asarray(land, dtype=bool)
    water = CLASS_IDS.index("water")
    ice = CLASS_IDS.index("ice")
    mountains = _resize(np.asarray(symbols["mountains"], dtype=float), width, height) >= 0.5
    forest = _resize(np.asarray(symbols["forest"], dtype=float), width, height) >= 0.5
    on_land = land & (out != water)
    out[forest & on_land & (out != ice)] = CLASS_IDS.index("forest")
    out[mountains & on_land] = CLASS_IDS.index("mountains")
    return out


def symbols_summary(symbols: Mapping[str, Any]) -> str:
    """The symbols read, in a sentence for the review."""
    parts = []
    if symbols.get("ranges"):
        ranges = int(symbols["ranges"])
        parts.append(f"{ranges} mountain range{'' if ranges == 1 else 's'} from "
                     f"{int(symbols.get('carets') or 0)} drawn peaks")
    if symbols.get("forests"):
        forests = int(symbols["forests"])
        parts.append(f"{forests} forest{'' if forests == 1 else 's'} from "
                     f"{int(symbols.get('trees') or 0)} tree marks")
    return ("Read from the symbols drawn on the land: " + " and ".join(parts)
            + ". The rest of the land is plain land; name a colour below if it "
              "means more.")


def _reading_inputs(rgb: np.ndarray, land: np.ndarray,
                    palette: Optional[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    """The colours and land the colour reading clusters, at the reading size."""
    height, width = _reading_shape(np.asarray(land).shape)
    rgb = _resize_rgb(rgb, width, height)
    if palette is not None:
        # Resizing blends the flat colours' edges again; read them flat.
        rgb = _snap_to_palette(rgb, palette)
    land = _resize(np.asarray(land, dtype=float), width, height) >= 0.5
    return rgb, land


#: How near (0..1 RGB distance) a pixel lies to a colour the author named
#: Water -- or to a blend of it with the sea beside it -- to be that water.
AUTHOR_WATER_TOLERANCE = 0.07


def _segment_gap(pixels: np.ndarray, start: np.ndarray,
                 end: Optional[np.ndarray]) -> np.ndarray:
    """Each pixel's distance to the blend of two colours (or to one)."""
    if end is None:
        return np.linalg.norm(pixels - start, axis=1)
    span = end - start
    length = float(span @ span)
    along = (np.clip(((pixels - start) @ span) / length, 0.0, 1.0)
             if length > 1e-12 else np.zeros(pixels.shape[0]))
    return np.linalg.norm(pixels - (start + along[:, None] * span), axis=1)


def author_coastline(cleaned: Mapping[str, Any], land: np.ndarray, kind: str,
                     legend: Optional[Sequence[Mapping[str, Any]]]
                     ) -> Tuple[np.ndarray, List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """The coastline with the author's colour key applied to it.

    A colour the author names Water is water: its pixels, and the blends
    of it with the sea beside it, become sea wherever they reach the
    detected sea or the edge of the sheet. That is the dark open ocean a
    colour reader left as land because it is too dark to be its sea, and
    the gradient between the two. Named water the land encloses is a lake
    and stays one: the class raster keeps it as water inside the land, and
    the build lays it as a lake (map_intent ``lakes``), as it did before.
    Strokes thinner than a few pixels are not taken (a river in the named
    colour would cut the land; the river reading decides those).

    Only the sea's colours move the coastline. The sea is one cluster in the
    reading, so naming it a land class says nothing about which part of it
    is land, and it is left as sea, as before.

    Returns the land, the legend with every row's colour filled in (a row
    saved with only a cluster number is given the colour that number has on
    this, the detected, coastline -- the coastline it was chosen on), and a
    report of what moved, or None when nothing did. With no legend the land
    is returned untouched.
    """
    from . import map_reading
    land = np.asarray(land, dtype=bool)
    rows = map_reading.legend_rows(legend)
    rgb = cleaned.get("rgb")
    if not rows or rgb is None or kind not in COLOUR_KINDS + ("land-water",):
        return land, list(legend or []), None
    resolved: List[Dict[str, Any]] = []
    centres = None
    sea_index = None
    for row in rows:
        colour, sea = row["colour"], row["sea"]
        if colour is None and not sea:
            if centres is None:
                palette = _flat_palette(rgb)
                small_rgb, small_land = _reading_inputs(rgb, land, palette)
                _labels, centres = map_reading.quantise(small_rgb, mask=small_land)
                sea_index = centres.shape[0]
            if row["cluster"] == sea_index:
                sea = True
            elif row["cluster"] is not None and row["cluster"] < sea_index:
                colour = centres[row["cluster"]]
        out: Dict[str, Any] = {"class": row["class"]}
        if row["cluster"] is not None:
            out["cluster"] = int(row["cluster"])
        if colour is not None:
            out["hex"] = "#%02x%02x%02x" % tuple(int(round(float(v) * 255.0)) for v in colour)
        if sea:
            out["sea"] = True
        resolved.append(out)
    # The latest row for a colour is the author's word on it.
    named: Dict[str, str] = {}
    for row in resolved:
        if row.get("hex") and not row.get("sea"):
            named[row["hex"]] = row["class"]
    water = [map_reading.legend_colour(code) for code, cid in named.items() if cid == "water"]
    other = [map_reading.legend_colour(code) for code, cid in named.items() if cid != "water"]
    if not water or not land.any():
        return land, resolved, None
    pixels_rgb = np.asarray(rgb, dtype=float)
    if pixels_rgb.shape[:2] != land.shape:
        pixels_rgb = _resize_rgb(pixels_rgb, land.shape[1], land.shape[0])
    import cv2
    edge = np.zeros(land.shape, dtype=bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    # The open sea: the water that reaches the edge of the sheet, or the
    # largest body of it when none does. Water the reader found inside the
    # land is a lake, and does not make a lake of named water the sea.
    _count, bodies = cv2.connectedComponents((~land).astype(np.uint8), connectivity=8)
    open_ids = np.unique(bodies[edge & ~land])
    open_ids = open_ids[open_ids > 0]
    if open_ids.size == 0 and _count > 1:
        open_ids = np.array([1 + int(np.argmax(np.bincount(bodies[~land].ravel())[1:]))])
    sea = np.isin(bodies, open_ids)
    coast_sea = sea & (cv2.dilate(land.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    sea_colour = (np.median(pixels_rgb[coast_sea], axis=0) if coast_sea.any() else None)
    pixels = pixels_rgb[land]
    near_water = np.full(pixels.shape[0], np.inf)
    for colour in water:
        near_water = np.minimum(near_water, _segment_gap(pixels, colour, sea_colour))
    taken = near_water <= AUTHOR_WATER_TOLERANCE
    for colour in other:
        # A colour the author named something else stays that.
        taken &= near_water < np.linalg.norm(pixels - colour, axis=1)
    candidate = np.zeros(land.shape, dtype=bool)
    candidate[land] = taken
    if not candidate.any():
        return land, resolved, None
    radius = max(1, int(round(min(land.shape) / 512)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))

    def reaching(mask: np.ndarray) -> np.ndarray:
        """The parts of ``mask`` joined to the detected sea or the edge."""
        _count, pieces = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
        joined = np.unique(pieces[(sea | edge) & mask])
        return np.isin(pieces, joined[joined > 0])

    # The water's body, opened so a thin stroke in the named colour (a river
    # running into the sea) is not taken; a speck of it in the sea is.
    body = cv2.morphologyEx((candidate | ~land).astype(np.uint8), cv2.MORPH_OPEN, kernel) > 0
    body = reaching(body) & candidate
    # The opening rounds the water's edge back by its radius; take that
    # fringe again where it is the same water, joined to the sea.
    to_sea = (candidate & reaching(candidate | ~land)
              & (cv2.dilate(body.astype(np.uint8), kernel) > 0))
    if not to_sea.any():
        return land, resolved, None
    moved = int(to_sea.sum())
    _lakes, _ = cv2.connectedComponents((candidate & ~to_sea).astype(np.uint8), connectivity=8)
    report = {"cells": moved, "share": round(moved / land.size, 4),
              "lakes_kept": int(_lakes - 1)}
    return land & ~to_sea, resolved, report


def read_map_meaning(cleaned: Mapping[str, Any], land: np.ndarray,
                     kind: str,
                     legend: Optional[Sequence[Mapping[str, Any]]] = None,
                     drawn: bool = False) -> Dict[str, Any]:
    """What the colours say beyond the coastline, for a colour kind.

    A greyscale height, a numeric grid or a silhouette carries no classes,
    and says so rather than inventing them. A picture whose land is one
    colour (fewer than two land classes) is a land colour, not a cover: its
    land is plain land, so a parchment fill does not make a desert world
    nor a white one an ice world. The author's legend still names it.

    On a sheet whose land is one paper tone, the pen symbols drawn on it are
    read too (`map_ink.read_symbols`): rows of carets become mountain ranges
    and scatters of tree marks forests, in the class raster the build
    honours, where the colour reading's vote would have erased them.
    """
    from . import map_reading
    rgb = cleaned.get("rgb")
    palette = _flat_palette(rgb) if rgb is not None else None
    # Two flat colours are land and sea and nothing else: a mark on the
    # land in the sea's colour is a channel or a scratch, not a tree.
    two_tone = palette is not None and palette.shape[0] <= 2
    symbols = (_drawn_symbols(rgb, land)
               if rgb is not None and not drawn and not two_tone
               and kind in COLOUR_KINDS + ("land-water",)
               else None)
    if (kind not in COLOUR_KINDS or rgb is None) and symbols is None:
        return {
            "schema_version": map_reading.SCHEMA_VERSION,
            "readable": False,
            "clusters": [],
            "classes": {},
            "land_classes": [],
            "legend": [],
            "reason": ("Only a coloured map carries forests, deserts, ice and "
                       "mountains as colours; this file is read for its "
                       "coastline" + (" and elevation" if kind in (
                           "heightfield", "elevation-metres") else "") + "."),
            "summary": "No classes read: not a colour map.",
        }
    rgb, land = _reading_inputs(rgb, land, palette)
    height, width = land.shape
    reading = map_reading.read_classes(rgb, land, legend=legend)
    report = map_reading.json_safe(reading)
    report["summary"] = map_reading.describe(reading)
    class_index = reading["class_index"]
    named = any(row.get("from_legend") for row in report.get("clusters") or ())
    water = map_reading.CLASS_IDS.index("water")
    plain = map_reading.CLASS_IDS.index("unknown")
    if symbols is not None:
        # A paper map: its colours are paper and ink, so the land is plain
        # land under the symbols unless the author named a colour.
        if not named:
            class_index = np.where(class_index == water, water, plain).astype(class_index.dtype)
        class_index = _stamp_symbols(class_index, symbols, land)
        counts = np.bincount(class_index.ravel(), minlength=len(map_reading.CLASS_IDS))
        total = max(float(counts.sum()), 1.0)
        report["classes"] = {map_reading.CLASS_IDS[i]: round(float(counts[i] / total), 5)
                             for i in range(len(counts)) if counts[i] > 0}
        report["land_classes"] = [cid for cid, share in report["classes"].items()
                                  if cid not in ("water", "unknown") and share >= 0.005]
        # The symbols steer the build like painted cover does.
        report["readable"] = bool(report["land_classes"])
        report["symbols"] = {key: symbols[key] for key in (
            "carets", "trees", "ranges", "forests")}
        report["summary"] = symbols_summary(symbols)
    elif not reading.get("readable") and not named and not drawn:
        class_index = np.where(class_index == water, water, plain).astype(class_index.dtype)
        report["steers"] = False
        report["summary"] = (
            "One land colour only, read as plain land: it does not steer the "
            "climate. Name it below if it means a forest, a desert or ice.")
    report["overlay_data_url"] = map_reading.overlay_png_data_url(class_index)
    report["reading_shape"] = [int(height), int(width)]
    report["_class_index"] = class_index
    return report


def aspect_report(shape: Sequence[int]) -> Dict[str, Any]:
    """What stretching this sheet over a whole planet would do to it.

    A whole planet is drawn 2:1: 360 degrees round by 180 from pole to pole.
    "I am working on a world map with large horizontal dimensions, so when I
    bring it into CartoVox it squeezes the preview and makes it look
    stretched." A 3:1 sheet laid over the globe keeps two thirds of every
    shape's width. Kept at its own proportions it goes the whole way round
    and covers a band of latitudes instead, and the poles are generated.
    """
    height, width = max(int(shape[0]), 1), max(int(shape[1]), 1)
    ratio = width / height
    # Each shape's width, relative to its height, once the sheet is 2:1.
    kept = 2.0 / ratio
    report: Dict[str, Any] = {"ratio": round(ratio, 3),
                              "planet_width_kept": round(kept, 3),
                              "distorted": abs(ratio / 2.0 - 1.0) > ASPECT_TOLERANCE}
    if not report["distorted"]:
        return report
    if ratio > 2.0:
        span = 360.0 / ratio
        report.update({
            "band_latitudes": [round(span / 2.0, 1), round(-span / 2.0, 1)],
            "suggested_coverage_fraction": 1.0,
            "note": (f"This sheet is {ratio:.1f} : 1, wider than a whole "
                     f"planet's 2 : 1. Stretched over the globe every shape "
                     f"would keep only {kept:.0%} of its width. Wrapped the "
                     f"whole way round at its own proportions it covers "
                     f"{span / 2.0:.0f}°N to {span / 2.0:.0f}°S, and the "
                     f"polar caps are generated."),
        })
    else:
        fraction = max_coverage_fraction(shape)
        report.update({
            "suggested_coverage_fraction": round(fraction, 3),
            "note": (f"This sheet is {ratio:.1f} : 1, taller than a whole "
                     f"planet's 2 : 1. Stretched over the globe every shape "
                     f"would come out {kept - 1.0:.0%} wider than drawn. As a "
                     f"region {fraction:.0%} of the way round it keeps its "
                     f"proportions."),
        })
    return report


#: The world shape a CartoVox heightmap of a sheet world was drawn on.
SHEET_SHAPES = {"flat_sheet": "flat", "ring_sheet": "ringworld", "torus_sheet": "torus",
                "disc_plane": "disc"}

#: On these worlds every water below the datum is sea, enclosed or not
#: (world/flat_world.py), so their own heightmaps keep it so.
ENCLOSED_SEA_SHEETS = ("flat_sheet", "ring_sheet", "torus_sheet")


def heightmap_sheet(scale: Mapping[str, Any]) -> Dict[str, Any]:
    """What ground a CartoVox heightmap shows, from its own PNG text.

    ``projection`` is the name :mod:`world.heightmap` wrote. ``width_km`` and
    ``height_km`` are there for a sheet world and for a map of one region,
    and ``latitude`` is the middle of that region.
    """
    projection = str(scale.get("projection") or "")

    def number(value: Any) -> Optional[float]:
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return value if np.isfinite(value) else None

    sheet: Dict[str, Any] = {"projection": projection}
    if scale.get("ground") == "surface":
        sheet["ice_on_top"] = True
    width, height = number(scale.get("width_km")), number(scale.get("height_km"))
    cell = number(scale.get("cell_m"))
    if not (width and height) and cell:
        width = (number(scale.get("width")) or 0.0) * cell / 1000.0
        height = (number(scale.get("height")) or 0.0) * cell / 1000.0
    if width and height and width > 0.0 and height > 0.0:
        sheet["width_km"], sheet["height_km"] = round(width, 3), round(height, 3)
    latitude = number(scale.get("lat0"))
    if latitude is not None and -90.0 <= latitude <= 90.0:
        sheet["latitude"] = latitude
    if projection == "disc_plane":
        sheet["faces"] = 2 if scale.get("faces") == 2 else 1
        for name in ("diameter_km", "rim_deg"):
            value = number(scale.get(name))
            if value is not None:
                sheet[name] = value
    return sheet


ICE_ON_TOP_NOTE = ("These heights include the ice sheets, and CartoVox will grow its own ice on top "
                   "of them. To bring back the ground itself, export Heightmap under the ice.")


def _extent_of_sheet(sheet: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The extent a CartoVox heightmap says it has, or None when it does not."""
    projection = sheet.get("projection")
    if projection == "equirectangular":
        return {"suggested": "planet",
                "reason": "This CartoVox heightmap shows a whole planet, from pole to pole."}
    if projection in SHEET_SHAPES:
        shape = SHEET_SHAPES[projection]
        return {"suggested": "planet", "shape": "disc-two" if sheet.get("faces") == 2 else shape,
                "reason": "This CartoVox heightmap shows the whole sheet of a world that is not a globe."}
    if projection != "laea" or not sheet.get("width_km"):
        return None
    from .region_maps import MAX_SIDE_KM
    from .region_worlds import MIN_REGION_KM
    width, height = float(sheet["width_km"]), float(sheet["height_km"])
    if max(width, height) > MAX_SIDE_KM or min(width, height) < MIN_REGION_KM:
        return {"suggested": "region",
                "reason": "This CartoVox heightmap shows one part of a planet."}
    latitude = abs(float(sheet.get("latitude") or 0.0))
    band = next((name for top, name in ((23.0, "tropical"), (35.0, "subtropical"),
                                        (55.0, "temperate"), (66.0, "subpolar"))
                 if latitude < top), "polar")
    return {"suggested": "region-world",
            "region_world": {"size": "custom", "width": round(width, 1),
                             "height": round(height, 1), "unit": "km",
                             "latitude_band": band},
            "reason": ("This CartoVox heightmap shows one region, and says how many "
                       "kilometres it covers.")}


def suggest_world_extent(land: np.ndarray, interpretation: Optional[Mapping[str, Any]] = None,
                         *, shape: Optional[Sequence[int]] = None,
                         vector: Optional[str] = None,
                         sheet: Optional[Mapping[str, Any]] = None
                         ) -> Dict[str, Any]:
    """Does this sheet look like a whole planet, or a region of one?

    A map whose land never reaches the edge of the picture, with water all
    round it, is a region: its author drew one continent, not a globe, and
    stretching it across a sphere puts its north coast at the pole. Land
    that runs off the edge is the sign of a whole-world sheet whose
    continents continue round the back. The author is told the reason and
    can choose either way.

    A ``vector`` file (GeoJSON, shapefile) is a whole planet whatever its
    land does: its sheet is the globe from -180 to 180 and pole to pole, and
    its coordinates already say where every coast is. Read as a region, the
    whole globe was squeezed into 68% of the world's width and every
    landmass moved off its own longitude and latitude.

    A CartoVox heightmap says in its own text what it shows (``sheet``,
    :func:`heightmap_sheet`), and that is believed before its coastline.
    """
    land = np.asarray(land, dtype=bool)
    height, width = land.shape
    depth = max(1, min(height, width) // 40)
    edge = np.zeros(land.shape, dtype=bool)
    edge[:depth, :] = edge[-depth:, :] = True
    edge[:, :depth] = edge[:, -depth:] = True
    edge_land = float(land[edge].mean()) if edge.any() else 0.0
    land_share = float(land.mean())
    rows = np.nonzero(land.any(axis=1))[0]
    cols = np.nonzero(land.any(axis=0))[0]
    if not len(rows):
        return {"suggested": "planet", "edge_land_share": 0.0, "land_share": 0.0,
                "reason": "No land was read, so the sheet is taken as a whole planet."}
    extent_share = ((rows[-1] - rows[0] + 1) / height) * ((cols[-1] - cols[0] + 1) / width)
    # The sheet's own proportions: the preview mask is resampled to 2:1.
    aspect = aspect_report(shape if shape is not None else land.shape)
    known = _extent_of_sheet(sheet) if sheet else None
    if known:
        return {"edge_land_share": round(edge_land, 4),
                "land_share": round(land_share, 4), "aspect": aspect, **known}
    if vector:
        return {
            "suggested": "planet", "edge_land_share": round(edge_land, 4),
            "land_share": round(land_share, 4), "aspect": aspect,
            "reason": (f"This {VECTOR_SOURCE_NAMES.get(vector, 'file')} gives every "
                       "coast in longitude and latitude, so its land is placed on "
                       "the whole planet exactly where the file puts it."),
        }
    if aspect["distorted"] and aspect["ratio"] > 2.0:
        # A wide world map: its sides still meet, its top and bottom are not
        # the poles. Kept whole it is a band the whole way round.
        return {
            "suggested": "region", "edge_land_share": round(edge_land, 4),
            "land_share": round(land_share, 4), "aspect": aspect,
            "coverage_fraction": aspect["suggested_coverage_fraction"],
            "reason": aspect["note"],
        }
    if edge_land < 0.02 and extent_share < 0.9:
        return {
            "suggested": "region", "edge_land_share": round(edge_land, 4),
            "land_share": round(land_share, 4), "aspect": aspect,
            "reason": ("The land sits inside the picture with water all round it: "
                       "this reads as one region of a larger planet. CartoVox can "
                       "generate the rest of the world around it."),
        }
    reason = ("Land runs to the edge of the picture, as a whole-world sheet's "
              "continents do when they continue round the back.")
    if aspect["distorted"]:
        reason += " " + aspect["note"]
    return {
        "suggested": "planet", "edge_land_share": round(edge_land, 4),
        "land_share": round(land_share, 4), "aspect": aspect,
        "reason": reason,
    }


def height_evidence(cleaned: Mapping[str, Any], land: np.ndarray,
                    kind: str) -> Optional[Dict[str, Any]]:
    """Whether each side of a shaded picture's coastline carries heights.

    The same test generation applies (terrain_import.side_sources): a side
    that is one flat tone has nothing to read, and the interview says so.
    """
    if kind not in ("heightfield", "hypsometric-map") or cleaned.get("field") is None:
        return None
    land = np.asarray(land, dtype=bool)
    field = (_hypsometric_field(cleaned.get("rgb"), land) if kind == "hypsometric-map"
             else np.asarray(cleaned["field"], dtype=np.float64))
    if field is None or np.shape(field) != land.shape:
        return None
    from .terrain_import import side_evidence
    return side_evidence(field, land, precise=cleaned.get("source_precision") == "high-bit-depth grayscale")


def level_sea(cleaned: Mapping[str, Any], land: np.ndarray, kind: str) -> bool:
    """Whether a file of heights in metres holds no depths: its sea is one
    level, so generation shapes a floor (terrain_import.measured_sea_floor)."""
    field, sea = cleaned.get("field"), ~np.asarray(land, dtype=bool)
    if kind != "elevation-metres" or cleaned.get("rebuild_snapshot") \
            or field is None or np.shape(field) != sea.shape or not sea.any():
        return False
    from .terrain_import import one_level_sea
    return one_level_sea(field, sea)


def inspect(data: bytes, filename: str = "",
            operations: Sequence[Mapping[str, Any]] = (),
            *, kind: str = "", sea_level: Optional[float] = None,
            ocean_sensitivity: float = 0.22,
            intents: Sequence[str] = (),
            legend: Optional[Sequence[Mapping[str, Any]]] = None,
            max_source_bytes: int = MAX_SOURCE_BYTES,
            drawn: bool = False,
            drawn_rivers: Any = None,
            painted_classes: Sequence[str] = (),
            complete_world: Optional[bool] = None,
            coverage_fraction: float = 0.68,
            centre_latitude: float = 0.0,
            completion_fill: str = "generated",
            ocean_margin: float = DEFAULT_OCEAN_MARGIN,
            target_land_fraction: Optional[float] = None,
            import_rivers: Any = DEFAULT_RIVER_MODE,
            crop_frame: bool = True,
            guides: Optional[Mapping[str, Any]] = None,
            follow_biomes: bool = True) -> Dict[str, Any]:
    """The whole bench in one call: read, clean, preview, and be honest.

    Returns nothing but JSON-safe values — the rasters stay here, because a
    preview is judged by its numbers and its rendered image, not by shipping
    a megabyte of floats to a browser.
    """
    source = read_source(
        data, filename, max_source_bytes=max_source_bytes, crop_frame=crop_frame)
    if source.get("rebuild_snapshot"):
        operations = [row for row in operations if row.get("op") != "despeckle"]
        if operations or complete_world or (sea_level is not None and float(sea_level) != 0):
            raise ValueError("Keep the rebuild map's original frame and zero metre waterline; use a PNG heightmap to reframe the terrain.")
        complete_world = False
    from .import_white_sea import NOTE as WHITE_SEA_NOTE, OP as WHITE_SEA, with_white_sea
    operations = with_white_sea(source, operations, kind, sea_level)
    # The colour key moves the coastline unless it is a cover guide's key.
    coast_legend = coastline_legend(legend, guides)
    result = preview(source, operations, kind=kind, sea_level=sea_level,
                     ocean_sensitivity=ocean_sensitivity,
                     import_rivers=import_rivers, legend=coast_legend)
    if any(step.get("op") == WHITE_SEA for step in result["applied"]):
        result["white_sea"] = True
        result.setdefault("interpretation", {}).setdefault("warnings", []).append(WHITE_SEA_NOTE)
    resolved = result["using_kind"]
    land = result.pop("land_mask")
    elevation = result.pop("elevation")
    result["intents"] = intent_report(intents, resolved)
    result["plan"] = rebuild_plan(resolved)
    from .import_presets import public as style_presets
    result["styles"] = style_presets()
    result["world_extent"] = suggest_world_extent(
        land, result.get("interpretation"),
        shape=source.get("working_shape") or source["shape"],
        vector=source.get("vector"), sheet=source.get("sheet"))
    if source.get("rebuild_snapshot") or source.get("cartovox_heightmap"):
        result["recommended_outcome"] = "as_supplied"
        result["rebuild_snapshot"] = bool(source.get("rebuild_snapshot"))
        result["rebuild_seed"] = (source.get("rebuild_snapshot") or {}).get("seed")
        result["preserved_world"] = source.get("world_reproduction") is not None
    result["source"] = {"filename": str(filename or ""),
                        "shape": source["shape"],
                        "working_shape": source.get("working_shape",
                                                    source["shape"]),
                        "units": source["units"]}
    if source.get("sheet"):
        result["source"]["sheet"] = source["sheet"]
    if source.get("vector"):
        # The review hides "Remove small artifacts" for a vector file.
        result["source"]["vector"] = source["vector"]
    result["source"]["frame"] = source.get("frame")
    if source.get("crs"):
        result["source"]["crs"] = source["crs"]
    if source.get("merak"):
        result["merak"] = source["merak"]
    if (source.get("frame") or {}).get("applied"):
        image = Image.fromarray(np.clip(source["rgb"] * 255, 0, 255).astype(np.uint8))
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        result["source_data_url"] = "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")
    result["_land"] = land
    result["_elevation"] = elevation
    # The drainage thumbnail uses a small grid. The review and trace must
    # show the same full working-resolution coastline as the foundation.
    trace_land = result.pop("_trace_land")
    result["preview_data_url"] = render_preview_data_url(result, land=trace_land)
    result["land_mask_data_url"] = render_mask_data_url(trace_land)
    # The regions the review lets the author swap between land and sea with
    # a click, and which reading made them.
    interpretation = result.get("interpretation") or {}
    result["regions_data_url"] = render_regions_data_url(reading_regions(
        apply_operations(source, operations), interpretation, trace_land))
    result["reading_label"] = str(interpretation.get("reading_label")
                                  or str(interpretation.get("method") or "").capitalize())
    regional = (result["world_extent"]["suggested"] == "region"
                if complete_world is None else bool(complete_world))
    if complete_world is None and result["world_extent"].get("coverage_fraction"):
        # The first reading of a wide world map shows it at its own
        # proportions, the whole way round, rather than at the default width.
        coverage_fraction = float(result["world_extent"]["coverage_fraction"])
    aspect = result["world_extent"].get("aspect") or {}
    if aspect.get("distorted") and not regional and not (
            complete_world is None and (result["world_extent"].get("shape")
                                        or result["world_extent"].get("region_world"))):
        # Chosen as a whole planet anyway: say what that does to it, where
        # the other warnings are read.
        result.setdefault("interpretation", {}).setdefault("warnings", []).append(
            aspect["note"])
    if (source.get("sheet") or {}).get("ice_on_top"):
        result.setdefault("interpretation", {}).setdefault("warnings", []).append(ICE_ON_TOP_NOTE)
    uncovered = None
    if source.get("mosaic"):
        # Several map files combined: what the picture says it is made of,
        # and where no file reached, which the placement preview shows as
        # generated when the author left it unknown.
        known = mosaic_known(apply_operations(source, operations), trace_land.shape)
        unknown_gaps = regional and mosaic_gaps_unknown(source) and not known.all()
        result["mosaic"] = _mosaic_record(source, known, unknown_gaps, completion_fill)
        uncovered = ~known if unknown_gaps else None
    result["placement"] = preview_world_placement(
        trace_land, regional, coverage_fraction, centre_latitude,
        completion_fill, ocean_margin, target_land_fraction, unknown=uncovered,
        relief=_relief_tones(result, trace_land.shape))
    # The map's meaning, read from the cleaned colours and the confirmed
    # coastline at the reading size -- the same reading generation gets.
    cleaned = apply_operations(source, operations)
    reading_legend = legend
    if resolved in COLOUR_KINDS and cleaned.get("rgb") is not None:
        confirmed, confirmed_reading, _specks = _confirmed_land(
            cleaned, resolved, result["sea_level"], ocean_sensitivity, operations,
            legend=coast_legend)
        reading_legend = confirmed_reading.get("author_legend", legend)
    else:
        confirmed = land
        reading_legend = (result.get("interpretation") or {}).get("author_legend", legend)
    if result["map_rivers"].get("found"):
        result["map_rivers"]["overlay_data_url"] = render_river_overlay(
            result["map_rivers"], trace_land.shape)
    result["map_rivers"] = river_reading_public(result["map_rivers"])
    # The preview's mask may be read smaller than the cleaned sheet; the
    # guides are fitted to the sheet, as they are for generation.
    sheet_shape = np.asarray(cleaned["field"]).shape
    sheet_land = (np.asarray(land, dtype=bool) if np.shape(land) == sheet_shape else
                  _resize(np.asarray(land, dtype=float), sheet_shape[1], sheet_shape[0]) >= 0.5)
    guided = apply_guides(source, cleaned, sheet_land, resolved, result["sea_level"],
                          operations, guides, legend=legend, crop_frame=crop_frame,
                          max_source_bytes=max_source_bytes, strict=False)
    reading = (guided["reading"] if guided["reading"] is not None
               else read_map_meaning(cleaned, confirmed, resolved, reading_legend,
                                     drawn=bool(drawn)))
    class_index = reading.pop("_class_index", None)
    result["reading"] = reading
    if guided.get("tectonic_guide") is not None and "tectonic" in guided["reports"]:
        # The plate map's regions where the world will hold them, with the
        # edges they share, for the motion arrows and the Tectonic Director.
        from .map_reading import CLASS_IDS
        from .plate_motion import drawn_mountains, mark_edge_mountains
        from .tectonic_guide import place_on_canvas, world_picture, world_regions
        tectonic = guided["tectonic_guide"]
        placement = result.get("placement") or {}
        canvas = place_on_canvas(tectonic["plate_id"], placement, placement.get("source_trim_box"))
        colours = tectonic["report"].get("colours")
        world = {**world_regions(canvas, colours),
                 "picture_data_url": world_picture(canvas, colours)}
        # Where the author's own map draws mountains, edge point by edge
        # point, so an arrow that pulls them apart can be called out.
        relief = (guided["cleaned"]["field"]
                  if guided["kind"] in ("heightfield", "elevation-metres") else None)
        mountains = drawn_mountains(class_index, CLASS_IDS, relief, sheet_land)
        if mountains.any():
            placed = place_on_canvas(mountains.astype(np.int16), placement,
                                     placement.get("source_trim_box"), whole_plates=False)
            mark_edge_mountains(world["edges"], placed > 0)
        guided["reports"]["tectonic"]["world"] = world
    if guided.get("river_guide") and "rivers" in guided["reports"]:
        # Counted where the rivers will lie on the world, at every detail.
        from .author_drainage import grid_fit
        from .drawn_rivers import place_geometry
        from .river_guide import as_geometry
        placement = result.get("placement") or {}
        guided["reports"]["rivers"]["fit"] = grid_fit(
            place_geometry(as_geometry(guided["river_guide"]), placement),
            None if placement.get("enabled") else sheet_land)
    geo_rivers: List[Mapping[str, Any]] = []
    result["geojson_geometry"] = _geojson_summary(data, filename, geo_rivers)
    result["river_fit"] = _river_fit(
        geo_rivers, drawn_rivers, None if guided.get("river_guide") else result["map_rivers"],
        result.get("placement") or {})
    if guided["reports"] or guided["errors"]:
        follow = bool(follow_biomes) and _cover_guided(guided)
        result["guides"] = {"layers": guided["reports"], "errors": guided["errors"],
                            "follow_biomes": follow,
                            **({"river_palette": guided["river_palette"]}
                               if guided.get("river_palette") else {}),
                            "summary": guided["summary"](bool(follow_biomes)),
                            **({"error_previews": guided["error_previews"]}
                               if guided.get("error_previews") else {})}
    # What the map cannot say, asked as questions whose answers are plain
    # settings; a drawing's painted cover counts like a colour map's classes.
    from .import_interview import build_interview
    evidence_land = sheet_land if guided["reports"].get("height") else trace_land
    result["height_evidence"] = height_evidence(guided["cleaned"], evidence_land,
                                                guided["kind"])
    result["level_sea"] = level_sea(guided["cleaned"], evidence_land, guided["kind"])
    from . import held_lakes
    result["lakes_carried"] = held_lakes.count(
        held_lakes.carried(guided["cleaned"], evidence_land, guided["kind"]))
    result["interview"] = build_interview(
        guided["kind"], reading, drawn=bool(drawn),
        painted_classes=[str(c) for c in painted_classes or ()
                         if isinstance(c, str)],
        evidence=result["height_evidence"])
    result["report"] = import_report(result)
    # What the author may want from this file: rebuilt, kept as supplied,
    # kept as the picture, or taken as a project with its own places.
    from .import_outcomes import options as outcome_options
    result["outcomes"] = outcome_options(result, filename=filename, drawn=bool(drawn))
    # Whether the names written on this picture can be read here. Only a
    # picture has lettering; a drawing's names were typed on the canvas.
    if source.get("kind") == "image" and not drawn:
        from .map_text import status as text_reading
        result["label_reading"] = text_reading()
    return result


def _river_fit(in_file: Sequence[Mapping[str, Any]], drawn: Any, read: Optional[Mapping[str, Any]],
               placement: Mapping[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """How many of the rivers the author's map brings each detail's grid can
    hold, counted as a river guide's are (world/author_drainage.grid_fit):
    those in a vector file, on the drawing canvas, or read off the picture
    and kept. None without any."""
    from .author_drainage import grid_fit
    from .drawn_rivers import normalise_rivers, place_geometry
    from .map_rivers import as_geometry
    rivers = list(in_file) or normalise_rivers(drawn)
    if not rivers and read and read.get("enabled") and read.get("mode") == "author":
        rivers = normalise_rivers(as_geometry(read))
    if not rivers:
        return None
    return grid_fit({"rivers": place_geometry({"rivers": rivers}, placement)["rivers"]})


def _geojson_summary(data: bytes, filename: str, rivers: Optional[List[Mapping[str, Any]]] = None
                     ) -> Optional[Dict[str, Any]]:
    """What a GeoJSON upload carries beyond its coastline, or None. A list
    given as ``rivers`` is filled with the file's own."""
    if not str(filename or "").lower().endswith((".geojson", ".json", ".warmap", ".zip")):
        return None
    from .geojson_geometry import carried, read_bytes
    # Vector documents are small and read whole; an upload arrives as a Path.
    data = _source_bytes(data)
    try:
        geometry = read_bytes(data)
        source = "geojson"
        if geometry is None:
            from .azgaar_geometry import read_bytes as read_azgaar
            geometry = read_azgaar(data)
            source = "azgaar"
        if geometry is None:
            from .merak_import import read_bytes as read_merak
            geometry = read_merak(data)
            source = "merak"
    except ValueError:
        return None
    if geometry is None:
        return None
    if rivers is not None:
        rivers.extend(geometry.get("rivers") or [])
    summary = {"carried": carried(geometry), "skipped": geometry["skipped"], "source": source}
    if source == "geojson":
        # Several files combined into this one (world/vector_merge.py).
        from .vector_merge import merged_from
        files = merged_from(data)
        if files:
            summary["merged_from"] = files
    if source == "azgaar":
        # What an FMG world brings beyond its places, counted for the report.
        summary["structure"] = {"provinces": len(geometry.get("provinces") or []),
                                "religions": len(geometry.get("religions") or []),
                                "cultures": len(geometry.get("cultures") or []),
                                "areas": len(geometry.get("religion_areas") or [])
                                + len(geometry.get("culture_areas") or []),
                                "markers": len(geometry.get("markers") or [])}
        summary["world_name"] = geometry.get("world_name")
        # What the file lacks, or holds that this reader does not know
        # (world/azgaar_geometry.check), for the report to say.
        summary["check"] = geometry.get("check") or {}
    return summary


#: What an import reading is called in its report.
KIND_LABELS = {
    "colour-map": "a finished colour map", "land-water": "a land and water mask",
    "heightfield": "a greyscale heightmap", "elevation-metres": "elevations in metres",
    "transparent-mask": "a transparent land silhouette",
    "hypsometric-map": "a hypsometric (physical relief) map",
    "contour-map": "a scanned contour map",
}
#: Below this the reader says how sure it was, and the report lists it.
SURE_ENOUGH = 0.85


def import_report(result: Mapping[str, Any]) -> Dict[str, Any]:
    """Everything this import will do, sorted into four lists.

    *Preserved* is carried into the world as read. *Transformed* is carried
    but changed on the way (placed, resized, cleaned, mapped onto a height
    range). *Uncertain* is where CartoVox guessed and the author should look.
    *Not carried* is what the file holds, or what the author asked for, that
    the world will not get from it. Built only from the readings already
    made, so the report and the preview can never disagree.
    """
    def row(what: str, detail: str) -> Dict[str, str]:
        return {"what": what, "detail": detail}

    preserved: List[Dict[str, str]] = []
    transformed: List[Dict[str, str]] = []
    uncertain: List[Dict[str, str]] = []
    dropped: List[Dict[str, str]] = []
    kind = str(result.get("using_kind") or "")
    after = result.get("after") or {}
    landmasses = int(after.get("landmasses") or 0)
    preserved.append(row("Coastline", (
        f"{landmasses} landmass{'' if landmasses == 1 else 'es'}, land "
        f"{float(after.get('land_share') or 0):.1%} of the sheet, protected "
        "through every later stage."
        + (" Every polygon in the file is kept, however thin or small."
           if (result.get("source") or {}).get("vector") else ""))))
    # What the file's coordinates were, when it said so and it mattered
    # (world/crs.py): reprojected, shifted off another datum, read on
    # another datum, or not undone.
    crs = (result.get("source") or {}).get("crs") or {}
    if crs.get("reprojected") or crs.get("shift"):
        grid = crs.get("grid") or {}
        outside = int(grid.get("outside_footprint_pixels") or 0)
        transformed.append(row("Coordinate system", (
            (f"Reprojected from {crs.get('label')} to longitude/latitude"
             if crs.get("reprojected") else
             f"Longitude and latitude from {crs.get('label')}, moved onto WGS 84")
            + (", resampled bilinearly onto a regular grid; no-data is not blended into the heights"
               + (f", and {outside:,} pixels past the source's edges are read as sea"
                  if outside else "")
               if grid else " before its outlines were read")
            + "." + (f" {crs['note']}" if crs.get("note") else ""))))
    elif crs.get("note"):
        # A datum shift is metres; a cell of the world is kilometres.
        preserved.append(row("Coordinate system", (
            f"Longitude and latitude from {crs.get('label')}, used as supplied. "
            f"{crs['note']}")))
    if crs.get("refused"):
        uncertain.append(row("Coordinate system", (
            f"{crs['refused']}. For now it is read in its own grid, as a heightmap "
            "with no place on the globe.")))
    combined = result.get("mosaic") or {}
    if combined.get("sections"):
        parts = combined["sections"]
        names = ", ".join(f"{part.get('name') or 'a file'} ({float(part.get('share') or 0):.0%})"
                          for part in parts)
        transformed.append(row("Combined picture", (
            f"Combined from {len(parts)} map file{'' if len(parts) == 1 else 's'}, each "
            f"placed where it belongs: {names} of the sheet.")))
        uncovered = float(combined.get("uncovered_share", 1 - float(combined.get("known_share") or 1)))
        if uncovered > 0.001:
            where = combined.get("uncovered_read_as") or (
                "sea" if combined.get("gaps") == "sea" else "unknown")
            uncertain.append(row("Parts no map file covers", (
                f"{uncovered:.0%} of the sheet. " + (
                    "They are generated with the world around your map, as neither "
                    "your land nor your sea." if where == "generated" else
                    "They are ocean, like the world around your map." if where == "ocean" else
                    "You chose to read them as sea." if combined.get("gaps") == "sea" else
                    "They are read as sea while your map is the whole planet; place it "
                    "within a larger world to have them generated instead."))))
    guides = result.get("guides") or {}
    layers = guides.get("layers") or {}
    for layer in layers.values():
        for note in layer.get("notes") or ():
            uncertain.append(row(f"{layer.get('label', 'Guide')} guide", note))
    for layer, reason in (guides.get("errors") or {}).items():
        label = {"height": "Heightmap", "biome": "Biome map", "koppen": "Köppen climate map",
                 "tectonic": "Tectonic plate map", "rivers": "River map",
                 "mountains": "Mountain guide"}.get(layer, "Guide")
        dropped.append(row(f"{label} guide", reason))
    if "biome" in layers:
        preserved.append(row("Biomes" if guides.get("follow_biomes") else "Climate leanings", (
            f"From the biome guide {layers['biome'].get('filename') or ''}: "
            + ("its forest, grassland, desert, wetland, tundra and ice become those "
               "biomes, the kind chosen by the simulated climate."
               if guides.get("follow_biomes") else
               "its classes lean the rainfall and warmth; the biomes follow the "
               "climate that results."))))
    if "koppen" in layers:
        zones = layers["koppen"].get("codes") or []
        unread = float(layers["koppen"].get("unrecognised") or 0)
        preserved.append(row("Köppen zones" if guides.get("follow_biomes") else "Climate leanings", (
            f"From the Köppen guide {layers['koppen'].get('filename') or ''}: "
            f"{len(zones)} zone{'' if len(zones) == 1 else 's'} matched to the standard "
            "palette. " + ("Each zone's cover (forest, grassland, desert, tundra or ice) "
                           "becomes the biome, the kind chosen by the simulated climate, "
                           if guides.get("follow_biomes") else
                           "Each zone's cover leans the canopy and its typical warmth and "
                           "rainfall lean the climate; the biomes follow the climate, ")
            + "and the climate is pulled part of the way toward each zone's typical "
              "annual warmth and rainfall.")))
        if unread >= 0.005:
            uncertain.append(row("Köppen guide", (
                f"{unread:.0%} of your land matched no Köppen colour (lettering, borders "
                "or colours outside the standard palette) and is left to the simulation.")))
        dropped.append(row("Köppen months and seasons", (
            "A zone sets cover and leans the yearly warmth and rainfall; it does not set "
            "monthly temperatures or the season rain falls in, so the world's own "
            "Köppen map, read from its simulated climate, can differ.")))
    if "tectonic" in layers:
        preserved.append(row("Plate geometry", (
            f"{layers['tectonic'].get('plate_count', 0)} plate regions from the tectonic guide; "
            "the main map keeps its coastline. Speed, direction and boundary types are simulated "
            "unless you give the regions motions in the Tectonic Director.")))
    if "height" in layers:
        preserved.append(row("Heights", (
            f"From the heightmap guide {layers['height'].get('filename') or ''}, read as "
            f"{layers['height'].get('read_as', 'heights')}: their order is kept inside "
            "the coastline and scaled like any heightmap import; no ranges are raised "
            "from the map's colours.")))
    elif kind == "elevation-metres":
        preserved.append(row("Elevations", (
            "Your heights in metres, interpolated to the simulation grid. "
            "Where an interpolated height disagrees with the confirmed coastline, "
            "it is set to 1 m on land or -1 m in water; consistent heights are kept.")))
        lakes = int(result.get("lakes_carried") or 0)
        if lakes:
            preserved.append(row("Lakes", (
                f"The heightmap carries {lakes:,} lake{'' if lakes == 1 else 's'}, held at "
                f"{'its' if lakes == 1 else 'their'} own level wherever the imported ground "
                f"still has {'its' if lakes == 1 else 'their'} hollow. Other hollows fill or "
                "stay dry with the new world's climate.")))
        if result.get("level_sea") and (result.get("outcome") or {}).get("ground") != "as_supplied":
            transformed.append(row("Sea floor", (
                "The file holds one level under the sea and no depths, so CartoVox shapes "
                "shelves, basins and trenches of its own there. The land keeps your metres.")))
    elif kind in ("heightfield", "hypsometric-map"):
        source = "tones" if kind == "heightfield" else "colours"
        evidence = result.get("height_evidence") or {}
        # The answers, once they are given (a prepared import); while the
        # author is still reading the sheet, the questions are still open.
        answers = result.get("height_answers")
        fields = {"land": "terrain_land_heights", "sea": "terrain_sea_floor"}
        flat = [side for side in ("land", "sea")
                if (evidence.get(side) or {}).get("one_flat_tone")
                and (answers or {}).get(fields[side]) != "picture"]
        # Followed as a guide (world/relief_guide.py): the shape kept, the
        # ground CartoVox's. A flat side has no shape and is raised instead.
        guided = [side for side in ("land", "sea")
                  if (answers or {}).get(fields[side]) == "guide" and side not in flat]
        if guided:
            words = {"land": "land", "sea": "sea floor"}
            transformed.append(row("Heights as a guide", (
                f"Where the {' and the '.join(words[side] for side in guided)} "
                f"{'is' if len(guided) == 1 else 'are'} high and low is followed "
                f"from the sheet's {source} at landform scale; CartoVox makes "
                "the ground inside that shape, with ridges, valleys and peak "
                "heights of its own.")))
        if not flat and not guided:
            transformed.append(row("Heights", (
                f"Read from the sheet's {source} and mapped onto CartoVox's height "
                "range; the interview's peak height and sea depth set the scale.")))
        elif not flat:
            shaded = [side for side in ("land", "sea") if side not in guided]
            if shaded:
                transformed.append(row("Heights", (
                    f"The {words[shaded[0]]} is read from the sheet's {source} and "
                    "mapped onto CartoVox's height range.")))
        else:
            shaded = [side for side in ("land", "sea")
                      if side not in flat and side not in guided]
            words = {"land": "land", "sea": "sea floor"}
            if shaded:
                transformed.append(row("Heights", (
                    f"The {words[shaded[0]]} is read from the sheet's {source} and "
                    "mapped onto CartoVox's height range.")))
            uncertain.append(row("Flat " + " and ".join(words[side] for side in flat), (
                f"The {' and the '.join(words[side] for side in flat)} "
                f"{'is' if len(flat) == 1 else 'are'} one flat colour on your sheet, "
                "so there is nothing there to read as height. "
                + ("Unless you answer otherwise in the questions below, "
                   if answers is None else "")
                + "CartoVox raises "
                + ("hills and ranges" if "land" in flat else "")
                + (" and " if len(flat) == 2 else "")
                + ("shelves, basins and trenches" if "sea" in flat else "")
                + " of its own inside your coastline.")))
    else:
        dropped.append(row("Relief", (
            "The file has no surface to read, so mountains, valleys and sea "
            "depths are generated inside your coastline.")))
    rivers = result.get("map_rivers") or {}
    # Ground kept as supplied is not cut for a river either (world/override.py):
    # a channel would reshape the heights the author asked to keep.
    ground_kept = (result.get("outcome") or {}).get("ground") == "as_supplied"
    if rivers.get("enabled") and int(rivers.get("count") or 0):
        count = int(rivers["count"])
        preserved.append(row("Rivers drawn on the map", (
            f"{count} river{'' if count == 1 else 's'} traced from the sheet "
            + (("is" if count == 1 else "are")
               + " kept as a record and not cut into your ground, which is kept as "
                 "it is; the world says how near its rivers came."
               if ground_kept and rivers.get("mode") != "generated" else
               ("becomes a channel" if count == 1 else "become channels")
               + " the simulated rivers follow."
               if rivers.get("mode") != "generated" else
               ("is" if count == 1 else "are")
               + " kept as a record; the simulation decides where water runs.")
            + f" Read with {rivers.get('confidence') or 'low'} confidence.")))
    elif int(rivers.get("found") or 0):
        found = int(rivers["found"])
        uncertain.append(row("Narrow water", (
            f"{found} line{'' if found == 1 else 's'} could be "
            f"{'a river' if found == 1 else 'rivers'} drawn on the sheet "
            f"({rivers.get('confidence') or 'low'} confidence) and "
            f"{'is' if found == 1 else 'are'} kept as water, as drawn. Choose "
            "Keep the rivers I drew to cut them in as rivers instead.")))
    names = result.get("map_labels") or {}
    if names.get("label_count") or names.get("city_count"):
        towns, labels = int(names.get("city_count") or 0), int(names.get("label_count") or 0)
        parts = ([f"{towns} town{'' if towns == 1 else 's'} seated where "
                  f"{'its dot is' if towns == 1 else 'their dots are'}"] if towns else []) + \
                ([f"{labels} name{'' if labels == 1 else 's'} lettered where "
                  f"{'it was' if labels == 1 else 'they were'} written"] if labels else [])
        preserved.append(row("Names read off the map", (
            "Accepted in your review: " + "; ".join(parts) + ".")))
    if names.get("outside_sheet"):
        count = int(names["outside_sheet"])
        dropped.append(row("Names outside the crop", (
            f"{count} accepted name{'' if count == 1 else 's'} "
            f"{'was' if count == 1 else 'were'} on ground cropped away.")))
    geo = result.get("geojson_geometry") or {}
    def counted(count, one, many):
        return f"{count} {one if count == 1 else many}"
    carried_rows = [(key, one, many) for key, one, many in (
        ("rivers", "river", "rivers"), ("roads", "road", "roads"),
        ("sea_lanes", "sea lane", "sea lanes"),
        ("cities", "settlement", "settlements"), ("labels", "named place", "named places"),
        ("realms", "realm border", "realm borders")) if (geo.get("carried") or {}).get(key)]
    if carried_rows:
        preserved.append(row("Features in the file", "; ".join(
            counted(geo["carried"][key], one, many) for key, one, many in carried_rows)
            + (". Rivers are kept as a record over your heights, which are not cut"
               if ground_kept else ". Rivers are held as river lines that cut their valleys "
               "(yours to edit in the Sculptor's River line tool)")
            + ", settlements are seated where they "
              "stand, realms are seeded inside their borders, roads and sea lanes are laid as drawn "
              "(your roads, to edit in the Sculptor like any you draw there), and names "
              "are lettered."))
    if geo.get("merged_from"):
        from .vector_merge import summary as merged_summary
        files = geo["merged_from"]

        def layer_holds(record):
            counts = {**(record.get("carried") or {}), "land": record.get("land_polygons"),
                      "water": record.get("water_polygons")}
            held = [counted(int(counts[key]), one, many) for key, one, many in (
                ("land", "land outline", "land outlines"), ("water", "water outline", "water outlines"),
                ("rivers", "river", "rivers"), ("roads", "road", "roads"),
                ("sea_lanes", "sea lane", "sea lanes"), ("cities", "settlement", "settlements"),
                ("labels", "named place", "named places"),
                ("realms", "realm border", "realm borders")) if counts.get(key)]
            return ", ".join(held) or "nothing this import reads"
        transformed.append(row("Files combined", merged_summary(files)[:-1] + ": " + "; ".join(
            f"{record.get('filename')} ({layer_holds(record)}, "
            f"{record.get('crs')}{', reprojected' if record.get('reprojected') else ''})"
            for record in files) + "."))
        for record in files:
            if record.get("crs_note"):
                uncertain.append(row(f"Datum of {record.get('filename')}", str(record["crs_note"])))
    skipped = geo.get("skipped") or {}
    merak = result.get('merak') or {}
    if merak:
        preserved.append(row('Merak terrain',
            'Decoded terrain heights and land/water datum, reprojected from '
            f"{merak.get('projection')} to a longitude/latitude sheet. "
            'The original document is retained with the imported world.'))
        transformed.append(row('Merak height grid',
            'Resampled to at most 1024 × 512 cells for review; coast datum uses '
            'signed millimetres to keep Merak land and water distinct. Climate '
            'and drainage are simulated by CartoVox.'))
        if merak.get('polar_caps_missing'):
            uncertain.append(row('Missing polar terrain',
                'Mercator omits terrain above 85.05113° latitude. Those caps '
                'are ocean in this import; review them before generating.'))
        omitted = merak.get('not_carried') or {}
        if omitted:
            dropped.append(row('Left out of the Merak map',
                ', '.join(f'{key.replace("_", " ")}: {value}' for key, value in omitted.items())
                + '. Imported features do not include military simulation, lore, '
                'history, painted biomes, fonts, artwork or display styles.'))
        if skipped:
            dropped.append(row('Merak features not retained',
                ', '.join(f'{key.replace("_", " ")}: {value}' for key, value in skipped.items())
                + '. Invalid, unnamed or excess records are not invented or silently promoted.'))
    if geo.get("source") == "azgaar" or result.get("azgaar"):
        preserved.append(row("Land and water boundaries",
            "Azgaar's final feature polygons are used when available; otherwise its height-grid waterline is used. "
            "The confirmed water mask survives resizing, and simulated lakes cannot expand onto supplied land."))
        extent = (result.get("azgaar") or {}).get("extent") or {}
        if (not (result.get("placement") or {}).get("enabled") and any(
                0 < float(extent.get(key) or 0) < span - .01
                for key, span in (("longitude_span_deg", 360), ("latitude_span_deg", 180)))):
            uncertain.append(row("Regional map on a globe",
                "Azgaar describes a regional sheet. Using it as the complete planet stretches its edges to the seam and poles. "
                "Place it within a larger world to provide ocean or generated surroundings beyond the sheet."))
    if geo.get("source") == "azgaar":
        structure = geo.get("structure") or {}
        provinces, religions = int(structure.get("provinces") or 0), int(structure.get("religions") or 0)
        cultures = int(structure.get("cultures") or 0)
        if provinces or religions or cultures:
            preserved.append(row("Provinces, religions and cultures", " ".join(filter(None, [
                (counted(provinces, "province divides", "provinces divide")
                 + " its realm among the author's own seat towns, keeping its name."
                 if provinces else ""),
                (counted(religions, "religion becomes", "religions become")
                 + " the world's faiths, with the realms that follow each."
                 if religions else ""),
                (counted(cultures, "culture becomes", "cultures become")
                 + " the world's peoples, each realm's people the culture FMG gave it."
                 if cultures else ""),
                ("Where each faith and people is held is drawn on the map as it was in FMG."
                 if int(structure.get("areas") or 0) else "")]))))
        markers = int(structure.get("markers") or 0)
        if markers:
            preserved.append(row("Markers", (
                f"{counted(markers, 'marker', 'markers')} (volcanoes, ruins, inns and the like) "
                "become landmarks on the map where they stood, each with its note.")))
        if geo.get("world_name"):
            preserved.append(row("World name", (
                f"The world is called {geo['world_name']}, the name the Azgaar map was "
                "saved with, unless you name it yourself.")))
        check = geo.get("check") or {}
        version = f" (FMG {check['version']})" if check.get("version") else ""
        for problem in check.get("missing") or []:
            uncertain.append(row(f"Missing from the Azgaar file{version}", problem))
        if check.get("unknown"):
            dropped.append(row(f"Parts of the Azgaar file not read{version}", (
                ", ".join(check["unknown"]) + ": this reader does not know them, so they "
                "were left out. A newer FMG may have added them; tell us on Discord.")))
        # A generated FMG world holds more than a world pins; say what stayed.
        left = [(key, one, many) for key, one, many in (
            ("burgs", "town", "towns"), ("rivers", "river", "rivers"),
            ("routes", "route", "routes"), ("states", "state", "states"),
            ("provinces", "province", "provinces"), ("religions", "religion", "religions"),
            ("cultures", "culture", "cultures"), ("markers", "marker", "markers"))
            if int(skipped.get(key) or 0)]
        if left:
            dropped.append(row("Left out of the Azgaar map", "; ".join(
                counted(int(skipped[key]), one, many) for key, one, many in left)
                + ". A world keeps its capitals, province seats and largest towns, "
                  "longest rivers, roads before trails and the states holding the "
                  "most ground; a province comes through only on a seat town that "
                  "did; and the longest sea routes, as your own sea lanes."))
    if geo.get("source") == "geojson":
        over = [counted(int(skipped[key]), one, many) for key, one, many in (
            ("rivers", "river", "rivers"), ("roads", "road", "roads"),
            ("sea_lanes", "sea lane", "sea lanes"), ("cities", "settlement", "settlements"),
            ("labels", "named place", "named places"), ("realms", "realm border", "realm borders"))
            if int(skipped.get(key) or 0)]
        if over:
            from . import drawn_rivers as limits
            dropped.append(row("Left out of the file", "; ".join(over) + (
                f". One world takes {limits.MAX_RIVERS:,} rivers, {limits.MAX_ROADS} roads, "
                f"{limits.MAX_ROADS} sea lanes, {limits.MAX_CITIES} settlements, "
                f"{limits.MAX_LABELS} named places and {limits.MAX_REALMS} realms, in the order "
                "the file lists them. Put the ones you need first, or split the map into "
                "regions and import each one.")))
    if skipped.get("lines") or skipped.get("points"):
        lines, points = int(skipped.get("lines") or 0), int(skipped.get("points") or 0)
        parts = ([counted(lines, "line that says", "lines that say") + " neither river nor road"]
                 if lines else []) + ([counted(points, "point", "points") + " without a name"]
                                      if points else [])
        dropped.append(row("Unlabelled features", " and ".join(parts)
                           + "; give them a kind or a name property to bring them in."))
    from .import_outcomes import report_rows as outcome_rows
    preserved.extend(outcome_rows(result.get("outcome")))
    # The coastline and the heights have their own rows above, measured.
    for intent in (result.get("intents") or {}).get("honoured") or []:
        if intent.get("intent") not in ("coastline", "elevation"):
            preserved.append(row(str(intent.get("label")), str(intent.get("note"))))

    reading = result.get("reading") or {}
    if reading.get("readable") and reading.get("summary"):
        transformed.append(row("Colours read as land cover", (
            f"{reading['summary']} These steer the simulated climate and cover "
            "toward what you drew; "
            + ("where you painted a class, it becomes the biome."
               if guides.get("follow_biomes") else
               "the biomes themselves are re-simulated."))))
    placement = result.get("placement") or {}
    extent = result.get("world_extent") or {}
    if placement.get("enabled"):
        south, north = (placement.get("placed_latitudes") or [0.0, 0.0])[:2]
        fill = ("generated continents and oceans"
                if placement.get("fill") == "generated" else "open ocean")
        transformed.append(row("Placement", (
            f"The sheet is placed as a region between {abs(float(south)):.0f}°"
            f"{'S' if float(south) < 0 else 'N'} and {abs(float(north)):.0f}°"
            f"{'S' if float(north) < 0 else 'N'}, "
            f"{float(placement.get('imported_canvas_share') or 0):.0%} of the "
            f"world map; the rest of the planet is {fill}.")))
        trim = placement.get("ocean_trim") or {}
        if trim.get("applied"):
            transformed.append(row("Ocean trimmed", (
                f"{float(trim.get('water_removed') or 0):.0%} of the sheet's own "
                "water was cut away before placing it.")))
    else:
        transformed.append(row("Placement", (
            "The sheet becomes the whole planet: its left and right edges meet "
            "and its top and bottom are the poles.")))
    aspect = extent.get("aspect") or {}
    if aspect.get("distorted") and aspect.get("note"):
        transformed.append(row("Proportions", str(aspect["note"])))
    specks = int(after.get("specks_removed") or 0)
    if specks:
        transformed.append(row("Small marks removed", (
            f"{specks} speck{'' if specks == 1 else 's'} too small to be islands "
            "were dropped.")))
    applied = [str(step.get("op")) for step in result.get("applied") or []
               if isinstance(step, Mapping) and step.get("op")]
    if applied:
        transformed.append(row("Clean-up", "Applied: " + ", ".join(applied) + "."))
    frame = (result.get("source") or {}).get("frame") or {}
    if frame.get("applied") and frame.get("kind") == "sheet":
        transformed.append(row("Sheet", (
            "The sheet of paper was found in the photograph and squared up; the "
            "table around it, and any binder holes, are not part of the map.")))
    elif frame.get("applied"):
        transformed.append(row("Frame", "The border around the map area was cropped away."))

    # A sheet read as all sea or all land cannot be built at all, so the
    # report must never call it settled (the coastline page holds it too).
    land_share = float(after.get("land_share") or 0.0)
    if after and landmasses == 0:
        uncertain.append(row("Land and sea", (
            "No land was read: the whole sheet is sea. A world needs both; "
            "swap land and sea, pick another reading, or check the file.")))
    elif after and land_share >= 1.0:
        uncertain.append(row("Land and sea", (
            "No sea was read: the whole sheet is land. A world needs both; "
            "swap land and sea, pick another reading, or check the file.")))

    detected = result.get("detected") or {}
    confidence = float(detected.get("confidence") or 0.0)
    if detected.get("kind") == kind and confidence < SURE_ENOUGH:
        uncertain.append(row("What kind of map this is", (
            f"Read as {KIND_LABELS.get(kind, kind)}, {confidence:.0%} sure. "
            f"{detected.get('reason') or ''}").strip()))
    sea = result.get("sea_level_source") or {}
    # Only a coastline cut at a tone has a sea level to doubt. A mask read by
    # its colours, its ink or its own two tones (outline_detection) was not
    # cut at the stated level, and saying it was read as a continuous ramp
    # with no shore is the wrong warning for a binary coastline.
    cut_at_tone = (result.get("interpretation") or {}).get("method") in (
        "explicit land and water mask", "brightness above sea level")
    if kind in TONE_KINDS and sea.get("method") not in ("author", None) and cut_at_tone:
        uncertain.append(row("Sea level", (
            f"Cut at {float(result.get('sea_level') or 0):.0%} of the tone range: "
            f"{sea.get('detail') or 'read from the sheet'}.")))
    for warning in (result.get("interpretation") or {}).get("warnings") or []:
        if not (aspect.get("note") and warning == aspect.get("note")):
            uncertain.append(row("Coastline", str(warning)))
    drainage = result.get("drainage") or {}
    if drainage.get("available") and float(drainage.get("channel_share_of_land") or 0) < 0.01:
        uncertain.append(row("Drainage", (
            "Almost no water gathers into channels on this surface. An inverted "
            "heightmap drains just as well as a correct one, so check that land "
            "and sea are the right way round.")))
    guessed = [cluster for cluster in reading.get("clusters") or []
               if float(cluster.get("land_share") or 0) > 0.5
               and not cluster.get("from_legend")
               and float(cluster.get("confidence") or 0) < 0.5
               and float(cluster.get("share") or 0) >= 0.01]
    if guessed:
        uncertain.append(row("Colours guessed", "; ".join(
            f"{cluster.get('hex')} as {cluster.get('class')} ({float(cluster.get('share') or 0):.0%} "
            "of the sheet)" for cluster in guessed[:6]) + ". Correct them in the reading table."))
    intents = result.get("intents") or {}
    for key in intents.get("unknown") or []:
        uncertain.append(row(str(key), "Not something an import knows how to carry."))

    for intent in intents.get("unavailable") or []:
        dropped.append(row(str(intent.get("label")), str(intent.get("note"))))
    if kind in COLOUR_KINDS:
        dropped.append(row("Lettering, borders, roads and symbols", (
            "Drawn marks are not read as names, realms or routes; CartoVox "
            "grows its own and you can rename them.")))
    stages = [str(stage.get("stage")) for stage in (result.get("plan") or {}).get("rebuilt") or []
              if isinstance(stage, Mapping)]
    if stages:
        dropped.append(row("Re-simulated, not read", (
            "Solved on your terrain rather than taken from the file: "
            + ", ".join(stages) + ".")))

    report = {"schema_version": 1, "preserved": preserved, "transformed": transformed,
              "uncertain": uncertain, "not_carried": dropped}
    report["markdown"] = import_report_markdown(report, result)
    return report


#: How a world's terrain source is named in its build record, by the kind
#: the main map was read as. A heightmap's heights are the author's; a mask's
#: land is, and its relief is CartoVox's.
SOURCE_KINDS = {
    "land-water": "coastline mask", "transparent-mask": "coastline mask",
    "colour-map": "colour map", "contour-map": "contour map",
    "heightfield": "heightmap", "hypsometric-map": "coloured relief map",
    "elevation-metres": "elevations in metres",
}
SUPPLIED_HEIGHT_KINDS = ("heightfield", "hypsometric-map", "elevation-metres")
GUIDE_LABELS = {"height": "Heightmap", "koppen": "Köppen climate map", "biome": "Biome map",
                "tectonic": "Tectonic plate map", "rivers": "Rivers and lakes",
                "mountains": "Mountain guide"}


def terrain_provenance(recipe: Any) -> Optional[Dict[str, Any]]:
    """What a world's terrain was built from, from its saved import recipe.

    The build record used to say "Built on an imported heightfield" for any
    import -- the audit's binary coastline included, whose relief CartoVox
    generated. This keeps the two apart: what the main map was (a coastline
    mask, a heightmap, a drawing), whether the elevations are the file's or
    generated, and every guide layer by its file name and content hash.
    """
    if not isinstance(recipe, Mapping):
        return None
    kind = str(recipe.get("using_kind") or "")
    layers = ((recipe.get("guides") or {}).get("layers") or {})
    drawn = isinstance(recipe.get("drawn_canvas"), Mapping)
    traced = isinstance(recipe.get("traced_outline"), Mapping)
    supplied = "height" in layers or kind in SUPPLIED_HEIGHT_KINDS
    guides = []
    for layer in ("height", "koppen", "biome", "tectonic", "rivers", "mountains"):
        read = layers.get(layer)
        if not isinstance(read, Mapping):
            continue
        detail = ""
        if layer == "tectonic":
            detail = f"{int(read.get('plate_count') or 0)} plate regions"
        elif layer == "koppen":
            detail = f"{len(read.get('codes') or [])} zones"
        guides.append({"layer": layer, "label": GUIDE_LABELS[layer],
                       "filename": str(read.get("filename") or ""),
                       "sha256": str(read.get("source_sha256") or ""), "detail": detail})
    return {
        "source": "drawing" if drawn else "traced coastline" if traced
        else SOURCE_KINDS.get(kind, "map"),
        "kind": kind,
        "filename": str(recipe.get("source_filename") or ""),
        "sha256": str(recipe.get("source_sha256") or ""),
        # Elevations the author supplied, or relief CartoVox generated
        # inside the supplied land.
        "relief": "supplied" if supplied else "generated",
        "kept_as_supplied": (recipe.get("outcome") or {}).get("ground") == "as_supplied",
        "guides": guides,
    }


IMPORT_REPORT_FILE = "import_report.md"


def write_import_report(world_dir: str, recipe_report: Mapping[str, Any]) -> Optional[str]:
    """Keep the workshop's import report beside the source it describes.

    Written from the prepared foundation's report, so it says what generation
    actually received. Returns the path, or None for a recipe without one.
    """
    page = ((recipe_report or {}).get("import_report") or {}).get("markdown")
    if not page:
        return None
    path = os.path.join(world_dir, IMPORT_REPORT_FILE)
    atomic_write_text(path, page)
    return path


def import_report_markdown(report: Mapping[str, Any], result: Mapping[str, Any]) -> str:
    """The report as a page an author can keep beside the source file."""
    source = result.get("source") or {}
    shape = source.get("shape") or ["?", "?"]
    lines = ["# CartoVox import report", "",
             f"Source: {source.get('filename') or 'unnamed file'} "
             f"({shape[1]} × {shape[0]} px), read as "
             f"{KIND_LABELS.get(str(result.get('using_kind')), result.get('using_kind'))}.", ""]
    combined = result.get("mosaic") or {}
    if combined.get("sections"):
        # Which map file each part of the combined picture came from.
        lines += ["## Combined from these map files", ""]
        for part in combined["sections"]:
            left, top, right, bottom = (part.get("bounds_fraction") or [0, 0, 1, 1])[:4]
            placed = part.get("transform") or {}
            lines.append(
                f"- **{part.get('name') or 'a file'}** ({part.get('width', '?')} × "
                f"{part.get('height', '?')} px, sha256 {str(part.get('sha256') or '')[:12]}): "
                f"{float(part.get('share') or 0):.1%} of the sheet, from {left:.0%}–{right:.0%} "
                f"across and {top:.0%}–{bottom:.0%} down; scaled {float(placed.get('scale', 1)):.3f}, "
                f"turned {float(placed.get('rotation', 0)):z.2f}°.")
        lines.append("")
    for key, title in (("preserved", "Preserved"), ("transformed", "Transformed"),
                       ("uncertain", "Uncertain: check these"),
                       ("not_carried", "Not carried")):
        rows = report.get(key) or []
        lines += [f"## {title}", ""]
        lines += [f"- **{item['what']}.** {item['detail']}" for item in rows] or ["- Nothing."]
        lines.append("")
    return "\n".join(lines)


def _preview_image(result: Mapping[str, Any]) -> Image.Image:
    land = np.asarray(result["_land"], dtype=bool)
    elevation = np.asarray(result["_elevation"], dtype=float)
    if land.any():
        high = float(np.percentile(elevation[land], 98))
        low = float(np.percentile(elevation[land], 2))
    else:
        high, low = 1.0, 0.0
    ramp = np.clip((elevation - low) / max(high - low, 1.0), 0.0, 1.0)
    rgb = np.stack([90 + 150 * ramp, 120 + 110 * ramp, 80 + 80 * ramp], axis=-1)
    sea = np.array([28.0, 62.0, 104.0])
    rgb = np.where(land[..., None], rgb, sea)
    rgb[_coast(land)] = np.array([250.0, 240.0, 210.0])
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))


def render_preview(result: Mapping[str, Any], out_path: str) -> str:
    """A plate of the inferred coastline, for the author to look at."""
    _preview_image(result).save(out_path)
    return out_path


def render_mask_data_url(land: np.ndarray) -> str:
    """The land mask as a 1-bit PNG data URL: white land, black water.

    Small even at full working size, and exact: the trace viewer's Auto
    trace turns it into editable outlines with no guessing from colours.
    """
    mask = np.asarray(land, dtype=bool)
    image = Image.fromarray((mask.astype(np.uint8) * 255), mode="L").convert("1")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def render_river_overlay(reading: Mapping[str, Any], shape,
                         width: int = 720) -> str:
    """The read river network, drawn over nothing, for the author to check.

    A reading the author cannot see is a reading they cannot correct, and
    this one rewrites their coastline: every line here was water on their
    sheet and is ground on the world. The water that keeping them would
    turn to land is shaded amber under the lines, whichever answer is chosen,
    so the change can be seen before it is made.
    """
    height, source_width = int(shape[0]), int(shape[1])
    scale = width / max(source_width, 1)
    plate = (width, max(1, int(round(height * scale))))
    image = Image.new("RGBA", plate, (0, 0, 0, 0))
    mask = reading.get("_river_mask")
    if mask is not None and np.asarray(mask).any():
        filled = Image.fromarray(np.asarray(mask, dtype=np.uint8) * 255).resize(
            plate, Image.Resampling.BOX)
        shade = np.zeros((plate[1], plate[0], 4), dtype=np.uint8)
        shade[..., :3] = (232, 170, 64)
        shade[..., 3] = np.clip(np.asarray(filled, dtype=np.float32) * 1.6, 0, 210).astype(np.uint8)
        image = Image.alpha_composite(image, Image.fromarray(shade, mode="RGBA"))
    pen = ImageDraw.Draw(image)
    for river in reading.get("_found_rivers") or reading.get("rivers") or []:
        points = [(fx * plate[0], fy * plate[1]) for fx, fy in river["points"]]
        if len(points) >= 2:
            pen.line(points, fill=(96, 176, 255, 235), width=2, joint="curve")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(
        buffer.getvalue()).decode("ascii")


def _reading_palette() -> np.ndarray:
    """The reading's colours: blue sea (0), land from green to cream by its
    height (1 to 254) and its shore (255)."""
    colours = np.linspace((90, 120, 80), (240, 230, 160), 254).astype(np.uint8)
    return np.vstack(((28, 62, 104), colours, (250, 240, 210))).astype(np.uint8)


def _relief_tones(result: Mapping[str, Any], shape: Sequence[int]) -> np.ndarray:
    """How high the read ground stands, as palette tones 1 to 254, at ``shape``."""
    thumbnail_land = result["_land"]
    elevation = result["_elevation"]
    low, high = np.percentile(elevation[thumbnail_land], (2, 98)) if thumbnail_land.any() else (0, 1)
    ramp = np.clip((elevation - low) / max(high - low, 1.0), 0.0, 1.0)
    tones = Image.fromarray((1 + 253 * ramp).astype(np.uint8))
    return np.array(tones.resize((int(shape[1]), int(shape[0])), Image.Resampling.BILINEAR))


def render_preview_data_url(result: Mapping[str, Any], *, land: np.ndarray) -> str:
    """Draw the reviewed land mask with the thumbnail's relief tones."""
    tones = _relief_tones(result, land.shape)
    tones[~land] = 0
    tones[_coast(land)] = 255
    image = Image.fromarray(tones)
    image.putpalette(_reading_palette().tobytes())
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def ocean_trim_box(land: np.ndarray, ocean_margin: float
                   ) -> Optional[Tuple[float, float, float, float]]:
    """The crop, in fractions of the sheet, that keeps ``ocean_margin`` water.

    A region map is usually a continent adrift in the author's own painted
    ocean, and that ocean is what the placement controls actually resize: at
    a 66% map width, a sheet that is four-fifths water puts a continent on
    the world barely a fifth as wide as the number suggests. This interpolates
    between the land's bounding box (0.0, tight to the coast) and the whole
    sheet (1.0, exactly what was uploaded), so the author can spend the map's
    width on land instead of margin.

    Returns ``None`` when nothing would be cropped.
    """
    margin = float(ocean_margin)
    if not np.isfinite(margin):
        raise ValueError("The ocean margin to keep must be a finite number")
    keep = float(np.clip(margin, 0.0, 1.0))
    if keep >= 1.0:
        return None
    mask = np.asarray(land, dtype=bool)
    if not mask.any():
        return None
    height, width = mask.shape
    rows = np.nonzero(mask.any(axis=1))[0]
    cols = np.nonzero(mask.any(axis=0))[0]
    top, bottom = rows[0] / height, (rows[-1] + 1) / height
    left, right = cols[0] / width, (cols[-1] + 1) / width
    # Each edge travels from the coast (keep 0) out to the sheet's own edge
    # (keep 1), so the margin shrinks evenly on all four sides.
    box = (float(top * (1.0 - keep)), float(left * (1.0 - keep)),
           float(bottom + (1.0 - bottom) * keep),
           float(right + (1.0 - right) * keep))
    if box[2] - box[0] <= 0 or box[3] - box[1] <= 0:
        return None
    return box


def max_coverage_fraction(shape: Sequence[int]) -> float:
    """The widest this sheet can be placed before the pole ceiling caps it.

    A tall sheet runs out of canvas height long before it runs out of width,
    and the placement then scales the whole thing back down. Reporting the
    real ceiling keeps the width control honest: every point on it moves the
    world, and an author is told when their map is the thing setting the limit.
    """
    height = max(int(shape[0]), 1)
    width = max(int(shape[1]), 1)
    ceiling = (MAX_CANVAS_HEIGHT_SHARE * CANVAS_SHAPE[0] * width
               / (height * CANVAS_SHAPE[1]))
    return float(min(MAX_COVERAGE_FRACTION,
                     max(MIN_COVERAGE_FRACTION, ceiling)))


def _crop_to_box(array: np.ndarray,
                 box: Optional[Tuple[float, float, float, float]]) -> np.ndarray:
    """Crop any raster with a fractional box, at that raster's own size."""
    if box is None:
        return np.asarray(array)
    source = np.asarray(array)
    height, width = source.shape[:2]
    top = max(0, min(height - 1, int(np.floor(box[0] * height))))
    left = max(0, min(width - 1, int(np.floor(box[1] * width))))
    bottom = max(top + 1, min(height, int(np.ceil(box[2] * height))))
    right = max(left + 1, min(width, int(np.ceil(box[3] * width))))
    return source[top:bottom, left:right]


def ocean_trim_report(land: np.ndarray, ocean_margin: float) -> Dict[str, Any]:
    """What the trim costs and buys, in the author's own numbers."""
    mask = np.asarray(land, dtype=bool)
    box = ocean_trim_box(mask, ocean_margin)
    water = int((~mask).sum())
    if box is None:
        return {"ocean_margin": 1.0, "applied": False,
                "water_share": round(float((~mask).mean()), 4),
                "water_removed": 0.0, "sheet_kept": 1.0}
    kept = _crop_to_box(mask, box)
    kept_water = int((~kept).sum())
    return {
        "ocean_margin": round(float(np.clip(ocean_margin, 0.0, 1.0)), 4),
        "applied": True,
        "box": [round(float(v), 6) for v in box],
        "water_share": round(float((~mask).mean()), 4),
        "water_removed": round((water - kept_water) / water, 4) if water else 0.0,
        "sheet_kept": round(kept.size / max(mask.size, 1), 4),
    }


def _place_on_world_canvas(array: np.ndarray, coverage_fraction: float,
                           *, categorical: bool = False,
                           centre_latitude: float = 0.0,
                           trim: Optional[Tuple[float, float, float, float]] = None
                           ) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Place one regional source on a 2:1 global canvas with a coverage mask.

    The source is centred on the meridian and on ``centre_latitude``, kept
    whole inside the canvas: an author who drew a northern kingdom can put
    it in the north without its top row becoming the pole. ``trim`` crops the
    sheet's own ocean margin first, so the width below buys land.
    """
    source = _crop_to_box(array, trim)
    canvas_height, canvas_width = CANVAS_SHAPE
    # Never wider than the height ceiling allows: past that point every extra
    # percent of width was quietly scaled straight back off, so the control
    # moved and nothing on the world changed.
    fraction = float(np.clip(coverage_fraction, MIN_COVERAGE_FRACTION,
                             max_coverage_fraction(source.shape)))
    target_width = max(32, int(round(canvas_width * fraction)))
    target_height = max(16, int(round(
        target_width * source.shape[0] / max(source.shape[1], 1))))
    maximum_height = int(round(canvas_height * MAX_CANVAS_HEIGHT_SHARE))
    if target_height > maximum_height:
        scale = maximum_height / target_height
        target_height = maximum_height
        target_width = max(32, int(round(target_width * scale)))
    mode = "L" if categorical else "F"
    values = source.astype(np.uint8) * 255 if categorical \
        else source.astype(np.float32)
    resized = Image.fromarray(values, mode=mode).resize(
        (target_width, target_height),
        Image.Resampling.NEAREST if categorical else Image.Resampling.BILINEAR)
    resized_array = np.asarray(resized)
    if categorical:
        resized_array = resized_array >= 128
        canvas = np.zeros((canvas_height, canvas_width), dtype=bool)
    else:
        canvas = np.zeros((canvas_height, canvas_width), dtype=np.float32)
    latitude = float(np.clip(float(centre_latitude or 0.0), -80.0, 80.0))
    centre_row = (90.0 - latitude) / 180.0 * canvas_height
    top = int(round(centre_row - target_height / 2.0))
    top = max(0, min(canvas_height - target_height, top))
    left = (canvas_width - target_width) // 2
    canvas[top:top + target_height, left:left + target_width] = resized_array
    coverage = np.zeros((canvas_height, canvas_width), dtype=bool)
    coverage[top:top + target_height, left:left + target_width] = True
    return canvas, coverage, {
        # Resolved, not merely asked for: this is the width actually used,
        # after clipping and after any solve for a target land share.
        "requested_longitude_fraction": round(fraction, 3),
        "centre_latitude": round(latitude, 2),
        "placed_latitudes": [round(90.0 - (top + target_height) / canvas_height * 180.0, 2),
                             round(90.0 - top / canvas_height * 180.0, 2)],
        "canvas_shape": [canvas_height, canvas_width],
        "placed_shape": [target_height, target_width],
        "placed_bounds_pixels": [top, left, top + target_height,
                                  left + target_width],
        "imported_canvas_share": round(float(coverage.mean()), 4),
        "source_trim_box": ([round(float(v), 6) for v in trim]
                            if trim is not None else None),
    }


def _spherical_land_share(mask: np.ndarray) -> float:
    """Land as a share of the globe, weighted by each row's true width."""
    mask = np.asarray(mask, dtype=bool)
    weights = np.cos(np.pi * ((np.arange(mask.shape[0]) + 0.5) / mask.shape[0] - 0.5))
    return float((mask * weights[:, None]).sum()
                 / (weights.sum() * mask.shape[1]))


def coverage_ceiling(land, trim: Optional[Tuple[float, float, float, float]] = None
                     ) -> float:
    """The widest this map can be placed, after any ocean trim reshapes it."""
    return max_coverage_fraction(_crop_to_box(land, trim).shape)


def land_share_reach(land, latitude: float = 0.0, *,
                     trim: Optional[Tuple[float, float, float, float]] = None
                     ) -> Tuple[float, float]:
    """The smallest and largest share of the planet this map's land can be."""
    return (
        _spherical_land_share(_place_on_world_canvas(
            land, MIN_COVERAGE_FRACTION, categorical=True,
            centre_latitude=latitude, trim=trim)[0]),
        _spherical_land_share(_place_on_world_canvas(
            land, coverage_ceiling(land, trim), categorical=True,
            centre_latitude=latitude, trim=trim)[0]),
    )


def solve_coverage_fraction(land, target_land_fraction: float,
                            latitude: float = 0.0, *,
                            trim: Optional[Tuple[float, float, float, float]] = None,
                            steps: int = 24) -> float:
    """The map width whose placed land covers ``target_land_fraction`` of the planet.

    Authors think in "my continent is a twentieth of this world", not in "my
    sheet is 43% of the world's width" -- and the two are not the same number,
    because the sheet carries its own ocean and the poles carry less area than
    the equator. Placed land grows monotonically with width, so a bisection on
    the real placement gives the width that answers the author's question
    exactly, rather than an estimate that the preview then contradicts.
    """
    target = float(target_land_fraction)
    if not np.isfinite(target):
        raise ValueError("A target land share must be a finite number")
    target = float(np.clip(target, 0.0, 1.0))
    low, high = MIN_COVERAGE_FRACTION, coverage_ceiling(land, trim)
    if high <= low:
        return low
    if _spherical_land_share(_place_on_world_canvas(
            land, low, categorical=True, centre_latitude=latitude,
            trim=trim)[0]) >= target:
        return low
    if _spherical_land_share(_place_on_world_canvas(
            land, high, categorical=True, centre_latitude=latitude,
            trim=trim)[0]) <= target:
        return high
    for _step in range(max(1, int(steps))):
        middle = (low + high) / 2.0
        share = _spherical_land_share(_place_on_world_canvas(
            land, middle, categorical=True, centre_latitude=latitude,
            trim=trim)[0])
        if share < target:
            low = middle
        else:
            high = middle
        if high - low < 5e-4:
            break
    return round((low + high) / 2.0, 3)


def preview_world_placement(land, regional, fraction, latitude, fill,
                            ocean_margin: float = DEFAULT_OCEAN_MARGIN,
                            target_land_fraction: Optional[float] = None,
                            unknown: Optional[np.ndarray] = None,
                            relief: Optional[np.ndarray] = None):
    """Preview the same placed mask generation uses, with spherical area.

    ``relief`` is the reading's height tones (:func:`_relief_tones`), as large
    as ``land``. Given, the placed reading comes back in its own colours too,
    as ``globe_data_url``: the whole 2:1 world the review wraps on a globe.
    """
    if fill not in {"generated", "ocean"}:
        raise ValueError("World surroundings must be generated terrain or ocean")
    if not np.isfinite(fraction) or not np.isfinite(latitude):
        raise ValueError("Map size and latitude must be finite numbers")
    trim = ocean_trim_box(land, ocean_margin) if regional else None
    reach = ceiling = None
    if regional:
        if target_land_fraction is not None:
            fraction = solve_coverage_fraction(
                land, target_land_fraction, latitude, trim=trim)
        reach = land_share_reach(land, latitude, trim=trim)
        ceiling = coverage_ceiling(land, trim)
        mask, coverage, report = _place_on_world_canvas(
            land, fraction, categorical=True, centre_latitude=latitude,
            trim=trim)
        if unknown is not None:
            # A combined picture's uncovered parts join the surroundings.
            coverage = _mosaic_coverage(coverage, ~np.asarray(unknown, dtype=bool), report,
                                        fraction, latitude, trim)
        if relief is not None:
            relief = _place_on_world_canvas(
                relief, fraction, centre_latitude=latitude, trim=trim)[0]
    else:
        if relief is not None:
            relief = np.asarray(Image.fromarray(np.asarray(relief, np.uint8)).resize(
                (CANVAS_SHAPE[1], CANVAS_SHAPE[0]), Image.Resampling.BILINEAR))
        mask = np.asarray(Image.fromarray(np.asarray(land, np.uint8)).resize(
            (CANVAS_SHAPE[1], CANVAS_SHAPE[0]), Image.Resampling.NEAREST),
            dtype=bool)
        coverage = np.ones(mask.shape, bool)
        report = {}
    share = _spherical_land_share(mask)

    def picture(pixels):
        if regional and fill == "generated":
            pixels[~coverage] = (89, 85, 104)
        output = io.BytesIO()
        Image.fromarray(pixels).save(output, format="PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")

    pixels = np.empty((*mask.shape, 3), np.uint8)
    pixels[:] = (28, 62, 104)
    pixels[mask] = (244, 230, 162)
    if relief is not None:
        tones = np.where(mask, np.clip(relief, 1, 254), 0).astype(np.uint8)
        tones[_coast(mask)] = 255
        report["globe_data_url"] = picture(_reading_palette()[tones])
    return {**report, "enabled": regional, "fill": fill,
            "imported_land_fraction": round(share, 6),
            "land_fraction_reach": ([round(reach[0], 6), round(reach[1], 6)]
                                    if reach else None),
            "max_coverage_fraction": round(ceiling, 3) if ceiling else None,
            "ocean_trim": ocean_trim_report(land, ocean_margin) if regional else None,
            "preview_data_url": picture(pixels)}


def _cover_guided(guided: Mapping[str, Any]) -> bool:
    """Whether a guide that says what grows where (a biome or Köppen map)
    was read, which is what "follow" can follow."""
    reports = guided.get("reports") or {}
    return "biome" in reports or "koppen" in reports


def _guide_comparison(source):
    """Bound the source view for grids and TIFFs the browser cannot draw."""
    field = source['field']
    height, width = field.shape
    scale = min(1., 1024 / width, 768 / height)
    index = np.ix_(np.linspace(0, height - 1, max(1, round(height * scale)), dtype=int),
                   np.linspace(0, width - 1, max(1, round(width * scale)), dtype=int))
    if source.get('rgb') is not None:
        samples = source['rgb'][index]
        if source.get('alpha') is not None:
            samples = np.dstack((samples, source['alpha'][index]))
    else:
        samples = np.nan_to_num(field[index].astype(float))
        samples -= samples.min()
        samples /= max(1e-9, samples.max())
    out = io.BytesIO()
    Image.fromarray(np.clip(samples * 255, 0, 255).astype('uint8')).save(out, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode('ascii')


def apply_guides(source: Mapping[str, Any], cleaned: Mapping[str, Any],
                 land: np.ndarray, resolved: str, sea_level: float,
                 operations: Sequence[Mapping[str, Any]], guides: Any, *,
                 legend: Optional[Sequence[Mapping[str, Any]]] = None,
                 crop_frame: bool = True,
                 max_source_bytes: int = MAX_SOURCE_BYTES,
                 strict: bool = True) -> Dict[str, Any]:
    """The main map's reading with any guide layers laid over it.

    Returns the kind and cleaned field the foundation is written from, the
    water line it is cut at, a replacement class reading (or None), one
    report per guide and the guides' files. With no guides every value is
    the main map's own, so nothing changes. ``strict`` False (the preview)
    reports a guide that cannot be read under ``errors`` instead of refusing
    the whole reading."""
    from .import_guides import (COVER_GUIDES, biome_reading, compose_heights,
                                guide_filename, guide_summary, height_picture,
                                koppen_reading, normalise_guides, read_guide)
    inputs = normalise_guides(guides)
    result: Dict[str, Any] = {"kind": resolved, "cleaned": cleaned,
                              "sea_level": float(sea_level), "reading": None,
                              "reports": {}, "files": [], "errors": {}}
    for layer in ("height", "koppen", "biome", "tectonic", "rivers", "mountains"):
        if layer not in inputs:
            continue
        entry = inputs[layer]
        payload = entry.get("path") if entry.get("path") is not None else entry["data"]
        payload_size = _source_size(payload)
        try:
            if layer == "mountains":
                # Where mountains go (world/mountain_guide.py): strengths on
                # the sheet, placed with the map and kept beside the
                # foundation; the tectonics build the ranges there.
                from .mountain_guide import read_picture
                mountains = read_picture(payload, entry["filename"], source, operations,
                                         land, entry, crop_frame=crop_frame,
                                         max_source_bytes=max_source_bytes)
                result["mountain_guide"] = {"level": mountains["level"],
                                            "report": mountains["report"]}
                result["reports"][layer] = {**mountains["report"],
                                            "preview_data_url": mountains["preview"]}
                result["files"].append((guide_filename(layer, entry["filename"]), payload))
                continue
            if layer == "rivers":
                # Rivers, lakes and basins as drawn geometry on the sheet
                # (world/river_guide.py): placed with the map, held as the
                # world's river lines, the ground graded under them.
                from .river_guide import read as read_river_guide
                rivers = read_river_guide(payload, entry["filename"], source,
                                          operations, land, entry, review=not strict)
                result["river_guide"] = rivers["record"]
                result["reports"][layer] = {**rivers["report"], "file_bytes": payload_size,
                                            "preview_data_url": rivers["preview"]}
                result["files"].append((guide_filename(layer, entry["filename"]), payload))
                continue
            if layer in COVER_GUIDES and result["reading"] is not None:
                # A Köppen map and a biome map both say what grows where.
                raise ValueError("Not used: the Köppen climate map already says what "
                                 "grows where. Remove one of the two.")
            if layer == "tectonic":
                from .tectonic_guide import read, preview as plate_preview
                tectonic = read(payload, entry["filename"], source, operations,
                                format=entry["format"], max_source_bytes=max_source_bytes,
                                options=entry)
                painted = tectonic.pop("painted", None)
                result["tectonic_guide"] = tectonic
                result["reports"][layer] = {**tectonic["report"],
                    "file_bytes": payload_size,
                    "preview_data_url": plate_preview(tectonic["plate_id"], land)}
                if painted is not None and not strict:
                    # The lines as read over the picture, and the picture
                    # placed over the main map's land, for the align step.
                    from .tectonic_painted import align_picture, lines_picture
                    result["reports"][layer].update(
                        lines_preview_data_url=lines_picture(painted),
                        align_preview_data_url=align_picture(painted, land, operations))
                result["files"].append((guide_filename(layer, entry["filename"]), payload))
                continue
            guide = read_guide(payload, entry["filename"], source, operations,
                               kind=layer, crop_frame=crop_frame,
                               max_source_bytes=max_source_bytes)
            if layer == "height":
                field, kind, level, composed = compose_heights(land, guide)
                result.update(kind=kind, cleaned={**cleaned, "field": field, "rgb": None,
                                                  "source_precision": guide.get("source_precision")},
                              sea_level=level)
                result["reports"]["height"] = {
                    **guide["report"], **composed,
                    "preview_data_url": height_picture(field, land)}
            elif layer == "koppen":
                reading = koppen_reading(land, guide, legend)
                from .koppen_guide import MIN_RECOGNISED
                unread = float(reading.get("unrecognised", 1.0))
                if not reading.get("readable") or 1.0 - unread < MIN_RECOGNISED:
                    raise ValueError(
                        "No Köppen colours were recognised on most of your land: "
                        f"{unread:.0%} of it matched no colour of the standard "
                        "Köppen-Geiger palette. Download the colour key to check the "
                        "colours, or add the map as a biome or colour map instead.")
                result["reading"] = reading
                result["reports"]["koppen"] = {
                    **guide["report"], "read_as": "Köppen zones",
                    "classes": dict(reading.get("classes") or {}),
                    "codes": list(reading.get("codes") or []),
                    "unrecognised": reading.get("unrecognised", 0.0),
                    "seams_filled": reading.get("seams_filled", 0.0),
                    "palette": reading.get("palette"),
                    "summary": reading.get("summary", ""),
                    "preview_data_url": reading.get("preview_data_url", "")}
            else:
                reading = biome_reading(land, guide, legend)
                if not reading.get("readable"):
                    raise ValueError("No forest, grassland, desert, wetland, tundra or "
                                     "ice colours could be read from the biome guide.")
                result["reading"] = reading
                result["reports"]["biome"] = {**guide["report"],
                                              "classes": dict(reading.get("classes") or {}),
                                              "summary": reading.get("summary", ""),
                                              "preview_data_url": reading.get(
                                                  "preview_data_url", "")}
        except ValueError as exc:
            if strict:
                raise
            result["errors"][layer] = str(exc)
            if layer == "rivers" and getattr(exc, "river_palette", None):
                result["river_palette"] = exc.river_palette
            if getattr(exc, "preview", None):
                # Boundary lines refused for open ends: each one ringed.
                result.setdefault("error_previews", {})[layer] = exc.preview
            continue
        result["files"].append((guide_filename(layer, entry["filename"]), payload))
    reports = result["reports"]
    if not strict:
        # Only the review needs this image. Keep the saved recipe small.
        for layer, report in reports.items():
            entry = inputs[layer]
            if not entry["filename"].lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")):
                original = read_source(entry.get("path") or entry["data"], entry["filename"],
                                       max_source_bytes=max_source_bytes or MAX_SOURCE_BYTES)
                report["comparison_data_url"] = _guide_comparison(original)
    result["summary"] = lambda follow: guide_summary(reports, follow)
    return result


def prepare_generation(data: bytes, filename: str = "",
                       operations: Sequence[Mapping[str, Any]] = (),
                       *, kind: str = "", sea_level: Optional[float] = None,
                       ocean_sensitivity: float = 0.22,
                       max_source_bytes: int = MAX_SOURCE_BYTES,
                       complete_world: bool = False,
                       completion_fill: str = "generated",
                       coverage_fraction: float = 0.68,
                       centre_latitude: float = 0.0,
                       ocean_margin: float = DEFAULT_OCEAN_MARGIN,
                       import_rivers: Any = DEFAULT_RIVER_MODE,
                       legend: Optional[Sequence[Mapping[str, Any]]] = None,
                       answers: Optional[Mapping[str, str]] = None,
                       drawn: bool = False,
                       painted_classes: Sequence[str] = (),
                       crop_frame: bool = True,
                       guides: Optional[Mapping[str, Any]] = None,
                       follow_biomes: bool = True,
                       outcome: str = "reconstruct",
                       preserve_world: bool = False,
                       map_labels: Optional[Sequence[Mapping[str, Any]]] = None,
                       ) -> Dict[str, Any]:
    """Turn the confirmed preview into the exact foundation generation uses.

    ``map_labels`` are the names the author accepted in the review of what
    was written on the picture (:mod:`world.map_text`), positioned as
    fractions of the picture; they land on the sheet through the same frame
    crop and cleanup steps, then move with it onto the world.

    ``outcome`` is what the author wants from the map
    (:mod:`world.import_outcomes`); anything but "reconstruct" is recorded as
    ``report["outcome"]``, which the job reads into settings.

    ``guides`` are extra maps of the same area (world/import_guides.py): a
    ``height`` guide sets the heights inside the confirmed coastline and a
    ``biome`` guide replaces the colour reading; ``follow_biomes`` makes the
    biome guide's classes the biomes rather than only a climate leaning.

    This closes the most important workshop bug: its controls used to change
    the diagnostic numbers but generation still received the untouched source
    image.  The prepared mask or heightfield is now the single hand-off point,
    so the coastline the author confirms is the coastline the solver gets.
    """
    source = read_source(
        data, filename, max_source_bytes=max_source_bytes, crop_frame=crop_frame)
    if completion_fill not in {"generated", "ocean"}:
        raise ValueError("World surroundings must be generated terrain or ocean")
    if not np.isfinite(coverage_fraction) or not np.isfinite(centre_latitude):
        raise ValueError("Map size and latitude must be finite numbers")
    if source.get("rebuild_snapshot") and (operations or complete_world or (sea_level is not None and float(sea_level) != 0)):
        raise ValueError("Keep the rebuild map's original frame and zero metre waterline; use a PNG heightmap to reframe the terrain.")
    reproduction = source.get('world_reproduction') if preserve_world else None
    if reproduction is not None:
        from .world_reproduction import unpack
        with np.load(data if _is_source_path(data) else io.BytesIO(data), allow_pickle=False) as native:
            unpack(reproduction, elevation=native['elevation'], land=native['authored_land'])
    if source.get("rebuild_snapshot"):
        outcome = "as_supplied"
    detected = detect_kind(source)
    resolved = kind if kind in (
        "heightfield", "land-water", "colour-map", "elevation-metres",
        "transparent-mask", "hypsometric-map", "contour-map") \
        else detected["kind"]
    if resolved in ("colour-map", "hypsometric-map", "contour-map") \
            and source.get("rgb") is None:
        raise ValueError(f"A {resolved} interpretation needs a colour image")
    from .import_white_sea import NOTE as WHITE_SEA_NOTE, OP as WHITE_SEA, with_white_sea
    operations = with_white_sea(source, operations, kind, sea_level)
    cleaned = apply_operations(source, operations)
    sea_level, sea_level_source = resolve_sea_level(cleaned, resolved, sea_level)
    land, interpretation, specks_removed = _confirmed_land(
        cleaned, resolved, sea_level, ocean_sensitivity, operations,
        auto_mask=kind in ("", "auto"), legend=coastline_legend(legend, guides))
    if any(step.get("op") == WHITE_SEA for step in cleaned["applied"]):
        interpretation.setdefault("warnings", []).append(WHITE_SEA_NOTE)
    if (source.get("sheet") or {}).get("ice_on_top"):
        interpretation.setdefault("warnings", []).append(ICE_ON_TOP_NOTE)
    reading_legend = interpretation.get("author_legend", legend)
    # Exactly the repair the preview showed: the author confirmed a continent
    # with its rivers filled in, so that is the continent generation gets.
    land, river_reading = read_map_rivers(
        cleaned, land, import_rivers,
        categorical=bool(interpretation.get("categorical_coastline")))
    _river_ambiguity_note(interpretation, river_reading)
    river_reading = river_reading_public(river_reading)

    land_share = float(land.mean())
    if land_share < 0.005 or land_share > 0.995:
        raise ValueError(
            f"The confirmed import reads as {land_share:.1%} land. Adjust the "
            "interpretation until the preview contains both land and water.")
    # The sheet as the author confirmed it, before it is placed on a globe.
    sheet_after = {"land_share": round(land_share, 4),
                   "landmasses": _landmass_count(land),
                   "specks_removed": int(specks_removed)}

    # Guide layers: the main map keeps its coastline, a height guide supplies
    # the heights inside it and a biome guide the classes.
    guided = apply_guides(source, cleaned, land, resolved, sea_level, operations,
                          guides, legend=legend, crop_frame=crop_frame,
                          max_source_bytes=max_source_bytes)
    # The review's pictures of each read guide are not kept in the record.
    for layer_report in guided["reports"].values():
        layer_report.pop("preview_data_url", None)
    guide_land = land.copy()
    output_kind, output_cleaned = guided["kind"], guided["cleaned"]
    geojson_geometry = _geojson_summary(data, filename)
    from .import_outcomes import resolve as resolve_outcome
    outcome_record = resolve_outcome(
        outcome, {"using_kind": output_kind, "guides": {"layers": guided["reports"]},
                  "geojson_geometry": geojson_geometry},
        filename=filename, drawn=bool(drawn))

    # The map's meaning at working resolution, kept as provenance and, for
    # colour maps, as the class raster generation will honour.
    reading = (guided["reading"] if guided["reading"] is not None
               else read_map_meaning(cleaned, land, resolved, reading_legend,
                                     drawn=bool(drawn)))
    class_index = reading.pop("_class_index", None)
    reading.pop("overlay_data_url", None)
    reading.pop("preview_data_url", None)
    # A Köppen guide's raster names zones as well as cover classes.
    class_ids = reading.get("class_ids")
    # The interview's answers, resolved against the questions this map was
    # actually asked, so the record says what was chosen and what was left.
    from .import_interview import build_interview, resolve_answers
    evidence = height_evidence(output_cleaned, land, output_kind)
    from . import held_lakes
    lakes = held_lakes.carried(output_cleaned, land, output_kind)
    lake_grids = {held_lakes.ARRAY: lakes}
    if output_cleaned.get("lakes_fresh") is not None:
        lake_grids[held_lakes.FRESH_ARRAY] = np.asarray(output_cleaned["lakes_fresh"], dtype=np.uint8)
    interview = resolve_answers(answers or {}, build_interview(
        output_kind, reading, drawn=bool(drawn),
        painted_classes=[str(c) for c in painted_classes or ()
                         if isinstance(c, str)],
        evidence=evidence))

    if source.get("rebuild_snapshot"):
        # Review at the bounded working size, then carry the untouched native
        # samples into generation. A large saved world must not be silently
        # downsampled by the picture workshop's preview budget.
        if guides:
            raise ValueError("Import the rebuild map on its own; apply a new plate map after building it.")
        with np.load(data if _is_source_path(data) else io.BytesIO(data), allow_pickle=False) as archive:
            native = archive["elevation"]
            rows, columns = native.shape
            if columns != rows * 2 or not 16 <= columns <= 5760 or not 8 <= rows <= 2880:
                raise ValueError("A rebuild map must be a full 2:1 saved-world grid, at most 5760 × 2880 cells.")
            output_cleaned = {**output_cleaned, "field": native.copy()}
            land = np.asarray(archive["authored_land"], bool)
            guide_land = land.copy()
    output = io.BytesIO()
    completion = None
    # A combined picture's uncovered parts (world/import_mosaic.py): already
    # water in ``land``; left unknown, they join the world's generated
    # surroundings wherever the map is placed within a larger world.
    known = mosaic_known(cleaned, land.shape)
    unknown_gaps = complete_world and mosaic_gaps_unknown(cleaned) and not known.all()
    # The sheet's own ocean margin, dropped before the map is sized against
    # the world, so the chosen width buys the author's land and not their sea.
    trim = ocean_trim_box(land, ocean_margin) if complete_world else None
    trim_report = ocean_trim_report(land, ocean_margin) if complete_world else None
    if output_kind in ("land-water", "colour-map", "transparent-mask",
                       "contour-map"):
        coverage = None
        if complete_world:
            land, coverage, completion = _place_on_world_canvas(
                land, coverage_fraction, categorical=True,
                centre_latitude=centre_latitude, trim=trim)
            if unknown_gaps:
                coverage = _mosaic_coverage(coverage, known, completion, coverage_fraction,
                                            centre_latitude, trim)
        pixels = np.empty((*land.shape, 3), dtype=np.uint8)
        pixels[~land] = (24, 72, 156)
        pixels[land] = (255, 255, 255)
        if coverage is not None:
            pixels = np.dstack((pixels, coverage.astype(np.uint8) * 255))
            image_mode = "RGBA"
        else:
            image_mode = "RGB"
        Image.fromarray(pixels, mode=image_mode).save(
            output, format="PNG", optimize=True)
        extension = ".png"
        terrain_mode = "land-water"
        prepared_sea_level = 0.5
    elif output_kind == "elevation-metres":
        field = np.asarray(output_cleaned["field"], dtype=np.float32)
        # The reviewed categorical coastline is independent of interpolated
        # metre heights: low coasts, tiny lakes and cleanup edits must survive
        # the final simulation resize, including a combined height guide.
        authored_land = land.copy()
        coverage = None
        if complete_world:
            authored_land, _, _ = _place_on_world_canvas(
                authored_land, coverage_fraction, categorical=True,
                centre_latitude=centre_latitude, trim=trim)
            field, coverage, completion = _place_on_world_canvas(
                field, coverage_fraction, centre_latitude=centre_latitude,
                trim=trim)
            if unknown_gaps:
                coverage = _mosaic_coverage(coverage, known, completion, coverage_fraction,
                                            centre_latitude, trim)
        arrays = {"elevation": field, "authored_land": authored_land.astype(np.uint8)}
        if coverage is not None:
            arrays["coverage"] = coverage.astype(np.uint8)
        if (source.get("sheet") or {}).get("projection") in ENCLOSED_SEA_SHEETS:
            arrays["enclosed_seas"] = np.uint8(1)
        if lakes is not None:
            if completion:
                top, left, bottom, right = completion["placed_bounds_pixels"]
                for name, grid in lake_grids.items():
                    placed = np.full(completion["canvas_shape"], np.nan if name == held_lakes.ARRAY else 0,
                                     dtype=grid.dtype)
                    placed[top:bottom, left:right] = held_lakes.resized(
                        _crop_to_box(grid, trim), (bottom - top, right - left))
                    arrays[name] = placed
            else:
                arrays.update(lake_grids)
        if source.get("rebuild_snapshot"):
            arrays["cartovox_rebuild"] = np.array(json.dumps(source["rebuild_snapshot"]))
            if reproduction is not None:
                arrays["cartovox_world"] = np.frombuffer(reproduction, dtype=np.uint8)
        np.savez_compressed(output, **arrays)
        extension = ".npz"
        terrain_mode = "auto"
        prepared_sea_level = guided["sea_level"]
    else:
        field = (_hypsometric_field(output_cleaned.get("rgb"), land)
                 if output_kind == "hypsometric-map" else
                 np.clip(np.asarray(output_cleaned["field"], dtype=float), 0.0, 1.0))
        if not known.all() and field.shape == known.shape:
            # Where no section reached is water in the surface too, so a
            # smeared colour cannot rise above the water line there.
            water = min(float(guided["sea_level"]) - 0.02, 0.45)
            field = np.where(known, field, np.minimum(field, max(water, 0.0)))
        coverage = None
        prepared_land = land
        if complete_world:
            field, coverage, completion = _place_on_world_canvas(
                field, coverage_fraction, centre_latitude=centre_latitude,
                trim=trim)
            prepared_land, _, _ = _place_on_world_canvas(
                land, coverage_fraction, categorical=True,
                centre_latitude=centre_latitude, trim=trim)
            if unknown_gaps:
                coverage = _mosaic_coverage(coverage, known, completion, coverage_fraction,
                                            centre_latitude, trim)
        # Keep shallow valleys present in a high-precision heightmap. Turning
        # them into broad equal-height steps changes the drainage network.
        precise = output_kind == "heightfield" and (
            output_cleaned.get("source_precision") == "high-bit-depth grayscale")
        levels = 65535 if precise else 255
        pixels = np.rint(field * levels).astype(np.uint16 if precise else np.uint8)
        # The reader samples the coast by nearest neighbour. Round each pixel
        # to a legal grey on the side the author confirmed in the workshop.
        greys = np.arange(levels + 1, dtype=np.float32) / levels
        luminance = greys if precise else greys * 0.299 + greys * 0.587 + greys * 0.114
        first_land = int(np.searchsorted(luminance, guided["sea_level"], side="right"))
        if 0 < first_land <= levels:
            pixels = np.where(prepared_land, np.maximum(pixels, first_land),
                              np.minimum(pixels, first_land - 1))
        png_options = {}
        if coverage is not None:
            if precise:
                # Reserve an end of the scale for unplaced pixels. Keep its
                # neighbouring tone on the same side of the confirmed coast.
                clear = 65535 if first_land < 65535 else 0
                opaque = np.minimum(pixels, 65534) if clear else np.maximum(pixels, 1)
                pixels = np.where(coverage, opaque, clear)
                png_options["transparency"] = clear
            else:
                pixels = np.dstack((pixels, pixels, pixels,
                                    coverage.astype(np.uint8) * 255))
        stored = None
        span = source.get("tone_span")
        if output_kind == "heightfield" and span and not guided["reports"].get("height"):
            # The 16-bit stretch, so a build reading the file raw or in
            # metres reads the greys it stored (terrain_import).
            from PIL.PngImagePlugin import PngInfo
            from .terrain_import import STORED_TONE_SPAN_KEY
            stored = PngInfo()
            stored.add_text(STORED_TONE_SPAN_KEY, f"{float(span[0]):.6f},{float(span[1]):.6f}")
        Image.fromarray(pixels).save(
            output, format="PNG", optimize=True, **png_options,
            **({"pnginfo": stored} if stored is not None else {}))
        extension = ".png"
        terrain_mode = "heightfield"
        prepared_sea_level = guided["sea_level"]

    if class_index is not None and complete_world and completion:
        # The class raster is placed exactly where the land was placed --
        # same trim, same box; outside the import there is no reading.
        from .map_intent import NO_READING
        canvas_h, canvas_w = completion["canvas_shape"]
        top, left, bottom, right = completion["placed_bounds_pixels"]
        placed = np.asarray(Image.fromarray(
            np.asarray(_crop_to_box(class_index, trim), dtype=np.uint8),
            mode="L").resize(
                (right - left, bottom - top), Image.Resampling.NEAREST))
        canvas_classes = np.full((canvas_h, canvas_w), NO_READING, dtype=np.uint8)
        canvas_classes[top:bottom, left:right] = placed
        class_index = canvas_classes

    mountain_guide = guided.get("mountain_guide")
    if mountain_guide is not None and complete_world and completion:
        # Placed exactly where the land was placed, as the class raster is.
        canvas_h, canvas_w = completion["canvas_shape"]
        top, left, bottom, right = completion["placed_bounds_pixels"]
        placed = np.asarray(Image.fromarray(
            np.asarray(_crop_to_box(mountain_guide["level"], trim), dtype=np.uint8),
            mode="L").resize((right - left, bottom - top), Image.Resampling.NEAREST))
        canvas_level = np.zeros((canvas_h, canvas_w), dtype=np.int8)
        canvas_level[top:bottom, left:right] = placed
        mountain_guide = {**mountain_guide, "level": canvas_level}

    tectonic_guide = guided.get("tectonic_guide")
    if tectonic_guide is None and source.get("snapshot_plates") is not None:
        from .terrain_snapshot import plate_guide
        tectonic_guide = plate_guide(source["snapshot_plates"], land)
    if tectonic_guide is not None:
        from .tectonic_guide import SCHEMA_VERSION as PLATE_GUIDE_SCHEMA, resize as resize_plates
        ids = tectonic_guide["plate_id"]
        tectonic_land = guide_land
        if complete_world and completion:
            top, left, bottom, right = completion["placed_bounds_pixels"]
            placed_ids = resize_plates(_crop_to_box(ids, trim), right-left, bottom-top, whole_plates=True)
            placed_land = resize_plates(_crop_to_box(guide_land, trim), right-left, bottom-top) != 0
            ids = np.full(completion["canvas_shape"], -1, np.int16)
            tectonic_land = np.zeros(ids.shape, bool)
            ids[top:bottom, left:right] = placed_ids
            tectonic_land[top:bottom, left:right] = placed_land
            if unknown_gaps:
                known_canvas = _mosaic_coverage(np.ones(ids.shape, bool), known, completion,
                                                 coverage_fraction, centre_latitude, trim)
                ids[~known_canvas] = -1
        tectonic_guide = {"plate_id": ids, "authored_land": tectonic_land,
            "report": {**tectonic_guide["report"], "schema_version": PLATE_GUIDE_SCHEMA,
                       "supplied_height_priority": "height" in guided["reports"] or output_kind == "elevation-metres",
                       "regional": bool(complete_world)}}

    prepared = {
        "data": output.getvalue(),
        **({"world_reproduction": reproduction} if reproduction is not None else {}),
        **({"rebuild_snapshot": source["rebuild_snapshot"], "rebuild_grid": list(land.shape)} if source.get("rebuild_snapshot") else {}),
        "extension": extension,
        "terrain_image_mode": terrain_mode,
        "terrain_sea_level_fraction": float(prepared_sea_level),
        # The water line is settled here, on the same field generation gets,
        # so the reader must not run again and reach a second opinion.
        "terrain_sea_level_auto": False,
        "class_index": class_index,
        # The raster's vocabulary when it is not map_reading's own.
        "class_ids": list(class_ids) if class_ids else None,
        # How the build treats the class raster: a height guide's heights are
        # kept (no ranges raised from the colours), and a biome guide's
        # classes may be followed as biomes.
        "class_flags": {"keep_heights": "height" in guided["reports"],
                        "follow_biomes": bool(follow_biomes) and _cover_guided(guided)},
        # The guides' own files, kept in the world folder for recipes.
        "guide_files": guided["files"],
        **({"tectonic_guide": tectonic_guide} if tectonic_guide is not None else {}),
        **({"mountain_guide": mountain_guide} if mountain_guide is not None else {}),
        "report": {
            "reading": reading,
            "guides": ({"layers": guided["reports"],
                        "follow_biomes": bool(follow_biomes) and _cover_guided(guided),
                        "summary": guided["summary"](bool(follow_biomes))}
                       if guided["reports"] else None),
            # The river guide's rivers, lakes and basins in sheet fractions,
            # placed on the world by the job (world/river_guide.py).
            **({"river_guide": guided["river_guide"]} if guided.get("river_guide") else {}),
            "schema_version": SCHEMA_VERSION,
            "source_filename": str(filename or ""),
            "source_shape": source["shape"],
            **({"azgaar": source["azgaar"]} if source.get("azgaar") else {}),
            **({"merak": source["merak"]} if source.get("merak") else {}),
            # What the file's coordinates were, when they were reprojected or
            # read on another datum (world/crs.py).
            **({"source_crs": source["crs"]} if source.get("crs") else {}),
            "source_frame": source.get("frame"),
            "working_shape": [int(v) for v in land.shape],
            **({"sheet": source["sheet"]} if source.get("sheet") else {}),
            "detected": detected,
            "using_kind": resolved,
            "sea_level": round(float(sea_level), 4),
            "sea_level_source": sea_level_source,
            "interpretation": interpretation,
            "operations": cleaned["applied"],
            "rejected_operations": cleaned["rejected"],
            "specks_removed": int(specks_removed),
            "realized_land_fraction": round(land_share, 6),
            "map_rivers": river_reading,
            "interview": interview,
            "world_completion": {
                "enabled": bool(complete_world),
                "fill": completion_fill,
                **(completion or {}),
                "ocean_trim": trim_report,
                "outside_import": (
                    ("Generated terrain" if completion_fill == "generated" else "Ocean")
                    + " surrounds the placed source with an exterior transition; "
                    "the confirmed source is unchanged inside its coverage."
                    + ("" if trim is None else
                       f" {trim_report['water_removed']:.0%} of the sheet's own "
                       "water was trimmed away before it was placed.")
                    if complete_world else
                    "The confirmed source covers the complete planet."),
            },
            "note": ("This prepared foundation is the exact mask or surface "
                     "used by generation. The untouched upload is archived "
                     "beside it for recovery."),
            # Which map file each part of a combined picture came from.
            **({"mosaic": _mosaic_record(cleaned, known, unknown_gaps, completion_fill)}
               if cleaned.get("mosaic") else {}),
            # The same four lists the workshop showed, from what generation
            # actually received; saved with the world as import_report.md.
            "import_report": import_report(_report_inputs := {
                "using_kind": resolved, "detected": detected,
                "sea_level": sea_level, "sea_level_source": sea_level_source,
                "interpretation": interpretation, "applied": cleaned["applied"],
                "after": sheet_after, "reading": reading, "map_rivers": river_reading,
                "placement": ({"enabled": True, "fill": completion_fill,
                               **(completion or {}), "ocean_trim": trim_report or {}}
                              if complete_world else {"enabled": False}),
                "plan": rebuild_plan(resolved),
                "height_evidence": evidence,
                "level_sea": level_sea(output_cleaned, land, output_kind),
                "lakes_carried": held_lakes.count(lakes),
                "height_answers": interview.get("settings") or {},
                "source": {"filename": str(filename or ""), "shape": source["shape"],
                           "frame": source.get("frame"),
                           **({"crs": source["crs"]} if source.get("crs") else {}),
                           **({"vector": source["vector"]} if source.get("vector") else {})},
                "geojson_geometry": geojson_geometry,
                "azgaar": source.get("azgaar"),
                "merak": source.get("merak"),
                "outcome": outcome_record,
                "guides": {"layers": guided["reports"], "errors": {},
                           "follow_biomes": bool(follow_biomes) and _cover_guided(guided)},
                **({"mosaic": _mosaic_record(cleaned, known, unknown_gaps, completion_fill)}
                   if cleaned.get("mosaic") else {}),
            }),
        },
    }
    if source.get("rebuild_snapshot", {}).get("drawn_canvas"):
        prepared["report"]["drawn_canvas"] = source["rebuild_snapshot"]["drawn_canvas"]
    if outcome_record is not None:
        prepared["report"]["outcome"] = outcome_record
    if map_labels:
        names = _placed_map_labels(map_labels, source, operations,
                                   prepared["report"]["world_completion"])
        if names is not None:
            prepared["report"]["map_labels"] = names
            prepared["report"]["import_report"] = import_report({
                **_report_inputs, "map_labels": names})
    return prepared


def _mosaic_coverage(coverage: np.ndarray, known: np.ndarray, _completion: Mapping[str, Any],
                     coverage_fraction: float, centre_latitude: float, trim) -> np.ndarray:
    """The placed coverage less a combined picture's uncovered parts, placed
    exactly as the land was, so the world generates them with its
    surroundings instead of reading them as sea."""
    placed_known, _coverage, _report = _place_on_world_canvas(
        known, coverage_fraction, categorical=True,
        centre_latitude=centre_latitude, trim=trim)
    return np.asarray(coverage, dtype=bool) & np.asarray(placed_known, dtype=bool)


def _mosaic_record(cleaned: Mapping[str, Any], known: np.ndarray,
                   unknown_gaps: bool, fill: str = "generated") -> Dict[str, Any]:
    """The combined picture's provenance, as the picture itself carries it,
    and what became of the parts no section covers."""
    marker = dict(cleaned.get("mosaic") or {})
    marker["uncovered_share"] = round(float(1.0 - np.asarray(known, dtype=bool).mean()), 6)
    marker["uncovered_read_as"] = ("sea" if not unknown_gaps else
                                   "generated" if fill == "generated" else "ocean")
    return marker


def _placed_map_labels(accepted: Sequence[Mapping[str, Any]], source: Mapping[str, Any],
                       operations: Sequence[Mapping[str, Any]],
                       completion: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The review's accepted names, on the sheet and then on the world.

    Kept beside the drawn canvas rather than inside it: an image import is
    not a drawing, and the reseed and recipe paths read ``drawn_canvas`` as
    "the author drew this sheet". The readers that place towns and letter
    labels read both (`world.drawn_rivers.drawn_cities_from_recipe`,
    `world.lore_map`).
    """
    from .drawn_rivers import place_geometry
    from .map_text import normalise_accepted, sheet_geometry
    geometry = sheet_geometry(
        accepted, frame=source.get("frame"), shape=source["shape"],
        working_shape=source.get("working_shape") or list(np.shape(source["field"])),
        operations=operations)
    if not geometry["labels"] and not geometry["cities"] and not geometry["outside"]:
        return None
    source_geometry = {"labels": geometry["labels"], "cities": geometry["cities"]}
    placed = place_geometry(source_geometry, completion or {})
    return {
        **({"source_geometry": source_geometry} if (completion or {}).get("enabled") else {}),
        "source": "map_text",
        # The review itself, on the picture, so a finished world saved as a
        # recipe carries the names the author accepted (world/world_recipe.py).
        "accepted": normalise_accepted(accepted),
        "labels": placed["labels"],
        "cities": placed["cities"],
        "label_count": len(placed["labels"]),
        "city_count": len(placed["cities"]),
        "outside_sheet": int(geometry["outside"]),
    }


def json_safe(result: Mapping[str, Any]) -> Dict[str, Any]:
    """The reportable part, with the rasters left behind."""
    return {key: value for key, value in result.items()
            if not key.startswith("_")}
