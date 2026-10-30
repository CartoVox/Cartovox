"""What a continent map's finer ground resolves, and its names
(docs/continent-maps.md, phase C6): found on a synthetic sheet, so every
kind's rule is held to a shape whose answer is known."""

import numpy as np
import pytest

from world import continent_features as cf
from world import continent_names as cnames

CELL_KM = 7.0
H, W = 140, 180


def _sheet(*, water=False):
    """A synthetic continent sheet: a coast with a deep bay and a strait to
    an island, a range with two summits and a col, a valley in the hills, a
    plateau, a forest, a marsh, two realms and two natural regions."""
    rows, cols = np.indices((H, W))
    land = np.zeros((H, W), dtype=bool)
    land[20:120, 20:150] = True
    # A deep bay: open to the sea through a mouth narrower than its belly.
    land[52:88, 120:150] = False
    land[52:66, 138:150] = True
    land[74:88, 138:150] = True
    # An island off the west coast, across a strait from the mainland.
    land[50:90, 6:15] = True
    elevation = np.where(land, 120.0, -800.0)
    # Two summits on one range: 3000 m and 2200 m, a 1500 m col between.
    peak_a = 2900.0 * np.exp(-((rows - 40) ** 2 + (cols - 60) ** 2) / 60.0)
    peak_b = 2100.0 * np.exp(-((rows - 40) ** 2 + (cols - 90) ** 2) / 60.0)
    ridge = np.where((np.abs(rows - 40) <= 4) & (cols >= 60) & (cols <= 90), 1400.0, 0.0)
    elevation = np.where(land, np.maximum(elevation, 100.0 + np.maximum(np.maximum(peak_a, peak_b),
                                                                       ridge)), elevation)
    landform = np.full((H, W), cf.PLAIN, dtype=np.int16)
    landform[30:51, 45:106] = cf.MOUNTAINS
    # Hills with a long valley cut 400 m into them.
    hills = (rows >= 85) & (rows < 115) & (cols >= 40) & (cols < 110)
    elevation = np.where(land & hills, 900.0, elevation)
    valley = hills & (np.abs(rows - 100) <= 1) & (cols >= 45) & (cols < 105)
    elevation = np.where(land & valley, 500.0, elevation)
    landform[hills] = cf.HILLS
    landform[(rows >= 60) & (rows < 80) & (cols >= 30) & (cols < 60)] = cf.PLATEAU
    landform[~land] = -1
    biome = np.full((H, W), 14, dtype=np.int16)
    biome[(rows >= 55) & (rows < 80) & (cols >= 65) & (cols < 110)] = 12  # forest
    biome[(rows >= 22) & (rows < 30) & (cols >= 110) & (cols < 135)] = 21  # marsh
    biome[~land] = 0
    realm = np.where(land, np.where(cols < 85, 0, 1), -1).astype(np.int16)
    region = np.where(land, np.where(rows < 70, 0, 1), -1).astype(np.int16)
    fields = {
        "elevation": elevation.astype(np.float32), "land": land, "landform": landform,
        "physiographic_region": region, "biome_id": biome, "realm": realm,
        "landmass_id": np.where(land, 1, 0).astype(np.uint16),
        "temp_annual": (15.0 - 0.0065 * np.maximum(elevation, 0)).astype(np.float32),
        "temp_warmest": (24.0 - 0.0065 * np.maximum(elevation, 0)).astype(np.float32),
        "temp_coldest": (5.0 - 0.0065 * np.maximum(elevation, 0)).astype(np.float32),
        "precip_annual": np.full((H, W), 800.0, dtype=np.float32),
        "aridity": np.full((H, W), 2.0, dtype=np.float32),
        "terrain_slope_m_m": np.full((H, W), 0.01, dtype=np.float32),
    }
    if water:
        # A river down the valley's line to the east coast, with a
        # tributary joining from the north.
        river = np.zeros((H, W), dtype=bool)
        drainage = np.zeros((H, W), dtype=np.float32)
        river[100, 45:120] = True
        drainage[100, 45:120] = np.linspace(500, 9000, 75)
        river[80:100, 75] = True
        drainage[80:100, 75] = np.linspace(100, 1800, 20)
        drainage[100, 75:120] += 2000
        lake = np.zeros((H, W), dtype=bool)
        lake[25:29, 30:36] = True
        fields.update({"is_river": river, "drainage_km2": drainage, "lake": lake,
                       "discharge_mean_m3s": drainage / 50.0})
    return fields


