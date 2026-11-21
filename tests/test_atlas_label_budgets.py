"""Phase 3.1 contracts for restrained, diagnosable atlas typography."""

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np

from world import atlas
from world import labels as atlas_labels
from world.config import CONFIG
from world.labels import (
    LABEL_CLASSES,
    LABEL_PROFILES,
    LabelBudgetLedger,
    label_budget_contract,
    normalise_label_profile,
)
from world.sphere import Grid


def _budget(mode="continent", profile="balanced", **overrides):
    values = {
        "width_px": 3500,
        "height_px": 2000,
        "margin_px": 0,
        "km_per_px": 5.0,
        "village_density": 0.55,
    }
    values.update(overrides)
    return label_budget_contract(mode, profile, **values)


class LabelProfileContractTests(unittest.TestCase):
    def test_every_profile_and_plate_mode_defines_every_label_class(self):
        for profile in LABEL_PROFILES:
            for mode in ("world", "continent", "region"):
                contract = _budget(mode, profile)
                self.assertEqual(set(contract["limits"]), set(LABEL_CLASSES))
                self.assertTrue(all(isinstance(value, int) and value >= 0
                                    for value in contract["limits"].values()))

    def test_balanced_is_the_config_and_invalid_input_default(self):
        self.assertEqual(CONFIG.atlas_label_profile, "balanced")
        self.assertEqual(normalise_label_profile(None), "balanced")
        self.assertEqual(normalise_label_profile("unknown"), "balanced")
        self.assertEqual(normalise_label_profile("sparse"), "quiet")
        self.assertEqual(normalise_label_profile("dense"), "reference")

    def test_balanced_continent_has_no_villages_but_reference_does(self):
        self.assertEqual(_budget("continent", "balanced")["limits"]["village"], 0)
        self.assertGreater(
            _budget("continent", "reference")["limits"]["village"], 0)

    def test_more_usable_paper_increases_geographic_budget(self):
        small = _budget(width_px=1400, height_px=800)
        large = _budget(width_px=5600, height_px=3200)
        self.assertLess(small["usable_map"]["area_px"],
                        large["usable_map"]["area_px"])
        self.assertLess(small["limits"]["range"], large["limits"]["range"])

    def test_closer_authored_scale_adds_detail_not_geographic_names(self):
        close = _budget(km_per_px=2.0)
        broad = _budget(km_per_px=10.0)
        self.assertGreater(close["limits"]["city"], broad["limits"]["city"])
        self.assertEqual(close["limits"]["range"], broad["limits"]["range"])

    def test_advanced_density_only_modulates_villages(self):
        none = _budget("region", "reference", village_density=0.0)
        full = _budget("region", "reference", village_density=1.0)
        self.assertEqual(none["limits"]["village"], 0)
        self.assertGreater(full["limits"]["village"], 0)
        for label_class in set(LABEL_CLASSES) - {"village"}:
            self.assertEqual(none["limits"][label_class],
                             full["limits"][label_class])


