"""Disc worlds (docs/design/disc-worlds.md): the disc's settings and its
hidden globe, the land on the disc and the sea along its rim, the Edge drawn
past the rim, where a place is on a disc, the hub's climate read smoothed
round the globe's pole, and the words that ask for a disc."""

from __future__ import annotations

import dataclasses
import math
import os

import numpy as np
import pytest

from world import disc_shape as ds
from world import disc_worlds as dw
from world import region_maps as rm
from world.config import CONFIG


# ---------------------------------------------------------------------------
# The disc's settings and its globe
# ---------------------------------------------------------------------------

def test_a_disc_has_defaults_and_its_globe_lays_its_cap_flat_at_its_size():
    disc = dw.clean_disc({})
    assert (disc["diameter_km"], disc["sun"], disc["span"], disc["edge"]) == (3000.0, "rim", "wide", "falls")
    # The cap of arc rim_deg lies flat as a disc of the asked radius.
    radius = disc["globe_radius_km"]
    assert 2 * radius * math.sin(math.radians(disc["rim_deg"]) / 2) == pytest.approx(1500.0)
    for size in ("2000km", "3000km", "5000km", "7500km"):
        for span in dw.SPANS:
            chosen = dw.clean_disc({"disc": {"size": size, "span": span}})
            # Every preset is a globe the planet engine builds and a frame
            # the region maps take.
            assert dw.GLOBE_RADIUS_KM[0] <= chosen["globe_radius_km"] <= dw.GLOBE_RADIUS_KM[1]
            shape = rm.region_shape(rm.clean_extent(dw.extent(chosen)), chosen["globe_radius_km"])
            assert (shape.lat0, shape.lon0) == (90.0, 0.0)
            assert shape.side_km <= rm.MAX_SIDE_KM


def test_a_disc_too_small_for_its_span_or_a_setting_it_cannot_take_is_refused():
    with pytest.raises(dw.DiscWorldError, match="narrower span"):
        dw.clean_disc({"diameter_km": 1000, "span": "wide"})
    assert dw.clean_disc({"diameter_km": 1000, "span": "narrow"})["rim_km"] == 500.0
    with pytest.raises(dw.DiscWorldError):
        dw.clean_disc({"sun": "moon"})
    with pytest.raises(dw.DiscWorldError, match="at most"):
        dw.clean_disc({"diameter_km": 9000, "span": "narrow"})


def test_the_globe_is_shaped_for_the_disc_and_a_sun_over_the_hub_stands_over_its_pole():
    rim = dw.host_overrides(dw.clean_disc({"sun": "rim"}))
    assert rim["world_shape"] == "disc" and rim["disc_rim_deg"] == 70.0
    assert "illumination_mode" not in rim
    hub = dw.host_overrides(dw.clean_disc({"sun": "hub", "span": "middle"}))
    assert hub["illumination_mode"] == "fixed" and hub["substellar_lat_deg"] == 90.0
    assert hub["disc_rim_deg"] == 50.0
    # Large discs are searched on a Quick globe.
    assert dw.host_tier(dw.clean_disc({"size": "5000km"})) == "quick"
    assert dw.host_tier(dw.clean_disc({"size": "2000km"})) == "sketch"


def test_a_land_share_reaches_the_globe_only_when_the_author_sets_one():
    # Unset, the disc and its globe are as they always were.
    for faces in ("one", "two"):
        plain = dw.clean_disc({"disc": {"faces": faces}})
        assert "target_land_fraction" not in plain
        assert "target_land_fraction" not in dw.host_overrides(plain)
        assert dw.clean_disc({"disc": {"faces": faces, "target_land_fraction": ""}}) == plain
        set_ = dw.clean_disc({"disc": {"faces": faces, "target_land_fraction": "0.55"}})
        assert set_["target_land_fraction"] == 0.55
        assert dw.host_overrides(set_)["target_land_fraction"] == 0.55
    for wrong in (0.01, 0.95, "lots", True, float("nan")):
        with pytest.raises(dw.DiscWorldError, match="land share"):
            dw.clean_disc({"disc": {"target_land_fraction": wrong}})


def test_the_disc_plan_says_each_level_and_its_globe_before_there_is_a_world():
    room = {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1000 * 1024 ** 3,
            "memory_available_bytes": 32 * 1024 ** 3, "cpus": 8}
    planned = dw.plan(dw.clean_disc({"size": "2000km"}), room)
    assert planned["host"]["tier"] == "sketch"
    standard = planned["levels"]["standard"]
    # The frame reaches a little past the rim: about 2,120 km across.
    assert 2000 < standard["width"] * standard["cell_m"] / 1000 < 2200
    assert planned["label"] == "A disc 2,000 km across"
    # The sheet says what the disc's climate will be for every sun and span.
    assert planned["climate_says"].startswith("From polar ice at the hub")
    assert set(dw.CLIMATE_SAYS) == {(sun, span) for sun in dw.SUNS for span in dw.SPANS}


def test_disc_detail_uses_a_measured_host_and_budgets_the_actual_tile_steps(monkeypatch):
    from world import transport_kernel

    room = {"cpus": 18, "memory_available_bytes": 40 * 1024 ** 3,
            "memory_total_bytes": 48 * 1024 ** 3}
    disc = dw.clean_disc({"size": "3000km"})
    monkeypatch.setattr(transport_kernel, "available", lambda: True)
    native = dw.plan(disc, room)
    levels = [native["levels"][key] for key in rm.LEVEL_ORDER]
    standard, high, ultra = [level["estimate"] for level in levels]
    assert native["host"]["seconds"] == 15.02
    assert [level["total_seconds"] for level in levels] == [101.4, 186.5, 1035.3]
    # A finer level is never said to need less memory than a coarser one
    # (its High was 9.6 GB beside Standard's 10.4: region_maps.level_estimates).
    assert standard["peak_bytes"] <= high["peak_bytes"] <= ultra["peak_bytes"]
    assert ultra["steps"][-1]["kind"] == "procedural"
    assert 1 < ultra["disk_bytes"] / high["disk_bytes"] < 2

    monkeypatch.setattr(transport_kernel, "available", lambda: False)
    fallback = dw.plan(disc, room)
    assert fallback["host"]["seconds"] == 17.10
    for key in rm.LEVEL_ORDER:
        assert fallback["levels"][key]["estimate"] == native["levels"][key]["estimate"]


