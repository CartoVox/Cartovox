"""The campaign board: lanes of cards a game master plans with, saved whole
with a revision, and kept from the players unless shown to them."""
import json
import os

import pytest

from world import campaign as campaigns
from world import campaign_board


@pytest.fixture
def world(tmp_path):
    campaigns.update_campaigns(str(tmp_path), {"action": "create", "name": "The Ashen Road"})
    return str(tmp_path)


def active(data):
    return next(row for row in data["campaigns"] if row["id"] == data["active_id"])


def board_with(*cards, lanes=None):
    board = campaign_board.empty()
    if lanes is not None:
        board["lanes"] = lanes
    board["cards"] = list(cards)
    return board


def save(world, board, revision):
    return active(campaigns.update_campaigns(world, {"action": "save_board", "board": board, "revision": revision}))


def test_every_campaign_starts_with_the_four_lanes_and_no_cards(world):
    campaign = active(campaigns.load_campaigns(world))
    assert [lane["title"] for lane in campaign["board"]["lanes"]] == ["Ideas", "Next session", "In play", "Done"]
    assert campaign["board"]["cards"] == []
    assert campaign["board_revision"] == campaign_board.revision(campaign_board.empty())


def test_a_board_is_saved_whole_with_its_order_and_reads_back_with_dates(world):
    campaigns.update_campaigns(world, {"action": "set_clock", "day": 3, "start_day_of_year": 90})
    first = active(campaigns.load_campaigns(world))
    lanes = [*first["board"]["lanes"], {"id": "lane_arc", "title": "The drowned arc"}]
    board = board_with(
        {"id": "c2", "lane": "lane_next", "kind": "session", "title": "Session 4", "day": 10,
         "links": [{"kind": "place", "id": "cities:C1", "label": "Anchor"},
                   {"kind": "place", "id": "cities:C1", "label": "Anchor again"},
                   {"kind": "bogus", "id": "x"},
                   {"kind": "scene", "id": "s1", "label": "Arrival", "book": "Novel", "chapter": "01"},
                   {"kind": "scene", "id": "s2", "label": "No chapter"},
                   {"kind": "event", "id": "event_1", "label": "The flood"}]},
        {"id": "c1", "lane": "lane_next", "kind": "npc", "title": "The ferryman", "body": "Knows\r\nthe way."},
        {"id": "c3", "lane": "lane_arc", "kind": "threat", "title": "The tide cult"},
        {"id": "c4", "lane": "lane_gone", "kind": "dragon", "title": "Lost lane"},
        lanes=lanes)
    campaign = save(world, board, first["board_revision"])
    cards = campaign["board"]["cards"]
    # Lane by lane, in each lane's order; a card of a lane that is gone waits in the first.
    assert [card["id"] for card in cards] == ["c4", "c2", "c1", "c3"]
    assert cards[0]["lane"] == "lane_ideas" and cards[0]["kind"] == "scene"
    assert cards[2]["body"] == "Knows\nthe way." and cards[2]["player_visible"] is False
    links = cards[1]["links"]
    assert [link["kind"] for link in links] == ["place", "scene", "event"]
    assert links[1]["book"] == "Novel" and links[2]["branch"] == "canon"
    # The date is the campaign calendar's, worked out on reading, never stored.
    assert cards[1]["date_label"].startswith("Day 11 · year 1")
    saved = json.load(open(os.path.join(world, campaigns.CAMPAIGN_FILE)))["campaigns"][0]
    assert "date_label" not in saved["board"]["cards"][1] and "board_revision" not in saved
    assert saved["board"]["lanes"][-1] == {"id": "lane_arc", "title": "The drowned arc"}
    assert campaign["board_revision"] == campaign_board.revision(saved["board"]) != first["board_revision"]


def test_a_save_made_from_an_older_read_is_refused_and_writes_nothing(world):
    revision = active(campaigns.load_campaigns(world))["board_revision"]
    mine = save(world, board_with({"id": "a", "title": "Mine"}), revision)
    path = os.path.join(world, campaigns.CAMPAIGN_FILE)
    before = open(path, "rb").read()
    with pytest.raises(campaign_board.BoardConflict) as caught:
        save(world, board_with({"id": "b", "title": "Theirs"}), revision)
    assert caught.value.revision == mine["board_revision"]
    assert [card["title"] for card in caught.value.board["cards"]] == ["Mine"]
    assert open(path, "rb").read() == before
    with pytest.raises(ValueError, match="did not say which saved board"):
        save(world, board_with(), None)
    # Other campaign commands do not move the board's revision, so a token
    # dragged in the table never makes the board's next save stale.
    campaigns.update_campaigns(world, {"action": "advance_clock", "days": 2})
    assert active(campaigns.load_campaigns(world))["board_revision"] == mine["board_revision"]


