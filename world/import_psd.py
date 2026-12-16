"""Photoshop files as an import: each layer given a part to play.

Map-makers who paint in Photoshop keep the land, the heights, the rivers and
the lettering on separate layers of one .psd. Until now they exported each
layer to a PNG by hand before the import could read it. This module reads
the .psd itself and does that export for them:

* :func:`list_layers` names every layer, with a small picture of where it
  sits on the sheet and a suggested part for it read from its name (land →
  the main map, rivers → the river guide, labels → left out), and
* :func:`extract` writes each chosen layer as a canvas-sized PNG, placed at
  its own offset, so it lines up with the others exactly as it does in
  Photoshop. The browser then hands those PNGs to the ordinary import as if
  the author had chosen them one by one: the same readers, the same saved
  sources, the same rebuilds.

Pillow reads the header and the flattened picture, and decodes PackBits
rows. The layer records are read here, because Pillow's own layer reader
takes each layer's channels in RGBA order where Photoshop stores the
transparency first, and loses its place after a layer with a mask.

What is refused, each with a plain reason: 16- and 32-bit documents, large
documents (.psb), and sheets past the import's pixel limit. CMYK and Lab
documents are converted to RGB. Layer effects, adjustment layers, blend
modes and masks are not applied: pixels are read as painted.
"""

from __future__ import annotations

import base64
import io
import os
import re
import struct
import unicodedata
import zlib
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .import_picture import WHOLE_DECODE_PIXELS

#: Parts a layer can play. ``main`` is the map whose coastline the world is
#: built on; the rest are world/import_guides.py GUIDE_KINDS.
ROLES = ("main", "height", "mountains", "rivers", "biome", "koppen", "tectonic")
IGNORE = "ignore"
#: The row that stands for Photoshop's own flattened picture.
COMPOSITE_ID = "composite"
#: How large each layer's picture in the list is drawn, on its longer side.
THUMBNAIL_SIDE = 96
#: A file with more layer records than this is refused rather than listed.
MAX_LAYER_RECORDS = 400
#: Photoshop colour modes (header field) this reader knows.
_GREY_MODES = {1, 8}          # greyscale, duotone (read as its grey)
_RGB, _CMYK, _LAB = 3, 4, 9
_FLAT_ONLY_MODES = {0, 2, 7}  # bitmap, indexed, multichannel: no layers
#: Additional-information keys of adjustment and fill layers, whose look is
#: worked out by Photoshop rather than painted; they are not listed.
_ADJUSTMENT_KEYS = {b"levl", b"curv", b"brit", b"hue ", b"hue2", b"blnc", b"vibA",
                    b"mixr", b"selc", b"thrs", b"post", b"phfl", b"nvrt", b"grdm",
                    b"expA", b"blwh", b"clrL", b"CgEd", b"SoCo", b"GdFl", b"PtFl"}


