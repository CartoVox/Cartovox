"""RD49: a ring built from a saved globe reads the globe at the ring's own detail along its belt."""
import json

import numpy as np
import pytest

from world import paths, ring_globe_detail as detail, ringworld
from world.config import PlanetConfig
from world.planar_grid import PlanarGrid


@pytest.fixture
def worlds(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "worlds_root", lambda: tmp_path)
    return tmp_path


def save_globe(worlds, elevation, *, name="source", **config):
    folder = worlds / name
    folder.mkdir()
    elevation = np.asarray(elevation, dtype=float)
    np.savez_compressed(folder / "world_data.npz", elevation=elevation, land=elevation > 0)
    (folder / "world_config.json").write_text(json.dumps({"world_shape": "globe", "seed": 5, **config}))
    return folder


def config(**settings):
    return PlanetConfig(**ringworld.settings({"ring_globe": "source", **settings}))


def test_scale_follows_the_ring_cells_against_the_saved_cells():
    cfg = config()
    assert detail.wanted_scale(PlanarGrid(720, 60, 50, edge="ring"), cfg, (360, 720)) == 1
    assert detail.wanted_scale(PlanarGrid(1440, 60, 50, edge="ring"), cfg, (360, 720)) == 2
    assert detail.wanted_scale(PlanarGrid(2500, 400, 50, edge="ring"), cfg, (360, 720)) == 4
    assert detail.wanted_scale(PlanarGrid(9000, 400, 50, edge="ring"), cfg, (360, 720)) == 8
    # Capped at 8x and by the finer grid's size.
    assert detail.wanted_scale(PlanarGrid(40000, 400, 5, edge="ring"), cfg, (360, 720)) == 8
    assert detail.wanted_scale(PlanarGrid(40000, 400, 5, edge="ring"), cfg, (1440, 2880)) == 2


def test_upsample_reads_like_the_ring_and_closes_the_seam():
    rng = np.random.default_rng(3)
    field = rng.normal(size=(6, 12)).astype(np.float32)
    fine = detail.upsample(field, 4)
    from world.map_tiles import _sample_points
    ys, xs = np.indices(fine.shape)
    expected = _sample_points(field, (xs + 0.5) / 4 - 0.5, (ys + 0.5) / 4 - 0.5)
    np.testing.assert_allclose(fine, expected, atol=1e-5)
    # The first and last fine columns sit either side of the seam.
    assert np.abs(fine[:, 0] - fine[:, -1]).max() < np.abs(np.diff(field, axis=1)).max()


def test_belt_covers_every_cell_the_ring_reads():
    grid = PlanarGrid(400, 40, 50, edge="ring")
    cfg = config(ring_inclination_deg=63, ring_node_deg=-40)
    band = detail.belt_cells(grid, cfg, (90, 180))
    lon, lat = ringworld.globe_coordinates(grid, cfg)
    x = np.floor((lon / (2 * np.pi) + 0.5) * 180).astype(int) % 180
    y = np.clip(np.floor((0.5 - lat / np.pi) * 90).astype(int), 0, 89)
    assert band[y, x].all()
    assert 0.05 < band.mean() < 0.6


def earth_like(worlds, monkeypatch, *, strait=True):
    """A 36 x 72 saved 'Real Earth' whose ETOPO is the same ground at 4x,
    with a strait half a saved cell wide that the saved cells cannot show,
    and an inland basin below sea level the globe holds as land."""
    rows, cols = np.indices((144, 288))
    fine = np.where((cols > 100) & (cols < 200) & (rows > 30) & (rows < 110), 400.0, -2000.0)
    if strait:
        fine[30:111, 149:151] = -30.0
    fine[61:63, 121:123] = -40.0
    coarse = fine.reshape(36, 4, 72, 4).mean(axis=(1, 3))
    coarse = np.where(coarse > 0, np.maximum(coarse, 0.5), np.minimum(coarse, -0.5))
    monkeypatch.setattr(detail, "etopo", lambda: fine.astype(np.float32))
    save_globe(worlds, coarse, real_earth="generated")
    return fine