def test_a_disc_estimate_counts_its_tiled_step_its_finish_and_its_peoples():
    """A 2,000 km disc at Ultra said about 3 minutes on the reference Mac and
    took far longer (about 23 on a tester's Windows machine): its 852-tile
    procedural step was counted, but at tile costs measured a month and many
    features before. Built at High on 2026-11-25 (16 workers, then 17): the
    globe 20 s, the tiles 158 s, the peoples 10.6 s, 194 s in all
    (docs/scientific-evidence/region-estimate-2026-11-25)."""
    from world import transport_kernel
    from world.region_worlds import PEOPLES_SECONDS
    room = {"cpus": 18, "memory_available_bytes": 40 * 1024 ** 3,
            "memory_total_bytes": 48 * 1024 ** 3}
    original = transport_kernel.available
    transport_kernel.available = lambda: True
    try:
        planned = dw.plan(dw.clean_disc({"size": "2000km"}), room)
    finally:
        transport_kernel.available = original
    high, ultra = planned["levels"]["high"], planned["levels"]["ultra"]
    assert abs(high["total_seconds"] - 194.0) / 194.0 < 0.2
    # Every tile of the second step is in the time: the step's share grows
    # with its tile count, and the finish and the peoples are counted.
    tiled = ultra["estimate"]["steps"][-1]
    assert tiled["kind"] == "procedural" and tiled["tiles"] == 852
    assert tiled["seconds"] > 10 * high["estimate"]["steps"][-1]["seconds"]
    assert ultra["estimate"]["finish_seconds"] > 0
    assert ultra["total_seconds"] == round(planned["host"]["seconds"] + PEOPLES_SECONDS
                                           + ultra["estimate"]["seconds"], 1)
    assert 10 * 60 < ultra["total_seconds"] < 25 * 60


def test_the_smallest_disc_s_memory_is_what_its_build_held():
    """The smallest disc read 13.1 GB at Standard: every worker at a Quick
    world's full-tile peak at once. Built on the reference Mac on 14 workers
    its whole build held 9.1 GB at its busiest (docs/scientific-evidence/
    disc-memory-2026-11-12); the estimate is within a fifth of that, and a
    region on a Quick world reads as it did."""
    room = {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1024 ** 4,
            "memory_available_bytes": 120 * 1024 ** 3, "memory_total_bytes": 128 * 1024 ** 3,
            "cpus": 15}
    standard = dw.plan(dw.clean_disc({"size": "2000km"}), room)["levels"]["standard"]
    assert standard["estimate"]["workers"] == 14
    measured = 9.1
    peak = standard["estimate"]["peak_bytes"] / 1024 ** 3
    assert abs(peak - measured) <= 0.2 * measured, peak
    shape = rm.region_shape(rm.clean_extent({"kind": "centre", "lat": 30, "lon": 10,
                                             "width": 300, "height": 300}), 6371.0)
    sf = rm.frame_steps(shape, rm.level_chain(math.pi * 6371.0 / 360, shape.side_km,
                                              "standard"))[0]
    assert rm.world_cells(sf) == rm.QUICK_WORLD_CELLS


# ---------------------------------------------------------------------------
# Where a place is, and the Edge
# ---------------------------------------------------------------------------

def test_a_place_is_read_as_its_distance_from_the_hub_and_its_bearing():
    assert dw.hub_reading(0, 100) == {"distance_km": 100.0, "bearing_deg": 0.0}
    assert dw.hub_reading(100, 0)["bearing_deg"] == 90.0
    assert dw.hub_reading(0, -50)["bearing_deg"] == 180.0
    assert dw.hub_reading(-30, 40) == {"distance_km": 50.0, "bearing_deg": pytest.approx(323.1, abs=0.1)}


def test_a_place_in_its_globe_s_degrees_reads_as_it_lies_on_the_disc_s_plane():
    disc = dw.clean_disc({"size": "3000km", "span": "wide"})
    radius = disc["globe_radius_km"]
    # The rim is its arc from the pole; a meridian is a spoke.
    at_rim = dw.hub_of(disc, 90.0 - disc["rim_deg"], 0.0)
    assert at_rim["distance_km"] == pytest.approx(disc["rim_km"], abs=0.2)
    for lon in (-120.0, -60.5, 0.0, 45.0, 170.0):
        reading = dw.hub_of(disc, 40.0, lon)
        assert reading["distance_km"] == pytest.approx(2.0 * radius * math.sin(math.radians(25.0)),
                                                       abs=0.2)
        assert reading["bearing_deg"] == pytest.approx((180.0 - lon) % 360.0, abs=0.1)
    # The same point read off the region's frame says the same.
    shape = rm.region_shape(rm.clean_extent(dw.extent(disc)), radius)
    from world.frames import LAEAFrame
    x, y = LAEAFrame(shape.lat0, shape.lon0, 1.0, 1, 1, radius).forward_km(40.0, -60.5)
    assert dw.hub_reading(float(x), float(y)) == dw.hub_of(disc, 40.0, -60.5)


@pytest.mark.parametrize("edge", dw.EDGES)
def test_past_the_rim_is_the_edge_and_the_disc_inside_is_untouched(edge):
    disc = {"rim_km": 1000.0, "edge": edge}
    t = np.linspace(-1300.0, 1300.0, 261)
    x, y = np.meshgrid(t, -t)
    rgb = np.full(x.shape + (3,), 100.0)
    out = dw.edge_paint(rgb, x, y, disc, km_per_px=10.0)
    r = np.hypot(x, y)
    band = max(1000.0 * dw.EDGE_BAND_SHARE, dw.EDGE_BAND_MIN_PX * 10.0)
    assert np.array_equal(out[r < 1000.0 - band], rgb[r < 1000.0 - band])
    assert np.allclose(out[r > 1000.0 + 2.5 * band], dw.VOID_RGB)
    # The band itself is drawn: foam falling, or a wall of ice.
    rim = (r > 1000.0) & (r < 1000.0 + 0.4 * band)
    assert rim.any() and (out[rim].mean(axis=0) > 150).all()
    assert dw.outside(x, y, disc).sum() == (r > 1000.0).sum()


# ---------------------------------------------------------------------------
# The ground on the globe: land on the disc, sea along the rim
# ---------------------------------------------------------------------------

def test_a_nucleus_is_squeezed_onto_the_disc_area_for_area():
    cfg = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=60.0)
    rng = np.random.default_rng(3)
    v = rng.normal(size=(4000, 3))
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    squeezed = ds.squeeze(v, cfg)
    assert np.allclose(np.linalg.norm(squeezed, axis=1), 1.0)
    inner = math.cos(math.radians(60.0 * ds.NUCLEUS_SHARE))
    assert squeezed[:, 2].min() >= inner - 1e-9
    # Spread evenly over the cap: half the points in each half of its area.
    middle = (1.0 + inner) / 2.0
    assert 0.45 < (squeezed[:, 2] > middle).mean() < 0.55
    assert not ds.is_disc(CONFIG)


