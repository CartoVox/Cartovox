"""Campaign templates (F-6): a setup kept to start a campaign from in any world."""
import json

import pytest

from world.campaign import load_campaigns, update_campaigns


@pytest.fixture
def worlds(tmp_path, monkeypatch):
    from tests.professionalization_world import build_professionalization_world
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    first = build_professionalization_world(tmp_path / "one", world_id="world_one")
    second = build_professionalization_world(tmp_path / "two", world_id="world_two")
    return str(first), str(second), tmp_path / "data"


def test_a_setup_travels_to_another_world_without_its_places(worlds):
    first, second, data = worlds
    campaign = load_campaigns(first)["campaigns"][0]
    cid = campaign["id"]
    update_campaigns(first, {"action": "update", "campaign_id": cid, "updates": {
        "player_title": "The Salt Road", "visible_lore_categories": ["capitals", "roads"],
        "clock": {"day": 40, "start_day_of_year": 120}}})
    update_campaigns(first, {"action": "save_token", "campaign_id": cid, "token": {
        "name": "The Company", "kind": "party", "colour": "#2266aa", "lat": 10, "lon": 20, "reveal_km": 150}})
    update_campaigns(first, {"action": "save_quest", "campaign_id": cid, "quest": {
        "title": "Find the salt king", "status": "done", "player_text": "Rumours of a crown.", "feature_ids": ["C1"]}})
    update_campaigns(first, {"action": "set_fog", "campaign_id": cid, "enabled": True})
    saved = update_campaigns(first, {"action": "save_template", "campaign_id": cid, "title": "Salt Road starter"})
    assert saved["template"]["title"] == "Salt Road starter" and saved["template"]["tokens"] == 1
    stored = json.loads((data / "campaign_templates.json").read_text())
    setup = stored["templates"][0]["setup"]
    assert "lat" not in setup["tokens"][0] and "feature_ids" not in setup["quests"][0]

    listed = load_campaigns(second)["templates"]
    assert [row["title"] for row in listed] == ["Salt Road starter"]
    made = update_campaigns(second, {"action": "create_from_template", "template_id": listed[0]["id"], "name": "Second road"})
    new = next(row for row in made["campaigns"] if row["name"] == "Second road")
    assert made["active_id"] == new["id"]
    assert new["player_title"] == "The Salt Road" and new["visible_lore_categories"] == ["capitals", "roads"]
    assert new["clock"] == {"day": 0, "start_day_of_year": 120.0, "weather_shown": False} and new["fog"]["enabled"] is True
    assert new["fog"]["steps"] == [] and new["tracks"] == [] and new["territory"] == []
    token, quest = new["tokens"][0], new["quests"][0]
    assert token["name"] == "The Company" and token["reveal_km"] == 150 and token["trail"] == []
    summary = json.loads((__import__("pathlib").Path(second) / "world_summary.json").read_text())
    assert (token["lat"], token["lon"]) == (pytest.approx(summary["cradles"][0]["lat"]), pytest.approx(summary["cradles"][0]["lon"]))
    assert quest["status"] == "open" and quest["feature_ids"] == [] and quest["player_text"] == "Rumours of a crown."

    # Saving again under the same title replaces it; deleting takes it away.
    update_campaigns(first, {"action": "save_template", "campaign_id": cid, "title": "Salt Road starter"})
    assert len(load_campaigns(first)["templates"]) == 1
    update_campaigns(second, {"action": "delete_template", "template_id": load_campaigns(second)["templates"][0]["id"]})
    assert load_campaigns(first)["templates"] == []
    with pytest.raises(KeyError):
        update_campaigns(second, {"action": "create_from_template", "template_id": "template_gone"})
