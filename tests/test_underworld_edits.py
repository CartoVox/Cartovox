"""UW-1 phase 1: author edits laid over the Underworld reading."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
import sys

import numpy as np
import pytest

from world import underworld, underworld_edits as ue
from world.map_documents import DocumentConflict

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_underworld import (  # noqa: E402
    _AQUIFERS, _deposits, _fields, _lat, _lon, _place, _sites,
)


def _poly(rows, cols):
    r0, r1 = min(rows), max(rows)
    c0, c1 = min(cols), max(cols)
    north = 90.0 - r0 * 180.0 / 90
    south = 90.0 - (r1 + 1) * 180.0 / 90
    west = -180.0 + c0 * 360.0 / 180
    east = -180.0 + (c1 + 1) * 360.0 / 180
    return [
        {"lat": south, "lon": west}, {"lat": south, "lon": east},
        {"lat": north, "lon": east}, {"lat": north, "lon": west},
    ]


def _box(lat, lon, dlat=8.0, dlon=8.0):
    return [
        {"lat": lat - dlat, "lon": lon - dlon}, {"lat": lat - dlat, "lon": lon + dlon},
        {"lat": lat + dlat, "lon": lon + dlon}, {"lat": lat + dlat, "lon": lon - dlon},
    ]


def _base():
    fields = _fields()
    records, grids = underworld.place(fields, seed=7, radius_km=6100.0,
                                      sites=_sites(), deposits=_deposits(),
                                      aquifers=_AQUIFERS)
    return fields, records, grids


def _apply(edits, fields=None):
    if fields is None:
        fields, records, grids = _base()
    else:
        records, grids = underworld.place(fields, seed=7, radius_km=6100.0,
                                          sites=_sites(), deposits=_deposits(),
                                          aquifers=_AQUIFERS)
    report = ue.apply(records, grids, ue.clean_edits(edits), fields=fields, radius_km=6100.0)
    return records, grids, report


def _saved_world(tmp_path):
    from professionalization_world import build_professionalization_world
    return build_professionalization_world(tmp_path)


def test_storage_rejects_bad_edits_and_keeps_stable_ids(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    assert ue.read(str(world)) == {"schema_version": 1, "revision": 0, "edits": []}
    assert not (world / ue.FILE).exists()
    edit = {
        "id": "edit_uw_keep_this_id", "tier": 1, "kind": "add_cavern",
        "cavern_kind": "mega_cavern", "name": "Low Hall", "polygon": _poly((30, 40), (40, 50)),
    }
    saved = ue.write(str(world), {"revision": 0, "edits": [edit]})
    assert saved["revision"] == 1 and saved["edits"][0]["id"] == "edit_uw_keep_this_id"
    assert ue.read(str(world)) == saved
    # Alias shapes (category + action, [lat, lon] corners) normalise to the same schema.
    aliases = ue.clean_edits([
        {"tier": 2, "kind": "cavern", "action": "add", "setting": "karst",
         "polygon": [[30, 40], [30, 50], [35, 50], [35, 40]]},
    ])
    assert aliases[0]["kind"] == "add_cavern" and aliases[0]["cavern_kind"] == "mega_cavern"
    assert aliases[0]["id"].startswith("edit_uw_add_cavern_")
    for bad in (
        [{"id": "a", "tier": 0, "kind": "rename", "target_id": "C1", "name": "x"}],
        [{"id": "a", "tier": 1, "kind": "bogus"}],
        [{"id": "a", "tier": 1, "kind": "add_cavern", "cavern_kind": "moon",
          "polygon": _poly((30, 40), (40, 50))}],
        [{"id": "a", "tier": 1, "kind": "place_portal", "portal_kind": "moon",
          "lat": 0, "lon": 0}],
        [{"id": "a", "tier": 1, "kind": "add_tunnel", "points": [{"lat": 0, "lon": 0}]}],
        [{"id": "a", "tier": 1, "kind": "rename", "target_id": "C1"}],
        [{"id": "a", "tier": 1, "kind": "rename", "target_id": "C1", "name": "x"},
         {"id": "a", "tier": 2, "kind": "rename", "target_id": "C2", "name": "y"}],
    ):
        with pytest.raises(ValueError):
            ue.clean_edits(bad)
    with pytest.raises(DocumentConflict):
        ue.write(str(world), {"revision": 0, "edits": []})
    assert ue.read(str(world))["revision"] == 1
    # An unreadable file is refused, never treated as empty.
    (world / ue.FILE).write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeError):
        ue.read(str(world))


def test_each_edit_kind_is_applied_in_order_with_author_provenance():
    fields, baseline, _grids = _base()
    existing = baseline["caverns"][0]["id"]
    edits = [
        {"id": "e_cavern", "tier": 1, "kind": "add_cavern", "cavern_kind": "rift_chasm",
         "polygon": _poly((30, 35), (40, 46)), "name": "The Painted Hall"},
        {"id": "e_rename_added", "tier": 1, "kind": "rename",
         "target_id": "e_cavern", "name": "The Named Hall"},
        {"id": "e_sea", "tier": 2, "kind": "add_sea",
         "polygon": _poly((50, 60), (75, 95)), "name": "The Sunless Sea"},
        {"id": "e_tunnel", "tier": 1, "kind": "add_tunnel",
         "points": [{"lat": _lat(45), "lon": _lon(60)}, {"lat": _lat(50), "lon": _lon(80)}],
         "name": "The Long Road"},
        {"id": "e_river", "tier": 1, "kind": "add_river",
         "points": [{"lat": _lat(40), "lon": _lon(80)}, {"lat": _lat(38), "lon": _lon(95)}],
         "name": "The Black River"},
        {"id": "e_portal", "tier": 1, "kind": "place_portal", "portal_kind": "cenote",
         "lat": _lat(45), "lon": _lon(110), "name": "The Green Well"},
        {"id": "e_rename", "tier": 1, "kind": "rename", "target_id": existing, "name": "The Author's Hall"},
    ]
    records, grids, report = _apply(edits, fields)
    assert report["unplaced"] == []
    added = {row["id"]: row for row in records["caverns"] + records["seas"] + records["rivers"]
             + records["tunnels"] + records["portals"]}
    assert added["e_cavern"]["source"] == "author"
    assert added["e_cavern"]["name"] == "The Named Hall" and added["e_cavern"]["kind"] == "rift_chasm"
    assert added["e_sea"]["source"] == "author" and added["e_sea"]["name"] == "The Sunless Sea"
    assert added["e_tunnel"]["source"] == "author" and added["e_tunnel"]["name"] == "The Long Road"
    assert added["e_river"]["source"] == "author" and added["e_river"]["name"] == "The Black River"
    assert added["e_portal"]["source"] == "author" and added["e_portal"]["name"] == "The Green Well"
    assert next(row for row in records["caverns"] if row["id"] == existing)["name"] == "The Author's Hall"
    assert {row["id"] for row in records["caverns"] if row["id"] == "e_cavern"}
    # Author passages are in the reading grids and the counts follow.
    assert grids["passage"][35, 43] == underworld.PASSAGE_CAVERN
    assert grids["passage"][55, 88] == underworld.PASSAGE_SEA
    assert (grids["passage"] == underworld.PASSAGE_RIVER).any()
    assert (grids["passage"] == underworld.PASSAGE_TUNNEL).any()
    assert (grids["passage"] == underworld.PASSAGE_PORTAL).any()
    assert records["counts"]["caverns"] == len(records["caverns"])
    assert records["counts"]["seas"] == len(records["seas"])
    # Order matters: an add then rename works; an erase then rename is unplaced.
    records, _grids, report = _apply([
        {"id": "e_add", "tier": 1, "kind": "add_cavern", "cavern_kind": "karst",
         "polygon": _poly((30, 35), (40, 46)), "name": "First"},
        {"id": "e_gone", "tier": 1, "kind": "erase_cavern",
         "polygon": _poly((30, 35), (40, 46)), "cavern_kind": "mega_cavern"},
        {"id": "e_late", "tier": 1, "kind": "rename", "target_id": "e_add", "name": "Too late"},
    ], fields)
    assert not any(row["id"] == "e_add" for row in records["caverns"])
    assert report["unplaced"][0]["id"] == "e_late"


def test_erases_remove_or_clip_derived_caverns_seas_tunnels_and_rivers():
    fields, records, grids = _base()
    assert records["caverns"] and records["seas"] and records["tunnels"] and records["rivers"]
    cavern = records["caverns"][0]
    sea = records["seas"][0]
    tunnel = records["tunnels"][0]
    river = records["rivers"][0]
    tunnel_original = [list(p) for p in tunnel["points"]]
    river_original = [list(p) for p in river["points"]]
    # Convert a polyline segment to lat/lon dicts.
    def point(pair):
        return {"lat": pair[1], "lon": pair[0]}
    tunnel_points = [point(pair) for pair in tunnel["points"]]
    river_points = [point(pair) for pair in river["points"]]
    def box(lat, lon):
        return _poly((max(0, int((90 - lat) / 180 * 90) - 1),
                      min(89, int((90 - lat) / 180 * 90) + 1)),
                     (max(0, int((lon + 180) / 360 * 180) - 1),
                      min(179, int((lon + 180) / 360 * 180) + 1)))
    edits = [
        {"id": "rm_cavern", "tier": 1, "kind": "erase_cavern",
         "polygon": box(cavern["lat"], cavern["lon"])},
        {"id": "rm_sea", "tier": 2, "kind": "erase_sea", "polygon": box(sea["lat"], sea["lon"])},
        {"id": "cut_tunnel", "tier": 1, "kind": "erase_tunnel",
         "points": [tunnel_points[len(tunnel_points) // 2],
                    tunnel_points[min(len(tunnel_points) - 1, len(tunnel_points) // 2 + 1)]]},
        {"id": "cut_river", "tier": 1, "kind": "erase_river",
         "points": [river_points[len(river_points) // 2],
                    river_points[min(len(river_points) - 1, len(river_points) // 2 + 1)]]},
    ]
    report = ue.apply(records, grids, ue.clean_edits(edits), fields=fields, radius_km=6100.0)
    assert report["unplaced"] == []
    assert not any(row["id"] == cavern["id"] for row in records["caverns"])
    assert not any(row["id"] == sea["id"] for row in records["seas"])
    # The line is clipped (fewer points) or removed entirely.
    assert all(len(row.get("points") or []) < len(tunnel_original) or row["id"] != tunnel["id"]
               for row in records["tunnels"])
    assert not any(row["id"] == tunnel["id"] and row.get("points") == tunnel_original
                   for row in records["tunnels"])
    assert not any(row["id"] == river["id"] and row.get("points") == river_original
                   for row in records["rivers"])


def test_portals_snap_to_land_and_unplaced_edits_are_reported_not_deleted(tmp_path):
    fields, records, grids = _base()
    sea_lat, sea_lon = _lat(19), _lon(40)
    edits = [
        {"id": "p_sea", "tier": 1, "kind": "place_portal", "portal_kind": "cenote",
         "lat": sea_lat, "lon": sea_lon, "name": "Snapped Well"},
        {"id": "missing_move", "tier": 1, "kind": "move_portal", "target_id": "P999",
         "lat": _lat(45), "lon": _lon(110)},
        {"id": "missing_remove", "tier": 1, "kind": "remove_portal", "target_id": "P998"},
        {"id": "missing_rename", "tier": 1, "kind": "rename", "target_id": "C999", "name": "Nowhere"},
    ]
    report = ue.apply(records, grids, ue.clean_edits(edits), fields=fields, radius_km=6100.0)
    placed = next(row for row in records["portals"] if row["id"] == "p_sea")
    assert placed["source"] == "author"
    assert _fields()["land"][placed["row"], placed["col"]]
    assert (placed["lat"], placed["lon"]) != (sea_lat, sea_lon)
    assert grids["passage"][placed["row"], placed["col"]] == underworld.PASSAGE_PORTAL
    assert {row["id"] for row in report["unplaced"]} == {
        "missing_move", "missing_remove", "missing_rename"}
    assert {row["id"] for row in records["unplaced_edits"]} == {
        "missing_move", "missing_remove", "missing_rename"}

    # No land at all: the portal is kept in the file and reported unplaced.
    world = _saved_world(tmp_path / "saved")
    cavern = underworld.world_underworld(str(world))[0]["caverns"][0]
    doc = ue.write(str(world), {"revision": 0, "edits": [
        {"id": "sea_portal", "tier": 1, "kind": "place_portal", "portal_kind": "cave_mouth",
         "lat": 89.0, "lon": 0.0},
        {"id": "keep_me", "tier": 1, "kind": "rename", "target_id": cavern["id"], "name": "Still Here"},
    ]})
    reading, _grids = underworld.world_underworld(str(world))
    assert {row["id"] for row in reading.get("unplaced_edits", [])} >= {"sea_portal"}
    assert ue.read(str(world))["revision"] == doc["revision"]
    assert any(row["id"] == "keep_me" for row in ue.read(str(world))["edits"])


def test_author_features_do_not_count_against_derived_caps():
    fields = _fields()
    edits = []
    for index in range(underworld.MAX_CAVERNS + 3):
        row = 24 + (index % 5) * 3
        col = 24 + (index // 5) * 4
        edits.append({
            "id": f"cap_cavern_{index}", "tier": 1, "kind": "add_cavern",
            "cavern_kind": "mega_cavern", "polygon": _poly((row, row + 1), (col, col + 1)),
        })
    for index in range(underworld.MAX_SEAS + 2):
        row, col = 55 + (index % 3), 30 + index * 4
        edits.append({
            "id": f"cap_sea_{index}", "tier": 2, "kind": "add_sea",
            "polygon": _poly((row, row + 1), (col, col + 1)),
        })
    records, _grids, report = _apply(edits, fields)
    assert report["unplaced"] == []
    assert len(records["caverns"]) > underworld.MAX_CAVERNS
    assert len(records["seas"]) > underworld.MAX_SEAS
    assert sum(1 for row in records["caverns"] if row["id"].startswith("cap_cavern_")) == underworld.MAX_CAVERNS + 3


def test_saved_world_cache_invalidation_and_rebuild_survival(tmp_path):
    world = _saved_world(tmp_path / "world")
    base, _grids = underworld.world_underworld(str(world))
    cache_dir = world / ".geosites-cache"
    assert (cache_dir / underworld.CACHE_FILE).is_file()
    assert not (world / ue.FILE).exists()
    base_fp = base["fingerprint"]
    base_json = (cache_dir / underworld.CACHE_FILE).read_bytes()
    base_npz = (cache_dir / underworld.GRID_FILE).read_bytes()

    existing = base["portals"][0] if base["portals"] else base["caverns"][0]
    edit = {"id": "survive_cavern", "tier": 1, "kind": "add_cavern",
            "cavern_kind": "mega_cavern", "name": "Survivor",
            "polygon": _box(0.0, 0.0, 10.0, 10.0)}
    ue.write(str(world), {"revision": 0, "edits": [edit]})
    first, _ = underworld.world_underworld(str(world))
    assert first["fingerprint"] != base_fp
    assert any(row["id"] == "survive_cavern" and row["source"] == "author"
               for row in first["caverns"])
    first_json = (cache_dir / underworld.CACHE_FILE).read_bytes()
    assert first_json != base_json

    # A second edit changes the fingerprint and rewrite the cache.
    ue.write(str(world), {"revision": 1, "edits": [edit, {
        "id": "survive_rename", "tier": 1, "kind": "rename",
        "target_id": "survive_cavern", "name": "Survivor Renamed"}]})
    second, _ = underworld.world_underworld(str(world))
    assert second["fingerprint"] != first["fingerprint"]
    assert next(row for row in second["caverns"] if row["id"] == "survive_cavern")["name"] == "Survivor Renamed"
    assert (cache_dir / underworld.CACHE_FILE).read_bytes() != first_json

    # Copy the world to a sandbox and rebuild its cache from scratch: the
    # lat/lon edits survive because they are stored in the world folder.
    sandbox = tmp_path / "sandbox"
    shutil.copytree(world, sandbox)
    shutil.rmtree(sandbox / ".geosites-cache")
    rebuilt, _ = underworld.world_underworld(str(sandbox))
    assert rebuilt["fingerprint"] == second["fingerprint"]
    assert any(row["id"] == "survive_cavern" and row["name"] == "Survivor Renamed"
               for row in rebuilt["caverns"])


def test_api_get_put_validation_and_stale_revision(tmp_path):
    world = _saved_world(tmp_path / "api")
    root = str(world.parent)
    from studio_routes.world_read import dispatch_world_read_route
    from studio_routes.world_mutations import dispatch_world_mutation_route
    base = dispatch_world_read_route(f"/api/worlds/{world.name}/underworld-edits",
                                     query={}, worlds_root=root)
    assert base.status == 200 and base.body == {"schema_version": 1, "revision": 0, "edits": []}
    body = {"revision": 0, "edits": [{
        "id": "api_cavern", "tier": 1, "kind": "add_cavern", "cavern_kind": "karst",
        "name": "API Hall", "polygon": _box(0.0, 0.0, 10.0, 10.0)}]}
    made = dispatch_world_mutation_route("PUT", f"/api/worlds/{world.name}/underworld-edits",
                                         body=body, worlds_root=root)
    assert made.status == 200 and made.body["revision"] == 1
    assert made.body["edits"][0]["id"] == "api_cavern"
    stale = dispatch_world_mutation_route("PUT", f"/api/worlds/{world.name}/underworld-edits",
                                          body=body, worlds_root=root)
    assert stale.status == 409
    assert stale.body["revision"] == 1 and stale.body["edits"] == made.body["edits"]
    bad = dispatch_world_mutation_route(
        "PUT", f"/api/worlds/{world.name}/underworld-edits",
        body={"revision": 1, "edits": [{"id": "bad", "tier": 1, "kind": "place_portal",
                                        "portal_kind": "moon", "lat": 0, "lon": 0}]},
        worlds_root=root)
    assert bad.status == 400
    assert ue.read(str(world))["revision"] == 1
    # PUT only: the POST dispatcher does not claim the route.
    assert dispatch_world_mutation_route("PATCH", f"/api/worlds/{world.name}/underworld-edits",
                                         body={}, worlds_root=root) is None


def test_neutral_reading_is_unchanged_with_no_edits_file(tmp_path):
    world = _saved_world(tmp_path / "neutral")
    first, grids = underworld.world_underworld(str(world))
    cache = world / ".geosites-cache"
    first_json = (cache / underworld.CACHE_FILE).read_bytes()
    first_npz = (cache / underworld.GRID_FILE).read_bytes()
    second, grids2 = underworld.world_underworld(str(world))
    assert first == second and all(np.array_equal(grids[k], grids2[k]) for k in grids)
    assert (cache / underworld.CACHE_FILE).read_bytes() == first_json
    assert (cache / underworld.GRID_FILE).read_bytes() == first_npz
    assert "underworld_edits" not in first and "unplaced_edits" not in first


def test_portals_can_be_moved_and_removed_by_id():
    fields, records, grids = _base()
    assert len(records["portals"]) >= 2
    first, second = records["portals"][0], records["portals"][1]
    edits = [
        {"id": "move_one", "tier": 3, "kind": "move_portal", "target_id": first["id"],
         "portal_kind": "sinkhole", "lat": _lat(45), "lon": _lon(110)},
        {"id": "remove_two", "tier": 1, "kind": "remove_portal", "target_id": second["id"]},
    ]
    report = ue.apply(records, grids, ue.clean_edits(edits), fields=fields, radius_km=6100.0)
    assert report["unplaced"] == []
    moved = next(row for row in records["portals"] if row["id"] == first["id"])
    assert moved["kind"] == "sinkhole" and moved["source"] == "author"
    assert moved["tier"] == "deep"
    assert fields["land"][moved["row"], moved["col"]]
    assert not any(row["id"] == second["id"] for row in records["portals"])
    assert grids["passage"][moved["row"], moved["col"]] == underworld.PASSAGE_PORTAL


def test_http_put_replaces_edits_and_refuses_a_stale_revision(tmp_path, monkeypatch):
    import http.client
    import threading

    import studio
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(studio.WINDOW_KEY_ENV, "test-window-key")
    world = _saved_world(tmp_path / "worlds")
    server, port = studio.create_server(0, "127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        def call(method, body=None):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            headers = {studio.SESSION_HEADER: server.atlas_session_token,
                       studio.WINDOW_HEADER: "test-window-key"}
            data = None
            if body is not None:
                data = json.dumps(body)
                headers["Content-Type"] = "application/json"
            connection.request(method, f"/api/worlds/{world.name}/underworld-edits",
                               body=data, headers=headers)
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            connection.close()
            return response.status, payload

        status, first = call("GET")
        assert status == 200 and first == {"schema_version": 1, "revision": 0, "edits": []}
        edit = {"id": "http_edit", "tier": 1, "kind": "add_cavern", "cavern_kind": "karst",
                "name": "Over HTTP", "polygon": _box(0.0, 0.0, 10.0, 10.0)}
        status, saved = call("PUT", {"revision": 0, "edits": [edit]})
        assert status == 200 and saved["revision"] == 1 and saved["edits"][0]["id"] == "http_edit"
        status, conflict = call("PUT", {"revision": 0, "edits": []})
        assert status == 409 and conflict["revision"] == 1
        status, bad = call("PUT", {"revision": 1, "edits": [{"id": "x", "tier": 4,
                                                              "kind": "rename"}]})
        assert status == 400
        assert ue.read(str(world))["revision"] == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
