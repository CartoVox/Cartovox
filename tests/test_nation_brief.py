"""Author canon entered before the generator invents over it.

CartoVox took a *world* brief and nothing about the people, so realms, capitals
and their quarrels were invented wholesale. An author who already knows the
Hale sit on the northern coast and hate the Vantish had no way to say so.

The word that matters is **constraint**. A flavour prompt is a wish the
generator may ignore; a constraint is answered. So every request gets one of
three verdicts, and the third is the reason the module exists: asked for a
seafaring people in the middle of a continent, CartoVox must neither quietly grow
them a coast nor quietly drop the request.
"""

import json
import math
import os
import tempfile
import unittest

import numpy as np

from world import nation_brief as nb
from world.biomes import BIOME_NAMES
from world.sphere import Grid


def make_ground(height=120, width=240):
    """A world with one continent, so 'inland' and 'coastal' both exist.

    Deliberately finer than the smallest usable grid: at three degrees a cell
    is over three hundred kilometres across, so *no* land cell would fall
    inside the two-hundred-kilometre reach a maritime realm needs and the
    coastal case could not be expressed at all.
    """
    grid = Grid(width, height, 6100.0)
    elevation = np.full((height, width), -2000.0)
    elevation[36:92, 50:200] = 300.0
    land = elevation > 0.0
    suitability = np.where(land, 0.6, 0.0)
    biome = np.zeros((height, width), dtype=np.int16)
    biome[land] = BIOME_NAMES.index("Temperate grassland")
    return grid, land, nb.Ground(grid, land, suitability=suitability,
                                 biome_id=biome, biome_names=BIOME_NAMES)


def latlon(row, column, height=120, width=240):
    return (90.0 - (row + 0.5) * 180.0 / height,
            -180.0 + (column + 0.5) * 360.0 / width)


