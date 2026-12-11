"""End session's "Draft from the table": the session's record as sentences."""
import pytest

from world import campaign as campaigns
from world import campaign_session_log as log


@pytest.fixture
def world(tmp_path, monkeypatch):
    campaigns.update_campaigns(str(tmp_path), {"action": "create"})
    towns = [{"kind": "cities", "name": "Anoramroth", "lat": 0.0, "lon": 0.0},
             {"kind": "cities", "name": "Celeban", "lat": 0.0, "lon": 3.0},
             {"kind": "cities", "name": "Far Harbour", "lat": 40.0, "lon": 60.0}]
    monkeypatch.setattr(log, "_towns", lambda world_dir: towns)
    # The campaign's own count of days (a world with a calendar names them).
    monkeypatch.setattr(campaigns, "world_calendar", lambda world_dir: None)
    return str(tmp_path)


def act(world, **command):
    data = campaigns.update_campaigns(world, command)
    return next(row for row in data["campaigns"] if row["id"] == data["active_id"])


def test_the_draft_tells_the_days_the_journey_quests_secrets_and_towns(world):
    act(world, action="set_fog", enabled=True)
    party = act(world, action="save_token", token={"name": "The party", "lat": 0, "lon": 0, "reveal_km": 60})["tokens"][0]
    act(world, action="start_session")
    session = act(world, action="end_session", summary="")["sessions"][-1]          # session 1 closes: a baseline
    campaign = act(world, action="start_session", title="Into the marsh")
    session = campaign["sessions"][-1]
    act(world, action="save_session", session={**session, "secrets": [
        {"text": "The ferryman is the duke's son.", "found": True}, {"text": "The bell is cursed.", "found": False}]})
    quest = act(world, action="save_quest", quest={"title": "Reach Celeban"})["quests"][0]
    act(world, action="advance_clock", days=1)
    act(world, action="move_token", token_id=party["id"], lat=0, lon=1.5)
    act(world, action="advance_clock", days=1)
    act(world, action="move_token", token_id=party["id"], lat=0, lon=3)
    act(world, action="save_quest", quest={**quest, "status": "done"})
    campaign = act(world, action="advance_clock", days=1)

    lines = log.draft(world, campaign)["lines"]
    assert lines[0] == "From Day 1 to Day 4: 3 days."
    assert "The party travelled 334 km, from near Anoramroth to near Celeban." in lines
    assert "Quest done: Reach Celeban." in lines
    assert "Found: The ferryman is the duke's son." in lines
    assert not any("cursed" in line for line in lines)
    assert "The party learned of Celeban." in lines
    # Each line carries its message, so the reader's language says it.
    assert lines[0].key == "From {first} to {last}: {count} days." and lines[0].values["count"] == 3


def test_a_quiet_session_and_one_not_in_play(world):
    act(world, action="start_session")
    campaign = act(world, action="save_quest", quest={"title": "Find the ferryman"})
    assert log.draft(world, campaign)["lines"] == ["All on Day 1.", "New quest: Find the ferryman."]
    campaign = act(world, action="end_session")
    with pytest.raises(KeyError):
        log.draft(world, campaign)
    # A closed session is read by its id.
    assert log.draft(world, campaign, campaign["sessions"][-1]["id"])["number"] == 1


def test_the_route_answers_the_draft_with_its_sidecar(world):
    from studio_routes.living_world import get_campaign_session_log
    act(world, action="start_session")
    act(world, action="advance_clock", days=2)
    answer = get_campaign_session_log("w", world, {}, {})
    body = answer.payload if hasattr(answer, "payload") else answer.body
    import json
    body = json.loads(body) if isinstance(body, (bytes, str)) else body
    assert body["lines"][0] == "From Day 1 to Day 3: 2 days."
    assert body["i18n"]["lines"][0]["key"] == "From {first} to {last}: {count} days."
