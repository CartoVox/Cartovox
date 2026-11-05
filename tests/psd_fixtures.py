"""Tiny Photoshop files for the .psd import tests (world/import_psd.py).

Pillow reads PSD but cannot write it, so this writes the format directly
from Adobe's file-format specification: the header, a layer record per
layer (name, box, channels, visibility, Unicode name, group markers) and
each channel's pixels raw or in PackBits (RLE, which Photoshop writes by
default), then the flattened picture.
"""
from __future__ import annotations

import struct
from typing import Any, Dict, Optional, Sequence

import numpy as np


def packbits(row: bytes) -> bytes:
    """One row in PackBits: runs of three or more as a repeat, the rest as
    literals of up to 128 bytes."""
    out = bytearray()
    literal = bytearray()
    index = 0

    def flush():
        while literal:
            chunk = literal[:128]
            out.append(len(chunk) - 1)
            out.extend(chunk)
            del literal[:128]

    while index < len(row):
        run = 1
        while index + run < len(row) and run < 128 and row[index + run] == row[index]:
            run += 1
        if run >= 3:
            flush()
            out.append((257 - run) & 0xFF)
            out.append(row[index])
            index += run
        else:
            literal.extend(row[index:index + run])
            index += run
    flush()
    return bytes(out)


def _channel_bytes(plane: np.ndarray, compression: int) -> bytes:
    plane = np.ascontiguousarray(plane, dtype=np.uint8)
    if compression == 0:
        return struct.pack(">H", 0) + plane.tobytes()
    rows = [packbits(row.tobytes()) for row in plane]
    return (struct.pack(">H", 1) + b"".join(struct.pack(">H", len(r)) for r in rows)
            + b"".join(rows))


def _pascal(name: str) -> bytes:
    raw = name.encode("latin-1", "replace")[:255]
    body = bytes([len(raw)]) + raw
    return body + b"\x00" * ((4 - len(body) % 4) % 4)


def _block(key: bytes, body: bytes) -> bytes:
    body = body + b"\x00" * ((4 - len(body) % 4) % 4)
    return b"8BIM" + key + struct.pack(">I", len(body)) + body


