"""A stroke's segments are evaluated only where their capsule can reach.

The window is a speed-up, never a change: every stroke must weigh exactly
what the full-width sweep weighs, across the dateline, over the poles, for
every tool and pressure mode. A 110-stroke review took 73 s on a full grid
before the window and hit the browser's 30 s review timeout.
"""
import math
import time

import numpy as np
import pytest

import world.sculpt_stroke as stroke
from world.sphere import Grid


def _path(rng, count, lat, lon, step):
    nodes, angle = [], rng.uniform(0, 2 * math.pi)
    for _ in range(count):
        nodes.append({"lat": round(lat, 3), "lon": round(lon, 3),
                      "p": round(float(rng.uniform(0.05, 1)), 3)})
        angle += rng.normal(0, 0.5)
        lat = max(-90.0, min(90.0, lat + step * math.sin(angle)))
        lon = ((lon + step * math.cos(angle) + 180) % 360) - 180
    return nodes


@pytest.mark.parametrize("width", [97, 360])
def test_window_weighs_exactly_what_the_full_sweep_weighs(width, monkeypatch):
    rng = np.random.default_rng(width)
    grid = Grid(width, width // 2, 6371.0)
    cases = []
    for _ in range(80):
        lat = float(rng.choice([rng.uniform(-60, 60), rng.uniform(78, 90),
                                rng.uniform(-90, -78)]))
        lon = float(rng.choice([rng.uniform(-180, 180), 179.6, -179.7]))
        cases.append(stroke.validate_stroke({
            "mode": "stroke",
            "tool": str(rng.choice(["raise", "cliff", "smooth"])),
            "path": _path(rng, int(rng.choice([1, 2, 6, 40])), lat, lon,
                          float(rng.uniform(0.05, 8))),
            "radius_km": float(rng.choice([5, 150, 565, 1500])),
            "hardness": float(rng.uniform(0, 1)),
            "pressure": str(rng.choice(stroke.PRESSURE)),
            "side": str(rng.choice(stroke.CLIFF_SIDES)),
        }))
    windowed = [stroke.stroke_weights(grid, params) for params in cases]
    monkeypatch.setattr(stroke, "_segment_columns", lambda *_: None)
    for params, (weights, first, last) in zip(cases, windowed):
        full, full_first, full_last = stroke.stroke_weights(grid, params)
        assert (first, last) == (full_first, full_last)
        assert np.array_equal(weights, full)


def test_a_planet_long_stroke_is_cheap():
    rng = np.random.default_rng(1)
    grid = Grid(1440, 720, 6371.0)
    params = stroke.validate_stroke({
        "mode": "stroke", "tool": "raise", "radius_km": 565,
        "path": _path(rng, 1000, -30.0, -100.0, 0.6)})
    started = time.perf_counter()
    stroke.stroke_weights(grid, params)
    # The full-width sweep took about 12 s here; the window takes ~0.2 s.
    assert time.perf_counter() - started < 3.0
