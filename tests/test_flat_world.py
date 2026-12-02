"""A flat world's build (world/flat_world.py, docs/design/flat-worlds.md P1-P2)."""

import json
import os

import numpy as np
import pytest

from world.config import PlanetConfig
from world.flat_sun import sunlight
from world.flat_tectonics import edge_distance_km
from world.planar_grid import PlanarGrid, planar_grid_for


def _cfg(tmp_path, **kw):
    values = dict(width=120, height=60, world_shape="flat", seed=5,
                  out_dir=str(tmp_path / "flat"))
    values.update(kw)
    return PlanetConfig(**values)


def test_a_circling_sun_has_seasons_and_a_fixed_one_has_none(tmp_path):
    grid = PlanarGrid(60, 40, 100.0)
    circling = sunlight(grid, _cfg(tmp_path, flat_sun="circling"))
    fixed = sunlight(grid, _cfg(tmp_path, flat_sun="fixed"))
    # The world's mean is the planet's: a quarter of the stellar irradiance.
    assert circling.annual.mean() == pytest.approx(1361.0 / 4.0, rel=1e-6)
    assert fixed.annual.mean() == pytest.approx(1361.0 / 4.0, rel=1e-6)
    assert circling.swing.max() > 20.0
    assert fixed.swing.max() == pytest.approx(0.0, abs=1e-9)
    # A fixed sun is brightest straight beneath it, in the middle.
    middle = fixed.annual[20, 30]
    assert middle == pytest.approx(fixed.annual.max())
    assert fixed.annual[0, 0] < 0.5 * middle


def test_a_short_reach_leaves_the_far_ground_in_night(tmp_path):
    grid = PlanarGrid(60, 40, 100.0)
    light = sunlight(grid, _cfg(tmp_path, flat_sun="fixed", flat_sun_reach=0.4))
    assert light.daylight[0, 20, 30] == 1.0
    assert light.daylight[0, 0, 0] == 0.0
    assert light.monthly[0, 0, 0] == 0.0


def test_twin_suns_shorten_the_nights_and_soften_the_seasons(tmp_path):
    grid = PlanarGrid(60, 40, 100.0)
    one = sunlight(grid, _cfg(tmp_path, flat_sun="circling", flat_sun_reach=0.6))
    two = sunlight(grid, _cfg(tmp_path, flat_sun="twin", flat_sun_reach=0.6))
    assert two.daylight.mean() > one.daylight.mean()
    # The second sun's path swings against the first's.
    assert two.swing[20, 30] < 0.7 * one.swing[20, 30]


def test_a_sea_edge_is_sea_and_the_void_is_never_land(tmp_path):
    from world.flat_tectonics import build
    cfg = _cfg(tmp_path, flat_outline="ellipse", target_land_fraction=0.35)
    grid = planar_grid_for(cfg)
    tec = build(grid, cfg, np.random.default_rng(cfg.seed))
    assert not tec.land[~grid.inside].any()
    assert tec.land[grid.inside].mean() == pytest.approx(0.35, abs=0.02)
    edge = edge_distance_km(grid)
    assert not tec.land[grid.inside & (edge < grid.cell_km * 1.5)].any()
    assert len(np.unique(tec.plate_id)) >= 4


def test_a_torus_has_no_edge():
    grid = PlanarGrid(20, 10, 10.0, edge="wrap")
    assert edge_distance_km(grid) is None


@pytest.mark.parametrize("edge,sun", [("sea", "circling"), ("walled", "twin"),
                                      ("wrap", "fixed")])
