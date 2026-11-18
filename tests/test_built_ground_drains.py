"""Built ground diverts rivers and drains its own rainfall and melt."""
from dataclasses import replace

import numpy as np
import pytest

from world import built_ground
from world.built_ground import URBAN_LOSS_FRACTION, drain_capacity_m3s
from world.config import CONFIG
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from tests.test_sealed_runoff import audit
from world.sphere import Grid

H, W = 13, 24


def valley(sealed=None, rain=6000., lake=False, coast=0, tributary=None):
    """A valley draining west to the sea, its trunk along row 6; ``sealed``
    is a town's built ground. ``lake`` sinks a hollow at columns 10-13 that
    fills to a lake spilling west at (6, 9); ``coast`` columns are sea;
    ``tributary`` folds the north side into a side valley that joins the
    trunk at about that column."""
    cfg = replace(CONFIG, width=W, height=H, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0., river_threshold_km2=60.)
    rows, cols = np.mgrid[0:H, 0:W]
    z = cols * 20. + np.abs(rows - 6) * 30. + 5.
    if lake:
        z[5:8, 10:14] -= 150.
    if tributary is not None:
        z[:6] += np.abs(cols[:6] - tributary) * 40.
    z[:, :max(coast, 1)] = -10.
    return Hydrology(Grid(W, H, cfg.radius_km), cfg, z, z > 0., np.full(z.shape, rain),
                     np.full(z.shape, 15.), sealed=sealed).run()


def town(cells=((6, 8),)):
    mask = np.zeros((H, W), dtype=bool)
    for cell in cells:
        mask[cell] = True
    return mask


def channel_from(hydrology, cell):
    down = hydrology.channel_downstream.ravel()
    path = []
    while cell >= 0:
        assert cell not in path
        path.append(cell)
        cell = int(down[cell])
    return np.asarray(path)


def test_the_upstream_river_reaches_the_sea_around_the_town():
    paved = town()
    source = 6 * W + 15
    old_path = channel_from(valley(), source)
    assert paved.ravel()[old_path].any()
    built = valley(paved)
    path = channel_from(built, source)
    assert not paved.ravel()[path].any()
    assert not built.land.ravel()[path[-1]]
    beside = path[(path % W) == 8]
    assert beside.size and built.is_river.ravel()[beside].any()
    (record,) = built_ground.summary_records(built, {})
    assert record["culverts"] == 0 and not record["rivers"]
    assert audit(built).status == "pass"


def test_local_stormwater_overflow_is_measured_without_changing_the_river(monkeypatch):
    built = valley(town())
    (area,) = built.built_ground_drains["areas"]
    assert area["capacity_m3s"] == pytest.approx(drain_capacity_m3s(area["area_km2"]))
    assert area["capacity_m3s"] == pytest.approx(0.9 * 25e-3 / 3600. * area["area_km2"] * 1e6)
    assert 0 < area["wettest_load_m3s"] < area["capacity_m3s"]
    assert area["inflow_reaches"] == [] and area["culverts"] == []
    monkeypatch.setattr(built_ground, "DESIGN_STORM_MM_H", 0.1)
    narrow = valley(town())
    (drain,) = narrow.built_ground_drains["areas"]
    assert drain["overflow_seasons"] == ["annual"]
    assert drain["overflow_m3s"] == pytest.approx(drain["wettest_load_m3s"] - drain["capacity_m3s"])
    for key in ("discharge_seasonal_m3yr", "is_river", "water", "runoff_annual_mm"):
        np.testing.assert_array_equal(getattr(narrow, key), getattr(built, key), err_msg=key)


def test_a_light_rain_town_keeps_up():
    (area,) = valley(town(), rain=500.).built_ground_drains["areas"]
    assert area["overflow_m3s"] == 0. and area["overflow_seasons"] == []
    assert area["wettest_load_m3s"] < area["capacity_m3s"]


