"""Built ground's drains: a river keeps its course under a town in culverts,
the town's drains are sized for a design storm and their overflow recorded,
and a fixed urban loss leaves the water budget (world/built_ground.py)."""
from dataclasses import replace

import numpy as np
import pytest

from world import built_ground
from world.built_ground import URBAN_LOSS_FRACTION, drain_capacity_m3s
from world.config import CONFIG
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.hydrology_metrics import network_downstream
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


def test_a_river_under_a_town_is_one_channel_through_a_culvert():
    plain, built = valley(), valley(town())
    mask = town().reshape(-1)
    # Not drawn on the streets, and drawn either side as before.
    assert np.array_equal(built.is_river, plain.is_river & ~town())
    (culvert,) = built.built_ground_drains["culverts"]
    assert culvert["cells"] == [6 * W + 8] and culvert["outlet_kind"] == "reach"
    reaches = built.river_reaches
    above, below = reaches[culvert["inlet_reach"]], reaches[culvert["outlet_reach"]]
    assert int(built.channel_downstream.reshape(-1)[above["end"]]) == culvert["cells"][0]
    assert int(built.channel_downstream.reshape(-1)[culvert["cells"][-1]]) == below["start"]
    assert above["culvert_outlet_reach"] == below["id"] and below["culvert_inflow_reaches"] == [above["id"]]
    assert not any(mask[int(cell)] for reach in reaches for cell in reach["path"])
    # The whole river passes, with the town's own drain water added.
    assert culvert["outflow_m3s"] >= culvert["inflow_m3s"] > 0.
    q = built.discharge_mean_m3s.reshape(-1)
    assert q[below["start"]] >= culvert["outflow_m3s"] * 0.999
    # The saved graph carries the link, and the network runs on through it.
    graph = build_hydrology_graph(built)
    saved = {row["id"]: row for row in graph["river_reaches"]}
    assert network_downstream(saved[above["id"]]) == below["id"]
    assert saved[below["id"]]["culvert_inflow_reaches"] == [above["id"]]
    assert graph["built_ground"]["culverts"][0]["outlet_reach"] == below["id"]
    assert below["stream_order"] >= above["stream_order"]


def test_a_river_drawn_one_cell_above_a_town_is_named_by_its_drains():
    # The river begins one cell above the town: a one-cell stretch forms no
    # reach, so no culvert was linked and the town named no river although
    # the whole river ran under it.
    source = int(np.flatnonzero(valley().is_river[6]).max())
    built = valley(town(((6, source - 1),)))
    reaches = built.river_reaches
    assert not any(6 * W + source in set(int(c) for c in reach["path"]) for reach in reaches)
    (culvert,) = built.built_ground_drains["culverts"]
    assert culvert["inlet_reach"] == -1 and culvert["inlet_cell"] == 6 * W + source
    assert culvert["cells"] == [6 * W + source - 1] and culvert["outlet_kind"] == "reach"
    below = reaches[culvert["outlet_reach"]]
    assert int(built.channel_downstream.reshape(-1)[culvert["cells"][-1]]) == below["start"]
    assert "culvert_inflow_reaches" not in below and culvert["outflow_m3s"] > 0.
    numbers = {int(below["course"]): 4}
    (record,) = built_ground.summary_records(built, numbers)
    assert record["rivers"] == ["R4"] and record["culverts"] == 1


@pytest.mark.parametrize("column", [8, 9])
def test_tributaries_meeting_above_a_town_share_one_culvert(column):
    # The side valley joins the trunk at (6, 9): a town there takes both
    # rivers in by its first cell, a town just below takes the junction's.
    # Either way one culvert, not one per tributary.
    built = valley(town(((6, column),)), tributary=10)
    (culvert,) = built.built_ground_drains["culverts"]
    reaches = built.river_reaches
    assert len(culvert["inlet_reaches"]) == 2 and culvert["inlet_reach"] in culvert["inlet_reaches"]
    q = built.discharge_mean_m3s.reshape(-1)
    feeding = [reaches[value] for value in culvert["inlet_reaches"]]
    assert all(reach["culvert"] == culvert["id"] for reach in feeding)
    # Named for the tributary bringing the most water, carrying all of it.
    assert culvert["inlet_reach"] == max(
        culvert["inlet_reaches"], key=lambda value: q[int(reaches[value]["path"][-2])])
    assert culvert["inflow_m3s"] == pytest.approx(
        sum(q[end] for end in {int(reach["end"]) for reach in feeding}))
    assert culvert["outflow_m3s"] >= culvert["inflow_m3s"]
    below = reaches[culvert["outlet_reach"]]
    assert sorted(below["culvert_inflow_reaches"]) == culvert["inlet_reaches"]
    (area,) = built.built_ground_drains["areas"]
    assert area["culverts"] == [culvert["id"]]
    numbers = {int(reaches[value]["course"]): 10 + value for value in culvert["inlet_reaches"]}
    (record,) = built_ground.summary_records(built, numbers)
    main = numbers[int(reaches[culvert["inlet_reach"]]["course"])]
    assert record["culverts"] == 1 and record["rivers"][0] == "R%d" % main
    assert set(record["rivers"]) == {"R%d" % value for value in numbers.values()}


