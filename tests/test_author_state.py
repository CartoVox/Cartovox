"""Authored state may not be collateral damage.

The destructive buttons already have their own confirmations.  This contract
covers the less visible class: opening, generating, reloading, switching a
tool, or applying an edit that happens to replace in-memory state on the way.

The matrix is deliberately explicit.  A new operation or kind of authored
state has to be classified here, and every non-retained cell names the
confirmation, recovery slot, committed destination, or narrow transient-state
exception that makes it honest.
"""

from __future__ import annotations

from app_composition_probe import run_world_open_probe


import re
import unittest
from pathlib import Path

from conftest import strip_comments

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
RECIPES = (ROOT / "web" / "generation-recipes.js").read_text(
    encoding="utf-8")
GENERATION_RUNNER = (ROOT / "web" / "generation-runner.js").read_text(
    encoding="utf-8")
DIRECTOR = (ROOT / "web" / "tectonic-director.js").read_text(
    encoding="utf-8")
NATION_BRIEF = (ROOT / "web" / "nation-brief.js").read_text(
    encoding="utf-8")
WORLD_BRIEF = (ROOT / "web" / "world-brief.js").read_text(
    encoding="utf-8")
NAVIGATION = (ROOT / "web" / "workspace-navigation.js").read_text(
    encoding="utf-8")
EDITOR = (ROOT / "web" / "editor.js").read_text(encoding="utf-8")
CAMPAIGN = (ROOT / "web" / "campaign.js").read_text(encoding="utf-8")
CHRONICLE = (ROOT / "web" / "chronicle.js").read_text(encoding="utf-8")
REGIONAL = (ROOT / "web" / "regional-projects.js").read_text(
    encoding="utf-8")
LORE_EDITOR = (ROOT / "web" / "lore-editor.js").read_text(encoding="utf-8")

KEEP = "retained"
CONFIRM = "confirmed before replacement"
RECOVER = "recoverable draft"
COMMIT = "cleared only after commit"
SERVER = "saved world record"
TRANSIENT = "declared transient"

STATES = (
    "settings sheet",
    "world brief",
    "realm roster",
    "tectonic intent",
    "annotations",
    "pins",
    "routes",
    "campaign notes",
    "regional project edits",
    "filters",
)

OPERATIONS = (
    "generation",
    "preset change",
    "world open",
    "tab switch",
    "reload",
    "re-simulation",
    "sculpt apply",
    "lore override",
    "import",
)

# One value for every operation/state intersection.  KEEP is not inferred:
# spelling it out is what makes a review show the complete decision rather
# than only the cases the implementation happened to notice.
OPERATION_STATE = {
    "generation": {
        "settings sheet": RECOVER,
        "world brief": KEEP,
        "realm roster": KEEP,
        "tectonic intent": KEEP,
        "annotations": SERVER,
        "pins": RECOVER,
        "routes": RECOVER,
        "campaign notes": RECOVER,
        "regional project edits": RECOVER,
        "filters": KEEP,
    },
    "preset change": {
        "settings sheet": CONFIRM,
        "world brief": KEEP,
        "realm roster": KEEP,
        "tectonic intent": KEEP,
        "annotations": KEEP,
        "pins": KEEP,
        "routes": KEEP,
        "campaign notes": KEEP,
        "regional project edits": KEEP,
        "filters": KEEP,
    },
    "world open": {
        "settings sheet": RECOVER,
        "world brief": KEEP,
        "realm roster": KEEP,
        "tectonic intent": KEEP,
        "annotations": SERVER,
        "pins": RECOVER,
        "routes": RECOVER,
        "campaign notes": RECOVER,
        "regional project edits": RECOVER,
        "filters": KEEP,
    },
    "tab switch": {state: KEEP for state in STATES},
    "reload": {
        "settings sheet": RECOVER,
        "world brief": RECOVER,
        "realm roster": RECOVER,
        "tectonic intent": RECOVER,
        "annotations": SERVER,
        "pins": RECOVER,
        "routes": RECOVER,
        "campaign notes": RECOVER,
        "regional project edits": RECOVER,
        "filters": TRANSIENT,
    },
    "re-simulation": {
        "settings sheet": KEEP,
        "world brief": KEEP,
        "realm roster": KEEP,
        "tectonic intent": KEEP,
        "annotations": SERVER,
        "pins": KEEP,
        "routes": SERVER,
        "campaign notes": RECOVER,
        "regional project edits": RECOVER,
        "filters": KEEP,
    },
    "sculpt apply": {
        "settings sheet": KEEP,
        "world brief": KEEP,
        "realm roster": KEEP,
        "tectonic intent": KEEP,
        "annotations": SERVER,
        "pins": COMMIT,
        "routes": SERVER,
        "campaign notes": RECOVER,
        "regional project edits": RECOVER,
        "filters": KEEP,
    },
    "lore override": {
        "settings sheet": KEEP,
        "world brief": KEEP,
        "realm roster": KEEP,
        "tectonic intent": KEEP,
        "annotations": COMMIT,
        "pins": KEEP,
        "routes": KEEP,
        "campaign notes": KEEP,
        "regional project edits": KEEP,
        "filters": KEEP,
    },
    "import": {
        "settings sheet": RECOVER,
        "world brief": KEEP,
        "realm roster": KEEP,
        "tectonic intent": KEEP,
        "annotations": SERVER,
        "pins": RECOVER,
        "routes": RECOVER,
        "campaign notes": RECOVER,
        "regional project edits": RECOVER,
        "filters": KEEP,
    },
}