def test_the_rim_sea_is_always_sea_and_ground_well_inside_is_as_it_was():
    cfg = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=50.0)
    lat = np.deg2rad(90.0 - np.linspace(0.0, 80.0, 81))[:, None] * np.ones((1, 4))
    elev = np.full(lat.shape, 900.0)
    held = ds.hold_rim_sea(elev, 0.0, lat, cfg)
    colat = 90.0 - np.rad2deg(lat)
    assert np.all(held[colat >= 50.0 * ds.RIM_SEA_SHARE] <= -ds.RIM_SEA_DEPTH_M)
    assert np.array_equal(held[colat <= 50.0 * ds.RIM_SLOPE_FROM], elev[colat <= 50.0 * ds.RIM_SLOPE_FROM])
    # The ground sinks smoothly between, so a coast there is the relief's.
    ramp = held[(colat > 50.0 * ds.RIM_SLOPE_FROM) & (colat < 50.0 * ds.RIM_SEA_SHARE)]
    assert np.all(np.diff(ramp.reshape(-1, 4)[:, 0]) <= 0)


def test_a_disc_globe_puts_its_land_on_the_disc_at_the_disc_s_own_land_fraction():
    from world.sphere import Grid
    from world.tectonics import Tectonics
    cfg = dataclasses.replace(CONFIG, seed=811, width=180, height=90, radius_km=1300.0,
                              world_shape="disc", disc_rim_deg=60.0, target_land_fraction=0.35)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    tectonics.run()
    land = np.asarray(tectonics.land, dtype=bool)
    colat = 90.0 - grid.lat2d_deg
    area = grid.cell_area_km2 * np.ones(land.shape)
    on_disc = colat <= 60.0
    # Never land past the rim sea, and about the asked share of the disc.
    assert not land[colat >= 60.0 * ds.RIM_SEA_SHARE].any()
    share = float(area[land & on_disc].sum() / area[on_disc].sum())
    assert 0.25 < share < 0.45, share


# ---------------------------------------------------------------------------
# The hub's climate, read round the globe's pole
# ---------------------------------------------------------------------------

def test_the_hub_s_climate_is_smoothed_round_the_pole_and_a_globe_s_is_not():
    rng = np.random.default_rng(5)
    rain = rng.uniform(100.0, 3000.0, size=(90, 180)).astype(np.float32)
    fields = {"land": np.ones((90, 180), dtype=bool), "precip_annual": rain.copy(),
              "elevation": rain.copy(), "wind_u": rain.copy()}
    globe = dict(fields)
    ds.smooth_round_pole(globe, CONFIG)
    assert np.array_equal(globe["precip_annual"], rain)
    ds.smooth_round_pole(fields, dataclasses.replace(CONFIG, world_shape="disc"))
    smoothed = fields["precip_annual"]
    # The ring at the pole is one value; rings far from it keep their own.
    assert smoothed[0].std() < 1.0 and rain[0].std() > 500.0
    assert smoothed[0].mean() == pytest.approx(rain[0].mean(), rel=1e-4)
    assert np.allclose(smoothed[40], rain[40], atol=600.0)
    # Heights and winds are never smoothed.
    assert np.array_equal(fields["elevation"], rain) and np.array_equal(fields["wind_u"], rain)


def test_near_the_hub_the_rain_runs_in_rings_and_the_heat_keeps_its_own_variation():
    # A warm, wet sector a third of the way round every ring (land against sea).
    sector = np.zeros((90, 180), dtype=np.float32)
    sector[:, 20:80] = 1.0
    fields = {"land": np.ones((90, 180), dtype=bool), "temp_annual": 20.0 + 5.0 * sector,
              "precip_annual": 1500.0 + 500.0 * sector}
    ds.smooth_round_pole(fields, dataclasses.replace(CONFIG, world_shape="disc"))
    # Five degrees of arc from the pole the rain is near one value round its
    # ring; the heat keeps its sector, so no threshold is drawn as a circle.
    rain = fields["precip_annual"][2].std() / (500.0 * sector[2]).std()
    heat = fields["temp_annual"][2].std() / (5.0 * sector[2]).std()
    assert rain < 0.1 and heat > 0.35


def test_under_a_sun_over_the_hub_the_tree_line_falls_from_the_hub():
    lat = np.array([89.0, 60.0, 20.0, -30.0])
    assert np.array_equal(ds.treeline_lat_deg(lat, CONFIG), np.abs(lat))
    rim_sun = dataclasses.replace(CONFIG, world_shape="disc")
    assert np.array_equal(ds.treeline_lat_deg(lat, rim_sun), np.abs(lat))
    hub_sun = dataclasses.replace(CONFIG, world_shape="disc", illumination_mode="fixed",
                                  substellar_lat_deg=90.0)
    assert np.allclose(ds.treeline_lat_deg(lat, hub_sun), [1.0, 30.0, 70.0, 120.0])


def test_the_ground_round_the_hub_is_smoothed_within_land_and_within_sea():
    from world.continent_terrain import SEA_FLOOR_EASE_FIELD
    rng = np.random.default_rng(7)
    land = np.zeros((90, 180), dtype=bool)
    land[3:8, 20:90] = True
    floor = rng.uniform(-3000.0, -500.0, size=land.shape)
    hills = rng.uniform(50.0, 2500.0, size=land.shape)
    elevation = np.where(land, hills, floor).astype(np.float32)
    fields = {"land": land, "elevation": elevation.copy(),
              SEA_FLOOR_EASE_FIELD: np.zeros(land.shape, dtype=np.float32)}
    globe = {name: value.copy() for name, value in fields.items()}
    ds.smooth_ground_round_pole(globe, CONFIG)
    assert np.array_equal(globe["elevation"], elevation)
    ds.smooth_ground_round_pole(fields, dataclasses.replace(CONFIG, world_shape="disc"))
    z = fields["elevation"]
    # The ring at the pole is one sea floor; no coast moves.
    assert z[0].std() < 20.0 and elevation[0].std() > 500.0
    assert np.all(z[land] > 0.0) and np.all(z[~land] < 0.0)
    assert z[5, 20:90].std() < 0.5 * elevation[5, 20:90].std()
    # Rings far from the pole keep their own heights.
    assert np.array_equal(z[60], elevation[60])


def test_the_hub_s_spokes_of_land_and_sea_become_shores():
    land = np.zeros((90, 180), dtype=bool)
    land[2:6, 40:120] = True                # a fan of land round the hub
    land[2:6, 80] = False                   # one column of sea through it
    land[2:6, 150] = True                   # one column of land out in the sea
    land[60, 10] = True                     # an islet far from the hub
    lake = np.zeros(land.shape, dtype=bool)
    lake[4, 160] = True                     # a lake in the sea's spoke stays
    land |= lake
    elevation = np.where(land, 300.0, -800.0).astype(np.float32)
    fields = {"land": land.copy(), "lake": lake, "elevation": elevation.copy()}
    ds.smooth_ground_round_pole(fields, dataclasses.replace(CONFIG, world_shape="disc"))
    after = fields["land"]
    # The spokes are gone: the fan's sea column is land, the lone land
    # column is sea, and each side of the waterline holds its own heights.
    assert after[2:6, 80].all() and not after[2:6, 150].any()
    assert after[4, 160] and after[60, 10]
    z = fields["elevation"]
    assert np.all(z[after & ~lake] > 0.0) and np.all(z[~after] < 0.0)


