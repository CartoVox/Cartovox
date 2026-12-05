"""Oil and gas fields among the deposits (tester round 2026-10-02, request 17).

The fields are additive: every mineral that was placed before keeps the same
sites, grades and reasons (pinned below by digest against the rules as they
stood before oil and gas), and oil and gas lie on land in sedimentary basins
or under the shelf sea, never on the deep ocean floor.
"""
from __future__ import annotations

import hashlib
import json

import numpy as np

import test_deposits as base
from world import deposits, markets

FUELS = ("petroleum", "natural_gas")
#: The minerals added after (Delta V14), additive in the same way.
MODERN = ("uranium", "lithium", "rare_earths", "bauxite", "geothermal",
          # And a modern economy's rest (CartoVox 1.1.2), additive the same way.
          "nickel", "cobalt", "platinum", "chromium", "manganese", "tungsten", "molybdenum",
          "titanium", "graphite", "helium", "fluorite", "gypsum", "kaolin", "silica_sand")

#: sha256 (first 16) of the synthetic world's deposits under the rules before
#: oil and gas existed (main at 65810e50), by seed; pinned again at rules 7,
#: whose draws are each site's own (a mineral's draws never read another's).
BEFORE_FUELS = {991: (406, "5c09384755c22372"), 7: (406, "ff50bf373b7220e0")}


def _digest(records):
    return hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()[:16]


def _shelf_fields():
    fields = base._fields()
    land = fields["land"]
    rows, cols = np.mgrid[:base.ROWS, :base.COLS]
    in_basin = land & (cols >= base.BASIN[0]) & (cols < base.BASIN[1])
    # A shallow shelf over continental crust off the basin's eastern shore,
    # and deep ocean everywhere else at sea.
    shelf = (~land) & (cols >= base.BASIN[1]) & (cols < base.BASIN[1] + 6) \
        & (np.abs(90.0 - (rows + 0.5) * 2.0) < 40.0)
    fields["elevation"] = np.where(shelf, -120.0, fields["elevation"]).astype(np.float32)
    fields["continental_crust"] = land | shelf
    # One small oil-bearing patch in the basin, so the land does not crowd
    # every site off the shelf.
    patch = in_basin & (rows >= 40) & (rows < 47) & (cols >= 150) & (cols < 157)
    fields["resource_hydrocarbons"] = np.where(patch, 0.42, 0.0).astype(np.float32)
    # A humid basin: the base world's is a salt desert.
    fields["aridity"] = np.where(in_basin, 1.1, fields["aridity"]).astype(np.float32)
    return fields, shelf


def test_the_minerals_placed_before_oil_and_gas_did_not_move():
    for seed, (count, digest) in BEFORE_FUELS.items():
        records = [row for row in deposits.place(base._fields(), seed=seed)
                   if row["mineral"] not in FUELS + ("phosphate", "potash", "limestone", "mica")
                   + MODERN]
        assert (len(records), _digest(records)) == (count, digest), seed


def test_oil_and_gas_are_the_last_kinds_in_their_own_group():
    assert tuple(key for key in deposits.MINERAL_IDS
                 if deposits.MINERALS_BY_ID[key]["group"] == "fuels") == FUELS
    assert deposits.GROUPS[-1] == ("fuels", "Oil and gas")
    for mineral in FUELS:
        spec = deposits.MINERALS_BY_ID[mineral]
        assert spec["group"] == "fuels" and spec["offshore"] is True
        assert {"shelf", "delta"} <= set(spec["settings"])
    rows = {row["id"]: row for row in deposits.catalogue()}
    assert rows["petroleum"]["name"] == "Oil" and rows["petroleum"]["offshore"] is True
    assert "offshore" not in rows["tin"]


def test_fields_lie_in_the_basin_or_under_the_shelf_never_the_deep_sea():
    fields, shelf = _shelf_fields()
    # Seed 11 draws fields on both sides of the shore (991's sixteen all fall on land).
    records = [row for row in deposits.place(fields, seed=11) if row["mineral"] in FUELS]
    assert {row["mineral"] for row in records} == set(FUELS)
    land = fields["land"]
    offshore = [row for row in records if row.get("offshore")]
    onshore = [row for row in records if not row.get("offshore")]
    assert offshore and onshore
    for row in offshore:
        assert shelf[row["row"], row["col"]], row
        assert 0 < row["depth_m"] <= deposits.SHELF_DEPTH_M
        assert row["setting"] in ("shelf", "delta")
    for row in onshore:
        assert land[row["row"], row["col"]]
        assert base._province(row["col"]) == "basin", row


def test_placement_is_deterministic():
    fields, _shelf = _shelf_fields()
    first = deposits.place(fields, seed=5, minerals=FUELS)
    again = deposits.place(fields, seed=5, minerals=FUELS)
    assert first == again and first


def test_an_offshore_field_belongs_to_the_shore_it_lies_off():
    realm = np.full((5, 14), -1, dtype=np.int32)
    land = np.zeros((5, 14), dtype=bool)
    land[:, :3] = True
    realm[:, :3] = 4
    assert deposits._shore_realm(realm, land, 2, 5, 3) == 4
    assert deposits._shore_realm(realm, land, 2, 8, 2) == -1
    assert deposits._shore_realm(realm, land, 2, 12, 3) == 4, "across the date line"


def test_a_worked_oil_field_sells_pitch_and_gas_sells_nothing():
    assert {key: markets.DEPOSIT_GOODS[key] for key in FUELS} == {"petroleum": "pitch",
                                                                  "natural_gas": None}
    assert "pitch" in markets.GOODS
