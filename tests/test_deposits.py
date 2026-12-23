"""Named, pinpointed mineral and gem deposits (world/deposits.py).

A tester asked to "precisely pin point amethyst or tin or silver". The rules
place each mineral in the geology that makes it on Earth; these tests build a
world with three unmistakable provinces -- an old craton, a volcanic arc and a
dry salt basin -- and check each mineral lands in the right one.
"""
from __future__ import annotations

import json
import math
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from professionalization_world import build_professionalization_world
from studio_routes.world_read import dispatch_world_read_route
from world import deposits
from world.surface import BEDROCK_INDEX
from world.tectonics import SUBDUCT

ROWS, COLS = 90, 180
CRATON = (10, 55)       # columns of the ancient shield
ARC = (70, 100)         # columns of the volcanic arc (trench at column 69)
BASIN = (120, 170)      # columns of the dry salt basin


def _province(col: int) -> str | None:
    for name, (lo, hi) in (("craton", CRATON), ("arc", ARC), ("basin", BASIN)):
        if lo <= col < hi:
            return name
    return None


def _fields() -> dict[str, np.ndarray]:
    rows, cols = np.mgrid[:ROWS, :COLS]
    lat = 90.0 - (rows + 0.5) * 180.0 / ROWS
    land = (np.abs(lat) < 42.0) & np.vectorize(lambda c: _province(c) is not None)(cols)
    bedrock = np.zeros((ROWS, COLS), dtype=np.int16)
    age = np.zeros((ROWS, COLS), dtype=np.float32)
    elevation = np.where(land, 300.0, -3000.0).astype(np.float32)
    aridity = np.full((ROWS, COLS), 1.2, dtype=np.float32)
    evaporites = np.zeros((ROWS, COLS), dtype=np.float32)
    salt_pan = np.zeros((ROWS, COLS), dtype=bool)
    in_craton = land & (cols >= CRATON[0]) & (cols < CRATON[1])
    in_arc = land & (cols >= ARC[0]) & (cols < ARC[1])
    in_basin = land & (cols >= BASIN[0]) & (cols < BASIN[1])
    bedrock[in_craton] = BEDROCK_INDEX["ancient_shield"]
    age[in_craton] = 2750.0
    bedrock[in_arc] = BEDROCK_INDEX["volcanic_arc"]
    age[in_arc] = 20.0
    elevation[in_arc] = 2200.0
    bedrock[in_basin] = BEDROCK_INDEX["sedimentary_basin"]
    age[in_basin] = 300.0
    aridity[in_basin] = 0.08
    evaporites[in_basin] = 0.75
    salt_pan[in_basin & (np.abs(lat) < 20) & (cols % 7 == 0)] = True
    boundary = np.zeros((ROWS, COLS), dtype=np.int8)
    boundary[:, 69] = SUBDUCT
    geothermal = np.where(in_arc, 0.8, 0.0).astype(np.float32)
    return {
        "land": land,
        "elevation": elevation,
        "bedrock_id": bedrock,
        "surface_crust_age_myr": age,
        "boundary_type": boundary,
        "aridity": aridity,
        "precip_annual": np.where(aridity < 0.2, 60.0, 900.0).astype(np.float32),
        "temp_annual": np.full((ROWS, COLS), 18.0, dtype=np.float32),
        "resource_evaporites": evaporites,
        "resource_geothermal": geothermal,
        "salt_pan": salt_pan,
    }


