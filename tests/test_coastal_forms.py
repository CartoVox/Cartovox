"""Drowned valleys and tidal funnels (world/coastal_forms.py).

On a synthetic coast: the sea's rise drowns only ground the ocean reaches,
a funnel opens only at a macrotidal mouth no delta fills, held ground is never
touched, and a world without a glacial history is left exactly as it was. On
a small real world: the change is saved as ``coastal_form_m``, the drainage
repair's record still checks out, and a local rebuild that moves ground within
reach of the drowned coast drowns it again there and stays local.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

from world import coastal_forms as cf
from world.config import CONFIG
from world.sea_basins import enclosed_water, land_mask
from world.sphere import Grid

W, H = 720, 360
COAST = 180          # the first sea row
TOP = 150            # each river's first channel row


def _coast():
    """Land north of row 180 on a low coastal plain, sea south of it."""
    grid = Grid(W, H, 6100.0)
    rows = np.arange(H)[:, None] + np.zeros((1, W), dtype=int)
    land = rows < COAST
    elev = np.where(land, 4.0 + (COAST - 1 - rows) * 3.0, -40.0)
    return grid, elev.astype(float), land


def _hydro(grid, elev, land, rivers):
    """A routed river network: each ``(col, drainage_km2)`` a channel running
    due south from row 150 into the sea."""
    size = H * W
    down = np.full(size, -1, dtype=np.int64)
    channel = np.zeros(size, dtype=bool)
    drainage = np.zeros(size)
    records = []
    for col, km2 in rivers:
        path = [row * W + col for row in range(TOP, COAST + 1)]
        for a, b in zip(path, path[1:]):
            down[a] = b
        channel[path[:-1]] = True
        drainage[path[:-1]] = km2
        records.append({"path": np.array(path), "terminal_kind": "ocean",
                        "drainage_km2": float(km2), "discharge_m3yr": 1e10, "length_km": 1.0})
    shape = (H, W)
    return SimpleNamespace(
        g=grid, cfg=CONFIG, land=land, elev=elev, rivers=records,
        channel_downstream=down, is_river=channel.reshape(shape),
        channel_drainage_km2=drainage.reshape(shape), drainage_km2=drainage.reshape(shape),
        channel_step_km=np.full(shape, float(grid.dlat_km)),
        water=np.zeros(shape, dtype=bool), lake_nodes=[],
        # One basin with no relief: BQART gives no load, so nothing refills.
        drainage_basin_id=np.zeros(shape, dtype=np.int64), temp=np.full(shape, 10.0))


def _cell(row, col):
    return row * W + col


def test_the_lowstand_is_the_worlds_glacial_history():
    assert cf.lowstand_m(CONFIG) == pytest.approx(120.0)
    assert cf.lowstand_m(dataclasses.replace(CONFIG, glacial_history_strength=0.5)) == pytest.approx(60.0)
    assert cf.lowstand_m(dataclasses.replace(CONFIG, glacial_history_strength=0.0)) == 0.0
    assert cf.lowstand_m(dataclasses.replace(CONFIG, glaciation_enabled=False)) == 0.0
    # An Ice age planet stands at its lowstand now: there is nothing to drown.
    assert cf.lowstand_m(dataclasses.replace(CONFIG, glacial_sea_level_drop_m=120.0)) == 0.0
    # Bigger rivers cut deeper at their mouths, never past the lowstand.
    assert cf.incision_m(1e4, 120.0) < cf.incision_m(1e6, 120.0) <= 120.0


def test_no_glacial_history_leaves_the_coast_as_it_was():
    grid, elev, land = _coast()
    hydro = _hydro(grid, elev, land, [(100, 2e6)])
    cfg = dataclasses.replace(CONFIG, glacial_history_strength=0.0)
    assert cf.shape_coast(cfg, grid, hydro, elev, land, tidal_range_at=lambda r: [10.0] * len(r)) is None


def test_a_big_river_drowns_its_valley_into_the_sea_and_makes_no_lake():
    grid, elev, land = _coast()
    hydro = _hydro(grid, elev, land, [(100, 2e6)])
    formed = cf.shape_coast(CONFIG, grid, hydro, elev, land, tidal_range_at=lambda r: [0.5] * len(r))
    assert formed is not None
    drowned = formed["drowned"]
    assert drowned.reshape(-1)[_cell(COAST - 1, 100)]          # its mouth
    assert drowned.reshape(-1)[_cell(COAST - 2, 100)]          # and up its valley
    assert not drowned[:TOP].any()
    z, new_land = formed["elevation"], formed["land"]
    assert (z[drowned] < -cf.MIN_DEPTH_M).all() and not new_land[drowned].any()
    np.testing.assert_array_equal(new_land, land_mask(grid, z))
    assert not enclosed_water(grid, ~new_land).any()
    # Everything else is the ground it was, and the saved change is exact.
    np.testing.assert_array_equal(z[~drowned], elev[~drowned])
    change = formed["change_m"]
    assert change.dtype == np.float64 and (change[drowned] < 0).all() and not change[~drowned].any()
    saved = z.astype(np.float32).astype(np.float64)
    np.testing.assert_array_equal(saved - change, elev.astype(np.float32).astype(np.float64))
    assert formed["report"]["rias"] == 1 and formed["report"]["estuaries"] == 0
    # The report says which river cut it: its main channel from the mouth up.
    trunk = formed["report"]["ria_mouths"][0]["trunk"]
    assert trunk == [_cell(row, 100) for row in range(COAST - 1, TOP - 1, -1)][:cf.TRUNK_CELLS]
    json.dumps(formed["report"])


def test_the_rivers_whose_valleys_drowned_are_found_on_the_final_coast():
    grid, elev, land = _coast()
    hydro = _hydro(grid, elev, land, [(100, 2e6), (400, 2e6)])
    formed = cf.shape_coast(CONFIG, grid, hydro, elev, land, tidal_range_at=lambda r: [0.5] * len(r))
    # The water is routed again on the new coast: each river now ends where
    # its drowned valley begins, and a third river reaches an undrowned shore.
    drowned = formed["drowned"]
    final = []
    for col in (100, 400, 600):
        head = next((row for row in range(TOP, COAST + 1) if drowned[row, col]), COAST)
        final.append({"path": np.array([_cell(row, col) for row in range(TOP, head + 1)]),
                      "terminal_kind": "ocean", "drainage_km2": 2e6 - col})
    after = SimpleNamespace(rivers=final, coastal_form_m=formed["change_m"])
    report = formed["report"]
    assert cf.drowned_rivers(grid, after, formed["land"], report) == {0, 1}
    # Found by its trunk alone when the report lists it, by its mouth when not.
    assert cf.drowned_rivers(grid, after, formed["land"], {}) == {0, 1}
    after.rivers[1]["terminal_kind"] = "lake"
    assert cf.drowned_rivers(grid, after, formed["land"], report) == {0, 1}
    assert cf.drowned_rivers(grid, after, formed["land"], {}) == {0}
    assert cf.drowned_rivers(grid, SimpleNamespace(rivers=final, coastal_form_m=None), land, report) == set()


def test_ground_the_ocean_does_not_reach_is_never_drowned():
    grid, elev, land = _coast()
    # A hill in the valley two cells from the coast: the floor stays above
    # the sea there, so the low valley behind it would only be a lake.
    elev[COAST - 3, 100] = 400.0
    hydro = _hydro(grid, elev, land, [(100, 2e6)])
    formed = cf.shape_coast(CONFIG, grid, hydro, elev, land, tidal_range_at=lambda r: [0.5] * len(r))
    assert formed is not None
    drowned = formed["drowned"]
    assert drowned[COAST - 1, 100] and drowned[COAST - 2, 100]
    assert not drowned[:COAST - 2].any()
    assert formed["report"]["stranded_cells_left"] > 0
    assert not enclosed_water(grid, ~formed["land"]).any()


def test_a_funnel_opens_only_at_a_macrotidal_mouth_no_delta_fills():
    grid, elev, land = _coast()
    # Small rivers: their valleys are narrower than half a cell, so only a
    # tide can open their mouths.
    rivers = [(200, 20000.0), (300, 20000.0), (400, 20000.0)]
    hydro = _hydro(grid, elev, land, rivers)
    tides = {200: 8.0, 300: 8.0, 400: 1.0}
    fan = {"apex": _cell(COAST - 1, 300), "cells": [_cell(COAST, 300)]}

    def tidal_range_at(records):
        return [tides[r["col"]] for r in records]

    formed = cf.shape_coast(CONFIG, grid, hydro, elev, land, built_deltas=[fan],
                            tidal_range_at=tidal_range_at)
    assert formed is not None
    drowned = formed["drowned"]
    assert drowned[COAST - 1, 200]                  # macrotidal, no delta
    assert not drowned[:, 300].any()                # the delta's river
    assert not drowned[:, 400].any()                # microtidal
    report = formed["report"]
    assert report["estuaries"] == 1 and report["rias"] == 0
    row = report["estuary_mouths"][0]
    assert row["tidal_range_m"] == 8.0 and row["mouth_width_km"] == pytest.approx(32.0)
    assert row["trunk"][0] == _cell(COAST - 1, 200) and row["drainage_km2"] == 20000.0
    # Deepest at the mouth, by the tide.
    assert formed["elevation"][COAST - 1, 200] == pytest.approx(-(2 * 8.0 + 2.0))


def test_within_makes_only_the_valleys_and_funnels_that_meet_it():
    """A local rebuild drowns again only the rivers whose valley or funnel
    meets its edited reach (world/local_rebuild.drown_again): those come out
    as a whole pass makes them, and the rest are left out of the change."""
    grid, elev, land = _coast()
    rivers = [(100, 2e6), (400, 2e6), (600, 20000.0)]
    hydro = _hydro(grid, elev, land, rivers)

    def tides(records):
        return [8.0 if r["col"] == 600 else 0.5 for r in records]

    whole = cf.shape_coast(CONFIG, grid, hydro, elev, land, tidal_range_at=tides)
    assert whole["report"]["rias"] == 2 and whole["report"]["estuaries"] == 1
    within = np.zeros(land.shape, dtype=bool)
    within[COAST - 1, 98:103] = True               # the first river's mouth
    within[COAST - 1, 598:603] = True              # and the funnel's
    part = cf.shape_coast(CONFIG, grid, hydro, elev, land, tidal_range_at=tides, within=within)
    drowned = part["drowned"]
    assert part["report"]["rias"] == 1 and part["report"]["estuaries"] == 1
    assert not drowned[:, 300:500].any()
    for cols in (slice(0, 300), slice(500, W)):
        np.testing.assert_array_equal(drowned[:, cols], whole["drowned"][:, cols])
        np.testing.assert_array_equal(part["change_m"][:, cols], whole["change_m"][:, cols])
    # Nothing it meets: nothing drowned.
    assert cf.shape_coast(CONFIG, grid, hydro, elev, land, tidal_range_at=tides,
                          within=np.zeros(land.shape, dtype=bool)) is None


def test_held_ground_is_never_drowned():
    grid, elev, land = _coast()
    hydro = _hydro(grid, elev, land, [(100, 2e6), (200, 20000.0)])
    blocked = np.zeros(land.shape, dtype=bool)
    blocked[:, 90:110] = True                       # a kept area over the big river
    formed = cf.shape_coast(CONFIG, grid, hydro, elev, land, blocked=blocked,
                            tidal_range_at=lambda r: [8.0] * len(r))
    assert formed is not None
    assert not formed["drowned"][blocked].any()
    assert formed["drowned"][COAST - 1, 200]
    # Ice in the cold phase made the valley a fjord's: no ria there.
    ice = np.zeros(land.shape)
    ice[:, :150] = 1.0
    formed = cf.shape_coast(CONFIG, grid, hydro, elev, land, glacial_intensity=ice,
                            tidal_range_at=lambda r: [0.5] * len(r))
    assert formed is None or not formed["drowned"][:, :150].any()


# ---------------------------------------------------------------------------
# A small real world
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("coastal-forms")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        # A great moon's tides, so this coarse grid opens funnels too.
        build_world(dataclasses.replace(
            CONFIG, seed=22, width=360, height=180, out_dir=str(built), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40,
            moon_mass_lunar=4.6, moon_distance_km=268000.0, moon_orbital_period_days=16.0,
            tidal_amplification=1.35, max_tidal_range_m=42.0), atlas_enabled=False)
        yield SimpleNamespace(root=root, built=built)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_the_drowned_ground_is_saved_and_the_repair_still_checks_out(world):
    from world.drainage_validation import saved_checks
    with np.load(world.built / "world_data.npz") as saved:
        archive = {name: np.asarray(saved[name]) for name in saved.files}
    assert "coastal_form_m" in archive, "the test world drowns nothing"
    form = archive["coastal_form_m"]
    drowned = form != 0
    assert form.dtype == np.float64 and drowned.any() and (form[drowned] < 0).all()
    assert not archive["land"][drowned].any() and (archive["elevation"][drowned] < 0).all()
    assert not (drowned & archive["delta_built_ground"]).any()
    results = saved_checks(world.built, archive)
    assert all(r.status == "pass" for r in results), [(r.id, r.status, r.message)
                                                      for r in results]
    summary = json.loads((world.built / "world_summary.json").read_text())
    report = summary["coastal_forms"]
    assert report["drowned_cells"] == int(drowned.sum())
    assert report["stranded_cells_left"] >= 0 and report["lowstand_m"] == 120.0


def test_a_local_rebuild_near_the_drowned_coast_drowns_it_again_and_stays_local(world, tmp_path):
    """Since Delta V12 an edit within reach of a drowned valley rebuilt the
    whole world. The valleys within reach of the moved ground are drowned
    again on it, as a full rebuild drowns them (world/local_rebuild.py):
    the edit stays local, the saved world verifies, and outside the edited
    basins the drowned coast is the saved one to the byte."""
    from world.edit_influence import analyse
    from world.drainage_validation import saved_checks
    from world.override import resimulate_with_overrides
    from world.scientific_validation import validate_saved_world
    with np.load(world.built / "world_data.npz") as saved:
        drowned = saved["coastal_form_m"] != 0
        land = saved["land"].astype(bool)
        ice = saved["ice_fraction"] > 0
    h, w = land.shape

    def grow(mask):
        out = mask | np.roll(mask, 1, axis=1) | np.roll(mask, -1, axis=1)
        out[1:] |= mask[:-1]
        out[:-1] |= mask[1:]
        return out

    # Inland ground two cells from any sea, free of ice, and within the reach
    # the drowning reads (300 km: three cells here) of a drowned cell.
    shore = grow(grow(~land))
    near = grow(grow(grow(drowned)))
    site = land & ~shore & ~grow(grow(ice)) & near
    assert site.any(), "no inland ground lies within reach of the drowned coast"
    cells = np.argwhere(site)
    r, c = cells[np.argmin(np.abs(cells[:, 0] - h / 2))]
    lat, lon = 90.0 - (r + 0.5) * 180.0 / h, -180.0 + (c + 0.5) * 360.0 / w
    edits = {"elevation_nudges": [{"id": "edit_by_the_ria", "lat": lat, "lon": lon,
                                   "radius_km": 60.0, "mode": "delta", "delta_m": 200.0,
                                   "strength": 1.0}]}

    target = tmp_path / "edited"
    shutil.copytree(world.built, target)
    log = []
    seed = int(json.loads((target / "world_config.json").read_text())["seed"])
    # The footprint the rebuild ends with: the analysis's, widened by the
    # coast the sea's deposits are laid out again on and the courses beside.
    from world import edit_influence
    widened, widen = [], edit_influence.Influence.widen

    def record(self, *args, **kwargs):
        added = widen(self, *args, **kwargs)
        widened.append(self.masks["water"].copy())
        return added

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(edit_influence.Influence, "widen", record)
        stats = resimulate_with_overrides("probe", seed, "balanced", edits, output_dir=str(target),
                                          register=False, name_continuity=True,
                                          log_callback=log.append, local=True)
    said = "\n".join(log)
    assert (stats or {}).get("rebuilt") == "local", said
    assert re.search(r"drowned coasts: \d+ river valleys and \d+ tidal estuaries within reach "
                     r"of the edit drowned again", said), said
    with np.load(target / "world_data.npz") as saved:
        archive = {name: np.asarray(saved[name]) for name in saved.files}
    results = saved_checks(target, archive)
    assert all(r.status == "pass" for r in results), [(r.id, r.message) for r in results]
    assert validate_saved_world(target)["counts"]["error"] == 0
    form = archive["coastal_form_m"]
    outside = ~analyse(str(world.built), {}, edits, check_saved_ground=False).masks["water"]
    for footprint in widened:
        outside &= ~footprint
    with np.load(world.built / "world_data.npz") as saved:
        assert form[outside].tobytes() == np.asarray(saved["coastal_form_m"])[outside].tobytes()
        for name in ("coastal_deposit_kind", "barrier_density", "reef_kind", "reef_density"):
            if name in saved.files:
                assert archive[name][outside].tobytes() == np.asarray(saved[name])[outside].tobytes()
    summary = json.loads((target / "world_summary.json").read_text())
    assert summary["coastal_forms"]["drowned_cells"] == int((form != 0).sum())
    record = summary["local_rebuild"]["solves"][-1]["coastal_forms"]
    assert record["cells_taken_out"] > 0, record
