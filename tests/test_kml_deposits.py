"""KML prospect points agree with the existing deposit model and keep its limits."""
import copy
import hashlib
import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from studio_routes.parsers import FileResponse, JsonResponse
from studio_routes.world_exports import dispatch_world_export_route
from world import deposits, kml_export
from world.kml_export import places_kml
from test_deposits import _world
from test_deposits_fuels import _shelf_fields

NS = {"k": "http://www.opengis.net/kml/2.2"}


def _hashes(world):
    return {path.relative_to(world).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in world.rglob("*") if path.is_file()}


def _points(text):
    root = ET.fromstring(text)
    folder = next(row for row in root.findall("k:Document/k:Folder", NS)
                  if row.find("k:name", NS).text == "Deposits")
    rows = {}
    for mark in folder.findall("k:Folder/k:Placemark", NS):
        data = {row.get("name"): row.find("k:value", NS).text
                for row in mark.findall("k:ExtendedData/k:Data", NS)}
        coordinates = tuple(float(value) for value in mark.find("k:Point/k:coordinates", NS).text.split(","))
        rows[data["cartovox_id"]] = (mark, data, coordinates)
    return rows


@pytest.mark.parametrize("seed", [7, 11])
def test_real_model_minerals_fuels_and_worked_states_export_exactly_without_world_writes(tmp_path, seed):
    world = _world(tmp_path, seed)
    fields, _ = _shelf_fields()
    np.savez_compressed(world / "world_data.npz", **fields)
    expected = deposits.build(str(world))
    assert {row["status"] for row in expected["deposits"]} == {"worked", "undiscovered"}
    assert any(row.get("offshore") for row in expected["deposits"])
    before = _hashes(world)
    deposits._MEMORY.clear()
    result = places_kml(str(world))
    document = ET.fromstring(result["kml"]).find("k:Document", NS)
    style_indexes = [i for i, child in enumerate(document) if child.tag.endswith("}Style")]
    feature_indexes = [i for i, child in enumerate(document) if child.tag.endswith("}Folder")]
    assert max(style_indexes) < min(feature_indexes)  # inherited KML feature styles precede child features
    actual = _points(result["kml"])
    assert set(actual) == {row["id"] for row in expected["deposits"]}
    assert result["deposits"]["count"] == len(actual)
    assert result["deposits"]["worked"] + result["deposits"]["undiscovered"] == len(actual)
    for row in expected["deposits"]:
        mark, data, (lon, lat, altitude) = actual[row["id"]]
        assert (lon, lat) == pytest.approx((row["lon"], row["lat"]), abs=1e-8)
        assert altitude == 0 and mark.find("k:Point/k:altitudeMode", NS).text == "clampToGround"
        assert mark.find("k:name", NS).text == row["label"]
        for field in ("mineral", "grade", "size", "status", "reason"):
            assert data[field] == str(row[field])
        assert data["provenance"] == "modelled potential"
        assert "not measured reserves" in data["limits"]
        if row.get("offshore"):
            assert float(data["sea_floor_depth_m"]) == row["depth_m"]
    assert _hashes(world) == before
    assert not (world / deposits.CACHE_DIR).exists()
    assert places_kml(str(world))["kml"] == result["kml"]


def test_export_uses_current_model_instead_of_stale_deposit_geojson_and_cache(tmp_path):
    world = _world(tmp_path)
    (world / "world_features.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"type": "Deposit", "id": "obsolete", "name": "Old mine"},
        "geometry": {"type": "Point", "coordinates": [0, 0]}}]}))
    old = deposits.world_deposits(str(world))
    fields, _ = _shelf_fields()
    np.savez_compressed(world / "world_data.npz", **fields)
    current = deposits.build(str(world))
    assert deposits.fingerprint(str(world)) != old["fingerprint"]
    before = _hashes(world)
    result = places_kml(str(world))
    assert set(_points(result["kml"])) == {row["id"] for row in current["deposits"]}
    assert "obsolete" not in result["kml"]
    assert _hashes(world) == before  # export does not replace the old optional cache


