"""Height files that are damaged, or built to exhaust a computer, are refused
in plain words: anything but a ValueError ended as "something went wrong"."""
import io
import struct

import numpy as np
import pytest
from PIL import Image, PngImagePlugin

from world.import_workshop import read_source


def _heightmap(note):
    info = PngImagePlugin.PngInfo()
    info.add_text("cartovox:heightmap", note)
    out = io.BytesIO()
    Image.fromarray(np.arange(64 * 32, dtype=np.uint16).reshape(32, 64)).save(out, "PNG", pnginfo=info)
    return out.getvalue()


@pytest.mark.parametrize("note", ["[1]", "5", "{}", "{", '{"low_m": null, "metres_per_step": 1}',
                                  '{"low_m": 1e999, "metres_per_step": 1}', "[" * 200_000])
def test_a_heightmap_with_a_damaged_scale_says_so(note):
    with pytest.raises(ValueError, match="Invalid CartoVox heightmap elevation scale"):
        read_source(_heightmap(note), "world.png")


def _npy_header(shape):
    text = ("{'descr': '<f8', 'fortran_order': False, 'shape': %r, }" % (shape,)).ljust(117) + "\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(text)) + text.encode()


def test_a_grid_of_more_cells_than_any_picture_is_refused_before_it_is_read():
    with pytest.raises(ValueError, match="more cells than CartoVox can read"):
        read_source(_npy_header((200_000, 400_000)) + b"\0" * 64, "world.npy")
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("elevation.npy", _npy_header((40_000, 40_000)) + b"\0" * 64)
    with pytest.raises(ValueError, match="more cells than CartoVox can read"):
        read_source(out.getvalue(), "world.npz")


def test_a_broken_archive_is_a_file_that_could_not_be_read():
    out = io.BytesIO()
    np.savez_compressed(out, elevation=np.random.default_rng(1).normal(size=(32, 64)))
    whole = out.getvalue()
    damaged = whole[:200] + bytes(200) + whole[400:]
    for data in (b"PK\3\4junk" * 20, damaged):
        with pytest.raises(ValueError, match="Could not read that .npz file"):
            read_source(data, "world.npz")
    assert read_source(whole, "world.npz")["shape"] == [32, 64]
