"""The continent and region maps' checks (world/tile_validation.py): warn,
never fail, and reach the generate job's result."""

from types import SimpleNamespace

import numpy as np

from world import continent_generation as cg
from world import region_generation as rg
from world import tile_validation as tv


def _sound(shape=(6, 6)):
    """A window of land whose water, climate and life agree: a river down
    the middle column, flowing south and gaining."""
    land = np.ones(shape, dtype=bool)
    river = np.zeros(shape, dtype=bool)
    river[:, 3] = True
    direction = np.where(river, 6, -1).astype(np.int8)    # (1, 0): one row south
    rows = np.indices(shape)[0]
    return {"land": land, "elevation": (100.0 - 10.0 * rows).astype(np.float32),
            "precip_annual": np.full(shape, 800.0), "runoff_annual_mm": np.full(shape, 300.0),
            "land_evapotranspiration_mm": np.full(shape, 500.0),
            "temp_annual": np.full(shape, 12.0), "temp_warmest": np.full(shape, 20.0),
            "temp_coldest": np.full(shape, 3.0), "is_river": river,
            "flow_direction": direction,
            "discharge_mean_m3s": np.where(river, 5.0 + rows, 0.0),
            "lake": np.zeros(shape, dtype=bool), "lake_depth_m": np.zeros(shape),
            "biome_id": np.full(shape, 12), "soil_id": np.full(shape, 2)}


def _check(arrays):
    tallies = {}
    tv.check_arrays(arrays, np.ones(arrays["land"].shape, dtype=bool), tallies)
    return {row["id"]: row for row in tv.report(tallies)["checks"]}


def test_a_sound_window_passes_every_check():
    checks = _check(_sound())
    assert {row["status"] for row in checks.values()} == {"pass"}
    assert len(checks) == 7          # no lake, so no shore to read


def test_runoff_above_the_rain_and_an_open_water_year_warn():
    arrays = _sound()
    arrays["runoff_annual_mm"][1, 1] = 3324.0        # the R5 focus's number
    checks = _check(arrays)
    row = checks["water.runoff_within_rain"]
    assert row["status"] == "warning" and row["evidence"]["flagged"] == 1
    assert row["evidence"]["worst"] == 2524.0
    assert row["evidence"]["examples"][0]["row"] == 1
    assert checks["water.year_closes"]["status"] == "warning"


def test_a_river_losing_its_flow_or_climbing_warns():
    arrays = _sound()
    arrays["discharge_mean_m3s"][4, 3] = 0.0
    arrays["elevation"][:, 3] = 50.0 + 10.0 * np.arange(6)
    checks = _check(arrays)
    assert checks["water.discharge_downstream"]["evidence"]["flagged"] == 1
    assert checks["water.discharge_downstream"]["status"] == "warning"
    downhill = checks["water.rivers_downhill"]
    assert downhill["status"] == "warning" and downhill["evidence"]["worst"] == 10.0


def test_dry_shore_below_a_lakes_surface_warns():
    arrays = _sound()
    arrays["lake"][0:2, 0:2] = True
    arrays["lake_depth_m"][0:2, 0:2] = 30.0           # surface at 130 m or more
    checks = _check(arrays)
    row = checks["water.lake_shores"]
    assert row["status"] == "warning" and row["evidence"]["flagged"] > 0


def test_impossible_climates_and_soils_warn():
    arrays = _sound()
    arrays["temp_warmest"][0, 0] = 5.0                # below the year's mean
    arrays["biome_id"][2, 2] = 20                     # tropical rainforest ...
    arrays["temp_coldest"][2, 2] = -10.0              # ... in frost
    arrays["land"][5, 5] = False                      # soil at sea
    checks = _check(arrays)
    assert checks["climate.temperature_order"]["evidence"]["flagged"] == 1
    assert checks["life.biome_climate"]["evidence"]["flagged"] == 1
    assert checks["ground.soil_on_land"]["evidence"]["flagged"] == 1


