"""What a GIS file must hold of the world: every island, lake shape and name."""
import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from studio_routes.world_exports import _features_document
from world import vector_map as vm
from world.coastline import land_polygons
from world.kml_export import places_kml

COLUMNS, ROWS = 72, 36
LABELS = [{"text": "Río Лес 長江", "kind": "river", "lon": 20.0, "lat": 12.0},
          {"text": "Old Heights", "kind": "range", "lon": 30.0, "lat": -10.0},
          {"text": "Still Sea", "kind": "water", "lon": -120.0, "lat": 0.0}]


def area(ring):
    ring = np.asarray(ring)
    return abs(np.sum(ring[:-1, 0] * ring[1:, 1] - ring[1:, 0] * ring[:-1, 1])) / 2


@pytest.fixture
def world(tmp_path):
    land = np.zeros((ROWS, COLUMNS), dtype=bool)
    land[10:26, 34:50] = True
    land[5, 5] = land[30, 71] = True            # two islands of one cell
    lake, number = np.zeros_like(land), np.full(land.shape, -1, np.int32)
    lake[14, 38:44], number[14, 38:44] = True, 7        # a thin lake
    lake[20:23, 40:43], number[20:23, 40:43] = True, 9
    lake[21, 41], number[21, 41] = False, -1            # with an island in it
    lake[24, 36], number[24, 36] = True, 11             # and one of one cell
    elevation = np.where(land, 200.0, -5000.0).astype(np.float32)
    np.savez_compressed(tmp_path / "world_data.npz", elevation=elevation, land=land, lake=lake, lake_id=number,
                        realm=np.where(land, 0, -1).astype(np.int16), biome_id=land.astype(np.int16),
                        salt_pan=np.zeros_like(land), is_river=np.zeros_like(land),
                        drainage_km2=np.zeros_like(elevation))
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "planet": {"radius_km": 6100.0},
        "names": {"world": "Test", "lake_sites": [{"row": 14, "col": 40, "name": "Mirror", "lake_id": 7}],
                  "oceans": {"O1": "Deep Water"},
                  "ocean_sites": [{"row": 5, "col": 1, "name": "Deep Water"}]}}))
    (tmp_path / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": "p1", "name": "Hidden <Door>", "lat": 1.0, "lon": 2.0, "description": "Behind the fall"}]}))
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps({"drawn_canvas": {"labels": LABELS}}))
    return tmp_path


def by_type(world):
    out = {}
    for feature in _features_document(str(world))["features"]:
        out.setdefault(feature["properties"].get("type"), []).append(feature)
    return out


def test_an_island_of_one_cell_is_in_the_coastline(world):
    land = by_type(world)["Land"][0]
    assert land["properties"]["landmass_count"] == 3
    islands = [rings[0] for rings in land["geometry"]["coordinates"] if area(rings[0]) < 30]
    assert sorted((min(p[0] for p in ring), max(p[1] for p in ring)) for ring in islands) == [(-155., 65.), (175., -60.)]
    assert all(area(ring) == 25.0 for ring in islands)


def test_a_one_cell_hole_and_a_whole_mask_are_traced():
    mask = np.ones((6, 8), dtype=bool)
    mask[3, 3] = False
    (rings,), = [land_polygons(mask)]
    assert len(rings) == 2 and area(rings[1]) == pytest.approx((360 / 8) * (180 / 6))


def test_every_lake_has_its_shape_number_and_name(world):
    lakes = {row["properties"]["lake_id"]: row for row in by_type(world)["Lake"]}
    assert set(lakes) == {7, 9, 11}
    assert lakes[7]["properties"]["name"] == "Mirror" and lakes[7]["properties"]["cells"] == 6
    assert "name" not in lakes[9]["properties"]
    assert [len(rings) for rings in lakes[9]["geometry"]["coordinates"]] == [2]
    west, south, east, north = -180 + 38 * 5, 90 - 15 * 5, -180 + 44 * 5, 90 - 14 * 5
    points = np.asarray(lakes[7]["geometry"]["coordinates"][0][0])
    assert points.min(0).tolist() == [west, south] and points.max(0).tolist() == [east, north]