def _by_kind(features, kind):
    return [f for f in features if f["kind"] == kind]


def test_a_synthetic_sheet_resolves_every_kind_with_ids_by_its_ground():
    fields = _sheet()
    features = cf.extract(fields, CELL_KM)
    kinds = {f["kind"] for f in features}
    for kind in ("island", "realm", "region", "range", "peak", "pass", "valley", "plateau",
                 "forest", "marsh", "bay", "sound"):
        assert kind in kinds, kind
    # Ids are the kind and the anchor cell, unique, and the same next time.
    ids = [f["id"] for f in features]
    assert len(ids) == len(set(ids))
    again = cf.extract(_sheet(), CELL_KM)
    assert [f["id"] for f in again] == ids
    assert all(f["id"].startswith(f["kind"].replace("_", "")) or f["kind"] in ("realm", "region")
               for f in features)
    # Ranks run from 1 within each kind by size.
    for kind in kinds:
        group = sorted(_by_kind(features, kind), key=lambda f: f["rank"])
        assert [f["rank"] for f in group] == list(range(1, len(group) + 1))
        assert all(a["measure"] >= b["measure"] for a, b in zip(group, group[1:]))


def test_peaks_rank_by_prominence_and_their_col_is_a_pass():
    features = cf.extract(_sheet(), CELL_KM)
    peaks = {tuple(f["anchor"]): f for f in _by_kind(features, "peak")}
    high, low = peaks[(40, 60)], peaks[(40, 90)]
    assert high["rank"] == 1 and low["rank"] > high["rank"]
    # The flat-topped hills are one summit, not one per cell of their top.
    assert sum(1 for r, c in peaks if 85 <= r < 115 and 40 <= c < 110) == 1
    # The highest stands its whole height above the sea; the lower its
    # height above the col (1500 m on the ridge), to one flooding step.
    assert high["prominence_m"] == pytest.approx(3000.0, abs=25.0)
    assert low["prominence_m"] == pytest.approx(2200.0 - 1500.0, abs=25.0)
    passes = _by_kind(features, "pass")
    assert passes, "the col between the summits is a pass"
    col = passes[0]
    assert abs(col["anchor"][0] - 40) <= 4 and 60 < col["anchor"][1] < 90
    assert col["peaks"][0] == low["id"]
    assert high.get("range") and high["range"] == low.get("range")


def test_coasts_tell_a_bay_from_a_strait_and_capes_stand_on_the_land():
    fields = _sheet()
    features = cf.extract(fields, CELL_KM)
    land = fields["land"]
    for kind in ("bay", "strait", "sound", "cove"):
        for feature in _by_kind(features, kind):
            r, c = feature["anchor"]
            assert not land[r, c], f"a {kind} is named on the water"
    # The water between the island and the mainland meets the sea at both
    # ends; five cells wide, it is a sound.
    sound = _by_kind(features, "sound")[0]
    assert 15 <= sound["anchor"][1] < 20 and 50 <= sound["anchor"][0] < 90
    # The bay is the whole of its water, belly and mouth.
    bay = max(_by_kind(features, "bay"), key=lambda f: f["size_cells"])
    assert bay["size_cells"] >= 18 * 36 * 0.9
    assert 52 <= bay["anchor"][0] < 88 and 120 <= bay["anchor"][1] < 150
    for feature in _by_kind(features, "cape") + _by_kind(features, "peninsula"):
        r, c = feature["tip"]
        assert land[r, c]