class DocumentTests(unittest.TestCase):
    def test_a_realm_needs_a_name(self):
        brief = nb.normalise({"realms": [{"name": ""}, {"name": "Real"}]})
        self.assertEqual([r["name"] for r in brief["realms"]], ["Real"])
        self.assertEqual(brief["skipped_records"], 1)

    def test_an_unreadable_homeland_loses_the_homeland_not_the_realm(self):
        # A realm is describable without one; dropping the whole entry over a
        # mistyped coordinate throws away the author's work.
        brief = nb.normalise({"realms": [
            {"name": "Good", "homeland": {"lat": "north", "lon": 0}}]})
        self.assertEqual([r["name"] for r in brief["realms"]], ["Good"])
        self.assertIsNone(brief["realms"][0]["homeland"])
        self.assertTrue(brief["realms"][0]["warnings"])

    def test_coordinates_are_clamped_and_wrapped(self):
        brief = nb.normalise({"realms": [
            {"name": "A", "homeland": {"lat": 95, "lon": 540,
                                       "radius_km": 99999}}]})
        homeland = brief["realms"][0]["homeland"]
        self.assertEqual((homeland["lat"], homeland["lon"]), (90.0, -180.0))
        self.assertEqual(homeland["radius_km"], nb.MAX_HOMELAND_KM)

    def test_only_known_identities_are_accepted(self):
        brief = nb.normalise({"realms": [
            {"name": "A", "identity": "Maritime"},
            {"name": "B", "identity": "interstellar"}]})
        self.assertEqual(brief["realms"][0]["identity"], "maritime")
        self.assertIsNone(brief["realms"][1]["identity"])

    def test_language_family_preference_and_lock_are_normalised(self):
        brief = nb.normalise({"realms": [
            {"name": "A", "language_family": "Motu"},
            {"name": "B", "language_family": "shen",
             "language_family_mode": "lock"},
            {"name": "C", "language_family": "unknown"}]})
        self.assertEqual(brief["realms"][0]["language_family"], "motu")
        self.assertEqual(brief["realms"][0]["language_family_mode"], "prefer")
        self.assertEqual(brief["realms"][1]["language_family_mode"], "lock")
        self.assertIsNone(brief["realms"][2]["language_family"])
        self.assertTrue(brief["realms"][2]["warnings"])

    def test_a_name_claimed_twice_is_recorded_as_a_clash(self):
        # One name can only stand for one thing in the registry.
        brief = nb.normalise({"realms": [{"name": "Vant"},
                                         {"name": "Other", "capital": "Vant"}]})
        self.assertTrue(brief["name_clashes"])

    def test_every_identity_declares_what_the_ground_must_offer(self):
        for key, spec in nb.IDENTITIES.items():
            self.assertTrue(spec.get("label"), key)
            self.assertTrue(spec.get("needs"), key)
            measurable = any(k in spec for k in
                             ("max_coast_km", "min_suitability",
                              "min_resource", "max_wonder_km"))
            self.assertTrue(measurable, f"{key} has no measurable requirement")


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.grid, self.land, self.ground = make_ground()

    def _brief(self, **realm):
        return nb.normalise({"realms": [{"name": "Test", **realm}]})

    def test_a_seafaring_people_inland_is_impossible_and_says_why(self):
        # The case the module exists for. The centre of the fixture
        # continent is four thousand kilometres from open water.
        lat, lon = latlon(64, 120)
        report = nb.reconcile(self._brief(
            identity="maritime",
            homeland={"lat": lat, "lon": lon, "radius_km": 200}), self.ground)
        verdicts = {f["request"]: f for f in report["realms"][0]["findings"]}
        finding = verdicts["identity:maritime"]
        self.assertEqual(finding["verdict"], "impossible")
        self.assertIn("open water", finding["detail"])
        self.assertTrue(finding["remedy"])
        self.assertFalse(report["settled"])

    def test_findings_are_said_in_the_readers_language_from_their_messages(self):
        # The English stays the field; the message beside it says it again
        # in German, the identity and its need translated inside it.
        from world.ui_text import say
        lat, lon = latlon(64, 120)
        report = nb.reconcile(self._brief(
            identity="maritime", allies=["Nowhere"],
            homeland={"lat": lat, "lon": lon, "radius_km": 200}), self.ground)
        finding = {f["request"]: f for f in report["realms"][0]["findings"]}["identity:maritime"]
        detail = say(finding["detail"], "de")
        self.assertTrue(detail.startswith("Die Identität „Maritim“ braucht offenes Wasser"), detail)
        self.assertEqual(finding["i18n"]["detail"]["values"]["identity"], {"key": "Maritime", "values": {}})
        ally = report["brief_findings"][0]
        self.assertIn("Nowhere", say(ally["detail"], "fr"))
        self.assertEqual(say(ally["remedy"], "es"), "Añádelo a la lista o corrige la ortografía.")

    def test_a_seafaring_people_on_a_coast_is_satisfied(self):
        lat, lon = latlon(37, 51)
        report = nb.reconcile(self._brief(
            identity="maritime",
            homeland={"lat": lat, "lon": lon, "radius_km": 400}), self.ground)
        verdicts = {f["request"]: f for f in report["realms"][0]["findings"]}
        self.assertEqual(verdicts["identity:maritime"]["verdict"], "satisfied")

    def test_a_homeland_in_open_water_is_impossible(self):
        report = nb.reconcile(self._brief(
            homeland={"lat": -80.0, "lon": 0.0, "radius_km": 300}),
            self.ground)
        finding = report["realms"][0]["findings"][0]
        self.assertEqual(finding["verdict"], "impossible")
        self.assertIn("open water", finding["detail"])

    def test_a_realm_with_no_homeland_is_compromised_not_refused(self):
        report = nb.reconcile(self._brief(), self.ground)
        finding = report["realms"][0]["findings"][0]
        self.assertEqual(finding["verdict"], "compromised")

    def test_an_avoided_biome_that_dominates_is_impossible(self):
        lat, lon = latlon(64, 120)
        report = nb.reconcile(self._brief(
            avoid_biomes=["Temperate grassland"],
            homeland={"lat": lat, "lon": lon, "radius_km": 400}), self.ground)
        verdicts = {f["request"]: f for f in report["realms"][0]["findings"]}
        self.assertEqual(
            verdicts["avoid:Temperate grassland"]["verdict"], "impossible")

    def test_a_preferred_biome_that_is_present_is_satisfied(self):
        lat, lon = latlon(64, 120)
        report = nb.reconcile(self._brief(
            prefer_biomes=["Temperate grassland"],
            homeland={"lat": lat, "lon": lon, "radius_km": 400}), self.ground)
        verdicts = {f["request"]: f for f in report["realms"][0]["findings"]}
        self.assertEqual(
            verdicts["prefer:Temperate grassland"]["verdict"], "satisfied")

    def test_language_lock_gets_an_explicit_verdict(self):
        report = nb.reconcile(self._brief(
            language_family="motu", language_family_mode="lock"), self.ground)
        finding = next(row for row in report["realms"][0]["findings"]
                       if row["request"] == "language_family:motu")
        self.assertEqual(finding["verdict"], "satisfied")
        self.assertIn("locked", finding["detail"])

    def test_a_relationship_naming_nobody_is_impossible(self):
        brief = nb.normalise({"realms": [
            {"name": "A", "allies": ["Ghost"], "rivals": ["Spectre"],
             "neighbours": ["Phantom"]}]})
        report = nb.reconcile(brief, self.ground)
        details = " ".join(f["detail"] for f in report["brief_findings"])
        self.assertIn("as an ally", details)
        self.assertIn("as a rival", details)
        self.assertIn("as a neighbour", details)

    def test_a_relationship_between_two_briefed_realms_is_accepted(self):
        brief = nb.normalise({"realms": [{"name": "A", "rivals": ["B"]},
                                         {"name": "B", "rivals": ["A"]}]})
        report = nb.reconcile(brief, self.ground)
        self.assertFalse([f for f in report["brief_findings"]
                          if f["request"].startswith("rivals:")])

    def test_a_realm_count_that_does_not_match_is_compromised(self):
        brief = nb.normalise({"desired_realm_count": 6,
                              "realms": [{"name": "A"}]})
        report = nb.reconcile(brief, self.ground)
        counts = [f for f in report["brief_findings"]
                  if f["request"] == "desired_realm_count"]
        self.assertEqual(counts[0]["verdict"], "compromised")

    def test_every_verdict_is_one_of_the_three(self):
        brief = nb.normalise({"realms": [
            {"name": "A", "identity": "maritime",
             "homeland": {"lat": 0, "lon": 0, "radius_km": 300}}]})
        report = nb.reconcile(brief, self.ground)
        for realm in report["realms"]:
            for finding in realm["findings"]:
                self.assertIn(finding["verdict"], nb.VERDICTS)

    def test_an_impossible_verdict_always_carries_a_remedy(self):
        # Reporting a conflict without offering the choice back is only half
        # the job.
        lat, lon = latlon(64, 120)
        brief = nb.normalise({"realms": [
            {"name": "A", "identity": "maritime",
             "homeland": {"lat": lat, "lon": lon, "radius_km": 200}},
            {"name": "B", "allies": ["Nobody"]}]})
        report = nb.reconcile(brief, self.ground)
        impossible = [f for realm in report["realms"]
                      for f in realm["findings"] if f["verdict"] == "impossible"]
        impossible += [f for f in report["brief_findings"]
                       if f["verdict"] == "impossible"]
        self.assertTrue(impossible)
        for finding in impossible:
            self.assertTrue(finding["remedy"], finding["request"])