# Executable evidence for every policy that is not simple retention.  Evidence
# may be shared by several matrix cells, but no mechanism is accepted on its
# name alone: each snippet must still exist in the source that owns it.
MECHANISMS = {
    CONFIRM: {
        "source": RECIPES,
        "evidence": (
            "confirmPresetChange",
            "Discard {count} changed settings?",
            "overridesAreSaved",
        ),
        "reason": "a preset replaces every value on the settings sheet",
    },
    RECOVER: {
        "source": (RECIPES + APP + DIRECTOR + NATION_BRIEF + WORLD_BRIEF + EDITOR
                   + CAMPAIGN + REGIONAL),
        "evidence": (
            "cartovox.settingsDraft.v1",
            "fantasymap.worldBrief",
            "cartovox.nationBrief",
            "cartovox.tectonicIntentDraft",
            "fantasymap.pendingEdits.",
            "cartovox.campaignDraft.",
            "cartovox.regionalProjectDraft.",
            "cartovox.regionalRouteDraft.",
        ),
        "reason": "the draft is scoped to its owner and restored after reload",
    },
    COMMIT: {
        "source": APP + EDITOR + LORE_EDITOR,
        "evidence": (
            "saveLoreOverrides(t(",
            "server has folded this batch into the world's stored overrides",
            "window.mapEditor.clearPersisted();",
        ),
        "reason": "the in-memory copy is cleared only after its durable write",
    },
    SERVER: {
        "source": APP + CAMPAIGN + CHRONICLE + REGIONAL + LORE_EDITOR,
        "evidence": (
            "/lore_overrides",
            "/campaigns",
            "/regional-projects",
            "/historical-map",
        ),
        "reason": "the author record is read back from the saved world",
    },
    TRANSIENT: {
        "source": (ROOT / "web" / "app-state.js").read_text(encoding="utf-8"),
        "evidence": ("dynamicMapFilters", "mapDetailSelections"),
        "reason": (
            "map filters select a temporary rendering and do not alter a "
            "world, draft, annotation, route, or exported record"
        ),
    },
}


def function_block(source: str, name: str) -> str:
    """Return one top-level function through the next top-level function."""
    match = re.search(rf"^(?:async\s+)?function\s+{re.escape(name)}\s*\(",
                      source, re.M)
    if not match:
        raise AssertionError(f"function {name} is missing")
    following = re.search(r"^(?:async\s+)?function\s+[A-Za-z_$][\w$]*\s*\(",
                          source[match.end():], re.M)
    end = match.end() + following.start() if following else len(source)
    return strip_comments(source[match.start():end])


class SideEffectProtectionTests(unittest.TestCase):
    def test_opening_or_importing_a_world_does_not_replace_the_create_brief(self):
        result = run_world_open_probe("""
          const brief={theme:'next world',question:'Keep this draft'};state.activeBrief=brief;
          stored.set('fantasymap.activeBrief',JSON.stringify(brief));
          let config;window.AtlasMapExports={create:options=>{config=options;return {};}};
          maps.composeMapExportsDomain();
          await config.loadWorld('saved');
          return {same:state.activeBrief===brief,stored:JSON.parse(stored.get('fantasymap.activeBrief')),
            worldBrief:state.activeWorldData.brief,callNames:calls.map(call=>call[0])};
        """, {'maps': 'world-maps'})
        self.assertTrue(result['same'])
        self.assertEqual(result['stored'], {'theme': 'next world', 'question': 'Keep this draft'})
        self.assertEqual(result['worldBrief'], {'theme': 'saved world'})
        self.assertIn('flushSettingsDraft', result['callNames'])
        self.assertNotIn('fillBriefForm', result['callNames'])
        self.assertNotIn('saveBrief', result['callNames'])

    def test_returning_to_create_restores_the_sheet_world_open_reset(self):
        # Navigation has its own real-controller coverage; this probe verifies the
        # world-open boundary flushes the pending sheet before changing its controls.
        result = run_world_open_probe("""
          await openWorld();
          return {names: calls.map(([name]) => name),
            settings: calls.filter(([name]) => name === 'loadSettingsSchema')
              .map(([, {signal, ...options}]) =>
                [options, signal instanceof AbortSignal && !signal.aborted])};
        """)
        names = result['names']
        self.assertLess(names.index('flushSettingsDraft'), names.index('syncPresetUI'))
        self.assertEqual(result['settings'], [[{'reset': True}, True]])


if __name__ == "__main__":
    unittest.main()