class PsdError(ValueError):
    """A Photoshop file this import cannot take, with a code the browser
    turns into a translated sentence."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# --- reading names -------------------------------------------------------

#: Words a layer's name is matched on, after lower-casing and dropping
#: accents (Köppen → koppen, Höhe → hohe, płyty → plyty). English first,
#: then German, French, Spanish, Portuguese and Polish. A word of five or
#: more letters also matches as the start of a longer one ("heightmap",
#: "Höhenkarte"); shorter words match only whole.
_ROLE_WORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("height", ("height", "heights", "heightmap", "elevation", "relief", "dem",
                "altitude", "topography", "hohe", "hoehe", "hohen", "hoehen",
                "hauteur", "altura", "elevacion", "relieve", "altitud",
                "elevacao", "relevo", "wysokosc", "wysokosci", "rzezba")),
    ("mountains", ("mountain", "mountains", "range", "ranges", "berg", "berge",
                   "gebirge", "montagne", "montagnes", "massif", "chaine",
                   "chaines", "montana", "montanas", "sierra", "cordillera",
                   "montanha", "montanhas", "serra", "cordilheira", "gora",
                   "gory", "pasmo")),
    ("rivers", ("river", "rivers", "lake", "lakes", "fluss", "flusse", "fluesse",
                "see", "seen", "riviere", "rivieres", "fleuve", "fleuves", "lac",
                "lacs", "rio", "rios", "lago", "lagos", "rzeka", "rzeki",
                "jezioro", "jeziora")),
    ("koppen", ("koppen", "koeppen", "climate", "climates", "klima", "climat",
                "climats", "clima", "climas", "klimat")),
    ("biome", ("biome", "biomes", "vegetation", "biom", "bioma", "biomas",
               "vegetacion", "vegetacao", "biomy", "roslinnosc")),
    ("tectonic", ("plate", "plates", "tectonic", "tectonics", "platte", "platten",
                  "tektonik", "plaque", "plaques", "tectonique", "placa", "placas",
                  "tectonica", "plyta", "plyty", "tektonika")),
    ("main", ("land", "landmass", "landmasses", "coast", "coasts", "coastline",
              "coastlines", "sea", "seas", "ocean", "oceans", "water", "watermask",
              "kuste", "kueste", "meer", "ozean", "wasser", "festland", "terre",
              "terres", "cote", "cotes", "mer", "eau", "tierra", "costa", "mar",
              "oceano", "agua", "terra", "lad", "wybrzeze", "morze", "woda")),
)
_PREFIX_LENGTH = 5


def _words(name: str) -> List[str]:
    """A layer name as plain lower-case words, accents dropped."""
    text = unicodedata.normalize("NFKD", str(name or "").lower().replace("ł", "l"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("ß", "ss")
    return [word for word in re.split(r"[^a-z]+", text) if word]


def suggest_role(name: str) -> str:
    """The part a layer's name suggests, or ``"ignore"``.

    Checked in order, so "River water" is the river guide rather than the
    main map, and "Mountain heights" is the heightmap.
    """
    words = _words(name)
    for role, vocabulary in _ROLE_WORDS:
        for word in words:
            for known in vocabulary:
                if word == known or (len(known) >= _PREFIX_LENGTH and word.startswith(known)):
                    return role
    return IGNORE


# --- the file ------------------------------------------------------------

class _Reader:
    """Big-endian reads over the file's bytes, refusing to run past them."""

    def __init__(self, data: bytes, position: int = 0):
        self.data = data
        self.position = position

    def take(self, count: int) -> bytes:
        if count < 0 or self.position + count > len(self.data):
            raise PsdError("damaged", "This Photoshop file ends early; save it again and retry.")
        chunk = self.data[self.position:self.position + count]
        self.position += count
        return chunk

    def unpack(self, layout: str):
        values = struct.unpack(">" + layout, self.take(struct.calcsize(">" + layout)))
        return values if len(values) > 1 else values[0]


def is_psd(data: bytes) -> bool:
    return bytes(data[:4]) == b"8BPS"


def _header(data: bytes) -> Dict[str, int]:
    if not is_psd(data) or len(data) < 26:
        raise PsdError("not_psd", "That is not a Photoshop .psd file.")
    reader = _Reader(data, 4)
    version = reader.unpack("H")
    reader.take(6)
    channels, height, width, depth, mode = reader.unpack("HIIHH")
    if version == 2:
        raise PsdError("psb", "This is a Photoshop Large Document (.psb). Save a copy "
                              "as a .psd, or export its layers as PNG files.")
    if version != 1:
        raise PsdError("not_psd", "That is not a Photoshop .psd file.")
    if depth in (16, 32):
        raise PsdError("deep", "This Photoshop file uses 16 or 32 bits per channel. Save "
                               "a copy as 8 bits per channel, or export the heightmap "
                               "as a 16-bit PNG.")
    if depth not in (1, 8):
        raise PsdError("unsupported", f"This Photoshop file uses {depth} bits per channel, "
                                      "which CartoVox cannot read.")
    if mode not in _GREY_MODES | _FLAT_ONLY_MODES | {_RGB, _CMYK, _LAB}:
        raise PsdError("unsupported", "This Photoshop file's colour mode cannot be read; "
                                      "convert it to RGB first.")
    if width * height <= 0:
        raise PsdError("damaged", "This Photoshop file has no pixels.")
    if width * height > WHOLE_DECODE_PIXELS:
        raise PsdError("too_large", "This Photoshop file has too many pixels to decode "
                                    "safely; resize it below 80 megapixels first.")
    return {"channels": channels, "height": height, "width": width,
            "depth": depth, "mode": mode}