def test_the_build_writes_a_flat_world(tmp_path, edge, sun):
    from world.flat_world import MAPS, build
    cfg = _cfg(tmp_path, flat_edge=edge, flat_sun=sun, flat_wind_turn_deg=30.0)
    world = build(cfg)
    out = cfg.out_dir
    assert world["world_shape"] == "flat" and world["experimental"]
    summary = world["flat_world"]
    assert summary["edge"] == edge and summary["sun"] == sun
    assert summary["land_share"] == pytest.approx(0.30, abs=0.02)
    # A Library world: the summary the Library reads, the archive's fields
    # under the globe's names, and the card pictures.
    with open(os.path.join(out, "world_summary.json")) as handle:
        saved = json.load(handle)
    assert saved["planet"]["land_fraction"] == summary["land_share"]
    assert saved["landmasses"] and saved["landmasses"][0]["area_km2"] > 0
    archive = np.load(os.path.join(out, "world_data.npz"))
    for name in ("elevation", "land", "temp_annual", "precip_annual", "biome_id", "is_river",
                 "lake", "landmass_id", "flat_inside"):
        assert name in archive.files, name
    assert np.array_equal(archive["land"], np.load(os.path.join(out, "flat_world.npz"))["land"])
    for name in ("01_relief.png", "02_biomes.png"):
        assert os.path.getsize(os.path.join(out, name)) > 1000
    with open(os.path.join(out, "flat_world.json")) as handle:
        assert json.load(handle)["seed"] == 5
    with open(os.path.join(out, "world_config.json")) as handle:
        assert json.load(handle)["world_shape"] == "flat"
    fields = np.load(os.path.join(out, "flat_world.npz"))
    land = fields["land"]
    assert fields["insolation_monthly"].shape[0] == 12
    assert np.isfinite(fields["temperature_c"]).all()
    rain = fields["precipitation_mm"][land]
    assert rain.min() >= 0.0 and 100.0 < float(np.median(rain)) < 3000.0
    # Rivers and lakes are on land; biomes everywhere in the world.
    assert not (fields["river"] & ~land).any()
    assert not (fields["lake"] & ~land).any()
    assert (fields["biome"][fields["inside"]] >= 0).all()
    for name in MAPS:
        assert os.path.getsize(os.path.join(out, "maps", f"{name}.png")) > 1000


def test_a_flat_world_is_the_same_world_twice(tmp_path):
    from world.flat_world import build
    first = build(_cfg(tmp_path / "a"))
    second = build(_cfg(tmp_path / "b"))
    a = np.load(os.path.join(str(tmp_path / "a" / "flat"), "flat_world.npz"))
    b = np.load(os.path.join(str(tmp_path / "b" / "flat"), "flat_world.npz"))
    for name in a.files:
        assert np.array_equal(a[name], b[name]), name
    first["flat_world"].pop("timings_s")
    second["flat_world"].pop("timings_s")
    assert first == second


def test_a_flat_build_shows_its_plane_as_it_takes_shape_and_builds_the_same(tmp_path):
    """A flat world's build window showed nothing while it built: the build
    now hands on its relief, rain and biomes as the globe's does, drawn on
    the plane's own rectangle (clear past its outline). Watching it changes
    nothing it builds."""
    import generate
    from PIL import Image
    frames = []
    generate.build_world(_cfg(tmp_path / "a", flat_edge="sea"), preview_callback=frames.append)
    generate.build_world(_cfg(tmp_path / "b", flat_edge="sea"))
    assert [frame["stage"] for frame in frames] == ["relief", "climate", "biomes"]
    out = tmp_path / "a" / "flat"
    for frame in frames:
        assert frame["provisional"] and frame["file"].startswith("previews/flat-")
    with Image.open(out / frames[-1]["file"]) as image:
        assert image.mode == "RGBA"
    a = np.load(os.path.join(str(out), "flat_world.npz"))
    b = np.load(os.path.join(str(tmp_path / "b" / "flat"), "flat_world.npz"))
    for name in a.files:
        assert np.array_equal(a[name], b[name]), name


def test_build_world_takes_the_flat_path_only_for_a_flat_world(tmp_path, monkeypatch):
    import generate
    from world import override
    called = []
    monkeypatch.setattr(override, "generate_world", lambda cfg, **kw: called.append(cfg) or {})
    generate.build_world(_cfg(tmp_path, world_shape="globe"))
    assert len(called) == 1
    summary = generate.build_world(_cfg(tmp_path))
    assert len(called) == 1 and summary["world_shape"] == "flat"


