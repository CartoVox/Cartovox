"""The map pack: the Export menu's everyday files in one zip."""

import zipfile

import numpy as np

from studio_routes import world_exports
from studio_routes.parsers import BinaryResponse, FileResponse, JsonResponse


def test_the_pack_holds_each_part_and_says_what_it_left_out(tmp_path, monkeypatch):
    root = tmp_path / "worlds"
    world = root / "world_pack"
    world.mkdir(parents=True)
    np.savez_compressed(world / "world_data.npz", elevation=np.zeros((4, 8)))
    one_off = tmp_path / "one-off.png"
    one_off.write_bytes(b"picture")
    calls = []

    def picture(_id, _dir, query, params):
        calls.append((dict(query), dict(params)))
        return FileResponse(str(one_off), remove_after=True)

    def vector(_id, _dir, query, params):
        calls.append((dict(query), dict(params)))
        return BinaryResponse(b"<svg/>", "image/svg+xml")

    def refused(*_args):
        return JsonResponse({"error": "No tiles here"}, 404)

    monkeypatch.setattr(world_exports, "MAP_PACK", (
        ("maps/relief.png", picture, {"projection": ["equirectangular"]}),
        ("vector/vector-map.pdf", vector, {}),
        ("gis/relief.mbtiles", refused, {}),
    ))
    response = world_exports.dispatch_world_export_route(
        "/api/worlds/world_pack/export/map-pack", query={}, worlds_root=str(root))
    assert isinstance(response, FileResponse) and response.remove_after
    assert response.download_name.endswith("_map_pack.zip")
    archive = zipfile.ZipFile(response.path)
    assert archive.read("maps/relief.png") == b"picture"
    assert archive.read("vector/vector-map.pdf") == b"<svg/>"
    assert "gis/relief.mbtiles" not in archive.namelist()
    readme = archive.read("README.txt").decode()
    assert "gis/relief.mbtiles: No tiles here" in readme
    # Each route is asked as the menu asks it; a part's own one-off file is
    # removed once it is in the pack.
    assert calls[0] == ({"projection": ["equirectangular"]}, {"format": "png"})
    assert calls[1][1] == {"format": "pdf"}
    assert not one_off.exists()


def test_the_geojson_and_geopackage_in_one_download_share_the_coastline(tmp_path, monkeypatch):
    world = tmp_path / "pack"
    world.mkdir()
    np.savez(world / "world_data.npz", land=np.ones((4, 8), dtype=bool))
    reads = []

    def features(folder):
        reads.append(folder)
        return {"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [12, 4]},
             "properties": {"type": "Town", "name": "River mouth"}}]}

    monkeypatch.setattr(world_exports, "_features_document", features)
    monkeypatch.setattr(world_exports, "MAP_PACK", (
        ("gis/features.geojson", None, {}), ("gis/features.gpkg", None, {}),
    ))
    response = world_exports.get_map_pack("pack", str(world), {}, {})
    assert reads == [str(world)]
    with zipfile.ZipFile(response.path) as archive:
        assert set(archive.namelist()) == {"gis/features.geojson", "gis/features.gpkg", "README.txt"}


def test_a_world_without_terrain_has_no_pack(tmp_path):
    root = tmp_path / "worlds"
    (root / "world_empty").mkdir(parents=True)
    response = world_exports.dispatch_world_export_route(
        "/api/worlds/world_empty/export/map-pack", query={}, worlds_root=str(root))
    assert isinstance(response, JsonResponse) and response.status == 404