def _world(root: Path, seed: int = 991) -> Path:
    world = root / "synthetic"
    world.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(world / "world_data.npz", **_fields())
    (world / "world_config.json").write_text(json.dumps({"seed": seed, "radius_km": 6100.0}))
    lat = lambda row: 90.0 - (row + 0.5) * 180.0 / ROWS  # noqa: E731
    lon = lambda col: -180.0 + (col + 0.5) * 360.0 / COLS  # noqa: E731
    # A town every few cells across each province, so some sites are in reach.
    towns = [{"row": row, "col": col, "lat": lat(row), "lon": lon(col)}
             for row in (30, 45, 60) for col in range(12, 170, 6) if _province(col)]
    summary = {
        "cradles": [{"row": 45, "col": 85, "lat": lat(45), "lon": lon(85)}],
        "secondary_centres": [{"row": 40, "col": 30, "lat": lat(40), "lon": lon(30)}],
        "towns": towns,
        "names": {"cities": {"C1": "Arcford", "s1": "Shieldham",
                             **{f"t{i}": f"Town {i}" for i in range(1, len(towns) + 1)}}},
    }
    (world / "world_summary.json").write_text(json.dumps(summary))
    return world


def _placed(seed: int = 991):
    return deposits.place(_fields(), seed=seed)


def _provinces(records, mineral):
    return [_province(row["col"]) for row in records if row["mineral"] == mineral]


# ---------------------------------------------------------------- the rules

def test_every_mineral_has_a_group_colour_reason_and_name():
    assert len(deposits.MINERAL_IDS) == len(set(deposits.MINERAL_IDS)) == 50
    for spec in deposits.MINERALS:
        assert spec["group"] in deposits.GROUP_LABELS
        assert spec["rarity"] in deposits.DENSITY
        assert spec["colour"].startswith("#") and len(spec["colour"]) == 7
        assert spec["settings"] and spec["generics"]
    ids = set(deposits.MINERAL_IDS)
    assert {"tin", "copper", "silver", "gold", "iron", "lead", "zinc", "mercury"} <= ids
    assert {"amethyst", "emerald", "ruby", "sapphire", "diamond", "jade",
            "turquoise", "opal", "garnet"} <= ids
    assert {"obsidian", "marble", "amber", "salt", "sulphur", "coal", "alum",
            "saltpetre"} <= ids
    assert {"petroleum", "natural_gas"} <= ids


def test_a_volcanic_arc_gets_silver_and_obsidian():
    records = _placed()
    for mineral in ("silver", "obsidian"):
        where = _provinces(records, mineral)
        assert where, f"no {mineral} placed"
        assert all(place == "arc" for place in where), (mineral, where)
    silver = [row for row in records if row["mineral"] == "silver"]
    assert {row["setting"] for row in silver} == {"epithermal"}
    assert "volcanic arc" in silver[0]["reason"]


def test_an_old_craton_gets_diamonds_and_nowhere_else_does():
    where = _provinces(_placed(), "diamond")
    assert where and all(place == "craton" for place in where), where


def test_an_arid_basin_gets_salt():
    records = _placed()
    where = _provinces(records, "salt")
    assert where and all(place == "basin" for place in where), where
    saltpetre = _provinces(records, "saltpetre")
    assert saltpetre and all(place == "basin" for place in saltpetre)


def test_a_world_without_the_setting_has_none_of_the_mineral():
    fields = _fields()
    fields["surface_crust_age_myr"] = np.where(fields["land"], 300.0, 0.0).astype(np.float32)
    assert not [row for row in deposits.place(fields, seed=1) if row["mineral"] == "diamond"]


def test_each_minerals_settings_are_made_when_it_is_read(monkeypatch):
    """The markets' reckoning held every mineral's ninety-odd fields at once
    (178 MiB at Quick); a mineral's are made when it is read, in the same
    order of settings, and a placer is carried down the rivers then."""
    ground = deposits.Ground(_fields())
    carried = []
    original = deposits.Ground.downstream
    monkeypatch.setattr(deposits.Ground, "downstream",
                        lambda self, *a, **k: carried.append(1) or original(self, *a, **k))
    settings = deposits._settings(ground)
    assert set(settings) == set(deposits.MINERAL_IDS) and not carried
    tin = settings["tin"]()
    assert list(tin) == ["collision_granite", "backarc_granite", "greisen", "placer"]
    assert len(carried) == 1
    assert all(value.dtype == np.float64 and 0.0 <= value.min() <= value.max() <= 1.0
               for value in tin.values())
    assert list(settings["coal"]()) == ["seam", "foreland", "peat"]
    assert list(settings["petroleum"]()) == ["basin", "foreland", "salt_dome", "shelf", "delta", "rift"]
    assert np.array_equal(settings["copper"]()["porphyry"], settings["copper"]()["porphyry"])


