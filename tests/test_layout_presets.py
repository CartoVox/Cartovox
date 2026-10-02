"""Behavioral contract for curated CartoVox layout presets."""

import json
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "layout-presets.js"


def run_node(expression):
    script = f"""
const presets = require({json.dumps(str(MODULE))});
const result = (() => {{ {expression} }})();
process.stdout.write(JSON.stringify(result));
"""
    result = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


class LayoutPresetContractTests(unittest.TestCase):
    def test_presets_have_deliberate_human_facing_metadata(self):
        presets = run_node("return presets.PRESETS;")
        self.assertEqual(
            [preset["id"] for preset in presets],
            ["beginner", "writer", "cartographer", "simulation", "custom"],
        )
        self.assertEqual(
            [preset["label"] for preset in presets],
            ["Beginner", "Writer", "Cartographer", "Simulation", "Custom"],
        )
        descriptions = [preset["description"] for preset in presets]
        self.assertEqual(len(descriptions), len(set(descriptions)))
        # One short line each: the buttons are the preset, the line only
        # says what it favours (user, 2026-10-02).
        self.assertTrue(all(3 <= len(description.split()) <= 12 for description in descriptions))

    def test_legacy_hidden_preferences_migrate_losslessly(self):
        state = run_node("""
          return presets.normalizeState({
            version: 1,
            hidden: ['world.map-tools', 'future.plugin-panel', 'world.map-tools'],
            futureMetadata: {source: 'plugin'}
          });
        """)
        self.assertEqual(state["version"], 2)
        self.assertEqual(state["preset"], "custom")
        self.assertIsNone(state["baseline"])
        self.assertEqual(
            state["hidden"], ["future.plugin-panel", "world.map-tools"])
        self.assertEqual(state["extra"]["futureMetadata"], {"source": "plugin"})
        self.assertTrue(state["migrated"])

        serialized = run_node("""
          const state = presets.normalizeState({
            version: 1,
            hidden: ['future.plugin-panel', 'world.map-tools'],
            futureMetadata: {source: 'plugin'}
          });
          return presets.serializeState(state);
        """)
        self.assertEqual(serialized["hidden"], state["hidden"])
        self.assertEqual(serialized["futureMetadata"], {"source": "plugin"})
        self.assertNotIn("migrated", serialized)

    def test_manual_changes_keep_the_last_curated_baseline(self):
        states = run_node("""
          const writer = presets.applyPreset({}, 'writer', [
            {key: 'world.map-tools', label: 'Drawing tools'},
            {key: 'write.codex-content', label: 'Compendium'}
          ]);
          const first = presets.markCustom(writer);
          first.hidden.push('write.codex-content');
          const second = presets.markCustom(first);
          return {writer, first, second};
        """)
        self.assertEqual(states["writer"]["preset"], "writer")
        self.assertEqual(states["first"]["preset"], "custom")
        self.assertEqual(states["first"]["baseline"], "writer")
        self.assertEqual(states["second"]["baseline"], "writer")
        self.assertIn("write.codex-content", states["second"]["hidden"])

    def test_preview_is_non_mutating_and_reports_exact_changes(self):
        result = run_node("""
          const hidden = ['future.plugin-panel', 'write.codex-content'];
          const before = JSON.stringify(hidden);
          const preview = presets.preview('writer', [
            {key: 'world.map-tools', label: 'Drawing tools', group: 'world'},
            {key: 'write.codex-content', label: 'Compendium', group: 'write'}
          ], hidden);
          return {before, after: JSON.stringify(hidden), preview};
        """)
        self.assertEqual(result["before"], result["after"])
        self.assertEqual(result["preview"]["hideCount"], 1)
        self.assertEqual(result["preview"]["showCount"], 1)
        self.assertEqual(
            {change["action"] for change in result["preview"]["changes"]},
            {"hide", "show"},
        )
        self.assertIn("future.plugin-panel", result["preview"]["hidden"])

    def test_applying_a_preset_changes_only_currently_known_zones(self):
        state = run_node("""
          return presets.applyPreset({
            version: 2,
            preset: 'custom',
            baseline: null,
            hidden: ['future.plugin-panel', 'world.map-legend']
          }, 'cartographer', [
            {key: 'world.map-legend', label: 'Legend'},
            {key: 'home.welcome', label: 'Welcome'}
          ]);
        """)
        self.assertEqual(state["preset"], "cartographer")
        self.assertEqual(state["baseline"], "cartographer")
        self.assertIn("future.plugin-panel", state["hidden"])
        self.assertNotIn("world.map-legend", state["hidden"])
        self.assertIn("home.welcome", state["hidden"])

    def test_custom_never_invents_visibility_changes(self):
        result = run_node("""
          return presets.preview('custom', [
            {key: 'world.map-tools', label: 'Drawing tools'}
          ], ['world.map-tools', 'future.plugin-panel']);
        """)
        self.assertEqual(result["showCount"], 0)
        self.assertEqual(result["hideCount"], 0)
        self.assertEqual(result["changes"], [])
        self.assertEqual(
            result["hidden"], ["future.plugin-panel", "world.map-tools"])


if __name__ == "__main__":
    unittest.main()
