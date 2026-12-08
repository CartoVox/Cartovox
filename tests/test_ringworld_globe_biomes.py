import dataclasses
import json

import numpy as np
import pytest

from world import flat_climate, flat_library, paths, ringworld
from world.biomes import BIOME_INDEX as B
from world.config import PlanetConfig
from world.planar_grid import PlanarGrid


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "worlds_root", lambda: tmp_path)
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "world_config.json").write_text(json.dumps({"world_shape": "globe", "custom_biomes": [
        {"id": "custom_1", "name": "Golden sand", "kind": "desert", "colour": "#d9ae26"}]}))
    return folder / "world_data.npz"


def config(**settings):
    return PlanetConfig(**ringworld.settings({"ring_globe": "source", "ring_globe_biomes": True, **settings}))


@pytest.mark.parametrize("mode", ["great_circle", "full_wrap"])
def test_biome_pixels_follow_heights_and_wrap_at_the_same_seam(source, mode):
    grid = PlanarGrid(64, 12, 250, edge="ring")
    rows, cols = np.indices((32, 64))
    ids = 5 + (3 * rows + cols) % 26
    np.savez_compressed(source, elevation=ids * 100, biome_id=ids)
    cfg = config(ring_globe_mode=mode, ring_inclination_deg=78, ring_node_deg=155)
    heights, sampled = ringworld.globe_floor(grid, cfg)
    lon, lat = ringworld.globe_coordinates(grid, cfg)
    nearest_row = np.floor((0.5 - lat / np.pi) * 32).astype(int).clip(0, 31)
    nearest_col = np.floor((0.5 + lon / (2 * np.pi)) * 64).astype(int) % 64
    assert np.array_equal(sampled, ids[nearest_row, nearest_col])
    shifted, shifted_ids = ringworld.globe_floor(grid, dataclasses.replace(cfg, ring_globe_phase_deg=90))
    np.testing.assert_allclose(shifted, np.roll(heights, -16, axis=1), atol=1e-8)
    np.testing.assert_array_equal(shifted_ids, np.roll(sampled, -16, axis=1))


def test_source_snapshot_bounds_custom_slots_and_water(source, tmp_path):
    grid = PlanarGrid(12, 6, 500, edge="ring")
    row = [B["ice_cap"], B["built_ground"], -1, 65546, B["custom_1"], B["custom_2"],
           B["ocean"], B["lake"], B["salt_pan"], B["reef"], B["alpine"], B["taiga"]]
    ids = np.tile(row, (6, 1))
    land = np.ones(ids.shape, bool)
    land[:, -1] = False
    lake = np.zeros_like(land)
    lake[:, -2] = True
    np.savez_compressed(source, elevation=ids + 90000, land=land, lake=lake, biome_id=ids)
    cfg = config(ring_globe_mode="full_wrap")
    destination = tmp_path / "ring"
    destination.mkdir()
    heights, sampled = ringworld.globe_floor(grid, cfg, destination)
    expected = [B["ice_cap"], B["built_ground"], -1, -1, B["custom_1"], -1,
                -1, -1, B["salt_pan"], -1, -1, -1]
    np.testing.assert_array_equal(sampled, np.tile(expected, (6, 1)))
    with np.load(destination / "ring-globe-source.npz", allow_pickle=False) as snapshot:
        np.testing.assert_array_equal(snapshot["biome_id"], ids)
    source.unlink()
    rebuilt = ringworld.globe_floor(grid, cfg, destination)
    for before, after in zip((heights, sampled), rebuilt):
        np.testing.assert_array_equal(before, after)


def test_height_only_snapshot_remains_authoritative_and_explains_missing_biomes(source, tmp_path):
    grid = PlanarGrid(16, 4, 500, edge="ring")
    heights = np.arange(64).reshape(4, 16) + 1
    destination = tmp_path / "ring"
    destination.mkdir()
    np.savez_compressed(destination / "ring-globe-source.npz", source_id="source", elevation=heights)
    np.savez_compressed(source, elevation=-heights, biome_id=heights)
    cfg = config(ring_globe_mode="full_wrap", ring_globe_biomes=False)
    sampled, ids = ringworld.globe_floor(grid, cfg, destination)
    np.testing.assert_allclose(sampled, heights)
    assert ids is None
    with pytest.raises(ValueError, match="snapshot contains only heights"):
        ringworld.globe_floor(grid, config(), destination)


@pytest.mark.parametrize("biomes", [None, np.ones((1, 1), int), np.ones((4, 16), float)])
def test_missing_or_malformed_source_ids_only_affect_opt_in(source, biomes):
    grid = PlanarGrid(16, 4, 500, edge="ring")
    np.savez_compressed(source, elevation=np.ones((4, 16)), **({"biome_id": biomes} if biomes is not None else {}))
    assert ringworld.globe_floor(grid, config(ring_globe_biomes=False))[1] is None
    with pytest.raises(ValueError, match="no usable biome map"):
        ringworld.globe_floor(grid, config())


