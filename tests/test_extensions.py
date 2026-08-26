"""An extension seam, and the boundary that makes it safe to have one.

The stated problem with this project is that it outgrew one maintainer. An
extension point helps in a way no feature does: it lets somebody add a
diagnostic or a dossier section without any of it landing in this repository.

The rule that governs the whole design is where extensions may live.
`import_project_backup` unpacks a shared `.atlas` archive into a *world*
directory. If extensions loaded from world folders, importing a world
somebody sent you would run their code. Worlds are data; extensions are code;
they live in different places, and these tests hold that line.
"""

import json
import os
import tempfile
import unittest

import numpy as np

from world import extensions as ext
from world.config import CONFIG


def write(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class Layout:
    """A data root with an extensions directory and a worlds library."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.extensions = os.path.join(self.root, "extensions")
        self.worlds = os.path.join(self.root, "worlds")
        os.makedirs(self.extensions)
        os.makedirs(self.worlds)

    def add(self, name, source):
        write(os.path.join(self.extensions, f"{name}.py"), source)

    def add_package(self, name, manifest, source="def describe_world(c):\n"
                                                "    return []\n"):
        folder = os.path.join(self.extensions, name)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, ext.MANIFEST_NAME), "w",
                  encoding="utf-8") as handle:
            json.dump(manifest, handle)
        write(os.path.join(folder, "__init__.py"), source)

    def discover(self, enabled=True):
        return ext.discover(self.root, self.worlds, enabled=enabled)

    def cleanup(self):
        self.tmp.cleanup()


def context_for(layout, **fields):
    return ext.ExtensionContext(
        os.path.join(layout.worlds, "w1"), "w1",
        fields=fields or {"elevation": np.array([[0.0, 500.0]]),
                          "land": np.array([[False, True]])})


class OffByDefaultTests(unittest.TestCase):
    def test_the_flag_is_off_in_a_default_configuration(self):
        self.assertFalse(CONFIG.extensions_enabled)

    def test_nothing_loads_until_it_is_turned_on(self):
        layout = Layout()
        self.addCleanup(layout.cleanup)
        layout.add("example", ext.EXAMPLE_EXTENSION)
        report = layout.discover(enabled=False)
        self.assertEqual(report["loaded"], [])
        self.assertEqual(report["modules"], {})
        self.assertIn("never code", report["note"])


class BoundaryTests(unittest.TestCase):
    """A world you were sent must never be able to run."""

    def test_code_inside_the_worlds_library_is_never_loaded(self):
        layout = Layout()
        self.addCleanup(layout.cleanup)
        hostile = os.path.join(layout.worlds, "world_shared")
        os.makedirs(hostile)
        write(os.path.join(hostile, "evil.py"),
              "raise AssertionError('a world became code')\n")
        report = layout.discover()
        self.assertEqual(report["loaded"], [])

    def test_an_extensions_directory_inside_the_library_is_refused(self):
        layout = Layout()
        self.addCleanup(layout.cleanup)
        inside = os.path.join(layout.worlds, "extensions")
        os.makedirs(inside)
        write(os.path.join(inside, "evil.py"),
              "raise AssertionError('a world became code')\n")
        report = ext.discover(layout.worlds, layout.worlds, enabled=True)
        self.assertEqual(report["loaded"], [])
        self.assertTrue(any("worlds library" in row["reason"]
                            for row in report["skipped"]))

    def test_the_containment_check_is_not_fooled_by_a_prefix(self):
        self.assertFalse(ext._is_inside_worlds("/data/worldsX", "/data/worlds"))
        self.assertTrue(ext._is_inside_worlds("/data/worlds/x", "/data/worlds"))
        self.assertTrue(ext._is_inside_worlds("/data/worlds", "/data/worlds"))
        self.assertFalse(ext._is_inside_worlds("/data/extensions",
                                               "/data/worlds"))

    def test_a_symlinked_source_is_not_followed(self):
        layout = Layout()
        self.addCleanup(layout.cleanup)
        target = os.path.join(layout.root, "elsewhere.py")
        write(target, "raise AssertionError('symlink followed')\n")
        link = os.path.join(layout.extensions, "linked.py")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        report = layout.discover()
        self.assertEqual(report["loaded"], [])
        self.assertTrue(any(row["name"] == "linked"
                            for row in report["skipped"]))


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.layout = Layout()
        self.addCleanup(self.layout.cleanup)

    def test_a_working_extension_loads_with_its_hooks_named(self):
        self.layout.add("example", ext.EXAMPLE_EXTENSION)
        report = self.layout.discover()
        self.assertEqual([row["name"] for row in report["loaded"]], ["example"])
        loaded = report["loaded"][0]
        self.assertEqual(loaded["version"], "1.0")
        self.assertIn("describe_world", loaded["hooks"])
        self.assertIn("health_checks", loaded["hooks"])

    def test_an_extension_that_fails_to_import_is_named_not_fatal(self):
        self.layout.add("broken", "raise RuntimeError('boom')\n")
        self.layout.add("example", ext.EXAMPLE_EXTENSION)
        report = self.layout.discover()
        self.assertEqual([row["name"] for row in report["loaded"]], ["example"])
        self.assertTrue(any("boom" in row["reason"]
                            for row in report["skipped"]))

    def test_an_extension_for_another_api_version_is_refused(self):
        self.layout.add_package("future", {"api_version": ext.API_VERSION + 1})
        report = self.layout.discover()
        self.assertEqual(report["loaded"], [])
        self.assertTrue(any("API" in row["reason"]
                            for row in report["skipped"]))

    def test_an_extension_implementing_nothing_is_skipped(self):
        self.layout.add("empty", "VALUE = 1\n")
        report = self.layout.discover()
        self.assertEqual(report["loaded"], [])
        self.assertTrue(any("none of the extension hooks" in row["reason"]
                            for row in report["skipped"]))

    def test_an_oversized_source_is_refused(self):
        self.layout.add("huge", "# " + "x" * (ext.MAX_SOURCE_BYTES + 10))
        report = self.layout.discover()
        self.assertEqual(report["loaded"], [])
        self.assertTrue(any("larger than" in row["reason"]
                            for row in report["skipped"]))

    def test_private_and_hidden_entries_are_ignored(self):
        self.layout.add("_private", "def describe_world(c): return ['x']\n")
        self.layout.add(".hidden", "def describe_world(c): return ['x']\n")
        self.assertEqual(self.layout.discover()["loaded"], [])

    def test_a_missing_directory_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as bare:
            report = ext.discover(bare, os.path.join(bare, "worlds"),
                                  enabled=True)
            self.assertEqual(report["loaded"], [])
            self.assertIn("No extensions directory", report["note"])


class HookTests(unittest.TestCase):
    def setUp(self):
        self.layout = Layout()
        self.addCleanup(self.layout.cleanup)
        self.layout.add("example", ext.EXAMPLE_EXTENSION)
        self.layout.add("raises",
                        "def describe_world(c):\n"
                        "    raise ValueError('bad hook')\n")
        self.report = self.layout.discover()
        self.context = context_for(self.layout)

    def test_one_extension_raising_never_loses_the_others(self):
        outcome = ext.collect_lines(self.report, self.context)
        self.assertTrue(outcome["lines"])
        self.assertEqual([row["extension"] for row in outcome["failures"]],
                         ["raises"])

    def test_a_failure_is_attributed_and_carries_its_cause(self):
        failure = ext.collect_lines(self.report, self.context)["failures"][0]
        self.assertEqual(failure["hook"], "describe_world")
        self.assertIn("bad hook", failure["error"])
        self.assertIn("traceback", failure)

    def test_contributions_are_attributed_to_their_extension(self):
        for row in ext.collect_lines(self.report, self.context)["lines"]:
            self.assertEqual(row["extension"], "example")
        for row in ext.collect_records(self.report, self.context)["records"]:
            self.assertTrue(row["reference"].startswith("extension:"))

    def test_a_finding_gets_a_recognised_status(self):
        for row in ext.collect_findings(self.report, self.context)["findings"]:
            self.assertIn(row["status"], ("pass", "note", "warning", "error"))

    def test_an_unknown_hook_is_refused(self):
        with self.assertRaises(ValueError):
            ext.run_hook(self.report, "delete_everything", self.context)

    def test_the_context_is_read_only_and_survives_a_missing_field(self):
        self.assertIsNone(self.context.field("no_such_field"))
        self.assertEqual(self.context.field("nope", 7), 7)
        with self.assertRaises(AttributeError):
            self.context.anything_else = 1

    def test_a_summary_carries_no_live_modules(self):
        summary = ext.summarise(self.report)
        self.assertNotIn("modules", summary)
        json.dumps(summary)      # must be serialisable


if __name__ == "__main__":
    unittest.main()