def test_drains_overflow_when_the_river_outgrows_them_and_the_water_stays_in_the_channel(monkeypatch):
    built = valley(town())
    (area,) = built.built_ground_drains["areas"]
    assert area["capacity_m3s"] == pytest.approx(drain_capacity_m3s(area["area_km2"]))
    # Q = C i A: 25 mm/h over the town, less the urban loss.
    assert area["capacity_m3s"] == pytest.approx(
        0.9 * 25e-3 / 3600. * area["area_km2"] * 1e6)
    assert area["wettest_load_m3s"] > area["capacity_m3s"]
    assert area["overflow_m3s"] == pytest.approx(area["wettest_load_m3s"] - area["capacity_m3s"])
    assert area["overflow_seasons"] == ["annual"] and area["culverts"] == [0]
    above = built.river_reaches[built.built_ground_drains["culverts"][0]["inlet_reach"]]
    assert above["id"] in area["inflow_reaches"] and area["mean_load_m3s"] > 0.
    # Bigger drains: no overflow, and not one drop of water moved either way.
    monkeypatch.setattr(built_ground, "DESIGN_STORM_MM_H", 1.0e6)
    roomy = valley(town())
    assert roomy.built_ground_drains["areas"][0]["overflow_m3s"] == 0.
    assert roomy.built_ground_drains["areas"][0]["overflow_seasons"] == []
    for key in ("discharge_seasonal_m3yr", "is_river", "water", "runoff_annual_mm"):
        np.testing.assert_array_equal(getattr(roomy, key), getattr(built, key), err_msg=key)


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
def test_a_town_at_a_lakes_outlet_carries_the_lakes_river_in_a_culvert(coast):
    # Arniceleb stood at a lake's outlet on the coast: the lake's outflow ran
    # straight into the town, no reach lay between them, so no culvert was
    # linked and the town named no river although the lake's whole outflow
    # passed through its drains.
    (node,) = valley(lake=True, coast=coast).lake_nodes
    assert node.outlet_cell == 6 * W + 9 and node.spill_cell == 5 * W + 10
    built = valley(town(((6, 9),)), lake=True, coast=coast)
    (culvert,) = built.built_ground_drains["culverts"]
    assert culvert["inlet_reach"] == -1 and culvert["inlet_lake"] == node.id
    assert culvert["inlet_cell"] == node.spill_cell and culvert["cells"] == [6 * W + 9]
    assert culvert["outlet_kind"] == ("sea" if coast else "reach")
    q = built.discharge_mean_m3s.reshape(-1)
    assert culvert["inflow_m3s"] == pytest.approx(q[node.spill_cell]) and culvert["inflow_m3s"] > 0.
    (area,) = built.built_ground_drains["areas"]
    assert area["culverts"] == [culvert["id"]]
    # The town names the river that runs through the lake.
    from world.river_courses import river_courses
    (place,) = [index for index, course in enumerate(river_courses(built))
                if node.id in (course.get("through_lakes") or ())]
    (record,) = built_ground.summary_records(built, {place: 3})
    assert record["rivers"] == ["R3"] and record["culverts"] == 1
    graph = build_hydrology_graph(built)
    assert graph["built_ground"]["culverts"][0]["inlet_lake"] == node.id


def test_a_lake_whose_river_reaches_the_town_links_by_its_reach_alone():
    # Below the outlet the lake's river is drawn first and its own reach
    # carries the culvert; the lake adds no second one.
    built = valley(town(((6, 4),)), lake=True)
    culverts = built.built_ground_drains["culverts"]
    assert [c.get("inlet_lake") for c in culverts] == [None]
    assert culverts[0]["inlet_reach"] >= 0
