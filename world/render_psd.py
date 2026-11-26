"""Render Studio sheets as one layered Photoshop file.

A finished Render Studio bundle is a folder of loose PNGs, one per layer,
and a README that says which blend mode each one wants. An author who works
on in Photoshop wants those as layers of one document instead, already in
order and already blended. This module writes that document:

* every layer of the sheet as a raster layer, bottom of the stack first as
  the bundle composites them, with its name, its opacity, its blend mode
  under Photoshop's own key, and its own transparency;
* the flattened sheet as the file's composite picture, which is what Finder,
  Explorer and every program that does not read layers shows;
* 8 bits a channel in RGB, tagged sRGB, PackBits-compressed like
  Photoshop's own files.

The bundle bakes each layer's opacity into its PNG's alpha. Here it is taken
back out of the pixels and written as the layer's opacity, so the slider in
Photoshop says what the author chose and the sheet still looks the same.

Photoshop opens a .psd up to 30,000 pixels on a side; past that, or when
the layers would not fit a .psd's 4 GB sections, the file is written as a
Large Document (.psb, version 2) instead, up to its own 300,000 pixels.
Larger sheets are refused with a plain reason.

Nothing here reads a Photoshop file back: world/import_psd.py does that, and
the tests read every file written here with it.
"""

from __future__ import annotations

import json
import os
import struct
import tempfile
from dataclasses import dataclass
from typing import Any, BinaryIO, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .ui_text import Text
from .windows_safe import replace_file

#: Photoshop's blend-mode keys, by the W3C compositing names Render Studio
#: uses (world/cartography.py SHEET_BLENDS is the set an author can choose).
#: Every mode Render Studio offers has a Photoshop key; the extra rows are
#: the rest of the W3C set, so a mode added later only needs its name here.
BLEND_KEYS: Dict[str, bytes] = {
    "normal": b"norm",
    "multiply": b"mul ",
    "screen": b"scrn",
    "overlay": b"over",
    "soft-light": b"sLit",
    "hard-light": b"hLit",
    "color-dodge": b"div ",
    "color-burn": b"idiv",
    "darken": b"dark",
    "lighten": b"lite",
    "difference": b"diff",
    "exclusion": b"smud",
    "hue": b"hue ",
    "saturation": b"sat ",
    "color": b"colr",
    "luminosity": b"lum ",
}

#: The largest side Photoshop opens as a .psd, and as a .psb.
PSD_MAX_SIDE = 30000
PSB_MAX_SIDE = 300000
#: A .psd's section lengths are 32-bit.
_PSD_MAX_SECTION = 0xFFFFFFFF
#: Rows packed at once: the packing works on whole arrays, and a band keeps
#: its working arrays to tens of megabytes on an 8K sheet.
_BAND_ROWS = 256
#: Additional-information keys whose length is 8 bytes in a .psb.
_PSB_LONG_KEYS = {b"LMsk", b"Lr16", b"Lr32", b"Layr", b"Mt16", b"Mt32", b"Mtrn",
                  b"Alph", b"FMsk", b"lnk2", b"FEid", b"FXid", b"PxSD"}
#: Channel ids in the order each layer's channels are written: transparency
#: first, as Photoshop writes them.
_LAYER_CHANNELS = (-1, 0, 1, 2)


class PsdWriteError(ValueError):
    """A sheet this writer will not turn into a Photoshop file; the message
    is a translated ``Text``."""


@dataclass
class PsdLayer:
    """One raster layer: its sheet-sized straight RGBA pixels, or a function
    that returns them, so a long stack is read one layer at a time."""

    name: str
    pixels: Any
    blend: str = "normal"
    opacity: float = 1.0
    visible: bool = True


def blend_key(mode: str) -> bytes:
    """Photoshop's four-letter key for a Render Studio blend mode."""
    try:
        return BLEND_KEYS[str(mode or "normal")]
    except KeyError:
        raise ValueError(f"no Photoshop blend mode for {mode!r}") from None