def ring_along_strait():
    # A meridian ring (inclination 90) along the strait, between its two fine columns.
    return config(ring_inclination_deg=90, ring_node_deg=-180 + 150 * 360 / 288)


def test_real_earth_rings_read_the_observed_quarter_degree(worlds, monkeypatch, tmp_path):
    earth_like(worlds, monkeypatch)
    grid = PlanarGrid(288, 16, 50, edge="ring")
    cfg = ring_along_strait()
    before, _ = ringworld.globe_floor(grid, cfg)
    destination = tmp_path / "ring"
    destination.mkdir()
    detail.detailed(ringworld.read_globe_source(cfg, destination), grid, cfg, destination)
    after, _ = ringworld.globe_floor(grid, cfg, destination)
    middle = grid.h // 2
    # The saved cells average the one-cell strait away; the finer source keeps it.
    lat = np.degrees(ringworld.globe_coordinates(grid, cfg)[1][middle])
    land = (before[middle] > 0) & (np.abs(lat) < 25)
    assert land.sum() > 30
    assert (after[middle][land] < 0).all()
    with np.load(destination / detail.DETAIL_FILE) as kept:
        assert int(kept["scale"]) == 4 and str(kept["kind"]) == "observed"


def test_observed_heights_keep_the_globes_inland_land_and_its_coasts(worlds, monkeypatch):
    fine = earth_like(worlds, monkeypatch, strait=False)
    coarse = np.load(worlds / "source" / "world_data.npz")["elevation"].astype(np.float32)
    band = np.ones(coarse.shape, bool)
    heights = detail.observed(coarse, band, 4)
    # The basin below sea level stays the land the globe made it.
    assert (heights[61:63, 121:123] > 0).all()
    # Everywhere else land and sea are the finer survey's at the globe's sea level.
    outside = np.ones(fine.shape, bool)
    outside[61:63, 121:123] = False
    np.testing.assert_array_equal((heights > 0)[outside], (fine > 0)[outside])
    # Off the belt the plain reading of the saved cells.
    off = detail.observed(coarse, np.zeros_like(band), 4)
    np.testing.assert_array_equal(off, detail.upsample(coarse, 4))


def simulated(worlds):
    rows, cols = np.indices((36, 72))
    lat = 90 - (rows + 0.5) * 5
    lon = -180 + (cols + 0.5) * 5
    ground = (1800 * np.sin(np.radians(lon) * 2) * np.cos(np.radians(lat))
              + 600 * np.cos(np.radians(lat) * 3) - 300)
    save_globe(worlds, ground)
    return ground


def test_simulated_globes_are_resimulated_along_the_belt(worlds, tmp_path):
    ground = simulated(worlds)
    grid = PlanarGrid(300, 24, 50, edge="ring")
    cfg = config(ring_inclination_deg=35, ring_node_deg=20)
    source = ringworld.read_globe_source(cfg)
    destination = tmp_path / "ring"
    destination.mkdir()
    made = detail.detailed(source, grid, cfg, destination)
    assert made.fine_kind == "resimulated" and made.fine.shape == (144, 288)
    band = np.load(destination / detail.DETAIL_FILE)["band"]
    fine = made.fine
    # The belt has relief the saved cells do not; off it, the plain reading.
    plain = detail.upsample(source.elevation, 4)
    on = np.repeat(np.repeat(band, 4, 0), 4, 1)
    assert np.abs(fine - plain)[on].max() > 1.0
    np.testing.assert_array_equal(fine[~on], plain[~on])
    # Every saved cell well inside the belt keeps about its mean height and
    # a cell whose neighbours are all land stays land.
    inner = band & np.roll(band, 2, 1) & np.roll(band, -2, 1)
    inner[:2] = inner[-2:] = False
    means = fine.reshape(36, 4, 72, 4).mean(axis=(1, 3))
    held = source.elevation
    assert np.median(np.abs(means - held)[inner]) < 0.05 * np.abs(ground).max()
    from world.regional_refinement_geometry import _neighbourhood
    interior = _neighbourhood(held > 0, np.min).astype(bool) & inner
    assert (fine.reshape(36, 4, 72, 4).min(axis=(1, 3))[interior] > 0).all()


