"""Plates the author places in Deep Time (tester round 2026-09-23).

"More control in deep time (craton placement, plate movement direction,
starting fault lines, etc.)." The drawn crust already places the cratons.
A placed plate moves the nearest seed onto the author's point, so the
boundaries between plates move with it, and a heading sets the direction
it sets off in.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np
import pytest

from world.geologic_history import CycleConfig, GeologicCycle

ROOT = Path(__file__).resolve().parents[1]


def _xyz(lat, lon):
    lat, lon = np.radians(lat), np.radians(lon)
    return np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                     np.sin(lat)])


def _cycle(hints=()):
    cfg = dataclasses.replace(CycleConfig(), width=96, height=48,
                              plate_hints=tuple(hints)).validate()
    return GeologicCycle(cfg, None)


def test_a_placed_plate_sits_where_it_was_placed_and_moves_where_it_points():
    plain = _cycle()
    placed = _cycle([(10.0, 40.0, 90.0), (-30.0, -100.0, -1.0)])
    point = _xyz(10.0, 40.0)
    index = int(np.argmax(placed.plate_seed_xyz @ point))
    assert placed.plate_seed_xyz[index] @ point > 0.9999
    # East at the seed, from the Euler pole: the surface velocity there is
    # pole x seed.
    velocity = np.cross(placed.plate_euler_xyz[index], placed.plate_seed_xyz[index])
    east = np.cross([0.0, 0.0, 1.0], point)
    east /= np.linalg.norm(east)
    assert velocity @ east / np.linalg.norm(velocity) > 0.99
    # The count holds: a placed plate replaces one, it does not add one.
    assert len(placed.plate_seed_xyz) == len(plain.plate_seed_xyz)


def test_without_placed_plates_nothing_moves():
    first, second = _cycle(), _cycle()
    assert np.array_equal(first.plate_seed_xyz, second.plate_seed_xyz)
    assert np.array_equal(first.plate_euler_xyz, second.plate_euler_xyz)


def test_hints_are_validated():
    with pytest.raises(ValueError):
        dataclasses.replace(CycleConfig(), plate_hints=((0.0, 0.0, 400.0),)).validate()
    with pytest.raises(ValueError):
        dataclasses.replace(CycleConfig(), n_plates=3, plate_hints=tuple(
            (0.0, float(lon), -1.0) for lon in (0, 30, 60, 90))).validate()


def test_the_editor_sends_them_with_the_run():
    script = (ROOT / "web" / "geologic-history.js").read_text(encoding="utf-8")
    route = (ROOT / "studio_routes" / "geologic_history.py").read_text(encoding="utf-8")
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="history-place-plates"' in page
    assert "plate_hints: platePayload()" in script
    assert "plate_hints=tuple(hints)" in route
