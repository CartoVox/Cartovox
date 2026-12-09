"""Earth labels use the local map's location and the host's matched watercourses."""
from types import SimpleNamespace

import numpy as np

from world import region_gazetteer


def test_real_landmark_is_searchable_and_opens_its_region_card(monkeypatch):
    feature = {"id": "earth-ranges-1", "name": "Alps", "kind": "range", "rank": 1,
               "source": "Natural Earth", "group": "land", "at": [.5, .25], "latlon": [46.5, 10.]}
    record = {"earth_features": [feature], "places": [], "divisions": [],
              "frame": {"height": 20, "width": 40}}
    monkeypatch.setattr(region_gazetteer.rp, "read", lambda *_: record)
    rows = region_gazetteer.feature_list("host", "region", query="alps")
    assert rows["features"] == [feature]
    assert region_gazetteer.feature_list("host", "region", kind="lake")["features"] == []
    card = region_gazetteer.dossier("host", "region", feature["id"])
    assert card["name"] == "Alps" and card["latlon"] == [46.5, 10.]
    assert card["naming"]["named_by"] == "Natural Earth"


def test_clipped_reference_and_simulated_coincidence():
    from world.earth_region_names import Reference, location_features
    from world.biomes import BIOME_INDEX
    h, w = 6, 12
    lat, lon = np.meshgrid(90 - (np.arange(h) + .5) * 180 / h,
                           -180 + (np.arange(w) + .5) * 360 / w, indexing="ij")
    inside = np.ones((h, w), bool)
    inside[:, :2] = False
    mask = np.zeros((h, w), np.uint16)
    mask[2:4, :] = 1
    lake = mask > 0
    river = np.zeros_like(lake)
    river[:, 4] = True  # A crossing is insufficient.
    ground = SimpleNamespace(lat=lat, lon=lon, inside=inside, river=river, lake=lake, dry=~lake,
                             fields={"aridity": np.ones((h, w))},
                             world={"biome_id": np.full((h, w), BIOME_INDEX["hot_desert"])},
                             fraction=lambda r,c: [c/w,r/h], finest_cell=lambda r,c:[r,c],
                             latlon=lambda r,c:(lat[r,c],lon[r,c]))
    source = Reference({b: ["", n] for b,n in (("rivers","Nile"),("ranges","Alps"),("lakes","Victoria"),
                                        ("deserts","Sahara"))}, {},
              {b: mask for b in ("rivers","ranges","lakes","deserts")}, "test")
    host = {"rivers": {"R1":"Nile"}, "lakes": {"L1":"Victoria"}, "deserts": {"D1":"Sahara"}}
    assert {r["name"] for r in location_features(ground, host, "named", source)} == {"Alps","Victoria"}
    observed = location_features(ground, {}, "observed", source)
    assert {r["name"] for r in observed} == {"Nile","Alps","Victoria","Sahara"}
    assert all(inside[tuple(r["cell"])] for r in observed)
    ground.dry = inside.copy()
    assert "Sahara" not in {r["name"] for r in location_features(ground, host, "named", source)}
    ground.fields["aridity"][:] = 0.25
    assert "Sahara" in {r["name"] for r in location_features(ground, host, "named", source)}
    ground.river = lake
    assert "Nile" in {r["name"] for r in location_features(ground, host, "named", source)}


def test_earth_uses_the_survey_and_keeps_explicit_author_choices(tmp_path):
    import json
    from world.own_region_maps import natural_names

    from world.own_regions import natural_id
    rows = [{"id": natural_id(i), "name": f"Generated {i + 1}"} for i in range(3)]
    (tmp_path / "physiography.json").write_text(json.dumps({"regions": rows}))
    registry = [{"type": "regions", "feature_id": row["id"], "status": status, "canonical": name}
                for row, status, name in zip(rows, ("generated", "accepted", "locked"),
                                             ("Generated 1", "My valley", "My coast"))]
    (tmp_path / "name_registry.json").write_text(json.dumps({"records": registry}))
    assert [row["name"] for row in natural_names(str(tmp_path), author_only=True).values()] == [
        "My valley", "My coast"]
    assert len(natural_names(str(tmp_path))) == 3


