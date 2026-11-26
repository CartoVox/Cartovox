"""Render Studio's layered Photoshop file (world/render_psd.py).

Every file written here is read back with the reader the .psd import uses
(world/import_psd.py) and, for the flattened picture, with Pillow: names,
order, opacity, visibility, blend modes and pixels must come back as they
went in. A .psb is read by the small reader below, since neither the import
nor Pillow opens one.
"""
from __future__ import annotations

import json
import struct

import numpy as np
import pytest
from PIL import Image

from world import cartography, import_psd, render_psd
from world.render_psd import PsdLayer, PsdWriteError


def _unpacked(data: bytes, width: int, rows: int) -> np.ndarray:
    return np.asarray(Image.frombytes("L", (width, rows), data, "packbits", "L"))


def _sheet(height=20, width=40, seed=0):
    rng = np.random.default_rng(seed)
    ocean = np.zeros((height, width, 4), np.uint8)
    ocean[..., :3] = (20, 60, 120)
    ocean[..., 3] = 255
    ocean[:, :5, 2] = rng.integers(0, 256, (height, 5))
    ink = np.zeros((height, width, 4), np.uint8)
    ink[4:9, 10:30] = (200, 30, 10, 180)
    ink[6, 12:14, 3] = 255
    shade = rng.integers(0, 256, (height, width, 4)).astype(np.uint8)
    return ocean, ink, shade


# --- PackBits -----------------------------------------------------------------

