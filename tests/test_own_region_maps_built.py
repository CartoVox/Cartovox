"""The author's own regions on a built continent and a built region map:
drawn on the map's own plane, named among its names, found by its Find
places, carded and given an atlas plate there (world/own_region_maps.py)."""

from __future__ import annotations

import json

import numpy as np

from tests.test_continent_labels import _saved_world, small_tiles  # noqa: F401
from tests.test_own_region_maps import _plane_ring
from tests.test_region_maps import small_levels  # noqa: F401
from tests.test_region_peoples import settled  # noqa: F401
from world import own_region_maps as orm
from world import own_regions as own


def _body(response):
    return response.body if isinstance(response.body, dict) else json.loads(response.body)


def test_a_region_drawn_on_a_continent_is_named_found_and_carded_there(tmp_path, small_tiles):  # noqa: F811
    from studio_routes.world_reference_reads import get_continent_feature, get_continent_features
    from world import continent_atlas as ca
    from world import continent_gazetteer as gz
    from world import continent_generation as gen
    world = _saved_world(tmp_path)
    path = str(world)
    gen.generate(path, 1, workers=1)
    params = {"path": "1"}
    read = orm.read_map(path, "continent:1")
    frame = read["ground"].frame
    half_w, half_h = frame.w * frame.cell_km / 4, frame.h * frame.cell_km / 4
    ring = _plane_ring(frame, [(-half_w, half_h), (half_w, half_h), (half_w, -half_h), (-half_w, -half_h)])
    listing = own.change(path, {"action": "create", "revision": 0, "name": "The Middle March",
                                "map": "continent:1", "shape": {"ring": ring}})
    assert listing["map"] == "continent:1" and listing["regions"][0]["area_km2"] > 0
    # Only the natural regions this continent holds are listed on it.
    assert {row["id"] for row in listing["natural"]} <= {"phys_0000", "phys_0001"}
    own.change(path, {"action": "update", "revision": 1, "id": "own_0001", "plate": True})
    own.change(path, {"action": "hide", "revision": 2, "id": "phys_0001"})

    listed = _body(get_continent_features("world_c6", path, {}, params))
    kinds = {row["kind"]: row for row in listed["features"]}
    assert kinds["author_region"]["name"] == "The Middle March"
    names = {row["name"] for row in listed["features"] if row["kind"] == "region"}
    assert "The Southern Weald" not in names and "The Northern Heights" in names
    card = _body(get_continent_feature("world_c6", path, {"id": ["own_0001"]}, params))
    assert card["kind"] == "author_region" and card["own_kind"] == "cultural"
    cat = gz.catalogue(path, 1)
    assert any(label.get("feature") == "own_0001" for label in cat["labels"]["labels"])
    plates = ca.series(cat, "Ostmark")
    assert any(plate["kind"] == "own_region" and plate["id"] == "own_0001" for plate in plates)
    # Renamed: the names follow without the continent being read again.
    own.change(path, {"action": "update", "revision": 3, "id": "own_0001", "name": "The Marches"})
    assert gz.catalogue(path, 1)["by_id"]["own_0001"]["name"]["name"] == "The Marches"


def test_a_region_drawn_on_a_region_map_is_lettered_found_carded_and_plated(settled):  # noqa: F811
    from world import region_atlas as ra
    from world import region_gazetteer as rgz
    from world import region_peoples as rp
    world, rid, _record, _before = settled
    path = str(world)
    ref = f"region:{rid}:standard"
    frame = orm.read_map(path, ref)["ground"].frame
    centre_x = frame.x_min_km + frame.w * frame.cell_km / 2
    centre_y = frame.y_max_km - frame.h * frame.cell_km / 2
    half = min(frame.w, frame.h) * frame.cell_km / 4
    ring = _plane_ring(frame, [(centre_x - half, centre_y + half), (centre_x + half, centre_y + half),
                               (centre_x + half, centre_y - half), (centre_x - half, centre_y - half)])
    listing = own.change(path, {"action": "create", "revision": 0, "name": "Hollin Vale", "kind": "historical",
                                "map": ref, "shape": {"ring": ring}})
    area = listing["regions"][0]["area_km2"]
    assert area == np.float64(area) and area > 0
    own.change(path, {"action": "update", "revision": 1, "id": "own_0001", "plate": True,
                      "notes": "Where the old kings rode."})
    record = rp.read(path, rid, "standard")
    rows = record.get("own_regions") or []
    assert rows and rows[0]["name"] == "Hollin Vale" and rows[0]["outline"]
    assert any(label.get("feature") == "own_0001" for label in record["labels"]["labels"])
    found = rgz.feature_list(path, rid, query="hollin")
    assert [row["id"] for row in found["features"]] == ["own_0001"]
    card = rgz.dossier(path, rid, "own_0001")
    assert card["kind"] == "author_region" and card["notes"] == "Where the old kings rode."
    assert card["data"]["area_km2"] == area
    plates = ra.series(record, "Kerrow Fells")
    own_plate = next(plate for plate in plates if plate["kind"] == "own_region")
    r0, r1, c0, c1 = own_plate["window"]
    assert 0 <= r0 < r1 <= record["frame"]["height"] and 0 <= c0 < c1 <= record["frame"]["width"]


def test_a_built_region_map_names_the_worlds_natural_region(settled):  # noqa: F811
    """The world's natural region under a built region map is lettered
    there, found and carded; hidden, it leaves the map's names."""
    from world import region_gazetteer as rgz
    from world import region_peoples as rp
    world, rid, _record, _before = settled
    path = str(world)
    (world / "physiography.json").write_text(json.dumps({"schema_version": 1, "regions": [
        {"id": "phys_0001", "name": "The Kerrow Uplands", "label": "cool hills", "landform": "hills",
         "character": "cool"}]}))
    record = rp.read(path, rid, "standard")
    assert [row["id"] for row in record["natural_regions"]] == ["phys_0001"]
    assert any(label.get("feature") == "phys_0001" for label in record["labels"]["labels"])
    assert [row["id"] for row in rgz.feature_list(path, rid, kind="region")["features"]] == ["phys_0001"]
    card = rgz.dossier(path, rid, "phys_0001")
    assert card["name"] == "The Kerrow Uplands" and card["kind"] == "region" and card["data"]["area_km2"] > 0
    own.change(path, {"action": "hide", "revision": 0, "id": "phys_0001"})
    record = rp.read(path, rid, "standard")
    assert not record.get("natural_regions")
    assert not any(label.get("feature") == "phys_0001" for label in record["labels"]["labels"])