def test_the_hub_holds_its_ground_s_means_over_groups_as_wide_as_they_are_tall():
    groups = ds.hub_groups(90, 180)
    widths = [180 / len(np.unique(groups[row])) for row in (1, 10, 20, 44)]
    # Slivers near the pole are joined along the ring; square cells stand alone.
    assert widths[0] > 15 and widths[1] == 3.0 and widths[2] == 2.0 and widths[3] == 1.0
    # A group is named by its first cell, the same in any crop.
    assert groups[10, 0] == 10 * 180 and groups[10, 1] == 10 * 180


def test_small_lakes_and_salt_pans_near_the_hub_are_held_round():
    radius = 1300.0
    shape = (90, 180)
    land = np.ones(shape, dtype=bool)
    lake = np.zeros(shape, dtype=bool)
    lake_id = np.full(shape, -1)
    lake[4, 30] = True                      # a sliver one cell wide, near the hub
    lake_id[4, 30] = 7
    lake[30:60, 0:60] = True                # a lake far too large to be a circle
    lake_id[30:60, 0:60] = 8
    salt = np.zeros(shape, dtype=bool)
    salt[6, 100:102] = True
    fields = {"land": land, "lake": lake, "lake_id": lake_id, "salt_pan": salt}
    globe = dict(fields)
    ds.round_hub_water(globe, CONFIG, radius)
    assert set(globe) == set(fields)
    ds.round_hub_water(fields, dataclasses.replace(CONFIG, world_shape="disc"), radius)
    lakes = ds.round_bodies(fields, "lake")
    assert [body[0] for body in lakes] == [7]
    _id, cx, cy, r = lakes[0]
    # Centred on its cell on the plane, a circle of its own area.
    x, y = ds.plane_xy(90.0 - 4.5 * 2.0, -180.0 + 30.5 * 2.0, radius)
    assert math.hypot(cx - x, cy - y) < 1.0
    row_km = math.pi * radius / 90
    cell_km2 = row_km * row_km * math.cos(math.radians(81.0))
    assert math.pi * r * r == pytest.approx(cell_km2, rel=0.01)
    assert np.all(np.isnan(fields["_round_lake_r_km"][lake_id == 8]))
    pans = ds.round_bodies(fields, "salt")
    assert len(pans) == 1 and pans[0][3] > 0.0
    # Its shore wanders round the circle in broad lobes, its own.
    angle = np.linspace(0.0, 2.0 * np.pi, 360, endpoint=False)
    px, py = cx + r * np.cos(angle), cy + r * np.sin(angle)
    share = ds.round_share(px, py, lakes[0])
    assert 0.6 < share.min() < 0.95 and 1.05 < share.max() < 1.6
    assert not np.allclose(share, ds.round_share(px, py, (8, cx, cy, r)))


def test_a_round_lake_lies_in_a_bowl_and_its_sliver_beyond_stands_dry():
    radius = 1300.0
    lake_id = np.full((90, 180), -1)
    lake_id[4, 30] = 7
    level = np.where(lake_id == 7, 500.0, np.nan)
    fields = {"land": np.ones(lake_id.shape, dtype=bool), "lake": lake_id >= 0,
              "lake_id": lake_id, "_lake_level_m": level,
              "lake_depth_m": np.where(lake_id == 7, 30.0, 0.0)}
    ds.round_hub_water(fields, dataclasses.replace(CONFIG, world_shape="disc"), radius)
    body = ds.round_bodies(fields, "lake")[0]
    # Fine points across the lake's cell: down its length (toward the hub)
    # and across it, all held to the lake's bed of 470 m.
    lat = np.linspace(90.0 - 8.0, 90.0 - 10.0, 41)
    lon = np.full(lat.shape, -180.0 + 30.5 * 2.0)
    rows = np.full(lat.shape, 4)
    cols = np.full(lat.shape, 30)
    z = ds.round_lake_ground(np.full(lat.shape, 470.0), lat, lon, (rows, cols), fields, radius)
    px, py = ds.plane_xy(lat, lon, radius)
    inside = ds.round_share(px, py, body) <= 1.0
    assert inside.any() and (~inside).any()
    # Under the water inside the bowl; above the lake's level beyond it.
    assert np.all(z[inside] < 500.0) and np.all(z[~inside] >= 500.0 + ds.ROUND_SHORE_M)


# ---------------------------------------------------------------------------
# The words
# ---------------------------------------------------------------------------

def test_the_disc_sheet_s_words_choose_its_sun_its_span_and_its_edge():
    read = dw.read_words("a flat disc world with an icy rim")
    assert read["settings"] == {"sun": "hub"}
    assert read["asks"][0]["says"] == "The sun stands over the hub"
    assert dw.read_words("a warm rim where the sea falls off the edge")["settings"] == {
        "sun": "rim", "edge": "falls"}
    assert dw.read_words("ringed by a wall of ice, every climate")["settings"] == {
        "edge": "ice", "span": "wide"}
    assert dw.read_words("a temperate kingdom")["settings"] == {}


def test_the_thesis_reading_knows_a_disc_world_and_points_at_its_way_to_begin():
    from world.brief import read_thesis
    for words in ("a flat disc world with an icy rim", "sailors fear the edge of the world",
                  "the discworld turns", "our flat world"):
        reading = read_thesis(words)
        assert reading["world_shape"] == "disc", words
        assert any("A disc world" in note for note in reading["unsupported"]), words
    assert read_thesis("a temperate kingdom of hills")["world_shape"] == "globe"
    assert any("can't show it" in note for note in read_thesis("a hollow world")["unsupported"])


# ---------------------------------------------------------------------------
# Where the warm and cold rings fall
# ---------------------------------------------------------------------------

def test_a_disc_s_rings_are_its_globe_s_belts_unless_moved_and_then_untouched():
    lat = np.linspace(90.0, -90.0, 19)
    globe = dataclasses.replace(CONFIG, disc_warm_ring_deg=35.0, disc_climate_scale=2.0)
    usual = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=70.0)
    # A globe, and a disc whose rings are its globe's, read the very array.
    assert ds.climate_lat_deg(lat, globe) is lat
    assert ds.climate_lat_deg(lat, usual) is lat
    moved = dataclasses.replace(usual, disc_warm_ring_deg=35.0, disc_climate_scale=90.0 / 35.0)
    at = ds.climate_lat_deg(np.array([90.0, 72.5, 55.0, 37.5, 20.0]), moved)
    # Polar at the hub, the equator's climate on the warm ring, polar at the rim.
    assert np.allclose(at, [90.0, 45.0, 0.0, -45.0, -90.0])