def test_a_procedural_window_without_climate_skips_those_checks():
    arrays = {k: v for k, v in _sound().items()
              if k in ("land", "elevation", "is_river", "flow_direction",
                       "discharge_mean_m3s", "lake", "lake_depth_m")}
    checks = _check(arrays)
    assert set(checks) == {"water.discharge_downstream", "water.rivers_downhill"}


def test_places_in_the_sea_roads_over_water_and_shared_names_warn():
    wet = np.zeros((10, 10), dtype=bool)
    wet[:, 7:] = True
    record = {"places": [{"id": "a", "name": "Ost", "work_cell": [1, 1]},
                         {"id": "b", "name": "Ost", "work_cell": [2, 8]}],
              "roads": [{"id": "r1", "kind": "trunk", "work_path": [[1, 1], [1, 9]]},
                        {"id": "r2", "kind": "ferry", "work_path": [[2, 6], [2, 9]]},
                        {"id": "r3", "kind": "track", "work_path": [[1, 1], [5, 5]]}],
              "divisions": [{"name": "Barony of Ost"}]}
    checks = {row["id"]: row for row in tv.peoples_results(record, wet)}
    assert checks["peoples.places_on_land"]["evidence"]["examples"] == [{"id": "b"}]
    assert checks["peoples.roads_over_water"]["evidence"]["examples"] == [{"id": "r1"}]
    assert checks["peoples.names_unique"]["evidence"]["examples"] == [{"id": "Ost"}]
    assert all(row["status"] == "warning" for row in checks.values())


def _handle():
    # The job handle's surface the runners use (world/jobs.py JobHandle).
    seen = {}
    return seen, SimpleNamespace(progress=lambda *a: None, log=lambda *a: None,
                                 update=lambda **fields: seen.update(fields),
                                 stop_requested=lambda: False,
                                 complete=lambda message, outputs: seen.update(outputs),
                                 fail=lambda exc, message: seen.update(failed=message),
                                 cancelled=lambda *a: None)


def test_the_continent_job_reports_its_warnings(monkeypatch):
    record = {"status": "generated", "levels": {"standard": {"tiles": [], "cells": 0}},
              "generation": {"validation": {"warnings": ["25.0% of river cells flow up"]}}}
    monkeypatch.setattr(cg, "generate", lambda *a, **k: record)
    seen, handle = _handle()
    cg.run_job(handle, "/nowhere", 1)
    assert seen["warnings"] == ["25.0% of river cells flow up"]


def test_the_region_job_reports_its_tiles_and_peoples_warnings(monkeypatch):
    record = {"status": "generated", "steps": [], "measured": {},
              "validation": {"warnings": ["a tile warning"]}}
    settled = {"measured": {"places_by_class": {}, "divisions": 0},
               "timings": {"total_seconds": 0.0}}
    from world import region_peoples as rp
    from world import tile_validation
    monkeypatch.setattr(rg, "generate", lambda *a, **k: record)
    monkeypatch.setattr(rp, "build", lambda *a, **k: settled)
    monkeypatch.setattr(rg, "_save", lambda *a, **k: None)
    monkeypatch.setattr(tile_validation, "peoples_checks", lambda *a, **k: [
        {"id": "peoples.places_on_land", "status": "warning", "message": "1 places stand in "
         "the sea or a lake", "evidence": {}}])
    seen, handle = _handle()
    rg.run_job(handle, "/nowhere", "r0123456789", "standard", peoples=True)
    assert seen["warnings"] == ["a tile warning", "1 places stand in the sea or a lake"]
    # The build's pictures go with it.
    assert seen["live_preview"] is None


def test_a_check_that_cannot_run_never_fails_the_build(monkeypatch):
    def broken(*_a, **_k):
        raise ValueError("no tiles")
    monkeypatch.setattr(tv, "validate_continent", broken)
    out = cg.validation("/nowhere", 1)
    assert out["warnings"] == ["The checks could not run: no tiles"]