def test_xml_names_and_reasons_round_trip_and_real_route_download_contains_deposits(tmp_path, monkeypatch):
    world = _world(tmp_path)
    result = deposits.build(str(world))
    result["deposits"][0]["label"] = 'Tin & <Amber> "坑"'
    result["deposits"][0]["reason"] = "Rock & <fluids>"
    monkeypatch.setattr(deposits, "world_deposits", lambda *args, **kwargs: result)
    response = dispatch_world_export_route("/api/worlds/synthetic/export/kml", query={}, worlds_root=str(tmp_path))
    assert isinstance(response, FileResponse)
    assert response.content_type == "application/vnd.google-earth.kml+xml"
    assert response.download_name == "synthetic_places.kml"
    text = (world / "exports/places.kml").read_text()
    mark, data, _ = _points(text)[result["deposits"][0]["id"]]
    assert mark.find("k:name", NS).text == result["deposits"][0]["label"]
    assert data["reason"] == result["deposits"][0]["reason"]


@pytest.mark.parametrize("bad", ["coordinate", "duplicate", "status", "rules", "broken_archive"])
def test_invalid_evidence_refuses_export_and_keeps_previous_download(tmp_path, monkeypatch, bad):
    world = _world(tmp_path)
    export = world / "exports/places.kml"
    export.parent.mkdir()
    export.write_bytes(b"Keep this previous verified download")
    if bad == "broken_archive":
        (world / "world_data.npz").write_bytes(b"bad archive")
        deposits._MEMORY.clear()
    else:
        result = copy.deepcopy(deposits.build(str(world)))
        if bad == "coordinate":
            result["deposits"][0]["lat"] = float("nan")
        elif bad == "duplicate":
            result["deposits"].append(copy.deepcopy(result["deposits"][0]))
        elif bad == "status":
            result["deposits"][0]["worked"] = not result["deposits"][0]["worked"]
        else:
            result["rules_version"] = True
        monkeypatch.setattr(deposits, "world_deposits", lambda *args, **kwargs: result)
    before = _hashes(world)
    response = dispatch_world_export_route("/api/worlds/synthetic/export/kml", query={}, worlds_root=str(tmp_path))
    assert isinstance(response, JsonResponse) and response.status == 400
    assert export.read_bytes() == b"Keep this previous verified download"
    assert _hashes(world) == before


def test_world_without_archive_keeps_places_export_and_explicit_unavailable_reading(tmp_path):
    world = _world(tmp_path)
    (world / "world_data.npz").unlink()
    result = places_kml(str(world))
    assert result["deposits"]["status"] == "unavailable" and result["deposits"]["count"] is None
    assert "no numerical world archive was saved" in result["kml"]
    ET.fromstring(result["kml"])


def test_placing_deposits_does_not_hold_the_app_wide_document_lock(tmp_path, monkeypatch):
    import threading
    from world.document_lock import document_lock
    world = _world(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    model = deposits.build(str(world))
    saved = []
    placed = []

    def slow_model(*args, **kwargs):
        # A save in another world while the deposits are being placed.
        placed.append(True)

        def save():
            with document_lock(str(other), timeout=0.2):
                saved.append(True)
        thread = threading.Thread(target=save)
        thread.start()
        thread.join()
        return model

    monkeypatch.setattr(deposits, "world_deposits", slow_model)
    result = places_kml(str(world))
    # The export places them, and so does the underworld the gazetteer
    # lists; every placement ran unlocked, so every save went through (a
    # save that timed out behind the lock raises in its thread instead).
    assert placed and saved == placed
    assert result["deposits"]["count"] == len(model["deposits"])


def test_deposits_placed_before_a_save_are_placed_again(tmp_path, monkeypatch):
    world = _world(tmp_path)
    stale = copy.deepcopy(deposits.build(str(world)))
    stale["deposits"] = stale["deposits"][:1]
    current = deposits.build(str(world))
    calls = []

    def model(*args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            # The world is saved while its first placement runs.
            summary = json.loads((world / "world_summary.json").read_text())
            (world / "world_summary.json").write_text(json.dumps({**summary, "saved_again": True}))
            return stale
        return current

    # The export's own placements: the gazetteer's underworld reads the
    # deposits too, from memory once the export has placed them.
    monkeypatch.setattr(kml_export, "_deposit_model", model)
    result = places_kml(str(world))
    assert len(calls) == 2
    assert set(_points(result["kml"])) == {row["id"] for row in current["deposits"]}