def test_observed_survey_supplements_reaches_shores_and_summit_heights(monkeypatch):
    import io
    import json
    import sys
    from world import earth_region_names as earth

    def archive(**values):
        blob = io.BytesIO()
        np.savez(blob, **values)
        return blob.getvalue()

    labels = {"ranges": ["", "Alps"], "rivers": ["", "Rhine"], "lakes": ["", "Alpine lake"],
              "geography": ["", "Alps", "Plateau"]}
    fields = {key: np.zeros((2, 4), int) for key in labels}
    fields["ranges"][0, 0] = fields["rivers"][0, 1] = 1
    fields["geography"][0, :2] = [1, 2]
    sources = archive(names=json.dumps({}))
    survey = archive(feature_names=json.dumps(labels), **fields,
                     lake_shore_id=[[0, 1, 0, 0], [0, 0, 0, 1]], lake_sixteenths=[[0, 4, 0, 0], [0]*4],
                     sword_names=json.dumps(["", "Rhine", "Tributary"]), sword_labels=[[0, 1, 2, 0], [0]*4],
                     summits=json.dumps([[0, 45, "Summit", 4810, 1], [0, -45, "Legacy summit"]]))
    module = SimpleNamespace(MANIFEST="manifest", open_bundle=lambda: np.load(io.BytesIO(survey)))
    monkeypatch.setitem(sys.modules, "world.observed_earth", module)
    monkeypatch.setattr(earth, "_asset", lambda key: json.dumps({"bundle": {"sha256": "test"}})
                        if key == "manifest" else sources)
    source = earth.reference.__wrapped__("observed")
    lat, lon = np.meshgrid([45., -45.], [-135., -45., 45., 135.], indexing="ij")
    ground = SimpleNamespace(lat=lat, lon=lon, inside=np.ones((2, 4), bool),
                             fraction=lambda r,c: [c/4, r/2], finest_cell=lambda r,c: [r,c],
                             latlon=lambda r,c: [lat[r,c], lon[r,c]], cell_of=lambda y,x: (int(y < 0), 2))
    rows = earth.location_features(ground, {}, "observed", source)
    assert sorted(r["name"] for r in rows) == sorted(["Alps", "Rhine", "Plateau", "Tributary", "Alpine lake",
                                                       "Summit", "Legacy summit"])
    by_name = {r["name"]: r for r in rows}
    assert by_name["Tributary"]["source"] == "SWOT River Database (SWORD)"
    assert by_name["Alpine lake"]["size_cells"] == 1
    monkeypatch.setattr(region_gazetteer.rp, "read", lambda *_: {"earth_features": rows})
    card = region_gazetteer.dossier("host", "region", by_name["Summit"]["id"])
    assert card["latlon"] == [45, 0] and card["data"]["height_m"] == 4810


def test_releasing_a_region_frees_its_survey_and_preview():
    from studio_routes.earth import _preview
    from world import earth_region_names, read_caches

    earth_region_names.reference("named")
    _preview(180)
    assert earth_region_names.reference.cache_info().currsize and _preview.cache_info().currsize
    read_caches.release()
    assert earth_region_names.reference.cache_info().currsize == _preview.cache_info().currsize == 0


def test_small_observed_lake_uses_a_wet_subcell_inside_the_window(monkeypatch):
    import sys
    from world import earth_region_names as earth

    mask = np.array([[1, 0]], dtype=np.uint16)
    bits = np.zeros((4, 1, 2), dtype=np.uint64)
    bits[1, 0, 0] = 1  # Fifth subcell row, first column of the western source cell.
    source = earth.Reference({"lakes": ["", "Small lake"]}, {}, {"lakes": mask}, "test", (), bits)
    def sample(bits_, x, y):
        assert bits_ is bits
        np.testing.assert_array_equal(x, [[0, 1]])
        np.testing.assert_array_equal(y, [[0, 0]])
        return np.array([[False, False]])
    monkeypatch.setitem(sys.modules, "world.observed_earth", SimpleNamespace(sample_shoreline=sample))
    ground = SimpleNamespace(lat=np.zeros((1, 2)), lon=np.array([[-90., 90.]]),
                             inside=np.array([[True, True]]), fraction=lambda r,c: [c/2, .5],
                             finest_cell=lambda r,c: [r, c], cell_of=lambda lat,lon: (0, 0))
    row, = earth.location_features(ground, {}, "observed", source)
    assert row["latlon"] == [39.375, -174.375]
    assert row["cell"] == [0, 0] and row["size_cells"] == 1
    ground.cell_of = lambda lat,lon: None
    assert earth.location_features(ground, {}, "observed", source) == []