class AnchorTests(unittest.TestCase):
    def setUp(self):
        self.grid, self.land, self.ground = make_ground()

    def test_a_pinned_homeland_produces_an_anchor_on_land(self):
        lat, lon = latlon(64, 120)
        brief = nb.normalise({"realms": [
            {"name": "A", "homeland": {"lat": lat, "lon": lon,
                                       "radius_km": 400}}]})
        found = nb.anchors(brief, self.ground)
        self.assertEqual(len(found), 1)
        self.assertTrue(self.land[found[0]["row"], found[0]["column"]])

    def test_a_realm_with_no_homeland_produces_no_anchor(self):
        brief = nb.normalise({"realms": [{"name": "A"}]})
        self.assertEqual(nb.anchors(brief, self.ground), [])

    def test_a_homeland_entirely_at_sea_produces_no_anchor(self):
        brief = nb.normalise({"realms": [
            {"name": "A", "homeland": {"lat": -80.0, "lon": 0.0,
                                       "radius_km": 300}}]})
        self.assertEqual(nb.anchors(brief, self.ground), [])

    def test_an_anchor_index_matches_its_row_and_column(self):
        lat, lon = latlon(64, 120)
        brief = nb.normalise({"realms": [
            {"name": "A", "homeland": {"lat": lat, "lon": lon,
                                       "radius_km": 400}}]})
        anchor = nb.anchors(brief, self.ground)[0]
        self.assertEqual(anchor["index"],
                         anchor["row"] * self.grid.w + anchor["column"])


