"""The campaign table (F-1): a clock, sessions, tokens, quests and operation arrows."""
import pytest

from world import campaign as campaigns


@pytest.fixture
def world(tmp_path):
    campaigns.update_campaigns(str(tmp_path), {"action": "create", "name": "The Ashen Road"})
    return str(tmp_path)


def act(world, **command):
    data = campaigns.update_campaigns(world, command)
    return next(row for row in data["campaigns"] if row["id"] == data["active_id"])


def test_the_clock_advances_and_reads_as_a_date_in_the_worlds_calendar(world):
    campaign = act(world, action="advance_clock", days=10)
    assert campaign["clock"]["day"] == 10
    assert campaign["clock_label"].startswith("Day 11 · year 1")
    assert "northern" in campaign["clock_label"]
    assert act(world, action="advance_clock", days=-50)["clock"]["day"] == 0
    later = act(world, action="set_clock", day=400, start_day_of_year=90)
    assert later["clock"] == {"day": 400, "start_day_of_year": 90.0, "weather_shown": False}
    assert "year 2" in later["clock_label"]
    # The label is worked out on reading; the file keeps only the clock.
    import json, os
    saved = json.load(open(os.path.join(world, campaigns.CAMPAIGN_FILE)))
    assert "clock_label" not in saved["campaigns"][0]


def test_starting_a_session_closes_the_last_and_keeps_its_discoveries(world):
    act(world, action="start_session", title="Into the marsh")
    act(world, action="advance_clock", days=6)
    campaign = act(world, action="start_session", title="The drowned abbey")
    first, second = campaign["sessions"]
    assert (first["number"], first["start_day"], first["end_day"]) == (1, 0, 6)
    assert (second["number"], second["start_day"], second["end_day"]) == (2, 6, None)
    assert campaign["snapshots"][-1]["label"] == "End of session 1: Into the marsh"
    campaign = act(world, action="save_session", session={**second, "notes": "They took the ferry."})
    assert campaign["sessions"][1]["notes"] == "They took the ferry."


def test_the_clock_eats_a_days_supplies_a_day_and_never_below_zero(world):
    campaign = act(world, action="save_token", token={"name": "The Company", "lat": 10, "lon": 20, "supplies_days": 5})
    act(world, action="save_token", token={"name": "Scouts", "lat": 11, "lon": 20})
    campaign = act(world, action="advance_clock", days=3)
    company, scouts = campaign["tokens"]
    assert company["supplies_days"] == 2 and scouts["supplies_days"] is None  # not counted
    assert act(world, action="advance_clock", days=7)["tokens"][0]["supplies_days"] == 0
    assert act(world, action="advance_clock", days=-1)["tokens"][0]["supplies_days"] == 1


def test_rations_and_water_run_down_and_restock_only_near_a_town(world, monkeypatch):
    company = act(world, action="save_token", token={"name": "The Company", "lat": 10, "lon": 20,
                                                     "supplies_days": 5, "water_days": 2})["tokens"][0]
    company = act(world, action="advance_clock", days=3)["tokens"][0]
    assert (company["supplies_days"], company["water_days"]) == (2, 0)
    monkeypatch.setattr(campaigns, "town_near", lambda *_: None)
    with pytest.raises(ValueError, match="No town within 25 km"):
        act(world, action="restock", token_id=company["id"])
    monkeypatch.setattr(campaigns, "town_near", lambda *_: {"name": "Arn", "id": "cities:1", "km": 4.0})
    data = campaigns.update_campaigns(world, {"action": "restock", "token_id": company["id"]})
    assert data["restock"]["town"] == "Arn"
    company = next(row for row in data["campaigns"] if row["id"] == data["active_id"])["tokens"][0]
    assert (company["supplies_days"], company["water_days"]) == (2 + campaigns.RESTOCK_DAYS, campaigns.RESTOCK_DAYS)
    # Foraging by a river fills the water skins as well as the packs.
    from world import roll_tables
    monkeypatch.setattr(roll_tables, "forage", lambda *_: {"text": "Berries", "days": 2, "table": "Woods", "table_id": "t"})
    monkeypatch.setattr(campaigns, "water_near", lambda *_: True)
    found = campaigns.update_campaigns(world, {"action": "forage", "token_id": company["id"]})["forage"]
    assert found["water"] and (found["supplies_days"], found["water_days"]) == (11, 9)
    monkeypatch.setattr(campaigns, "water_near", lambda *_: False)
    found = campaigns.update_campaigns(world, {"action": "forage", "token_id": company["id"]})["forage"]
    assert not found["water"] and (found["supplies_days"], found["water_days"]) == (13, 9)


