"""The woken volcano (world/eruption.py through world/cataclysm.py): its
size, magma and style, the clock it plays on, the towns' fates and the
scene sheet the Lab animates."""
import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import cataclysm, eruption
from world.manifest import atomic_write_json
from tests.test_cataclysm import H, W, _lat, _lon, build_world


def _towns(path, towns):
    atomic_write_json(str(path / "world_summary.json"), {"towns": towns})
    cataclysm._simulate_cached.cache_clear()
    return str(path)


@pytest.fixture
def world(tmp_path):
    return str(build_world(tmp_path))


def test_vei_runs_from_a_lava_fountain_to_a_supervolcano():
    assert [eruption.vei(v) for v in (0.001, 0.01, 0.1, 1, 10, 100, 1000, 5000)] == [
        2, 3, 4, 5, 6, 7, 8, 8]
    assert cataclysm.vei(1.0) == 5
    low, high = cataclysm.CONTROLS["eruption"]["volume_km3"][:2]
    assert low <= 0.001 and high >= 1000


def test_events_keep_three_figures_and_only_known_styles_and_ids():
    event = cataclysm.clean_event({"kind": "eruption", "lat": 0, "lon": 0, "volume_km3": 0.01234,
                                   "style": "boiling", "magma": "rhyolite",
                                   "volcano": "V12; drop"})
    assert event["volume_km3"] == 0.0123
    assert event["style"] == "auto" and event["magma"] == "rhyolite"
    assert "volcano" not in event
    kept = cataclysm.clean_event({"kind": "eruption", "lat": 0, "lon": 0, "volcano": "V116",
                                  "style": "effusive"})
    assert kept["volcano"] == "V116" and kept["style"] == "effusive"


def test_magma_follows_the_volcano_and_style_follows_magma_and_size():
    assert eruption.magma_for_site({"kind": "shield"}) == "basalt"
    assert eruption.magma_for_site({"kind": "caldera"}) == "rhyolite"
    assert eruption.magma_for_site({"kind": "stratovolcano"}) == "andesite"
    assert eruption.magma_for_site({"kind": "mud_volcano"}) is None
    boundary = np.zeros((H, W), dtype=np.int8)
    boundary[30, 70] = 3                                     # a subduction seam
    assert eruption.magma_from_ground(boundary, _lat(30), _lon(70), 1.0) == "andesite"
    assert eruption.magma_from_ground(boundary, _lat(5), _lon(10), 0.1) == "basalt"
    assert eruption.magma_from_ground(boundary, _lat(5), _lon(10), 100.0) == "rhyolite"
    assert eruption.style_for("basalt", 50.0) == "effusive"
    assert eruption.style_for("andesite", 0.005) == "effusive"
    assert eruption.style_for("andesite", 1.0) == "explosive"
    assert eruption.style_for("rhyolite", 0.01) == "explosive"


def test_small_eruptions_play_in_hours_and_super_eruptions_in_days(world):
    small = cataclysm.reading(world, {"kind": "eruption", "lat": _lat(30), "lon": _lon(70),
                                      "volume_km3": 0.01, "magma": "andesite"})
    assert small["unit"] == "hours"
    assert small["times"][-1] in eruption.ENDS_H
    assert small["facts"]["vei"] == 3 and small["facts"]["style"] == "explosive"
    assert small["scene"]["end_h"] == small["times"][-1]
    assert "winter" not in small or not small.get("winter")
    great = cataclysm.reading(world, {"kind": "eruption", "lat": _lat(30), "lon": _lon(70),
                                      "volume_km3": 1000})
    assert great["unit"] == "days"
    assert great["times"][-1] == pytest.approx(eruption.ENDS_H[-1] / 24.0)
    assert great["facts"]["vei"] == 8
    lava = cataclysm.reading(world, {"kind": "eruption", "lat": _lat(30), "lon": _lon(70),
                                     "volume_km3": 0.1, "magma": "basalt"})
    assert lava["facts"]["style"] == "effusive" and lava["facts"]["lava_km"] > 0
    assert lava["facts"]["pdc_km"] == 0 and small["facts"]["pdc_km"] > 0
    assert lava["facts"]["duration_h"] > small["facts"]["duration_h"]
    # The scene says when an explosive eruption's climax is (where the
    # panel opens), how long its umbrella spreads and how it drifts.
    scene = great["scene"]
    assert 0 < scene["climax_h"] < scene["duration_h"] and 0 < scene["spread_h"] < scene["duration_h"]
    assert len(scene["drift_kmh"]) == 2 and scene["pdc_km"] > 0
    assert lava["scene"]["climax_h"] is None


