"""A volcano stamped, undone, the author's own image stamped and applied.

The Sculptor's Stamp tool (world/sculpt_stamp.py) sets a whole landform down
at once. Under the pointer it shows where it would land before the click;
the click is one pending edit the live ground paints at once; Undo takes it
away; an image the author chooses becomes a stamp of its own, and Apply
rebuilds the world with it. Like the crater journey this one needs a world
that can be rebuilt, so it starts from a fresh copy of a Sketch world.
"""
import json
import shutil
import struct
import zlib

import numpy as np
import pytest

from test_crater_flow import WORLD_NAME, _fresh_world, _on_map, _screen
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def _png(path, width=40, height=24):
    """A grayscale PNG: a bright dome on a dark ground."""
    r = np.arange(height)[:, None]
    c = np.arange(width)[None, :]
    gray = 255 * np.exp(-(((c - width / 2) / (width / 4)) ** 2 + ((r - height / 2) / (height / 4)) ** 2))
    rows = b"".join(b"\x00" + bytes(row) for row in gray.astype(np.uint8))

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def _inland(world_dir, skip=0):
    """A lowland cell well inside the land, between 15 and 45 degrees."""
    with np.load(world_dir / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        z = saved["elevation"].astype(float)
    h, w = land.shape
    inner = land.copy()
    for _step in range(4):
        shrunk = inner.copy()
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            shrunk &= np.roll(inner, shift, axis=axis)
        inner = shrunk
    lat = (90.0 - (np.arange(h) + 0.5) * 180.0 / h)[:, None] + 0.0 * z
    rows, cols = np.nonzero(inner & (np.abs(lat) > 15) & (np.abs(lat) < 45) & (z < 1200))
    row, col = int(rows[skip * len(rows) // 3]), int(cols[skip * len(rows) // 3])
    return {"lat": 90.0 - (row + 0.5) * 180.0 / h, "lon": -180.0 + (col + 0.5) * 360.0 / w}


def _rise(page, place):
    return page.evaluate("([lat, lon]) => window.mapEditor.live.heightAt(lat, lon)"
                         " - window.mapEditor.live.savedHeightAt(lat, lon)",
                         [place["lat"], place["lon"]])


@pytest.mark.viewports("desktop", reason="the stamp's records do not depend on the layout")
def test_a_volcano_is_stamped_and_undone_and_an_image_stamp_is_applied(atlas_page, tmp_path):
    page = atlas_page.page
    world_dir = _fresh_world()
    first, second = _inland(world_dir, 0), _inland(world_dir, 2)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()

    raise_sculptor(page)
    assert page.locator('.sculpt-palette [data-tool="stamp"]').count() == 1
    page.get_by_label("Sculpt tool", exact=True).select_option("stamp")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    assert page.locator("#sculpt-tool-name").inner_text() == "Stamp"
    assert page.locator("#editor-stamp-shape").input_value() == "volcano"
    assert page.evaluate("document.querySelector('#editor-stamp-shape option[value=image]').disabled")
    page.evaluate("window.mapEditor.setBrushRadiusKm(450)")
    page.evaluate("window.mapEditor.setBrushIntensityM(2000)")
    page.locator('#btn-minimize-sculptor').click()

    # Under the pointer the volcano shows where it would land.
    near = _screen(page, first["lat"], first["lon"])
    _on_map(page, near)
    page.mouse.move(near[0] - 30, near[1])
    page.mouse.move(*near)
    page.wait_for_function("Boolean(window.mapEditor.live.draft)")
    assert page.evaluate("window.mapEditor.pendingEdits.elevation_nudges.length") == 0

    # Clicked, it is one pending edit, painted at once.
    page.mouse.click(*near)
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["mode"] == "stroke" and record["tool"] == "stamp"
    assert record["stamp_shape"] == "volcano" and record["stamp_blend"] == "add"
    assert record["path"] == [{"lat": record["lat"], "lon": record["lon"]}]
    assert not page.evaluate("Boolean(window.mapEditor.live.draft)")
    centre = {"lat": record["lat"], "lon": record["lon"]}
    assert _rise(page, centre) > 500.0

    # Undo takes it away, ground and all.
    page.locator('#btn-minimize-sculptor').click()
    assert "Volcano" in page.locator("#sculpt-pending-list").inner_text()
    page.locator('#btn-undo-edit').click()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 0")
    page.wait_for_function("(window.mapEditor.live.summary()?.affected_cells || 0) === 0")
    assert abs(_rise(page, centre)) < 1e-6

    # The author's own image, raised to on the ground's own level.
    page.locator("#editor-stamp-image-file").set_input_files(str(_png(tmp_path / "dome.png")))
    page.wait_for_function("document.getElementById('editor-stamp-shape').value === 'image'")
    assert "dome.png" in page.locator("#editor-stamp-image-name").inner_text()
    page.locator("#editor-stamp-blend").select_option("raise")
    page.locator('#btn-minimize-sculptor').click()
    there = _screen(page, second["lat"], second["lon"])
    _on_map(page, there)
    page.mouse.move(*there)
    page.mouse.click(*there)
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    record = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges[0]")
    assert record["stamp_shape"] == "image" and record["stamp_blend"] == "raise"
    image = record["stamp_image"]
    assert (image["width"], image["height"], image["name"]) == (40, 24, "dome.png")
    centre = {"lat": record["lat"], "lon": record["lon"]}
    assert _rise(page, centre) > 300.0

    # Applied: reviewed, then rebuilt with the stamp in the edit list.
    with np.load(world_dir / "world_data.npz") as saved:
        before = saved["elevation"].astype(float)
    page.locator('#btn-minimize-sculptor').click()
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled",
                           timeout=180_000)
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    saved = json.loads((world_dir / "overrides.json").read_text())
    stamps = [op for op in saved["elevation_nudges"] if op.get("tool") == "stamp"]
    assert len(stamps) == 1 and stamps[0]["stamp_image"]["data"] == image["data"]
    with np.load(world_dir / "world_data.npz") as rebuilt:
        after = rebuilt["elevation"].astype(float)
        h, w = after.shape
        r = int((90.0 - centre["lat"]) / 180.0 * h)
        c = int((centre["lon"] + 180.0) / 360.0 * w) % w
        assert after[r, c] - before[r, c] > 200.0
    shutil.rmtree(world_dir, ignore_errors=True)
