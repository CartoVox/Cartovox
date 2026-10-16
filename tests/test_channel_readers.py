"""The readers that mean "the river" follow the channel the rivers are drawn
on (``channel_receiver``), not the dispersed split field (``flow_receiver_*``):
placer deposits, waterfall candidates and built ground's drain report. Each
is given a routing where the split field and the channel disagree."""
import numpy as np

from world import deposits, geosite_coastal, geosite_ground
from world.built_ground import drain_report

H, W = 24, 48


def _channel_world():
    """Land on the east half, a gold-bearing hill at (4, 30) and two valleys
    below it: the drawn river runs down column 30, the split field's first
    receivers send the hill's water down column 34 instead."""
    rows, cols = np.indices((H, W))
    land = cols >= 24
    elevation = np.where(land, 2000. - 80. * rows, -3000.)
    channel = np.full((H, W), -1, dtype=np.int64)
    split = np.full((H, W), -1, dtype=np.int64)
    river = np.zeros((H, W), dtype=bool)
    for r in range(4, H - 1):
        channel[r, 30] = (r + 1) * W + 30
        river[r, 30] = True
        split[r, 34] = (r + 1) * W + 34
        river[r, 34] = True
    split[4, 30] = 5 * W + 34
    return {
        "land": land, "elevation": elevation, "is_river": river,
        "drainage_km2": np.where(river, 1e5, 1.), "lake": np.zeros((H, W), bool),
        "channel_receiver": channel, "flow_receiver_a": split,
        "discharge_mean_m3s": np.where(river, 50., 0.),
    }


def test_placers_run_down_the_drawn_channel_and_stop_at_a_lake():
    fields = _channel_world()
    source = np.zeros((H, W))
    source[4, 30] = 1.
    placer = deposits.Ground(fields, radius_km=600.).downstream(source)
    assert placer[6:12, 30].min() > 0.
    assert not placer[:, 34].any()
    # A lake on the channel: the gravel settles there and goes no further.
    fields["lake"][9, 30], fields["is_river"][9, 30] = True, False
    placer = deposits.Ground(fields, radius_km=600.).downstream(source)
    assert placer[6:9, 30].min() > 0. and not placer[9:, 30].any()


def test_placers_follow_a_delta_arm_from_its_branch():
    fields = _channel_world()
    fields["is_river"][12:, 31] = True
    fields["drainage_km2"][12:, 31] = 1e4
    for r in range(12, H - 1):
        fields["channel_receiver"][r, 31] = (r + 1) * W + 31
    source = np.zeros((H, W))
    source[4, 30] = 1.
    ground = deposits.Ground(fields, radius_km=300., distributaries=[(11 * W + 30, 12 * W + 31)])
    placer = ground.downstream(source)
    assert placer[12:15, 31].min() > 0.
    assert not deposits.Ground(fields, radius_km=300.).downstream(source)[:, 31].any()


def test_waterfalls_measure_the_drop_along_the_drawn_channel():
    fields = _channel_world()
    flat = np.where(fields["land"], 500., -3000.)
    # The split field's first receiver at (10, 30) drops 400 m; the drawn
    # channel there runs on level ground. One fall, where the channel drops.
    flat[10, 34] = 100.
    flat[16, 30], flat[17, 30] = 500., 100.
    fields["elevation"] = flat
    fields["flow_receiver_a"][10, 30] = 10 * W + 34
    fields["is_river"][10, 34] = True
    g = geosite_ground._Ground(fields, radius_km=30.)
    falls = [row for row in geosite_coastal.landmarks(g, fields, 7) if row["kind"] == "waterfall"]
    assert [(row["row"], row["col"]) for row in falls] == [(16, 30)]
    assert falls[0]["drop_across_cell_m"] == 400.
    # A drop into a cell the river does not draw (a culvert) is not a fall.
    fields["is_river"][17, 30] = False
    assert not [row for row in geosite_coastal.landmarks(g, fields, 7) if row["kind"] == "waterfall"]


def test_drain_report_names_the_river_whose_channel_runs_into_town():
    from tests.test_built_ground_drains import H as VH, W as VW, valley
    # A town beside the trunk (row 6): the channel runs past it.
    town = np.zeros((VH, VW), dtype=bool)
    town[5, 8] = True
    built = valley(town)
    downstream = np.asarray(built.channel_downstream).reshape(-1)
    river = np.asarray(built.is_river).reshape(-1)
    trunk = next(reach for reach in built.river_reaches if 6 * VW + 9 in set(int(c) for c in reach["path"]))
    # The split field sends part of the trunk's water into the town.
    receiver_b = np.asarray(built.flow_receiver_b).reshape(-1).copy()
    fraction_b = np.asarray(built.flow_fraction_b, dtype=float).reshape(-1).copy()
    receiver_b[6 * VW + 9], fraction_b[6 * VW + 9] = 5 * VW + 8, 0.3
    built.flow_receiver_b = receiver_b.reshape(VH, VW)
    built.flow_fraction_b = fraction_b.reshape(VH, VW)
    assert int(downstream[6 * VW + 9]) != 5 * VW + 8
    (area,) = drain_report(built, [], built.river_reaches, river, downstream)["areas"]
    assert trunk["id"] not in area["inflow_reaches"]
    # A delta arm from the trunk into the town does carry its share there.
    built.delta_routing = {"arms": [{"cells": [6 * VW + 9, 5 * VW + 8], "trunk": False}]}
    (area,) = drain_report(built, [], built.river_reaches, river, downstream)["areas"]
    assert area["inflow_reaches"] == [trunk["id"]]
