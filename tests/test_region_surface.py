"""Surface and life on a region's nested steps (docs/region-worlds.md, phase
R3): classified at every simulated step, derived at the procedural ones."""

import io
import os
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import continent_generation as cg
from world import continent_tiles as ct
from world import continents as cn
from world import region_generation as rg
from world import region_maps as rm
from world import region_surface as rsf
from world import region_views as rv
from world.biomes import BIOME_INDEX, BIOME_NAMES, wetland_classes

EXTENT = {"kind": "centre", "lat": 2.0, "lon": 179.0, "width": 140, "height": 120}


@pytest.fixture
def small_levels(monkeypatch):
    monkeypatch.setattr(rm, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    monkeypatch.setattr(rm, "PHYSICS_FLOOR_KM", 3.0)
    cn._ANALYSES.clear()
    yield
    cn._ANALYSES.clear()


def _room():
    return {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1000 * 1024 ** 3,
            "memory_available_bytes": 32 * 1024 ** 3, "cpus": 4}


def _whole(world, rid, level, sf, names):
    fields, known = rg.rs.read_window(rg._step_tiles(str(world), rid, level, sf),
                                      (0, sf.frame.h, 0, sf.frame.w), names)
    return fields, known


def test_the_nearest_host_is_the_same_in_any_window():
    rng = np.random.default_rng(3)
    known = rng.random((40, 40)) < 0.08
    whole = rsf._nearest_index(known, 6)
    rows, cols = np.divmod(whole, 40)
    part = rsf._nearest_index(known[10:30, 5:35], 6)
    prow, pcol = np.divmod(part, 30)
    inner = (slice(6, 14), slice(6, 24))
    assert np.array_equal(prow[inner] + 10, rows[10:30, 5:35][inner])
    assert np.array_equal(pcol[inner] + 5, cols[10:30, 5:35][inner])
    # Every cell found a known one, or kept its own with none in reach.
    found = whole != np.arange(known.size).reshape(known.shape)
    assert known.ravel()[whole[found | known]].all()
    assert found.sum() + known.sum() > 0.9 * known.size


def test_every_step_of_a_region_has_its_surface(tmp_path, small_levels):
    from tests.test_continent_surface import _surface_world
    world = _surface_world(tmp_path)
    rid = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())["id"]
    record = rg.generate(str(world), rid, "high", workers=1, room=_room())
    assert record["surface"] == rsf.ALGORITHM
    plan = rm.plan_level(str(world), rm.read_spec(str(world), rid), "high")
    steps = plan["steps"]
    assert [sf.kind for sf in steps] == ["simulated", "simulated", "procedural"]
    for sf, entry in zip(steps, record["steps"]):
        if sf.kind == "simulated":
            for tile in entry["tiles"]:
                path = rsf.surface_path(str(world), rid, "high", sf.step, tile["id"])
                assert tile["surface_digest"] == cg.file_digest(path)
            assert entry["surface_detail"]["classified"]
        else:
            assert entry["surface_detail"]["derived"]
            assert not any(t.get("surface_digest") for t in entry["tiles"])
    assert record["measured"]["disk_bytes"] == sum(
        t["bytes"] + (t.get("water_bytes") or 0) + (t.get("surface_bytes") or 0)
        for s in record["steps"] for t in s["tiles"])

    # Each simulated step's biomes are its own classifier's, on the land a
    # temperate forest's climate grows; the realms and the farming origin
    # are the world's, carried down.
    names = ["biome_id", "canopy", "bio_realm", "farming_origin", "resource_primary_id",
             "soil_id", "land", "wild_crop_count"]
    shares = []
    for sf in steps[:2]:
        fields, known = _whole(world, rid, "high", sf, names)
        inland = known & fields["land"]
        assert inland.sum() > 200
        biome = fields["biome_id"][inland]
        assert (biome >= BIOME_INDEX["ice_cap"]).all()
        assert set(np.unique(fields["bio_realm"][inland]).tolist()) <= {0, 1}
        assert (fields["soil_id"][inland] > 0).all()
        assert (fields["soil_id"][known & ~fields["land"]] == 0).all()
        crops = inland & (fields["wild_crop_count"] > 0)
        assert (fields["farming_origin"][crops] == 2).all()
        shares.append({b: float(np.mean(biome == b)) for b in np.unique(biome).tolist()})
    for key in set(shares[0]) | set(shares[1]):
        assert abs(shares[0].get(key, 0.0) - shares[1].get(key, 0.0)) < 0.1, BIOME_NAMES[key]

    # The procedural step derives its surface when read: the simulated
    # cell's, with its own lakes, and the same in any window.
    finest = steps[-1]
    whole = rg.level_fields(str(world), rid, "high", ["biome_id", "canopy", "land", "lake",
                                                      "soil_id"], plan=plan)
    land = whole["land"]
    assert land.sum() > 1000
    lake = whole["lake"] & land
    assert (whole["biome_id"][lake] == BIOME_INDEX["lake"]).all()
    assert (whole["biome_id"][~land] < BIOME_INDEX["lake"]).all()
    assert (whole["soil_id"][~land] == 0).all()
    fine = whole["biome_id"][land & ~lake]
    above = shares[1]
    for key in set(np.unique(fine).tolist()) | set(above):
        assert abs(float(np.mean(fine == key)) - above.get(key, 0.0)) < 0.1, BIOME_NAMES[key]
    r0, r1, c0, c1 = finest.frame.h // 3, finest.frame.h // 3 + 37, 11, 60
    part = rg.level_fields(str(world), rid, "high", ["biome_id", "canopy"],
                           window=(r0, r1, c0, c1), plan=plan)
    assert np.array_equal(part["biome_id"], whole["biome_id"][r0:r1, c0:c1])
    assert np.allclose(part["canopy"], whole["canopy"][r0:r1, c0:c1])

    # The viewer offers the surface views, and they draw at every step.
    info = rv.describe(str(world), rid, "high")
    ids = {row["id"] for row in info["views"]}
    assert {"natural_colour", "biomes", "soils", "farming", "seismic_hazard"} <= ids
    assert info["catalog_views"]["natural_colour"]["view"] == "natural_colour"
    deepest = info["max_level"]
    for view in ("natural_colour", "biomes", "vegetation_types", "soils", "farming",
                 "seismic_hazard", "tsunami_exposure"):
        for z in (0, deepest):
            image = Image.open(io.BytesIO(rv.render_tile(str(world), rid, "high", view, z, 0, 0)))
            assert image.size == (rv.TILE_SIZE, rv.TILE_SIZE)
    # The inspector reads the same biome the derived field holds.
    rows, cols = np.nonzero(land & ~lake)
    k = len(rows) // 2
    row, col = int(rows[k]), int(cols[k])
    cell = rv.read_cell(str(world), rid, "high", (col + 0.5) / finest.frame.w,
                        (row + 0.5) / finest.frame.h)
    assert cell["biome"] == BIOME_NAMES[int(whole["biome_id"][row, col])]
    assert {"soil", "canopy", "farming_potential", "resource"} <= set(cell)

    # A build without the surface reads out of date; building again
    # classifies only the surface, keeping every ground and water archive.
    stamps = {(sf.step, t["id"]): os.stat(rg.tile_path(str(world), rid, "high", sf.step,
                                                       t["id"])).st_mtime_ns
              for sf in steps for t in sf.tiles}
    stored = dict(record)
    stored.pop("surface")
    from world.manifest import atomic_write_json
    atomic_write_json(rg.build_path(str(world), rid, "high"), stored)
    spec = rm.read_spec(str(world), rid)
    assert rg.level_status(str(world), spec, "high")["status"] == "out_of_date"
    lost = record["steps"][1]["tiles"][0]["id"]
    os.remove(rsf.surface_path(str(world), rid, "high", 1, lost))
    again = rg.generate(str(world), rid, "high", workers=1, room=_room())
    assert rg.level_status(str(world), spec, "high")["status"] == "generated"
    assert [[t.get("surface_digest") for t in s["tiles"]] for s in again["steps"]] == \
        [[t.get("surface_digest") for t in s["tiles"]] for s in record["steps"]]
    assert stamps == {(sf.step, t["id"]): os.stat(rg.tile_path(str(world), rid, "high", sf.step,
                                                               t["id"])).st_mtime_ns
                      for sf in steps for t in sf.tiles}


