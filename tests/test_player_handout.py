"""A campaign's player view as an offline page, with nothing hidden in it."""

from __future__ import annotations

import json
import re

import pytest
from PIL import Image

from world import player_handout


FEATURES = [
    {"id": "cap_1", "name": "Anchor", "category": "capitals", "lat": 10.0, "lon": 20.0,
     "summary": "Capital of the known realm."},
    {"id": "town_1", "name": "Brine", "category": "settlements", "lat": 12.0, "lon": 22.0,
     "summary": "A fishing town."},
    {"id": "wonder_1", "name": "The Sunken Crown", "category": "wonders", "lat": 0.0, "lon": 0.0,
     "summary": "GM ONLY: the lich sleeps here."},
    {"id": "wonder_2", "name": "The Glass Wood", "category": "wonders", "lat": 5.0, "lon": 5.0,
     "summary": "Revealed in session three."},
    {"id": "pin_1", "name": "Hidden Door", "category": "story_pins", "lat": 1.0, "lon": 1.0,
     "summary": "The traitor's route."},
    {"id": "hotspot_h1", "name": "Salt stairs", "category": "hotspots", "lat": 2.0, "lon": 2.0,
     "summary": "Opens a scene."},
]
CATEGORIES = [{"id": key, "label": label} for key, label in (
    ("hotspots", "Hotspots"), ("capitals", "Capitals"), ("settlements", "Settlements"),
    ("wonders", "Places of power"), ("story_pins", "Author landmarks"))]


def _world(tmp_path, monkeypatch, **campaign):
    folder = tmp_path / "projection_sources"
    folder.mkdir(parents=True)
    Image.new("RGB", (360, 180), "tan").save(folder / "01_relief.png")
    base = {"id": "c1", "name": "Table", "player_title": "The Known Coast",
            "player_summary": "What the party has seen from the ship.",
            "base_map_view": "relief", "visible_map_views": ["relief"],
            "visible_lore_categories": ["capitals", "wonders", "story_pins", "hotspots"],
            "revealed_feature_ids": ["wonder_2"],
            "tracks": [{"id": "t1", "title": "The voyage", "coordinates": [[20, 10], [22, 12]],
                        "player_visible": True, "notes": "GM ONLY: storm at dawn"},
                       {"id": "t2", "title": "Secret smuggling run", "coordinates": [[0, 0], [5, 5]],
                        "player_visible": False}],
            "regions": [{"id": "r1", "title": "The Shallows", "lat": 10, "lon": 20, "radius_km": 400,
                         "view": "relief", "player_visible": True},
                        {"id": "r2", "title": "Cult territory", "lat": 0, "lon": 0, "radius_km": 400,
                         "view": "relief", "player_visible": False}]}
    base.update(campaign)
    (tmp_path / "campaigns.json").write_text(json.dumps({"version": 1, "active_id": "c1", "campaigns": [base]}))
    monkeypatch.setattr(player_handout, "build_lore_overlay",
                        lambda _dir: {"features": FEATURES, "categories": CATEGORIES})
    return tmp_path


def _data(page):
    raw = re.search(r'<script id="places" type="application/json">(.*?)</script>', page, re.S).group(1)
    return json.loads(raw.replace("<\\/", "</"))


def test_only_what_the_campaign_shows_players_is_in_the_page(tmp_path, monkeypatch):
    result = player_handout.build(str(_world(tmp_path, monkeypatch)))
    page = result["html"]
    names = [row["name"] for row in _data(page)["places"]]
    # Capitals are shown; settlements are not a player category here; of the
    # secrets only the revealed one; hotspots never.
    assert names == ["Anchor", "The Glass Wood"]
    for hidden in ("Brine", "The Sunken Crown", "Hidden Door", "Salt stairs", "Secret smuggling run",
                   "Cult territory", "GM ONLY", "lich", "traitor", "Revealed in session three"):
        assert hidden not in page, hidden
    assert "The voyage" in page and "The Shallows" in page
    data = _data(page)
    assert data["world"] == "The Known Coast" and data["intro"] == "What the party has seen from the ship."
    assert all(row["summary"] == "" for row in data["places"])
    assert "<title>The Known Coast</title>" in page


def test_a_campaign_without_a_whole_world_sheet_for_players_is_refused(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, visible_map_views=["realms"], base_map_view="realms")
    with pytest.raises(ValueError, match="relief or biome"):
        player_handout.build(str(world))
    with pytest.raises(KeyError):
        player_handout.build(str(_world(tmp_path / "other", monkeypatch)), "no-such-campaign")