def test_valleys_follow_their_floor_and_cover_follows_the_biome():
    features = cf.extract(_sheet(), CELL_KM)
    valleys = _by_kind(features, "valley") + _by_kind(features, "gorge")
    assert valleys
    longest = max(valleys, key=lambda f: f["size_cells"])
    assert abs(longest["anchor"][0] - 100) <= 2
    assert longest["path"] and cf.path_length_cells(longest["path"]) > 30
    forest = _by_kind(features, "forest")[0]
    assert 55 <= forest["anchor"][0] < 80 and 65 <= forest["anchor"][1] < 110
    assert _by_kind(features, "marsh")[0]["wetland"] == "marsh"


def test_rivers_and_lakes_come_only_from_the_continents_own_water():
    assert not _by_kind(cf.extract(_sheet(water=True), CELL_KM), "river")
    features = cf.extract(_sheet(water=True), CELL_KM, hydrology=True)
    rivers = _by_kind(features, "river")
    assert len(rivers) == 1
    main = rivers[0]
    assert main["mouth"] == [100, 119] and main["source"] == [100, 45]
    assert main["length_km"] == pytest.approx(74 * CELL_KM, rel=0.02)
    tributaries = _by_kind(features, "tributary")
    assert len(tributaries) == 1 and tributaries[0]["parent"] == main["id"]
    assert tributaries[0]["source"] == [80, 75]
    lakes = _by_kind(features, "lake")
    assert len(lakes) == 1 and lakes[0]["size_cells"] == 24


def test_rivers_follow_their_own_water_and_world_waters_keep_their_names():
    """With phase C4's flow and lake ids, a river runs where its water goes,
    lakes that touch stay two, and the world's river and lake keep their
    names by mouth and by id; a fine tributary is named as the rest are."""
    from world.continent_hydrology import FINE_ID_BASE
    from world.frames import LAEAFrame
    fields = _sheet(water=True)
    east, south, west = 4, 6, 3  # moves in continent_hydrology.OFFSETS
    direction = np.full((H, W), -1, dtype=np.int8)
    direction[100, 45:119] = east
    direction[100, 119] = east                 # into the sea at the bay
    direction[80:100, 75] = south
    # A second river beside the first, running the other way into a lake:
    # the most-catchment rule alone would take it into the larger river.
    river, drainage, lake = fields["is_river"], fields["drainage_km2"], fields["lake"]
    river[99, 92:112] = True
    drainage[99, 92:112] = np.linspace(4000, 200, 20)
    direction[99, 92:112] = west
    lake[96:100, 86:92] = True
    lake[90:96, 86:92] = True
    lake_id = np.full((H, W), -1, dtype=np.int32)
    lake_id[96:100, 86:92] = 7                 # the world's lake 7
    lake_id[90:96, 86:92] = FINE_ID_BASE + 5   # a fine hollow touching it
    lake_id[25:29, 30:36] = FINE_ID_BASE + 9
    fields.update({"flow_direction": direction, "lake_id": lake_id})
    features = cf.extract(fields, CELL_KM, hydrology=True)
    rivers = {tuple(f["mouth"]): f for f in _by_kind(features, "river")}
    assert set(rivers) == {(100, 119), (99, 92)}
    assert rivers[(99, 92)]["source"] == [99, 111]
    tributary = _by_kind(features, "tributary")[0]
    assert tributary["parent"] == rivers[(100, 119)]["id"] and tributary["source"] == [80, 75]
    lakes = {f["lake_id"]: f for f in _by_kind(features, "lake")}
    assert set(lakes) == {7, FINE_ID_BASE + 5, FINE_ID_BASE + 9}
    assert lakes[7]["size_cells"] == 24 and lakes[FINE_ID_BASE + 5]["size_cells"] == 36
    # The world's names: its river by its mouth, its lake by its id (its
    # site's world cell is off this frame: only the id finds it).
    frame = LAEAFrame(10.0, 20.0, CELL_KM, W, H, 6100.0)
    mouth_lat, mouth_lon = float(frame.lat_deg[100, 118]), float(frame.lon_deg[100, 118])
    world_ids = np.full((36, 72), -1, dtype=np.int64)
    world_ids[30, 40] = 7
    world = {"names": {"rivers": {"R1": "The Amber"}, "lakes": {"K1": "Ormwater"},
                       "lake_sites": [{"row": 30, "col": 40, "name": "Ormwater"}]},
             "rivers": [{"rank": 1, "mouth": f"{abs(mouth_lat):.3f}°{'N' if mouth_lat >= 0 else 'S'} "
                                             f"{abs(mouth_lon):.3f}°{'E' if mouth_lon >= 0 else 'W'}"}],
             "grid_shape": (36, 72), "physiography": {}, "landmass_labels": {},
             "lake_ids": world_ids}
    cf.adopt_world(features, frame, world, 4)
    assert rivers[(100, 119)]["world"]["name"] == "The Amber"
    assert lakes[7]["world"]["name"] == "Ormwater"
    assert "world" not in lakes[FINE_ID_BASE + 5] and "world" not in rivers[(99, 92)]
    namer = _namer()
    cnames.name_features(namer, features, lambda feature: 0)
    assert rivers[(100, 119)]["name"]["name"] == "The Amber"
    assert tributary["nameable"] and tributary["name"]["named_by"] == "continent"