def test_ring_detail_is_reproducible_and_survives_its_source(worlds, tmp_path):
    simulated(worlds)
    grid = PlanarGrid(300, 24, 50, edge="ring")
    cfg = config(ring_inclination_deg=35, ring_node_deg=20)
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    for folder in (first, second):
        detail.detailed(ringworld.read_globe_source(cfg, folder), grid, cfg, folder)
    one = ringworld.globe_floor(grid, cfg, first)[0]
    two = ringworld.globe_floor(grid, cfg, second)[0]
    assert np.abs(one - ringworld.globe_floor(grid, cfg)[0]).max() > 1.0
    np.testing.assert_array_equal(one, two)
    # The seam closes: the ring's first and last columns are neighbours.
    step = np.abs(np.diff(one, axis=1)).max()
    assert np.abs(one[:, 0] - one[:, -1]).max() <= step
    # A rebuild reads its kept ground with the source globe gone.
    import shutil
    shutil.rmtree(worlds / "source")
    np.testing.assert_array_equal(ringworld.globe_floor(grid, cfg, first)[0], one)


def test_coarse_rings_and_previews_read_the_saved_cells(worlds, tmp_path):
    simulated(worlds)
    cfg = config(ring_inclination_deg=35, ring_node_deg=20)
    coarse = PlanarGrid(72, 8, 50, edge="ring")
    destination = tmp_path / "ring"
    destination.mkdir()
    source = ringworld.read_globe_source(cfg, destination)
    assert detail.detailed(source, coarse, cfg, destination) is source
    np.testing.assert_array_equal(ringworld.globe_floor(coarse, cfg, destination)[0],
                                  ringworld.globe_floor(coarse, cfg)[0])
    assert not (destination / detail.DETAIL_FILE).exists()
    # A reader of a built ring never makes the detail, only reads it.
    fine = PlanarGrid(300, 24, 50, edge="ring")
    assert detail.detailed(source, fine, cfg, destination, make=False) is source
    assert not (destination / detail.DETAIL_FILE).exists()


@pytest.mark.parametrize("bends", [[], [9.25, 0, -3, 0, 1, 0]], ids=["circle", "bent"])
def test_a_ring_build_reads_its_belt_finer_and_rebuilds_the_same_without_its_globe(worlds, tmp_path, bends):
    import dataclasses
    import shutil
    from world import flat_world
    from world.config import load_saved_config
    simulated(worlds)
    directory = tmp_path / "ring"
    cfg = dataclasses.replace(config(ring_inclination_deg=35, ring_node_deg=20, civilisation="none",
                                     ring_path_offsets=bends),
                              width=180, height=90, out_dir=str(directory))
    lines = []
    flat_world.build(cfg, log_callback=lines.append)
    assert any("globe read along the belt" in line and "resimulated" in line for line in lines)
    with np.load(directory / detail.DETAIL_FILE) as kept:
        assert int(kept["scale"]) == 4
    with np.load(directory / "world_data.npz") as data:
        first = data["elevation"].copy()
    saved, _ = load_saved_config(json.loads((directory / "world_config.json").read_text()))
    assert saved.ring_path_offsets == bends
    shutil.rmtree(worlds / "source")
    flat_world.build(saved)
    with np.load(directory / "world_data.npz") as data:
        np.testing.assert_array_equal(data["elevation"], first)


def test_trusted_real_earth_coasts_follow_the_measured_coast_bitmap(worlds, monkeypatch):
    fine = earth_like(worlds, monkeypatch, strait=False)
    coarse = np.load(worlds / "source" / "world_data.npz")["elevation"].astype(np.float32)
    measured = fine > 0
    measured[20, 240] = True            # an islet the survey's quarter degree misses
    measured[31:110, 170] = False       # a channel across the land, sea to sea
    monkeypatch.setattr(detail, "coast_share",
                        lambda shape, cells: measured.reshape(-1)[cells].astype(np.float32))
    trusted = np.ones(coarse.shape, bool)
    trusted[:, :20] = False             # the Antarctic ice front, or sculpted ground
    measured[100, 10] = True            # ... where the bitmap is not read
    heights = detail.observed(coarse, np.ones(coarse.shape, bool), 4, trusted)
    assert heights[20, 240] >= 5.0 and (heights[31:110, 170] <= -30.0).all()
    assert heights[100, 10] < 0
    # The inland basin is still the globe's land.
    assert (heights[61:63, 121:123] > 0).all()
    untrusted = detail.observed(coarse, np.ones(coarse.shape, bool), 4)
    assert untrusted[20, 240] < 0 and (untrusted[31:110, 170] > 0).all()


