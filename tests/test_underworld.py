"""The Underworld layer (world/underworld.py): portals on their surface
features, rivers from sinks to outlets, journeys through portals, a
deterministic layer and an untouched surface."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from world import underworld
from world.surface import BEDROCK_INDEX
from world.tectonics import RIFT

ROWS, COLS = 90, 180


def _lat(row):
    return round(90.0 - (row + 0.5) * 180.0 / ROWS, 4)


def _lon(col):
    return round(-180.0 + (col + 0.5) * 360.0 / COLS, 4)


def _fields():
    """A continent: wet limestone in the west sloping to a western coast, a
    rift with basalt in the east, and a thick aquifer under the limestone."""
    yy, xx = np.mgrid[:ROWS, :COLS]
    land = (yy >= 20) & (yy < 70) & (xx >= 20) & (xx < 150)
    elevation = np.where(land, 10.0 + 6.0 * (xx - 20), -3000.0)
    bedrock = np.full((ROWS, COLS), BEDROCK_INDEX["water"], dtype=np.int16)
    bedrock[land] = BEDROCK_INDEX["continental"]
    bedrock[land & (xx < 80)] = BEDROCK_INDEX["carbonate_platform"]
    bedrock[land & (xx >= 110) & (xx < 130)] = BEDROCK_INDEX["rift_basalt"]
    boundary = np.zeros((ROWS, COLS), dtype=np.int16)
    boundary[land & (xx >= 118) & (xx <= 121)] = RIFT
    intensity = np.where(boundary > 0, 1.0, 0.0)
    receiver = np.full((ROWS, COLS), -1, dtype=np.int32)
    # Every land cell drains west, downhill, to the sea.
    receiver[land] = (yy * COLS + xx - 1)[land]
    aquifer_id = np.full((ROWS, COLS), -1, dtype=np.int32)
    aquifer_id[land & (xx >= 30) & (xx < 70) & (yy >= 30) & (yy < 60)] = 0
    thickness = np.where(aquifer_id == 0, 300.0 + (xx % 7) * 20.0, 0.0)
    return {
        "land": land, "elevation": elevation, "bedrock_id": bedrock,
        "boundary_type": boundary, "boundary_intensity": intensity,
        "precip_annual": np.where(land, 1600.0, 0.0), "temp_annual": np.full((ROWS, COLS), 22.0),
        "substrate_permeability": np.full((ROWS, COLS), 0.5),
        "depth_to_water_m": np.where(xx < 60, 8.0, 120.0),
        "aquifer_thickness_m": thickness, "aquifer_id": aquifer_id,
        "resource_geothermal": np.where(land & (xx >= 112) & (xx < 128), 0.8, 0.0),
        "continental_crust": land, "flow_receiver_a": receiver,
        "realm": np.where(land, 0, -1).astype(np.int16),
    }


def _sites():
    def site(kind, sid, row, col, **extra):
        return {"kind": kind, "id": sid, "row": row, "col": col, "lat": _lat(row), "lon": _lon(col),
                "name": f"Site {sid}", "elevation_m": 10 + 6 * (col - 20), **extra}
    return [site("sinkholes", "K1", 40, 60), site("cenote", "K2", 45, 40),
            site("karst_cave", "K3", 35, 70), site("caldera", "V1", 45, 120, status="active"),
            site("caldera", "V2", 30, 125, status="extinct"), site("peak", "L1", 50, 100)]


def _deposits():
    return [{"id": "copper-01", "mineral": "copper", "mineral_name": "Copper", "group": "metals",
             "setting": "porphyry", "worked": True, "richness": 1.0, "row": 50, "col": 125,
             "lat": _lat(50), "lon": _lon(125), "name": "The Copper Delvings"},
            {"id": "gold-01", "mineral": "gold", "group": "metals", "setting": "placer", "worked": True,
             "richness": 1.0, "row": 55, "col": 90, "lat": _lat(55), "lon": _lon(90)}]


_AQUIFERS = [{"id": "aq_0000", "saturated_thickness_m": 320.0, "stored_water_km3": 90000.0,
              "renewable": True}]


def _place(fields=None):
    return underworld.place(fields or _fields(), seed=7, radius_km=6100.0, sites=_sites(),
                            deposits=_deposits(), aquifers=_AQUIFERS)


def test_portals_sit_on_their_matching_surface_features():
    records, grids = _place()
    sites = {site["id"]: site for site in _sites()}
    kinds = {}
    for portal in records["portals"]:
        kinds[portal["kind"]] = portal
        if portal["source"] == "geosite":
            site = sites[portal["source_id"]]
            assert underworld.PORTAL_FROM_GEOSITE[site["kind"]] == portal["kind"]
            assert portal["native"] == [site["row"], site["col"]]
            assert (portal["lat"], portal["lon"]) == (site["lat"], site["lon"])
        else:
            # A shaft is a worked deposit's own, never a placer's gravels.
            assert portal["kind"] == "mine" and portal["source_id"] == "copper-01"
            assert portal["native"] == [50, 125]
        # Every portal is a way into the passages, and leads to a hall.
        assert grids["passage"][portal["row"], portal["col"]] == underworld.PASSAGE_PORTAL
    assert set(kinds) == {"sinkhole", "cenote", "cave_mouth", "caldera_vent", "mine"}
    # An extinct caldera is no way down; a peak is no portal at all.
    assert {p["source_id"] for p in records["portals"]} >= {"K1", "K2", "K3", "V1", "copper-01"}
    assert not {"V2", "L1", "gold-01"} & {p["source_id"] for p in records["portals"]}
    caverns = {row["id"] for row in records["caverns"]}
    assert caverns and any(p.get("leads_to") in caverns for p in records["portals"])


def test_underground_rivers_flow_from_their_sinks_down_to_an_outlet():
    fields = _fields()
    records, _grids = _place(fields)
    assert records["rivers"]
    portals = {row["id"]: row for row in records["portals"]}
    elevation = fields["elevation"].reshape(-1)
    receiver = fields["flow_receiver_a"].reshape(-1)
    for river in records["rivers"]:
        sink = portals[river["sink_portal"]]
        assert sink["kind"] in underworld.SINK_PORTALS
        path = river["native_path"]
        assert path[0] == sink["native"][0] * COLS + sink["native"][1]
        # Each step is the surface's own drainage, never uphill.
        for here, there in zip(path[:-1], path[1:]):
            assert receiver[here] == there
            assert elevation[there] <= elevation[here]
        assert river["outlet_elevation_m"] < river["sink_elevation_m"]
        assert river["outlet"] in {"spring", "coast", "sea", "sump"}
        if river["outlet"] == "sea":
            assert river["outlet_sea"] in {row["id"] for row in records["seas"]}


def test_the_layer_is_deterministic_and_leaves_its_fields_alone():
    fields = _fields()
    before = {name: hashlib.sha256(np.ascontiguousarray(value).tobytes()).hexdigest()
              for name, value in fields.items()}
    first, first_grids = _place(fields)
    second, second_grids = _place(_fields())
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    for name in first_grids:
        assert np.array_equal(first_grids[name], second_grids[name])
    after = {name: hashlib.sha256(np.ascontiguousarray(value).tobytes()).hexdigest()
             for name, value in fields.items()}
    assert before == after


def test_the_layer_reads_its_biomes_tiers_seas_and_heat():
    records, grids = _place()
    assert records["seas"] and records["seas"][0]["aquifer"] == "aq_0000"
    assert (grids["biome"] == underworld.BIOME_VALUES["underground_sea"]).any()
    # The hot rift is a heat zone and its tunnels; the land outside the
    # underworld has no biome.
    assert grids["heat"][45, 120] > 0
    assert set(np.unique(grids["tier"])) <= {0, 1, 2, 3}
    assert not grids["biome"][~_fields()["land"] & (grids["passage"] == 0)].any()
    assert records["tunnels"] and all(t["length_km"] > 0 for t in records["tunnels"])
    counts = records["counts"]
    assert counts["portals"] == len(records["portals"]) and counts["caverns"] == len(records["caverns"])


def test_a_finer_world_is_read_on_a_bounded_grid():
    assert underworld.reading_factor(360, 720) == 1
    assert underworld.reading_factor(720, 1440) == 2
    assert underworld.reading_factor(1440, 2880) == 4


# ---------------------------------------------------------------------------
# A saved world: the cache, the surface and a journey through two portals
# ---------------------------------------------------------------------------

def _saved_world(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from professionalization_world import build_professionalization_world
    return build_professionalization_world(tmp_path)


def _tree(root: Path):
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()
            and ".geosites-cache" not in path.parts and ".deposits-cache" not in path.parts}


def test_a_saved_world_keeps_its_surface_and_caches_the_layer(tmp_path):
    world = _saved_world(tmp_path)
    before = _tree(world)
    records, grids = underworld.world_underworld(str(world))
    assert _tree(world) == before
    assert (world / ".geosites-cache" / underworld.CACHE_FILE).is_file()
    again, _grids = underworld.world_underworld(str(world))
    assert again["fingerprint"] == records["fingerprint"]
    assert underworld.cached_underworld(str(world))["fingerprint"] == records["fingerprint"]


def test_a_journey_goes_down_one_portal_and_up_another(tmp_path, monkeypatch):
    from professionalization_world import HEIGHT, WIDTH, _lat as lat, _lon as lon
    world = _saved_world(tmp_path)
    # A passage under the continent from a portal beside Westhaven (row 12,
    # column 8) to one beside Eastmere (row 12, column 28), past a hall.
    passage = np.zeros((HEIGHT, WIDTH), dtype=np.uint8)
    passage[13, 8:29] = underworld.PASSAGE_TUNNEL
    passage[13, 18] = underworld.PASSAGE_CAVERN
    passage[13, 8] = passage[13, 28] = underworld.PASSAGE_PORTAL
    zeros = np.zeros_like(passage)
    records = {"shape": [HEIGHT, WIDTH], "portals": [
        {"id": "P1", "kind": "cenote", "name": "West Well", "row": 13, "col": 8, "lat": lat(13), "lon": lon(8)},
        {"id": "P2", "kind": "mine", "name": "East Shaft", "row": 13, "col": 28, "lat": lat(13), "lon": lon(28)}],
        "caverns": [{"id": "C1", "kind": "mega_cavern", "name": "The Middle Hall", "row": 13, "col": 18,
                     "lat": lat(13), "lon": lon(18)}], "seas": []}
    monkeypatch.setattr(underworld, "world_underworld",
                        lambda world_dir, **_k: (records, {"passage": passage, "biome": zeros, "heat": zeros}))
    from world.travel import solve_travel_route
    result = solve_travel_route(str(world), "C1", "s1", "underworld")
    legs = result["door_to_door"]["legs"]
    assert [leg["kind"] for leg in legs] == ["land", "underworld", "land"]
    route = result["route"]["coordinates"]
    assert route[0] == pytest.approx([lon(8), lat(13)]) and route[-1] == pytest.approx([lon(28), lat(13)])
    assert [row["name"] for row in result["underworld"]["passes"]] == ["West Well", "East Shaft", "The Middle Hall"]
    assert result["hazards"][0]["label"] == "lightless passages"
    assert result["mode_label"] == "Through the Underworld"
    # Lightless and roped: slower than walking the same distance in the sun.
    assert result["travel_days"] > result["distance_km"] / 27.0
