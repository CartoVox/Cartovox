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
    placemarks = document.findall("k:Folder/k:Placemark", NS)
    assert len(placemarks) == len(entries) == sum(result["counts"].values())
    by_id = {mark.find("k:ExtendedData/k:Data/k:value", NS).text: mark for mark in placemarks}
    for entry in entries:
        mark = by_id[entry["id"]]
        assert mark.find("k:name", NS).text == entry["name"]
        lon, lat, height = (float(v) for v in mark.find("k:Point/k:coordinates", NS).text.split(","))
        assert abs(lon - entry["lon"]) < 1e-4 and abs(lat - entry["lat"]) < 1e-4 and height == 0
    folders = [folder.find("k:name", NS).text for folder in document.findall("k:Folder", NS)]
    assert "Settlement" in folders and len(folders) == len(set(folders))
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
    assert response.download_name == f"{world_path.name}_places.kml"
    assert response.content_type == "application/vnd.google-earth.kml+xml"
    assert open(response.path, encoding="utf-8").read() == kml
