"""Named places as KML: one folder per kind, positions in the world's own degrees."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from test_gazetteer import build_world
from world.gazetteer import build_gazetteer_index
from world.kml_export import places_kml

NS = {"k": "http://www.opengis.net/kml/2.2"}


def test_every_placed_entry_becomes_a_placemark_in_its_kinds_folder(tmp_path):
    world = str(build_world(tmp_path))
    result = places_kml(world)
    root = ET.fromstring(result["kml"].encode("utf-8"))
    document = root.find("k:Document", NS)
    entries = [row for row in build_gazetteer_index(world)["entries"]
               if row.get("lat") is not None and row.get("lon") is not None]
    placemarks = [mark for mark in document.findall("k:Folder/k:Placemark", NS)
                  if mark.find("k:Point", NS) is not None]
    assert len(placemarks) == len(entries) == sum(result["counts"].values())
    by_id = {mark.find("k:ExtendedData/k:Data/k:value", NS).text: mark for mark in placemarks}
    for entry in entries:
        mark = by_id[entry["id"]]
        assert mark.find("k:name", NS).text == entry["name"]
        lon, lat, height = (float(v) for v in mark.find("k:Point/k:coordinates", NS).text.split(","))
        assert abs(lon - entry["lon"]) < 1e-4 and abs(lat - entry["lat"]) < 1e-4 and height == 0
    folders = [folder.find("k:name", NS).text for folder in document.findall("k:Folder", NS)]
    assert "Settlement" in folders and len(folders) == len(set(folders))
    assert folders[-2:] == ["Roads", "Sea lanes"]
    assert "radius is" in document.find("k:description", NS).text


def test_names_are_escaped_and_the_route_serves_the_file(tmp_path):
    import json
    from studio_routes.parsers import FileResponse
    from studio_routes.world_exports import dispatch_world_export_route
    world_path = build_world(tmp_path)
    summary = json.loads((world_path / "world_summary.json").read_text())
    summary["names"]["cities"]["C1"] = "Salt & <Smoke>"
    (world_path / "world_summary.json").write_text(json.dumps(summary))
    kml = places_kml(str(world_path))["kml"]
    assert "Salt &amp; &lt;Smoke&gt;" in kml
    ET.fromstring(kml.encode("utf-8"))
    response = dispatch_world_export_route(f"/api/worlds/{world_path.name}/export/kml", query={},
                                           worlds_root=str(world_path.parent))
    assert isinstance(response, FileResponse)
    # Named for the world (world_ids.export_stem), not its folder id.
    assert response.download_name == "testland_places.kml"
    assert response.content_type == "application/vnd.google-earth.kml+xml"
    assert open(response.path, encoding="utf-8").read() == kml


def _lines(placemark):
    return [[tuple(float(v) for v in point.split(","))
             for point in line.text.split()]
            for line in placemark.iter(f"{{{NS['k']}}}coordinates")]


def test_roads_and_sea_lanes_are_lines_in_their_own_folders(tmp_path):
    """Every road and sea lane, named and ranked, the author's apart, cut at the date line."""
    import json
    world_path = build_world(tmp_path)
    path = world_path / "world_features.geojson"
    features = json.loads(path.read_text())
    # A road the author drew, crossing the date line: the GeoJSON export cuts
    # it at the seam as two lines, with no point on the meridian.
    features["features"].append({
        "type": "Feature",
        "properties": {"id": "road_2", "name": "The Long Ferry Road", "type": "Road",
                       "route_class": "track", "source": "author", "edit_id": "edit_canvas_road_001",
                       "endpoints": ["C1"], "length_km": 210.0},
        "geometry": {"type": "MultiLineString", "coordinates": [
            [[176.0, 10.0], [178.0, 11.0], [179.5, 12.0]],
            [[-179.5, 13.0], [-178.0, 14.0]]]}})
    # A sea lane an imported Azgaar map brought: the author's, apart likewise.
    features["features"].append({
        "type": "Feature",
        "properties": {"id": "sea_lane_2", "name": "The Salt Crossing", "type": "Sea Lane",
                       "route_class": "sea_lane", "source": "author",
                       "edit_id": "edit_azgaar_lane_001", "origin": "azgaar",
                       "endpoints": [], "length_km": 90.0},
        "geometry": {"type": "LineString", "coordinates": [[10.0, 0.0], [11.0, 0.5]]}})
    path.write_text(json.dumps(features))
    result = places_kml(str(world_path))
    assert result["routes"] == {"roads": 2, "your_roads": 1, "sea_lanes": 2,
                                "your_sea_lanes": 1}
    root = ET.fromstring(result["kml"].encode("utf-8"))
    document = root.find("k:Document", NS)
    roads = next(folder for folder in document.findall("k:Folder", NS)
                 if folder.find("k:name", NS).text == "Roads")
    groups = {folder.find("k:name", NS).text: folder.findall("k:Placemark", NS)
              for folder in roads.findall("k:Folder", NS)}
    assert set(groups) == {"Your roads", "Generated roads"}
    (generated,), (yours,) = groups["Generated roads"], groups["Your roads"]
    assert generated.find("k:name", NS).text == "The Vale Road"
    assert generated.find("k:styleUrl", NS).text == "#road-trunk"
    assert generated.find("k:description", NS).text == "Trunk road · 640 km"
    data = {row.get("name"): row.find("k:value", NS).text
            for row in generated.findall("k:ExtendedData/k:Data", NS)}
    assert data == {"cartovox_id": "road_1", "rank": "trunk", "source": "generated",
                    "length_km": "640.0"}
    assert generated.find("k:LineString/k:tessellate", NS).text == "1"

    # The author's road: cut once, both pieces meeting on the meridian.
    assert yours.find("k:name", NS).text == "The Long Ferry Road"
    assert yours.find("k:description", NS).text == "Track · yours · 210 km"
    assert yours.find("k:styleUrl", NS).text == "#road-track"
    assert yours.find("k:MultiGeometry", NS) is not None
    first, second = _lines(yours)
    assert first[0][:2] == (176.0, 10.0) and first[-1][0] == 180.0
    assert second[0][0] == -180.0 and second[-1][:2] == (-178.0, 14.0)
    assert first[-1][1] == second[0][1] == 12.5
    for line in (first, second):
        assert all(abs(b[0] - a[0]) < 180 for a, b in zip(line, line[1:]))

    lanes = next(folder for folder in document.findall("k:Folder", NS)
                 if folder.find("k:name", NS).text == "Sea lanes")
    groups = {folder.find("k:name", NS).text: folder.findall("k:Placemark", NS)
              for folder in lanes.findall("k:Folder", NS)}
    assert set(groups) == {"Your sea lanes", "Generated sea lanes"}
    (lane,), (own,) = groups["Generated sea lanes"], groups["Your sea lanes"]
    assert own.find("k:name", NS).text == "The Salt Crossing"
    assert own.find("k:description", NS).text == "Sea lane · yours · 90 km"
    data = {row.get("name"): row.find("k:value", NS).text
            for row in own.findall("k:ExtendedData/k:Data", NS)}
    assert (data["source"], data["origin"]) == ("author", "azgaar")
    assert lane.find("k:name", NS).text == "The Grey Passage"
    assert lane.find("k:styleUrl", NS).text == "#sea-lane"
    assert len(_lines(lane)[0]) == 3
    # Every line's style is declared in the document.
    styles = {style.get("id") for style in document.findall("k:Style", NS)}
    assert {"road-trunk", "road-track", "sea-lane"} <= styles


def test_the_date_line_split_keeps_ordinary_lines_whole():
    from world.kml_export import split_at_antimeridian
    assert split_at_antimeridian([[0, 0], [10, 0], [20, 5]]) == [[[0.0, 0.0], [10.0, 0.0], [20.0, 5.0]]]
    westward = split_at_antimeridian([[-170, 0], [170, 10]])
    assert westward == [[[-170.0, 0.0], [-180.0, 5.0]], [[180.0, 5.0], [170.0, 10.0]]]
    assert split_at_antimeridian([[5, 5]]) == []