def test_the_warmest_ring_and_the_warm_band_are_chosen_and_left_alone_by_default():
    usual = dw.clean_disc({})
    assert (usual["warm"], usual["band"]) == ("rim", "usual")
    assert (usual["warm_ring_deg"], usual["climate_scale"]) == (90.0, 1.0)
    # Left alone, the globe's request is as it always was.
    assert "disc_warm_ring_deg" not in dw.host_overrides(usual)
    middle = dw.clean_disc({"warm": "middle"})
    assert middle["warm_ring_deg"] == 35.0
    assert middle["climate_scale"] == pytest.approx(90.0 / 35.0, abs=1e-3)
    assert dw.host_overrides(middle)["disc_warm_ring_deg"] == 35.0
    assert "halfway" in dw.climate_says(middle)[0]
    hub = dw.clean_disc({"warm": "hub"})
    assert hub["warm_ring_deg"] == 0.0
    assert hub["climate_scale"] == pytest.approx(90.0 / 70.0, abs=1e-3)
    narrow = dw.clean_disc({"warm": "middle", "band": "narrow"})
    assert narrow["climate_scale"] == pytest.approx(1.5 * 90.0 / 35.0, abs=1e-3)
    assert dw.climate_says(narrow)[1].startswith("The warm band is narrow")
    # A sun standing over the hub always warms the hub, and never sets
    # before the rim, however narrow its warm band.
    over = dw.clean_disc({"sun": "hub", "warm": "middle", "band": "narrow"})
    assert over["warm"] == "rim"
    cfg = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=70.0,
                              disc_warm_ring_deg=over["warm_ring_deg"],
                              disc_climate_scale=over["climate_scale"])
    assert float(ds.climate_lat_deg(np.array([20.0]), cfg)[0]) == pytest.approx(
        dw.HUB_SUN_RIM_ALTITUDE_DEG, abs=0.01)
    with pytest.raises(dw.DiscWorldError):
        dw.clean_disc({"warm": "somewhere"})


def test_moving_the_warm_ring_moves_the_sunlight_and_names_stay_put_by_default():
    from world.creation_names import recipe_key
    from world.orbit import daily_mean_insolation
    cfg = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=70.0,
                              disc_warm_ring_deg=35.0, disc_climate_scale=90.0 / 35.0)
    lat = np.linspace(89.5, 20.5, 70)
    year = np.mean([daily_mean_insolation(ds.climate_lat_rad(np.deg2rad(lat), cfg),
                                          math.radians(23.4 * math.sin(2 * math.pi * k / 12)),
                                          1361.0) for k in range(12)], axis=0)
    assert abs((90.0 - lat[int(np.argmax(year))]) - 35.0) < 2.0
    # A world that leaves the rings alone is named as before they existed.
    usual = dataclasses.replace(CONFIG, world_shape="disc")
    assert recipe_key(usual) != recipe_key(cfg)
    assert recipe_key(usual) == recipe_key(dataclasses.replace(usual, disc_climate_scale=1.0))


# ---------------------------------------------------------------------------
# Day and night drawn on the disc
# ---------------------------------------------------------------------------

def _disc_world(directory, sun):
    import json
    from test_weather_year import build_world
    build_world(str(directory))
    disc = dw.clean_disc({"size": "2000km", "sun": sun})
    with open(directory / "world.json", "w", encoding="utf-8") as handle:
        json.dump({"id": "w1", "name": "Disc", "region_world": {"disc": disc, "region": "r1"}},
                  handle)
    if sun == "hub":
        with np.load(directory / "world_data.npz") as saved:
            fields = {key: saved[key] for key in saved.files}
        fields.update(illumination_fixed=np.array(1), substellar_lat_deg=np.array(90.0),
                      substellar_lon_deg=np.array(0.0))
        np.savez_compressed(directory / "world_data.npz", **fields)
    return disc


def test_day_and_night_are_drawn_on_the_disc_with_the_observer_on_it(tmp_path):
    import base64
    import io
    from PIL import Image
    from world import sky_observatory as sky
    disc = _disc_world(tmp_path, "rim")
    lat, lon = 90.0 - 35.0, 0.0
    view = sky.view(str(tmp_path), day=0, hour=12, lat=lat, lon=lon)
    image = Image.open(io.BytesIO(base64.b64decode(view["image"].split(",", 1)[1])))
    assert image.size == (sky.DISC_PIXELS, sky.DISC_PIXELS)
    # Past the rim is the dark beyond the Edge, in the picture's corners.
    assert tuple(image.convert("RGB").getpixel((0, 0))) == tuple(int(c) for c in dw.VOID_RGB)
    assert view["disc"]["sun"] == "rim" and view["disc"]["rim_km"] == disc["rim_km"]
    assert view["disc"]["observer"] == dw.hub_of(disc, lat, lon)
    # The lit side sweeps round the hub with the hours.
    night = sky.view(str(tmp_path), day=0, hour=0, lat=lat, lon=lon)
    assert view["local_sun_altitude_deg"] > night["local_sun_altitude_deg"]


def test_under_a_sun_over_the_hub_it_is_always_day_and_lower_toward_the_rim(tmp_path):
    from world import frame_weather as fw
    from world import sky_observatory as sky
    _disc_world(tmp_path, "hub")
    near = sky.view(str(tmp_path), day=0, hour=0, lat=85.0, lon=0.0)
    far = sky.view(str(tmp_path), day=100, hour=7, lat=25.0, lon=120.0)
    assert near["local_daylight_hours"] == far["local_daylight_hours"] == near["day_length_hours"]
    assert near["local_sun_altitude_deg"] == pytest.approx(85.0, abs=0.01)
    assert far["local_sun_altitude_deg"] == pytest.approx(25.0, abs=0.01)
    assert near["disc"]["rim_altitude_deg"] == pytest.approx(20.0)
    # On the map the light is shaded toward the rim, none where the sun is overhead.
    out = np.zeros((1, 3, 4), dtype=np.uint8)
    fw.low_sun_pixels(np.array([[90.0, 50.0, 20.0]]), out)
    assert out[0, 0, 3] == 0 and 0 < out[0, 1, 3] < out[0, 2, 3]