def test_a_procedural_steps_classes_run_between_the_simulated_cells():
    """A class read between the simulated cells' centres, over the fine
    ground, has edges off the simulated cells' sides; read the same in any
    window; and a cell whose four neighbours agree keeps its own class."""
    ratio = 16
    classes = np.ones((8, 8), dtype=np.int64)
    classes[:, 4:] = 2
    classes[2:4, 1:3] = 3
    heights = np.where(classes == 2, 120.0, 40.0)
    rows = np.arange(16, 112)
    cols = np.arange(16, 112)
    rng = np.random.default_rng(5)
    fine_z = ds_bilinear(heights, ratio)[16:112, 16:112] + rng.normal(0.0, 15.0, (96, 96))
    parent, _smooth = rsf._read_between(rows, cols, ratio, 7, classes, heights, fine_z, 0, 0)
    read = classes.ravel()[parent]
    # On the simulated cells' sides: what the old reading put all its edges on.
    v = read[:, 1:] != read[:, :-1]
    on = ((cols[1:]) % ratio) == 0
    assert v.sum() > 0 and v[:, on].sum() / v.sum() < 0.5
    # The same cells read in a smaller window.
    part, _ = rsf._read_between(rows[20:60], cols[30:70], ratio, 7, classes, heights,
                                fine_z[20:60, 30:70], 0, 0)
    assert np.array_equal(part, parent[20:60, 30:70])
    # Far inside a class it is that class.
    assert (read[60:90, 80:96] == 2).all()