def _pascal_name(reader: _Reader) -> str:
    length = reader.unpack("B")
    raw = reader.take(length)
    # The name is padded so that it and its length byte fill whole 4s.
    reader.take((4 - (length + 1) % 4) % 4)
    return raw.decode("latin-1", "replace")


def _records(data: bytes) -> List[Dict[str, Any]]:
    """Every layer record, bottom of the stack first, with where each
    channel's bytes are. Empty for a file without layers."""
    reader = _Reader(data, 26)
    reader.take(reader.unpack("I"))          # colour mode data
    reader.take(reader.unpack("I"))          # image resources
    section_length = reader.unpack("I")
    if not section_length:
        return []
    section_end = reader.position + section_length
    info_length = reader.unpack("I")
    if not info_length:
        return []
    count = abs(reader.unpack("h"))
    if count > MAX_LAYER_RECORDS:
        raise PsdError("too_many_layers", f"This Photoshop file has more than "
                                          f"{MAX_LAYER_RECORDS} layers; merge some first.")
    records = []
    for _ in range(count):
        top, left, bottom, right = reader.unpack("iiii")
        channel_count = reader.unpack("H")
        if channel_count > 56:
            raise PsdError("damaged", "This Photoshop file's layers could not be read.")
        channels = [reader.unpack("hI") for _ in range(channel_count)]
        if reader.take(4) != b"8BIM":
            raise PsdError("damaged", "This Photoshop file's layers could not be read.")
        blend = reader.take(4)
        opacity, _clipping, flags, _filler = reader.unpack("BBBB")
        extra_length = reader.unpack("I")
        extra_end = reader.position + extra_length
        reader.take(reader.unpack("I"))      # layer mask data
        reader.take(reader.unpack("I"))      # blending ranges
        name = _pascal_name(reader)
        keys = set()
        section = 0
        while reader.position + 12 <= extra_end:
            signature = reader.take(4)
            if signature not in (b"8BIM", b"8B64"):
                break
            key = reader.take(4)
            length = reader.unpack("I")
            body = _Reader(reader.take(min(length, extra_end - reader.position)))
            keys.add(key)
            if key == b"luni" and length >= 4:
                characters = body.unpack("I")
                text = body.take(min(characters * 2, len(body.data) - 4))
                name = text.decode("utf-16-be", "replace").rstrip("\x00") or name
            elif key in (b"lsct", b"lsdk") and length >= 4:
                section = body.unpack("I")
        reader.position = extra_end
        records.append({
            "name": name, "box": (left, top, right, bottom), "channels": channels,
            # Bit 1 set is a hidden layer.
            "visible": not (flags & 0x02), "section": section,
            # Kept for reading a file back; the import itself paints as painted.
            "blend": blend.decode("latin-1"), "opacity": opacity,
            "adjustment": bool(keys & _ADJUSTMENT_KEYS),
        })
    # The channels' bytes follow every record, layer by layer, each channel
    # in the order its record listed it, each led by its own compression.
    for record in records:
        located = []
        for channel_id, length in record["channels"]:
            located.append((channel_id, reader.position, length))
            reader.take(length)
        record["channels"] = located
    if reader.position > section_end:
        raise PsdError("damaged", "This Photoshop file's layers could not be read.")
    return records


