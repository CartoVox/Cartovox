"""Braided rivers: which reaches braid (a flood season, a gravel bed steep enough for
its flood, and more sediment than one thread carries), what the inspector and the
gazetteer say of them, and how the illustrated sheet and the hex map draw them."""
import json
import os

import numpy as np

from world import hex_map, hydrology as H, map_illustration as ill, render_studio as rs
from world.cell_inspector import channel_form_note
from test_hex_map import world as hex_world  # noqa: F401  (the hex map's test world)
from test_render_studio import COLUMNS, _synthetic_fields


def test_the_braiding_thresholds_follow_their_setting_and_the_flood():
    # 1 kg of sediment per m³ at the default setting, ten times less a third lower.
    assert H.braiding_concentration(0.62) == 1.0
    assert abs(H.braiding_concentration(0.62 - 1 / 3) - 0.1) < 1e-9
    assert H.braiding_concentration(0.44) < H.braiding_concentration(0.62) < H.braiding_concentration(0.9)
    # van den Berg (1995) on fine gravel: a bigger flood braids on a gentler channel.
    assert H.braiding_gradient(100.0) > H.braiding_gradient(1000.0) > H.braiding_gradient(20000.0)
    assert abs(H.braiding_gradient(1000.0) - 0.9 * 0.01 ** 0.42 / (2.1 * 1000.0 ** 0.5)) < 1e-12


def test_a_reach_carries_what_comes_down_to_it_and_no_more():
    # Two headwaters (reaches 0 and 1) join in reach 2; reach 3 leaves a lake, so
    # nothing above the lake reaches it.
    reaches = [{"id": 0, "path": [0, 1], "upstream_reaches": []},
               {"id": 1, "path": [2, 3], "upstream_reaches": []},
               {"id": 2, "path": [4, 5], "upstream_reaches": [0, 1]},
               {"id": 3, "path": [6], "upstream_reaches": []}]
    elevation = np.array([3000, 2000, 1200, 900, 400, 300, 100], dtype=float)
    temperature = np.array([-4, 0, 6, 8, 12, 14, 16], dtype=float)
    ice = np.array([1, 0.5, 0, 0, 0, 0, 0], dtype=float)
    above = H.upstream_catchment(reaches, elevation, temperature, ice)
    assert above[2]["relief_m"] == 3000.0 and above[1]["relief_m"] == 1200.0
    assert abs(above[2]["temperature_c"] - temperature[:6].mean()) < 1e-9
    assert abs(above[2]["ice_share"] - 1.5 / 6) < 1e-9
    assert above[3] == {"relief_m": 100.0, "temperature_c": 16.0, "ice_share": 0.0}


def test_the_inspector_and_gazetteer_sentence():
    melt = channel_form_note("braided", 0.4, {"spring": 900.0, "midsummer": 400.0})
    assert melt == "A braided river: its channels shift between gravel bars each spring melt."
    # A spring flood is a melt even where the snow lies upstream, not here.
    assert channel_form_note("braided", 0.0, {"spring": 900.0, "autumn": 200.0}).endswith("each spring melt.")
    # A monsoon river floods with the rains.
    assert channel_form_note("braided", 0.0, {"midsummer": 900.0, "midwinter": 50.0}).endswith("each flood season.")
    assert channel_form_note("meandering", 0.5, {}) is None


def _channel_world(directory, braided):
    """One channel east along a row; its middle third braided or not."""
    os.makedirs(directory)
    fields = _synthetic_fields()
    row, width = 20, COLUMNS
    fields["is_river"][:] = False
    fields["lake"][:] = False
    fields["elevation"][row] = np.linspace(900.0, 50.0, width).astype(np.float32)
    fields["is_river"][row, : width - 1] = True
    receiver = np.full(fields["elevation"].shape, -1, dtype=np.int32)
    for column in range(width - 1):
        receiver[row, column] = row * width + column + 1
    fields["flow_receiver_a"] = fields["channel_receiver"] = receiver
    fields["drainage_km2"][row, :] = np.linspace(30000.0, 400000.0, width).astype(np.float32)
    morphology = np.where(fields["is_river"], 3, 0).astype(np.int8)
    if braided:
        morphology[row, 30:60] = H.CHANNEL_MORPHOLOGY_IDS["braided"]
    fields["channel_morphology_id"] = morphology
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w", encoding="utf-8") as h:
        json.dump({"seed": 2, "radius_km": 6100.0, "river_threshold_km2": 20000.0}, h)
    return directory


def _rivers(directory, layers):
    source = rs.Source(directory)
    plan = rs.plan(directory, resolution=2048, layers=layers)
    tile = {"x": 0, "y": 0, "width": plan["resolution"]["width"], "height": plan["resolution"]["height"]}
    cache = {}
    return rs.render_tile(source, plan, "rivers", tile, cache=cache), rs.braid_runs(source, plan, cache), plan


def test_an_illustrated_sheet_draws_a_braided_reach_as_threads_over_gravel(tmp_path):
    braided = _channel_world(str(tmp_path / "braided"), True)
    single = _channel_world(str(tmp_path / "single"), False)
    pixels, runs, plan = _rivers(braided, ["rivers", "paint"])
    plain, _runs, _plan = _rivers(single, ["rivers", "paint"])
    assert len(runs) == 1 and len(runs[0]["threads"]) == ill.BRAID_THREADS
    gravel = np.array(ill.look_colours(plan)["gravel_bar"], dtype=int)
    def bare(image):
        return int((np.abs(image[..., :3].astype(int) - gravel).sum(axis=-1) < 6).sum())
    assert bare(pixels) > 50 and bare(plain) == 0
    # Only the braided stretch is drawn differently.
    columns = np.flatnonzero(np.any(pixels != plain, axis=(0, 2)))
    fx, _fy, x0, _y0 = rs.sheet_factors(plan)
    assert columns.min() >= (29 - x0) * fx - 40 and columns.max() <= (61 - x0) * fx + 40
    # A sheet without illustrated artwork draws every river as one channel.
    flat, _, _ = _rivers(braided, ["rivers"])
    flat_single, _, _ = _rivers(single, ["rivers"])
    assert flat.tobytes() == flat_single.tobytes()


def test_the_hex_map_draws_a_braided_reach_between_gravel_bars(hex_world):  # noqa: F811
    region = {"north": 40, "south": -20, "west": -20, "east": 80}
    before, _ = hex_map.render(str(hex_world), 400, region, long_side=2048)
    graph = json.loads((hex_world / "hydrology_graph.json").read_text())
    graph["river_reaches"][1]["morphology"] = "braided"
    (hex_world / "hydrology_graph.json").write_text(json.dumps(graph))
    read = hex_map.Reading(str(hex_world), 400, region)
    assert read.braided_hexes()
    after, _ = hex_map.render(str(hex_world), 400, region, long_side=2048, reading=read)
    bar = np.array(hex_map.colours(hex_map.look_plan(str(hex_world), "drawn", None))["river_bar"], dtype=int)
    def bare(image):
        return int((np.abs(np.asarray(image)[..., :3].astype(int) - bar).sum(axis=-1) < 6).sum())
    assert bare(before) == 0 and bare(after) > 30