def test_a_town_at_the_vent_is_buried_and_one_far_upwind_is_safe(tmp_path):
    path = build_world(tmp_path)
    world = _towns(path, [
        {"name": "Ventside", "lat": _lat(30), "lon": _lon(70)},
        {"name": "Windward", "lat": _lat(30), "lon": _lon(68)},
    ])
    reading = cataclysm.reading(world, {"kind": "eruption", "lat": _lat(30), "lon": _lon(70),
                                        "volume_km3": 10, "magma": "rhyolite"})
    fates = {row["name"]: row for row in reading["places"]}
    assert fates["Ventside"]["fate"] == "buried"
    assert fates["Ventside"]["buried_by"] == "ignimbrite"
    assert fates["Ventside"]["distance_km"] < 1.0
    assert fates["Windward"]["fate"] == "safe"
    order = [eruption.FATE_ORDER[row["fate"]] for row in reading["places"]]
    assert order == sorted(order)


def test_ash_drifts_with_the_wind_and_is_never_more_than_was_erupted(tmp_path):
    path = build_world(tmp_path)
    world = cataclysm.world_for(str(path))
    event = cataclysm.clean_event({"kind": "eruption", "lat": _lat(30), "lon": _lon(70),
                                   "volume_km3": 1, "magma": "andesite"})
    played = eruption.run(world, event, 7, None)
    local = played["local"]
    final = played["local_final_m"]
    n = local.n
    assert final[:, n // 2 + 4:].sum() > final[:, :n // 2 - 4].sum()     # east wind
    fallen_km3 = float((played["solve_final_m"] * world.grid.area_km2).sum() / 1000.0)
    assert fallen_km3 <= 1.0 + 1e-6
    air = played["local_air"]
    assert air.shape[0] == cataclysm.FRAMES and air[0].sum() == 0.0


def test_ash_the_author_sends_goes_that_way_and_no_more_of_it_falls(tmp_path):
    path = build_world(tmp_path)
    world = cataclysm.world_for(str(path))
    asked = {"kind": "eruption", "lat": _lat(30), "lon": _lon(70), "volume_km3": 1, "magma": "andesite"}
    # The world's wind blows east; the author sends the ash west, then north.
    west = eruption.run(world, cataclysm.clean_event({**asked, "ash_toward": 270}), 7, None)
    final, n = west["local_final_m"], west["local"].n
    assert final[:, :n // 2 - 4].sum() > 3 * final[:, n // 2 + 4:].sum()
    assert west["drift_kmh"][0] < 0 and abs(west["drift_kmh"][1]) < 1e-6
    assert float((west["solve_final_m"] * world.grid.area_km2).sum() / 1000.0) <= 1.0 + 1e-6
    north = eruption.run(world, cataclysm.clean_event({**asked, "ash_toward": "0"}), 7, None)
    assert north["drift_kmh"][1] > 0
    assert north["drift_kmh"][1] == pytest.approx(-west["drift_kmh"][0])


def test_the_way_ash_is_sent_is_part_of_the_event_only_when_asked():
    asked = {"kind": "eruption", "lat": 0, "lon": 0}
    plain = cataclysm.clean_event(asked)
    assert "ash_toward" not in plain and plain == cataclysm.clean_event({**asked, "ash_toward": ""})
    assert cataclysm.clean_event({**asked, "ash_toward": "-90"})["ash_toward"] == 270.0
    assert "ash_toward" not in cataclysm.clean_event({"kind": "impact", "lat": 0, "lon": 0, "ash_toward": 90})
    with pytest.raises(ValueError):
        cataclysm.clean_event({**asked, "ash_toward": "up"})
    from studio_routes.world_reference_reads import _cataclysm_event
    assert _cataclysm_event({"kind": ["eruption"], "ash_toward": ["45"]})["ash_toward"] == "45"


def test_the_scene_sheet_is_a_png_of_frames_and_a_still(world):
    from studio_routes.world_reference_reads import get_cataclysm_scene
    before = {path.name: path.read_bytes() for path in Path(world).iterdir()}
    query = {"kind": ["eruption"], "lat": [str(_lat(30))], "lon": [str(_lon(70))],
             "volume_km3": ["10"], "magma": ["rhyolite"]}
    response = get_cataclysm_scene("w", world, query, {})
    assert response.status == 200 and response.content_type == "image/png"
    sheet = np.asarray(Image.open(io.BytesIO(response.body)))
    n = eruption.LOCAL_CELLS
    near = eruption.NEAR_CELLS
    tiles = cataclysm.SCENE_TILES
    assert sheet.shape == (tiles * n + near, max(tiles * n, 3 * near), 4)
    last = cataclysm.FRAMES - 1
    deposit = sheet[(last // tiles) * n:(last // tiles + 1) * n, (last % tiles) * n:(last % tiles + 1) * n, 1]
    assert deposit.max() > 0
    # Under the frames, the near square's strip: arrival hours, cover and
    # channel, red lava, green pyroclastic flows, blue lahars.
    strip = sheet[tiles * n:]
    arrival, cover = strip[:, :near], strip[:, near:2 * near]
    assert arrival[near // 2, near // 2, 1] > 0     # a pyroclastic flow buried the vent
    assert cover[near // 2, near // 2, 1] > 127
    assert arrival[..., 0].max() == 0 and cover[..., 0].max() == 0   # no lava from rhyolite
    covered = cover[..., 1] > 127
    assert (arrival[..., 1][covered] > 0).all()     # every covered cell has its hour
    refused = get_cataclysm_scene("w", world, {"kind": ["flood"]}, {})
    assert refused.status == 400
    assert {path.name: path.read_bytes() for path in Path(world).iterdir()} == before


def _slope(rows=128, fall_m_per_cell=20.0):
    """Ground falling to the east, with a valley cut down its middle."""
    cols = np.arange(rows)[None, :]
    ground = 2000.0 - fall_m_per_cell * cols + np.zeros((rows, 1))
    ground[60:68, 64:] -= 60.0
    return ground


def _reach_km(cells, centre, cell_km):
    rows, cols = np.nonzero(cells)
    return float(np.hypot(rows - centre[0], cols - centre[1]).max()) * cell_km


def test_lava_runs_downhill_as_a_tongue_about_as_far_as_its_reach():
    from world import eruption_flows as flows
    ground = _slope()
    lava = flows.lava(ground, 0.5, 20.0, 0.5, "basalt", 48.0, seed=3)
    covered = lava["covered"]
    rows, cols = np.nonzero(covered)
    assert covered[64, 64] and cols.min() >= 60          # it ran down, east
    assert 0.6 * 20.0 <= lava["km"] <= 20.0 + 1.0
    # A tongue, not a splash: far longer than it is wide.
    assert (cols.max() - cols.min()) > 3 * (rows.max() - rows.min()) * 0.5
    # Its hours rise away from the vent, and its channel runs hottest
    # down the middle.
    assert lava["hours"][64, 66] < lava["hours"][64, cols.max() - 2]
    assert lava["channel"].max() > 0.5
    assert eruption.lava_length_km(1.0, 0.04) > eruption.lava_length_km(0.01, 0.04)
    assert eruption.lava_length_km(0.1, 0.1) > eruption.lava_length_km(0.1, 0.01)
    assert eruption.lava_length_km(0.1, 0.04, "basalt") > eruption.lava_length_km(0.1, 0.04, "rhyolite")


def test_lava_reaching_the_sea_builds_a_delta():
    from world import eruption_flows as flows
    ground = _slope()
    ground[:, 90:] = -40.0                               # the sea to the east
    lava = flows.lava(ground, 0.5, 30.0, 0.5, "basalt", 48.0, seed=5)
    assert lava["sea"]                                   # where it met the sea
    assert lava["covered"][:, 90:].any()                 # and ran on into it


def test_a_pyroclastic_flow_stays_under_its_energy_line_and_a_wall_holds_it():
    from world import eruption_flows as flows
    flat = np.zeros((129, 129)) + 100.0
    flat[60:69, 60:69] += 400.0                          # the volcano
    run = flows.pyroclastic(flat, 1.0, 1000.0, 0.1, 1.0, 1.0, 6.0, 0.5, 4, 100.0, seed=2)
    reach = _reach_km(run["covered"], (64, 64), 1.0)
    # The line falls 1000 m (plus the cone's 400) at 0.1: under 14 km.
    assert 4.0 < reach <= 15.0 + 2.0
    walled = flat.copy()
    walled[:, 75] = 5000.0
    held = flows.pyroclastic(walled, 1.0, 1000.0, 0.1, 1.0, 1.0, 6.0, 0.5, 4, 100.0, seed=2)
    assert not held["covered"][:, 77:].any() and held["covered"][:, :60].any()


def test_lahars_run_down_the_channels_and_widen_with_their_volume():
    from world import eruption_flows as flows
    ground = _slope()
    loose = np.zeros(ground.shape, dtype=bool)
    loose[:, 40:70] = True
    small = flows.lahars(ground, 0.5, loose, 15.0, 0.1, 10.0, 20.0, seed=4)
    large = flows.lahars(ground, 0.5, loose, 15.0, 10.0, 10.0, 20.0, seed=4)
    assert small["covered"].any()
    cols = np.nonzero(small["covered"])[1]
    assert cols.max() > 70                               # carried on downhill
    assert small["km"] <= 15.0 + 1.0
    assert large["covered"].sum() > small["covered"].sum()
    assert np.isfinite(small["hours"][small["covered"]]).all()
    assert small["hours"][small["covered"]].min() >= 10.0


def test_a_great_eruption_leaves_nudges_that_hold_its_volume(tmp_path):
    world = str(build_world(tmp_path))
    flood = cataclysm.reading(world, {"kind": "eruption", "lat": _lat(30), "lon": _lon(75),
                                      "volume_km3": 50, "magma": "basalt"})
    edits = flood["world_edits"]
    assert edits and all(edit["mode"] == "delta" and edit["delta_m"] >= 1.0 for edit in edits)
    assert all(edit["radius_km"] >= 10.0 for edit in edits)
    small = cataclysm.reading(world, {"kind": "eruption", "lat": _lat(30), "lon": _lon(75),
                                      "volume_km3": 0.01, "magma": "basalt"})
    assert small["world_edits"] == []


def test_a_great_eruptions_flows_run_far_and_its_umbrella_spreads_then_stops():
    # Ignimbrite runs further the more is erupted, past the old 120 km
    # bound for the greatest (Taupo ~80 km, the Campanian ~100 km).
    reaches = [eruption.pdc_flat_km(v) for v in (0.1, 1.0, 10.0, 300.0, 3000.0)]
    assert reaches == sorted(reaches)
    assert 10.0 < reaches[1] < 15.0 and 70.0 < reaches[3] < 110.0 and reaches[4] > 120.0
    numbers = eruption.plan(300.0, "explosive")
    early, quarter, done = eruption.umbrella_at(numbers, [0.0, 0.25 * numbers["spread_h"], 2 * numbers["spread_h"]])
    assert early < 0.05 * numbers["umbrella_km"]
    assert quarter == pytest.approx(numbers["umbrella_km"] * 0.25 ** (2 / 3))
    assert done == pytest.approx(numbers["umbrella_km"])
    assert numbers["spread_h"] < numbers["duration_h"]


def test_a_great_eruptions_film_takes_in_its_umbrella_and_lingers_on_its_climax():
    from world import eruption_film
    scene = {"local": {"half_km": 2200.0}, "near": {"half_km": 160.0}, "style": "explosive",
             "vei": 7, "umbrella_km": 775.0}
    assert eruption_film.view_half_km(scene) == pytest.approx(1.3 * 775.0)
    small = dict(scene, vei=4, umbrella_km=60.0, near={"half_km": 20.0})
    assert eruption_film.view_half_km(small) == pytest.approx(54.0)
    hours = [eruption_film.scene_hours(k / 10, 240.0, True, 4.0) for k in range(11)]
    assert hours[0] == 0 and hours[-1] == pytest.approx(240.0) and hours == sorted(hours)
    assert hours[2] < 12.0                          # a fifth of the film within the first half-day
    assert eruption_film.scene_hours(0.5, 240.0, False, 4.0) == pytest.approx(120.0)


def test_a_great_eruptions_film_opens_close_on_its_climax_and_comes_back_to_its_deposits():
    from world import eruption_film
    scene = {"local": {"half_km": 2200.0}, "near": {"half_km": 160.0}, "style": "explosive", "vei": 7,
             "umbrella_km": 775.0, "pdc_km": 80.0, "climax_h": 1.6, "spread_h": 30.0,
             "duration_h": 37.0, "end_h": 240.0, "drift_kmh": (0.0, 0.0)}
    opening = eruption_film.camera_half_km(scene, 1.6)
    spread = eruption_film.camera_half_km(scene, 40.0)
    after = eruption_film.camera_half_km(scene, 240.0)
    # Close enough at the climax for the ring of flows (1.6 of their reach),
    # out with the spreading umbrella, then back on the sheet and the thick ash.
    assert opening == pytest.approx(128.0) and spread == pytest.approx(1.15 * 775.0)
    assert after == pytest.approx(0.45 * 775.0)
    lava = dict(scene, style="effusive")
    assert eruption_film.camera_half_km(lava, 1.6) == eruption_film.camera_half_km(lava, 240.0)


def test_the_film_names_the_volcano_however_the_panel_sends_it():
    by_id = cataclysm.clean_event({"kind": "eruption", "lat": 1, "lon": 2, "volcano": "V1"})
    as_site = cataclysm.clean_event({"kind": "eruption", "lat": 1, "lon": 2,
                                     "volcano": {"id": "V1", "name": "The Ryukumo Caldera"}})
    assert by_id["volcano"] == as_site["volcano"] == "V1"
