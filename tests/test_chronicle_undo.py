"""Undo and Redo in the Chronicle: an edit, a deleted event or a deleted era put back."""
import json

import pytest

from world.historical_maps import HISTORY_FILE, load_historical_map, update_historical_map

WAR = {"id": "event_wall", "type": "war", "title": "The wall war", "year": 40,
       "geometry": {"type": "point", "coordinates": [10, 10]}}


def _era(world):
    update_historical_map(world, {"action": "add_era", "era": {"title": "Founding", "start_year": 1}})
    return load_historical_map(world)["eras"][0]["id"]


def test_a_deleted_event_comes_back_and_goes_again(tmp_path):
    world = str(tmp_path)
    era = _era(world)
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": WAR})
    gone = update_historical_map(world, {"action": "delete_event", "era_id": era, "event_id": "event_wall"})
    assert gone["undo"] == {"undo": "deleting the event “The wall war”", "redo": None}

    back = update_historical_map(world, {"action": "undo"})
    assert [row["title"] for row in back["eras"][0]["events"]] == ["The wall war"]
    assert back["stepped"]["label"] == "deleting the event “The wall war”"
    assert back["undo"] == {"undo": "the event “The wall war”", "redo": "deleting the event “The wall war”"}

    again = update_historical_map(world, {"action": "redo"})
    assert again["eras"][0]["events"] == []


def test_a_new_edit_drops_what_could_be_redone(tmp_path):
    world = str(tmp_path)
    era = _era(world)
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": WAR})
    update_historical_map(world, {"action": "undo"})
    update_historical_map(world, {"action": "update_era", "era_id": era, "updates": {"title": "Dawn"}})
    assert load_historical_map(world)["undo"]["redo"] is None
    with pytest.raises(ValueError):
        update_historical_map(world, {"action": "redo"})


def test_reading_another_era_is_not_an_edit(tmp_path):
    world = str(tmp_path)
    era = _era(world)
    update_historical_map(world, {"action": "activate_era", "era_id": era})
    assert load_historical_map(world)["undo"]["undo"] == "adding the era “Founding”"


def test_undo_never_puts_back_over_a_chronicle_rewritten_elsewhere(tmp_path):
    world = str(tmp_path)
    era = _era(world)
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": WAR})
    # A history run (or a rebuild) writes the Chronicle itself.
    path = tmp_path / HISTORY_FILE
    stored = json.loads(path.read_text())
    stored["eras"][0]["title"] = "Rewritten"
    path.write_text(json.dumps(stored))
    assert load_historical_map(world)["undo"] == {"undo": None, "redo": None}
    with pytest.raises(ValueError):
        update_historical_map(world, {"action": "undo"})
    assert json.loads(path.read_text())["eras"][0]["title"] == "Rewritten"



def _three_events(world):
    era = _era(world)
    for index, title in enumerate(("The wall war", "The salt treaty", "The long winter")):
        update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
            "id": f"event_{index}", "type": "war", "title": title, "year": 40 + index}})
    return era


def test_events_take_the_authors_order_and_undo_puts_the_old_one_back(tmp_path):
    world = str(tmp_path)
    era = _three_events(world)
    moved = update_historical_map(world, {"action": "order_events", "era_id": era,
                                          "order": ["event_2", "event_0", "event_1"]})
    assert [row["id"] for row in moved["eras"][0]["events"]] == ["event_2", "event_0", "event_1"]
    assert moved["undo"]["undo"] == "the order of the events in “Founding”"
    # Editing an event keeps the place it was given.
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_0", "type": "war", "title": "The wall war, retold", "year": 40}})
    assert [row["id"] for row in load_historical_map(world)["eras"][0]["events"]] == ["event_2", "event_0", "event_1"]
    update_historical_map(world, {"action": "undo"})
    back = update_historical_map(world, {"action": "undo"})
    assert [row["id"] for row in back["eras"][0]["events"]] == ["event_0", "event_1", "event_2"]


def test_an_order_read_before_another_edit_is_refused(tmp_path):
    from world.historical_maps import ChronicleConflict
    world = str(tmp_path)
    era = _three_events(world)
    with pytest.raises(ChronicleConflict):
        update_historical_map(world, {"action": "order_events", "era_id": era, "order": ["event_1", "event_0"]})
    with pytest.raises(ChronicleConflict):
        update_historical_map(world, {"action": "order_events", "era_id": era,
                                      "order": ["event_1", "event_0", "event_0"]})
    assert [row["id"] for row in load_historical_map(world)["eras"][0]["events"]] == ["event_0", "event_1", "event_2"]