def write_psd(width: int, height: int, layers: Sequence[Dict[str, Any]] = (), *,
              composite: Optional[np.ndarray] = None, mode: int = 3, depth: int = 8,
              version: int = 1, compression: int = 0,
              channel_order: Sequence[int] = (-1, 0, 1, 2)) -> bytes:
    """A .psd of ``width`` x ``height``.

    ``layers`` lists the stack bottom first, as Photoshop stores it. Each is
    ``{"name", "left", "top", "pixels"}`` where ``pixels`` is (h, w, bands)
    uint8 with colour bands then alpha (RGBA, LA or CMYKA as stored, ink
    already inverted for CMYK), plus optional ``hidden`` and ``section``
    (1 open group, 2 closed group, 3 the group's end marker; those carry no
    pixels). ``composite`` is the flattened picture (h, w, bands); white by
    default.
    """
    colour_bands = {3: 3, 1: 1, 4: 4, 9: 3}[mode]
    if composite is None:
        composite = np.full((height, width, colour_bands), 255, np.uint8)
    composite = np.asarray(composite, np.uint8)
    out = bytearray(b"8BPS")
    out += struct.pack(">H6xHIIHH", version, composite.shape[2], height, width, depth, mode)
    out += struct.pack(">I", 0)              # colour mode data
    out += struct.pack(">I", 0)              # image resources
    records = bytearray()
    data = bytearray()
    for layer in layers:
        name = str(layer.get("name") or "")
        section = layer.get("section")
        pixels = layer.get("pixels")
        if pixels is None:
            left = top = right = bottom = 0
            planes = {index: np.zeros((0, 0), np.uint8) for index in channel_order
                      if index < colour_bands}
        else:
            pixels = np.asarray(pixels, np.uint8)
            left, top = int(layer.get("left", 0)), int(layer.get("top", 0))
            bottom, right = top + pixels.shape[0], left + pixels.shape[1]
            planes = {index: pixels[..., index] for index in range(colour_bands)}
            if pixels.shape[2] > colour_bands:
                planes[-1] = pixels[..., colour_bands]
        order = [index for index in channel_order if index in planes]
        order += [index for index in planes if index not in order]
        encoded = {index: _channel_bytes(planes[index], compression) for index in order}
        records += struct.pack(">iiiiH", top, left, bottom, right, len(order))
        for index in order:
            records += struct.pack(">hI", index, len(encoded[index]))
        flags = 0x02 if layer.get("hidden") else 0
        records += b"8BIM" + b"norm" + struct.pack(">BBBB", 255, 0, flags, 0)
        extra = struct.pack(">I", 0) + struct.pack(">I", 0) + _pascal(name)
        if layer.get("unicode", True):
            extra += _block(b"luni", struct.pack(">I", len(name)) + name.encode("utf-16-be"))
        if section:
            extra += _block(b"lsct", struct.pack(">I", int(section)))
        for key in layer.get("extra_keys", ()):
            extra += _block(key, b"\x00\x00\x00\x00")
        records += struct.pack(">I", len(extra)) + extra
        for index in order:
            data += encoded[index]
    if layers:
        info = struct.pack(">h", len(layers)) + bytes(records) + bytes(data)
        info += b"\x00" * (len(info) % 2)
        section_body = struct.pack(">I", len(info)) + info + struct.pack(">I", 0)
        out += struct.pack(">I", len(section_body)) + section_body
    else:
        out += struct.pack(">I", 0)
    # The flattened picture: one compression for every channel, planar.
    planes = [composite[..., band] for band in range(composite.shape[2])]
    if compression == 0:
        out += struct.pack(">H", 0) + b"".join(np.ascontiguousarray(p).tobytes() for p in planes)
    else:
        rows = [packbits(row.tobytes()) for plane in planes for row in plane]
        out += struct.pack(">H", 1) + b"".join(struct.pack(">H", len(r)) for r in rows)
        out += b"".join(rows)
    return bytes(out)


def rgba(height: int, width: int, colour, alpha: int = 255) -> np.ndarray:
    pixels = np.zeros((height, width, 4), np.uint8)
    pixels[..., :3] = colour
    pixels[..., 3] = alpha
    return pixels


def noisy_rgba(height: int, width: int, seed: int, *, opaque_share: float = 0.7) -> np.ndarray:
    """Varied pixels with runs and holes, so PackBits has both to encode."""
    rng = np.random.default_rng(seed)
    pixels = rng.integers(0, 256, (height, width, 4), dtype=np.uint8)
    pixels[:, : width // 3, :3] = (40, 120, 200)
    pixels[..., 3] = np.where(rng.random((height, width)) < opaque_share, 255, 0)
    return pixels


def stacked(width: int, height: int, layers: Sequence[Dict[str, Any]]) -> np.ndarray:
    """The visible pixel layers placed on a transparent sheet and stacked in
    plain alpha, as a float-free reference for the reader's own placement."""
    from PIL import Image
    sheet = Image.new("RGBA", (width, height))
    for layer in layers:
        if layer.get("pixels") is None or layer.get("hidden"):
            continue
        placed = Image.new("RGBA", (width, height))
        placed.paste(Image.fromarray(np.asarray(layer["pixels"], np.uint8), "RGBA"),
                     (int(layer.get("left", 0)), int(layer.get("top", 0))))
        sheet = Image.alpha_composite(sheet, placed)
    return np.asarray(sheet)


def placed(width: int, height: int, layer: Dict[str, Any]) -> np.ndarray:
    """One layer alone on a transparent sheet the size of the document, its
    pixels copied as stored (transparent ones keep their colour)."""
    sheet = np.zeros((height, width, 4), np.uint8)
    pixels = np.asarray(layer["pixels"], np.uint8)
    left, top = int(layer.get("left", 0)), int(layer.get("top", 0))
    for y in range(pixels.shape[0]):
        for x in range(pixels.shape[1]):
            if 0 <= top + y < height and 0 <= left + x < width:
                sheet[top + y, left + x] = pixels[y, x]
    return sheet
