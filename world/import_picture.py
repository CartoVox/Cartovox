"""Read an imported picture in strips, never as one whole decoded array.

IM-1 part B. An author's map may be a 1 GB, 16384x8192 PNG. Decoding that
whole costs 512 MB as RGBA before a single step runs, and Pillow refuses it
above 179 megapixels. Nearly every import step works at the world's working
resolution (2048x1024), so the picture is read top to bottom in bands of
rows and reduced band by band, with the very filters the importer used on a
whole image. For pictures the old 80 megapixel cap allowed the result is
byte-identical to ``Image.thumbnail`` on the whole image
(tests/test_import_picture.py proves it per format, mode and filter).

How each format is read:

* PNG (not interlaced): its IDAT stream is inflated incrementally and each
  band is unfiltered by Pillow itself, through a small in-memory PNG whose
  first row is the band's predecessor (see ``_PngReader``).
* TIFF: each band is copied, strip or tile row by strip or tile row, into a
  small in-memory TIFF that Pillow (libtiff) decodes, so LZW, Deflate,
  PackBits, JPEG and predictors all work (``_TiffReader``).
* JPEG: libjpeg cannot start mid-file, so a JPEG over the whole-decode cap
  is read with DCT scaling (``draft``) at the smallest scale that still
  covers the request; at or under the cap it is decoded as before.
* WebP, GIF, BMP, PSD and the rest are decoded whole, as before, up to
  ``WHOLE_DECODE_PIXELS``.

``MAX_PICTURE_PIXELS`` is the streamed cap, measured in
docs/design/im1-tiled-decode.md. A file larger than it is refused from its
header alone, before anything is inflated, so a decompression bomb costs a
few hundred bytes of reading.
"""

from __future__ import annotations

import io
import math
import os
import struct
import threading
import zlib
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, Iterator, List, Optional, Tuple, Union

import numpy as np
from PIL import Image, ImageFile, ImageOps

Source = Union[bytes, bytearray, memoryview, str, os.PathLike]

# The old whole-decode ceiling. Formats that cannot be read in bands keep it.
WHOLE_DECODE_PIXELS = 80_000_000
# The streamed ceiling: 32768x8192, or 16384x16384. Peak memory is bounded
# by the band, not the picture (measured in docs/design/im1-tiled-decode.md),
# so this guards time and disk more than RAM.
MAX_PICTURE_PIXELS = 32768 * 16384
# Decoded bytes per band. Big enough that per-band overhead is noise, small
# enough that a 16K-wide RGBA band stays near 32 MB.
BAND_BYTES = 4 * 1024 * 1024

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PILLOW_GUARD = threading.Lock()


class PictureTooLarge(ValueError):
    """The picture has more pixels than CartoVox reads."""


def too_large_message(width: int, height: int, limit: int) -> str:
    return (f"That image has too many pixels to read: it is {width:,} x {height:,}, "
            f"and CartoVox reads up to {limit / 1e6:,.0f} megapixels from this kind "
            "of file. Save it as a PNG or TIFF, or resize it, and import it again")


# ---------------------------------------------------------------------------
# Opening


def _read_all(source: Source) -> bytes:
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source)
    with open(source, "rb") as handle:
        return handle.read()


class _Stream:
    """A re-openable binary source: bytes in memory or a file on disk."""

    def __init__(self, source: Source):
        if isinstance(source, (bytes, bytearray, memoryview)):
            self._bytes: Optional[bytes] = bytes(source)
            self.path: Optional[Path] = None
        else:
            self._bytes = None
            self.path = Path(os.fspath(source))

    def open(self) -> BinaryIO:
        if self._bytes is not None:
            return io.BytesIO(self._bytes)
        return open(self.path, "rb")  # type: ignore[arg-type]

    def head(self, count: int) -> bytes:
        with self.open() as handle:
            return handle.read(count)