def ds_bilinear(field, factor):
    from world import downscale as ds
    return ds._bilinear(np.asarray(field, dtype=float), factor)


def test_a_procedural_steps_class_edge_follows_the_climate_not_the_rows():
    """Two classes split where the simulated cells' temperature passes 11
    degrees, rising down the rows and a little across: by weight alone the
    edge is their staircase; by the climate read between them it is the
    climate's own line, nearer 11 degrees all along it."""
    ratio = 8
    rows_c, cols_c = np.mgrid[0:10, 0:10].astype(float)
    coarse_t = 8.0 + 0.5 * rows_c + 0.2 * cols_c
    classes = np.where(coarse_t < 11.0, 1, 2)
    heights = np.full(classes.shape, 50.0)
    rows = np.arange(8, 72)
    cols = np.arange(8, 72)
    fine_t = ds_bilinear(coarse_t, ratio)[8:72, 8:72]
    fine_z = np.full(fine_t.shape, 50.0)
    climate = {"temp": fine_t, "rain": np.full(fine_t.shape, 800.0),
               "land": np.ones(fine_t.shape, dtype=bool), "coarse_temp": coarse_t,
               "coarse_rain": np.full(classes.shape, 800.0),
               "coarse_land": np.ones(classes.shape, dtype=bool)}

    def off_line(parent):
        read = classes.ravel()[parent]
        edge = np.zeros(read.shape, dtype=bool)
        edge[:-1] |= read[:-1] != read[1:]
        edge[:, :-1] |= read[:, :-1] != read[:, 1:]
        return float(np.abs(fine_t[edge] - 11.0).mean())

    plain, _ = rsf._read_between(rows, cols, ratio, 7, classes, heights, fine_z, 0, 0)
    read, _ = rsf._read_between(rows, cols, ratio, 7, classes, heights, fine_z, 0, 0,
                                climate=climate)
    assert off_line(read) < 0.8 * off_line(plain)
    # The same cells read in a smaller window.
    small = {**climate, "temp": fine_t[20:60, 30:70], "rain": climate["rain"][20:60, 30:70],
             "land": climate["land"][20:60, 30:70]}
    part, _ = rsf._read_between(rows[20:60], cols[30:70], ratio, 7, classes, heights,
                                fine_z[20:60, 30:70], 0, 0, climate=small)
    assert np.array_equal(part, read[20:60, 30:70])


