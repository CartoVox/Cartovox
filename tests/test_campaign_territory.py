"""Dated territory on a campaign map (F-1): who holds what, from which day."""
import json

import pytest

from world import campaign as campaigns

SALT_COAST = [[10, 0], [20, 0], [20, 10], [10, 10]]


@pytest.fixture
def world(tmp_path):
    (tmp_path / "world_summary.json").write_text(json.dumps(
        {"names": {"realms": {"C1": "Grimvhorzad", "C2": "Herewald", "C13": "Bushikoku"}}}))
    campaigns.update_campaigns(str(tmp_path), {"action": "create"})
    return tmp_path


def act(world, **command):
    data = campaigns.update_campaigns(str(world), command)
    return data, next(row for row in data["campaigns"] if row["id"] == data["active_id"])


def test_the_realms_are_offered_in_the_colours_the_map_uses(world):
    data, _ = act(world, action="advance_clock", days=0)
    assert [row["key"] for row in data["realms"]] == ["C1", "C2", "C13"]
    assert data["realms"][0] == {"key": "C1", "name": "Grimvhorzad", "colour": "#bb6f65"}
    # The palette cycles: realm 13 is drawn like realm 1.
    assert data["realms"][2]["colour"] == data["realms"][0]["colour"]


def test_a_change_holds_from_its_day_until_it_is_undone(world):
    act(world, action="advance_clock", days=5)
    _, campaign = act(world, action="save_territory", territory={"title": "The Salt Coast", "realm": "C2",
                                                                "points": SALT_COAST})
    change = campaign["territory"][0]
    assert (change["from_day"], change["until_day"], change["player_visible"]) == (5, None, False)
    assert campaigns.territory_in_force(campaign) == [change]
    assert campaigns.territory_in_force(campaign, day=4) == []
    _, campaign = act(world, action="save_territory", territory={**change, "until_day": 9})
    assert [len(campaigns.territory_in_force(campaign, day)) for day in (4, 5, 8, 9)] == [0, 1, 1, 0]
    # A realm the world does not name is land no one holds; an area needs three corners.
    _, campaign = act(world, action="save_territory", territory={"realm": "Varn", "points": SALT_COAST})
    assert campaign["territory"][-1]["realm"] == ""
    with pytest.raises(ValueError):
        act(world, action="save_territory", territory={"points": SALT_COAST[:2]})


def test_the_handout_draws_only_known_borders_in_force_today(world, monkeypatch):
    from test_player_handout import _data, _world
    from world import player_handout
    handout = _world(world, monkeypatch, clock={"day": 7}, territory=[
        {"id": "t1", "title": "The Salt Coast", "realm": "C2", "points": SALT_COAST, "from_day": 5,
         "player_visible": True},
        {"id": "t2", "title": "The Secret March", "realm": "C1", "points": SALT_COAST, "from_day": 5,
         "player_visible": False},
        {"id": "t3", "title": "The Old Border", "realm": "C1", "points": SALT_COAST, "from_day": 0,
         "until_day": 3, "player_visible": True},
        {"id": "t4", "title": "Next Month", "realm": "C1", "points": SALT_COAST, "from_day": 30,
         "player_visible": True}])
    page = player_handout.build(str(handout))["html"]
    assert "Borders: The Salt Coast: held by Herewald since day 6." in _data(page)["intro"]
    assert 'class="territory"' in page and 'fill="#6889b7"' in page
    for hidden in ("The Secret March", "The Old Border", "Next Month"):
        assert hidden not in page, hidden


def test_snapshots_remember_which_borders_the_players_knew(world):
    _, campaign = act(world, action="save_territory", territory={"title": "Coast", "realm": "C1",
                                                                "points": SALT_COAST, "player_visible": True})
    change = campaign["territory"][0]
    _, campaign = act(world, action="capture_snapshot", label="Before the treaty")
    snapshot = campaign["snapshots"][-1]
    act(world, action="save_territory", territory={**change, "player_visible": False})
    _, campaign = act(world, action="restore_snapshot", snapshot_id=snapshot["id"])
    assert campaign["territory"][0]["player_visible"] is True
