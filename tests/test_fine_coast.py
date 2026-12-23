"""A region's coast traced on the author's own picture (world/fine_coast.py)."""

from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from PIL import Image

from world import fine_coast as fc
from world import region_drawing as rd

LAND, SEA = (196, 180, 140), (120, 160, 190)


def _coast(rows, cols):
    """An island whose shore has teeth finer than the import's working copy."""
    y, x = np.mgrid[:rows, :cols]
    y, x = (y + 0.5) / rows - 0.5, (x + 0.5) / rows - 0.5 * cols / rows
    around = np.arctan2(y, x)
    return np.hypot(x, y) < 0.32 + 0.012 * np.sign(np.sin(around * 170))


def _png(land, colours=(LAND, SEA)):
    out = io.BytesIO()
    Image.fromarray(np.where(land[..., None], *colours).astype(np.uint8)).save(out, "PNG", compress_level=1)
    return out.getvalue()


def _small(land, by):
    rows, cols = land.shape
    return land.reshape(rows // by, by, cols // by, by).mean(axis=(1, 3)) > 0.5


def _wrong(fine, land):
    return float((fine != land).mean())


@pytest.fixture(scope="module")
def big():
    return _coast(3000, 4000)


def test_a_big_import_keeps_the_teeth_its_working_copy_lost(tmp_path, big):
    """The whole way in: the upload, its confirmed reading and the region's sheet."""
    from studio_routes.jobs import _terrain_upload
    upload = {"name": "big.png", "data_url": "data:image/png;base64," + base64.b64encode(_png(big)).decode(),
              "interpretation": {"confirmed": True, "complete_world": False}}
    sheet = rd.from_terrain(_terrain_upload(upload, str(tmp_path)))
    assert max(sheet["land"].shape) <= 2048
    assert sheet["fine_shape"] == [3000, 4000]
    made = rd.variant(sheet, 1, width_km=4000.0, height_km=3000.0, peak_m=900.0)
    y, x = 1500.0 - (np.arange(1000, 2000) + 0.5), (np.arange(2800, 3200) + 0.5) - 2000.0
    want = big[1000:2000, 2800:3200]
    now, on = rd.drawn_land(made, y, x, 1.0)
    before, _ = rd.drawn_land(dict(made, fine=None), y, x, 1.0)
    assert on.all()
    assert _wrong(now, want) < 0.25 * _wrong(before, want)
    # Tiles meet: a window cut elsewhere gives the cells they share the same side.
    beside, _ = rd.drawn_land(made, y[300:700], x[50:330], 1.0)
    assert np.array_equal(beside, now[300:700, 50:330])
    path = str(tmp_path / "sheet.npz")
    rd.save(path, made)
    again = rd.load(path, made["digest"])
    assert again["fine_shape"] == [3000, 4000] and np.array_equal(again["fine"], made["fine"])


def test_what_the_author_changed_in_the_review_stays_changed(big):
    confirmed = _small(big, 4)
    confirmed[20:60, 20:90] = True          # land painted on open sea
    confirmed[350:400, 480:540] = False     # a lake painted inland
    fine = fc.trace(_png(big), {}, confirmed)
    assert fine[100:220, 100:340].all() and not fine[1420:1580, 1940:2140].any()
    assert _wrong(fine[:, 2400:], big[:, 2400:]) < 0.002


def test_swapped_turned_and_framed_maps_follow_their_picture(big):
    truth = _small(big, 4)
    assert _wrong(fc.trace(_png(big), {"operations": [{"op": "invert"}]}, ~truth), ~big) < 0.002
    for step, turn in (({"op": "rotate", "quarter_turns": 1}, lambda a: np.rot90(a, 1)),
                       ({"op": "flip", "axis": 1}, lambda a: np.flip(a, 1)),
                       ({"op": "roll", "columns": 100}, lambda a: np.roll(a, 100 * a.shape[1] // 1000, 1))):
        fine = fc.trace(_png(big), {"operations": [step]}, np.ascontiguousarray(turn(truth)))
        assert _wrong(fine, turn(big)) < 0.002, step
    sheet = np.zeros((3400, 4400), bool)
    sheet[200:3200, 300:4300] = big
    frame = {"source_frame": {"applied": True, "bounds": [300, 200, 4300, 3200]}}
    assert _wrong(fc.trace(_png(sheet), frame, truth), big) < 0.002


def test_lettering_and_ink_beside_a_shore_do_not_become_islands(big):
    drawn = np.array(Image.open(io.BytesIO(_png(big))))
    drawn[1504:1509, 3000:3004] = LAND
    out = io.BytesIO()
    Image.fromarray(drawn).save(out, "PNG", compress_level=1)
    assert not fc.trace(out.getvalue(), {}, _small(big, 4))[1504:1509, 3000:3004].any()


@pytest.mark.parametrize("bits", [8, 16])
def test_a_big_height_picture_keeps_the_contour_of_its_water_line(bits):
    y, x = np.mgrid[:2400, :3200]
    tones = np.clip(0.9 - np.hypot(x - 1600, y - 1200) / 1500 + 0.02 * np.sin(x / 9) * np.sin(y / 9), 0, 1)
    line = 102.5 / 255  # Between two of an 8-bit picture's greys.
    land = tones > line
    out = io.BytesIO()
    Image.fromarray(np.rint(tones * (2 ** bits - 1)).astype(np.uint16 if bits == 16 else np.uint8)).save(
        out, "PNG", compress_level=1)
    confirmed = tones.reshape(600, 4, 800, 4).mean(axis=(1, 3)) > line
    fine = fc.trace(out.getvalue(), {}, confirmed, heights=True)
    assert fine.shape == land.shape
    assert _wrong(fine, land) < 0.25 * _wrong(np.kron(confirmed, np.ones((4, 4), bool)), land)


def test_a_picture_that_adds_nothing_or_cannot_be_followed_is_left_alone(big):
    confirmed = _small(big, 4)
    assert fc.trace(_png(confirmed), {}, confirmed) is None, "no larger than the confirmed map"
    assert fc.trace(b"not a picture", {}, confirmed) is None
    assert fc.trace(_png(big), {"operations": [{"op": "smooth"}]}, confirmed) is None
    assert fc.trace(_png(big), {"source_frame": {"applied": True, "kind": "sheet"}}, confirmed) is None
    other = np.roll(confirmed, 200, axis=1)
    kept = fc.trace(_png(big), {}, other)
    assert kept is None or _wrong(kept, np.kron(other, np.ones((4, 4), bool))) < 0.02


def test_the_largest_pictures_are_traced_at_a_bounded_size():
    assert fc.fine_shape((14400, 19200), (1024, 1365)) == (6928, 9237)
    rows, cols = fc.fine_shape((16384, 32768), (1024, 2048))
    assert rows * cols <= fc.MAX_PIXELS and max(rows, cols) <= fc.MAX_SIDE
    assert fc.fine_shape((1000, 2000), (1000, 2000)) is None
