"""Writers for very large maps: a PNG, a PDF and an SVG written band by band
(docs/region-worlds.md, phase R6; world/large_maps.py draws them).

None of the three holds the whole picture. Pillow would: its PNG writer
takes one image in memory (805 MB for a 16,384-pixel square in RGB), and its
reader warns past 89 million pixels and refuses past 179 million
(``Image.MAX_IMAGE_PIXELS``), so a 16K map is written here instead:

* :class:`BandedPNG` writes the rows of each band as they are drawn: Paeth
  filtered, deflated by one ``zlib`` stream across the image, one ``IDAT``
  chunk a band. A 16K map never needs more than one band in memory.
* :class:`TiledPDF` writes one page: every raster tile is an image of its
  own, written to the file as soon as it is drawn (its PNG's deflated rows,
  read by the PDF's own PNG predictor), and the vectors drawn over them are
  one compressed content stream, followed by the page that places them.
* :class:`TiledSVG` writes the tiles as embedded PNG images, then the
  vectors over them, straight to the file.
"""

from __future__ import annotations

import base64
import io
import struct
import zlib
from typing import Dict, List, Optional, Tuple

import numpy as np

#: Pixels per metre a print is read at: 300 dots an inch.
PRINT_DPI = 300
#: Rows filtered at a time.
FILTER_ROWS = 16


# ---------------------------------------------------------------------------
# PNG, band by band
# ---------------------------------------------------------------------------

def _chunk(kind: bytes, body: bytes) -> bytes:
    return (struct.pack(">I", len(body)) + kind + body
            + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))


def paeth_rows(rows: np.ndarray, above: Optional[np.ndarray]) -> bytes:
    """``rows`` (h, w, channels) uint8 as PNG scanlines, each Paeth filtered
    (type 4) against the row above it; ``above`` is the last row of the band
    before (None at the image's top, where the row above reads zero)."""
    rows = np.asarray(rows, dtype=np.uint8)
    height, width, channels = rows.shape
    if above is None:
        above = np.zeros((width, channels), dtype=np.uint8)
    b = np.concatenate([above[None], rows[:-1]], axis=0).astype(np.int16)
    a = np.zeros(rows.shape, dtype=np.int16)
    a[:, 1:] = rows[:, :-1]
    c = np.zeros_like(a)
    c[:, 1:] = b[:, :-1]
    # p = a + b - c; the predictor is whichever of a, b, c is nearest p:
    # |p - a| = |b - c|, |p - b| = |a - c|, |p - c| = |a + b - 2c|.
    pa = np.abs(b - c)
    pb = np.abs(a - c)
    pc = np.abs(a + b - 2 * c)
    predicted = np.where((pb <= pc), b, c)
    np.copyto(predicted, a, where=(pa <= pb) & (pa <= pc))
    out = np.empty((height, width * channels + 1), dtype=np.uint8)
    out[:, 0] = 4
    out[:, 1:] = ((rows - predicted) & 0xFF).reshape(height, width * channels)
    return out.tobytes()


class BandedPNG:
    """A PNG of ``width`` x ``height`` RGB pixels written band by band,
    top to bottom: :meth:`write` each band's rows, then :meth:`close`."""

    def __init__(self, stream, width: int, height: int, *, dpi: int = PRINT_DPI,
                 text: Optional[Dict[str, str]] = None, level: int = 6):
        self.stream = stream
        self.width = int(width)
        self.height = int(height)
        self.rows = 0
        self.above: Optional[np.ndarray] = None
        self.deflate = zlib.compressobj(level)
        stream.write(b"\x89PNG\r\n\x1a\n")
        stream.write(_chunk(b"IHDR", struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0)))
        per_metre = int(round(dpi / 0.0254))
        stream.write(_chunk(b"pHYs", struct.pack(">IIB", per_metre, per_metre, 1)))
        for key, value in (text or {}).items():
            stream.write(_chunk(b"iTXt", key.encode("latin-1") + b"\0\0\0\0\0"
                                + str(value).encode("utf-8")))

    def write(self, band: np.ndarray) -> None:
        band = np.asarray(band, dtype=np.uint8)
        if band.ndim != 3 or band.shape[1] != self.width or band.shape[2] != 3:
            raise ValueError("a band is rows of the image's width in RGB")
        if self.rows + band.shape[0] > self.height:
            raise ValueError("more rows than the image holds")
        parts = []
        # Filtered a few rows at a time: the filter's working arrays are
        # several times the rows they filter.
        for start in range(0, band.shape[0], FILTER_ROWS):
            rows = band[start:start + FILTER_ROWS]
            parts.append(self.deflate.compress(paeth_rows(rows, self.above)))
            self.above = rows[-1].copy()
        self.rows += band.shape[0]
        body = b"".join(parts)
        if body:
            self.stream.write(_chunk(b"IDAT", body))

    def close(self) -> None:
        if self.rows != self.height:
            raise ValueError(f"the image has {self.rows} of its {self.height} rows")
        self.stream.write(_chunk(b"IDAT", self.deflate.flush()))
        self.stream.write(_chunk(b"IEND", b""))


