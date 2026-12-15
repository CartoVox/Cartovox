"""SH1 live reading uses native spherical areas and the planet's lighting."""
from dataclasses import replace
import numpy as np
import pytest

from world.config import CONFIG
from world.sphere import Grid
from world import candidate_reading as reading


def test_bands_partition_native_area_even_when_the_polar_circles_overlap():
    grid = Grid(72, 36, 6371)
    labels = np.ones((36, 72), int)
    labels[:, :36] = 2
    for tilt in (0, 24, 85, 95, 180):
        cfg = replace(CONFIG, axial_tilt_deg=tilt)
        data = reading.measure(cfg, grid, labels)
        assert sum(data['bands']) == pytest.approx(grid.total_area_km2)
        assert data['bands'][:3] == pytest.approx(data['bands'][3:])
        assert sorted(data['lines']) == [min(tilt, 180-tilt, abs(90-tilt)), max(min(tilt, 180-tilt), abs(90-tilt))]
        if tilt in (85, 95):
            assert data['cuts'] == [30, 60]
        half = reading.measure(cfg, grid, labels == 1)
        assert half['centre'] == pytest.approx([90, 0])
        assert sum(half['bands']) == pytest.approx(grid.total_area_km2 / 2)


def test_locked_heat_follows_the_substellar_point_and_high_ground_cools():
    grid = Grid(72, 36, 6371)
    cfg = replace(CONFIG, illumination_mode='fixed', substellar_lon_deg=90)
    sea = np.zeros((36, 72))
    data = reading.estimate(cfg, grid)
    assert data[18, 54] > data[18, 18] + 20
    assert data[18, 54] > data[0, 54]
    mask = sea > 0
    mask[14:24, 48:60] = True
    field = reading.refine(cfg, grid, mask * 500., mask, None, 0, None)
    assert field.shape == sea.shape and np.isfinite(field).all()
    assert field[18, 54] > field[18, 18]


def test_close_during_climate_refinement_drops_the_late_reply(monkeypatch):
    from types import SimpleNamespace
    from world import candidate_shape as shape

    def solve(base):
        shape.request(dict(action='close', session=session, revision=3))
        return 'out of date'

    session = 'late-climate'
    token = (session, 2)
    view = SimpleNamespace(source='card', base=None, reading=SimpleNamespace(climate=solve))
    monkeypatch.setattr(shape, '_active', token)
    monkeypatch.setattr(shape, '_views', {token: view})
    body = dict(action='read', source='card', session=session, revision=2, query={'climate': True})
    reply, status = shape.request(body)
    assert status == 200 and reply['cancelled'] and 'heat' not in reply
