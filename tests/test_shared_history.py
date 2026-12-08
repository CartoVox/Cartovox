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

    def command(**payload):
        return update_historical_map(world, payload)

    command(action="update_era", era_id=eras[2]["id"], updates={"title": "Floods"})
    command(action="delete_event", era_id="era_lore_1", event_id=treaty["id"])
    assert [e["id"] for e in chronicle_eras(world)[1][0]["events"]] == ["route"]
    assert command(action="undo")["eras"][0]["events"][1]["id"] == treaty["id"]
    assert command(action="undo")["eras"][2]["title"] == "Afterwards"
    assert json.loads(history.read_text()) == old
    assert command(action="redo")["eras"][2]["title"] == "Floods"
    assert json.loads(history.read_text())["schema_version"] == 1
    assert json.loads(path.read_text()) == lore


def test_sync_preserves_renamed_era_and_existing_event_ids(tmp_path):
    world = str(tmp_path)
    (tmp_path / HISTORY_FILE).write_text(json.dumps({"eras": [
        {"id": "era_lore_1", "title": "Renamed era", "events": [
            {"id": "mapped", "source_event_id": "founding", "title": "Chronicle title"}]}]}))
    (tmp_path / "world_lore.json").write_text(json.dumps({"timeline": [
        {"era": "Old name", "events": [{"id": "founding", "event": "Old title"}, {"event": "Frost"}]}]}))
    data = update_historical_map(world, {"action": "sync_lore"})
    assert [era["title"] for era in data["eras"]] == ["Renamed era"]
    assert [e["title"] for e in data["eras"][0]["events"]] == ["Chronicle title", "Frost"]


def test_older_blank_chronicle_keeps_authored_lore_only(tmp_path):
    (tmp_path / HISTORY_FILE).write_text(json.dumps({"lore_draft": "set_aside", "eras": []}))
    (tmp_path / "world_lore.json").write_text(json.dumps({"timeline": [
        {"era": "Proposals", "field_status": {"summary": "generated"}, "events": [
            {"id": "proposal", "event": "Maybe a flood", "canon_status": "generated_proposal"}]},
        {"era": "My era", "summary": "An empty age", "field_status": {"summary": "author"}}]}))
    eras = load_historical_map(str(tmp_path), draft=True)["eras"]
    assert [(era["id"], era["title"]) for era in eras] == [("era_lore_2", "My era")]


def test_legacy_union_over_capacity_still_saves_every_entry(tmp_path, monkeypatch):
    import world.historical_maps as history
    monkeypatch.setattr(history, "MAX_EVENTS", 2)
    monkeypatch.setattr(history, "MAX_ERAS", 1)
    world = str(tmp_path)
    (tmp_path / HISTORY_FILE).write_text(json.dumps({"eras": [
        {"id": "shore", "title": "Shore", "events": [{"id": "boats", "title": "Boats arrived"}]}]}))
    (tmp_path / "world_lore.json").write_text(json.dumps({"timeline": [
        {"era": "Shore", "events": [{"event": "Frost"}, {"event": "Thaw"}]},
        {"era": "East", "events": []}]}))
    update_historical_map(world, {"action": "update_era", "era_id": "shore", "updates": {"summary": "The coast."}})
    shore, east = chronicle_eras(world)[1]
    assert east["title"] == "East"
    assert [e["title"] for e in shore["events"]] == ["Boats arrived", "Frost", "Thaw"]


def test_first_edit_of_a_lore_draft_can_be_undone_and_redone(tmp_path):
    (tmp_path / "world_lore.json").write_text(json.dumps({"timeline": [
        {"era": "First winter", "events": [{"year": 0, "event": "The lake froze"}]}]}))
    world = str(tmp_path)
    draft = load_historical_map(world, draft=True)
    era = draft["eras"][0]
    update_historical_map(world, {"action": "delete_event", "draft": True, "era_id": era["id"],
                                  "event_id": era["events"][0]["id"]})
    back = update_historical_map(world, {"action": "undo"})
    assert back["draft"] and back["undo"]["redo"]
    assert back["eras"][0]["events"][0]["year"] == 0
    again = update_historical_map(world, {"action": "redo"})
    assert not again.get("draft") and again["eras"][0]["events"] == []
