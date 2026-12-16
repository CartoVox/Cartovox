"""IM-1 part B: the banded picture reader (world/import_picture.py).

Band-read results must equal Pillow's whole-image results byte for byte in
every format and mode the importer meets; a picture over the cap is refused
from its header; and a big picture is read without any whole-sized
allocation.
"""

from __future__ import annotations

import io
import struct
import tracemalloc
import zlib

import numpy as np
import pytest
from PIL import Image, PngImagePlugin, TiffImagePlugin

from world import import_picture as ip

NEAREST = Image.Resampling.NEAREST
LANCZOS = Image.Resampling.LANCZOS
BILINEAR = Image.Resampling.BILINEAR
FILTERS = [(NEAREST, None), (LANCZOS, 2.0), (BILINEAR, 2.0), (LANCZOS, None), (LANCZOS, 3.0)]
SIZES = [(90, 50), (300, 200), (2048, 1024)]


@pytest.fixture(autouse=True)
def small_bands(monkeypatch):
    # A few kilobytes per band, so every picture is read in many bands
    # whose edges fall everywhere.
    monkeypatch.setattr(ip, "BAND_BYTES", 23_000)


def _base(width=601, height=403, seed=7):
    rng = np.random.default_rng(seed)
    pixels = (rng.random((height, width, 4)) * 255).astype(np.uint8)
    pixels[..., 3][rng.random((height, width)) < 0.25] = 0
    return pixels


def _image(mode):
    base = _base()
    if mode == "RGB":
        return Image.fromarray(base[..., :3])
    if mode == "RGBA":
        return Image.fromarray(base)
    if mode == "L":
        return Image.fromarray(base[..., 0])
    if mode == "LA":
        return Image.fromarray(base[..., [0, 3]], "LA")
    if mode in ("P", "P4"):
        return Image.fromarray(base[..., :3]).quantize(200 if mode == "P" else 16)
    if mode == "1":
        return Image.fromarray(base[..., 0]).convert("1")
    if mode == "I;16":
        return Image.fromarray(base[..., 0].astype(np.uint16) * 257 + base[..., 1])
    raise AssertionError(mode)


def _save(image, fmt, **options):
    stream = io.BytesIO()
    image.save(stream, fmt, **options)
    return stream.getvalue()


def _cases():
    for mode in ("RGB", "RGBA", "L", "LA", "P", "P4", "1", "I;16"):
        image = _image(mode)
        yield f"png-{mode}", _save(image, "PNG", **({"bits": 4} if mode == "P4" else {}))
        if mode in ("RGB", "RGBA", "L", "P", "1", "I;16"):
            for compression in (None, "tiff_lzw", "tiff_deflate", "packbits"):
                if mode == "I;16" and compression == "packbits":
                    continue
                yield f"tiff-{compression}-{mode}", _save(image, "TIFF", compression=compression)
    yield "png-P-transparency", _save(_image("P"), "PNG", transparency=5)
    yield "png-L-transparency", _save(_image("L"), "PNG", transparency=9)
    yield "png-RGB-transparency", _save(_image("RGB"), "PNG", transparency=(1, 2, 3))
    yield "png-I16-transparency", _save(_image("I;16"), "PNG", transparency=0)
    rgb16 = np.dstack([_base()[..., :3].astype(">u2") * 257] * 1)
    yield "png-RGB16", _png(rgb16.shape[1], rgb16.shape[0], 16, 2, rgb16.astype(">u2").tobytes())
    yield "jpeg", _save(_image("RGB"), "JPEG", quality=90)
    yield "jpeg-grey", _save(_image("L"), "JPEG", quality=90)
    yield "webp", _save(_image("RGBA"), "WEBP")
    yield "bmp", _save(_image("RGB"), "BMP")
    yield "gif", _save(_image("P"), "GIF")
    yield "tiff-tiled", _tiled_tiff(_base()[..., :3], 128, 64)


def _png(width, height, depth, colour, raw, *, interlace=0, chunks=b""):
    """A PNG written by hand: every row filtered with Paeth, so each band's
    first row depends on the band before it."""
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    row_bytes = (width * channels * depth + 7) // 8
    bpp = max(1, channels * depth // 8)
    rows = np.frombuffer(raw, dtype=np.uint8).reshape(height, row_bytes).astype(np.int32)
    out = bytearray()
    previous = np.zeros(row_bytes, dtype=np.int32)
    for row in rows:
        left = np.concatenate([np.zeros(bpp, np.int32), row[:-bpp]])
        upper_left = np.concatenate([np.zeros(bpp, np.int32), previous[:-bpp]])
        p = left + previous - upper_left
        pa, pb, pc = abs(p - left), abs(p - previous), abs(p - upper_left)
        predictor = np.where((pa <= pb) & (pa <= pc), left, np.where(pb <= pc, previous, upper_left))
        out += b"\x04" + ((row - predictor) % 256).astype(np.uint8).tobytes()
        previous = row

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    head = struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlace)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunks
            + chunk(b"IDAT", zlib.compress(bytes(out), 6)) + chunk(b"IEND", b""))