def open_picture(source: Source, *, limit: Optional[int] = None) -> "Picture":
    """Read the header of an imported picture.

    Nothing is decoded. Raises ``PictureTooLarge`` when the picture is over
    the cap for its format, ``OSError`` when it is not a picture Pillow
    reads.
    """
    stream = _Stream(source)
    head = stream.head(16)
    try:
        if head.startswith(_PNG_SIGNATURE):
            reader: _Reader = _PngReader(stream, limit)
        elif head[:4] in (b"II*\x00", b"MM\x00*"):
            reader = _TiffReader(stream)
        elif head[:3] == b"\xff\xd8\xff":
            reader = _JpegReader(stream)
        else:
            reader = _WholeReader(stream)
    except PictureTooLarge:
        raise
    except (SyntaxError, IndexError, TypeError, KeyError, EOFError, struct.error) as exc:
        # What Pillow's Image.open says of a header no plugin can read.
        raise OSError("cannot identify image file") from exc
    picture = Picture(reader)
    cap = limit if limit is not None else reader.limit
    width, height = picture.size
    if width * height > cap:
        raise PictureTooLarge(too_large_message(width, height, cap))
    return picture


class Picture:
    """An imported picture read in bands. See the module notes."""

    def __init__(self, reader: "_Reader"):
        self._reader = reader
        self.format: str = reader.format
        self.size: Tuple[int, int] = reader.size
        self.mode: str = reader.mode
        # What Pillow's ``image.info`` holds before ``load()`` (header chunks)
        # and after it (every chunk), so callers keep reading the same keys.
        self.header_info: Dict[str, Any] = dict(reader.header_info)
        self.info: Dict[str, Any] = dict(reader.info)
        self.streamed: bool = reader.streamed

    @property
    def width(self) -> int:
        return self.size[0]

    @property
    def height(self) -> int:
        return self.size[1]

    @property
    def orientation(self) -> int:
        """The Exif orientation tag (1 when absent), read as Pillow reads it."""
        return int(self._reader.orientation or 1)

    def upright(self, image: Image.Image) -> Image.Image:
        """``ImageOps.exif_transpose`` for a band-read image: the picture's
        orientation applied to pixels already read."""
        if isinstance(image, ImageFile.ImageFile):
            # Still Pillow's own file image (a format read whole): its own
            # reading of the orientation, as before.
            return ImageOps.exif_transpose(image)
        method = _TRANSPOSE.get(self.orientation)
        out = image.transpose(method) if method is not None else image.copy()
        out.info = dict(image.info)
        return out

    def band_rows(self, multiple: int = 1, *, bytes_per_pixel: int = 4) -> int:
        rows = max(1, BAND_BYTES // max(1, self.width * bytes_per_pixel))
        return max(multiple, rows - rows % multiple)

    def bands(self, rows: Optional[int] = None) -> Iterator[Tuple[int, Image.Image]]:
        """Yield ``(top, band)`` for full-width bands of ``rows`` rows, top to
        bottom, each a Pillow image in the picture's own mode (palette and
        transparency kept)."""
        rows = rows or self.band_rows()
        yield from self._reader.bands(rows)

    def whole(self) -> Image.Image:
        """The whole decoded picture. Only for pictures under the whole-decode
        cap: the fallback for formats that cannot be read in bands."""
        if self.width * self.height > WHOLE_DECODE_PIXELS:
            raise PictureTooLarge(too_large_message(
                self.width, self.height, WHOLE_DECODE_PIXELS))
        image = self._reader.whole()
        image.info = dict(self.info)
        return image

    def assembled(self) -> Image.Image:
        """The whole picture in its own mode, built band by band (no second
        decoded copy). For callers that need full resolution under the
        whole-decode cap, such as a mosaic section's margin trim."""
        if self.width * self.height > WHOLE_DECODE_PIXELS:
            raise PictureTooLarge(too_large_message(
                self.width, self.height, WHOLE_DECODE_PIXELS))
        if not self.streamed:
            return self.whole()
        return self._finish(self._stack(self.bands()))

    def _finish(self, image: Image.Image) -> Image.Image:
        image.info = dict(self.info)
        return image

    def thumbnail(self, size: Tuple[float, float],
                  resample: int = Image.Resampling.BICUBIC,
                  reducing_gap: Optional[float] = 2.0) -> Image.Image:
        """The same image ``Image.thumbnail(size, resample, reducing_gap)``
        leaves behind on the whole picture, read band by band.

        The returned image carries the picture's ``info`` (Exif included), so
        ``ImageOps.exif_transpose`` and ``getexif`` work on it as before.
        """
        direct = self._reader.thumbnail(size, resample, reducing_gap)
        if direct is not None:
            return self._finish(direct)
        if not self.streamed:
            image = self._reader.whole()
            image.thumbnail(size, resample, reducing_gap=reducing_gap)
            return self._finish(image)
        final = thumbnail_size(self.size, size)
        if final is None:
            return self._finish(self._stack(self.bands()))
        return self._finish(self.resize(final, resample, reducing_gap=reducing_gap))

    def resize(self, size: Tuple[int, int], resample: int,
               reducing_gap: Optional[float] = None) -> Image.Image:
        """``Image.resize(size, resample, reducing_gap=...)`` on the whole
        picture, read band by band."""
        if not self.streamed:
            return self.whole().resize(size, resample, reducing_gap=reducing_gap)
        return resize_bands(self.bands, self.size, self.mode, tuple(size), resample,
                            reducing_gap=reducing_gap, band_rows=self.band_rows)

    def scaled(self, max_side: int, resample: int = Image.Resampling.LANCZOS) -> Image.Image:
        """A working copy no longer than ``max_side`` on its long side."""
        return self.thumbnail((max_side, max_side), resample)

    def _stack(self, bands: Iterator[Tuple[int, Image.Image]]) -> Image.Image:
        out: Optional[Image.Image] = None
        for top, band in bands:
            if out is None:
                out = Image.new(band.mode, self.size)
                if band.mode in ("P", "PA"):
                    out.putpalette(band.getpalette(rawmode="RGBA") or [], rawmode="RGBA")
            out.paste(band, (0, top))
        assert out is not None
        return out


_TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def _orientation_of(image: Image.Image) -> int:
    try:
        return int(image.getexif().get(274) or 1)
    except Exception:  # malformed Exif reads as upright, as exif_transpose does
        return 1


def thumbnail_size(source: Tuple[int, int], size: Tuple[float, float]) -> Optional[Tuple[int, int]]:
    """Pillow's ``thumbnail`` size rule (None when no resize is needed)."""
    x, y = map(math.floor, size)
    width, height = source
    if x >= width and y >= height:
        return None

    def round_aspect(number: float, key: Callable[[int], float]) -> int:
        return max(min(math.floor(number), math.ceil(number), key=key), 1)

    aspect = width / height
    if x / y >= aspect:
        x = round_aspect(y * aspect, key=lambda n: abs(aspect - n / y))
    else:
        y = round_aspect(x / aspect, key=lambda n: 0 if n == 0 else abs(aspect - x / n))
    final = (x, y)
    return None if final == tuple(source) else final


# ---------------------------------------------------------------------------
# Band-wise resampling, equal to Pillow's whole-image resize


_FILTER_SUPPORT = {
    Image.Resampling.BOX: 0.5, Image.Resampling.BILINEAR: 1.0,
    Image.Resampling.HAMMING: 1.0, Image.Resampling.BICUBIC: 2.0,
    Image.Resampling.LANCZOS: 3.0,
}


def _nearest_rows(height: int, out_height: int, top: float = 0.0,
                  bottom: Optional[float] = None) -> np.ndarray:
    """The source row Pillow's NEAREST resize reads for each output row,
    asked of Pillow itself on a one-pixel-wide column of row numbers."""
    bottom = float(height if bottom is None else bottom)
    column = Image.fromarray(np.arange(height, dtype=np.int32).reshape(height, 1))
    picked = column.resize((1, out_height), Image.Resampling.NEAREST,
                           box=(0, top, 1, bottom))
    return np.asarray(picked, dtype=np.int64).reshape(-1)


def _premultiplied(mode: str) -> Optional[str]:
    return {"LA": "La", "RGBA": "RGBa"}.get(mode)


def _concat(parts: List[Image.Image], width: int) -> Image.Image:
    height = sum(part.height for part in parts)
    out = Image.new(parts[0].mode, (width, height))
    if parts[0].mode in ("P", "PA"):
        out.putpalette(parts[0].getpalette(rawmode="RGBA") or [], rawmode="RGBA")
    if "transparency" in parts[0].info:
        out.info["transparency"] = parts[0].info["transparency"]
    y = 0
    for part in parts:
        out.paste(part, (0, y))
        y += part.height
    return out


def resize_bands(bands: Callable[[int], Iterator[Tuple[int, Image.Image]]],
                 source: Tuple[int, int], mode: str, size: Tuple[int, int],
                 resample: int, *, reducing_gap: Optional[float] = None,
                 band_rows: Optional[Callable[..., int]] = None) -> Image.Image:
    """``Image.resize`` of a picture that arrives as full-width bands.

    Pillow resamples separably: a horizontal pass over each source row, then
    a vertical pass over the result. The horizontal pass is the same for
    every row, so it runs band by band and only the narrow intermediate is
    kept. The optional integer ``reduce`` step averages whole blocks of
    rows, so bands aligned to its factor reduce exactly as the whole does.
    """
    width, height = source
    rows_for = band_rows or (lambda multiple=1, **_: max(multiple, 256 - 256 % multiple))
    if mode in ("1", "P"):
        resample = Image.Resampling.NEAREST
    if tuple(size) == (width, height):
        return _concat([band for _, band in bands(rows_for())], width)

    if resample == Image.Resampling.NEAREST:
        picks = _nearest_rows(height, size[1])
        parts: List[Image.Image] = []
        for top, band in bands(rows_for()):
            local = picks[(picks >= top) & (picks < top + band.height)] - top
            if not local.size:
                continue
            rows = _concat([band.crop((0, int(r), width, int(r) + 1)) for r in local], width) \
                if len(local) != band.height else band
            parts.append(rows.resize((size[0], rows.height), Image.Resampling.NEAREST))
        return _concat(parts, size[0])

    premultiplied = _premultiplied(mode)
    box: Tuple[float, float, float, float] = (0, 0, width, height)
    factor = (1, 1)
    reduce_box = (0, 0, width, height)
    if reducing_gap is not None and premultiplied is None:
        factor = (int(width / size[0] / reducing_gap) or 1,
                  int(height / size[1] / reducing_gap) or 1)
        if factor != (1, 1):
            support = _FILTER_SUPPORT[resample] - 0.5
            sx, sy = width / size[0], height / size[1]
            reduce_box = (max(0, int(-support * sx)), max(0, int(-support * sy)),
                          min(width, math.ceil(width + support * sx)),
                          min(height, math.ceil(height + support * sy)))
            box = ((0 - reduce_box[0]) / factor[0], (0 - reduce_box[1]) / factor[1],
                   (width - reduce_box[0]) / factor[0], (height - reduce_box[1]) / factor[1])
    reduced_width = math.ceil((reduce_box[2] - reduce_box[0]) / factor[0])
    reduced_height = math.ceil((reduce_box[3] - reduce_box[1]) / factor[1])
    if reduced_height > reduced_width * 100 and size[1] < reduced_height:
        # Pillow's path for very tall, narrow pictures; never a real map.
        raise PictureTooLarge("That image is too tall and narrow to read")
    need_horizontal = size[0] != reduced_width or box[0] != 0 or box[2] != reduced_width
    parts = []
    rows = rows_for(factor[1])
    for top, band in bands(rows):
        if factor != (1, 1):
            band = band.reduce(factor, box=(reduce_box[0], 0, reduce_box[2], band.height))
        elif premultiplied:
            band = band.convert(premultiplied)
        if need_horizontal:
            band = band.resize((size[0], band.height), resample,
                               box=(box[0], 0, box[2], band.height))
        parts.append(band)
    middle = _concat(parts, parts[0].width)
    del parts
    out = middle.resize(size, resample, box=(0, box[1], middle.width, box[3]))
    if premultiplied:
        out = out.convert(mode)
    return out


# ---------------------------------------------------------------------------
# Readers


class _Reader:
    format = ""
    size: Tuple[int, int] = (0, 0)
    mode = ""
    header_info: Dict[str, Any] = {}
    info: Dict[str, Any] = {}
    streamed = False
    limit = WHOLE_DECODE_PIXELS
    orientation = 1

    def bands(self, rows: int) -> Iterator[Tuple[int, Image.Image]]:
        image = self.whole()
        for top in range(0, image.height, rows):
            yield top, image.crop((0, top, image.width, min(image.height, top + rows)))

    def whole(self) -> Image.Image:  # pragma: no cover - every reader defines it
        raise NotImplementedError

    def thumbnail(self, size, resample, reducing_gap) -> Optional[Image.Image]:
        return None


def _pillow_open(handle: BinaryIO, plugin: Optional[type] = None) -> Image.Image:
    """Open a picture with Pillow without its 179-megapixel bomb check: the
    pixel cap is ours, applied from the header before anything decodes."""
    if plugin is not None:
        return plugin(handle)
    with _PILLOW_GUARD:
        saved, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, None
        try:
            return Image.open(handle)
        finally:
            Image.MAX_IMAGE_PIXELS = saved


class _WholeReader(_Reader):
    """Formats read whole, as the importer always did (WebP, GIF, BMP, ...)."""

    def __init__(self, stream: _Stream):
        self._stream = stream
        with _pillow_open(stream.open()) as image:
            self.format = str(image.format or "")
            self.size = (int(image.width), int(image.height))
            self.mode = str(image.mode)
            self.header_info = dict(image.info)
            self.info = dict(image.info)
            self.orientation = _orientation_of(image)

    def whole(self) -> Image.Image:
        image = _pillow_open(self._stream.open())
        image.load()
        self.info = dict(image.info)
        return image

    def thumbnail(self, size, resample, reducing_gap):
        image = self.whole()
        image.thumbnail(size, resample, reducing_gap=reducing_gap)
        return image


class _JpegReader(_Reader):
    """JPEG: whole as before under the cap, DCT-scaled draft above it."""

    def __init__(self, stream: _Stream):
        from PIL import JpegImagePlugin
        self._stream = stream
        self._plugin = JpegImagePlugin.JpegImageFile
        with self._plugin(stream.open()) as image:
            self.format = "JPEG"
            self.size = (int(image.width), int(image.height))
            self.mode = str(image.mode)
            self.header_info = dict(image.info)
            self.info = dict(image.info)
            self.orientation = _orientation_of(image)
        # A JPEG decodes at 1/8 scale at the smallest, so the cap is on that.
        self.limit = min(MAX_PICTURE_PIXELS, WHOLE_DECODE_PIXELS * 64)

    def _open(self) -> Image.Image:
        return self._plugin(self._stream.open())

    def whole(self) -> Image.Image:
        image = self._open()
        image.load()
        return image

    def _over_cap(self) -> bool:
        return self.size[0] * self.size[1] > WHOLE_DECODE_PIXELS

    def thumbnail(self, size, resample, reducing_gap):
        image = self._open()
        if self._over_cap():
            # The draft keeps at least twice the request, as Pillow's own
            # reducing gap does, then the real filter finishes the job.
            image.draft(None, (int(size[0] * 2), int(size[1] * 2)))
            if image.size[0] * image.size[1] > WHOLE_DECODE_PIXELS:
                raise PictureTooLarge(too_large_message(*self.size, WHOLE_DECODE_PIXELS))
        image.thumbnail(size, resample, reducing_gap=reducing_gap)
        return image

    def bands(self, rows):
        image = self._open()
        if self._over_cap():
            scale = 1
            while (self.size[0] // (scale * 2)) * (self.size[1] // (scale * 2)) > 0 \
                    and (self.size[0] // scale) * (self.size[1] // scale) > WHOLE_DECODE_PIXELS \
                    and scale < 8:
                scale *= 2
            image.draft(None, (math.ceil(self.size[0] / scale), math.ceil(self.size[1] / scale)))
        image.load()
        for top in range(0, image.height, rows):
            yield top, image.crop((0, top, image.width, min(image.height, top + rows)))


# --- PNG ------------------------------------------------------------------


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


_IDENTITY = {1: 0, 2: 4, 3: 2, 4: 6}  # bytes per pixel -> 8-bit colour type
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


class _PngReader(_Reader):
    """Non-interlaced PNG, inflated and unfiltered a band at a time."""

    format = "PNG"
    limit = MAX_PICTURE_PIXELS

    def __init__(self, stream: _Stream, limit: Optional[int] = None):
        self._stream = stream
        self._before: List[bytes] = []   # chunks before the first IDAT
        self._after: List[bytes] = []    # chunks after the last IDAT
        self._idat: List[Tuple[int, int]] = []  # (offset, length) of IDAT data
        self._palette_chunks: List[bytes] = []
        with stream.open() as handle:
            handle.seek(8)
            seen_idat = False
            while True:
                head = handle.read(8)
                if len(head) < 8:
                    raise OSError("image file is truncated")
                length, kind = struct.unpack(">I", head[:4])[0], head[4:]
                if kind == b"IDAT":
                    self._idat.append((handle.tell(), length))
                    handle.seek(length + 4, os.SEEK_CUR)
                    seen_idat = True
                    continue
                data = handle.read(length)
                crc = handle.read(4)
                if len(data) < length or len(crc) < 4:
                    raise OSError("image file is truncated")
                if kind == b"IEND":
                    break
                whole = head + data + crc
                if kind == b"IHDR":
                    self._ihdr = data
                    # Refuse from the header: nothing past it is read.
                    width, height = struct.unpack(">II", data[:8])
                    cap = MAX_PICTURE_PIXELS if limit is None else limit
                    if width * height > cap:
                        raise PictureTooLarge(too_large_message(width, height, cap))
                elif seen_idat:
                    self._after.append(whole)
                else:
                    self._before.append(whole)
                if kind in (b"PLTE", b"tRNS"):
                    self._palette_chunks.append(whole)
        width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", self._ihdr)
        self.size = (int(width), int(height))
        self._depth, self._colour = depth, colour
        channels = _CHANNELS.get(colour)
        if channels is None or not self._idat:
            raise OSError("cannot identify image file")
        self._row_bytes = (width * channels * depth + 7) // 8
        self._bpp = max(1, channels * depth // 8)
        animated = any(chunk[4:8] == b"acTL" for chunk in self._before)
        self.streamed = interlace == 0 and self._bpp in _IDENTITY and not animated
        if not self.streamed:
            self.limit = WHOLE_DECODE_PIXELS
        # A one-pixel PNG with every chunk tells us what Pillow would make of
        # the header: mode, rawmode, palette, info before and after load.
        probe_row = b"\x00" * (1 + (channels * depth + 7) // 8)
        probe = self._mini(1, 1, zlib.compress(probe_row), self._before, self._after)
        with Image.open(io.BytesIO(probe)) as image:
            self.mode = str(image.mode)
            self.header_info = dict(image.info)
            self._rawmode = image.tile[0].args if image.tile else None
            image.load()
            self.info = dict(image.info)
            self.orientation = _orientation_of(image)

    def _mini(self, width: int, height: int, idat: bytes,
              before: List[bytes], after: List[bytes],
              depth: Optional[int] = None, colour: Optional[int] = None) -> bytes:
        ihdr = struct.pack(">IIBBBBB", width, height,
                           self._depth if depth is None else depth,
                           self._colour if colour is None else colour, 0, 0, 0)
        return (_PNG_SIGNATURE + _chunk(b"IHDR", ihdr) + b"".join(before)
                + _chunk(b"IDAT", idat) + b"".join(after) + _chunk(b"IEND", b""))

    def _filtered_rows(self, rows: int) -> Iterator[bytes]:
        """The inflated IDAT stream, ``rows`` filtered rows at a time.

        Inflation is bounded by the output wanted, so a stream that would
        inflate past the picture's own size stops at its last row."""
        stride = self._row_bytes + 1
        want = rows * stride
        total = self.size[1] * stride
        inflater = zlib.decompressobj()
        pending = bytearray()
        produced = 0
        with self._stream.open() as handle:
            for offset, length in self._idat:
                handle.seek(offset)
                left = length
                while left and not inflater.eof and produced < total:
                    data = handle.read(min(left, 1 << 20))
                    if not data:
                        raise OSError("image file is truncated")
                    left -= len(data)
                    while data and not inflater.eof and produced < total:
                        pending += inflater.decompress(data, want)
                        data = inflater.unconsumed_tail
                        while len(pending) >= want and produced < total:
                            block = bytes(pending[:min(want, total - produced)])
                            del pending[:want]
                            produced += len(block)
                            yield block
        if produced < total and not inflater.eof:
            pending += inflater.flush()
        while pending and produced < total:
            block = bytes(pending[:min(want, total - produced)])
            del pending[:want]
            produced += len(block)
            yield block
        if produced < total:
            raise OSError("image file is truncated")

    def bands(self, rows: int) -> Iterator[Tuple[int, Image.Image]]:
        if not self.streamed:
            yield from super().bands(rows)
            return
        width, height = self.size
        stride = self._row_bytes + 1
        identity_colour = _IDENTITY[self._bpp]
        identity_width = self._row_bytes // self._bpp
        previous = b"\x00" * self._row_bytes
        top = 0
        for block in self._filtered_rows(rows):
            count = len(block) // stride
            # Unfilter with Pillow: an 8-bit PNG with the same bytes per pixel
            # whose first row is the band's predecessor, stored unfiltered.
            payload = b"\x00" + previous + block
            mini = self._mini(identity_width, count + 1, zlib.compress(payload, 0),
                              [], [], depth=8, colour=identity_colour)
            with Image.open(io.BytesIO(mini)) as plain:
                raw = plain.tobytes()
            raw = raw[self._row_bytes:]
            previous = raw[-self._row_bytes:]
            band = Image.frombytes(self.mode, (width, count), raw, "raw", self._rawmode)
            self._dress(band)
            yield top, band
            top += count

    def _dress(self, band: Image.Image) -> None:
        if self.mode in ("P", "PA"):
            probe = self._probe_image()
            band.putpalette(probe.getpalette(rawmode="RGB") or [], rawmode="RGB")
            if "transparency" in self.info:
                band.info["transparency"] = self.info["transparency"]
        elif "transparency" in self.info:
            band.info["transparency"] = self.info["transparency"]

    def _probe_image(self) -> Image.Image:
        if not hasattr(self, "_probe"):
            channels = _CHANNELS[self._colour]
            row = b"\x00" * (1 + (channels * self._depth + 7) // 8)
            data = self._mini(1, 1, zlib.compress(row), self._before, self._after)
            probe = Image.open(io.BytesIO(data))
            probe.load()
            self._probe = probe
        return self._probe

    def whole(self) -> Image.Image:
        from PIL import PngImagePlugin
        image = PngImagePlugin.PngImageFile(self._stream.open())
        image.load()
        return image


# --- TIFF -----------------------------------------------------------------

# Directory pointers (Exif, GPS, interoperability, sub-images) would point
# into the original file; a band's small TIFF leaves them out.
_POINTER_TAGS = {330, 34665, 34853, 40965}


class _TiffReader(_Reader):
    """TIFF, a band of strips or tile rows at a time through a small TIFF."""

    format = "TIFF"
    limit = MAX_PICTURE_PIXELS

    def __init__(self, stream: _Stream):
        from PIL import TiffImagePlugin
        self._stream = stream
        self._plugin = TiffImagePlugin.TiffImageFile
        with self._plugin(stream.open()) as image:
            self.size = (int(image.width), int(image.height))
            self.mode = str(image.mode)
            self.header_info = dict(image.info)
            self.info = dict(image.info)
            tags = image.tag_v2
            self._tags = {tag: tags[tag] for tag in tags}
            self._types = dict(tags.tagtype)
            self._little = tags._endian == "<"
            frames = getattr(image, "n_frames", 1)
            self.orientation = _orientation_of(image)
        planar = int(self._tags.get(284, 1) or 1)
        tiled = 324 in self._tags
        self._unit = int(self._tags.get(323 if tiled else 278, self.size[1]) or self.size[1])
        self._across = math.ceil(self.size[0] / int(self._tags.get(322, self.size[0]))) if tiled else 1
        offsets = self._tags.get(324 if tiled else 273)
        count = len(offsets) if isinstance(offsets, tuple) else 1
        units = math.ceil(self.size[1] / max(1, self._unit))
        self._tiled = tiled
        self.streamed = (planar == 1 and frames == 1 and units > 1
                         and count == units * self._across)
        # Uncompressed strips are plain rows: any run of them is a strip of
        # its own, so even a one-strip TIFF is read a band at a time.
        bits = self._tags.get(258, (1,))
        bits = bits if isinstance(bits, tuple) else (bits,)
        self._row_bytes = (self.size[0] * sum(int(b) for b in bits) + 7) // 8
        self._plain = (not tiled and planar == 1 and frames == 1
                       and int(self._tags.get(259, 1) or 1) == 1
                       and count == units and self._row_bytes > 0)
        if int(self._tags.get(274, 1) or 1) != 1:
            # Pillow turns an oriented TIFF as it loads it; read it whole,
            # exactly as before, rather than turn each band.
            self.streamed = self._plain = False
            self.limit = WHOLE_DECODE_PIXELS
        if self._plain:
            self._strip_rows = self._unit
            self._unit = max(1, (1 << 20) // self._row_bytes)
            self.streamed = True
        if not self.streamed:
            self.limit = WHOLE_DECODE_PIXELS

    def whole(self) -> Image.Image:
        image = self._plugin(self._stream.open())
        image.load()
        return image

    def _band_tiff(self, first: int, last: int, handle: BinaryIO) -> bytes:
        """A TIFF holding strip (or tile) rows ``first``..``last`` - 1."""
        from PIL import TiffImagePlugin
        offsets_tag, counts_tag = (324, 325) if self._tiled else (273, 279)
        offsets = self._tags[offsets_tag]
        counts = self._tags[counts_tag]
        offsets = offsets if isinstance(offsets, tuple) else (offsets,)
        counts = counts if isinstance(counts, tuple) else (counts,)
        pieces: List[bytes] = []
        if self._plain:
            # Rows first*unit .. last*unit, gathered from whichever stored
            # strips hold them, become one strip.
            start_row = first * self._unit
            end_row = min(self.size[1], last * self._unit)
            data = bytearray()
            row = start_row
            while row < end_row:
                strip = row // self._strip_rows
                inside = row - strip * self._strip_rows
                take = min(end_row, (strip + 1) * self._strip_rows) - row
                handle.seek(int(offsets[strip]) + inside * self._row_bytes)
                piece = handle.read(take * self._row_bytes)
                if len(piece) < take * self._row_bytes:
                    raise OSError("image file is truncated")
                data += piece
                row += take
            pieces = [bytes(data)]
        else:
            for index in range(first * self._across, last * self._across):
                handle.seek(int(offsets[index]))
                piece = handle.read(int(counts[index]))
                if len(piece) < int(counts[index]):
                    raise OSError("image file is truncated")
                pieces.append(piece)
        rows = min(self.size[1], last * self._unit) - first * self._unit
        ifd = TiffImagePlugin.ImageFileDirectory_v2(
            prefix=b"II" if self._little else b"MM")
        for tag, value in self._tags.items():
            if tag in (offsets_tag, counts_tag, 257) or tag in _POINTER_TAGS:
                continue
            ifd[tag] = value
            if tag in self._types:
                ifd.tagtype[tag] = self._types[tag]
        ifd[257] = rows
        ifd.tagtype[257] = 4
        if self._plain:
            ifd[278] = rows
            ifd.tagtype[278] = 4
        ifd[counts_tag] = tuple(len(piece) for piece in pieces)
        ifd.tagtype[counts_tag] = 4
        # Offsets are placed after the directory; write it once to size it.
        ifd[offsets_tag] = tuple(0 for _ in pieces)
        ifd.tagtype[offsets_tag] = 4
        prefix = (b"II*\x00" if self._little else b"MM\x00*")
        directory = ifd.tobytes(8)
        start = 8 + len(directory)
        # Pillow's writer adds the directory's end to StripOffsets itself
        # (it writes image data straight after); TileOffsets it leaves alone.
        positions, at = [], (0 if offsets_tag == 273 else start)
        for piece in pieces:
            positions.append(at)
            at += len(piece)
        ifd[offsets_tag] = tuple(positions)
        ifd.tagtype[offsets_tag] = 4
        directory = ifd.tobytes(8)
        assert 8 + len(directory) == start
        head = prefix + struct.pack("<I" if self._little else ">I", 8)
        return head + directory + b"".join(pieces)

    def bands(self, rows: int) -> Iterator[Tuple[int, Image.Image]]:
        if not self.streamed:
            yield from super().bands(rows)
            return
        width, height = self.size
        unit = self._unit
        units = math.ceil(height / unit)
        carry: Optional[Image.Image] = None  # decoded rows not yet yielded
        carry_top = 0
        top = 0
        index = 0
        with self._stream.open() as handle:
            while top < height:
                want = min(rows, height - top)
                while (carry.height if carry else 0) < want:
                    take = max(1, math.ceil((want - (carry.height if carry else 0)) / unit))
                    last = min(units, index + take)
                    data = self._band_tiff(index, last, handle)
                    with self._plugin(io.BytesIO(data)) as piece:
                        piece.load()
                        decoded = piece.copy()
                    index = last
                    carry = decoded if carry is None else _concat([carry, decoded], width)
                assert carry is not None
                band = carry.crop((0, 0, width, want))
                carry = carry.crop((0, want, width, carry.height)) if carry.height > want else None
                carry_top = top + want
                yield top, band
                top = carry_top


# ---------------------------------------------------------------------------
# Helpers for callers


def working_rgba(picture: Picture, size: Tuple[int, int], resample: int,
                 reducing_gap: Optional[float] = 2.0) -> Image.Image:
    """The thumbnail, turned upright by its Exif orientation, as RGBA."""
    image = picture.thumbnail(size, resample, reducing_gap)
    return ImageOps.exif_transpose(image).convert("RGBA")
