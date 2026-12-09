"""Loading a config written by an older CartoVox, and saying what changed.

CartoVox has always tolerated an old `world_config.json`: missing fields kept
today's defaults and unknown ones were skipped. What it never did was report
it, so an author re-simulating a world built three releases ago got a
different planet with no indication that new settings had been filled in
behind them. `biome_model_version` was the one-field precedent; this is the
general mechanism.
"""

import dataclasses
import json
import re
import os
import tempfile
import unittest

from world.config import (CONFIG, CONFIG_SCHEMA_VERSION, OPTIONAL_SAVED_DEFAULTS, SCHEMA_VERSION_FIELD,
                          describe_config_migration, load_saved_config)


def full_config() -> dict:
    saved = {field.name: getattr(CONFIG, field.name)
             for field in dataclasses.fields(CONFIG)}
    saved[SCHEMA_VERSION_FIELD] = CONFIG_SCHEMA_VERSION
    return saved


class LoadSavedConfigTests(unittest.TestCase):
    def test_a_current_config_reports_nothing_to_do(self):
        cfg, report = load_saved_config(full_config())
        self.assertTrue(report["is_current"])
        self.assertEqual(report["saved_version"], CONFIG_SCHEMA_VERSION)
        self.assertEqual(report["filled_defaults"], {})
        self.assertEqual(report["unknown_fields"], [])
        self.assertEqual(describe_config_migration(report), "")
        for field in dataclasses.fields(CONFIG):
            self.assertEqual(getattr(cfg, field.name),
                             getattr(CONFIG, field.name), field.name)

    def test_a_missing_field_is_filled_from_the_current_default_and_named(self):
        saved = full_config()
        removed = saved.pop("climate_samples_per_year")
        cfg, report = load_saved_config(saved)
        self.assertFalse(report["is_current"])
        self.assertIn("climate_samples_per_year", report["filled_defaults"])
        self.assertEqual(report["filled_defaults"]["climate_samples_per_year"],
                         removed)
        self.assertEqual(cfg.climate_samples_per_year, removed)

    def test_pre_language_intent_config_reports_every_filled_default(self):
        saved = full_config()
        language_fields = (
            "name_family_min", "name_family_max", "name_family_relation",
            "name_allowed_families", "name_forbidden_families",
        )
        for name in language_fields:
            saved.pop(name)
        cfg, report = load_saved_config(saved)
        self.assertEqual(set(language_fields),
                         set(report["filled_defaults"]) & set(language_fields))
        self.assertEqual(cfg.name_family_min, CONFIG.name_family_min)
        self.assertIn("5 new settings", describe_config_migration(report))
        # The sentence is a message, so the World panel can say it in the
        # reader's language (studio_routes/library.py sends its sidecar).
        from world.ui_text import english
        sentence = describe_config_migration(report)
        self.assertEqual(english(sentence.message()), sentence)

    def test_a_migrated_world_does_not_opt_into_domestication_hearths(self):
        saved = full_config()
        saved.pop("use_domestication_hearths")
        cfg, report = load_saved_config(saved)
        self.assertFalse(cfg.use_domestication_hearths)
        self.assertIs(
            report["filled_defaults"]["use_domestication_hearths"], False)

    def test_a_saved_import_keeps_the_water_line_it_was_built_at(self):
        # Ljosgardr (v16, built the day before the field): filled True, its
        # placed canvas was re-read, the transparent margin became the sea
        # floor and the whole import turned to land.
        self.assertTrue(CONFIG.terrain_sea_level_auto)
        saved = full_config()
        saved.pop("terrain_sea_level_auto")
        saved.update(terrain_heightmap_path="source_heightfield.png",
                     terrain_sea_level_fraction=0.5)
        cfg, report = load_saved_config(saved)
        self.assertIs(cfg.terrain_sea_level_auto, False)
        self.assertEqual(cfg.terrain_sea_level_fraction, 0.5)
        self.assertIs(report["filled_defaults"]["terrain_sea_level_auto"], False)
        # A world saved asking for the reading still gets it.
        saved["terrain_sea_level_auto"] = True
        self.assertIs(load_saved_config(saved)[0].terrain_sea_level_auto, True)

    def test_a_field_atlas_no_longer_has_is_reported_not_crashed_on(self):
        saved = full_config()
        saved["an_ancient_removed_knob"] = 7
        cfg, report = load_saved_config(saved)
        self.assertEqual(report["unknown_fields"], ["an_ancient_removed_knob"])
        self.assertFalse(hasattr(cfg, "an_ancient_removed_knob"))

    def test_retired_ocean_solver_controls_cannot_override_the_solver(self):
        saved = full_config()
        saved.update(current_relaxation=1.2, wind_drift_gain=5000.0)
        cfg, report = load_saved_config(saved)
        self.assertEqual(report["unknown_fields"],
                         ["current_relaxation", "wind_drift_gain"])
        self.assertFalse(hasattr(cfg, "current_relaxation"))
        self.assertFalse(hasattr(cfg, "wind_drift_gain"))

    def test_the_schema_version_field_is_not_mistaken_for_a_setting(self):
        _cfg, report = load_saved_config(full_config())
        self.assertNotIn(SCHEMA_VERSION_FIELD, report["unknown_fields"])

    def test_a_value_outside_todays_bounds_is_clamped_and_named(self):
        # axial_tilt_deg is bounded in LIMITS; relief_scale is not, so a
        # clamp test has to pick a field that actually declares a range.
        saved = full_config()
        saved["axial_tilt_deg"] = 400.0
        cfg, report = load_saved_config(saved)
        self.assertIn("axial_tilt_deg", report["clamped"])
        self.assertEqual(report["clamped"]["axial_tilt_deg"]["from"], 400.0)
        self.assertEqual(cfg.axial_tilt_deg,
                         report["clamped"]["axial_tilt_deg"]["to"])
        self.assertLess(cfg.axial_tilt_deg, 400.0)

    def test_an_unusable_value_is_rejected_rather_than_silently_kept(self):
        # NaN is rejected whether or not the field declares bounds.
        for name in ("relief_scale", "axial_tilt_deg"):
            saved = full_config()
            saved[name] = float("nan")
            cfg, report = load_saved_config(saved)
            self.assertIn(name, report["rejected"])
            self.assertEqual(getattr(cfg, name), getattr(CONFIG, name))

    def test_conversion_failures_and_text_clamps_are_in_the_migration_report(self):
        for name, value in (("radius_km", "unknown"), ("seed", float("inf")),
                            ("width", 500.5), ("save_json", "perhaps"),
                            ("terrain_heightmap_path", None)):
            saved = full_config()
            saved[name] = value
            cfg, report = load_saved_config(saved)
            self.assertIn(name, report["rejected"])
            self.assertFalse(report["is_current"])
            self.assertEqual(getattr(cfg, name), getattr(CONFIG, name))
        saved = full_config()
        saved["axial_tilt_deg"] = "400"
        cfg, report = load_saved_config(saved)
        self.assertEqual(report["clamped"]["axial_tilt_deg"]["to"], cfg.axial_tilt_deg)

    def test_a_config_written_before_versions_existed_is_recognised(self):
        saved = full_config()
        saved.pop(SCHEMA_VERSION_FIELD)
        _cfg, report = load_saved_config(saved)
        self.assertIsNone(report["saved_version"])
        self.assertEqual(report["current_version"], CONFIG_SCHEMA_VERSION)

    def test_a_missing_or_unusable_snapshot_returns_the_current_defaults(self):
        for bad in (None, {}, [], "not a config"):
            cfg, report = load_saved_config(bad)
            self.assertEqual(cfg.seed, CONFIG.seed)
            self.assertEqual(len(report["filled_defaults"]),
                             len(dataclasses.fields(CONFIG)) - len(OPTIONAL_SAVED_DEFAULTS))

    def test_saved_values_still_win_over_current_defaults(self):
        # The whole point of a saved config is that it rebuilds *that* planet.
        saved = full_config()
        saved["seed"] = 4242
        saved["relief_scale"] = CONFIG.relief_scale * 0.5
        cfg, _report = load_saved_config(saved)
        self.assertEqual(cfg.seed, 4242)
        self.assertEqual(cfg.relief_scale, CONFIG.relief_scale * 0.5)