def test_the_profile_update_cannot_replace_the_board_without_its_revision(world):
    revision = active(campaigns.load_campaigns(world))["board_revision"]
    save(world, board_with({"id": "a", "title": "Kept"}), revision)
    campaign = active(campaigns.update_campaigns(world, {"action": "update", "updates": {
        "name": "Renamed", "board": board_with({"id": "x", "title": "Sneaked in"})}}))
    assert campaign["name"] == "Renamed"
    assert [card["title"] for card in campaign["board"]["cards"]] == ["Kept"]


def test_the_route_answers_a_stale_save_with_409_and_the_board_as_it_stands(world):
    from studio_routes.world_mutations import patch_campaigns
    revision = active(campaigns.load_campaigns(world))["board_revision"]
    ok = patch_campaigns("w", world, {"action": "save_board", "board": board_with({"id": "a", "title": "First"}),
                                      "revision": revision}, {})
    assert ok.status == 200
    stale = patch_campaigns("w", world, {"action": "save_board", "board": board_with(), "revision": revision}, {})
    assert stale.status == 409
    assert stale.body["conflict"]["revision"] == active(ok.body)["board_revision"]
    assert stale.body["conflict"]["board"]["cards"][0]["title"] == "First"


def test_players_are_given_only_the_cards_shown_to_them_and_never_links():
    board = board_with(
        {"id": "a", "lane": "lane_play", "kind": "quest", "title": "Find the ferryman", "body": "Ask at the docks.",
         "day": 4, "player_visible": True, "links": [{"kind": "pin", "id": "pin_1", "label": "Hidden Door"}]},
        {"id": "b", "lane": "lane_next", "kind": "threat", "title": "The lich wakes", "body": "GM ONLY"})
    cards = campaign_board.player_cards(board)
    assert cards == [{"lane": "In play", "title": "Find the ferryman", "kind": "Quest or hook",
                      "date": "Day 5", "body": "Ask at the docks."}]
    assert "Hidden Door" not in json.dumps(cards)


def test_a_shown_cards_secret_block_stays_with_the_game_master():
    """The same quote is left out of every lore page a player reads."""
    board = board_with({"id": "a", "lane": "lane_play", "kind": "npc", "title": "The ferryman", "player_visible": True,
                        "body": "Knows the way.\n\n> [!secret] He is the lich\n> and waits.\n\nAsks two coppers."})
    assert campaign_board.player_cards(board)[0]["body"] == "Knows the way.\n\nAsks two coppers."


def test_the_game_masters_markdown_has_every_card_its_lane_reveal_and_links():
    campaign = {"name": "The Ashen Road", "clock_label": "Day 3", "board": board_with(
        {"id": "a", "lane": "lane_ideas", "kind": "npc", "title": "The ferryman", "body": "Knows the way.",
         "player_visible": True, "links": [{"kind": "place", "id": "cities:C1", "label": "Anchor"}]},
        {"id": "b", "lane": "lane_done", "kind": "threat", "title": "The lich wakes", "day": 9})}
    text = campaign_board.markdown(campaign, lambda day: f"Day {day + 1} · spring", "Brinemoor")
    assert text.startswith("# The Ashen Road: campaign board\n\nBrinemoor · Day 3\n")
    assert "## Ideas\n\n### The ferryman\n\n*Person · shown to players*\n\nKnows the way.\n\nLinked:\n\n- Place: Anchor\n" in text
    assert "## Next session\n\nNo cards.\n" in text
    assert "### The lich wakes\n\n*Threat · Day 10 · spring · GM only*\n" in text


