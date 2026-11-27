"""The sites a road makes, proposed from a small made-up world."""

import json

import numpy as np

from world import route_sites


def _world(tmp_path, *, river_width=120.0, river_depth=3.0):
    height, width = 360, 720
    lat = 90.0 - (np.arange(height) + 0.5) * 0.5
    lon = -180.0 + (np.arange(width) + 0.5) * 0.5
    inside = (np.abs(lat)[:, None] < 20.0) & (lon[None, :] > -30.0) & (lon[None, :] < 30.0)
    elevation = np.where(inside, 300.0, -2000.0).astype(np.float32)
    river = inside & (np.abs(lon[None, :] - 0.25) < 0.3)
    realm = np.where(inside, np.where(lon[None, :] < 10.0, 1, 2), 0).astype(np.int16)
    np.savez(tmp_path / "world_data.npz", elevation=elevation, land=inside, is_river=river,
             channel_width_m=np.where(river, river_width, 0.0).astype(np.float32),
             channel_depth_m=np.where(river, river_depth, 0.0).astype(np.float32), realm=realm)
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "towns": [{"lat": 0.0, "lon": -20.0}, {"lat": 0.0, "lon": 20.0}],
        "names": {"cities": {"t1": "Westmere", "t2": "Eastholt"}},
    }))
    return str(tmp_path)


ROAD = {"id": "road_1", "name": "Westmere–Eastholt road", "category": "roads",
        "segments": [[[-20.0, 0.0], [20.0, 0.0]]]}
FEATURES = [
    {"id": "t1", "name": "Westmere", "category": "settlements", "lat": 0.0, "lon": -20.0},
    {"id": "p1", "name": "Saltreach", "category": "ports", "lat": 19.6, "lon": -29.6},
    {"id": "pass_1", "name": "Grey Gap", "category": "passes", "lat": 5.0, "lon": 5.0},
]


def _kinds(sites):
    return {site["kind"] for site in sites}


def test_a_road_across_a_river_and_a_border_makes_its_sites(tmp_path):
    sites = route_sites.route_sites(_world(tmp_path), FEATURES, [ROAD])
    kinds = _kinds(sites)
    assert {"bridge", "watchtower", "waystation", "lighthouse"} <= kinds
    bridge = next(site for site in sites if site["kind"] == "bridge")
    assert abs(bridge["lon"]) < 1.0 and bridge["width_m"] == 120.0
    assert bridge["icon"] == "bridge" and bridge["category"] == "route_sites"
    # Named for the nearest town, in that town's own name.
    assert bridge["name"] in ("Westmere Bridge", "Eastholt Bridge")
    border = [site for site in sites if site["kind"] == "watchtower" and "realm" in site["summary"]]
    assert len(border) == 1 and 9.0 < border[0]["lon"] < 11.0
    assert any(site["name"] == "Grey Gap Watch" for site in sites)
    light = next(site for site in sites if site["kind"] == "lighthouse")
    assert light["name"] == "Saltreach Light"
    # 4,450 km of road with towns only at its ends: a stop each day out of reach of them.
    stops = [site for site in sites if site["kind"] == "waystation"]
    assert len(stops) > 50
    lons = sorted(site["lon"] for site in stops)
    assert all(b - a > 0.3 for a, b in zip(lons, lons[1:]))


def test_a_shallow_stream_is_forded_and_a_great_river_ferried(tmp_path):
    assert "ford" in _kinds(route_sites.route_sites(
        _world(tmp_path, river_width=25.0, river_depth=0.6), FEATURES, [ROAD]))
    wide = tmp_path / "wide"
    wide.mkdir()
    assert "ferry" in _kinds(route_sites.route_sites(
        _world(wide, river_width=800.0, river_depth=9.0), FEATURES, [ROAD]))


def test_the_game_master_sees_every_battle_and_players_only_those_shown(tmp_path):
    from world.player_handout import visible
    world = _world(tmp_path)
    (tmp_path / "campaigns.json").write_text(json.dumps({"campaigns": [
        {"id": "c1", "battles": [
            {"id": "b1", "title": "Battle of the Ford", "place": {"lat": 1.0, "lon": 0.5},
             "player_visible": True, "player_summary": "The ford held.", "result": {}},
            {"id": "b2", "title": "Secret skirmish", "place": {"lat": 2.0, "lon": 1.5},
             "player_visible": False, "result": {}}]},
        {"id": "c2", "battles": [
            {"id": "b3", "title": "Another table's rout", "place": {"lat": 1.5, "lon": 1.0},
             "player_visible": True, "result": {}}]},
    ]}))
    fields = [site for site in route_sites.route_sites(world, FEATURES, [ROAD])
              if site["kind"] == "battlefield"]
    # The game master's layer: every battle, each saying whether it is shown.
    assert {site["name"]: (site["players"], site["campaign_id"]) for site in fields} == {
        "Battle of the Ford": (True, "c1"), "Secret skirmish": (False, "c1"),
        "Another table's rout": (True, "c2")}
    assert fields[0]["category"] == "battlefields" and fields[0]["icon"] == "swords"
    secret = next(site for site in fields if site["name"] == "Secret skirmish")
    assert secret["summary"].startswith("Not shown to players")
    # Player mode and every player export: c1's players see their shown
    # battle only, never c1's secret one nor c2's.
    campaign = {"id": "c1", "visible_lore_categories": ["battlefields"]}
    rows = [{"category": "battlefields", "name": site["name"], "show_players": site["players"],
             "campaign_id": site["campaign_id"]} for site in fields]
    assert [row["name"] for row in rows if visible(row, campaign)] == ["Battle of the Ford"]
    # A war of the Chronicle is the world's history, shown to any table.
    assert visible({"category": "battlefields", "show_players": True}, campaign)
    # A campaign that does not show the layer shows none of it.
    assert not any(visible(row, {"id": "c1", "visible_lore_categories": []}) for row in rows)


def test_sites_are_stable_between_reads(tmp_path):
    world = _world(tmp_path)
    first = route_sites.route_sites(world, FEATURES, [ROAD])
    assert first == route_sites.route_sites(world, FEATURES, [ROAD])
    assert len({site["id"] for site in first}) == len(first)


def test_a_named_place_inside_a_sentence_keeps_its_article_lower_case():
    """A treasure map's line read "Deep in The Awakohatu Lava Tube"."""
    assert route_sites._within("The Awakohatu Lava Tube") == "the Awakohatu Lava Tube"
    assert route_sites._within("Tholrond Caves") == "Tholrond Caves"
    assert route_sites._within("Thebes Grotto") == "Thebes Grotto"
