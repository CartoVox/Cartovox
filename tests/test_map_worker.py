"""The data maps drawn in a worker process (world/map_worker.py)."""

from __future__ import annotations

import numpy as np
import pytest

from world.generation_performance import worker_limit
from world.map_worker import MapWorker
from world.sphere import Grid


def _fields():
    rng = np.random.default_rng(4)
    grid = Grid(96, 48, 6371.0)
    land = rng.random((48, 96)) > 0.6
    return grid, land, rng.normal(size=(48, 96)) * 20.0


def _scalar(path):
    return (path, "Mean annual surface temperature", "RdYlBu_r", "°C")


def test_a_sheet_drawn_in_the_worker_is_the_sheet_drawn_in_place(tmp_path):
    from world import render
    grid, land, field = _fields()
    render.render_scalar(grid, land, field, *_scalar(str(tmp_path / "here.png")), vmin=-40, vmax=40)
    maps = MapWorker(grid)
    if maps.pool is None:
        pytest.skip("this machine has no room for a second process")
    maps.draw("render_scalar", land, field, *_scalar(str(tmp_path / "there.png")), vmin=-40, vmax=40)
    # The sheet is taken as it is asked for, whatever happens to its field.
    field[:] = 0.0
    maps.wait()
    assert maps.pool is None
    assert (tmp_path / "there.png").read_bytes() == (tmp_path / "here.png").read_bytes()


def test_a_run_held_to_one_worker_draws_in_place(tmp_path):
    grid, land, field = _fields()
    with worker_limit(1):
        maps = MapWorker(grid)
        assert maps.pool is None
        maps.draw("render_scalar", land, field, *_scalar(str(tmp_path / "here.png")))
    # Drawn before ``draw`` returned: there is nothing to wait for.
    assert (tmp_path / "here.png").is_file()
    maps.wait()


def test_a_sheet_that_fails_in_the_worker_fails_the_wait(tmp_path):
    grid, land, field = _fields()
    maps = MapWorker(grid)
    if maps.pool is None:
        pytest.skip("this machine has no room for a second process")
    maps.draw("render_scalar", land, field, *_scalar(str(tmp_path / "missing" / "x.png")))
    maps.draw("render_scalar", land, field, *_scalar(str(tmp_path / "after.png")))
    with pytest.raises(OSError):
        maps.wait()
    # The sheets after the failed one are still drawn, and the worker gone.
    assert (tmp_path / "after.png").is_file()
    assert maps.pool is None
    maps.wait()


def test_maps_share_a_budget_with_city_sheets_and_leave_a_core_free(monkeypatch):
    from world.generation_performance import publication_limit, publication_workers
    gib = 1024**3
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (10*gib, 16*gib))
    monkeypatch.setattr('world.performance.allowance_bytes', lambda: 0)
    monkeypatch.setattr('os.cpu_count', lambda: 6)
    assert publication_workers(gib) == 5
    assert publication_workers(gib, 5*gib) == 3
    with publication_limit(2):
        assert publication_workers(gib) == 2
        with worker_limit(1):
            assert publication_workers(gib) == 1
