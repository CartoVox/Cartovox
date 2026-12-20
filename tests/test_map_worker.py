"""The data maps drawn in a worker process (world/map_worker.py)."""

from __future__ import annotations

from types import SimpleNamespace

import re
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


def test_globes_reuse_verified_clean_relief_and_redraw_after_change(tmp_path, monkeypatch):
    from PIL import Image

    from world import map_worker, render

    (tmp_path / "projection_sources").mkdir()
    grid = Grid(32, 16, 6371.0, drawing=True)
    clean = Image.new("RGB", (grid.w, grid.h), (72, 128, 178))
    dirtied = Image.new("RGB", clean.size, (114, 79, 63))
    clean_draws = []
    globes = render.render_globes

    def draw_relief(_grid, _cfg, _elev, _land, _hydro, out_path, **kw):
        clean_draws.append(kw["title"])
        sheet = clean.copy()
        sheet.putpixel((0, 0), (len(clean_draws), 1, 2))
        render._save_captioned(sheet, out_path, kw["title"], clean=clean)
        return clean

    globe_draws = []

    def draw_globes(grid, base, out_path):
        globe_draws.append(out_path)
        globes(grid, base, out_path, size=48)

    monkeypatch.setattr(render, "render_relief", draw_relief)
    monkeypatch.setattr(render, "render_globes", draw_globes)

    def draw(title):
        map_worker.relief_sheets(grid, SimpleNamespace(draw_titles=True), None, None, None,
                                str(tmp_path), title=title)

    globe = tmp_path / "03_globes.png"
    draw("First caption")
    original = globe.read_bytes()
    draw("Another caption")
    assert len(clean_draws) == 2 and len(globe_draws) == 1
    assert globe.read_bytes() == original

    globe.write_bytes(b"damaged")
    draw("Caption after corruption")
    assert len(globe_draws) == 2 and globe.read_bytes() == original

    clean = dirtied
    draw("A different clean sheet")
    assert len(globe_draws) == 3 and globe.read_bytes() != original


@pytest.mark.parametrize("draw_titles,title", [(True, "Physical map"), (False, "Physical map"), (True, None)])
def test_each_clean_projection_is_encoded_once(tmp_path, monkeypatch, draw_titles, title):
    from pathlib import Path
    from PIL import Image
    from world import map_worker, render

    grid, land, elev = _fields()
    cfg = SimpleNamespace(draw_titles=draw_titles, draw_graticule=False,
                          hillshade_exaggeration=1.0, hillshade_azimuth_deg=315.0)
    hydro = SimpleNamespace(lake=np.zeros_like(land), salt_pan=np.zeros_like(land))
    (tmp_path / "projection_sources").mkdir()
    saved = []
    original = Image.Image.save

    def save(image, path, *args, **kwargs):
        if isinstance(path, (str, Path)) and Path(path).parent == tmp_path / "projection_sources":
            # A clean copy may be written through windows_safe's temporary
            # name (.tmp-<name>-<8 hex>.png) and renamed into place.
            saved.append(re.sub(r"^\.tmp-(.+)-[0-9a-f]{8}\.png$", r"\1", Path(path).name))
        return original(image, path, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", save)
    monkeypatch.setattr(render, "render_globes", lambda grid, image, path: image.save(path))
    options = dict(title=title, draw_rivers=False)
    map_worker.relief_sheets(grid, cfg, elev, land, hydro, str(tmp_path), **options)
    map_worker.biome_sheets(grid, cfg, elev, land, hydro, land.astype(int), land * 0.5,
                           str(tmp_path), **options)
    assert saved == ["01_relief.png", "02_biomes.png"]
    for name in saved:
        with Image.open(tmp_path / "projection_sources" / name) as clean, Image.open(tmp_path / name) as sheet:
            assert clean.size == sheet.size and "atlas_caption" not in clean.info
            assert ("atlas_caption" in sheet.info) == bool(draw_titles and title)
            if not (draw_titles and title):
                assert clean.tobytes() == sheet.tobytes()