def test_world_facts_on_a_disc_keep_to_the_disc_and_read_from_the_hub(tmp_path):
    from world.world_facts import _disc_facts
    disc = _disc_world(tmp_path, "rim")
    inside, outside = (90.0 - 30.0, 10.0), (0.0, 10.0)
    facts = {"grid": {"radius_km": disc["globe_radius_km"]}, "planet": {},
             "sections": [{"key": "land", "notes": [], "highlights": [
                 {"label": "Near", "lat": inside[0], "lon": inside[1]},
                 {"label": "Far", "lat": outside[0], "lon": outside[1]}],
                 "tables": [{"key": "rivers", "columns": [], "rows": [
                     {"name": "In", "source": "60.0°N 10.0°E", "lat": inside[0], "lon": inside[1]},
                     {"name": "Out", "lat": outside[0], "lon": outside[1]}]}]}]}
    read = _disc_facts(str(tmp_path), facts, disc)
    section = read["sections"][0]
    assert [row["label"] for row in section["highlights"]] == ["Near"]
    rows = section["tables"][0]["rows"]
    assert [row["name"] for row in rows] == ["In"]
    assert "km from the hub" in rows[0]["source"] and rows[0]["hub"] == dw.hub_of(disc, *inside)
    assert read["planet"]["surface_km2"] == round(math.pi * disc["rim_km"] ** 2)
    assert section["notes"]


# ---------------------------------------------------------------------------
# Round three: the warm ring moved on a built disc, and the tools on the disc
# ---------------------------------------------------------------------------

def test_a_built_disc_s_warmest_ring_and_band_move_by_their_choices():
    disc = dw.clean_disc({"size": "2000km"})
    fields, changed, after = dw.ring_changes(disc, {"disc_warm": "middle"})
    ring, scale = dw.climate_rings("rim", "middle", "usual", disc["rim_deg"])
    assert fields == {"disc_warm_ring_deg": round(ring, 4), "disc_climate_scale": round(scale, 4)}
    assert changed == {"disc_warm": {"label": "The warmest ring", "field": "disc_warm_ring_deg",
                                     "from": "toward the rim", "to": "halfway out"}}
    assert after["warm"] == "middle" and after["band"] == "usual"
    assert after["warm_ring_deg"] == fields["disc_warm_ring_deg"]
    # Only what moves is written: the band alone keeps the ring where it was.
    fields, changed, _after = dw.ring_changes(disc, {"disc_band": "narrow"})
    assert set(fields) == {"disc_climate_scale"} and set(changed) == {"disc_band"}
    assert dw.ring_changes(disc, {"disc_warm": "rim"})[0] == {}
    hub = dw.clean_disc({"size": "2000km", "sun": "hub"})
    with pytest.raises(dw.DiscWorldError):
        dw.ring_changes(hub, {"disc_warm": "middle"})
    with pytest.raises(dw.DiscWorldError):
        dw.ring_changes(disc, {"disc_band": "huge"})


def test_a_disc_s_rings_are_keyed_with_its_climate_and_every_other_key_is_as_it_was(tmp_path):
    from types import SimpleNamespace
    from world import stage_checkpoint as checkpoint

    def inputs(cfg):
        return checkpoint.terrain_inputs(SimpleNamespace(
            cfg=cfg, seed=7, out_dir=str(tmp_path), overrides_data={}, terrain_protection=None,
            previous_summary={}, names_before=None, name_continuity=False, story_seed=7))

    disc = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=70.0)
    moved = dataclasses.replace(disc, disc_warm_ring_deg=35.0, disc_climate_scale=2.5714)
    assert inputs(moved)["config"] == inputs(disc)["config"]
    assert inputs(moved)["climate"] != inputs(disc)["climate"]
    # A globe's and an unmoved disc's climate key is the rainfall and warmth
    # alone, as before the rings were keyed.
    assert set(checkpoint._climate_config(disc)) == checkpoint.CLIMATE_ONWARD_FIELDS
    assert checkpoint._terrain_config(CONFIG)["disc_warm_ring_deg"] == 90.0
    assert checkpoint.would_resume_climate(str(tmp_path), {"disc_warm_ring_deg": 35.0})[1] \
        != "a setting the terrain reads would change"


def test_the_coast_lab_draws_a_disc_s_own_plane_and_reads_its_lines_from_the_hub():
    from world import coast_lab as cl
    from world.sphere import Grid
    disc = dw.clean_disc({"size": "2000km"})
    whole = cl.plane_window_from({}, disc)
    assert whole == {"x_km": 0.0, "y_km": 0.0, "span_km": pytest.approx(2 * 1000 * dw.FRAME_PAST_RIM)}
    # A closer window is held on the disc's picture.
    near = cl.plane_window_from({"x_km": 5000, "y_km": 0, "span_km": 500}, disc)
    assert near["x_km"] == pytest.approx((whole["span_km"] - 500) / 2)
    grid = Grid(120, 60, disc["globe_radius_km"])
    rows, _cols, gx, gy = cl._plane_sample(grid, disc, whole, 64)
    # The middle of the picture is the hub: the globe's top row.
    assert rows[32, 32] == 0 and gx.shape == (64, 64)
    assert dw.outside(gx[0, 0], gy[0, 0], disc)
    # Toward the globe's pole is toward the hub; east is round the disc.
    assert cl._disc_heading(60.0, 0.0, 0.0, 1.0)["toward"] == "hub"
    assert cl._disc_heading(60.0, 0.0, 0.0, -1.0) == {"bearing_deg": 180.0, "toward": "rim"}
    assert cl._disc_heading(60.0, 90.0, 1.0, 0.0)["toward"] == "round"


def test_a_ring_change_is_planned_for_a_disc_and_refused_on_a_globe(tmp_path):
    import json
    from world import climate_lab as lab
    disc = _disc_world(tmp_path, "rim")
    with open(tmp_path / "world_config.json", "w", encoding="utf-8") as handle:
        json.dump({"seed": 3, "world_shape": "disc", "disc_rim_deg": disc["rim_deg"]}, handle)
    plan = lab.apply_plan(str(tmp_path), {"disc_warm": "outer"})
    assert plan["fields"]["disc_warm_ring_deg"] == pytest.approx(2.0 / 3.0 * disc["rim_deg"], abs=1e-3)
    assert plan["disc"]["warm"] == "outer"
    assert plan["label"] == "Climate: the warmest ring toward the rim → two-thirds of the way out"
    (tmp_path / "world.json").write_text(json.dumps({"id": "w1", "name": "Globe"}))
    dw._CACHE.clear()
    with pytest.raises(ValueError):
        lab.apply_plan(str(tmp_path), {"disc_warm": "outer"})


# ---------------------------------------------------------------------------
# The Labs read the disc's own map
# ---------------------------------------------------------------------------

