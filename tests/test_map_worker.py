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


def test_a_worker_makes_the_build_grid_from_its_size(monkeypatch):
    # A sphere's grid goes to the worker as its size, not its 20 MB of planes,
    # and the worker's grid is the build's to the bit.
    from world import map_worker
    grid, _land, _field = _fields()
    sent = map_worker._portable(grid)
    assert sent[:4] == ("sphere", 96, 48, 6371.0)
    monkeypatch.setattr(map_worker, "_GRID", None)
    map_worker._start(sent, None)
    made = map_worker._GRID
    assert made.gpu_backend == grid.gpu_backend
    for name in ("lat2d", "lon2d", "xyz", "dlon_km", "cell_area_km2"):
        assert np.array_equal(getattr(made, name), getattr(grid, name))


def test_a_shipped_object_refuses_a_field_it_was_not_sent():
    from types import SimpleNamespace
    from world.map_worker import NotShipped, ship
    sent = ship(SimpleNamespace(lake=1, rivers=2), ("lake", "deltas"))
    assert sent.lake == 1
    # A field the object never had reads as missing, as on the object.
    assert getattr(sent, "deltas", "none") == "none"
    # One it had and was not sent is not quietly read as missing.
    with pytest.raises(NotShipped):
        getattr(sent, "rivers", None)
    assert ship(None, ("lake",)) is None


def test_a_sheet_the_worker_cannot_draw_is_drawn_in_place(tmp_path):
    grid, land, field = _fields()
    maps = MapWorker(grid)
    if maps.pool is None:
        pytest.skip("this machine has no room for a second process")
    drawn = []
    maps.draw("render_scalar", land, field, *_scalar(str(tmp_path / "missing" / "x.png")),
              here=lambda: drawn.append("here"))
    maps.wait()
    assert drawn == ["here"]


def test_a_sheet_with_its_copies_is_drawn_by_name(tmp_path):
    # ``module.function`` of world/ is drawn as world/render.py's functions are.
    from world import map_worker
    assert map_worker._drawing("map_worker.relief_sheets") is map_worker.relief_sheets
    from world import render
    assert map_worker._drawing("render_scalar") is render.render_scalar