def test_the_names_on_the_map_are_in_the_geojson_and_the_kml(world):
    rows = by_type(world)
    assert [(f["properties"]["name"], f["geometry"]["coordinates"]) for f in rows["Label"]] \
        == [(row["text"], [row["lon"], row["lat"]]) for row in LABELS]
    assert [f["properties"]["name"] for f in rows["Ocean"]] == ["Deep Water"]
    root = ET.fromstring(places_kml(str(world))["kml"].encode())
    folders = {folder.find("{*}name").text: [mark.find("{*}name").text for mark in folder.iter("{http://www.opengis.net/kml/2.2}Placemark")]
               for folder in root.iter("{http://www.opengis.net/kml/2.2}Folder")}
    assert folders["Your labels"] == [row["text"] for row in LABELS]
    assert folders["Story pins"] == ["Hidden <Door>"]


@pytest.mark.parametrize("style", ("standard", "wall"))
def test_the_vector_map_letters_the_authors_own_labels(world, style):
    text = vm.to_svg(vm.build_vector_map(str(world), style=style))
    assert "Río Лес 長江" in text and "OLD HEIGHTS" in text and "Still Sea" in text


def test_a_sea_name_stands_out_from_deep_water_and_inside_the_globe(world):
    builder = vm._Builder(str(world), vm.clean_options(projection="robinson"))
    layer = vm.Layer("w", "w")
    builder._water_labels(layer, ("ocean_sites",))
    label, = layer.items
    assert label.fill != vm.WATER_TEXT
    left, top, width, height = builder.box
    half = builder._text_width(label.text, label.size, label.spacing) / 2
    for x in (label.x - half, label.x + half):
        assert builder.lens.inverse(np.array([(x - left) / width]), np.array([(label.y - top) / height]))[2][0]


def test_the_vector_bundle_holds_the_same_features_as_the_geojson_export(world):
    """It sent the zip saved at the build: no towns, realms, lakes or pins,
    and nothing edited since."""
    import os
    import zipfile
    from studio_routes.world_exports import get_geojson, get_vector_zip
    (world / "vectors").mkdir()
    (world / "vectors" / "world_map.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'><path/></svg>")
    answer = get_vector_zip("w", str(world), {}, {})
    assert answer.status == 200 and answer.remove_after
    with zipfile.ZipFile(answer.path) as archive:
        assert archive.namelist() == ["world_map.svg", "world_features.geojson"]
        document = json.loads(archive.read("world_features.geojson"))
    os.unlink(answer.path)
    with open(get_geojson("w", str(world), {}, {}).path, encoding="utf-8") as stream:
        assert document == json.load(stream)
    assert {"Lake", "Label"} <= {feature["properties"]["type"] for feature in document["features"]}


def test_a_reader_with_a_limit_meets_the_great_things_first():
    from world.gis_places import reading_order
    rows = [("Division", {}), ("River Reach", {"mean_discharge_m3s": 3.0}), ("Road", {"route_class": "track"}),
            ("River Reach", {"mean_discharge_m3s": 900.0}), ("Label", {}), ("Road", {"route_class": "trunk"}),
            ("Town", {}), ("Land", {})]
    features = [{"properties": {"type": kind, **more}} for kind, more in rows]
    features.sort(key=reading_order)
    kinds = [row["properties"]["type"] for row in features]
    assert kinds[:3] == ["Land", "Town", "Label"] and kinds[-1] == "Division"
    assert [row["properties"]["mean_discharge_m3s"] for row in features
            if row["properties"]["type"] == "River Reach"] == [900.0, 3.0]
    assert [row["properties"]["route_class"] for row in features
            if row["properties"]["type"] == "Road"] == ["trunk", "track"]
