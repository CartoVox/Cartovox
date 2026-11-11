"""Galloway's delta forms: river-, wave- or tide-dominated by the sediment each
carries at the mouth, and the fan shaped to match (world/delta_building.py,
packet docs/scientific-evidence/delta-forms-2026-10-16)."""

from __future__ import annotations

import numpy as np

from world import delta_building as db
from world.sphere import Grid

W, H = 360, 180
APEX = (89, 180)
MOUTH = (90, 180)


def _coast(depth_m=20.0):
    grid = Grid(W, H, 6371.0)
    rows = np.arange(H)[:, None] + np.zeros((1, W), dtype=int)
    land = rows < 90
    elev = np.where(land, 50.0 + (89 - rows) * 10.0, -float(depth_m))
    return grid, elev, land


def _flat(cell):
    return cell[0] * W + cell[1]


def test_real_deltas_take_their_galloway_form():
    # Pre-dam loads, mean discharge, lowland slope, mean wave height, tidal
    # range and the semidiurnal period (the Gulf's tide is diurnal).
    assert db.delta_form(330, 17000, 5e-5, 0.8, 0.4, 24.8)["form"] == "river"   # Mississippi
    assert db.delta_form(6, 2800, 1e-4, 1.8, 2.0, 12.4)["form"] == "wave"       # São Francisco
    assert db.delta_form(85, 6000, 2e-5, 0.8, 4.0, 12.4)["form"] == "tide"      # Fly
    assert db.delta_form(1000, 40000, 2e-5, 1.0, 3.5, 12.4)["form"] == "tide"   # Ganges-Brahmaputra
    shares = db.delta_form(6, 2800, 1e-4, 1.8, 2.0, 12.4)
    assert abs(shares["river"] + shares["wave"] + shares["tide"] - 1.0) < 1e-3


def test_no_tide_no_tidal_flux():
    assert db.tide_to_river(0.0, 12.4, 1000.0, 1e-4) == 0.0
    assert db.tide_to_river(3.0, None, 1000.0, 1e-4) == 0.0
    assert db.tide_to_river(3.0, float("inf"), 1000.0, 1e-4) == 0.0
    # More range, more tide; a steeper river lets the tide less far up it.
    assert db.tide_to_river(4.0, 12.4, 1000.0, 1e-4) > db.tide_to_river(2.0, 12.4, 1000.0, 1e-4)
    assert db.tide_to_river(4.0, 12.4, 1000.0, 1e-3) < db.tide_to_river(4.0, 12.4, 1000.0, 1e-4)
    # Waves carry more as they grow, steeply (Hs^2.4).
    assert db.wave_flux_kg_s(2.0) > 5.0 * db.wave_flux_kg_s(1.0) > 0.0


def _grow(form, cells=14):
    grid, elev, land = _coast()
    volume = cells * grid.cell_area_km2[90, 180] * 1e6 * (20.0 + db.TOP_M)
    grown = db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), volume, form=form)
    return grid, elev, land, np.asarray(grown["cells"])


def test_a_wave_fan_spreads_along_the_shore_and_a_river_fan_reaches_out():
    *_, river = _grow("river")
    *_, wave = _grow("wave")
    def extent(cells):
        rows, cols = np.divmod(cells, W)
        return rows.max() - MOUTH[0] + 1, cols.max() - cols.min() + 1
    river_out, river_along = extent(river)
    wave_out, wave_along = extent(wave)
    assert wave_along / wave_out > river_along / river_out
    assert wave_out < river_out


def test_a_tide_fan_keeps_its_mouth_open_and_the_river_leaves_by_one_channel():
    grid, elev, land, cells = _grow("tide")
    assert len(cells) >= 4 and _flat(MOUTH) not in set(cells.tolist())
    heights = db.fan_heights(grid, elev, land, cells)
    z = elev.astype(float).copy()
    after = land.copy()
    z.reshape(-1)[cells] = heights
    after.reshape(-1)[cells] = True
    fan = {"apex": _flat(APEX), "mouth": _flat(MOUTH), "cells": cells.tolist(), "form": "tide"}
    routing = db.plan_distributaries(grid, z, after, [fan])
    assert [arm["cells"] for arm in routing["arms"]] == [[_flat(APEX), _flat(MOUTH)]]
    assert routing["arms"][0]["share"] == 1.0


def test_a_river_fan_keeps_its_shape():
    # The river-dominated fan is the fan the builder grew before forms.
    grid, elev, land = _coast()
    volume = 14 * grid.cell_area_km2[90, 180] * 1e6 * (20.0 + db.TOP_M)
    plain = db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), volume)
    river = db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), volume, form="river")
    assert plain == river


def test_a_tide_mouth_with_no_room_for_bars_stays_an_estuary(monkeypatch):
    """No shallows beside the funnel: the tide carries the load away and no
    delta is built; the final hydrology is told, so it owes none there
    (packet docs/scientific-evidence/terrain-limits-2026-11-10). A delta the
    author asked for still builds its bars in the mouth."""
    from types import SimpleNamespace
    grid, elev, land = _coast(depth_m=3000.0)
    elev[90:96, 180] = -8.0                      # a shallow channel straight out, nothing beside it
    monkeypatch.setattr(db, "mouth_forcing", lambda *args, **kwargs: [
        {"wave_height_m": 0.3, "tidal_range_m": 6.0, "tide_period_hours": 12.4}])
    monkeypatch.setattr(db, "delta_form", lambda *args: {"form": "tide", "river": 0.2,
                                                         "wave": 0.0, "tide": 0.8})
    record = {"apex": _flat(APEX), "row": MOUTH[0], "col": MOUTH[1], "drainage_km2": 400000.0,
              "reach_km": 200.0, "sediment_mt_yr": 60.0, "discharge_m3s": 4000.0, "slope": 2e-5,
              "volume_m3": 4 * grid.cell_area_km2[90, 180] * 1e6 * (8.0 + db.TOP_M)}
    assert not db.grow_fan(grid, elev, land, _flat(APEX), _flat(MOUTH), record["volume_m3"],
                           form="tide")["cells"]
    built = db.build_deltas(grid, SimpleNamespace(deltas=[record]), elev, land)
    assert built["fans"] == [] and built["report"]["fans"] == 0
    assert built["estuaries"] == built["report"]["estuaries"]
    assert [(e["apex"], e["mouth"]) for e in built["estuaries"]] == [(_flat(APEX), _flat(MOUTH))]
    asked = db.build_deltas(grid, SimpleNamespace(deltas=[dict(record, requested="r1")]),
                            elev, land)
    assert asked["fans"] and not asked["estuaries"] and "estuaries" not in asked["report"]