def test_the_browser_moves_cards_and_puts_a_change_back_on_top_of_another_windows():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    web = Path(__file__).resolve().parents[1] / "web"
    base = board_with({"id": "a", "lane": "lane_ideas", "title": "A"}, {"id": "b", "lane": "lane_ideas", "title": "B"},
                      {"id": "c", "lane": "lane_next", "title": "C", "date_label": "Day 1"})
    script = f"""
      globalThis.AtlasHelpers = require({json.dumps(str(web / 'shared-helpers.js'))});
      const board = require({json.dumps(str(web / 'campaign-board.js'))});
      const base = board.stored({json.dumps(base)});
      const order = value => value.cards.map(card => card.lane.slice(5) + ':' + card.id).join(' ');
      // This window drags B to the top of Next session; another renamed A and added D.
      const mine = board.moveCard(base, 'b', 'lane_next', 0);
      const theirs = JSON.parse(JSON.stringify(base));
      theirs.cards[0].title = 'A renamed';
      theirs.cards.splice(2, 0, {{id: 'd', lane: 'lane_ideas', title: 'D'}});
      const merged = board.rebase(base, mine, theirs);
      // Both renamed C differently: nothing to merge.
      const left = JSON.parse(JSON.stringify(base)), right = JSON.parse(JSON.stringify(base));
      left.cards[2].title = 'Mine'; right.cards[2].title = 'Theirs';
      const shown = board.playerView({{lanes: base.lanes, cards: [{{id: 'x', player_visible: true, links: [1], body: 'Seen.\\n\\n > [!Secret]+ Lich\\n> waits\\n\\n> A quote.'}}, {{id: 'y'}}]}});
      process.stdout.write(JSON.stringify({{moved: order(mine), last: order(board.moveCard(base, 'a', 'lane_next', 99)),
        merged: order(merged), title: merged.cards.find(card => card.id === 'a').title,
        conflict: board.rebase(base, left, right), shown, labelled: 'date_label' in base.cards[2]}}));
    """
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["moved"] == "ideas:a next:b next:c"
    assert out["last"] == "ideas:b next:c next:a"
    assert out["merged"] == "ideas:a ideas:d next:b next:c" and out["title"] == "A renamed"
    assert out["conflict"] is None
    assert out["shown"]["cards"] == [{"id": "x", "player_visible": True, "body": "Seen.\n\n> A quote."}]
    assert out["labelled"] is False


def test_the_markdown_export_route_downloads_the_active_campaigns_board(world):
    from studio_routes.world_exports import get_campaign_board
    revision = active(campaigns.load_campaigns(world))["board_revision"]
    save(world, board_with({"id": "a", "title": "Secret plan", "body": "Only for me."}), revision)
    response = get_campaign_board("w", world, {}, {})
    assert response.download_name.endswith("_campaign_board.md")
    text = open(response.path, encoding="utf-8").read()
    assert "### Secret plan" in text and "GM only" in text and "Only for me." in text
    assert get_campaign_board("w", world, {"campaign": ["nope"]}, {}).status == 404


def test_progress_clocks_tick_by_hand_and_at_session_end():
    plans = campaign_board.clean({"cards": [
        {"id": "a", "title": "The cult rises", "kind": "threat", "clock": {"segments": 6, "filled": 2, "session_end": True}},
        {"id": "b", "title": "Bad clock", "clock": {"segments": 5}}]})
    assert plans["cards"][1]["clock"] is None
    ticked = campaign_board.tick(plans, "a", 3)
    assert ticked["cards"][0]["clock"]["filled"] == 5
    assert campaign_board.tick(ticked, "a", -9)["cards"][0]["clock"]["filled"] == 0
    assert campaign_board.session_end(ticked) == ["The cult rises"] and ticked["cards"][0]["clock"]["filled"] == 6
    assert campaign_board.session_end(ticked) == []
    assert "clock 6/6 (full)" in campaign_board.markdown({"name": "C", "board": ticked})


def test_a_session_ending_ticks_its_clocks(tmp_path):
    world = str(tmp_path)
    data = campaigns.update_campaigns(world, {"action": "create", "name": "Road"})
    campaign = data["campaigns"][0]
    plans = {**campaign["board"], "cards": [{"id": "a", "title": "Doom", "lane": campaign["board"]["lanes"][0]["id"],
                                             "clock": {"segments": 4, "session_end": True}}]}
    campaigns.update_campaigns(world, {"action": "save_board", "board": plans, "revision": campaign["board_revision"]})
    campaigns.update_campaigns(world, {"action": "start_session"})
    result = campaigns.update_campaigns(world, {"action": "start_session"})
    assert result["clocks_ticked"] == ["Doom"]
    assert result["campaigns"][0]["board"]["cards"][0]["clock"]["filled"] == 1
    result = campaigns.update_campaigns(world, {"action": "tick_clock", "card_id": "a", "step": -1})
    assert result["campaigns"][0]["board"]["cards"][0]["clock"]["filled"] == 0