def png_bytes(rgb: np.ndarray) -> bytes:
    """One small RGB tile as PNG bytes (for the SVG's tiles)."""
    buffer = io.BytesIO()
    writer = BandedPNG(buffer, rgb.shape[1], rgb.shape[0], level=6)
    writer.write(rgb)
    writer.close()
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Paths, as the PDF and the SVG write them
# ---------------------------------------------------------------------------

def _num(value: float, digits: int = 2) -> str:
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


_fmt = _num


def svg_path_data(vertices: np.ndarray, codes: Optional[np.ndarray]) -> str:
    """SVG path data of matplotlib path vertices and codes (None: a polyline)."""
    out: List[str] = []
    v = np.asarray(vertices, dtype=float)
    if codes is None:
        out.append("M" + _num(v[0, 0]) + "," + _num(v[0, 1]))
        out.extend("L" + _num(x) + "," + _num(y) for x, y in v[1:])
        return "".join(out)
    i = 0
    n = len(v)
    while i < n:
        code = int(codes[i])
        if code == 1:
            out.append(f"M{_num(v[i, 0])},{_num(v[i, 1])}")
            i += 1
        elif code == 2:
            out.append(f"L{_num(v[i, 0])},{_num(v[i, 1])}")
            i += 1
        elif code == 3:
            out.append(f"Q{_num(v[i, 0])},{_num(v[i, 1])} {_num(v[i + 1, 0])},{_num(v[i + 1, 1])}")
            i += 2
        elif code == 4:
            out.append(f"C{_num(v[i, 0])},{_num(v[i, 1])} {_num(v[i + 1, 0])},{_num(v[i + 1, 1])} "
                       f"{_num(v[i + 2, 0])},{_num(v[i + 2, 1])}")
            i += 3
        elif code == 79:
            out.append("Z")
            i += 1
        else:
            i += 1
    return "".join(out)


def pdf_path_ops(vertices: np.ndarray, codes: Optional[np.ndarray], digits: int = 2) -> str:
    """PDF path construction operators of the same path, to ``digits``
    decimals. A quadratic piece becomes the cubic that draws it."""
    v = np.asarray(vertices, dtype=float)

    def _num(value: float) -> str:
        return _fmt(value, digits)

    if codes is None:
        parts = [f"{_num(v[0, 0])} {_num(v[0, 1])} m"]
        parts.extend(f"{_num(x)} {_num(y)} l" for x, y in v[1:])
        return "\n".join(parts)
    parts = []
    i = 0
    n = len(v)
    last = (0.0, 0.0)
    start = (0.0, 0.0)
    while i < n:
        code = int(codes[i])
        if code == 1:
            last = start = (v[i, 0], v[i, 1])
            parts.append(f"{_num(last[0])} {_num(last[1])} m")
            i += 1
        elif code == 2:
            last = (v[i, 0], v[i, 1])
            parts.append(f"{_num(last[0])} {_num(last[1])} l")
            i += 1
        elif code == 3:
            (qx, qy), (ex, ey) = v[i], v[i + 1]
            c1 = (last[0] + 2.0 / 3.0 * (qx - last[0]), last[1] + 2.0 / 3.0 * (qy - last[1]))
            c2 = (ex + 2.0 / 3.0 * (qx - ex), ey + 2.0 / 3.0 * (qy - ey))
            parts.append(f"{_num(c1[0])} {_num(c1[1])} {_num(c2[0])} {_num(c2[1])} "
                         f"{_num(ex)} {_num(ey)} c")
            last = (ex, ey)
            i += 2
        elif code == 4:
            a, b, e = v[i], v[i + 1], v[i + 2]
            parts.append(f"{_num(a[0])} {_num(a[1])} {_num(b[0])} {_num(b[1])} "
                         f"{_num(e[0])} {_num(e[1])} c")
            last = (e[0], e[1])
            i += 3
        elif code == 79:
            parts.append("h")
            last = start
            i += 1
        else:
            i += 1
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# PDF, tile by tile
# ---------------------------------------------------------------------------

