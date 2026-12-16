"""IM-1 build cap: a picture the import reader allows is a picture the build allows.

/api/generate used to open the map with Pillow's whole-image bomb check and
refuse anything over 80 MP, so a map that uploaded and inspected could not be
built. The build now asks the banded reader (world/import_picture.py) the same
question the import did, from the header.
"""
from __future__ import annotations

import io
import os
import struct
import zlib

import numpy as np
import pytest
from PIL import Image

from studio_routes.jobs import _check_terrain_picture
from world import import_picture as ip
from tests.test_import_picture import _NoWholeAllocation, _write_big_png


def _header_only_png(width: int, height: int) -> bytes:
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + head
            + struct.pack(">I", zlib.crc32(b"IHDR" + head)))


def _png(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.fromarray(np.full((height, width, 3), 90, np.uint8)).save(out, "PNG")
    return out.getvalue()


def test_a_map_over_80_megapixels_passes_the_build_check_without_a_whole_decode(tmp_path, monkeypatch):
    width, height = 9000, 9000                      # 81 MP: past the old build cap
    path = tmp_path / "big.png"
    _write_big_png(str(path), width, height)
    _NoWholeAllocation(monkeypatch, width * height)
    _check_terrain_picture(str(path))
    _check_terrain_picture(path)                    # a PathLike as well as a str


def test_decompression_bombs_are_still_refused_from_the_header():
    with pytest.raises(ValueError, match="map image has too many pixels"):
        _check_terrain_picture(_header_only_png(32768, 16385))   # one row past the cap
    with pytest.raises(ValueError, match="map image has too many pixels"):
        _check_terrain_picture(_header_only_png(40_000, 40_000))
    side = 15_000                                   # a BMP is read whole: it keeps 80 MP
    info = struct.pack("<IiiHHIIiiII", 40, side, side, 1, 24, 0, 0, 2835, 2835, 0, 0)
    bmp = b"BM" + struct.pack("<IHHI", 54 + 64, 0, 0, 54) + info + bytes(64)
    with pytest.raises(ValueError, match="map image has too many pixels"):
        _check_terrain_picture(bmp)


def test_small_and_damaged_maps_are_refused_as_before(tmp_path):
    with pytest.raises(ValueError, match="map image is too small"):
        _check_terrain_picture(_png(15, 40))
    with pytest.raises(ValueError, match="map image is too small"):
        _check_terrain_picture(_png(40, 7))
    good = _png(64, 32)
    _check_terrain_picture(good)
    path = tmp_path / "map.png"
    path.write_bytes(good)
    _check_terrain_picture(str(path))
    # Under the whole-decode size Pillow still verifies every chunk's CRC.
    damaged = bytearray(good)
    damaged[good.index(b"IDAT") + 6] ^= 0xFF
    with pytest.raises(Exception):
        _check_terrain_picture(bytes(damaged))
    with pytest.raises(Exception):
        _check_terrain_picture(b"not a picture")


def test_the_build_cap_is_the_import_cap():
    assert ip.MAX_PICTURE_PIXELS == 32768 * 16384
    from world.import_workshop import MAX_SOURCE_PIXELS
    assert MAX_SOURCE_PIXELS == ip.MAX_PICTURE_PIXELS
    source = open(os.path.join(os.path.dirname(__file__), "..", "studio_routes", "jobs.py"),
                  encoding="utf-8").read()
    assert "80_000_000" not in source
