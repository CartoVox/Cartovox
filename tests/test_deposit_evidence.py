"""New prospects require saved geology and retain supported GIS exports."""
import json
import sqlite3

import numpy as np
import pytest

import test_deposits as base
from test_geopackage import _decode
from studio_routes.world_exports import dispatch_world_export_route
from world import deposits
from world.surface import BEDROCK_INDEX

NEW_MINERALS = ("phosphate", "potash", "limestone", "mica")


def _supported_fields():
    fields = base._fields()
    cols = np.indices(fields["land"].shape)[1]
    carbonate = fields["land"] & (cols >= 145) & (cols < base.BASIN[1])
    fields["bedrock_id"][carbonate] = BEDROCK_INDEX["carbonate_platform"]
    return fields


@pytest.mark.parametrize("elevation", [200., 500., 1800.])
@pytest.mark.parametrize("seed", [1, 991])
def test_elevation_alone_does_not_invent_new_host_rocks(elevation, seed):
    land = base._fields()["land"]
    fields = {"land": land, "elevation": np.where(land, elevation, -3000.)}
    scores = deposits.mineral_scores(fields)
    for mineral in NEW_MINERALS:
        assert not np.any(scores[mineral])
    assert deposits.place(fields, seed=seed, minerals=NEW_MINERALS) == []


@pytest.mark.parametrize("malformed", [False, True])
@pytest.mark.parametrize("field,minerals", [
    ("bedrock_id", ("phosphate", "limestone", "mica")),
    ("surface_crust_age_myr", ("mica",)),
    ("resource_evaporites", ("potash",)),
])
def test_absent_or_wrong_shape_evidence_cannot_supply_a_prospect(field, minerals, malformed):
    fields = _supported_fields()
    if malformed:
        fields[field] = fields[field][:1]
    else:
        fields.pop(field)
    # The shield fixture has no young-orogen metamorphic mica; its mica
    # requires both a saved felsic host and the saved age used by pegmatites.
    scores = deposits.mineral_scores(fields)
    for mineral in minerals:
        assert not np.any(scores[mineral])
    assert deposits.place(fields, seed=991, minerals=minerals) == []


def test_saved_young_orogen_can_supply_metamorphic_mica_without_a_default_age():
    fields = _supported_fields()
    fields.pop("surface_crust_age_myr")
    land = fields["land"]
    fields["bedrock_id"][land] = BEDROCK_INDEX["young_orogen"]
    rows = deposits.place(fields, seed=991, minerals=("mica",))
    assert rows and {row["setting"] for row in rows} == {"metamorphic"}


def test_saved_hosts_still_place_all_four_new_prospects():
    fields = _supported_fields()
    rows = deposits.place(fields, seed=991, minerals=NEW_MINERALS)
    assert {row["mineral"] for row in rows} == set(NEW_MINERALS)
    for row in rows:
        host = fields["bedrock_id"][row["row"], row["col"]]
        if row["mineral"] == "limestone":
            assert host == BEDROCK_INDEX["carbonate_platform"]
        elif row["mineral"] == "phosphate":
            assert host in (BEDROCK_INDEX["carbonate_platform"], BEDROCK_INDEX["sedimentary_basin"])
        elif row["mineral"] == "mica":
            assert host == BEDROCK_INDEX["ancient_shield"]
        elif row["mineral"] == "potash":
            assert fields["resource_evaporites"][row["row"], row["col"]] > 0


def test_supported_new_prospects_keep_their_identity_reason_and_point_in_both_gis_exports(tmp_path):
    world = base._world(tmp_path)
    np.savez_compressed(world / "world_data.npz", **_supported_fields())
    for kind in ("geojson", "gpkg"):
        response = dispatch_world_export_route(f"/api/worlds/synthetic/export/{kind}", query={},
                                               worlds_root=str(tmp_path))
        assert response.download_name == f"synthetic_features.{kind}"
    document = json.loads((world / "exports/world_features.geojson").read_text())
    expected = {f["properties"]["id"]: f for f in document["features"]
                if f["properties"].get("mineral") in NEW_MINERALS}
    assert {f["properties"]["mineral"] for f in expected.values()} == set(NEW_MINERALS)
    with sqlite3.connect(world / "exports/world_features.gpkg") as connection:
        rows = connection.execute("SELECT id, mineral, reason, geom FROM deposit").fetchall()
    actual = {identity: (mineral, reason, _decode(geometry))
              for identity, mineral, reason, geometry in rows if mineral in NEW_MINERALS}
    assert set(actual) == set(expected)
    for identity, (mineral, reason, (_, _, kind, point)) in actual.items():
        feature = expected[identity]
        assert mineral == feature["properties"]["mineral"]
        assert reason == feature["properties"]["reason"]
        assert kind == "Point" and point == feature["geometry"]["coordinates"]


def test_a_previous_rules_cache_cannot_retain_an_unsupported_mica_prospect(tmp_path, monkeypatch):
    world = base._world(tmp_path)
    fields = base._fields()
    np.savez_compressed(world / "world_data.npz", land=fields["land"],
                        elevation=np.where(fields["land"], 500., -3000.))
    stale = deposits.build(str(world))
    stale["deposits"].append({"id": "mica-01", "mineral": "mica"})
    with monkeypatch.context() as previous:
        previous.setattr(deposits, "RULES_VERSION", 3)
        stale["fingerprint"] = deposits.fingerprint(str(world))
        stale["rules_version"] = 3
    cache = world / deposits.CACHE_DIR / deposits.CACHE_FILE
    cache.parent.mkdir()
    cache.write_text(json.dumps(stale))
    deposits._MEMORY.clear()
    current = deposits.world_deposits(str(world))
    assert current["fingerprint"] != stale["fingerprint"]
    assert not any(row["mineral"] in NEW_MINERALS for row in current["deposits"])
    assert json.loads(cache.read_text())["fingerprint"] == current["fingerprint"]