class TiledPDF:
    """One page of ``width`` x ``height`` pixels, read at ``dpi``: raster
    tiles (:meth:`image`), vector drawings defined once (:meth:`form`) and
    the content drawn over them (:meth:`draw`), in pixel coordinates with y
    down. :meth:`close` writes the page, its resources and the index."""

    def __init__(self, stream, width: int, height: int, *, dpi: int = PRINT_DPI,
                 title: str = ""):
        self.stream = stream
        self.width = int(width)
        self.height = int(height)
        self.points = 72.0 / float(dpi)
        self.offsets: Dict[int, int] = {}
        self.next_id = 1
        self.images: List[Tuple[str, int, Tuple[int, int, int, int]]] = []
        self.forms: Dict[str, int] = {}
        self.alphas: Dict[float, str] = {}
        self.title = title
        self.content = zlib.compressobj(6)
        self.content_parts: List[bytes] = []
        stream.write(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
        self.catalog_id = self._reserve()
        self.pages_id = self._reserve()
        self.page_id = self._reserve()
        # The page is drawn in pixels, y down, from its top-left corner.
        self.draw(f"{_num(self.points)} 0 0 {_num(-self.points)} 0 "
                  f"{_num(self.height * self.points)} cm\n")

    def _reserve(self) -> int:
        number = self.next_id
        self.next_id += 1
        return number

    def _object(self, number: int, body: bytes) -> None:
        self.offsets[number] = self.stream.tell()
        self.stream.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")

    def _stream(self, number: int, head: str, data: bytes) -> None:
        self._object(number, f"<< {head} /Length {len(data)} >>\nstream\n".encode()
                     + data + b"\nendstream")

    def image(self, x: int, y: int, rgb: np.ndarray) -> None:
        """One raster tile, its top-left corner at pixel (x, y)."""
        h, w, _ = rgb.shape
        number = self._reserve()
        rows = zlib.compress(paeth_rows(rgb, None), 6)
        head = (f"/Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB "
                f"/BitsPerComponent 8 /Filter /FlateDecode /DecodeParms << /Predictor 15 "
                f"/Colors 3 /BitsPerComponent 8 /Columns {w} >>")
        self._stream(number, head, rows)
        self.images.append((f"Im{len(self.images)}", number, (x, y, w, h)))

    def form(self, key: str, body: str) -> str:
        """A drawing defined once in a unit box (``body`` is its content)."""
        if key not in self.forms:
            number = self._reserve()
            data = zlib.compress(body.encode("latin-1"), 6)
            self._stream(number, "/Type /XObject /Subtype /Form /BBox [-2 -2 2 2] "
                                 "/Resources << /ExtGState << " + self._alpha_resources()
                         + " >> >> /Filter /FlateDecode", data)
            self.forms[key] = number
        return "F" + str(self.forms[key])

    def alpha(self, value: float) -> str:
        """The graphics state name for an opacity (fill and stroke)."""
        value = round(float(value), 2)
        if value not in self.alphas:
            self.alphas[value] = f"A{len(self.alphas)}"
        return self.alphas[value]

    def _alpha_resources(self) -> str:
        return " ".join(f"/{name} << /ca {_num(value)} /CA {_num(value)} >>"
                        for value, name in self.alphas.items())

    def draw(self, operators: str) -> None:
        """Content drawn over the tiles, in page order."""
        body = self.content.compress(operators.encode("latin-1"))
        if body:
            self.content_parts.append(body)

    def close(self) -> None:
        tiles = []
        for name, _number, (x, y, w, h) in self.images:
            tiles.append(f"q {w} 0 0 {-h} {x} {y + h} cm /{name} Do Q")
        tile_id = self._reserve()
        tile_ops = (f"q {_num(self.points)} 0 0 {_num(-self.points)} 0 "
                    f"{_num(self.height * self.points)} cm\n" + "\n".join(tiles) + "\nQ\n")
        self._stream(tile_id, "/Filter /FlateDecode", zlib.compress(tile_ops.encode("latin-1"), 6))
        vector_id = self._reserve()
        self.content_parts.append(self.content.flush())
        data = b"".join(self.content_parts)
        self.content_parts = []
        self._stream(vector_id, "/Filter /FlateDecode", data)
        xobjects = " ".join([f"/{name} {number} 0 R" for name, number, _box in self.images]
                            + [f"/F{number} {number} 0 R" for number in self.forms.values()])
        page_w = _num(self.width * self.points)
        page_h = _num(self.height * self.points)
        self._object(self.page_id, (
            f"<< /Type /Page /Parent {self.pages_id} 0 R /MediaBox [0 0 {page_w} {page_h}] "
            f"/Resources << /XObject << {xobjects} >> /ExtGState << {self._alpha_resources()} >> >> "
            f"/Contents [{tile_id} 0 R {vector_id} 0 R] >>").encode())
        self._object(self.pages_id, f"<< /Type /Pages /Kids [{self.page_id} 0 R] /Count 1 >>".encode())
        self._object(self.catalog_id, f"<< /Type /Catalog /Pages {self.pages_id} 0 R >>".encode())
        info_id = self._reserve()
        title = self.title.encode("utf-16-be")
        self._object(info_id, b"<< /Title <FEFF" + title.hex().upper().encode()
                     + b"> /Producer (CartoVox) >>")
        start = self.stream.tell()
        count = self.next_id
        lines = [f"xref\n0 {count}\n", "0000000000 65535 f \n"]
        for number in range(1, count):
            lines.append(f"{self.offsets[number]:010d} 00000 n \n")
        self.stream.write("".join(lines).encode())
        self.stream.write((f"trailer\n<< /Size {count} /Root {self.catalog_id} 0 R "
                           f"/Info {info_id} 0 R >>\nstartxref\n{start}\n%%EOF\n").encode())


# ---------------------------------------------------------------------------
# SVG, tile by tile
# ---------------------------------------------------------------------------

class TiledSVG:
    """An SVG of ``width`` x ``height`` pixels: raster tiles first
    (:meth:`image`), then everything :meth:`write` is given, in order."""

    def __init__(self, stream, width: int, height: int, *, title: str = "",
                 dpi: int = PRINT_DPI):
        from xml.sax.saxutils import escape
        self.stream = stream
        inches_w = width / float(dpi)
        inches_h = height / float(dpi)
        stream.write(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{inches_w:.3f}in" height="{inches_h:.3f}in" viewBox="0 0 {width} {height}">\n'
            f'<title>{escape(title)}</title>\n<g id="raster-tiles">\n'.encode("utf-8"))
        self.tiles_open = True

    def image(self, x: int, y: int, rgb: np.ndarray) -> None:
        h, w, _ = rgb.shape
        self.stream.write(f'<image x="{x}" y="{y}" width="{w}" height="{h}" '
                          f'preserveAspectRatio="none" xlink:href="data:image/png;base64,'.encode())
        self.stream.write(base64.b64encode(png_bytes(rgb)))
        self.stream.write(b'"/>\n')

    def write(self, text: str) -> None:
        if self.tiles_open:
            self.stream.write(b"</g>\n")
            self.tiles_open = False
        self.stream.write(text.encode("utf-8"))

    def close(self) -> None:
        self.write("</svg>\n")