def _plane(disc, cell_km=20.0, **fields):
    """A disc's own map as world/disc_worlds.py ``disc_map`` returns it,
    each field made from every cell's plane position."""
    side = int(math.ceil(2 * disc["rim_km"] * dw.FRAME_PAST_RIM / cell_km))
    x = -side * cell_km / 2 + (np.arange(side) + 0.5) * cell_km
    y = side * cell_km / 2 - (np.arange(side) + 0.5) * cell_km
    gx, gy = np.meshgrid(x, y)
    return {"fields": {name: make(gx, gy) for name, make in fields.items()},
            "cell_km": cell_km, "x_km": x, "y_km": y,
            "inside": np.hypot(gx, gy) <= disc["rim_km"],
            "region": "r1", "level": "standard", "disc": disc}


def test_a_flat_map_is_measured_in_its_own_square_cells():
    from world.coast_metrics import PlaneGrid, measure
    land = np.zeros((40, 40), dtype=bool)
    land[10:20, 10:30] = True
    within = np.ones(land.shape, dtype=bool)
    within[:, :20] = False
    measured = measure(PlaneGrid(land.shape, 2.0), land, within)
    # Ten by twenty cells of 2 km: 60 cell edges, 120 km of shore.
    assert measured["shoreline_km"] == 120.0
    assert measured["land_share"] == pytest.approx(100 / 800)
    assert measured["landmass_count"] == 1


def test_the_coast_lab_counts_a_disc_s_coast_on_its_own_map(monkeypatch):
    from world import coast_lab as cl
    disc = dw.clean_disc({"size": "2000km"})
    plane = _plane(disc, land=lambda x, y: np.hypot(x - 300.0, y) < 200.0)
    monkeypatch.setattr(dw, "disc_map", lambda world_dir, names: plane)
    counts = cl.disc_counts("unused")
    assert counts["km_per_cell"] == 20.0 and counts["level"] == "standard"
    # One round island of 200 km radius, a share of the disc's own area.
    assert counts["counts"]["landmass_count"] == 1
    assert counts["counts"]["land_share"] == pytest.approx((200 / 1000) ** 2, rel=0.1)
    assert counts["counts"]["shoreline_km"] > 2 * math.pi * 200
    # The globe's fjords are not the map's to count.
    assert counts["counts"]["fjord_cells"] is None
    monkeypatch.setattr(dw, "disc_map", lambda world_dir, names: None)
    assert cl.disc_counts("unused") is None


def test_a_disc_s_plates_are_sized_on_its_own_map_inside_the_rim(monkeypatch):
    from world import tectonic_director as td
    disc = dw.clean_disc({"size": "2000km"})
    plane = _plane(disc, plate_id=lambda x, y: np.where(x < 0.0, 0, 1).astype(np.int16),
                   continental_crust=lambda x, y: y > 0.0)
    monkeypatch.setattr(dw, "disc_map", lambda world_dir, names: plane)
    report = {"plates": [{"id": 0, "area_mkm2": 40.0}, {"id": 1, "area_mkm2": 9.0},
                         {"id": 2, "area_mkm2": 70.0}]}
    td._disc_plates("unused", report)
    half = math.pi * 1000.0 ** 2 / 2 / 1.0e6
    assert [row["id"] for row in report["plates"]] == [0, 1]
    for row in report["plates"]:
        assert row["area_mkm2"] == pytest.approx(half, rel=0.05)
        assert row["planet_area_share"] == pytest.approx(0.5, abs=0.02)
        assert row["continental_crust_share"] == pytest.approx(0.5, abs=0.03)
    assert report["disc_map"] == {"km_per_cell": 20.0, "plates_past_rim": 1}
    # A globe's plates are left as its provenance saved them.
    monkeypatch.setattr(dw, "disc_map", lambda world_dir, names: None)
    globe = {"plates": [{"id": 0, "area_mkm2": 40.0}]}
    td._disc_plates("unused", globe)
    assert globe == {"plates": [{"id": 0, "area_mkm2": 40.0}]}


def test_the_erosion_bench_on_a_disc_stands_on_the_disc_s_own_ground():
    from world.erosion_lab import _disc_ground
    from world.sphere import Grid
    disc = dw.clean_disc({"size": "2000km"})
    plane = _plane(disc, cell_km=5.0, elevation=lambda x, y: (x + 2.0 * y).astype(np.float32))
    grid = Grid(240, 120, disc["globe_radius_km"])
    globe = np.full(grid.lat2d_deg.shape, -4000.0)
    ground = _disc_ground(globe, grid, plane, 20.0)
    x, y = dw.plane_km(disc, grid.lat2d_deg, grid.lon2d_deg)
    inside = np.hypot(x, y) <= disc["rim_km"] - 30.0
    # Inside the rim the bench reads the map's own ground where it lies on
    # the plane; past the rim, its globe's sea as before.
    assert np.allclose(ground[inside], (x + 2.0 * y)[inside], atol=25.0)
    assert np.all(ground[np.hypot(x, y) > disc["rim_km"]] == -4000.0)


def test_a_globe_has_no_disc_map(tmp_path):
    (tmp_path / "world.json").write_text('{"id": "w1", "name": "Globe"}')
    dw._CACHE.clear()
    assert dw.disc_map(str(tmp_path), ("land",)) is None


def test_a_disc_is_told_of_as_a_disc_not_its_hidden_globe():
    """The build dock said "Region map ready" for a disc, and the Climate
    Lab spoke of its hidden globe's grid and "global mean"."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    from world.climate_lab import _frame_resolution_note
    note = _frame_resolution_note((90, 180), (180, 360), disc=True)
    assert "disc" in note and "360" not in note and "global" not in note
    assert "360 × 180" in _frame_resolution_note((90, 180), (180, 360))
    if shutil.which("node") is None:
        return
    module = (Path(__file__).resolve().parents[1] / "web" / "job-presentation.js").as_posix()
    script = (f"const p = require({json.dumps(module)});\n"
              "process.stdout.write(JSON.stringify([\n"
              "  p.describe({kind: 'region_map', status: 'completed', subject: 'disc'}).title,\n"
              "  p.describe({kind: 'region_map', status: 'running', subject: 'disc'}).title,\n"
              "  p.describe({kind: 'region_map', status: 'completed'}).title]));")
    titles = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True,
                                       check=True).stdout)
    assert titles == ["Disc map ready", "Building the disc map", "Region map ready"]


def test_a_discs_memory_never_falls_with_more_detail_or_a_larger_disc():
    """Audit (2026-11-25): a 3,000 km disc said 10.4 GB at Standard and 9.6 GB
    at High and Ultra. Measured the same day, a 2,000 km Standard build held
    9.85 GB as a whole process tree (16 workers) against 11.2 GB estimated;
    the 1.2 GB a system monitor showed was the app's own process alone."""
    room = {"cpus": 18, "memory_available_bytes": 40 * 1024 ** 3,
            "memory_total_bytes": 48 * 1024 ** 3}
    previous = None
    for size in ("2000km", "3000km", "5000km", "7500km"):
        levels = dw.plan(dw.clean_disc({"size": size}), room)["levels"]
        peaks = [levels[key]["estimate"]["peak_bytes"] for key in rm.LEVEL_ORDER]
        assert peaks == sorted(peaks), (size, peaks)
        if previous is not None:
            assert all(now >= before for now, before in zip(peaks, previous)), (size, peaks, previous)
        previous = peaks
    standard = dw.plan(dw.clean_disc({"size": "2000km"}), room)["levels"]["standard"]["estimate"]
    assert 0.85 < 9.85e9 / standard["peak_bytes"] < 1.0


