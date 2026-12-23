"""Built islands: one Sculpt record for manmade stone ground.

A tester asked how to "sculpt a manmade stone island instead of land". The
Built island tool writes one record (``mode: "built_island"``) that compiles
to pieces the pipeline already has (world/built_islands.py): a hard-edged
filled polygon at the platform's height, held by the terrain protection,
sealed for the hydrology, and its own biome class. These tests hold each
piece and then the whole of it through a real rebuild.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

from world import built_islands as bi
from world.config import CONFIG
from world.override import apply_elevation_nudges
from world.sphere import Grid
from world.terrain_protection import TerrainProtection

SQUARE = [{"lat": -4.0, "lon": -24.0}, {"lat": -4.0, "lon": -16.0},
          {"lat": 4.0, "lon": -16.0}, {"lat": 4.0, "lon": -24.0}]


def _island(**extra):
    return dict({"id": "edit_builtunit01", "mode": "built_island",
                 "polygon": [dict(point) for point in SQUARE]}, **extra)


def _sea(grid, depth=-3200.0):
    return np.full((grid.h, grid.w), depth, dtype=np.float64)


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------

def test_the_platform_stands_at_its_height_behind_a_sheer_wall():
    grid = Grid(360, 180, 6371.0)
    sea = _sea(grid)
    out = apply_elevation_nudges(grid, sea.copy(), [_island()])
    inside = bi.island_mask(grid, _island())
    assert inside.sum() == 64                      # 8 x 8 one-degree cells
    assert bi.DEFAULT_HEIGHT_M == 4.0
    assert np.all(out[inside] == 4.0)
    # The sea floor around it is left alone: the drop is one cell, no beach.
    assert np.array_equal(out[~inside], sea[~inside])
    ring = np.roll(inside, 1, axis=1) | np.roll(inside, -1, axis=1)
    ring[1:] |= inside[:-1]
    ring[:-1] |= inside[1:]
    ring &= ~inside
    assert ring.any() and np.all(out[ring] == -3200.0)


def test_a_height_can_be_set_and_is_checked():
    grid = Grid(180, 90, 6371.0)
    out = apply_elevation_nudges(grid, _sea(grid), [_island(height_m=12.0)])
    assert np.all(out[bi.island_mask(grid, _island())] == 12.0)
    for bad in (0.0, 0.5, 121.0, float("nan"), "high"):
        with pytest.raises(ValueError):
            bi.validate(_island(height_m=bad))
    with pytest.raises(ValueError):
        bi.validate(_island(polygon=SQUARE[:2]))


def test_it_compiles_to_an_ordinary_filled_polygon_stroke():
    stroke = bi.ground_stroke(_island(height_m=7.0))
    assert stroke["mode"] == "stroke" and stroke["tool"] == "flatten"
    assert stroke["fill"] == "polygon" and stroke["polygon_falloff"] == "hard"
    assert stroke["target_m"] == 7.0 and stroke["strength"] == 1.0
    from world.sculpt_stroke import validate_stroke
    validate_stroke(stroke)


def test_later_and_earlier_brushes_cannot_move_it():
    grid = Grid(180, 90, 6371.0)
    sea = _sea(grid)
    peak = {"mode": "delta", "lat": 0.0, "lon": -20.0, "radius_km": 1500.0, "delta_m": 2500.0}
    out = apply_elevation_nudges(grid, sea.copy(), [peak, _island(), dict(peak, delta_m=-4000.0)])
    inside = bi.island_mask(grid, _island())
    assert np.all(out[inside] == 4.0)
    assert not np.allclose(out[~inside], sea[~inside])


def test_it_joins_the_terrain_protection_at_its_own_height(tmp_path):
    grid = Grid(180, 90, 6371.0)
    sea = _sea(grid)
    held = TerrainProtection.from_elevation(grid, sea, [_island(height_m=5.0)])
    inside = bi.island_mask(grid, _island())
    assert np.array_equal(held.mask, inside) and np.all(held.values == 5.0)
    # A rebuild reads it without a saved world or snapshot to hold it by.
    rebuilt = TerrainProtection.from_world(grid, str(tmp_path), [_island(height_m=5.0)])
    assert np.array_equal(rebuilt.mask, inside) and np.all(rebuilt.values == 5.0)
    # A disabled island holds nothing, and a world without one is untouched.
    assert TerrainProtection.from_elevation(grid, sea, [_island(enabled=False)]) is None
    assert TerrainProtection.from_world(grid, str(tmp_path), []) is None


def test_coastal_erosion_never_wears_it():
    from world import coastal_erosion as ce
    grid = Grid(720, 360, CONFIG.radius_km)
    elev = _sea(grid)
    island = _island(polygon=[{"lat": 40.0, "lon": -10.0}, {"lat": 40.0, "lon": 10.0},
                              {"lat": 50.0, "lon": 10.0}, {"lat": 50.0, "lon": -10.0}])
    inside = bi.island_mask(grid, island)
    elev[inside] = 4.0
    cfg = dataclasses.replace(CONFIG, seed=4242, width=720, height=360, coastal_erosion=2.0)

    def tec(e):
        return SimpleNamespace(elevation=e, land=e > 0.0, btype=np.zeros(e.shape, dtype=np.int8),
                               b_intensity=np.zeros(e.shape),
                               active_margin_km=np.full(e.shape, 5000.0),
                               igneous_province_intensity=np.zeros(e.shape))

    worn, report = ce.apply_coastal_erosion(cfg, grid, elev.copy(), tec(elev.copy()))
    assert report and not np.array_equal(worn[inside], elev[inside]), \
        "without its protection the waves would cut the platform back"
    held = TerrainProtection.from_elevation(grid, elev, [island])
    kept, _report = ce.apply_coastal_erosion(
        cfg, grid, elev.copy(), tec(elev.copy()),
        terrain_protection=ce.held_ground(cfg, elev, None, held))
    assert np.array_equal(kept[inside], elev[inside])


def test_built_ground_is_sealed_paved_and_treeless():
    grid = Grid(180, 90, 6371.0)
    assert bi.sealed_ground(grid, [], []) is None
    assert bi.built_mask(grid, [{"mode": "delta"}]) is None
    sealed = bi.sealed_ground(grid, [], [_island()])
    assert np.array_equal(sealed, bi.island_mask(grid, _island()))
    from world.biomes import BIOME_INDEX
    land = np.ones((grid.h, grid.w), dtype=bool)
    biome = np.full(land.shape, BIOME_INDEX["temperate_forest"], dtype=np.int16)
    canopy = np.full(land.shape, 0.8)
    biome2, canopy2 = bi.apply_biome(biome, canopy, land, sealed)
    assert np.all(biome2[sealed] == BIOME_INDEX["built_ground"])
    assert np.all(canopy2[sealed] == 0.0)
    assert np.array_equal(biome2[~sealed], biome[~sealed])
    assert bi.apply_biome(biome, canopy, land, None) == (biome, canopy)


def test_the_new_class_is_appended_and_painted_everywhere():
    from world.biomes import BIOMES, BIOME_INDEX
    from world.atlas import _ATLAS_PAINT, _PARCHMENT_PAINT
    from world.vegetation_types import VEGETATION_BY_KEY
    # The last generated class; only an author's own biome slots follow it.
    built = BIOME_INDEX["built_ground"]
    assert BIOMES[built][1] == "Built ground"
    assert all(key.startswith("custom_") for key, _name, _rgb in BIOMES[built + 1:])
    assert BIOME_INDEX["montane_grassland"] == built - 1   # nothing renumbered
    assert "Built ground" in _ATLAS_PAINT and "Built ground" in _PARCHMENT_PAINT
    assert VEGETATION_BY_KEY["built"][1] == "Built ground"


# ---------------------------------------------------------------------------
# Through a real rebuild
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def rebuilt(tmp_path_factory):
    root = tmp_path_factory.mktemp("built-islands")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.override import resimulate_with_overrides
        base = root / "base"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=192, height=96, out_dir=str(base), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        with np.load(base / "world_data.npz") as saved:
            land = saved["land"].astype(bool)
        h, w = land.shape
        # Open sea: the cell farthest from land, away from the poles.
        far = np.zeros(land.shape)
        grow = land.copy()
        for step in range(1, 30):
            wider = grow | np.roll(grow, 1, 1) | np.roll(grow, -1, 1)
            wider[1:] |= grow[:-1]
            wider[:-1] |= grow[1:]
            far[~wider] = step
            grow = wider
        lat_rows = 90.0 - (np.arange(h) + 0.5) * 180.0 / h
        score = np.where((np.abs(lat_rows)[:, None] < 45) & ~land, far, -1)
        row, col = np.unravel_index(int(np.argmax(score)), score.shape)
        lat, lon = float(lat_rows[row]), -180.0 + (col + 0.5) * 360.0 / w
        half = 4.0
        island = {"id": "edit_builtrebuild1", "mode": "built_island", "height_m": 4.0,
                  "polygon": [{"lat": lat - half, "lon": lon - half},
                              {"lat": lat - half, "lon": lon + half},
                              {"lat": lat + half, "lon": lon + half},
                              {"lat": lat + half, "lon": lon - half}],
                  "lat": lat, "lon": lon}
        named = dict(island, id="edit_builtrebuild2", name="Harbour Mole", height_m=6.0,
                     polygon=[{"lat": p["lat"] + 2 * half + 6, "lon": p["lon"]}
                              for p in island["polygon"]])
        edits = {"elevation_nudges": [island, named]}
        world = root / "isle"
        shutil.copytree(base, world)
        seed = int(json.loads((world / "world_config.json").read_text())["seed"])
        resimulate_with_overrides("probe", seed, "balanced", edits, output_dir=str(world),
                                  register=False, name_continuity=True,
                                  log_callback=lambda *_: None, local=False)
        yield SimpleNamespace(base=base, world=world, islands=[island, named])
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_a_rebuild_keeps_the_platform_dry_sealed_and_built(rebuilt):
    from world.biomes import BIOME_INDEX
    with np.load(rebuilt.world / "world_data.npz") as saved:
        fields = {name: np.asarray(saved[name]) for name in saved.files}
    h, w = fields["elevation"].shape
    radius = float(json.loads((rebuilt.world / "world_config.json").read_text())["radius_km"])
    grid = Grid(w, h, radius)
    for island in rebuilt.islands:
        inside = bi.island_mask(grid, island)
        assert inside.sum() >= 9
        assert np.all(fields["elevation"][inside] == island["height_m"])
        assert np.all(fields["land"][inside])
        assert np.all(fields["biome_id"][inside] == BIOME_INDEX["built_ground"])
        assert np.all(fields["canopy"][inside] == 0.0)
        assert not fields["is_river"][inside].any()
        assert not (fields["lake"][inside] > 0).any()
        assert np.all(fields["intertidal_fraction"][inside] == 0.0)
        assert np.all(fields["sealed_runoff_mask"][inside])
        # Paved: no soil to farm, and so no settlement score from farmland.
        assert np.all(fields["soil_fertility"][inside] == 0.0)
        assert np.all(fields["soil_depth_m"][inside] == 0.0)


def test_a_rebuild_names_it_and_lists_it_for_the_gazetteer(rebuilt):
    summary = json.loads((rebuilt.world / "world_summary.json").read_text())
    rows = {row["id"]: row for row in summary["built_islands"]}
    generated, authored = rows["edit_builtrebuild1"], rows["edit_builtrebuild2"]
    assert authored["name"] == "Harbour Mole" and authored["author_named"]
    assert generated["name"] and generated["name"] != "Built island"
    assert not generated["author_named"]
    assert summary["names"]["built"]["edit_builtrebuild1"] == generated["name"]
    assert "edit_builtrebuild1" in summary["names"]["etymology"]["built"]
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
    entries = {row["id"]: row for row in build_gazetteer_index(str(rebuilt.world))["entries"]}
    assert entries["built:edit_builtrebuild2"]["name"] == "Harbour Mole"
    assert entries["built:edit_builtrebuild1"]["kind_label"] == "Built island"
    dossier = build_gazetteer_entry(str(rebuilt.world), "built:edit_builtrebuild1")
    assert dossier["name"] == generated["name"]
    from world.cell_inspector import inspect_world_cell
    island = rebuilt.islands[0]
    cell = inspect_world_cell(str(rebuilt.world), island["lat"], island["lon"])
    assert cell["ecology"]["biome"] == "Built ground"
    feature = next(row for row in cell["editable_features"] if row["type"] == "built_island")
    assert feature["name"] == generated["name"] and feature["applied_edit_id"] == island["id"]
    from world.lore_map import build_lore_overlay
    overlay = build_lore_overlay(str(rebuilt.world))
    assert {"Harbour Mole", generated["name"]} <= {
        row["name"] for row in overlay["features"] if row["category"] == "built_islands"}


def _km(a, b, radius=6371.0):
    import math
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    cos = (math.sin(la1) * math.sin(la2)
           + math.cos(la1) * math.cos(la2) * math.cos(lo2 - lo1))
    return math.acos(max(-1.0, min(1.0, cos))) * radius


def test_names_far_from_the_islands_are_all_kept(rebuilt):
    # Adding land in the open sea re-solves the whole planet, and the names
    # carry through it as through any edit: every settlement, realm, people
    # and feature well away from both platforms keeps the name it had. The
    # platforms used to score as the world's best farmland, so the first
    # founding hearth was placed on one and every capital after it
    # renumbered (19 names moved for one platform on this world, against 15
    # for a plain island of the same outline). Left out, because any island
    # moves them: natural regions, divided again from the whole land's
    # measure, and oceans, named at the point farthest from any shore, which
    # is where these platforms are drawn.
    def names(world):
        named = json.loads((world / "world_names.generated.json").read_text())
        sites = json.loads((world / "name_sites.json").read_text())["sites"]
        rows = {}
        for bucket in ("cities", "continents", "ranges", "rivers", "lakes", "deserts", "waters"):
            for key, name in (named.get(bucket) or {}).items():
                if isinstance(name, str) and key in (sites.get(bucket) or {}):
                    rows[(bucket, key)] = (name, sites[bucket][key])
        for bucket in ("realms", "cultures"):
            for key, name in (named.get(bucket) or {}).items():
                site = (sites.get("cities") or {}).get(key) or (sites.get("realm_seats") or {}).get(key)
                if isinstance(name, str) and site:
                    rows[(bucket, key)] = (name, site)
        return rows

    before, after = names(rebuilt.base), names(rebuilt.world)
    middles = [(island["lat"], island["lon"]) for island in rebuilt.islands]
    distant = {key: name for key, (name, site) in before.items()
               if min(_km(site, middle) for middle in middles) > 2000.0}
    assert len(distant) > 100
    # The re-solved planet's rain moves a little everywhere, and since the
    # rain-shadow model (c557f3f63) this world holds a one-cell lake that the
    # edit leaves 1.6% short of filling: it stays a hollow wet below a cell,
    # with no lake to name. A name may go with its lake, and only then; the
    # lake numbers stay 1..n, so the last lake takes the gone one's number,
    # under its own name at its own place.
    with np.load(rebuilt.world / "world_data.npz") as saved:
        lake = np.asarray(saved["lake"]) > 0
        biome = np.asarray(saved["biome_id"])
    # The same holds for a desert at the edge of its rain: since epoch 241
    # (G1) this world holds a two-cell desert of 71,485 km2 (the floor is
    # 60,000) at 249 mm, and the edit's 0.4% more rain (land's median is
    # 0.2%) turns it to short-grass prairie at the 250 mm line. A desert's
    # name may go with its desert ground, and only then.
    from world.atlas_regions import DESERT_BIOMES
    from world.biomes import BIOME_INDEX
    desert = np.isin(biome, [BIOME_INDEX[key] for key in DESERT_BIOMES if key in BIOME_INDEX])
    h, w = lake.shape

    def dried(site):
        row = min(h - 1, int((90.0 - site[0]) / 180.0 * h))
        col = int((site[1] + 180.0) % 360.0 / 360.0 * w)
        return not lake[max(0, row - 1):row + 2, np.arange(col - 1, col + 2) % w].any()

    def bare(site):
        row = min(h - 1, int((90.0 - site[0]) / 180.0 * h))
        col = int((site[1] + 180.0) % 360.0 / 360.0 * w)
        return not desert[max(0, row - 1):row + 2, np.arange(col - 1, col + 2) % w].any()

    # Or the drier weather grows a larger desert until it takes a small one in
    # (this world's five-cell Himiyano into its neighbour Kitsuno, on a Mac's
    # arithmetic): one desert then, under the larger one's name. The saved
    # ground must show it: every desert cell left where the small one lay is
    # of the desert that already bore the name it bears now.
    from world.analysis import label_components
    labels = np.zeros((h, w), dtype=int)
    for number, part in enumerate(label_components(Grid(w, h, 6371.0), desert,
                                                   min_area_km2=0.0)[1], 1):
        cells = np.asarray(part["cells"])
        labels[cells[:, 0], cells[:, 1]] = number

    def around(site):
        row = min(h - 1, int((90.0 - site[0]) / 180.0 * h))
        col = int((site[1] + 180.0) % 360.0 / 360.0 * w)
        return set(labels[max(0, row - 1):row + 2, np.arange(col - 1, col + 2) % w].ravel()) - {0}

    def absorbed(key, site):
        grown = [around(at) for other, (kept, at) in after.items()
                 if other[0] == "deserts" and other != key and before.get(other, ("",))[0] == kept]
        return bool(around(site)) and any(around(site) <= cells for cells in grown)

    # The same whole-world rainfall change can join a formerly separate
    # tributary through a lake to its lower course. It then bears the lower
    # course's name by design (river_courses), even while its river cells
    # remain wet. Require the saved graph to prove that exact transition;
    # a missing name on any still-independent river remains a failure.
    old_graph = json.loads((rebuilt.base / "hydrology_graph.json").read_text())
    new_graph = json.loads((rebuilt.world / "hydrology_graph.json").read_text())
    new_stretches = {(row["head"], row["mouth"]): index
                     for index, row in enumerate(new_graph["main_rivers"])}
    joined = set()
    for course in old_graph["river_courses"]:
        stretch = old_graph["main_rivers"][course["main_rivers"][-1]]
        index = new_stretches.get((stretch["head"], stretch["mouth"]))
        if index is not None and any(
                index in current["main_rivers"][:-1] and current["through_lakes"]
                for current in new_graph["river_courses"]):
            joined.add(f"R{course['rank']}")

    moved = {}
    for key, name in distant.items():
        now = after.get(key, ("<gone>",))[0]
        if now == name:
            continue
        site = before[key][1]
        if (key[0], name, tuple(site)) in {(bucket, kept, tuple(at))
                                          for (bucket, _), (kept, at) in after.items()}:
            continue
        if key[0] == "lakes" and dried(site):
            continue
        if (key[0] == "deserts" and now == "<gone>" and bare(site)
                and name not in {kept for (bucket, _), (kept, _at) in after.items()
                                 if bucket == "deserts"}):
            continue
        if key[0] == "deserts" and absorbed(key, site):
            continue
        if key[0] == "rivers" and key[1] in joined:
            continue
        moved[key] = (name, now)
    assert not moved, moved


def test_a_second_rebuild_keeps_its_generated_name(rebuilt, tmp_path):
    from world.override import resimulate_with_overrides
    again = tmp_path / "again"
    shutil.copytree(rebuilt.world, again)
    seed = int(json.loads((again / "world_config.json").read_text())["seed"])
    resimulate_with_overrides("probe", seed, "balanced", {"elevation_nudges": []},
                              output_dir=str(again), register=False, name_continuity=True,
                              log_callback=lambda *_: None, local=False)
    before = json.loads((rebuilt.world / "world_summary.json").read_text())["names"]["built"]
    after = json.loads((again / "world_summary.json").read_text())["names"]["built"]
    assert after == before


# ---------------------------------------------------------------------------
# The Sculptor's record, and the Edits list's Move / Larger / Smaller
# ---------------------------------------------------------------------------

def _preview(script):
    import shutil as _shutil
    import subprocess
    from pathlib import Path
    node = _shutil.which("node")
    if not node:
        pytest.skip("node is required to exercise browser modules")
    module = Path(__file__).resolve().parents[1] / "web" / "sculpt-preview.js"
    source = f"const p = require({json.dumps(module.as_posix())});\n{script}"
    done = subprocess.run([node, "-e", source], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_sculptor_writes_the_record_the_rebuild_reads():
    out = _preview("""
      const r = p.builtIslandRecord([{lat: 0, lon: 178}, {lat: 0, lon: -178},
        {lat: 4, lon: -178}, {lat: 4, lon: 178}], {heightM: '', name: '  Harbour   Mole '});
      process.stdout.write(JSON.stringify({
        record: r,
        moved: p.moveBuiltIsland(r, {lat: 10, lon: 20}),
        larger: p.scaleBuiltIsland(r, 2),
        overPole: p.scaleBuiltIsland(p.moveBuiltIsland(r, {lat: 87, lon: 0}), 3),
        kind: p.operationKind(r), glyph: p.operationGlyph(r),
        tool: p.toolProfile('built-island').kind,
      }));""")
    record = out["record"]
    assert record["mode"] == "built_island" and record["height_m"] == 4
    assert record["name"] == "Harbour Mole"
    params = bi.validate(record)                  # the rebuild accepts it as drawn
    assert len(params["corners"]) == 4 and params["height_m"] == 4.0
    lat, lon = bi.centre(record)
    assert abs(lat - 2.0) < 1e-9 and abs(abs(lon) - 180.0) < 1e-9
    moved = out["moved"]
    assert (moved["lat"], moved["lon"]) == (10, 20)
    assert bi.centre(moved) == pytest.approx((10.0, 20.0))
    larger = bi.validate(out["larger"])["corners"]
    assert max(c[0] for c in larger) - min(c[0] for c in larger) == pytest.approx(8.0)
    assert out["overPole"] is None
    assert (out["kind"], out["glyph"], out["tool"]) == ("flatten", "B", "paint")


def test_observed_earth_cities_are_not_walled_platforms():
    # ZM1b: measured urban cover was saved as Built ground, and every city
    # cell stood as a flat square platform with straight shaded sides.
    import numpy as np
    from world import built_islands
    from world.biomes import BIOME_INDEX
    biome = np.full((6, 8), BIOME_INDEX["temperate_forest"], dtype=np.int16)
    biome[:, 5:] = BIOME_INDEX["temperate_grass"]
    biome[2, 2] = biome[3, 5] = BIOME_INDEX["built_ground"]
    land = np.ones(biome.shape, dtype=bool)
    out = built_islands.unpaved_cover(biome, land, None)
    assert built_islands.saved_platform(out, land) is None
    assert out[2, 2] == BIOME_INDEX["temperate_forest"]
    assert out[3, 5] in (BIOME_INDEX["temperate_forest"], BIOME_INDEX["temperate_grass"])
    kept = biome != BIOME_INDEX["built_ground"]
    assert out.dtype == biome.dtype and np.array_equal(out[kept], biome[kept])
    # An author's built island keeps its paving.
    authored = np.zeros(biome.shape, dtype=bool)
    authored[2, 2] = True
    out = built_islands.unpaved_cover(biome, land, authored)
    assert out[2, 2] == BIOME_INDEX["built_ground"] and out[3, 5] != BIOME_INDEX["built_ground"]