@pytest.mark.parametrize("holder,wall_rows", [("walls", 2), ("field", 0), ("dome", 2), ("terraces", 4)])
def test_finished_ring_masks_take_priority(holder, wall_rows):
    grid = PlanarGrid(160, 50, 40, edge="ring")
    cfg = config(ring_air_holder=holder)
    ids = np.full((grid.h, grid.w), B["taiga"])
    biome = np.full_like(ids, B["tundra"])
    land = np.ones_like(ids, bool)
    lake = np.zeros_like(land)
    land[3, :7] = False
    lake[4, :5] = True
    biome[~land] = B["ocean"]
    biome[lake] = B["lake"]
    ids[2, :3] = [-1, len(B), 2**20]
    before = biome.copy()
    flat_climate.inherit_land_biomes(grid, cfg, biome, ids, land, lake)
    take = land & ~lake & (ids == B["taiga"])
    if wall_rows:
        take[:wall_rows] = take[-wall_rows:] = False
    np.testing.assert_array_equal(biome, np.where(take, ids, before))


@pytest.mark.parametrize("coasts", ["exact", "adjusted"])
def test_variant_keeps_coasts_and_opt_in(tmp_path, coasts):
    cfg = config(ring_globe_land_mode=coasts)
    assert cfg.ring_globe_land_mode == coasts + "_biomes"
    (tmp_path / "world_config.json").write_text(json.dumps(dataclasses.asdict(cfg)))
    (tmp_path / "flat_world.json").write_text(json.dumps({"edge": "ring", "seed": 761}))
    saved = flat_library.record(str(tmp_path))["workshop"]["settings"]
    assert saved["ring_globe_biomes"] is True and saved["ring_globe_land_mode"] == coasts
    assert ringworld.settings(saved)["ring_globe_land_mode"] == cfg.ring_globe_land_mode
    with pytest.raises(ValueError):
        ringworld.settings({"ring_globe": "source", "ring_globe_biomes": "true"})
    with pytest.raises(ValueError):
        ringworld.settings({"ring_globe_biomes": True})


def test_built_ring_keeps_custom_biome_ids_names_and_colours_without_source(source, tmp_path):
    from world import flat_world
    from world.config import load_saved_config
    from world.custom_biomes import current, installed
    from PIL import Image
    grid = np.indices((24, 48))
    ids = np.full((24, 48), B["custom_1"], dtype=np.int16)
    heights = np.where(grid[1] < 32, 250, -500)
    np.savez_compressed(source, elevation=heights, biome_id=ids)
    directory = tmp_path / "ring"
    cfg = dataclasses.replace(config(ring_air_holder="field", ring_rim_sea_percent=0,
                                     ring_globe_mode="full_wrap", civilisation="none"),
                              width=180, height=90, out_dir=str(directory))
    previous_table = current()
    flat_world.build(cfg)
    with np.load(directory / "world_data.npz") as data:
        first = data["biome_id"]
        assert np.all(first[data["land"] & ~data["lake"]] == B["custom_1"])
        assert np.any(first != B["custom_1"])
    first_image = np.array(Image.open(directory / "02_biomes.png"))
    assert (first_image[..., 0].astype(float) > 2.0 * first_image[..., 2]).any()
    assert current() is previous_table
    with installed(()):
        saved, _ = load_saved_config(json.loads((directory / "world_config.json").read_text()))
    assert saved.custom_biomes[0]["name"] == "Golden sand"
    assert saved.custom_biomes[0]["colour"] == "#d9ae26"
    source.unlink()
    flat_world.build(saved)
    with np.load(directory / "world_data.npz") as data:
        np.testing.assert_array_equal(data["biome_id"], first)
    np.testing.assert_array_equal(np.array(Image.open(directory / "02_biomes.png")), first_image)


@pytest.mark.parametrize("mode", ["great_circle", "full_wrap"])
def test_candidate_image_matches_the_build_terrain_at_authored_dimensions(source, mode):
    import base64
    import io
    from PIL import Image
    from studio_routes.flat_worlds import generate_body
    from world import flat_tectonics, flat_world
    from world.composition import compose
    from world.generation_quality import enforce_studio_quality
    from world.planar_grid import planar_grid_for
    rows, cols = np.indices((36, 72))
    elevation = 600 * np.sin(cols / 7.0 + rows / 10.0)
    np.savez_compressed(source, elevation=elevation, land=elevation > 0,
                        biome_id=np.where(elevation > 0, B["taiga"], B["ocean"]))
    request = generate_body({"kind": "ringworld", "detail": "sketch", "seed": 761, "settings": {
        "flat_width_km": 7200, "flat_height_km": 900, "ring_globe": "source", "ring_globe_biomes": True,
        "ring_globe_mode": mode, "ring_globe_land_mode": "adjusted", "ring_node_deg": 155,
        "ring_inclination_deg": 60, "ring_globe_phase_deg": -95, "ring_spill_mountains": True}})
    candidate = ringworld.candidate(request)
    cfg = compose(None, None, request["overrides"], preset=request["preset"])["config"]
    cfg, _ = enforce_studio_quality(dataclasses.replace(cfg, seed=request["seed"]), tier=request["tier"])
    grid = planar_grid_for(cfg)
    terrain = flat_tectonics.build(grid, cfg, np.random.default_rng(cfg.seed))
    expected = flat_world.live_picture(grid, "relief", {"land": terrain.land, "elevation": terrain.elevation})
    expected.thumbnail((2048, 2048))
    actual = Image.open(io.BytesIO(base64.b64decode(candidate["image"].split(",", 1)[1])))
    np.testing.assert_array_equal(np.asarray(actual), np.asarray(expected))
