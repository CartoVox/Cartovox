"""Summit names (world/names.py ``name_peaks``) and their lettering on the
World map (world/world_labels.py): each high range's summit named in the
tongue spoken there, after every other name, so no other name moves; the
World map sets each beside a mark on its peak, with its height on request."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np

from world import continent_labels, world_labels
from world.config import CONFIG
from world.names import PEAK_NAME_FLOOR_M, NameForge
from world.sphere import Grid

from test_world_labels import _save_world


def _named(ranges):
    grid = Grid(48, 24, 6100.0)
    civ = SimpleNamespace(cradles=[{"row": 8, "col": 6}, {"row": 8, "col": 40}],
                          secondary=[], towns=[])
    forge = NameForge(grid, CONFIG, civ, 4040)
    stats = {"mountain_ranges": ranges}
    named = forge.name_world(stats, SimpleNamespace(rivers=[]))
    return {**named, **forge.name_peaks(stats, named["ranges"])}


def _named_world_only(ranges):
    grid = Grid(48, 24, 6100.0)
    civ = SimpleNamespace(cradles=[{"row": 8, "col": 6}, {"row": 8, "col": 40}],
                          secondary=[], towns=[])
    return NameForge(grid, CONFIG, civ, 4040).name_world({"mountain_ranges": ranges},
                                                         SimpleNamespace(rivers=[]))


RANGES = [
    {"row": 8, "col": 8, "max_elev_m": 6542.0, "summit": {"row": 9, "col": 7}},
    {"row": 14, "col": 30, "max_elev_m": 1200.0, "summit": {"row": 15, "col": 31}},
    {"row": 6, "col": 40, "max_elev_m": 4100.0, "summit": {"row": 6, "col": 41}},
]


def test_each_high_range_names_its_summit_and_no_other_name_moves():
    named = _named(RANGES)
    assert set(named["peaks"]) == {"S1", "S3"}, "the low range's top is no peak"
    assert RANGES[1]["max_elev_m"] < PEAK_NAME_FLOOR_M
    sites = {site["id"]: site for site in named["peak_sites"]}
    assert sites["S1"]["row"] == 9 and sites["S1"]["col"] == 7
    assert sites["S1"]["height_m"] == 6542 and sites["S1"]["range"] == "M1"
    assert all(name and name not in named["ranges"].values() for name in named["peaks"].values())
    # Named last: the ranges, and everything else, are what they were.
    plain = _named_world_only(RANGES)
    assert {k: v for k, v in named.items() if k not in ("peaks", "peak_sites", "etymology")} \
        == {k: v for k, v in plain.items() if k != "etymology"}
    without = _named([{**rec, "summit": None} for rec in RANGES])
    assert "peaks" not in without and "peak_sites" not in without
    for bucket in ("world", "continents", "ranges", "cities", "realms"):
        assert named[bucket] == without[bucket]
    # Deterministic.
    assert _named(RANGES)["peaks"] == named["peaks"]


def test_the_world_map_letters_each_summit_beside_its_peak_with_its_height_on_request(tmp_path):
    root = _save_world(tmp_path / "peaks")
    summary = json.loads((root / "world_summary.json").read_text())
    summary["names"]["peaks"] = {"S1": "Mount Ithra"}
    summary["names"]["peak_sites"] = [{"id": "S1", "row": 33, "col": 45, "name": "Mount Ithra",
                                       "height_m": 2900, "range": "M1"}]
    (root / "world_summary.json").write_text(json.dumps(summary))
    features, _land = world_labels.world_features(str(root))
    (peak,) = [f for f in features if f["kind"] == "peak"]
    assert peak["name"]["name"] == "Mount Ithra" and peak["anchor"] == [33.0, 45.0]
    placed = world_labels.placed_names(str(root))
    (label,) = [row for row in placed["labels"] if row["id"] == "S1"]
    assert label["placement"] == "point" and label["mark"]
    _first, last = placed["zooms"]
    drawn = world_labels.labels_at(str(root), last)
    (shown,) = [row for row in drawn["labels"] if row["id"] == "S1"]
    assert shown["text"] == "Mount Ithra" and shown["mark"] and "offset_px" in shown
    metric = world_labels.labels_at(str(root), last, "metric")
    (tall,) = [row for row in metric["labels"] if row["id"] == "S1"]
    assert tall["text"] == "Mount Ithra 2,900 m"
    imperial = world_labels.labels_at(str(root), last, world_labels.clean_heights("imperial"))
    assert [row["text"] for row in imperial["labels"] if row["id"] == "S1"] == ["Mount Ithra 9,514 ft"]
    assert world_labels.clean_heights("") is None and world_labels.clean_heights("off") is None
    # An author's rename shows on the peak.
    (root / "name_registry.json").write_text(json.dumps({"records": [
        {"id": "x", "type": "peaks", "feature_id": "S1", "canonical": "The Old Tooth"}]}))
    features, _land = world_labels.world_features(str(root))
    assert [f["name"]["name"] for f in features if f["kind"] == "peak"] == ["The Old Tooth"]
    assert continent_labels.STYLES["peak"][0] == "point"


def test_the_naming_studio_lists_summits_with_their_meaning_and_renames_them():
    from world.naming import apply_name_choices, build_name_registry
    named = _named(RANGES)
    registry = build_name_registry(named, 4040)
    peaks = [record for record in registry["records"] if record["type"] == "peaks"]
    assert sorted(record["feature_id"] for record in peaks) == ["S1", "S3"]
    assert all(record["scope"] == "local" for record in peaks)
    assert all(record["gloss"] and record["language"] for record in peaks)
    assert all(record["alternatives"] for record in peaks)
    # Every other record is what it was without summits in the registry.
    plain = build_name_registry({k: v for k, v in named.items() if k != "peaks"}, 4040)
    others = [record for record in registry["records"] if record["type"] != "peaks"]
    assert [(r["id"], r["canonical"], r["alternatives"]) for r in others] == \
        [(r["id"], r["canonical"], r["alternatives"]) for r in plain["records"]]
    # A rename follows the summit's site, which the map letters.
    renamed = apply_name_choices(named, {"entities": {"peaks:S1": {"selected": "The Old Tooth"}}})
    assert renamed["peaks"]["S1"] == "The Old Tooth"
    assert [site["name"] for site in renamed["peak_sites"] if site["id"] == "S1"] == ["The Old Tooth"]