def test_secrets_the_party_did_not_find_wait_for_the_next_session(world):
    session = act(world, action="start_session", title="Into the marsh")["sessions"][0]
    secrets = [{"text": "The ferryman is the abbot's son", "found": True},
               {"text": "The bell rings under water"}, {"text": "   "}]
    session = act(world, action="save_session", session={
        **session, "strong_start": "Bog lights circle the camp", "secrets": secrets})["sessions"][0]
    assert session["strong_start"] == "Bog lights circle the camp"
    assert [(row["text"], row["found"]) for row in session["secrets"]] == [
        ("The ferryman is the abbot's son", True), ("The bell rings under water", False)]
    second = act(world, action="start_session", title="The drowned abbey")["sessions"][1]
    assert [row["text"] for row in second["secrets"]] == ["The bell rings under water"]
    assert second["strong_start"] == ""


def test_a_token_leaves_a_trail_one_step_a_day(world):
    campaign = act(world, action="save_token", token={"name": "The Company", "lat": 10, "lon": 20})
    token = campaign["tokens"][0]
    assert token["trail"] == [{"day": 0, "lat": 10.0, "lon": 20.0}]
    act(world, action="move_token", token_id=token["id"], lat=11, lon=21)
    campaign = act(world, action="move_token", token_id=token["id"], lat=12, lon=22)
    # Two moves on one day: the day ends where the token was left.
    assert [(row["day"], row["lat"]) for row in campaign["tokens"][0]["trail"]] == [(0, 10.0), (0, 12.0)]
    act(world, action="advance_clock", days=1)
    campaign = act(world, action="move_token", token_id=token["id"], lat=13, lon=23)
    assert [(row["day"], row["lat"]) for row in campaign["tokens"][0]["trail"]] == [(0, 10.0), (0, 12.0), (1, 13.0)]
    # Renaming a token never rewrites where it went.
    campaign = act(world, action="save_token", token={**campaign["tokens"][0], "name": "The Grey Company",
                                                     "lat": 0, "lon": 0, "trail": []})
    token = campaign["tokens"][0]
    assert token["name"] == "The Grey Company" and (token["lat"], token["lon"]) == (13.0, 23.0)
    assert len(token["trail"]) == 3
    with pytest.raises(KeyError):
        act(world, action="move_token", token_id="missing", lat=0, lon=0)


def test_quests_remember_when_they_opened_and_closed(world):
    act(world, action="advance_clock", days=3)
    quest = act(world, action="save_quest", quest={"title": "Find the ferryman"})["quests"][0]
    assert (quest["status"], quest["opened_day"], quest["closed_day"], quest["player_visible"]) == ("open", 3, None, False)
    act(world, action="advance_clock", days=4)
    done = act(world, action="save_quest", quest={**quest, "status": "done"})["quests"][0]
    assert (done["opened_day"], done["closed_day"]) == (3, 7)
    act(world, action="advance_clock", days=2)
    # Editing a closed quest keeps the day it closed; reopening clears it.
    assert act(world, action="save_quest", quest={**done, "notes": "Paid in silver"})["quests"][0]["closed_day"] == 7
    assert act(world, action="save_quest", quest={**done, "status": "open"})["quests"][0]["closed_day"] is None