class LabelBudgetAuditTests(unittest.TestCase):
    def test_budget_and_placement_drops_remain_distinguishable(self):
        contract = _budget("world", "balanced")
        contract["limits"] = dict(contract["limits"], river=1)
        ledger = LabelBudgetLedger(contract)

        self.assertTrue(ledger.offer("river"))
        ledger.record("river", False)
        self.assertFalse(ledger.offer("river"))

        audit = ledger.audit()
        river = audit["by_class"]["river"]
        self.assertEqual(river, {
            "limit": 1,
            "candidates": 2,
            "offered": 1,
            "placed": 0,
            "dropped": 2,
            "budget_dropped": 1,
            "placement_dropped": 1,
        })
        self.assertEqual(audit["dropped_count"], 2)
        self.assertEqual(audit["budget_dropped"], 1)
        self.assertEqual(audit["placement_dropped"], 1)

    def test_unknown_label_class_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown atlas label class"):
            LabelBudgetLedger(_budget()).offer("hamlet")

    def test_real_plate_records_a_serialisable_per_class_audit(self):
        height, width = 24, 48
        grid = Grid(width, height, 6371.0)
        land = np.zeros((height, width), dtype=bool)
        land[5:19, 8:38] = True
        elevation = np.where(land, 450.0, -2200.0)
        realm = np.full((height, width), -1, dtype=np.int16)
        realm[land] = 0
        hydrology = SimpleNamespace(
            is_river=np.zeros_like(land), drainage_km2=np.zeros_like(elevation),
            lake=np.zeros_like(land), salt_pan=np.zeros_like(land),
            rivers=[], river_reaches=[], deltas=[])
        civilization = SimpleNamespace(
            cradles=[{"row": 10, "col": 18}, {"row": 16, "col": 14}],
            secondary=[{"row": 12, "col": 25}],
            towns=[{"row": 9, "col": 28, "suitability": 0.9},
                   {"row": 15, "col": 31, "suitability": 0.8}],
        )
        settlement = SimpleNamespace(
            realm=realm, roads=[], road_class=[], sea_lanes=[],
            sea_lane_ends=[], forts=[])
        names = {
            "world": "Audit World",
            "continents": {"L1": "Testland"},
            "realms": {"C1": "The Test Realm"},
            "cities": {"C1": "Anchor", "C2": "Anchor", "s1": "Bridge",
                       "t1": "Vale", "t2": "Ford"},
            "ocean_sites": [], "water_sites": [], "lake_sites": [],
            "ranges": {}, "rivers": {}, "powers": {},
        }
        cfg = dataclasses.replace(
            CONFIG, atlas_supersample=1, atlas_memory_guard=False,
            atlas_label_profile="balanced", atlas_margin=False)

        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "continent.png"
            atlas.render_atlas(
                grid, cfg, elevation, land, hydrology,
                np.zeros_like(realm), np.zeros_like(elevation), str(output),
                civ=civilization, settle=settlement, names=names,
                width_px=800, title="Testland", mode="continent", seed=7)
            audit = atlas.PLATE_AUDITS[str(output)]

        json.dumps(audit)
        self.assertTrue({"cities:C1", "cities:C2"} <= set(audit["name_refs"]))
        self.assertEqual(audit["profile"], "balanced")
        self.assertEqual(audit["mode"], "continent")
        self.assertEqual(set(audit["by_class"]), set(LABEL_CLASSES))
        villages = audit["by_class"]["village"]
        self.assertEqual(villages["limit"], 0)
        self.assertEqual(villages["candidates"], 2)
        self.assertEqual(villages["offered"], 0)
        self.assertEqual(villages["budget_dropped"], 2)
        self.assertGreaterEqual(audit["dropped_count"], len(audit["dropped"]))
        self.assertFalse(any("label budget" in reason
                             for _key, reason in audit["dropped"]))
        self.assertEqual(
            audit["placed"],
            sum(row["placed"] for row in audit["by_class"].values()))

    def _river_plate(self, *, through_lake, limit=None):
        """A continent plate with one named river, running through a lake
        when ``through_lake`` (its stretch above the lake its upper course)."""
        height, width = 48, 96
        grid = Grid(width, height, 6371.0)
        land = np.zeros((height, width), dtype=bool)
        land[10:38, 6:90] = True
        elevation = np.where(land, 450.0, -2200.0)
        lake = np.zeros_like(land)
        lake[22:27, 42:51] = True
        row = 24
        lower = np.array([row * width + col for col in range(41, 5, -1)], dtype=np.int64)
        upper = np.array([row * width + col for col in range(88, 51, -1)], dtype=np.int64)
        rivers = [{"path": lower, "drainage_km2": 9.0e5}, {"path": upper, "drainage_km2": 6.0e5}]
        courses = ([{"members": [1, 0], "path": lower, "drainage_km2": 9.0e5}] if through_lake else
                   [{"members": [0], "path": lower, "drainage_km2": 9.0e5},
                    {"members": [1], "path": upper, "drainage_km2": 6.0e5}])
        hydrology = SimpleNamespace(
            is_river=np.zeros_like(land), drainage_km2=np.zeros_like(elevation),
            lake=lake, salt_pan=np.zeros_like(land), rivers=rivers,
            river_courses=courses, river_reaches=[], deltas=[])
        names = {"world": "River World", "continents": {}, "realms": {}, "cities": {},
                 "ocean_sites": [], "water_sites": [], "lake_sites": [], "ranges": {},
                 "rivers": {"R1": "Long Water"}, "powers": {}}
        cfg = dataclasses.replace(CONFIG, atlas_supersample=1, atlas_memory_guard=False,
                                  atlas_label_profile="balanced", atlas_margin=False)
        placed = []
        curve = atlas_labels.LabelPlacer.curve

        def recording(placer, pts, text, *args, **kwargs):
            box = curve(placer, pts, text, *args, **kwargs)
            if box:
                placed.append((kwargs.get("key"), np.mean(np.asarray(pts, float)[:, 0])))
            return box

        import tempfile
        from unittest import mock
        contract = atlas_labels.label_budget_contract

        def budget(*args, **kwargs):
            resolved = contract(*args, **kwargs)
            if limit is not None:
                resolved["limits"] = dict(resolved["limits"], river=limit)
            return resolved

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(atlas_labels.LabelPlacer, "curve", recording), \
                mock.patch.object(atlas_labels, "label_budget_contract", budget):
            output = Path(folder) / "river.png"
            atlas.render_atlas(grid, cfg, elevation, land, hydrology,
                               np.zeros((height, width), dtype=np.int16), np.zeros_like(elevation),
                               str(output), names=names, width_px=1600, title="River World",
                               mode="continent", seed=7)
            audit = atlas.PLATE_AUDITS[str(output)]
        return placed, audit

    def test_a_river_through_a_lake_is_lettered_above_and_below_it(self):
        placed, audit = self._river_plate(through_lake=True)
        self.assertEqual([key for key, _x in placed], ["river Long Water", "river Long Water (2)"])
        below, above = (x for _key, x in placed)
        self.assertLess(below, 41 * 1600 / 96)
        self.assertGreater(above, 52 * 1600 / 96)
        river = audit["by_class"]["river"]
        self.assertEqual((river["candidates"], river["offered"], river["placed"]), (2, 2, 2))
        # Its upper stretch is not a river of its own: alone, it is lettered once.
        placed, _audit = self._river_plate(through_lake=False)
        self.assertEqual([key for key, _x in placed], ["river Long Water"])

    def test_a_second_setting_of_a_river_name_only_uses_the_rivers_share_left(self):
        placed, audit = self._river_plate(through_lake=True, limit=1)
        self.assertEqual([key for key, _x in placed], ["river Long Water"])
        river = audit["by_class"]["river"]
        self.assertEqual((river["candidates"], river["placed"], river["dropped"]), (1, 1, 0))


if __name__ == "__main__":
    unittest.main()
