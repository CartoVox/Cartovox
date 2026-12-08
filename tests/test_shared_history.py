"""Both History readers and all Chronicle edits use the same version-one file."""
import json

from world.historical_maps import HISTORY_FILE, chronicle_eras, load_historical_map, update_historical_map


def test_mixed_world_keeps_both_histories_and_undo(tmp_path):
    world = str(tmp_path)
    lore = {"timeline": [
        {"era": "Founding", "events": [{"id": "road", "event": "Original road"},
                                      {"event": "Treaty signed", "year": "Year 0", "location": "Eastbank"}]},
        {"era": "Afterwards", "summary": "A new coast", "events": []},
    ]}
    path = tmp_path / "world_lore.json"
    path.write_text(json.dumps(lore))
    mapped = {"id": "route", "source_event_id": "road", "title": "Renamed road",
              "geometry": {"type": "line", "coordinates": [[1, 2], [3, 4]]}}
    old = {"schema_version": 1, "active_era_id": "era_lore_1",
           "eras": [{"id": "era_lore_1", "title": "First ships", "events": [mapped]},
                    {"id": "custom", "title": "Ice age", "events": []}],
           "branches": [{"id": "winter", "title": "Long winter", "eras": []}]}
    history = tmp_path / HISTORY_FILE
    history.write_text(json.dumps(old))

    eras = load_historical_map(world, draft=True)["eras"]
    assert [era["title"] for era in eras] == ["First ships", "Ice age", "Afterwards"]
    road, treaty = eras[0]["events"]
    assert road["title"] == mapped["title"] and road["geometry"] == mapped["geometry"]
    assert treaty["title"] == "Treaty signed" and treaty["year"] == 0 and "Eastbank" in treaty["description"]
    assert chronicle_eras(world)[1][0]["events"][1]["id"] == treaty["id"]
    assert chronicle_eras(world, "winter")[1] == []
    assert json.loads(history.read_text()) == old

    command = lambda **payload: update_historical_map(world, payload)
    command(action="update_era", era_id=eras[2]["id"], updates={"title": "Floods"})
    command(action="delete_event", era_id="era_lore_1", event_id=treaty["id"])
    assert [e["id"] for e in chronicle_eras(world)[1][0]["events"]] == ["route"]
    assert command(action="undo")["eras"][0]["events"][1]["id"] == treaty["id"]
    assert command(action="undo")["eras"][2]["title"] == "Afterwards"
    assert json.loads(history.read_text()) == old
    assert command(action="redo")["eras"][2]["title"] == "Floods"
    assert json.loads(history.read_text())["schema_version"] == 1
    assert json.loads(path.read_text()) == lore
