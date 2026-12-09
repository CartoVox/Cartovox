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