class DescribeMigrationTests(unittest.TestCase):
    def test_an_unchanged_config_produces_no_message(self):
        self.assertEqual(describe_config_migration({"is_current": True}), "")
        self.assertEqual(describe_config_migration({}), "")

    def test_the_message_names_every_kind_of_difference(self):
        note = describe_config_migration({
            "is_current": False, "saved_version": 1,
            "filled_defaults": {"a": 1, "b": 2},
            "unknown_fields": ["c"],
            "clamped": {"d": {"from": 9, "to": 1}},
            "rejected": {"e": "not finite"}})
        self.assertIn("config schema v1", note)
        self.assertIn("2 new settings", note)
        self.assertIn("1 setting no longer used", note)
        self.assertIn("1 value outside", note)
        self.assertIn("1 unusable value", note)

    def test_singular_and_plural_both_read_correctly(self):
        one = describe_config_migration({"is_current": False,
                                         "filled_defaults": {"a": 1}})
        self.assertIn("1 new setting filled", one)
        self.assertNotIn("1 new settings", one)

    def test_an_unversioned_config_says_so_plainly(self):
        note = describe_config_migration({"is_current": False,
                                          "saved_version": None,
                                          "filled_defaults": {"a": 1}})
        self.assertIn("before configs recorded a version", note)