def test_the_route_sends_it_as_a_download(tmp_path, monkeypatch):
    from studio_routes.world_exports import get_player_handout
    world = _world(tmp_path, monkeypatch)
    response = get_player_handout("w1", str(world), {"campaign": ["c1"]}, {})
    # Named for the world (world_ids.export_stem); this one has no name, so
    # its folder.
    assert response.download_name == f"{world.name}_player_handout.html"
    assert "The Known Coast" in (world / "exports" / "player-handout-c1.html").read_text()


def test_the_tables_tokens_arrows_and_quests_reach_players_only_when_shown(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, clock={"day": 33},
                   tokens=[{"id": "k1", "name": "The Company", "lat": 10, "lon": 20, "player_visible": True,
                            "notes": "GM ONLY: one of them is the traitor",
                            "trail": [{"day": 0, "lat": 0, "lon": 0}, {"day": 33, "lat": 10, "lon": 20}]},
                           {"id": "k2", "name": "The Black Host", "lat": 5, "lon": 5, "player_visible": False}],
                   operations=[{"id": "o1", "title": "The siege of Anchor", "coordinates": [[18, 9], [20, 10]],
                                "player_visible": True},
                               {"id": "o2", "title": "Night raid", "coordinates": [[1, 1], [2, 2]],
                                "player_visible": False}],
                   quests=[{"id": "q1", "title": "Find the ferryman", "status": "done", "player_visible": True,
                            "player_text": "He waits at the salt stairs.", "notes": "GM ONLY: he is dead"},
                           {"id": "q2", "title": "Unmask the traitor", "player_visible": False}])
    page = player_handout.build(str(world))["html"]
    data = _data(page)
    for shown in ("The Company", "The siege of Anchor", "handout-arrow"):
        assert shown in page, shown
    for hidden in ("The Black Host", "Night raid", "Unmask the traitor", "GM ONLY", "traitor", "he is dead"):
        assert hidden not in page, hidden
    assert data["intro"].endswith("Quests: Find the ferryman (done): He waits at the salt stairs.")
    assert "· Day 34 · year 1" in data["subtitle"]


def test_only_the_campaign_board_cards_shown_to_players_reach_the_handout(tmp_path, monkeypatch):
    board = {"lanes": [{"id": "lane_play", "title": "In play"}], "cards": [
        {"id": "a", "lane": "lane_play", "kind": "quest", "title": "The ferry toll", "body": "Pay in salt.",
         "day": 2, "player_visible": True, "links": [{"kind": "pin", "id": "pin_1", "label": "Hidden Door"}]},
        {"id": "b", "lane": "lane_play", "kind": "threat", "title": "The lich wakes", "body": "GM ONLY: soon"}]}
    page = player_handout.build(str(_world(tmp_path, monkeypatch, board=board)))["html"]
    [card] = _data(page)["board"]
    assert {key: card[key] for key in ("lane", "title", "kind", "body")} == {
        "lane": "In play", "title": "The ferry toll", "kind": "Quest or hook", "body": "Pay in salt."}
    assert card["date"].startswith("Day 3")
    for hidden in ("The lich wakes", "GM ONLY", "Hidden Door"):
        assert hidden not in page, hidden
    # Without a shown card the page has no board at all.
    page = player_handout.build(str(_world(tmp_path / "again", monkeypatch)))["html"]
    assert "board" not in _data(page)


def test_embedded_downsampled_map_contains_no_covered_source_pixels(tmp_path, monkeypatch):
    import base64
    import io
    import numpy as np
    from world import campaign_fog
    fog = {'enabled': True, 'steps': [{'op': 'reveal', 'kind': 'area',
        'points': [[-150, -75], [17.3, -75], [17.3, 75], [-150, 75]]}]}
    world = _world(tmp_path, monkeypatch, fog=fog)
    source = world / 'projection_sources' / '01_relief.png'
    pixels = np.full((131, 259, 3), [55, 160, 112], dtype=np.uint8)
    Image.fromarray(pixels).save(source)
    first = player_handout.build(str(world), max_width=61)['html']
    known = campaign_fog.raster_visibility(fog, 259, 131)
    pixels[~known] = [245, 17, 199]
    Image.fromarray(pixels).save(source)
    second = player_handout.build(str(world), max_width=61)['html']
    # Changed only hidden source pixels, including the downsampling boundary.
    assert first == second
    payload = re.search(r'data:image/jpeg;base64,([^"\s]+)', second).group(1)
    picture = np.asarray(Image.open(io.BytesIO(base64.b64decode(payload))))
    assert np.max(np.abs(picture[15, -3].astype(int) - [11, 12, 15])) <= 3
    assert 'data:image' in second and str(source) not in second
