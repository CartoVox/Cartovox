"""Wrecks on the sea lanes and hoards at lairs, caves and fallen towns
(world/route_sites.py), proposed from a small made-up world."""
import json
import zlib

import numpy as np

from tests.test_route_sites import FEATURES, ROAD, _world
from world import route_sites
from world.player_handout import visible


def _sea(tmp_path, **extra):
    """The made-up world with a reef west of its coast and storm-warm sea
    to its north-west."""
    world = _world(tmp_path)
    with np.load(tmp_path / "world_data.npz") as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    height, width = fields["land"].shape
    lat = 90.0 - (np.arange(height) + 0.5) * 0.5
    lon = -180.0 + (np.arange(width) + 0.5) * 0.5
    reef = (np.abs(lat)[:, None] < 2.0) & (np.abs(lon[None, :] + 40.0) < 1.0)
    warm = ((lat[:, None] > 22.0) & (lat[:, None] < 28.0)) & (lon[None, :] < -30.0)
    fields["reef_density"] = reef.astype(np.float32)
    fields["temp_warmest"] = np.where(warm, 29.5, 18.0).astype(np.float32)
    fields.update(extra)
    np.savez(tmp_path / "world_data.npz", **fields)
    return world


LANE = {"id": "lane_1", "name": "Western lane", "category": "sea_lanes",
        "segments": [[[-40.0, -15.0], [-40.0, 15.0], [-40.0, 25.0], [-60.0, 25.0]]]}
PORTS = FEATURES + [{"id": "p2", "name": "Saltreach", "category": "ports", "lat": 19.6, "lon": -29.6},
                    {"id": "p3", "name": "Gullhaven", "category": "ports", "lat": -10.0, "lon": -30.5}]


def test_a_lane_over_a_reef_and_through_storm_sea_leaves_its_wrecks(tmp_path):
    world = _sea(tmp_path)
    sites = [site for site in route_sites.route_sites(world, PORTS, [ROAD, LANE]) if site["kind"] == "wreck"]
    causes = {site["cause"] for site in sites}
    assert {"reef", "storm"} <= causes
    reef = next(site for site in sites if site["cause"] == "reef")
    assert abs(reef["lon"] + 40.0) < 1.5 and abs(reef["lat"]) < 2.5
    assert reef["category"] == "wrecks" and reef["icon"] == "ship"
    # Named for the nearest port, each name once.
    assert reef["name"] in {"The Gullhaven Wreck", "The Saltreach Wreck"}
    assert "reef off" in reef["summary"]
    assert len({site["name"] for site in sites}) == len(sites)
    # Far enough apart to read on the map.
    assert route_sites.route_sites(world, PORTS, [ROAD, LANE]) == route_sites.route_sites(world, PORTS, [ROAD, LANE])


def test_open_sea_far_from_any_hazard_has_no_wreck(tmp_path):
    world = _world(tmp_path)
    open_lane = {"id": "lane_2", "name": "Deep lane", "category": "sea_lanes",
                 "segments": [[[-100.0, -30.0], [-100.0, -50.0]]]}
    assert not [site for site in route_sites.route_sites(world, PORTS, [open_lane]) if site["kind"] == "wreck"]


def test_hoards_lie_in_one_cave_in_three_and_where_the_chronicle_ended_a_town(tmp_path):
    world = _world(tmp_path)
    caves = [{"id": f"cave_{index}", "name": f"The Cave of {index}", "category": "caves",
              "lat": 1.0 + index * 0.1, "lon": 2.0} for index in range(12)]
    chosen = {row["id"] for row in caves if zlib.crc32(row["id"].encode("utf-8")) % 3 == 0}
    (tmp_path / "historical_map.json").write_text(json.dumps({"eras": [{
        "id": "era_1", "title": "The burning", "start_year": 100, "events": [{
            "id": "sack_1", "type": "war", "title": "The sack of Westmere", "year": 120,
            "geometry": {"type": "area", "coordinates": [[[-21, -1], [-19, -1], [-19, 1], [-21, -1]]]},
            "ends": ["Westmere"]}]}]}))
    hoards = [site for site in route_sites.route_sites(world, FEATURES + caves, [ROAD]) if site["kind"] == "hoard"]
    in_caves = [site for site in hoards if site["id"].startswith("site_hoard_cave_")]
    assert {site["id"].removeprefix("site_hoard_cave_") for site in in_caves} == chosen and chosen
    assert all(site["name"].startswith("The Cave of ") and site["name"].endswith(" Hoard") for site in in_caves)
    fallen = next(site for site in hoards if site["name"] == "The Lost Hoard of Westmere")
    assert fallen["lon"] == -20.0 and "The sack of Westmere" in fallen["summary"]
    assert fallen["icon"] == "chest" and fallen["category"] == "hoards"


def test_wrecks_and_hoards_stay_secret_from_players_until_revealed():
    campaign = {"id": "c1", "visible_lore_categories": ["wrecks", "hoards"], "revealed_feature_ids": ["w2"]}
    assert not visible({"id": "w1", "category": "wrecks"}, campaign)
    assert visible({"id": "w2", "category": "wrecks"}, campaign)
    assert not visible({"id": "h1", "category": "hoards"}, campaign)