def test_urban_loss_is_a_fixed_share_that_leaves_the_water_budget():
    from tests.test_scientific_validation import _valid_legacy_fields
    from world.scientific_validation import validate_archive_fields
    built = valley(town(((5, 8), (6, 8), (7, 8))))
    mask = built.sealed
    liquid = built.surface_liquid_annual_mm + built.sealed_glacier_melt_mm_yr
    np.testing.assert_allclose(built.sealed_urban_loss_mm_yr[mask], URBAN_LOSS_FRACTION * liquid[mask])
    assert not built.sealed_urban_loss_mm_yr[~mask].any()
    np.testing.assert_allclose(built.runoff_annual_mm[mask], (1. - URBAN_LOSS_FRACTION) * liquid[mask])
    volume = np.asarray(built.g.cell_area_km2) * 1000.
    (area,) = built.built_ground_drains["areas"]
    assert area["urban_loss_m3yr"] == pytest.approx(float((built.sealed_urban_loss_mm_yr * volume)[mask].sum()))
    account = built.lake_routing["sealed_runoff"]
    assert account["urban_loss_m3yr"] == pytest.approx(area["urban_loss_m3yr"])
    assert account["urban_loss_fraction"] == URBAN_LOSS_FRACTION
    fields = (_valid_legacy_fields(built.land.shape) | built.export_fields()
              | dict(land=built.land, elevation=built.elev))
    assert validate_archive_fields(fields)["passed"]


def test_two_separate_towns_are_two_drain_areas():
    built = valley(town(((6, 8), (2, 18))))
    areas = built.built_ground_drains["areas"]
    assert len(areas) == 2 and sorted(len(area["cells"]) for area in areas) == [1, 1]


def test_without_built_ground_the_graph_has_no_drains_or_culverts():
    for plain in (valley(), valley(np.zeros((H, W), dtype=bool))):
        assert getattr(plain, "built_ground_drains", None) is None
        graph = build_hydrology_graph(plain)
        assert "built_ground" not in graph
        assert not any(key.startswith("culvert") for row in graph["river_reaches"] for key in row)


@pytest.mark.parametrize("coast", [0, 9])
def test_a_spilling_lake_keeps_its_identity_and_moves_its_outlet_off_the_streets(coast):
    (original,) = valley(lake=True, coast=coast).lake_nodes
    mask = town([divmod(original.outlet_cell, W)])
    built = valley(mask, lake=True, coast=coast)
    (lake,) = [node for node in built.lake_nodes if node.id == original.id]
    assert lake.hydrologically_open and lake.outflow_m3yr > 0
    assert lake.outlet_cell != original.outlet_cell
    path = channel_from(built, lake.spill_cell)
    assert not mask.ravel()[path].any() and not built.land.ravel()[path[-1]]
    assert audit(built).status == "pass"


@pytest.mark.parametrize(("cells", "options"), [
    ([(6, 8)], {}),
    ([(row, col) for row in (5, 6, 7) for col in (8, 9)], {}),
    ([(6, 8)], {"coast": 8}),
    ([(6, 9)], {"lake": True}),
    ([(6, 8)], {"tributary": 10}),
])
def test_external_water_goes_around_the_town_and_its_rain_still_drains(cells, options):
    built = valley(town(cells), **options)
    paved = built.sealed.ravel()
    for receiver in (built.channel_downstream, built.flow_receiver_a, built.flow_receiver_b):
        down = receiver.ravel()
        incoming = np.flatnonzero(~paved & (down >= 0))
        assert not paved[down[incoming]].any()
    assert not (built.is_river.ravel() & paved).any()
    graph = build_hydrology_graph(built)
    assert not graph["built_ground"]["culverts"]
    for reach in built.river_reaches:
        assert not paved[reach["path"]].any()
    budget = built.lake_routing["budget_m3yr"]
    assert budget["unresolved"] == 0.
    assert budget["ocean_runoff"] + budget["ocean_spill"] + budget["consumed"] == pytest.approx(
        budget["runoff"], rel=1e-10)
    (area,) = built.built_ground_drains["areas"]
    assert area["runoff_m3yr"] > 0. and area["mean_load_m3s"] > 0.