def test_a_discs_places_are_told_and_measured_on_the_disc_not_on_an_earth(tmp_path):
    """A disc's globe is far smaller than Earth: read at Earth's radius, most
    of the disc's own towns lay "outside" it and vanished from its Compendium,
    and the Contagion map put them seven times too far apart."""
    import json
    from world import region_peoples as rp
    from world.region_worlds import surface_km, window_test
    disc = _disc_world(tmp_path, "rim")
    config = json.loads((tmp_path / "world_config.json").read_text())
    (tmp_path / "world_config.json").write_text(json.dumps(
        {**config, "radius_km": disc["globe_radius_km"], "world_shape": "disc"}))
    (tmp_path / "world.json").write_text(json.dumps({"id": "w1", "name": "Disc", "region_world": {
        "disc": disc, "region": "r559eb2f084", "level": "standard", "centre": [90.0, 0.0],
        "size": {"width_km": 2111.0, "height_km": 2111.0}}}))
    rp_path = rp.peoples_path(str(tmp_path), "r559eb2f084", "standard")
    os.makedirs(os.path.dirname(rp_path), exist_ok=True)
    with open(rp_path, "w", encoding="utf-8") as handle:
        json.dump({"places": [], "divisions": [], "realms": []}, handle)
    inside, km = window_test(str(tmp_path)), surface_km(str(tmp_path))
    out = [lat for lat in range(89, -90, -1)
           if inside(lat, 40.0) != (dw.hub_of(disc, lat, 40.0)["distance_km"] <= disc["rim_km"])]
    assert out == [] and inside(45.0, 40.0) and not inside(-40.0, 40.0)
    across = dw.hub_of(disc, 60.0, 0.0)["distance_km"]
    assert km(60.0, 0.0, 60.0, 180.0) == pytest.approx(2.0 * across, abs=1.0)


def test_a_discs_own_page_is_not_its_hidden_globes(tmp_path):
    """It gave the hidden globe's radius, the share of its land "north of the
    equator", the depth of a sea past the rim, and one noon for every ring."""
    import json
    from world.gazetteer import build_gazetteer_entry
    disc = _disc_world(tmp_path, "rim")
    config = json.loads((tmp_path / "world_config.json").read_text())
    (tmp_path / "world_config.json").write_text(json.dumps(
        {**config, "radius_km": disc["globe_radius_km"], "world_shape": "disc"}))
    page = build_gazetteer_entry(str(tmp_path), "world:world")
    facts = {row["label"]: str(row["value"]) for part in page["sections"][:2] for row in part["facts"]}
    from world import gazetteer
    at = dw.hub_of(disc, 60.0, 40.0)
    assert str(gazetteer._World(str(tmp_path)).where(60.0, 40.0)) == (
        f"{at['distance_km']:,.0f} km from the hub, bearing {at['bearing_deg']:.0f}°")
    assert facts["Kind of world"] == "Disc world" and facts["Size"] == "2,000 km across"
    assert "equator" not in facts.get("Land", "") and not {"Tilt", "Ice", "Sun at noon"} & set(facts)


def test_a_two_sided_disc_counts_the_realms_of_both_its_faces(tmp_path):
    """The realms of the back were missing from the disc's Compendium."""
    import json
    from world import region_peoples as rp
    from world.region_worlds import present_host_realms
    _disc_world(tmp_path, "rim")
    disc = dw.clean_disc({"disc": {"size": "2000km", "faces": "two"}})
    faces = {"r559eb2f084": "C1", "r559eb2f085": "C4"}
    (tmp_path / "world.json").write_text(json.dumps({"id": "w1", "name": "Disc", "region_world": {
        "disc": disc, "region": "r559eb2f084", "back_region": "r559eb2f085", "level": "standard"}}))
    for rid, realm in faces.items():
        path = rp.peoples_path(str(tmp_path), rid, "standard")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"places": [{"id": "C1", "name": rid, "realm": {"id": realm}}], "divisions": []}, handle)
    assert present_host_realms(str(tmp_path)) == {"C1", "C4"}


def test_a_discs_dates_name_its_hubs_or_its_fronts_season_never_the_norths():
    """The weather year and its storms were dated "northern winter" on a disc."""
    from world import calendar as cal
    from world.weather_year import date_label
    for faces, at in ((1, "winter at the hub"), (2, "winter on the front")):
        calendar = cal.build_calendar({"world_shape": "disc", "disc_faces": faces, "year_length_days": 400.0})
        day = next(row["day_of_year"] for row in calendar["marks"] if row["id"] == "winter_solstice") + 1.0
        assert str(date_label(day, cal.date_for_day(calendar, day))).endswith(at)


def test_a_discs_weather_stops_at_its_rim():
    """The radar, the clouds and the night were painted over the dark past the Edge."""
    from types import SimpleNamespace
    from world.frame_weather import past_rim
    disc = dw.clean_disc({"size": "2000km"})
    lat = np.array([89.0, 60.0, 21.0, 19.0, 5.0, -27.0])
    beyond = past_rim(SimpleNamespace(disc=lambda: disc), lat)
    assert beyond.tolist() == [bool(dw.hub_of(disc, float(la), 0.0)["distance_km"] > disc["rim_km"]) for la in lat]
    assert beyond.any() and not beyond.all()
    # The back's own hub is the other pole.
    assert past_rim(SimpleNamespace(disc=lambda: {**disc, "face": "back"}), -lat).tolist() == beyond.tolist()
    assert past_rim(SimpleNamespace(disc=lambda: None), lat) is None


def test_the_browser_asks_for_the_weather_as_it_is_drawn_now():
    """A map's weather pictures are kept a year: one drawn a new way needs its own address."""
    from pathlib import Path
    from world import frame_weather
    source = (Path(__file__).resolve().parents[1] / "web" / "continent-weather.js").read_text(encoding="utf-8")
    assert f"const DRAWN = '{frame_weather.VERSION}';" in source and "drawn: DRAWN" in source