def test_placement_is_deterministic_and_follows_the_seed():
    first, again = _placed(991), _placed(991)
    assert first == again
    other = _placed(992)
    assert [(r["id"], r["lat"], r["lon"]) for r in first] != \
        [(r["id"], r["lat"], r["lon"]) for r in other]


def test_each_site_draws_its_own_numbers():
    """A site's draws are keyed by its cell: ground an edit reaches elsewhere,
    which adds or removes candidate cells, leaves them as they were."""
    cells = np.array([5, 9, 12, 40000])
    together = deposits._cell_uniform(991, cells, "tin")
    assert deposits._cell_uniform(991, cells[1:2], "tin")[0] == together[1]
    assert ((together > 0.0) & (together < 1.0)).all()
    many = deposits._cell_uniform(991, np.arange(200000), "tin")
    assert abs(float(many.mean()) - 0.5) < 0.005 and abs(float(np.median(many)) - 0.5) < 0.005
    assert not np.array_equal(many[:1000], deposits._cell_uniform(991, np.arange(1000), "gold"))
    assert not np.array_equal(many[:1000], deposits._cell_uniform(992, np.arange(1000), "tin"))


def test_deposits_away_from_changed_ground_keep_their_sites():
    base = _fields()
    before = deposits.place(base, seed=991)
    # One subduction cell more inside the old craton: the copper and diamond
    # candidates change around it. Drawn from one stream per mineral, 18 of
    # the 526 sites moved, most of them far away; drawn per cell, 2.
    edited = dict(base, boundary_type=base["boundary_type"].copy())
    rows, cols = np.nonzero(base["land"] & (base["bedrock_id"] == BEDROCK_INDEX["ancient_shield"]))
    edited["boundary_type"][rows[len(rows) // 2], cols[len(rows) // 2]] = SUBDUCT
    after = deposits.place(edited, seed=991)

    def sites(records):
        return {(row["mineral"], row["row"], row["col"]) for row in records}

    moved = sites(before) - sites(after)
    assert len([site for site in moved if site[0] not in ECONOMY]) <= 3
    # The minerals of ophiolites and stable shields answer the new arc cell,
    # and only round it.
    edit = (rows[len(rows) // 2], cols[len(rows) // 2])
    assert all(abs(r - edit[0]) <= 10 and abs(c - edit[1]) <= 10
               for mineral, r, c in moved if mineral in ECONOMY), moved


def test_sites_of_one_mineral_keep_their_distance_and_are_sub_cell_points():
    records = _placed()
    cell_km = math.pi * 6100.0 / ROWS
    for mineral in deposits.MINERAL_IDS:
        rows = [row for row in records if row["mineral"] == mineral]
        for i, a in enumerate(rows):
            for b in rows[i + 1:]:
                gap = float(deposits.great_circle_km(a["lat"], a["lon"], b["lat"], b["lon"], 6100.0))
                # spacing is at least 1.5 cells between the cells chosen;
                # jitter moves each pin by under half a cell.
                assert gap >= 0.5 * cell_km, (mineral, a["id"], b["id"], gap)
    centres = sum(1 for row in records
                  if abs(row["lat"] - (90.0 - (row["row"] + 0.5) * 2.0)) < 1e-6
                  and abs(row["lon"] - (-180.0 + (row["col"] + 0.5) * 2.0)) < 1e-6)
    assert centres < len(records) / 4, "pins should be jittered inside their cells"


def test_records_carry_what_the_goods_model_reads():
    records = _placed()
    assert records
    for row in records:
        assert row["grade"] in deposits.GRADES
        assert row["size"] in deposits.SIZES
        assert 0.0 <= row["richness"] <= 1.0
        assert row["reason"] == deposits.MINERALS_BY_ID[row["mineral"]]["settings"][row["setting"]]
        assert row["id"].startswith(row["mineral"] + "-")
    for mineral in deposits.MINERAL_IDS:
        legendary = [r for r in records if r["mineral"] == mineral and r["grade"] == "legendary"]
        assert len(legendary) <= 1


# ------------------------------------------------ settlements, names, cache

def test_build_reaches_towns_and_names_the_worked_sites(tmp_path):
    result = deposits.build(str(_world(tmp_path)))
    records = result["deposits"]
    worked = [row for row in records if row["worked"]]
    assert worked, "sites near Arcford and Shieldham should be worked"
    for row in worked:
        assert row["name"] and row["label"] == row["name"]
        assert row["nearest_settlement"]["distance_km"] <= 2.5 * max(
            deposits.SETTLEMENT_REACH_KM.values()) + 1
        assert row["status"] == "worked"
    for row in records:
        if not row["worked"]:
            assert row["name"] is None and row["label"].startswith("Undiscovered ")
    counts = {row["id"]: row for row in result["minerals"]}
    assert counts["diamond"]["total"] == sum(r["mineral"] == "diamond" for r in records)
    json.dumps(result, allow_nan=False)


def test_deposits_are_cached_by_fingerprint_and_rebuilt_when_the_world_changes(tmp_path, monkeypatch):
    world = str(_world(tmp_path))
    deposits._MEMORY.clear()
    calls = []
    real = deposits.build
    monkeypatch.setattr(deposits, "build", lambda path: calls.append(path) or real(path))
    first = deposits.world_deposits(world)
    cache = Path(world) / deposits.CACHE_DIR / deposits.CACHE_FILE
    assert cache.is_file() and len(calls) == 1
    assert deposits.world_deposits(world) is first and len(calls) == 1
    deposits._MEMORY.clear()
    assert deposits.world_deposits(world)["deposits"] == first["deposits"]
    assert len(calls) == 1, "a fresh process reads the cached file"
    stamp = os.stat(Path(world) / "world_data.npz").st_mtime_ns
    os.utime(Path(world) / "world_data.npz", ns=(stamp + 10_000_000, stamp + 10_000_000))
    deposits.world_deposits(world)
    copy = str(tmp_path / "copied")
    shutil.copytree(world, copy)
    assert deposits.world_deposits(copy)["deposits"] == first["deposits"]
    assert len(calls) == 1, "a world touched or copied keeps the deposits it had"
    with np.load(Path(world) / "world_data.npz") as saved:
        fields = {name: saved[name] for name in saved.files}
    fields["elevation"] = fields["elevation"] + 1.0
    np.savez(Path(world) / "world_data.npz", **fields)
    deposits.world_deposits(world)
    assert len(calls) == 2, "a changed world places its deposits again"
    from world.storage import CACHE_DIRS
    assert deposits.CACHE_DIR in CACHE_DIRS


def test_near_and_select(tmp_path):
    world = str(_world(tmp_path))
    deposits._MEMORY.clear()
    result = deposits.world_deposits(world)
    target = result["deposits"][0]
    near = deposits.deposits_near(world, target["lat"], target["lon"])
    assert near and near[0]["id"] == target["id"] and near[0]["distance_km"] < 1.0
    assert all(a["distance_km"] <= b["distance_km"] for a, b in zip(near, near[1:]))
    diamonds = deposits.select(result, minerals=["diamond"])
    assert diamonds and {row["mineral"] for row in diamonds} == {"diamond"}
    gems = deposits.select(result, groups=["gems"])
    assert {row["group"] for row in gems} == {"gems"}
    with pytest.raises(ValueError):
        deposits.select(result, minerals=["unobtainium"])
    by_town = deposits.deposits_by_settlement(world)
    assert by_town and all(row["worked"] for rows in by_town.values() for row in rows)


# ------------------------------------------------------------------ route

def _dispatch(root: Path, world_id: str, query=None):
    return dispatch_world_read_route(
        f"/api/worlds/{world_id}/deposits", query=query or {}, worlds_root=str(root))


def test_the_route_filters_by_mineral_and_answers_near_a_point(tmp_path):
    build_professionalization_world(tmp_path)
    deposits._MEMORY.clear()
    response = _dispatch(tmp_path, "world_professionalization", {"mineral": ["tin"]})
    assert response.status == 200
    body = response.body
    assert body["count"] == len(body["deposits"]) >= 1
    assert {row["mineral"] for row in body["deposits"]} == {"tin"}
    assert body["total"] >= body["count"]
    assert {row["id"] for row in body["minerals"]} == set(deposits.MINERAL_IDS)
    point = body["deposits"][0]
    near = _dispatch(tmp_path, "world_professionalization",
                     {"lat": [str(point["lat"])], "lon": [str(point["lon"])]})
    assert near.status == 200 and near.body["deposits"][0]["id"] == point["id"]
    both = _dispatch(tmp_path, "world_professionalization", {"mineral": ["tin,silver"]})
    assert {row["mineral"] for row in both.body["deposits"]} <= {"tin", "silver"}
    assert _dispatch(tmp_path, "world_professionalization",
                     {"mineral": ["unobtainium"]}).status == 400
    assert _dispatch(tmp_path, "world_professionalization",
                     {"lat": ["north"], "lon": ["0"]}).status == 400


def test_the_route_is_404_for_a_world_without_saved_data(tmp_path):
    (tmp_path / "empty_world").mkdir()
    assert _dispatch(tmp_path, "empty_world").status == 404


def test_the_map_features_exports_carry_the_deposits(tmp_path):
    from studio_routes.world_exports import _features_document
    world = build_professionalization_world(tmp_path)
    deposits._MEMORY.clear()
    document = _features_document(str(world))
    points = [f for f in document["features"] if f["properties"].get("type") == "Deposit"]
    assert len(points) == len(deposits.world_deposits(str(world))["deposits"]) > 0
    first = points[0]
    assert first["geometry"]["type"] == "Point"
    assert first["properties"]["mineral"] in deposits.MINERAL_IDS
    from world.geopackage import layers
    grouped = layers(document)
    assert any("deposit" in name.lower() for name in grouped), sorted(grouped)


@pytest.mark.parametrize('setting', ['placer', 'alluvial'])
def test_placer_search_includes_the_deposit_setting(setting):
    row={'label':'Clear stone','mineral':'diamond','setting':setting}
    assert deposits._matches(row,'placer')
    assert not deposits._matches(row,'granite')


def test_text_search_matches_the_start_of_words():
    row = {"label": "Skarzigil Tinworks", "mineral": "tin", "mineral_name": "Tin",
           "reason": "tin-bearing granite", "grade": "rich", "status": "worked",
           "nearest_settlement": {"name": "Hanakoku"}}
    other = {**row, "label": "Undiscovered copper", "mineral": "copper", "mineral_name": "Copper",
             "reason": "copper shale over old continental crust"}
    assert deposits._matches(row, "tin") and deposits._matches(row, "tinw hana")
    assert not deposits._matches(other, "tin")


def test_a_summary_rewritten_only_in_its_lore_keeps_the_deposits(tmp_path, monkeypatch):
    """The fingerprint reads the summary less its lore: a lore save, or a
    build's last summary write after its markets, keeps the placed deposits."""
    world = str(_world(tmp_path))
    deposits._MEMORY.clear()
    calls = []
    real = deposits.build
    monkeypatch.setattr(deposits, "build", lambda path: calls.append(path) or real(path))
    first = deposits.world_deposits(world, write_cache=False)
    summary_path = Path(world) / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["lore"] = {"realms": [{"name": "Aux", "description": "A new description."}]}
    summary["lore_presentation"] = {"mode": "focused"}
    summary_path.write_text(json.dumps(summary))
    assert deposits.world_deposits(world, write_cache=False) is first and len(calls) == 1
    # Kept beside the world from memory, as a build keeps them last.
    cache = Path(world) / deposits.CACHE_DIR / deposits.CACHE_FILE
    assert not cache.exists() and deposits.keep(world) and cache.is_file()
    assert json.loads(cache.read_text()) == json.loads(json.dumps(first))
    assert not deposits.keep(world), "already beside the world"
    # A name the deposits read is another world.
    summary.setdefault("names", {}).setdefault("cities", {})["C1"] = "Renamed"
    summary_path.write_text(json.dumps(summary))
    deposits.world_deposits(world, write_cache=False)
    assert len(calls) == 2
    deposits._MEMORY.clear()
    assert not deposits.keep(world), "nothing held, nothing placed"


ECONOMY = ("nickel", "cobalt", "platinum", "chromium", "manganese", "tungsten", "molybdenum",
           "titanium", "graphite", "helium", "fluorite", "gypsum", "kaolin", "silica_sand")


def test_a_modern_economys_minerals_land_in_their_own_rock():
    """Discord (3-4 Nov): a modern-day map asked for nickel, cobalt, platinum,
    chromium, manganese, tungsten, titanium, graphite, helium and the rest."""
    from world.tectonics import COLLIDE, RIFT
    records = _placed()
    where = {mineral: set(_provinces(records, mineral)) for mineral in ECONOMY}
    # The ancient shield holds the layered intrusions, greenstone and anorthosite.
    for mineral in ("nickel", "platinum", "chromium", "titanium", "graphite"):
        assert where[mineral] == {"craton"}, (mineral, where[mineral])
    assert where["molybdenum"] == {"arc"} and where["gypsum"] == {"basin"}
    assert where["manganese"] == {"basin"}
    # No gas, no rift and no collision on this world: no helium, cobalt or tungsten.
    assert not where["helium"] and not where["cobalt"] and not where["tungsten"]
    fields = _fields()
    fields["boundary_type"][:, 30] = RIFT
    fields["boundary_type"][:, 118] = COLLIDE
    fields["resource_hydrocarbons"] = np.where(fields["land"] & (np.arange(COLS)[None, :] < 55),
                                               0.6, 0.0).astype(np.float32)
    records = deposits.place(fields, seed=991)
    helium = [row for row in records if row["mineral"] == "helium"]
    assert helium and {row["setting"] for row in helium} == {"gas_field"}
    assert [row for row in records if row["mineral"] == "fluorite"]


def test_the_new_minerals_are_named_explained_and_translated_and_sell_nothing():
    from world import markets
    catalog = (Path(__file__).resolve().parents[1] / "tools/localisation/messages.tsv").read_text(encoding="utf-8")
    rows = {row["id"]: row for row in deposits.catalogue()}
    for mineral in ECONOMY:
        assert f"\n{rows[mineral]['name']}\t" in catalog, mineral
        assert f"\n{rows[mineral]['note']}\t" in catalog, mineral
        assert markets.DEPOSIT_GOODS[mineral] is None
    assert deposits.MINERAL_IDS[-len(ECONOMY):] == ECONOMY
    assert deposits.RULES_VERSION == 12


def test_early_placement_is_reused_only_for_identical_saved_fields(tmp_path, monkeypatch):
    from types import SimpleNamespace

    world = _world(tmp_path)
    calls = []
    place = deposits.place

    def recorded(fields, **kwargs):
        calls.append(kwargs)
        return place(fields, **kwargs)

    monkeypatch.setattr(deposits, "place", recorded)
    monkeypatch.setattr(deposits, "_PLACED", {})
    cfg = SimpleNamespace(seed=991, radius_km=6100, resource_abundance=1, resource_mountain_bias=0)
    fields = _fields()
    deposits.warm_placement(*deposits.placement_inputs(
        {**fields, "land": lambda: fields["land"]}, cfg, None))
    assert len(calls) == 1
    deposits.build(str(world))
    assert len(calls) == 1
    fields["elevation"] = fields["elevation"] + 3
    np.savez_compressed(world / "world_data.npz", **fields)
    deposits.build(str(world))
    assert len(calls) == 2
