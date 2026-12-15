"""Generated transport prose must agree with the actual mapped network."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world.lore import LoreForge
from world.sphere import Grid
from world.transport_facts import lore_routes, transport_records


def example(radius=3200):
    grid = Grid(8, 4, radius)
    cities = [{"row": 1, "col": 0, "lat": 22.5, "lon": -157.5},
              {"row": 1, "col": 7, "lat": 22.5, "lon": 157.5}]
    civ = SimpleNamespace(cradles=cities, secondary=[], towns=[])
    names = {"world": "Connections", "cities": {"C1": "Ash", "C2": "Birch"}}
    settlement = SimpleNamespace(g=grid, realm_seats=cities, roads=[], road_ends=[],
        sea_lanes=[], sea_lane_roles=[], railways=[], railway_ends=[])
    realms = [{"id": f"realm_{i}", "capital": name, "name": f"Realm {name}"}
              for i, name in enumerate(("Ash", "Birch"), 1)]
    forge = LoreForge(7, names, civ, None, None, settlement, {"planet": {"radius_km": radius}})
    return forge, realms


def test_no_solved_connections_means_no_invented_capital_road():
    forge, realms = example()
    trade = forge._generate_trade_and_resources(realms)
    assert trade["routes"] == []
    assert trade["transport_coverage"]["mapped_paths"] == 0
    assert all("measured production" not in row["use"] for row in trade["resources"])


@pytest.mark.parametrize("kind,path_key,end_key", [
    ("road", "roads", "road_ends"), ("sea_lane", "sea_lanes", "sea_lane_roles"),
    ("railway", "railways", "railway_ends")])
def test_routes_have_the_same_identity_name_endpoints_and_length_in_lore_and_gis(tmp_path, kind, path_key, end_key):
    from world.export import export_geojson
    forge, realms = example()
    setattr(forge.settle, path_key, [np.array([[1, 0], [1, 7]])])
    setattr(forge.settle, end_key, [["C1", "C2"]])
    trade = forge._generate_trade_and_resources(realms)
    assert len(trade["routes"]) == 1
    route = trade["routes"][0]
    assert route["kind"] == kind
    assert route["goods_traded"] is None and route["major_hazard"] is None
    assert route["endpoint_ids"] == ["C1", "C2"]
    assert 0 < route["length_km"] < np.pi * 3200 / 2  # short seam crossing
    export_geojson(str(tmp_path), forge.settle.g, np.zeros((4, 8), bool),
                   SimpleNamespace(), forge.civ, None, forge.settle, forge.names)
    features = json.loads((tmp_path / "world_features.geojson").read_text())["features"]
    mapped = next(row["properties"] for row in features if row["properties"].get("id") == route["evidence"]["feature_id"])
    assert mapped["name"] == route["name"]
    assert mapped["endpoints"] == route["endpoint_ids"]
    assert mapped["length_km"] == route["length_km"]
    assert mapped["source_fingerprint"] == route["evidence"]["source_fingerprint"]


def test_an_unassigned_drawn_endpoint_is_not_assigned_to_a_nearby_capital():
    forge, _ = example()
    forge.settle.roads = [np.array([[1, 0], [1, 7]])]
    forge.settle.road_ends = [["C1", ""]]
    forge.settle.road_drawn = ["my-road"]
    forge.settle.road_names = ["The Open Road"]
    records = transport_records(forge.settle, forge.names)
    routes, coverage = lore_routes(forge.settle, forge.names)
    assert records[0]["name"] == "The Open Road"
    assert not records[0]["connection_known"]
    assert routes == [] and coverage["unassigned_endpoints"] == ["road_1"]


def test_planet_radius_scales_the_connection_and_its_evidence_fingerprint():
    lengths, fingerprints = [], []
    for radius in (3200, 6400):
        forge, _ = example(radius)
        forge.settle.roads = [np.array([[1, 0], [1, 7]])]
        forge.settle.road_ends = [["C1", "C2"]]
        row = transport_records(forge.settle, forge.names)[0]
        lengths.append(row["length_km"])
        fingerprints.append(row["source_fingerprint"])
    # Each displayed length is independently rounded to 0.1 km.
    assert lengths[1] == pytest.approx(lengths[0] * 2, abs=.151)
    assert fingerprints[0] != fingerprints[1]


def test_author_names_and_routes_keep_their_provenance_and_measured_connections_survive_no_lore():
    from world.lore import without_suggestions
    from world.lore_override import apply_lore_overrides
    forge, realms = example()
    forge.settle.roads = [np.array([[1, 0], [1, 7]])]
    forge.settle.road_ends = [["C1", "C2"]]
    forge.settle.road_drawn = ["authors-path"]
    forge.settle.road_names = ["The Lantern Road"]
    trade = forge._generate_trade_and_resources(realms)
    assert trade["routes"][0]["field_status"]["name"] == "author"
    stripped = without_suggestions({"trade": trade, "realms": []})
    assert len(stripped["trade"]["routes"]) == 1
    assert stripped["trade"]["resources"] == []
    authored = apply_lore_overrides(stripped, {"trade": {"routes": [
        {"name": "Sky ferry", "origin": "Ash", "destination": "Birch", "goods_traded": "moon dust"}]}})
    assert authored["trade"]["field_status"]["routes"] == "author"
    assert authored["trade"]["routes"][0]["goods_traded"] == "moon dust"


def test_mapped_neighbours_are_distinct_from_suggested_politics_and_real_border_focus():
    from world.lore_status import ensure_lore_field_status
    from world.lore import without_suggestions
    forge, _ = example()
    owners = np.full((4, 8), -1, np.int16)
    owners[1, 0], owners[1, 7] = 0, 1
    forge.settle.realm = owners
    realms = forge._generate_realms([])
    lore = ensure_lore_field_status({"realms": realms}, generated=True)
    left, right = realms
    assert left["neighbours"] == [right["name"]]
    assert left["field_status"]["neighbours"] == "measured"
    assert left["field_status"]["rivals"] == "generated_suggestion"
    border = left["border_evidence"][0]
    assert {tuple(cell) for cell in border["cells"]} == {(1, 0), (1, 7)}
    assert abs(border["sample"]["lon"]) == 180
    questions = forge._generate_author_questions(realms, {"routes": [], "resources": []}, [])
    focus = next(row["map_focus"] for row in questions if "borders" in row["dimensions"])
    assert focus["lon"] == border["sample"]["lon"]
    assert focus["lat"] == border["sample"]["lat"]
    assert all("course of" not in text and "passes of" not in text for text in left["disputes"])
    stripped = without_suggestions(lore)
    assert stripped["realms"][0]["neighbours"] == [right["name"]]
    assert stripped["realms"][0]["rivals"] == []


def test_unconnected_realms_are_not_given_a_shared_frontier_in_the_present_timeline():
    forge, realms = example()
    eras = forge._generate_timeline("Connections", realms, {"routes": [], "resources": []}, [])
    frontier = next(event for era in eras for event in era["events"] if event.get("id") == "event_present_frontier")
    assert "recorded seat" in frontier["event"]
    assert "shared" not in frontier["event"]
    assert "best-watered" not in json.dumps(frontier)


@pytest.mark.parametrize("kind,path_key,end_key,drawn_key,name_key", [
    ("road", "roads", "road_ends", "road_drawn", "road_names"),
    ("sea_lane", "sea_lanes", "sea_lane_roles", "sea_lane_drawn", "sea_lane_names"),
    ("railway", "railways", "railway_ends", "railway_drawn", "railway_names"),
])
def test_only_a_literal_route_label_stays_when_an_endpoint_changes(kind, path_key, end_key, drawn_key, name_key):
    from world.lore_override import apply_lore_overrides

    forge, realms = example()
    setattr(forge.settle, path_key, [np.array([[1, 0], [1, 7]])] * 2)
    setattr(forge.settle, end_key, [["C1", "C2"]] * 2)
    setattr(forge.settle, drawn_key, ["drawn-1", "drawn-2"])
    # Even a literal label identical to the original default is the author's.
    default = transport_records(forge.settle, forge.names)[0]["name"]
    setattr(forge.settle, name_key, ["", default])
    lore = {"trade": forge._generate_trade_and_resources(realms)}
    applied = apply_lore_overrides(lore, {"renames": {"cities": {"C1": "Ash Bay"}}}, names=forge.names)
    fresh = transport_records(forge.settle, forge.names)
    automatic, literal = applied["trade"]["routes"]
    assert automatic["kind"] == kind and automatic["field_status"]["name"] == "generated"
    assert automatic["name"] == fresh[0]["name"] != default
    assert literal["field_status"]["name"] == "author"
    assert literal["name"] == fresh[1]["name"] == default