@pytest.mark.parametrize("seed", range(6))
def test_packbits_round_trips_every_row_on_its_own(seed):
    rng = np.random.default_rng(seed)
    rows, width = int(rng.integers(1, 9)), int(rng.integers(1, 700))
    plane = rng.integers(0, 256, (rows, width)).astype(np.uint8)
    if seed % 2:
        # Long runs past a packet's 128, short runs, and lone bytes.
        plane = np.repeat(rng.integers(0, 3, (rows, width // 50 + 1)), 50, axis=1)[:, :width]
        plane = plane.astype(np.uint8)
        plane[:, ::7] = 9
    counts, data = render_psd.packbits_rows(plane)
    assert counts.shape == (rows,) and counts.sum() == len(data)
    assert np.array_equal(_unpacked(data, width, rows), plane)
    position = 0
    for row in range(rows):
        piece = data[position:position + int(counts[row])]
        assert np.array_equal(_unpacked(piece, width, 1)[0], plane[row])
        position += int(counts[row])


def test_packbits_packs_runs_and_never_grows_past_the_bound():
    flat = np.full((3, 1000), 7, np.uint8)
    counts, _data = render_psd.packbits_rows(flat)
    # 1000 equal bytes: eight packets of two bytes.
    assert counts.tolist() == [16, 16, 16]
    noise = np.random.default_rng(1).integers(0, 256, (2, 1000)).astype(np.uint8)
    counts, _data = render_psd.packbits_rows(noise)
    assert (counts <= 1000 + (1000 + 127) // 128).all()
    for width in (1, 2, 3):
        plane = np.arange(width * 2, dtype=np.uint8).reshape(2, width)
        counts, data = render_psd.packbits_rows(plane)
        assert np.array_equal(_unpacked(data, width, 2), plane)


# --- blend modes ----------------------------------------------------------------

def test_every_render_studio_blend_has_photoshops_key():
    assert render_psd.BLEND_KEYS == {
        "normal": b"norm", "multiply": b"mul ", "screen": b"scrn", "overlay": b"over",
        "soft-light": b"sLit", "hard-light": b"hLit", "color-dodge": b"div ",
        "color-burn": b"idiv", "darken": b"dark", "lighten": b"lite",
        "difference": b"diff", "exclusion": b"smud", "hue": b"hue ",
        "saturation": b"sat ", "color": b"colr", "luminosity": b"lum "}
    for mode in cartography.SHEET_BLENDS:
        assert len(render_psd.blend_key(mode)) == 4
    with pytest.raises(ValueError):
        render_psd.blend_key("plus-lighter")


# --- the file ---------------------------------------------------------------------

def _write(tmp_path, layers, composite, name="sheet.psd"):
    target = tmp_path / name
    height, width = composite.shape[:2]
    written = render_psd.write_psd(str(target), width, height, layers, composite)
    return target, target.read_bytes(), written


def test_header_and_section_lengths_add_up(tmp_path):
    ocean, ink, shade = _sheet()
    _target, data, written = _write(
        tmp_path, [PsdLayer("Ocean", ocean), PsdLayer("Ink", ink)], ocean)
    assert written["version"] == 1 and written["bytes"] == len(data)
    signature, version, channels, height, width, depth, mode = struct.unpack(
        ">4sH6xHIIHH", data[:26])
    assert (signature, version, channels, height, width, depth, mode) == (b"8BPS", 1, 4, 20, 40, 8, 3)
    position = 26
    assert struct.unpack(">I", data[position:position + 4])[0] == 0
    position += 4
    resources = struct.unpack(">I", data[position:position + 4])[0]
    block = data[position + 4:position + 4 + resources]
    assert b"8BIM\x04\x0f" in block and b"8BIM\x03\xed" in block  # ICC profile, resolution
    position += 4 + resources
    section = struct.unpack(">I", data[position:position + 4])[0]
    info = struct.unpack(">I", data[position + 4:position + 8])[0]
    assert info % 2 == 0 and section == info + 8
    assert struct.unpack(">h", data[position + 8:position + 10])[0] == -2
    position += 4 + section
    assert struct.unpack(">H", data[position:position + 2])[0] == 1
    counts = np.frombuffer(data[position + 2:position + 2 + 4 * height * 2], ">u2")
    assert position + 2 + counts.size * 2 + int(counts.sum()) == len(data)


def test_the_import_reads_back_names_order_opacity_blends_and_pixels(tmp_path):
    ocean, ink, shade = _sheet()
    empty = np.zeros_like(ocean)
    layers = [PsdLayer("Ocean", ocean), PsdLayer("Höhe ☼ relief", shade, blend="multiply", opacity=0.6),
              PsdLayer("Rivers", lambda: ink, blend="soft-light", visible=False),
              PsdLayer("Nothing here", empty, blend="color-burn")]
    composite = ocean.copy()
    composite[0, 0, 3] = 0
    _target, data, _written = _write(tmp_path, layers, composite)
    header, records, _tree = import_psd._open(data)
    assert (header["width"], header["height"], header["mode"]) == (40, 20, 3)
    assert [r["name"] for r in records] == ["Ocean", "Höhe ☼ relief", "Rivers", "Nothing here"]
    assert [r["blend"] for r in records] == ["norm", "mul ", "sLit", "idiv"]
    assert [r["opacity"] for r in records] == [255, 153, 255, 255]
    assert [r["visible"] for r in records] == [True, True, False, True]
    assert records[2]["box"] == (10, 4, 30, 9)
    assert records[3]["box"] == (0, 0, 0, 0)
    for record, layer in zip(records[:3], layers):
        expected = layer.pixels() if callable(layer.pixels) else layer.pixels
        image = import_psd._layer_image(data, record, header["mode"])
        placed = import_psd._on_canvas(image, record["box"], (40, 20))
        got = np.asarray(placed.convert("RGBA"))
        painted = expected[..., 3] > 0
        assert np.array_equal(got[..., 3], expected[..., 3])
        assert np.array_equal(got[painted], expected[painted])
    assert import_psd._layer_image(data, records[3], header["mode"]) is None
    # Pillow, the second reader, sees the composite: straight colour where
    # the sheet is opaque, laid on white where it is not.
    flat = np.asarray(import_psd._composite(data).convert("RGBA"))
    assert np.array_equal(flat[1:], composite[1:])
    assert tuple(flat[0, 0]) == (255, 255, 255, 0)
    listed = import_psd.list_layers(data, "sheet.psd")
    assert [row["name"] for row in listed["rows"][1:]] == ["Rivers", "Höhe ☼ relief", "Ocean"]


def test_a_sheet_past_30000_pixels_becomes_a_large_document(tmp_path):
    width, height = render_psd.PSD_MAX_SIDE + 1, 2
    layer = np.zeros((height, width, 4), np.uint8)
    layer[:, 100:200] = (1, 2, 3, 255)
    composite = np.full((height, width, 4), 255, np.uint8)
    _target, data, written = _write(tmp_path, [PsdLayer("Wide", layer, blend="screen")],
                                    composite, "wide.psb")
    assert written["version"] == 2
    assert struct.unpack(">4sH", data[:6]) == (b"8BPS", 2)
    with pytest.raises(import_psd.PsdError) as refused:
        import_psd.list_layers(data, "wide.psb")
    assert refused.value.code == "psb"
    # A .psb's own lengths: 8-byte sections and channel lengths, 4-byte rows.
    position = 26 + 4
    position += 4 + struct.unpack(">I", data[position:position + 4])[0]
    section, info = struct.unpack(">QQ", data[position:position + 16])
    assert section == info + 12
    position += 16
    assert struct.unpack(">h", data[position:position + 2])[0] == -1
    position += 2
    top, left, bottom, right, channel_count = struct.unpack(">iiiiH", data[position:position + 18])
    assert (top, left, bottom, right, channel_count) == (0, 100, 2, 200, 4)
    position += 18
    channels = [struct.unpack(">hQ", data[position + 10 * i:position + 10 * i + 10])
                for i in range(4)]
    assert [channel_id for channel_id, _length in channels] == [-1, 0, 1, 2]
    position += 40
    assert data[position:position + 12] == b"8BIMscrn" + bytes([255, 0, 8, 0])
    extra = struct.unpack(">I", data[position + 12:position + 16])[0]
    position += 16 + extra
    alpha_length = channels[0][1]
    assert struct.unpack(">H", data[position:position + 2])[0] == 1
    counts = np.frombuffer(data[position + 2:position + 2 + 4 * height], ">u4")
    assert 2 + counts.size * 4 + int(counts.sum()) == alpha_length
    rows = data[position + 2 + 4 * height:position + alpha_length]
    assert (_unpacked(rows, 100, height) == 255).all()


def test_sizes_photoshop_cannot_open_are_refused_plainly():
    assert render_psd.check_size(30000, 15000) == 1
    assert render_psd.check_size(30001, 10) == 2
    with pytest.raises(PsdWriteError) as refused:
        render_psd.check_size(300001, 10)
    assert "300,000 pixels on a side" in str(refused.value)
    with pytest.raises(PsdWriteError):
        render_psd.check_size(0, 10)


# --- Render Studio bundles ----------------------------------------------------------

def _bundle(tmp_path, *, tiled=False, opacity=0.6):
    ocean, ink, _shade = _sheet()
    baked = ink.copy()
    baked[..., 3] = np.rint(baked[..., 3] * opacity).astype(np.uint8)
    root = tmp_path / "bundle"
    (root / "layers").mkdir(parents=True)
    Image.fromarray(ocean, "RGBA").save(root / "layers" / "00_ocean.png")
    Image.fromarray(baked, "RGBA").save(root / "layers" / "01_rivers.png")
    manifest = {
        "tiled": tiled, "resolution": {"width": 40, "height": 20},
        "appearance": {"filter": "none", "layer_styles": {"rivers": {"opacity": opacity}}},
        "layers": [{"id": "ocean", "label": "Ocean", "file": "layers/00_ocean.png"},
                   {"id": "rivers", "label": "Rivers", "file": "layers/01_rivers.png",
                    "blend": "multiply"}],
        "honesty": {"statement": "Test sheet.", "simulation": {}, "render": {}},
    }
    (root / "render_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root, ink, baked


def test_a_bundle_keeps_its_opacity_as_the_layers_and_its_sheet_as_the_composite(tmp_path):
    from world import render_studio
    root, ink, baked = _bundle(tmp_path)
    target = tmp_path / "out.psd"
    render_psd.bundle_psd(str(root), str(target))
    data = target.read_bytes()
    header, records, _tree = import_psd._open(data)
    assert [(r["name"], r["blend"], r["opacity"]) for r in records] == [
        ("Ocean", "norm", 255), ("Rivers", "mul ", 153)]
    image = import_psd._layer_image(data, records[1], header["mode"])
    got = np.asarray(import_psd._on_canvas(image, records[1]["box"], (40, 20)).convert("RGBA"))
    # The opacity came out of the pixels, and Photoshop's slider puts it back.
    assert np.abs(got[..., 3].astype(int) - ink[..., 3]).max() <= 1
    assert np.array_equal(np.rint(got[..., 3].astype(int) * 153 / 255).astype(np.uint8), baked[..., 3])
    sheet = np.asarray(render_studio.flatten(json.loads(
        (root / "render_manifest.json").read_text()), str(root)))
    assert np.array_equal(np.asarray(import_psd._composite(data).convert("RGBA")), sheet)


def test_a_tiled_bundle_is_refused_with_a_reason(tmp_path):
    root, _ink, _baked = _bundle(tmp_path, tiled=True)
    with pytest.raises(PsdWriteError) as refused:
        render_psd.bundle_psd(str(root), str(tmp_path / "out.psd"))
    assert "Render at 8K or smaller" in str(refused.value)