def _tiled_tiff(rgb, tile_w, tile_h):
    """A Deflate-compressed tiled TIFF (Pillow writes only strips)."""
    height, width = rgb.shape[:2]
    tiles = []
    for y in range(0, height, tile_h):
        for x in range(0, width, tile_w):
            block = np.zeros((tile_h, tile_w, 3), dtype=np.uint8)
            part = rgb[y:y + tile_h, x:x + tile_w]
            block[:part.shape[0], :part.shape[1]] = part
            tiles.append(zlib.compress(block.tobytes()))
    ifd = TiffImagePlugin.ImageFileDirectory_v2(prefix=b"II")
    for tag, value, kind in ((256, width, 4), (257, height, 4), (258, (8, 8, 8), 3),
                             (259, 8, 3), (262, 2, 3), (277, 3, 3), (284, 1, 3),
                             (322, tile_w, 4), (323, tile_h, 4)):
        ifd[tag] = value
        ifd.tagtype[tag] = kind
    ifd[325] = tuple(len(t) for t in tiles)
    ifd.tagtype[325] = 4
    ifd[324] = tuple(0 for _ in tiles)
    ifd.tagtype[324] = 4
    size = len(ifd.tobytes(8))
    positions, at = [], 8 + size
    for t in tiles:
        positions.append(at)
        at += len(t)
    ifd[324] = tuple(positions)
    directory = ifd.tobytes(8)
    assert len(directory) == size
    return b"II*\x00" + struct.pack("<I", 8) + directory + b"".join(tiles)


def _signature(image):
    rgba = b"" if image.mode.startswith("I;16") else image.convert("RGBA").tobytes()
    return image.mode, image.size, image.tobytes(), rgba, image.info.get("transparency")


def _whole_thumbnail(data, size, resample, gap):
    with Image.open(io.BytesIO(data)) as image:
        try:
            image.thumbnail(size, resample, reducing_gap=gap)
        except ValueError as exc:
            return ("refused", str(exc))
        return _signature(image)


def _band_thumbnail(data, size, resample, gap):
    picture = ip.open_picture(data)
    try:
        image = picture.thumbnail(size, resample, gap)
    except ValueError as exc:
        return ("refused", str(exc))
    return _signature(image)


CASES = list(_cases())


@pytest.mark.parametrize("name,data", CASES, ids=[name for name, _ in CASES])
def test_band_thumbnail_equals_whole_thumbnail(name, data):
    for resample, gap in FILTERS:
        for size in SIZES:
            whole = _whole_thumbnail(data, size, resample, gap)
            banded = _band_thumbnail(data, size, resample, gap)
            assert banded == whole, (name, resample.name, gap, size)


@pytest.mark.parametrize("name,data", [c for c in CASES if c[0].startswith(("png-", "tiff-"))],
                         ids=[c[0] for c in CASES if c[0].startswith(("png-", "tiff-"))])
def test_png_and_tiff_are_read_in_bands(name, data):
    picture = ip.open_picture(data)
    strips = Image.open(io.BytesIO(data)).tag_v2.get(273, ()) if name.startswith("tiff-") else ()
    one_packed_strip = name.startswith("tiff-") and "None" not in name and len(strips) == 1
    assert picture.streamed is not (name == "png-RGB16" or one_packed_strip)
    bands = list(picture.bands(37))
    assert [top for top, _ in bands] == list(range(0, picture.height, 37))
    whole = Image.open(io.BytesIO(data))
    whole.load()
    stacked = Image.new(whole.mode, whole.size)
    for top, band in bands:
        stacked.paste(band, (0, top))
    assert stacked.tobytes() == whole.tobytes()
    assert picture.assembled().tobytes() == whole.tobytes()


def test_header_info_matches_pillow_before_and_after_load():
    info = PngImagePlugin.PngInfo()
    info.add_text("cartovox:heightmap", '{"low_m": -10, "metres_per_step": 1}')
    data = _save(_image("I;16"), "PNG", pnginfo=info)
    picture = ip.open_picture(data)
    with Image.open(io.BytesIO(data)) as image:
        assert picture.header_info == image.info
        image.load()
        assert picture.info == image.info
        assert picture.mode == image.mode


