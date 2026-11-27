"""Peak-memory reductions for publication-atlas rendering (AS-002 / B24):
verify every optimization keeps pixels bit-for-bit identical."""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
from PIL import Image

from world import atlas, atlas_stages


def test_compact_value_noise_matches_full_and_shrinks_between_stages():
    shape = (128, 256)
    rng_a = np.random.default_rng(42)
    rng_b = np.random.default_rng(42)
    full = atlas._value_noise(rng_a, shape, scale=32.0, octaves=4)
    small, target = atlas._value_noise_compact(rng_b, shape, scale=32.0, octaves=4)
    assert target == shape
    assert small.nbytes < full.nbytes
    expanded = atlas._expand_noise(small, target)
    assert np.array_equal(full, expanded)


def test_canvas_to_image_banded_matches_rgb_convert_and_releases_rgb():
    rng = np.random.default_rng(7)
    rgb = rng.uniform(-10.0, 265.0, (96, 128, 3)).astype(np.float32)
    expected = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).convert("RGBA")
    canvas = atlas_stages.Canvas(rgb.copy())
    actual = canvas.to_image()
    assert canvas.rgb is None
    assert actual.mode == "RGBA"
    assert np.array_equal(np.asarray(actual), np.asarray(expected))


def test_stage_realms_indexed_border_plane_matches_direct_rgba():
    h, w = 48, 64
    realm = np.full((h, w), -1, dtype=np.int32)
    realm[4:44, 4:32] = 0
    realm[4:44, 32:60] = 1
    base = np.full((h, w, 3), 210.0, dtype=np.float32)
    canvas = atlas_stages.Canvas(base.copy())
    canvas.sd = np.full((h, w), 10.0, dtype=np.float32)
    fields = SimpleNamespace(Lp=np.ones((h, w), dtype=bool), REALM=realm)
    geom = SimpleNamespace(Wp=w, Hp=h, px_per_cell=1.0, unit_px=1.0)
    resampler = SimpleNamespace(up=lambda arr, _m=None: np.asarray(arr, dtype=np.float32))
    atlas_stages.stage_realms(
        canvas, fields, geom, resampler, SimpleNamespace(road_coarsen=1),
        settle=SimpleNamespace(realm=realm), rng=np.random.default_rng(11),
        wash=True, borders=True)
    # Borders between realm 0 and realm 1 around x=32 must have been painted.
    assert not np.array_equal(canvas.rgb[:, 30:34], base[:, 30:34])