def _channel(data: bytes, start: int, length: int, width: int, height: int) -> np.ndarray:
    """One channel of a layer, as a (height, width) uint8 array."""
    if length < 2:
        raise PsdError("damaged", "This Photoshop file's layers could not be read.")
    compression = struct.unpack(">H", data[start:start + 2])[0]
    body = data[start + 2:start + length]
    try:
        if compression == 0:
            if len(body) < width * height:
                raise ValueError("short")
            return np.frombuffer(body, np.uint8, width * height).reshape(height, width)
        if compression == 1:
            # A byte count per row, then the rows in PackBits.
            counts = np.frombuffer(body, ">u2", height)
            rows = body[2 * height:2 * height + int(counts.sum())]
            image = Image.frombytes("L", (width, height), rows, "packbits", "L")
            return np.asarray(image)
        if compression in (2, 3):
            # ZIP, without and with row prediction; bounded by the layer size.
            inflate = zlib.decompressobj()
            raw = inflate.decompress(body, width * height + 1)
            if len(raw) != width * height:
                raise ValueError("short")
            values = np.frombuffer(raw, np.uint8).reshape(height, width)
            return np.cumsum(values, axis=1, dtype=np.uint8) if compression == 3 else values
    except (ValueError, zlib.error) as exc:
        raise PsdError("damaged", "This Photoshop file's layers could not be read.") from exc
    raise PsdError("damaged", "This Photoshop file's layers could not be read.")


def _to_rgb(image: Image.Image) -> Image.Image:
    """CMYK and Lab pictures in RGB; others in RGB, RGBA, L or LA."""
    if image.mode == "LAB":
        from PIL import ImageCms
        transform = ImageCms.buildTransformFromOpenProfiles(
            ImageCms.createProfile("LAB"), ImageCms.createProfile("sRGB"), "LAB", "RGB")
        return ImageCms.applyTransform(image, transform)
    if image.mode in ("RGB", "RGBA", "L", "LA"):
        return image
    if image.mode == "P" and "transparency" in image.info:
        return image.convert("RGBA")
    return image.convert("RGB")


def _layer_image(data: bytes, record: Mapping[str, Any], mode: int) -> Optional[Image.Image]:
    """A layer's own pixels at its own box size, in RGBA or LA, or None for
    a layer with no pixels (an adjustment, an empty layer, a group's ends)."""
    left, top, right, bottom = record["box"]
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return None
    if width * height > WHOLE_DECODE_PIXELS:
        raise PsdError("too_large", "A layer in this Photoshop file has too many pixels "
                                    "to decode safely; resize it below 80 megapixels first.")
    planes: Dict[int, np.ndarray] = {}
    for channel_id, start, length in record["channels"]:
        # -2 and -3 are masks, whose own boxes differ; they are not applied.
        if channel_id >= -1:
            planes[channel_id] = _channel(data, start, length, width, height)
    colour_ids = {_RGB: (0, 1, 2), _CMYK: (0, 1, 2, 3), _LAB: (0, 1, 2)}.get(mode, (0,))
    if not any(index in planes for index in colour_ids):
        return None
    blank = np.zeros((height, width), np.uint8)
    alpha = planes.get(-1, np.full((height, width), 255, np.uint8))
    colours = [planes.get(index, blank) for index in colour_ids]
    if mode == _CMYK:
        # Photoshop stores ink as 255 minus the amount.
        colours = [255 - plane for plane in colours]
        picture = Image.merge("CMYK", [Image.fromarray(p) for p in colours]).convert("RGB")
    elif mode == _LAB:
        picture = _to_rgb(Image.merge("LAB", [Image.fromarray(p) for p in colours]))
    elif mode == _RGB:
        picture = Image.merge("RGB", [Image.fromarray(p) for p in colours])
    else:
        return Image.merge("LA", [Image.fromarray(colours[0]), Image.fromarray(alpha)])
    picture.putalpha(Image.fromarray(alpha))
    return picture