def _bog_case(cell_km=1.0, size=256):
    """Flat cool ground under a rain surplus read smoothly between world
    cells: the bog's own line runs straight down the middle."""
    x = (np.arange(size) + 0.5) * cell_km
    surplus = np.broadcast_to(1.5 + 2.4 * (0.5 - x / x.max()), (size, size)).copy()
    window = SimpleNamespace(x_km=x, y_km=-x, shape=(size, size))
    return window, surplus


def _bogs(window, moisture, patches, slope=5e-4):
    shape = window.shape
    grid = SimpleNamespace(cell_area_km2=1.0, smooth_km=lambda v, _km: v,
                           neighbors8=lambda v: np.stack([v] * 8))
    zero = np.zeros(shape, dtype=bool)
    hydro = SimpleNamespace(max_slope=np.full(shape, slope), lake=zero, salt_pan=zero,
                            is_river=zero)
    if patches is not None:
        hydro.peat_ground = patches
    climate = SimpleNamespace(temp_warmest=np.full(shape, 14.0))
    out = np.full(shape, BIOME_INDEX["temperate_forest"], dtype=np.int16)
    kinds, _why = wetland_classes(grid, out, np.ones(shape, bool), elev=np.full(shape, 50.0),
                                  climate=climate, hydro=hydro, aridity=np.full(shape, 1.5),
                                  moisture=moisture, sources=np.zeros(shape, np.int8))
    return kinds == BIOME_INDEX["bog"]


def test_a_region_maps_bog_breaks_up_along_the_worlds_line():
    window, moisture = _bog_case()
    peat = {"world_cell_km": 40.0, "seed": 7}
    plain = _bogs(window, moisture, None)
    assert (plain[:, 1:] != plain[:, :-1]).sum() == window.shape[0]
    for seed in range(8):
        patched = _bogs(window, moisture, rsf.peat_ground(window, {**peat, "seed": seed}))
        # Cell to cell along the world's straight line the bog now comes and
        # goes: its shore is many times the line's length.
        assert (patched[:, 1:] != patched[:, :-1]).sum() > 3 * window.shape[0]
        # Well inside the line it is still mostly bog, and well past it none.
        assert patched[:, :40].mean() > 0.6 and patched[:, -40:].mean() < 0.1


def test_peat_ground_is_the_planes_own_in_any_window_and_at_any_step():
    peat = {"world_cell_km": 40.0, "seed": 7}
    whole = SimpleNamespace(x_km=np.arange(-60, 60) + 0.5, y_km=60 - np.arange(120) - 0.5)
    part = SimpleNamespace(x_km=whole.x_km[30:70], y_km=whole.y_km[50:90])
    for a, b in zip(rsf.peat_ground(whole, peat), rsf.peat_ground(part, peat)):
        assert np.array_equal(a[50:90, 30:70], b)


def test_a_continents_finer_detail_keeps_its_bogs_and_its_stamp():
    # A continent is not a region map: its finer detail's tasks carry no
    # patches, and its stamp is the one its built levels already have.
    from world import continent_detail as cd
    assert rsf.CONTINENT_ALGORITHM == "region-surface-5" != rsf.ALGORITHM
    assert not issubclass(cd.ContinentLayout, rg.RegionLayout)


def test_a_region_maps_tundra_grows_no_trees(tmp_path, small_levels, monkeypatch):
    """The world's canopy reads the year's mean, so a land held near 4 °C all
    year stood in conifers under a card that said no tree would grow. Here
    the same mild world, its tundra line set above its warmest month."""
    from tests.test_continent_surface import _surface_world
    from world import biomes
    lines = biomes.biome_lines
    canopies = []
    for name, line in (("mild", 10.0), ("cold", 60.0)):
        (tmp_path / name).mkdir()
        world = _surface_world(tmp_path / name)
        monkeypatch.setattr(biomes, "biome_lines", lambda cfg, at=line: {**lines(cfg), "tundra": at})
        rid = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())["id"]
        rg.generate(str(world), rid, "high", workers=1, room=_room())
        sf = rm.plan_level(str(world), rm.read_spec(str(world), rid), "high")["steps"][1]
        fields, known = _whole(world, rid, "high", sf, ["canopy", "land"])
        canopies.append(fields["canopy"][known & fields["land"]])
    assert np.median(canopies[0]) > 0.1
    assert canopies[1].max() == 0.0