class NameLockTests(unittest.TestCase):
    def test_locks_use_the_shape_the_registry_already_understands(self):
        brief = nb.normalise({"realms": [
            {"name": "The Hale", "capital": "Halemouth",
             "cities": ["Stonemarch"]}]})
        locks = nb.name_locks(brief)
        self.assertIn("entities", locks)
        self.assertIn("banned", locks)
        names = {entry["name"] for entry in locks["entities"].values()}
        self.assertEqual(names, {"The Hale", "Halemouth", "Stonemarch"})
        for entry in locks["entities"].values():
            self.assertTrue(entry["locked"])
            self.assertEqual(entry["source"], "nation_brief")

    def test_the_pipeline_writes_locks_through_the_existing_path(self):
        from pathlib import Path
        # One pipeline builds and rebuilds a world (world.override).
        source = (Path(__file__).resolve().parent.parent
                  / "world" / "override.py").read_text(encoding="utf-8")
        self.assertIn("save_name_choices", source)
        self.assertIn("name_locks(nation_brief)", source)
        self.assertLess(source.index("name_locks(nation_brief)"),
                        source.index("forge = NameForge("))

    def test_a_realm_with_no_names_locks_nothing(self):
        brief = nb.normalise({"realms": [{"name": "A"}]})
        locks = nb.name_locks(brief)
        self.assertEqual(len(locks["entities"]), 1)