def _on_canvas(layer: Image.Image, box: Sequence[int], size: Tuple[int, int],
               scale: float = 1.0) -> Image.Image:
    """The layer placed at its own offset on a transparent sheet the size of
    the document (or that sheet scaled by ``scale``)."""
    mode = "LA" if layer.mode == "LA" else "RGBA"
    width, height = size
    sheet = Image.new(mode, (max(1, round(width * scale)), max(1, round(height * scale))))
    left, top, right, bottom = box
    if scale != 1.0:
        layer = layer.resize((max(1, round((right - left) * scale)),
                              max(1, round((bottom - top) * scale))),
                             Image.Resampling.BILINEAR)
    sheet.paste(layer, (round(left * scale), round(top * scale)))
    return sheet


def _composite(data) -> Image.Image:
    """Photoshop's own flattened picture, read by Pillow."""
    try:
        src = data if isinstance(data, (str, os.PathLike)) else io.BytesIO(data)
        with Image.open(src, formats=("PSD",)) as image:
            image.load()
            return _to_rgb(image.copy())
    except (OSError, SyntaxError, KeyError, ValueError, struct.error,
            Image.DecompressionBombError) as exc:
        raise PsdError("damaged", "This Photoshop file could not be read; save it "
                                  "again with Maximize Compatibility on.") from exc


def _is_blank(image: Image.Image) -> bool:
    return all(low == high for low, high in (
        image.getextrema() if len(image.getbands()) > 1 else [image.getextrema()]))


# --- the layer tree --------------------------------------------------------