@pytest.mark.parametrize("orientation", [1, 3, 6, 8])
@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "TIFF"])
def test_exif_orientation_is_applied_as_exif_transpose(fmt, orientation):
    from PIL import ImageOps
    exif = Image.Exif()
    exif[274] = orientation
    data = _save(_image("RGB"), fmt, exif=exif.tobytes())
    picture = ip.open_picture(data)
    assert picture.orientation == orientation
    with Image.open(io.BytesIO(data)) as image:
        image.thumbnail((200, 200), LANCZOS)
        expected = ImageOps.exif_transpose(image).convert("RGBA")
    got = picture.upright(picture.thumbnail((200, 200), LANCZOS)).convert("RGBA")
    assert got.size == expected.size and got.tobytes() == expected.tobytes()


def _adam7_png(rgb):
    """An interlaced (Adam7) PNG, written by hand: Pillow writes none."""
    height, width = rgb.shape[:2]
    passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
              (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
    out = bytearray()
    for x0, y0, dx, dy in passes:
        sub = rgb[y0::dy, x0::dx]
        if sub.size:
            for row in sub:
                out += b"\x00" + row.tobytes()

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 1)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head)
            + chunk(b"IDAT", zlib.compress(bytes(out))) + chunk(b"IEND", b""))


def test_an_interlaced_png_is_read_whole_under_the_old_cap():
    rgb = _base(203, 117)[..., :3]
    data = _adam7_png(rgb)
    picture = ip.open_picture(data)
    assert not picture.streamed
    assert picture._reader.limit == ip.WHOLE_DECODE_PIXELS
    assert np.array_equal(np.asarray(picture.assembled()), rgb)
    for resample, gap in FILTERS:
        assert _band_thumbnail(data, (90, 50), resample, gap) == \
            _whole_thumbnail(data, (90, 50), resample, gap)


# --- refusals ---------------------------------------------------------------


def _header_only_png(width, height):
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + head
            + struct.pack(">I", zlib.crc32(b"IHDR" + head)))


def test_a_decompression_bomb_is_refused_from_its_header():
    bomb = _header_only_png(40_000, 40_000)   # 1.6 gigapixels, past the cap
    with pytest.raises(ip.PictureTooLarge, match="too many pixels"):
        ip.open_picture(bomb)
    # The cap itself is 32768 x 16384: one row more is refused from the
    # header, before any IDAT is looked for.
    assert ip.MAX_PICTURE_PIXELS == 32768 * 16384
    with pytest.raises(ip.PictureTooLarge):
        ip.open_picture(_header_only_png(32768, 16385))
    with pytest.raises(OSError, match="truncated"):   # at the cap: read on, and found to end early
        ip.open_picture(_header_only_png(32768, 16384))
    # The old whole-decode cap still guards formats read whole.
    side = 15_000                              # 225 MP BMP: whole-decode formats keep 80 MP
    info = struct.pack("<IiiHHIIiiII", 40, side, side, 1, 24, 0, 0, 2835, 2835, 0, 0)
    bmp_bomb = b"BM" + struct.pack("<IHHI", 54 + 64, 0, 0, 54) + info + bytes(64)
    with pytest.raises(ip.PictureTooLarge):
        ip.open_picture(bmp_bomb)


def test_an_idat_stream_that_inflates_past_the_picture_stops_at_its_last_row():
    width, height = 64, 8
    rows = b"".join(b"\x00" + bytes(width * 3) for _ in range(height))
    flood = zlib.compressobj(9)
    body = flood.compress(rows)
    for _ in range(64):                       # 64 MB more than the picture holds
        body += flood.compress(bytes(1 << 20))
    body += flood.flush()

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", body) + chunk(b"IEND", b""))
    tracemalloc.start()
    bands = list(ip.open_picture(data).bands(4))
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert [band.size for _, band in bands] == [(64, 4), (64, 4)]
    assert peak < 4 * 1024 * 1024