def check_size(width: int, height: int) -> int:
    """The file version a sheet this size needs (1 .psd, 2 .psb), or a
    refusal for one Photoshop cannot open at all."""
    if width < 1 or height < 1:
        raise PsdWriteError(Text("This sheet has no pixels to write."))
    if max(width, height) > PSB_MAX_SIDE:
        raise PsdWriteError(Text(
            "Photoshop cannot open a picture more than {limit} pixels on a side; "
            "this sheet is {width} × {height}.",
            limit=f"{PSB_MAX_SIDE:,}", width=f"{width:,}", height=f"{height:,}"))
    return 2 if max(width, height) > PSD_MAX_SIDE else 1


# --- PackBits -------------------------------------------------------------

def _chunks(starts: np.ndarray, lengths: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Spans cut into pieces of at most 128 bytes, a packet's limit."""
    count = (lengths + 127) // 128
    owner = np.repeat(np.arange(starts.size), count)
    within = np.arange(int(count.sum())) - np.repeat(np.cumsum(count) - count, count)
    return starts[owner] + 128 * within, np.minimum(128, lengths[owner] - 128 * within)


def packbits_rows(plane: np.ndarray) -> Tuple[np.ndarray, bytes]:
    """Every row of a (rows, width) uint8 plane in PackBits, each row packed
    on its own as Photoshop requires. Returns each row's byte count and the
    rows' bytes, one after another.

    Three or more equal bytes become a repeat packet; everything between is
    copied in literal packets. It is worked out over the whole band at once
    rather than byte by byte, so an 8K layer packs in a second or two.
    """
    plane = np.ascontiguousarray(plane, dtype=np.uint8)
    rows, width = plane.shape
    if rows == 0 or width == 0:
        return np.zeros(rows, np.int64), b""
    flat = plane.reshape(-1)
    size = flat.size
    # A run starts at every row's first byte and wherever a byte differs from
    # the one before it.
    change = np.empty(size, dtype=bool)
    change[0] = True
    np.not_equal(flat[1:], flat[:-1], out=change[1:])
    change[::width] = True
    starts = np.flatnonzero(change)
    lengths = np.diff(np.append(starts, size))
    repeat = lengths >= 3
    # Short runs join into literal spans that end at a repeat or a row's end.
    literal = ~repeat
    opens = literal.copy()
    opens[1:] &= repeat[:-1] | (starts[1:] % width == 0)
    span = np.cumsum(opens) - 1
    literal_starts = starts[opens]
    literal_lengths = np.bincount(span[literal], weights=lengths[literal],
                                  minlength=literal_starts.size).astype(np.int64)
    run_starts, run_lengths = _chunks(starts[repeat], lengths[repeat])
    lit_starts, lit_lengths = _chunks(literal_starts, literal_lengths)
    packet_starts = np.concatenate([run_starts, lit_starts])
    packet_lengths = np.concatenate([run_lengths, lit_lengths])
    is_literal = np.concatenate([np.zeros(run_starts.size, bool), np.ones(lit_starts.size, bool)])
    order = np.argsort(packet_starts, kind="stable")
    packet_starts, packet_lengths, is_literal = (
        packet_starts[order], packet_lengths[order], is_literal[order])
    # A repeat packet is its header and one byte; a literal one its header
    # and every byte it copies.
    sizes = np.where(is_literal, 1 + packet_lengths, 2)
    offsets = np.cumsum(sizes) - sizes
    out = np.empty(int(sizes.sum()), dtype=np.uint8)
    # Headers: n - 1 copies n bytes; 257 - n repeats the next byte n times
    # (a lone byte left at a long run's end is the 1-byte literal, header 0).
    out[offsets] = np.where(is_literal, packet_lengths - 1, (257 - packet_lengths) % 256)
    runs = ~is_literal
    out[offsets[runs] + 1] = flat[packet_starts[runs]]
    copied_lengths = packet_lengths[is_literal]
    owner = np.repeat(np.arange(copied_lengths.size), copied_lengths)
    within = (np.arange(int(copied_lengths.sum()))
              - np.repeat(np.cumsum(copied_lengths) - copied_lengths, copied_lengths))
    out[offsets[is_literal][owner] + 1 + within] = flat[packet_starts[is_literal][owner] + within]
    counts = np.bincount(packet_starts // width, weights=sizes, minlength=rows).astype(np.int64)
    return counts, out.tobytes()


def _pack_plane(plane: np.ndarray, spool: BinaryIO) -> Tuple[np.ndarray, int]:
    """A whole channel packed band by band into ``spool``: its row counts and
    its byte length."""
    counts = []
    written = 0
    for top in range(0, plane.shape[0], _BAND_ROWS):
        band_counts, data = packbits_rows(plane[top:top + _BAND_ROWS])
        spool.write(data)
        written += len(data)
        counts.append(band_counts)
    return (np.concatenate(counts) if counts else np.zeros(0, np.int64)), written


# --- the file ---------------------------------------------------------------

def _pascal(text: str, multiple: int) -> bytes:
    raw = text.encode("ascii", "replace")[:255]
    block = bytes([len(raw)]) + raw
    return block + b"\x00" * ((multiple - len(block) % multiple) % multiple)


def _resource(identifier: int, data: bytes) -> bytes:
    body = data + b"\x00" * (len(data) % 2)
    return b"8BIM" + struct.pack(">H", identifier) + b"\x00\x00" + struct.pack(">I", len(data)) + body


def _image_resources(dpi: float) -> bytes:
    """The sRGB profile the pixels are in, and the sheet's print resolution."""
    from PIL import ImageCms
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    fixed = int(round(dpi * 65536))
    resolution = struct.pack(">IHHIHH", fixed, 1, 1, fixed, 1, 1)
    return _resource(1005, resolution) + _resource(1039, profile)


def _extra(key: bytes, data: bytes, version: int) -> bytes:
    data = data + b"\x00" * ((4 - len(data) % 4) % 4)
    length = struct.pack(">Q" if version == 2 and key in _PSB_LONG_KEYS else ">I", len(data))
    return b"8BIM" + key + length + data


def _unicode_name(name: str) -> bytes:
    encoded = name.encode("utf-16-be")
    return struct.pack(">I", len(encoded) // 2) + encoded


def _bounds(alpha: np.ndarray) -> Tuple[int, int, int, int]:
    """(top, left, bottom, right) of a layer's painted pixels; all zero for a
    layer with none, which Photoshop keeps as an empty layer."""
    rows = np.flatnonzero(alpha.any(axis=1))
    if not rows.size:
        return 0, 0, 0, 0
    columns = np.flatnonzero(alpha.any(axis=0))
    return int(rows[0]), int(columns[0]), int(rows[-1]) + 1, int(columns[-1]) + 1


@dataclass
class _Packed:
    """A layer or the composite, packed: where its channels' bytes sit in the
    spool and each channel's row counts."""

    box: Tuple[int, int, int, int]
    channels: List[Tuple[int, np.ndarray, int, int]]  # id, row counts, spool start, length


def _pack_layer(pixels: np.ndarray, spool: BinaryIO) -> _Packed:
    alpha = pixels[..., 3]
    top, left, bottom, right = _bounds(alpha)
    channels = []
    if bottom > top:
        crop = pixels[top:bottom, left:right]
        for channel_id in _LAYER_CHANNELS:
            plane = crop[..., 3 if channel_id < 0 else channel_id]
            start = spool.tell()
            counts, length = _pack_plane(plane, spool)
            channels.append((channel_id, counts, start, length))
    else:
        channels = [(channel_id, np.zeros(0, np.int64), spool.tell(), 0)
                    for channel_id in _LAYER_CHANNELS]
    return _Packed((top, left, bottom, right), channels)


def _channel_length(counts: np.ndarray, length: int, version: int) -> int:
    """A layer channel's stored length: compression, row counts and rows."""
    if not counts.size:
        return 2
    return 2 + counts.size * (4 if version == 2 else 2) + length


def _matte_white(composite: np.ndarray) -> np.ndarray:
    """The composite as Photoshop stores its own: colour laid on white where
    the sheet is see-through, the transparency kept beside it."""
    alpha = composite[..., 3:4].astype(np.float32) / 255.0
    colour = composite[..., :3].astype(np.float32) * alpha + 255.0 * (1.0 - alpha)
    return np.concatenate([np.rint(colour).astype(np.uint8), composite[..., 3:4]], axis=2)


def write_psd(target: str, width: int, height: int, layers: Sequence[PsdLayer],
              composite: np.ndarray, *, dpi: float = 72.0,
              progress: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """Write ``layers`` (bottom first) and the flattened ``composite`` as one
    Photoshop file at ``target``. Returns ``{"version", "layers", "bytes"}``.

    Each layer is straight (not premultiplied) RGBA the size of the sheet.
    Its opacity is written as the layer's opacity, not into its pixels.
    """
    version = check_size(width, height)
    composite = np.asarray(composite)
    if composite.shape != (height, width, 4):
        raise ValueError("the composite is not the sheet's size")
    keys = [blend_key(layer.blend) for layer in layers]
    folder = os.path.dirname(os.path.abspath(target))
    with tempfile.TemporaryFile(dir=folder) as spool:
        packed: List[_Packed] = []
        for index, layer in enumerate(layers):
            pixels = layer.pixels() if callable(layer.pixels) else layer.pixels
            pixels = np.asarray(pixels, dtype=np.uint8)
            if pixels.shape != (height, width, 4):
                raise ValueError(f"layer {layer.name!r} is not the sheet's size")
            packed.append(_pack_layer(pixels, spool))
            del pixels
            if progress is not None:
                progress(index + 1, len(layers) + 1)
        merged = _matte_white(composite)
        merged_channels = []
        for channel in range(4):
            start = spool.tell()
            counts, length = _pack_plane(merged[..., channel], spool)
            merged_channels.append((counts, start, length))
        del merged

        def records(version: int) -> bytes:
            out = bytearray(struct.pack(">h", -len(layers)))
            for layer, key, entry in zip(layers, keys, packed):
                top, left, bottom, right = entry.box
                out += struct.pack(">iiiiH", top, left, bottom, right, len(entry.channels))
                for channel_id, counts, _start, length in entry.channels:
                    stored = _channel_length(counts, length, version)
                    out += struct.pack(">hQ" if version == 2 else ">hI", channel_id, stored)
                opacity = int(round(min(1.0, max(0.0, float(layer.opacity))) * 255))
                # Bit 3 says bit 4 is meaningful; bit 1 hides the layer.
                flags = 0x08 | (0 if layer.visible else 0x02)
                out += b"8BIM" + key + struct.pack(">BBBB", opacity, 0, flags, 0)
                extra = (struct.pack(">II", 0, 0) + _pascal(layer.name, 4)
                         + _extra(b"luni", _unicode_name(layer.name), version))
                out += struct.pack(">I", len(extra)) + extra
            return bytes(out)

        def layer_info_length(version: int) -> int:
            total = len(records(version))
            for entry in packed:
                total += sum(_channel_length(counts, length, version)
                             for _id, counts, _start, length in entry.channels)
            return total + (-total % 4)

        if version == 1 and layer_info_length(1) + 12 > _PSD_MAX_SECTION:
            # Too much for a .psd's 32-bit sections, whatever its size.
            version = 2
        info_length = layer_info_length(version)
        long = ">Q" if version == 2 else ">I"
        count_type = ">u4" if version == 2 else ">u2"

        def copy(start: int, length: int, handle: BinaryIO) -> None:
            spool.seek(start)
            remaining = length
            while remaining:
                chunk = spool.read(min(remaining, 1 << 22))
                handle.write(chunk)
                remaining -= len(chunk)

        partial = target + ".partial"
        try:
            with open(partial, "wb") as handle:
                handle.write(b"8BPS" + struct.pack(">H", version) + b"\x00" * 6
                             + struct.pack(">HIIHH", 4, height, width, 8, 3))
                handle.write(struct.pack(">I", 0))                  # colour mode data
                resources = _image_resources(dpi)
                handle.write(struct.pack(">I", len(resources)) + resources)
                # Layer and mask information: the layer info, then an empty
                # global mask block.
                handle.write(struct.pack(long, info_length + (8 if version == 2 else 4) + 4))
                handle.write(struct.pack(long, info_length))
                head = records(version)
                handle.write(head)
                written = len(head)
                for entry in packed:
                    for _id, counts, start, length in entry.channels:
                        handle.write(struct.pack(">H", 1 if counts.size else 0))
                        written += 2
                        if counts.size:
                            handle.write(counts.astype(count_type).tobytes())
                            copy(start, length, handle)
                            written += counts.size * (4 if version == 2 else 2) + length
                handle.write(b"\x00" * (info_length - written))
                handle.write(struct.pack(">I", 0))                  # global layer mask
                # The composite: one compression for all four channels, every
                # row count, then the channels' rows in order.
                handle.write(struct.pack(">H", 1))
                for counts, _start, _length in merged_channels:
                    handle.write(counts.astype(count_type).tobytes())
                for _counts, start, length in merged_channels:
                    copy(start, length, handle)
            replace_file(partial, target)
        finally:
            if os.path.exists(partial):
                os.unlink(partial)
    if progress is not None:
        progress(len(layers) + 1, len(layers) + 1)
    return {"version": version, "layers": len(layers), "bytes": os.path.getsize(target)}


# --- Render Studio bundles --------------------------------------------------

def _unbaked(pixels: np.ndarray, opacity: float) -> np.ndarray:
    """A bundle layer's pixels with its opacity taken back out of the alpha,
    so Photoshop's opacity puts it back to within a step of 255."""
    if opacity >= 1.0 or opacity <= 0.0:
        return pixels
    pixels = np.array(pixels, copy=True)
    pixels[..., 3] = np.clip(np.rint(pixels[..., 3] / opacity), 0, 255).astype(np.uint8)
    return pixels


def bundle_layers(manifest: Mapping[str, Any], bundle_dir: str) -> List[PsdLayer]:
    """The bundle's layers as Photoshop layers, bottom first."""
    styles = (manifest.get("appearance") or {}).get("layer_styles") or {}
    layers = []
    for entry in manifest.get("layers") or []:
        opacity = float((styles.get(entry["id"]) or {}).get("opacity", 1))
        path = os.path.join(bundle_dir, entry["file"])

        def load(path: str = path, opacity: float = opacity) -> np.ndarray:
            with Image.open(path) as handle:
                return _unbaked(np.asarray(handle.convert("RGBA")), opacity)

        layers.append(PsdLayer(name=str(entry.get("label") or entry["id"]), pixels=load,
                               blend=entry.get("blend") or "normal", opacity=opacity))
    return layers


def bundle_psd(bundle_dir: str, target: str,
               progress: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """A finished Render Studio bundle as one layered Photoshop file."""
    from . import render_studio
    root = os.path.realpath(bundle_dir)
    try:
        with open(os.path.join(root, "render_manifest.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
    except FileNotFoundError:
        raise FileNotFoundError("this render has no manifest") from None
    if manifest.get("tiled"):
        raise PsdWriteError(Text(
            "This render is drawn in tiles, so it has no whole layers to put in a "
            "Photoshop file. Render at 8K or smaller for a layered .psd."))
    width = int(manifest["resolution"]["width"])
    height = int(manifest["resolution"]["height"])
    check_size(width, height)
    with Image.open(render_studio.ensure_composite(root)) as handle:
        composite = np.asarray(handle.convert("RGBA"))
    # 300 dpi, as sheet.pdf is laid out: an A3 sheet prints A3 wide.
    return write_psd(target, width, height, bundle_layers(manifest, root), composite,
                     dpi=300.0, progress=progress)