def _tree(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Layers and groups, top of the stack first, as Photoshop lists them.

    A group is stored bottom-up: an end marker, its members, then a folder
    record carrying the group's name. Members of a group are its children.
    """
    stack: List[List[Dict[str, Any]]] = [[]]
    for index, record in enumerate(records):
        if record["section"] == 3:
            stack.append([])
        elif record["section"] in (1, 2) and len(stack) > 1:
            members = stack.pop()
            stack[-1].append({"index": index, "record": record, "group": True,
                              "children": members[::-1]})
        else:
            stack[-1].append({"index": index, "record": record, "group": False})
    # An unclosed group's members still belong to the file.
    while len(stack) > 1:
        members = stack.pop()
        stack[-1].extend(members)
    return stack[0][::-1]


def _pixel_layers(node: Mapping[str, Any], hidden: bool = False):
    """(record, shown) for every pixel layer under a node, bottom first."""
    record = node["record"]
    shown = record["visible"] and not hidden
    if not node["group"]:
        yield record, shown
        return
    for child in node["children"][::-1]:
        yield from _pixel_layers(child, not shown)


def _rows(tree: List[Dict[str, Any]], depth: int = 0, hidden: bool = False):
    for node in tree:
        record = node["record"]
        shown = record["visible"] and not hidden
        yield node, depth, shown
        if node["group"]:
            yield from _rows(node["children"], depth + 1, not shown)


def _node_image(data: bytes, node: Mapping[str, Any], header: Mapping[str, int],
                scale: float = 1.0) -> Optional[Image.Image]:
    """A layer, or a group flattened from its members, on the document's
    sheet. A group stacks the members that show inside it, in plain alpha
    without their blend modes, whether or not the group itself is hidden;
    a group whose members are all hidden stacks every one of them."""
    size = (header["width"], header["height"])
    if not node["group"]:
        layer = _layer_image(data, node["record"], header["mode"])
        return None if layer is None else _on_canvas(layer, node["record"]["box"], size, scale)
    members = [member for child in node["children"][::-1] for member in _pixel_layers(child)]
    only_shown = any(shown for _, shown in members)
    sheet = None
    for record, shown in members:
        if (only_shown and not shown) or not _has_pixels(record):
            continue
        layer = _layer_image(data, record, header["mode"])
        if layer is None:
            continue
        placed = _on_canvas(layer, record["box"], size, scale).convert("RGBA")
        sheet = placed if sheet is None else Image.alpha_composite(sheet, placed)
    return sheet


def _flattened(data: bytes, tree: List[Dict[str, Any]], header: Mapping[str, int],
               scale: float = 1.0) -> Optional[Image.Image]:
    """The visible layers stacked, for a file saved without a flattened
    picture of its own (Maximize Compatibility off)."""
    return _node_image(data, {"group": True, "children": tree}, header, scale)


def _thumbnail(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _png(image: Image.Image) -> bytes:
    """A layer as the PNG the author would have exported: without an alpha
    channel when every pixel is opaque."""
    if image.mode in ("RGBA", "LA") and image.getextrema()[-1][0] == 255:
        image = image.convert(image.mode[:-1])
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=6)
    return buffer.getvalue()


# --- the two steps ---------------------------------------------------------

def _open(data: bytes) -> Tuple[Dict[str, int], List[Dict[str, Any]], List[Dict[str, Any]]]:
    header = _header(data)
    records = [] if header["mode"] in _FLAT_ONLY_MODES else _records(data)
    tree = _tree(records)
    return header, records, tree


def _has_pixels(record: Mapping[str, Any]) -> bool:
    left, top, right, bottom = record["box"]
    return (right > left and bottom > top and not record["section"]
            and not record["adjustment"]
            and any(channel_id >= 0 for channel_id, *_ in record["channels"]))


def _listed(tree: List[Dict[str, Any]]):
    """The rows the author chooses from: pixel layers and the groups that
    hold any, each with its depth and whether it shows."""
    for node, depth, shown in _rows(tree):
        if node["group"]:
            if any(_has_pixels(record) for record, _ in _pixel_layers(node)):
                yield node, depth, shown
        elif _has_pixels(node["record"]):
            yield node, depth, shown


def _row_id(node: Mapping[str, Any]) -> str:
    return f"{'group' if node['group'] else 'layer'}-{node['index']}"


def _stem(filename: str) -> str:
    stem = os.path.splitext(os.path.basename(str(filename or "")))[0]
    return _safe(stem) or "photoshop-map"


def _safe(text: str) -> str:
    return re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", " ", str(text or "")).strip()[:80]


def list_layers(data: bytes, filename: str = "") -> Dict[str, Any]:
    """The file's layers to choose from, or its one picture when it has no
    layers to choose between.

    Returns ``{"psd": {...}, "flat": bool, "rows": [...], "notes": [...]}``;
    a flat file carries ``main`` (its picture as a PNG) instead of rows.
    """
    header, records, tree = _open(data)
    listed = list(_listed(tree))
    notes = []
    if header["mode"] == _CMYK:
        notes.append("cmyk")
    elif header["mode"] == _LAB:
        notes.append("lab")
    pixel_layers = [node for node, _, _ in listed if not node["group"]]
    summary = {"name": os.path.basename(str(filename or ""))[:160],
               "width": header["width"], "height": header["height"],
               "layers": len(pixel_layers)}
    if len(pixel_layers) <= 1:
        # A file with no layers, or only its background, is one picture.
        main = extract(data, filename, {COMPOSITE_ID: "main"})["main"]
        return {"psd": summary, "flat": True, "rows": [], "notes": notes, "main": main}
    longest = max(header["width"], header["height"])
    scale = min(1.0, THUMBNAIL_SIDE / longest)
    composite = _composite(data)
    if _is_blank(composite) and records:
        notes.append("no_composite")
        composite = _flattened(data, tree, header, scale) or composite
    else:
        composite = composite.resize(
            (max(1, round(header["width"] * scale)), max(1, round(header["height"] * scale))),
            Image.Resampling.BILINEAR)
    rows = [{"id": COMPOSITE_ID, "name": "", "kind": COMPOSITE_ID, "depth": 0,
             "visible": True, "thumbnail": _thumbnail(composite), "suggested": IGNORE}]
    taken = set()
    # The depth of a group given a part: its members are already in it.
    claimed = None
    for node, depth, shown in listed:
        record = node["record"]
        if claimed is not None and depth <= claimed:
            claimed = None
        role = suggest_role(record["name"])
        if not shown or claimed is not None or role in taken:
            role = IGNORE
        if role != IGNORE:
            taken.add(role)
            if node["group"]:
                claimed = depth
        picture = _node_image(data, node, header, scale)
        rows.append({
            "id": _row_id(node), "name": record["name"],
            "kind": "group" if node["group"] else "layer",
            "depth": depth, "visible": bool(shown),
            "thumbnail": _thumbnail(picture) if picture is not None else "",
            "suggested": role,
        })
    if "main" not in taken:
        rows[0]["suggested"] = "main"
    return {"psd": summary, "flat": False, "rows": rows, "notes": notes}


def extract(data: bytes, filename: str, roles: Mapping[str, str]) -> Dict[str, Any]:
    """The chosen layers as canvas-sized PNGs, ready for the ordinary import.

    ``roles`` is ``{row id: part}``; exactly one row is the main map and no
    part is given twice. Returns ``{"main": {name, size, data_url},
    "guides": {kind: {...}}}``.
    """
    chosen: Dict[str, str] = {}
    for row, role in (roles or {}).items():
        role = str(role or IGNORE)
        if role == IGNORE:
            continue
        if role not in ROLES:
            raise PsdError("roles", f"Unknown layer part {role!r}.")
        if role in chosen:
            raise PsdError("roles", "Give each part to one layer only.")
        chosen[role] = str(row)
    if "main" not in chosen:
        raise PsdError("roles", "Choose one layer as the main map.")
    header, _records_, tree = _open(data)
    nodes = {_row_id(node): node for node, _, _ in _listed(tree)}
    stem = _stem(filename)
    out: Dict[str, Any] = {"main": None, "guides": {}}
    for role, row in chosen.items():
        if row == COMPOSITE_ID:
            picture = _composite(data)
            if _is_blank(picture) and nodes:
                picture = _flattened(data, tree, header) or picture
            name = f"{stem}.png"
        else:
            node = nodes.get(row)
            if node is None:
                raise PsdError("roles", "A chosen layer is not in this Photoshop file.")
            picture = _node_image(data, node, header)
            if picture is None:
                raise PsdError("roles", "A chosen layer has no pixels.")
            name = f"{stem} - {_safe(node['record']['name']) or 'layer'}.png"
        png = _png(picture)
        entry = {"name": name, "size": len(png),
                 "data_url": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}
        if role == "main":
            out["main"] = entry
        else:
            out["guides"][role] = entry
    return out


def decode(data_url: Any, max_bytes: int) -> bytes:
    """The browser's base64 data URL as bytes, within the import's limit."""
    header, _, encoded = str(data_url or "").partition(",")
    if not header.startswith("data:") or not header.endswith(";base64"):
        raise PsdError("damaged", "Send the Photoshop file as base64 data.")
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise PsdError("damaged", "The Photoshop file could not be decoded.") from exc
    if len(data) > int(max_bytes):
        raise PsdError("too_large", f"That file is larger than the "
                                    f"{int(max_bytes) // (1024 * 1024)} MB limit.")
    return data


def open_source(body: Mapping[str, Any], max_bytes: int):
    """Context manager yielding bytes or a read-only mmap view of an uploaded PSD."""
    from contextlib import contextmanager
    import mmap
    from .upload_stream import UploadError, resolve_upload

    @contextmanager
    def _ctx():
        uid = body.get("upload_id")
        if uid:
            try:
                uploaded = resolve_upload(str(uid))
            except UploadError as exc:
                raise PsdError("damaged", str(exc)) from exc
            if uploaded.size > int(max_bytes):
                raise PsdError("too_large", f"That file is larger than the "
                                            f"{int(max_bytes) // (1024 * 1024)} MB limit.")
            with open(uploaded.path, "rb") as handle:
                if uploaded.size == 0:
                    yield b""
                else:
                    mm = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
                    try:
                        yield mm
                    finally:
                        mm.close()
        else:
            yield decode(body.get("data_url"), max_bytes)

    return _ctx()