def test_the_sheet_route_starts_a_library_build(monkeypatch):
    from studio_routes import flat_worlds, jobs
    sent = {}
    monkeypatch.setattr(jobs, "post_generate",
                        lambda body, context: sent.update(body=body) or "started")
    reply = flat_worlds.post_flat_world_build({
        "seed": 9, "detail": "quick", "name": "  The   Plain ",
        "settings": {"flat_edge": "walled", "flat_sun": "fixed",
                     "flat_width_km": 99999, "flat_outline": "mask"}}, {})
    assert reply == "started"
    body = sent["body"]
    assert body["seed"] == 9 and body["tier"] == "quick" and body["atlas"] is False
    assert body["name"] == "The Plain"
    overrides = body["overrides"]
    # A flat world; out of range is clamped; a picture outline is not taken
    # from the sheet.
    assert overrides["world_shape"] == "flat"
    assert overrides["flat_width_km"] == 40000.0
    assert "flat_outline" not in overrides
    assert overrides["flat_edge"] == "walled" and overrides["flat_sun"] == "fixed"
    assert flat_worlds.generate_body({"detail": "unknown", "seed": 1})["tier"] == "sketch"
    assert flat_worlds.generate_body({"detail": "full", "seed": 1})["tier"] == "full"


@pytest.mark.parametrize("width_km,height_km", [(40000.0, 500.0), (500.0, 20000.0)])
def test_a_long_narrow_sheet_builds(tmp_path, width_km, height_km):
    """A strip of a world built its climate on blocks so large the short
    side fell to one row, and left rows with yearly rain but no seasonal
    pattern, so the build failed. Both now hold."""
    from world.flat_climate import MIN_SHORT_SIDE, climate_grid
    from world.flat_world import build
    cfg = _cfg(tmp_path, flat_width_km=width_km, flat_height_km=height_km)
    grid = planar_grid_for(cfg)
    coarse = climate_grid(grid, 80).grid
    assert min(coarse.w, coarse.h) >= min(MIN_SHORT_SIDE, grid.w, grid.h)
    world = build(cfg)
    assert world["world_shape"] == "flat"
    fields = np.load(os.path.join(cfg.out_dir, "flat_world.npz"))
    assert np.isfinite(fields["temperature_c"]).all()


@pytest.mark.parametrize(("edge", "expected"), [("sea", 2), ("walled", 2), ("ring", 3), ("wrap", 4)])
def test_candidate_coastline_counts_only_connected_terrain_cells(edge, expected):
    from world.flat_workshop import _coast_edges

    grid = PlanarGrid(4, 3, 10, edge=edge)
    land = np.zeros_like(grid.inside)
    land[0, 0] = True
    assert _coast_edges(grid, land) == expected
    grid.inside[0, 0] = False
    assert _coast_edges(grid, land) == 0


def test_workshop_settings_reach_candidate_and_build(monkeypatch):
    from studio_routes import flat_worlds, jobs
    from world import flat_workshop

    body = {"detail": "full", "seed": 9, "settings": {
        "flat_outline": "ellipse", "flat_sun": "twin", "craton_warp": .42,
        "max_orogeny_m": 8400, "stellar_irradiance_wm2": 800, "year_length_days": 500,
        "atmospheric_greenhouse_c": -5, "global_mean_precip_mm": 850,
        "civilisation": "authored", "realm_source": "authored", "generated_lore": "none",
        "generated_languages": False}}
    monkeypatch.setattr(flat_workshop, "candidate", lambda request: request)
    monkeypatch.setattr(jobs, "post_generate", lambda request, context: request)
    preview = flat_worlds.post_flat_world_candidate(body).body
    assert preview == flat_worlds.post_flat_world_build(body, {})
    assert preview["tier"] == "full" and preview["overrides"] == dict(body["settings"], world_shape="flat")