def test_only_features_big_enough_at_the_level_are_named():
    features = cf.extract(_sheet(), CELL_KM)
    for feature in features:
        if feature["kind"] == "peak":
            assert feature["nameable"] == (feature["prominence_m"] >= cf.PEAK_NAME_M)
        elif feature["kind"] in cf.NAME_CELLS and feature["kind"] not in ("river", "tributary"):
            if feature["size_cells"] < cf.NAME_CELLS[feature["kind"]]:
                assert not feature["nameable"]
    # A finer level resolves lesser summits and names them.
    fine = cf.extract(_sheet(), CELL_KM / 2, level="fine")
    assert len(_by_kind(fine, "peak")) >= len(_by_kind(features, "peak"))


def test_a_features_data_reads_the_fine_fields():
    fields = _sheet()
    features = cf.extract(fields, CELL_KM)
    forest = _by_kind(features, "forest")[0]
    data = cf.measure(forest, fields, CELL_KM, hydrology=False,
                      realm_names={0: "Westmarch", 1: "Eastmarch"}, fine=cf.SHEET_FIELDS)
    assert data["area_km2"] == pytest.approx(forest["size_cells"] * CELL_KM ** 2)
    assert set(data["height_m"]) == {"min", "mean", "max"}
    assert data["length_km"] > 0
    assert set(data["climate"]) >= {"temp_annual_c", "temp_warmest_c", "temp_coldest_c",
                                    "precip_mm", "aridity"}
    assert data["biome"]["dominant"] == "Temperate broadleaf forest"
    assert data["biome"]["basis"] == "world"
    assert {row["name"] for row in data["realm"]["shares"]} == {"Westmarch", "Eastmarch"}
    peak = sorted(_by_kind(features, "peak"), key=lambda f: f["rank"])[0]
    peak_data = cf.measure(peak, fields, CELL_KM, hydrology=False, realm_names={})
    assert peak_data["prominence_m"] == peak["prominence_m"]


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

SUMMARY = {"names": {
    "languages": {"C1": "vahlen", "C2": "qadir"},
    "language_intent": {"ancient_family": "aeloria"},
    "realms": {"C1": "Westmarch", "C2": "Eastmarch"},
    "ranges": {"M1": "The Spine of Orm"},
    "etymology": {"ranges": {"M1": {"name": "The Spine of Orm", "gloss": "spine of the worm",
                                    "say": "ORM", "lang": "vahlen"}}},
}}


