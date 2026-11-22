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


class AuthorStateMatrixTests(unittest.TestCase):
    def test_the_plan_operations_are_all_enumerated(self):
        self.assertEqual(tuple(OPERATION_STATE), OPERATIONS)

    def test_every_operation_answers_for_every_authored_state(self):
        expected = set(STATES)
        for operation, row in OPERATION_STATE.items():
            self.assertEqual(set(row), expected, operation)

    def test_no_cell_allows_a_silent_discard(self):
        allowed = {KEEP, CONFIRM, RECOVER, COMMIT, SERVER, TRANSIENT}
        for operation, row in OPERATION_STATE.items():
            for state, policy in row.items():
                self.assertIn(policy, allowed, f"{operation}: {state}")
                self.assertNotIn("discard", policy, f"{operation}: {state}")

    def test_every_nontrivial_policy_has_live_evidence_and_a_reason(self):
        used = {policy for row in OPERATION_STATE.values()
                for policy in row.values() if policy != KEEP}
        self.assertEqual(used, set(MECHANISMS))
        for policy, mechanism in MECHANISMS.items():
            self.assertTrue(mechanism["reason"], policy)
            for evidence in mechanism["evidence"]:
                self.assertIn(evidence, mechanism["source"],
                              f"{policy}: {evidence}")

    def test_filters_are_the_only_transient_author_input(self):
        transient = {(operation, state) for operation, row in
                     OPERATION_STATE.items() for state, policy in row.items()
                     if policy == TRANSIENT}
        self.assertEqual(transient, {("reload", "filters")})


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

    def test_generation_reserves_the_settings_before_the_request(self):
        generate = strip_comments(GENERATION_RUNNER[
            GENERATION_RUNNER.index("async function start"):
            GENERATION_RUNNER.index("function poll")])
        self.assertIn("rememberGenerationRecipe?.(preset, worldName)", generate)
        self.assertLess(generate.index("rememberGenerationRecipe?.(preset, worldName)"),
                        generate.index("request('/api/generate'"))

    def test_regional_route_drafts_are_scoped_restored_and_only_cancelled_out_loud(self):
        for function in ("regionalProjectCommand", "loadRegionalProjects"):
            self.assertIn("restoreRegionalRouteDraft();",
                          function_block(REGIONAL, function))
        tool = function_block(REGIONAL, "setRegionalProjectTool")
        self.assertNotIn("regionalRouteDraft = []", tool)
        setup = function_block(REGIONAL, "setupRegionalProjects")
        self.assertIn("saveRegionalRouteDraft();", setup)
        self.assertIn("Discarded the unsaved {count}-point", setup)
        self.assertIn("clearRegionalRouteDraft();", setup)

    def test_campaign_and_regional_forms_write_on_input_and_clear_after_save(self):
        campaign_setup = function_block(CAMPAIGN, "setupCampaignStudio")
        self.assertIn("listen(el.editor, 'input', saveCampaignDraft)",
                      campaign_setup)
        self.assertIn("listen(el.editor, 'change', saveCampaignDraft)",
                      campaign_setup)
        campaign_save = function_block(CAMPAIGN, "saveCampaignProfile")
        self.assertLess(campaign_save.index("await campaignCommand"),
                        campaign_save.index("clearCampaignDraft(campaign)"))

        regional_setup = function_block(REGIONAL, "setupRegionalProjects")
        self.assertIn("listen(el.editor, 'input', saveRegionalProjectDraft)",
                      regional_setup)
        self.assertIn("listen(el.editor, 'change', saveRegionalProjectDraft)",
                      regional_setup)
        regional_save = function_block(REGIONAL, "saveRegionalProject")
        self.assertLess(regional_save.index("await regionalProjectCommand"),
                        regional_save.index("clearRegionalProjectDraft(project)"))

    def test_recovery_stays_quiet_when_a_draft_matches_the_saved_record(self):
        campaign = function_block(CAMPAIGN, "saveCampaignDraft")
        self.assertIn("campaignDraftMatches(activeCampaign(), draft)", campaign)
        self.assertLess(campaign.index("campaignDraftMatches"),
                        campaign.index("localStorage.setItem"))
        regional = function_block(REGIONAL, "saveRegionalProjectDraft")
        self.assertIn(
            "regionalProjectDraftMatches(activeRegionalProject(), draft)",
            regional)
        self.assertLess(regional.index("regionalProjectDraftMatches"),
                        regional.index("localStorage.setItem"))

    def test_sculpt_edits_clear_only_in_the_success_callback(self):
        start = EDITOR.index("async applyAndResimulate()")
        apply = strip_comments(EDITOR[start:EDITOR.index(
            "// Instantiate on load", start)])
        # Anchored on the confirmation gate itself rather than on the words
        # inside it: this test is about the order of operations, and a copy
        # edit to the dialog's prose should not be able to fail it.
        confirm_at = apply.index("app.requestConfirmation?.({")
        # Anchored on the URL: 62c29942 routed the call through the editor's
        # own this.request(), and the order is what this test is about.
        request_at = apply.index("`/api/worlds/${worldId}/resimulate`")
        success_at = apply.index("onComplete:")
        clear_at = apply.index("window.mapEditor.clearPersisted();")
        self.assertLess(confirm_at, request_at)
        self.assertLess(request_at, success_at)
        self.assertLess(success_at, clear_at)

    def test_lore_mutations_call_the_durable_writer(self):
        setup = function_block(LORE_EDITOR, "setupLoreEditor")
        # Each apply button mutates the override object and invokes the same
        # PATCH writer, naming the edit its Undo will show; the JSON editor
        # is the eighth save path.
        self.assertGreaterEqual(setup.count("saveLoreOverrides("), 7)
        self.assertIn("await saveNote(slug, text)", setup)
        save = function_block(LORE_EDITOR, "saveLoreOverrides")
        self.assertIn("await persist(control, result => {", save)
        persist = function_block(LORE_EDITOR, "persist")
        # The whole working copy, naming the revision it was read at; the
        # PATCH is the shared lore save (shared-helpers.js).
        self.assertIn("const mine = clone(state.loreOverrides || emptyOverrides());", persist)
        self.assertIn("Helpers.saveLoreOverrides({ fetch: request }, worldId, held?.revision, mine,",
                      persist)

    def test_reload_slots_are_per_owner_not_one_overwriting_bucket(self):
        for prefix in (
                "cartovox.campaignDraft.",
                "cartovox.regionalProjectDraft.",
                "cartovox.regionalRouteDraft.",
                "fantasymap.pendingEdits."):
            self.assertIn(prefix, APP + EDITOR + CAMPAIGN + REGIONAL)
        self.assertIn("${state.activeWorldId}.${campaign.id}", CAMPAIGN)
        self.assertIn("${state.activeWorldId}.${project.id}", REGIONAL)


if __name__ == "__main__":
    unittest.main()