class ResolvedLockTests(unittest.TestCase):
    def test_locks_are_resolved_onto_the_registry_ids_once_hearths_exist(self):
        brief = nb.normalise({"realms": [
            {"name": "The Hale", "capital": "Halemouth",
             "cities": ["Stonemarch", "Weir"],
             "homeland": {"lat": 0, "lon": 0, "radius_km": 400}},
            {"name": "Unplaced", "capital": "Nowhere"}]})
        hale = brief["realms"][0]["id"]
        cradles = [{"row": 1, "col": 1, "lat": 0, "lon": 0},
                   {"row": 5, "col": 5, "lat": 40, "lon": 40, "nation_realm_id": hale}]
        secondary = [{"row": 5, "col": 6, "lat": 40, "lon": 41},   # s1, Hale's
                     {"row": 1, "col": 2, "lat": 0, "lon": 1},     # s2, the other realm's
                     {"row": 6, "col": 6, "lat": 45, "lon": 41}]   # s3, Hale's
        towns = [{"row": 7, "col": 7, "lat": 50, "lon": 50}]        # t1, Hale's
        realm_grid = np.zeros((10, 10), dtype=np.int32)
        realm_grid[4:, 4:] = 1
        resolved = nb.resolve_name_locks(
            brief, cradles, secondary, towns, realm_grid,
            city_sites={"Weir": (50.0, 50.0)})
        entities = resolved["entities"]
        self.assertEqual(entities["realms:C2"]["selected"], "The Hale")
        self.assertEqual(entities["cities:C2"]["selected"], "Halemouth")
        # Stonemarch had no place in mind: the realm's first settlement.
        self.assertEqual(entities["cities:s1"]["selected"], "Stonemarch")
        # Weir was drawn at the town's spot: the nearest of the realm's own.
        self.assertEqual(entities["cities:t1"]["selected"], "Weir")
        self.assertNotIn("cities:s2", entities, "a stranger's town is never renamed")
        self.assertNotIn("realms:C1", entities, "an unpinned realm locks nothing")
        for entry in entities.values():
            self.assertTrue(entry["locked"])
            self.assertEqual(entry["source"], "nation_brief")
        self.assertEqual(nb.resolve_name_locks(brief, [])["entities"], {})

    def test_the_pipelines_write_resolved_locks_before_applying_choices(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        for name in ("world/override.py",):
            source = (root / name).read_text(encoding="utf-8")
            self.assertLess(source.index("resolve_name_locks"),
                            source.index("apply_name_choices(named"), name)


class PersistenceTests(unittest.TestCase):
    def test_a_brief_survives_saving_and_loading(self):
        with tempfile.TemporaryDirectory() as world:
            saved = nb.save_roster(world, {
                "title": "Draft", "realms": [{"name": "A", "capital": "B"}]})
            loaded = nb.load_roster(world)
            self.assertEqual(loaded["realms"][0]["name"], "A")
            self.assertEqual(loaded["title"], "Draft")
            self.assertEqual(saved["realms"][0]["id"],
                             loaded["realms"][0]["id"])

    def test_a_world_with_no_brief_loads_an_empty_one(self):
        with tempfile.TemporaryDirectory() as world:
            self.assertEqual(nb.load_roster(world)["realms"], [])

    def test_a_report_is_json_safe(self):
        _grid, _land, ground = make_ground()
        brief = nb.normalise({"realms": [{"name": "A", "identity": "maritime",
                                          "homeland": {"lat": 0, "lon": 0}}]})
        json.dumps(nb.reconcile(brief, ground))


class PlacementContractTests(unittest.TestCase):
    def test_an_anchor_fills_a_cradle_slot_rather_than_adding_one(self):
        # Briefing a realm should pin where a hearth goes, not silently make
        # the world more populous.
        from pathlib import Path
        source = (Path(__file__).resolve().parent.parent / "world"
                  / "civilization.py").read_text(encoding="utf-8")
        self.assertIn("cfg.n_cradles - sum(", source)
        self.assertIn('if not anchor_by_index[idx].get("added")', source)

    def test_a_nation_added_to_a_built_world_is_one_more(self):
        # The Nations panel's "Add a nation" on a built world: the rebuild
        # used to give the new nation the weakest generated nation's slot,
        # and that nation, its secondary realms and the name the author had
        # given it were gone.
        _grid, _land, ground = make_ground()
        with tempfile.TemporaryDirectory() as world:
            first = nb.save_roster(world, {"realms": [
                {"name": "Old", "homeland": {"lat": 0, "lon": 0, "pinned": True}}]})
            self.assertNotIn("added", first["realms"][0])
            with open(os.path.join(world, "world_data.npz"), "wb"):
                pass
            saved = nb.save_roster(world, {"realms": first["realms"] + [
                {"name": "New", "homeland": {"lat": 10, "lon": 10, "pinned": True}}]})
            self.assertEqual([row.get("added") for row in saved["realms"]], [None, True])
            # Kept on every later save, and carried by its anchor.
            again = nb.save_roster(world, nb.load_roster(world))
            self.assertEqual([row.get("added") for row in again["realms"]], [None, True])
            anchors = nb.anchors(again, ground)
            self.assertEqual([row.get("added") for row in anchors], [None, True])

    def test_civilisation_ignores_anchors_it_was_not_given(self):
        from world.civilization import Civilization
        import inspect
        source = inspect.getsource(Civilization.__init__)
        self.assertIn("anchors", source)
        self.assertIn("list(anchors or [])", source)


if __name__ == "__main__":
    unittest.main()