def test_operation_arrows_are_drawn_on_the_day_they_happen(world):
    act(world, action="advance_clock", days=12)
    campaign = act(world, action="save_operation", operation={
        "title": "The march on Varn", "kind": "advance", "coordinates": [[10, 5], [14, 7], [18, 6]]})
    operation = campaign["operations"][0]
    assert (operation["day"], operation["kind"], len(operation["coordinates"])) == (12, "advance", 3)
    with pytest.raises(ValueError):
        act(world, action="save_operation", operation={"coordinates": [[10, 5]]})
    assert act(world, action="delete_operation", operation_id=operation["id"])["operations"] == []


def test_a_snapshot_puts_back_what_the_players_saw_of_the_table(world):
    token = act(world, action="save_token", token={"name": "Scouts", "lat": 1, "lon": 2,
                                                   "player_visible": True})["tokens"][0]
    snapshot = act(world, action="capture_snapshot", label="Before the ambush")["snapshots"][-1]
    act(world, action="save_token", token={**token, "player_visible": False})
    campaign = act(world, action="restore_snapshot", snapshot_id=snapshot["id"])
    assert campaign["tokens"][0]["player_visible"] is True


def test_old_campaigns_open_with_an_empty_table(tmp_path):
    import json, os
    with open(os.path.join(tmp_path, campaigns.CAMPAIGN_FILE), "w") as handle:
        json.dump({"campaigns": [{"id": "c1", "name": "Old"}], "active_id": "c1"}, handle)
    campaign = campaigns.load_campaigns(str(tmp_path))["campaigns"][0]
    assert campaign["clock"] == {"day": 0, "start_day_of_year": 0.0, "weather_shown": False}
    assert campaign["sessions"] == campaign["tokens"] == campaign["quests"] == campaign["operations"] == []
    assert campaign["clock_label"].startswith("Day 1")


def test_ending_a_session_keeps_its_recap_and_the_next_one_picks_up_its_threads(world):
    session = act(world, action="start_session", title="Into the marsh")["sessions"][0]
    act(world, action="save_session", session={**session, "secrets": [
        {"text": "The ferryman is the abbot's son", "found": True}, {"text": "The bell rings under water"}]})
    act(world, action="advance_clock", days=2)
    data = campaigns.update_campaigns(world, {"action": "end_session", "summary": "They crossed the marsh.",
                                              "rewards": "40 gold", "hooks": "Who rang the bell?"})
    campaign = next(row for row in data["campaigns"] if row["id"] == data["active_id"])
    ended = campaign["sessions"][0]
    assert (ended["end_day"], ended["summary"], ended["rewards"], ended["hooks"]) == (
        2, "They crossed the marsh.", "40 gold", "Who rang the bell?")
    assert campaign["snapshots"][-1]["label"] == "End of session 1: Into the marsh"
    with pytest.raises(ValueError, match="No session is in play"):
        act(world, action="end_session", summary="Again")
    # Planning puts session 2 on the board's Next session lane with the
    # hooks and the secrets still to find; planning again opens the same card.
    data = campaigns.update_campaigns(world, {"action": "plan_next_session"})
    card = next(row for row in data["campaigns"][0]["board"]["cards"] if row["id"] == data["card_id"])
    assert (card["title"], card["kind"], card["lane"]) == ("Session 2", "session", "lane_next")
    assert "Who rang the bell?" in card["body"] and "- The bell rings under water" in card["body"]
    assert "abbot" not in card["body"]
    assert campaigns.update_campaigns(world, {"action": "plan_next_session"})["card_id"] == data["card_id"]
    # Starting the next session carries the unfound secret on, and takes
    # no second snapshot of the session already ended.
    data = campaigns.update_campaigns(world, {"action": "start_session", "title": "The drowned abbey"})
    campaign = next(row for row in data["campaigns"] if row["id"] == data["active_id"])
    assert [row["text"] for row in campaign["sessions"][1]["secrets"]] == ["The bell rings under water"]
    assert [row["label"] for row in campaign["snapshots"]].count("End of session 1: Into the marsh") == 1
    assert "since_last_session" in data
