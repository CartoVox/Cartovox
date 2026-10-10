"""Economic facts agree across sources, authored edits and written views."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import markets
from world.economic_facts import sync
from world.economic_validation import check_saved_economy
from world.market_transport import connections
from world.sphere import Grid
from world.transport_facts import transport_records, write_transport_source


def edge(fid, left, right, length, kind="road"):
    return {"id": fid, "endpoints": [left, right], "length_km": length,
            "kind": kind, "source_fingerprint": fid, "connection_known": True}


def test_older_mineral_access_is_explicitly_unverified_until_recomputed(tmp_path):
    from world.deposits import RULES_VERSION
    old = {'economic_evidence_version': 1, 'markets': [{'provenance': {
        'version': markets.MARKET_RULES_VERSION, 'deposits_known': True,
        'ground_evidence': {'deposit_rules_version': RULES_VERSION - 1}}}]}
    path = tmp_path / 'world_lore.json'
    path.write_text(json.dumps(old))
    result = check_saved_economy(tmp_path)
    assert result.status == 'warning'
    assert 'earlier mineral access rules' in result.message
    assert result.evidence['current_deposit_rules'] == RULES_VERSION
    assert json.loads(path.read_text()) == old


def market(sid, raw, paths=None):
    return {"id": f"market_{sid}", "settlement": sid, "name": sid, "realm_id": sid,
            "raw_supply": raw, "supply": dict(raw), "lat": 0., "lon": 0., "port": True,
            "market_connections": paths, "towns": [], "radius_km": 3200.}


def test_access_uses_intermediate_nodes_and_keeps_physical_length_separate_from_cost():
    rows = [edge("road_1", "C1", "t1", 100), edge("sea_lane_1", "t1", "C2", 800, "sea_lane"),
            edge("railway_1", "C1", "C2", 550, "railway")]
    result = connections(rows, ["C1", "C2", "C3"], 1000)
    path = result["connections"]["C1"]["C2"]
    assert path == {"cost_km": 500., "distance_km": 900., "path_ids": ["road_1", "sea_lane_1"]}
    assert "C3" not in result["connections"]["C1"]
    assert connections(list(reversed(rows)), ["C2", "C1", "C3"], 1000) == result
    lore = {"markets": [market("C1", {}, result["connections"]["C1"]),
                        market("C2", {"tin": 2}, result["connections"]["C2"])]}
    markets.apply(lore, {})
    price = lore["markets"][0]["prices"]["tin"]
    assert price["distance_km"] == 900. and price["cost_km"] == 500.
    assert price["method"] == "mapped_path_cost" and price["path_ids"] == path["path_ids"]


def test_nearby_disconnected_ports_do_not_establish_imports_bronze_or_export_demand():
    lore = {"markets": [market("C1", {"copper": 3}, {}), market("C2", {"tin": 3}, {})]}
    markets.apply(lore, {})
    for row in lore["markets"]:
        assert "bronze" not in row["supply"]
        assert row["buys"] == []
        assert len(row["prices"]) == 1
        assert markets.realm_trade(lore, row["realm_id"])["exports"] == []


def test_craft_inputs_and_author_exceptions_recompute_and_undo_without_promoting_notes():
    row = market("C1", {"iron": 3, "coal": 1, "copper": 1, "tin": 1}, {})
    lore = {"markets": [row]}
    markets.apply(lore, {})
    assert {"steel", "bronze"} <= row["supply"].keys()
    markets.apply(lore, {"edits": {row["id"]: {"removed": ["iron", "tin"], "notes": "A fair"}}})
    assert not {"steel", "bronze", "iron", "tin"} & row["supply"].keys()
    assert row["field_status"]["famous_for"] == "generated_suggestion"
    markets.apply(lore, {"edits": {row["id"]: {"removed": ["iron"], "added": ["steel"]}}})
    assert "steel" in row["supply"] and "iron" not in row["supply"]
    resource = lore["trade"]["resources"][0]
    assert next(good for good in resource["goods"] if good["id"] == "steel")["status"] == "author"
    markets.apply(lore, {})
    assert {"steel", "bronze", "iron", "tin"} <= row["supply"].keys()
    empty = {"markets": [market("C1", {}, {})]}
    markets.apply(empty, {})
    markets.apply(empty, {"edits": {"market_C1": {"added": ["gold"]}}})
    markets.apply(empty, {})
    assert empty["markets"][0]["supply"] == {}


def test_town_seated_realm_keeps_its_own_local_goods():
    summary = {"cradles": [{"row": 1, "col": 1, "lat": 0, "lon": 0}],
               "towns": [{"row": 1, "col": 2, "lat": 0, "lon": 1, "biome": "Mediterranean woodland"},
                         {"row": 1, "col": 3, "lat": 0, "lon": 2, "kind": "steppe margin / pastoral"}],
               "names": {"cities": {"C1": "Capital", "t1": "Small Seat", "t2": "Village"}}}
    lore = {"realms": [{"id": "a", "name": "A", "capital": "Capital"},
                       {"id": "b", "name": "B", "capital": "Small Seat"}]}
    rows = markets.generated(lore, summary, {"a": ["C1"], "b": ["t1", "t2"]}, transport=[])
    own = next(row for row in rows if row["realm_id"] == "b")
    assert own["settlement"] == "t1" and own["towns"] == ["t2"]
    assert {"wine", "horses"} <= own["supply"].keys()
    assert rows[0]["towns"] == []


def test_resource_views_and_prompts_share_market_goods_and_keep_authored_replacements():
    lore = {"markets": [market("C1", {"iron": 2}, {})],
            "realms": [{"id": "C1", "name": "Realm", "capital": "C1"}],
            "author_questions": [{"id": "decision_C1_exchange", "realm_id": "C1"}]}
    markets.apply(lore, {})
    resource = lore["trade"]["resources"][0]
    assert [good["id"] for good in resource["goods"]] == ["iron"]
    question = lore["author_questions"][0]
    assert question["measured_evidence"] == [{"label": "Recorded capital", "value": "C1", "source": "realm.capital"}]
    assert question["modelled_context"][0]["value"] == resource["name"]
    assert all(item["status"] == "modelled" for option in lore["realms"][0]["government_alternatives"]
               for item in option["evidence"] if item["source"] == "trade.resources")
    authored = [{"realm_id": "C1", "name": "Moon-metal", "location": "C1"}]
    lore["trade"].update(resources=authored, field_status={"resources": "author"})
    lore["realms"][0].update(government_alternatives=[{"type": "My Council"}],
                              field_status={"government_alternatives": "author"})
    sync(lore)
    assert lore["trade"]["resources"] == authored
    assert lore["realms"][0]["government_alternatives"] == [{"type": "My Council"}]
    assert question["modelled_context"][0]["status"] == "author"


@pytest.fixture
def saved_economy(tmp_path):
    grid = Grid(8, 4, 3200.)
    source = SimpleNamespace(roads=[np.array([[1, 0], [1, 7]])], road_ends=[["C1", "C2"]])
    names = {"cities": {"C1": "C1", "C2": "C2"}}
    write_transport_source(tmp_path, source, grid, names)
    access = connections(transport_records(source, names, grid=grid), names["cities"], markets.REACH_KM)
    rows = [market("C1", {"iron": 2}, access["connections"]["C1"]),
            market("C2", {"coal": 1}, access["connections"]["C2"])]
    for row in rows:
        row["provenance"] = {"version": markets.MARKET_RULES_VERSION}
        row["transport_basis"] = {k: v for k, v in access.items() if k != "connections"}
        row["goods_evidence"] = {k: [{"settlement": row["settlement"], "weight": v}] for k, v in row["raw_supply"].items()}
    lore = {"markets": rows}
    markets.apply(lore, {})
    for file, value in {"world_lore.json": lore, "world_config.json": {"radius_km": 3200., "save_json": False}}.items():
        (tmp_path / file).write_text(json.dumps(value))
    assert check_saved_economy(tmp_path).status == "pass"
    return tmp_path


@pytest.mark.parametrize("corrupt", [
    lambda lore: lore["markets"][0]["raw_supply"].update(iron=900),
    lambda lore: lore["markets"][0]["prices"]["coal"].update(distance_km=3),
    lambda lore: lore["markets"][0]["market_connections"].clear(),
    lambda lore: lore["markets"][0]["supply"].update(steel=1),
    lambda lore: lore["markets"][0].update(added=["gold"]),
    lambda lore: lore["trade"]["resources"][0].update(name="Invented surplus"),
])
def test_saved_market_contradictions_fail_the_publication_check(saved_economy, corrupt):
    path = saved_economy / "world_lore.json"
    lore = json.loads(path.read_text())
    corrupt(lore)
    path.write_text(json.dumps(lore))
    result = check_saved_economy(saved_economy)
    assert result.status == "error", result


def test_ground_evidence_ignores_folder_and_workers_but_not_planet_radius(saved_economy):
    lore_path = saved_economy / "world_lore.json"
    config_path = saved_economy / "world_config.json"
    lore = json.loads(lore_path.read_text())
    for row in lore["markets"]:
        row["provenance"]["ground_evidence"] = {"source_files": {}, "ground_settings": {"radius_km": 3200.}}
    lore_path.write_text(json.dumps(lore))
    assert check_saved_economy(saved_economy).status == "pass"
    config = json.loads(config_path.read_text())
    config.update(out_dir="/somewhere/else", climate_workers=4)
    config_path.write_text(json.dumps(config))
    assert check_saved_economy(saved_economy).status == "pass"
    config_path.write_text(json.dumps(dict(config, radius_km=6371.)))
    result = check_saved_economy(saved_economy)
    assert result.status == "error" and "planet radius" in json.dumps(result.evidence)


@pytest.mark.parametrize("version,status", [(1, "warning"), (None, "error"), (999, "error")])
def test_older_goods_rules_are_explicitly_unverified_and_unknown_rules_rejected(saved_economy, version, status):
    path = saved_economy / "world_lore.json"
    lore = json.loads(path.read_text())
    for row in lore["markets"]:
        row["provenance"]["version"] = version
    path.write_text(json.dumps(lore))
    result = check_saved_economy(saved_economy)
    assert result.status == status
    if status == "warning":
        assert "earlier goods rules" in result.message


def test_missing_habitat_evidence_is_explicit_for_legacy_and_fatal_for_fresh_publication(tmp_path):
    from world.goods import read
    from world.override import _reckon_goods
    np.savez(tmp_path / "world_data.npz", elevation=np.zeros((4, 8)))
    places = {"C1": {"row": 1, "col": 0, "lat": 22.5, "lon": -157.5}}
    result = read(str(tmp_path), places)
    assert not result["species_known"] and result["evidence"]["missing"]
    summary = {"cradles": list(places.values()), "names": {"cities": {"C1": "Ash"}}}
    with pytest.raises(ValueError, match="species evidence"):
        _reckon_goods(str(tmp_path), {}, summary, {"a": ["C1"]}, summary["names"], {}, 3200.)