class GeneratedWorldTests(unittest.TestCase):
    """Worlds written from now on record the version they were built with."""

    def test_the_shared_writer_stamps_the_schema_and_keeps_local_paths(self):
        from world.config import write_world_config
        with tempfile.TemporaryDirectory() as world:
            record = write_world_config(
                world, CONFIG, terrain_heightmap_path="terrain_source.png")
            with open(os.path.join(world, "world_config.json"),
                      encoding="utf-8") as handle:
                saved = json.load(handle)
            self.assertEqual(saved, json.loads(json.dumps(record)))
            self.assertEqual(saved[SCHEMA_VERSION_FIELD], CONFIG_SCHEMA_VERSION)
            self.assertEqual(saved["terrain_heightmap_path"], "terrain_source.png")
            _cfg, report = load_saved_config(saved)
            self.assertTrue(report["is_current"], report)

    def test_every_path_that_finishes_a_world_writes_through_the_stamping_writer(self):
        # Re-simulation and the finer-tier rebuild used to write the fields
        # alone, so any sculpted or upgraded world reported no schema version.
        # A new writer that bypasses the shared one is how that comes back.
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        writers = {path.relative_to(root).as_posix()
                   for path in [root / "generate.py", *sorted((root / "world").glob("*.py"))]
                   if "write_world_config(" in path.read_text(encoding="utf-8")}
        self.assertTrue({"world/override.py",
                         "world/resolution_upgrade.py"} <= writers, writers)
        # Installing a saved terrain snapshot stages an edited copy of the
        # saved file, stamp and all, for the rebuild that follows; that
        # rebuild finishes the world through write_world_config. (It wrote
        # the same copy in place before 40344334; the comma in os.path.join
        # hid it from this pattern.)
        staged = {("terrain_snapshot.py", "str(stage / 'world_config.json')")}
        for path in [root / "generate.py", *sorted((root / "world").glob("*.py"))]:
            source = path.read_text(encoding="utf-8")
            for call in re.finditer(r"atomic_write_json\(([^,]*)", source):
                if (path.name, call.group(1)) in staged:
                    continue
                self.assertNotIn("world_config.json", call.group(1), path.name)

    def test_a_world_saved_today_reloads_with_nothing_to_migrate(self):
        with tempfile.TemporaryDirectory() as world:
            path = os.path.join(world, "world_config.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(full_config(), handle)
            with open(path, encoding="utf-8") as handle:
                _cfg, report = load_saved_config(json.load(handle))
            self.assertTrue(report["is_current"], report)

    def test_the_resimulate_path_reports_the_migration(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parent.parent / "world"
                  / "override.py").read_text(encoding="utf-8")
        self.assertIn("describe_config_migration", source)
        self.assertIn("load_saved_config", source)


if __name__ == "__main__":
    unittest.main()