def test_a_globe_edited_after_the_snapshot_is_not_mixed_into_the_ring(worlds, tmp_path):
    ground = simulated(worlds)
    grid = PlanarGrid(300, 24, 50, edge="ring")
    cfg = config(ring_inclination_deg=35, ring_node_deg=20)
    destination = tmp_path / "ring"
    destination.mkdir()
    first = detail.detailed(ringworld.read_globe_source(cfg, destination), grid, cfg, destination)
    np.savez_compressed(worlds / "source" / "world_data.npz", elevation=ground + 900, land=ground + 900 > 0)
    moved = config(ring_inclination_deg=70, ring_node_deg=-60)
    again = detail.detailed(ringworld.read_globe_source(moved, destination), grid, moved, destination)
    # The snapshot still holds the old globe; the kept belt is read as it is.
    np.testing.assert_array_equal(again.fine, first.fine)


class FakePack:
    """A Real Earth height pack (world/earth_heights.py ``Pack``) holding
    one height everywhere."""
    samples = 120

    def __init__(self, identity, height):
        self.identity, self.height = identity, height

    def values(self, rows, columns):
        rows = np.asarray(rows)
        return np.full(rows.shape, self.height, np.float32), np.ones(rows.shape, bool)


def test_a_ring_reads_an_installed_height_pack_and_keeps_which(worlds, monkeypatch, tmp_path):
    from world import earth_heights
    earth_like(worlds, monkeypatch)
    grid = PlanarGrid(288, 16, 50, edge="ring")
    cfg = ring_along_strait()
    destination = tmp_path / "ring"
    destination.mkdir()
    installed = {"pack": None}
    monkeypatch.setattr(earth_heights, "finest", lambda: installed["pack"])
    # The synthetic globe's cells are coarse; a real ring's are finer than
    # the shipped quarter degree before a pack is read.
    monkeypatch.setattr(detail, "pack_wanted", lambda shape, pack: pack is not None)
    path = destination / detail.DETAIL_FILE

    detail.detailed(ringworld.read_globe_source(cfg, destination), grid, cfg, destination)
    with np.load(path) as kept:
        assert "heights" not in kept.files   # no pack: the kept file is as before
    plain = path.read_bytes()

    installed["pack"] = FakePack("earth-heights-30s:aaaa", 1234.0)
    made = detail.detailed(ringworld.read_globe_source(cfg, destination), grid, cfg, destination)
    with np.load(path) as kept:
        assert str(kept["heights"]) == "earth-heights-30s:aaaa"
        band = detail._expand(kept["band"], int(kept["scale"]))
    assert np.isclose(made.fine[band], 1234.0).mean() > 0.9
    with_pack = path.read_bytes()
    assert with_pack != plain

    # The same pack again: the kept belt is read back, not derived again.
    detail.detailed(ringworld.read_globe_source(cfg, destination), grid, cfg, destination)
    assert path.read_bytes() == with_pack
    # Removing the pack keeps the ground the ring was built on.
    installed["pack"] = None
    again = detail.detailed(ringworld.read_globe_source(cfg, destination), grid, cfg, destination)
    assert path.read_bytes() == with_pack and np.array_equal(again.fine, made.fine)
    # Another pack installed: derived again from it.
    installed["pack"] = FakePack("earth-heights-2m:bbbb", 777.0)
    detail.detailed(ringworld.read_globe_source(cfg, destination), grid, cfg, destination)
    with np.load(path) as kept:
        assert str(kept["heights"]) == "earth-heights-2m:bbbb"
