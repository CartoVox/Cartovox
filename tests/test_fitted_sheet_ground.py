"""Fitted sheet blocks have the same pixels and overlays as whole painting."""

from types import SimpleNamespace as Namespace

import numpy as np
from PIL import Image
import pytest

from world import raster_tiles, render
from world.sphere import Grid


@pytest.mark.parametrize("sheet", ["Settlement", "Landmarks"])
@pytest.mark.parametrize("scale", [1, 2, 3, 4])
def test_fitted_sheet_ground_reuses_only_exact_blocks(tmp_path, monkeypatch, sheet, scale):
    shape = (137, 271)
    grid = Grid(shape[1], shape[0], 6300)
    rng = np.random.default_rng(12)
    y, x = np.indices(shape)
    land = (x < 36) | (x >= 246) | ((y >= 45) & (y < 113) & (x < 106))
    elev = np.where(land, rng.uniform(10, 3000, shape), rng.uniform(-7000, -30, shape))
    suitability = rng.random(shape)
    lake = (x >= 29) & (x < 35) & (y >= 22) & (y < 27)
    hydro = Namespace(lake=lake, displayed_lakes=Namespace(lake=lake, salt_pan=np.zeros_like(land)),
                      is_major_river=(x == 34) & (y > 25) & (y < 34))
    civ = Namespace(suitability=suitability, secondary=[], towns=[],
                    cradles=[{"lat": 10.0, "lon": -130.0}])
    settlement = Namespace(roads=[[(40, 267), (40, 270), (40, 0), (40, 5)]],
                           road_class=["trunk"], sea_lanes=[[(55, 107), (52, 121)]],
                           forts=[{"row": 45, "col": 9}])
    fantasy = Namespace(regions=[{"name": "Aegis", "kind": "fortress", "lat": 19.0,
                                  "lon": -142.0, "custom_lore": "Author canon"}])
    names = {"cities": {"C1": "Aster"}, "powers": {"P1": "Aegis"}}
    monkeypatch.setattr(render, "_sheet_scale", lambda grid: scale)
    original_base = render._sheet_base
    actual_cache = raster_tiles.pixels
    original_resize = Image.Image.resize
    paints = []
    resizes = []

    def count_resize(self, size, *args, **kwargs):
        if self.mode == "F":
            resizes.append(size)
        return original_resize(self, size, *args, **kwargs)

    def count_painted(path, fields, paint, **kwargs):
        def counted(block):
            paints.append(block["coverage"].shape)
            return paint(block)

        return actual_cache(path, fields, counted, **kwargs)

    monkeypatch.setattr(Image.Image, "resize", count_resize)
    monkeypatch.setattr(raster_tiles, "pixels", count_painted)
    path = tmp_path / "kept.png"

    def draw(output):
        if sheet == "Settlement":
            return render.render_civilization(grid, land, civ, hydro, output, names,
                                              settlement, elev=elev)
        return render.render_landmarks_routes(grid, elev, land, civ, hydro, output,
                                              names, settlement, fantasy)

    def oracle():
        with monkeypatch.context() as stock:
            def whole(*args, **kwargs):
                return original_base(*args, **{**kwargs, "out_path": None})

            stock.setattr(render, "_sheet_base", whole)
            ref = tmp_path / "whole.png"
            return draw(ref).tobytes(), ref.read_bytes()

    cold = draw(path).tobytes()
    cold_png = path.read_bytes()
    total_blocks = -(-shape[0] * scale // raster_tiles.TILE) * -(-shape[1] * scale // raster_tiles.TILE)
    cold_resizes = len(resizes)
    assert paints == []  # whole Pillow path is cheaper to seed a cold cache
    assert (cold, cold_png) == oracle()
    paints.clear()
    resizes.clear()
    assert draw(path).tobytes() == cold
    assert paints == []
    if scale > 1:
        assert 0 < len(resizes) < cold_resizes
    warm_resizes = len(resizes)

    # Change an island and its sea depths on both sides of the date line,
    # at the polar edge. Lakes and labels continue through the public path.
    land[0:4, :3] = False
    elev[0:4, :3] = -320.0
    elev[0:4, -3:] += 330
    suitability[4:8, :3] = 0.1
    lake[22, 29] = False
    paints.clear()
    resizes.clear()
    updated = draw(path).tobytes()
    updated_png = path.read_bytes()
    assert updated != cold
    assert 0 < len(paints) < total_blocks
    if scale > 1:
        assert warm_resizes < len(resizes)
        assert all(width * height < shape[0] * shape[1] * scale**2
                   for width, height in resizes[warm_resizes:])
    assert (updated, updated_png) == oracle()