def test_a_truncated_png_is_refused():
    data = _save(_image("RGB"), "PNG")
    with pytest.raises(OSError, match="truncated"):
        list(ip.open_picture(data[: len(data) // 2] + data[-12:]).bands(50))


def test_formats_that_cannot_stream_keep_the_old_cap():
    picture = ip.open_picture(_save(_image("RGB"), "WEBP"))
    assert not picture.streamed
    assert picture._reader.limit == ip.WHOLE_DECODE_PIXELS


# --- the memory bound --------------------------------------------------------


def _write_big_png(path, width, height, *, colour=2):
    """A map-like PNG written a band at a time, never held whole."""
    channels = {2: 3, 6: 4}[colour]
    compressor = zlib.compressobj(1)
    x = np.linspace(0, 6 * np.pi, width, dtype=np.float32)
    with open(path, "wb") as out:
        def chunk(kind, data):
            out.write(struct.pack(">I", len(data)) + kind + data
                      + struct.pack(">I", zlib.crc32(kind + data)))
        out.write(b"\x89PNG\r\n\x1a\n")
        chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0))
        for top in range(0, height, 256):
            rows = min(256, height - top)
            y = np.linspace(top, top + rows, rows, endpoint=False, dtype=np.float32)[:, None] / height * 4 * np.pi
            land = (np.sin(x)[None, :] + np.cos(y) > 0.3)
            pixels = np.zeros((rows, width, channels), dtype=np.uint8)
            pixels[land] = (90, 160, 70, 255)[:channels]
            pixels[~land] = (30, 80, 170, 255)[:channels]
            filtered = np.concatenate([np.zeros((rows, 1), np.uint8),
                                       pixels.reshape(rows, -1)], axis=1)
            data = compressor.compress(filtered.tobytes())
            if data:
                chunk(b"IDAT", data)
        chunk(b"IDAT", compressor.flush())
        chunk(b"IEND", b"")


class _NoWholeAllocation:
    """Fail any Pillow image allocation of a quarter of the picture or more."""

    def __init__(self, monkeypatch, pixels):
        self.limit = pixels // 4
        core = Image.core
        for name in ("new", "fill"):
            original = getattr(core, name)
            monkeypatch.setattr(core, name, self._guard(original))

    def _guard(self, original):
        def guarded(mode, size, *args):
            if size[0] * size[1] >= self.limit:
                raise AssertionError(f"whole-sized allocation {mode} {size}")
            return original(mode, size, *args)
        return guarded


def test_a_big_png_is_read_without_a_whole_sized_allocation(tmp_path, monkeypatch):
    monkeypatch.setattr(ip, "BAND_BYTES", 4 * 1024 * 1024)
    path = tmp_path / "big.png"
    width, height = 9000, 4600            # 41 MP: 165 MB as RGBA
    _write_big_png(path, width, height, colour=6)
    _NoWholeAllocation(monkeypatch, width * height)
    tracemalloc.start()
    picture = ip.open_picture(path)
    image = picture.thumbnail((2048, 1024), NEAREST, None)
    smooth = picture.thumbnail((2048, 1024), LANCZOS)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert image.size == smooth.size == ip.thumbnail_size((width, height), (2048, 1024))
    assert peak < 48 * 1024 * 1024        # Python-side: one band and its zlib input


def test_read_source_reads_a_picture_over_the_old_cap(tmp_path, monkeypatch):
    from world import import_workshop as iw
    path = tmp_path / "huge.png"
    width, height = 13000, 6500           # 84.5 MP, refused before IM-1
    _write_big_png(path, width, height)
    _NoWholeAllocation(monkeypatch, width * height)
    source = iw.read_source(path.read_bytes(), "huge.png", max_source_bytes=1 << 30)
    assert source["shape"] == [height, width]
    assert source["working_shape"] == [1024, 2048]
    assert 0.2 < float((source["field"] > 0.4).mean()) < 0.8


def test_a_wide_16_bit_heightmap_reads_smoothly(monkeypatch):
    """Pillow cannot reduce I;16: before IM-1 a guide heightmap of 8,192
    pixels or more failed with "image has wrong mode"."""
    from world import import_workshop as iw
    values = (np.linspace(0, 65535, 8400)[None, :] * np.ones((60, 1))).astype(np.uint16)
    data = _save(Image.fromarray(values), "PNG")
    source = iw.read_source(data, "wide.png", categorical=False)
    assert source["working_shape"][1] == 2048
    assert np.all(np.diff(source["field"][10]) >= -1e-6)


def test_a_jpeg_over_the_whole_decode_cap_is_read_by_dct_scaling(monkeypatch):
    data = _save(Image.fromarray(_base(1600, 1200)[..., :3]), "JPEG", quality=90)
    monkeypatch.setattr(ip, "WHOLE_DECODE_PIXELS", 400_000)
    _NoWholeAllocation(monkeypatch, 1600 * 1200)
    picture = ip.open_picture(data)
    for resample, gap in ((NEAREST, None), (LANCZOS, 2.0)):
        assert picture.thumbnail((200, 150), resample, gap).size == (200, 150)


def test_a_cartovox_heightmap_reads_band_wise_as_it_read_whole(monkeypatch):
    from world import import_workshop as iw
    info = PngImagePlugin.PngInfo()
    info.add_text("cartovox:heightmap", '{"low_m": -4000, "metres_per_step": 0.15}')
    grey = (_base(4500, 300)[..., 0].astype(np.uint16) * 257)
    data = _save(Image.fromarray(grey), "PNG", pnginfo=info)
    source = iw.read_source(data, "height.png")
    expected, shape = iw._bounded_numeric(-4000 + grey.astype(np.float64) * 0.15)
    assert source["shape"] == shape
    assert source["field"].tobytes() == expected.tobytes()