def _namer(seed=11):
    return cnames.ContinentNamer("/nonexistent", 1, seed=seed, summary=SUMMARY, specs={})


def _named(seed=11):
    features = cf.extract(_sheet(), CELL_KM)
    for feature in features:
        if feature["kind"] == "range":
            feature["world"] = {"id": "M1", "name": "The Spine of Orm", "bucket": "ranges"}
    realm = _sheet()["realm"]

    def realm_at(feature):
        return int(realm[tuple(feature["anchor"])]) if realm[tuple(feature["anchor"])] >= 0 else None

    cnames.name_features(_namer(seed), features, realm_at)
    return features, realm_at


def test_names_are_deterministic_by_feature_and_in_the_realms_tongue():
    first, realm_at = _named()
    second, _ = _named()
    assert [(f["id"], f.get("name")) for f in first] == [(f["id"], f.get("name")) for f in second]
    named = [f for f in first if f.get("name") and f["name"]["named_by"] == "continent"]
    assert named
    for feature in named:
        realm = realm_at(feature)
        want = {0: "vahlen", 1: "qadir"}.get(realm, "aeloria")
        assert feature["name"]["language"] == want
        assert feature["name"].get("meaning")
    # Another world's seed names the same ground otherwise.
    other, _ = _named(seed=12)
    assert [f.get("name") for f in other] != [f.get("name") for f in first]


def test_world_features_keep_their_names_and_meanings():
    features, _ = _named()
    spine = [f for f in features if f["kind"] == "range"][0]
    assert spine["name"] == {"name": "The Spine of Orm", "named_by": "world",
                             "meaning": "spine of the worm", "say": "ORM", "language": "vahlen"}
    # A world name the author has changed since keeps no stale meaning.
    assert cnames.world_etymology(SUMMARY["names"], "ranges", "M1", "Orm's Back") == {}


def test_names_are_unique_within_realm_and_kind():
    namer = _namer()
    features = [{"id": f"cove-{i}-0", "kind": "cove", "rank": i + 1, "nameable": True,
                 "anchor": [i, 0]} for i in range(150)]
    cnames.name_features(namer, features, lambda feature: 0)
    names = [f["name"]["name"].casefold() for f in features]
    assert len(names) == len(set(names))
    assert not set(names) & namer.world_taken


def test_lakes_are_found_each_in_its_own_box_and_hold_only_their_cells():
    """Two lakes that touch stay two, a lake in two pieces is two, in the
    order a frame-wide pass per lake gave; and every lake's cells are its
    own array, not a view keeping the whole frame's sort alive (a
    continent's catalogue held gigabytes of those)."""
    lake = np.zeros((40, 50), dtype=bool)
    ids = np.full((40, 50), -1, dtype=np.int64)
    lake[5:15, 5:15] = True
    ids[5:15, 5:10] = 7
    ids[5:15, 10:15] = 3          # touches lake 7 along a column
    lake[25:30, 30:45] = True
    ids[25:30, 30:36] = 7         # lake 7 again, in two pieces either side of lake 9
    ids[25:30, 36:39] = 9
    ids[25:30, 39:45] = 7
    found = cf._lakes({"lake": lake, "lake_id": ids}, {"lake": 4})
    assert [(f["lake_id"], int(f["cells"][0])) for f in found] == [
        (3, 5 * 50 + 10), (7, 5 * 50 + 5), (7, 25 * 50 + 30), (7, 25 * 50 + 39),
        (9, 25 * 50 + 36)]
    for feature in found:
        rows, cols = np.divmod(feature["cells"], 50)
        assert (ids[rows, cols] == feature["lake_id"]).all()
        assert feature["cells"].base is None
    assert sum(f["size_cells"] for f in found) == int(lake.sum())
