"""Who owns which piece of remembered state.

CartoVox remembers things in three quite different senses, and the App settings
work is the first feature that has to tell them apart:

* **app / workspace preference** — how this installation looks and behaves.
  These are the things a settings page may show, change, and reset.
* **world or work state** — an active selection, an unsaved draft, a brief in
  progress. A settings reset that cleared these would destroy authored work
  while claiming to restore defaults.
* **session state** — deliberately not persisted across a restart.

The table below is the answer, and this module exists so the answer cannot
quietly go stale: the scanner reads every `localStorage`/`sessionStorage` call
in `web/*.js`, resolves the constants they go through, and fails if the keys it
finds are not exactly the keys described here. Adding a key to the client and
not classifying it is therefore a failing test rather than a settings page that
silently forgets a third of what the author changed.

Written during Phase 0 of the App settings plan, before any setting exists.
"""

import json
import re
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path

from scripts.runtime_markup import workspace_markup

from conftest import code_between, strip_comments

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


# Shared with the other source-asserting suites; see tests/conftest.py for why.
_code = strip_comments
_between = code_between


def _run_settings(script):
    """Exercise web/app-settings.js under Node and read back JSON."""
    module = (WEB / "app-settings.js").as_posix()
    source = textwrap.dedent(f"""
        const settings = require({json.dumps(module)});
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)

#: category -> what the App settings reset is allowed to do with it.
CLEAR = "clear on reset"
RETAIN = "retain on reset"

#: Why a key Create remembers for the next world is cleared by a reset.
CREATE_REMEMBERED = (
    "Create's remembered input for the next world. The owner chose "
    "(2026-10-24) that a reset clears it: an earlier session's text must not "
    "ride into later worlds unseen, and Start a new brief clears the same list")

#: Every fixed key the web client persists, with its owner and disposition.
#: `reason` is filled in only where retaining is the surprising answer.
STATE_OWNERSHIP = {
    # --- appearance / workspace preferences: the settings page owns these ---
    "cartovox.appPreferences.v1": ("app-settings.js", CLEAR, ""),
    "cartovox.customThemes.v1": ("app-settings.js", CLEAR, ""),
    "cartovox.layoutPreferences.v1": ("dashboard-shell.js", CLEAR, ""),
    "cartovox.collapsedPanels.v1": ("dashboard-shell.js", CLEAR, ""),
    "cartovox.campaignDesk.v1": ("campaign.js", CLEAR, ""),
    "cartovox.workspaceTabs.v1": ("dashboard-shell.js", CLEAR, ""),
    "cartovox.worldPanelCollapsed": (
        "workspace-navigation.js", CLEAR, ""),
    "cartovox.mapClassesCollapsed": ("map-catalog.js", CLEAR, ""),
    "cartovox.mapDiscovery.v1": ("map-discovery.js", CLEAR, ""),
    "cartovox.mapTaskChoice.v1": ("map-tasks.js", CLEAR, ""),
    "cartovox.vectorMapChoices.v1": ("map-exports.js", CLEAR, ""),
    "cartovox.largeMapChoices.v1": ("large-map-export.js", CLEAR, ""),
    "cartovox.cityExportChoices.v1": ("city-export.js", CLEAR, ""),
    "cartovox.cityLight.v1": ("city-view.js", CLEAR, ""),
    "cartovox.polyhedralMapChoices.v1": ("map-exports.js", CLEAR, ""),
    "cartovox.hexcrawlChoices.v1": ("map-exports.js", CLEAR, ""),
    "cartovox.advancedGroup.v1": ("advanced-settings.js", CLEAR, ""),
    "cartovox.generationOptions": (
        "create-generation-controls.js", CLEAR, ""),
    "cartovox.creationChecklist": ("creation-checklist.js", CLEAR, ""),
    "cartovox.createRoute": ("create-routing.js", CLEAR, ""),
    "cartovox.regionChoices.v1": ("region-create.js", CLEAR, ""),
    "cartovox.capabilityTourDismissed.v1": ("app-help.js", CLEAR, ""),
    "cartovox.untriedTools.v1": (
        "untried-tools.js", CLEAR,
        "which capability-tour tools this author has used, every control name "
        "they have used (which is what folds an explanation under the "
        "Explanations preference's `auto`), and whether the World workspace's "
        "untried-tools line was dismissed. A preference reset is a request to "
        "be treated as a newcomer again, so the line comes back with every "
        "tool counted and every explanation stands"),
    "cartovox.toolsShownOffered.v1": (
        "first-run-tour.js", CLEAR,
        "whether the welcome's last panel has offered Tools shown "
        "(Essentials or Everything). A preference reset is a request to be "
        "treated as a newcomer again, so the next welcome offers it again"),
    "cartovox.tourSeenVersion.v1": (
        "first-run-tour.js", CLEAR,
        "which version's welcome tour has been dismissed. A preference reset "
        "is a request to be shown the introduction again"),
    "cartovox.whatsNewSeen.v1": (
        "first-run-tour.js", CLEAR,
        "which release's What's new has been shown, so it shows once. A "
        "preference reset is a request to be shown the introduction again"),
    "cartovox.titleTipsOpen.v1": (
        "title-backdrop.js", CLEAR,
        "whether the title screen's tips were left open. A preference reset "
        "closes them again, as a first launch has them"),
    "cartovox.tutorialProgress.v1": (
        "guided-tutorial.js", CLEAR,
        "which guided tutorial is unfinished and the step it was closed on, "
        "for Help's Resume the tutorial. A preference reset is a request to be "
        "treated as a newcomer again, so the tutorials start from the top"),
    "cartovox.commandRecent.v1": ("atlas-command.js", CLEAR, ""),
    "cartovox.libraryView.v1": ("library.js", CLEAR, ""),
    "cartovox.mapKeys.v1": ("atlas-command.js", CLEAR, ""),
    "cartovox.manuscriptSide.v1": ("manuscript-store.js", CLEAR, ""),
    "cartovox.manuscriptZoom.v1": ("manuscript-store.js", CLEAR, ""),
    "cartovox.manuscriptScreenFont.v1": ("manuscript-store.js", CLEAR, ""),
    "cartovox.manuscriptLenses.v1": ("manuscript-insights.js", CLEAR, ""),
    "cartovox.manuscriptDim.v1": ("manuscript-tools.js", CLEAR, ""),
    "cartovox.manuscriptReadAloud.v1": (
        "manuscript-read.js", CLEAR,
        "the voice and speed Read aloud uses; a preference, so a reset clears it"),
    "cartovox.manuscriptSuggestName.v1": (
        "manuscript-surface.js", CLEAR,
        "the name Suggest mode puts on each suggestion; a preference, so a reset clears it"),
    "cartovox.mapMinimap": ("map-extras.js", CLEAR, ""),
    "cartovox.mapNames": ("map-names.js", CLEAR, "whether the World map letters its seas, lands, ranges and rivers"),
    "cartovox.mapNames.heights": ("map-names.js", CLEAR, "whether the World map writes each summit's height after its name"),
    "cartovox.mapNames.regions": ("map-names.js", CLEAR, "whether the World map names its natural regions and the author's own"),
    "cartovox.mapSharpen": (
        "map-sharpen.js", CLEAR,
        "whether zooming in past the saved cells lays finer ground over the "
        "view (View, Sharpen as I zoom); a reset turns it back on"),
    "cartovox.mapGrid": ("map-extras.js", CLEAR, ""),
    "cartovox.sceneEditor.v1": (
        "render-objects.js", CLEAR,
        "Scene Studio's snap to the scene grid and its favourite stamps; a reset "
        "places freely again"),
    "cartovox.continentGrid": ("continent-grid.js", CLEAR, ""),
    "cartovox.sculptChangeHeat": ("sculpt-changes.js", CLEAR, ""),
    "cartovox.satellite.clouds": (
        "map-satellite.js", CLEAR,
        "the Satellite look's cloud layer, season and drift; a reset shows the defaults"),
    "cartovox.mapToolbar": (
        "map-dock.js", CLEAR,
        "where the World map's floating toolbar was dragged and whether it "
        "is hidden; a reset puts it back, shown, centred at the bottom"),
    "cartovox.mapPanels": (
        "map-panel-move.js", CLEAR,
        "where the World map's tool panels and HD region card were dragged "
        "and which are folded; a reset puts every panel back, unfolded"),
    "cartovox.desktopWelcomeVersion": (
        "workspace-navigation.js", CLEAR, ""),
    "cartovox.localDiagnosticsEnabled.v1": (
        "diagnostics.js", CLEAR, "explicit opt-in for local diagnostics"),
    "cartovox.localDiagnostics.v1": (
        "diagnostics.js", CLEAR, "bounded local diagnostic events"),
    # --- what Create remembers for the next world: cleared by a reset too,
    # by the owner's choice, and by Create's own Start a new brief
    "cartovox.nationBrief": (
        "nation-brief.js", CLEAR, CREATE_REMEMBERED),
    # --- authored work and live selection: never cleared by a preference reset
    "cartovox.stagedEdits.v1": (
        "staged-edits.js", RETAIN,
        "terrain edits and story pins staged while a world built — authored "
        "work waiting for the world to be saved"),
    "cartovox.worldPlanetVisible": (
        "world-panel-manager.js", CLEAR,
        "whether the rotating globe is shown in the World workspace. A "
        "display preference in the plainest sense -- it holds no author work, "
        "and someone resetting the interface to defaults is asking for the "
        "planet back"),
    "cartovox.worldPlanetFolded": (
        "world-panel-manager.js", CLEAR,
        "whether the planet card stays folded to its header at laptop widths "
        "(1280px and narrower), where it starts folded. A layout preference "
        "with no author work in it; a reset returns the card to that start"),
    "cartovox.sculptFolded": (
        "editor.js", CLEAR,
        "whether the docked Sculpt column was left folded to its rail of tool "
        "icons at desktop widths. A layout preference; pending edits live "
        "elsewhere, and a reset opens Sculpt with its controls again"),
    "cartovox.settingsDraft.v1": (
        "generation-recipes.js", CLEAR,
        "the Advanced Settings sheet as it stood, so a reload does not put an "
        "author back at preset defaults. " + CREATE_REMEMBERED),
    "cartovox.sculptBrushPresets.v1": (
        "editor.js", RETAIN,
        "the Sculptor brushes an author saved, each a tool with its size, height "
        "and settings. Authored favourites like named recipes; a reset of the "
        "app's preferences must not throw them away"),
    "cartovox.renderRecipes.v1": (
        "render-recipes.js", RETAIN,
        "named cartography recipes and each world's last composition. "
        "Captions, place-label edits and placed artwork are authored work, "
        "so a theme reset must not discard them"),
    "cartovox.renderArt.v1": (
        "render-recipes.js", RETAIN,
        "the embedded PNG stamps those recipes reference, stored once by "
        "content hash. Authored artwork, never a display preference"),
    "cartovox.recipes.v1": (
        "generation-recipes.js", RETAIN,
        "saved Advanced Settings recipes. Half an hour of tuning across 288 "
        "inputs is authored work, not a display preference; clearing it "
        "because someone reset their theme is exactly what this table exists "
        "to prevent"),
    "cartovox.customBiomes.v1": (
        "app-create-settings.js", CLEAR,
        "the biomes of the author's own the next world is built with "
        "(web/custom-biomes.js). " + CREATE_REMEMBERED),
    "cartovox.worldRules.v1": (
        "advanced-settings.js", RETAIN,
        "the author's named sets of the rules of the world (winds, wear, "
        "river cutting, the biomes' lines). Authored work like the recipes "
        "beside it, so a settings reset must not discard them"),
    "cartovox.tectonicIntent": (
        "tectonic-director.js", CLEAR, "authored tectonic intent. " + CREATE_REMEMBERED),
    "cartovox.tectonicIntentDraft": (
        "tectonic-director.js", CLEAR, "unsaved authored intent. " + CREATE_REMEMBERED),
    "cartovox.createStep.v1": (
        "create-workspace.js", RETAIN, "current place in the authored creation draft"),
    "cartovox.createBriefSection.v1": (
        "create-workspace.js", RETAIN, "current section of the authored creation draft"),
    "cartovox.deepTimeJob.v1": (
        "geologic-history.js", RETAIN, "reconnection to an authored history generation job"),
    "cartovox.travelMapView": (
        "travel.js", RETAIN, "chosen map for an authored travel draft"),
    "cartovox.compendiumPins.v1": (
        "gazetteer.js", RETAIN, "pages the author pinned in each world's Compendium, "
        "their own bookmarks rather than how the app looks"),
    "fantasymap.planetProfile": (
        "planet-classification.js", CLEAR,
        "planet selected for the authored brief. " + CREATE_REMEMBERED),
    "fantasymap.worldBrief": (
        "world-brief.js", CLEAR, "the author's brief text. " + CREATE_REMEMBERED),
    "fantasymap.worldBriefTouched": (
        "world-brief.js", CLEAR,
        "which choices on that brief the author made, so a new land shape "
        "brings its own values to the rest and never overwrites theirs. It "
        "travels with the brief: clearing one without the other would hand "
        "the author's choices to the next geography, so it is cleared with it"),
    "cartovox.worldCanvasDraft": (
        "world-canvas-history.js", CLEAR,
        "the blank-canvas drawing in progress. Create saves it to Drawings & "
        "drafts before clearing it. " + CREATE_REMEMBERED),
    "cartovox.worldCanvasDraft.identity": (
        "world-canvas-drafts.js", RETAIN,
        "which disk draft the open drawing saves into, at which revision: "
        "without it a relaunch cannot tell newer browser edits from a "
        "drawing saved since in another window"),
    "fantasymap.activeWorldId": (
        "app-startup.js", RETAIN, "which world is open, not how the app looks"),
    "cartovox.titleWorld.v1": (
        "title-screen.js", RETAIN,
        "the last world's shape and the sheet the title screen showed it "
        "with, so the next launch's first paint wears the right model; it "
        "follows the open world, not how the app looks"),
    "cartovox.libraryNewestSeen.v1": (
        "library.js", RETAIN,
        "when the newest world the shelf has held was made, so deleting it "
        "does not stamp an older world New; not how the app looks"),
    "cartovox.movedWorlds.v1": (
        "world-folder.js", RETAIN,
        "where each world whose folder followed its name went, so a draft an "
        "old id still holds is carried to the world; clearing it could strand "
        "unsaved work under an id no world has any more"),
    "fantasymap.candidateWorkspace": (
        "candidate-workspace.js", CLEAR,
        "an in-progress shortlist, which holds the brief it was searched for. "
        + CREATE_REMEMBERED),
    "cartovox.playerMode": (
        "campaign.js", RETAIN,
        "presentation safety state; clearing it mid-session could reveal "
        "author-only UI"),
    "cartovox.tablePlayer": (
        "table-player.js", RETAIN,
        "the name and colour a player joins online tables with, on their own "
        "device, which never loads the settings page"),
}

#: Keys built per world at runtime. Same rules, but the scanner cannot see a
#: literal, so they are matched by the template that produces them.
PREFIXED_STATE_OWNERSHIP = {
    "cartovox.tabletop.display.": (
        "tabletop.js", RETAIN,
        "the safe scene and floor followed by a local player display; resetting preferences must not send a table back to an earlier map"),
    "scene.": (
        "scene-studio.js", RETAIN,
        "standalone scene render recipes and recent choices are authored work"),
    "cartovox.loreOverlay.": (
        "world-exploration.js", CLEAR, "per-world overlay choices"),
    "cartovox.depositsOverlay.": (
        "deposits-layer.js", CLEAR, "per-world deposits layer choices"),
    "cartovox.mapSymbols.": (
        "map-symbols.js", CLEAR, "per-world choice to draw the map symbols"),
    "cartovox.mapSymbolDrawing.": (
        "map-symbols.js", CLEAR, "per-world choice of how the map symbols are drawn"),
    "cartovox.mapMeasurements.v1.": (
        "map-measurement.js", RETAIN,
        "finished map measurements, per world -- the author's own work"),
    "cartovox.campaignDraft.": (
        "campaign.js", RETAIN,
        "unsaved campaign profile text and visibility choices"),
    "cartovox.regionalProjectDraft.": (
        "regional-projects.js", RETAIN,
        "unsaved regional child-map title, description, notes, and view"),
    "cartovox.regionalRouteDraft.": (
        "regional-projects.js", RETAIN,
        "an unfinished authored route, scoped to its world and project"),
    "fantasymap.pendingEdits.": (
        "editor.js", RETAIN, "unsaved sculpt edits — authored work"),
    "cartovox.manuscriptDraft.v1:": (
        "manuscript-store.js", RETAIN, "unsaved chapter text — authored work"),
    "cartovox.loreEditorDraft.v1:": (
        "lore-editor.js", RETAIN,
        "unsaved words typed in the Lore editor's fields, per world — authored work"),
    "cartovox.manuscriptSelection.v1:": (
        "manuscript-store.js", RETAIN,
        "the book, chapter, scene and return map last open per world; harmless and world-scoped"),
    "cartovox.manuscriptBeside.v1:": (
        "manuscript-store.js", RETAIN,
        "the chapter open beside the one being written, per world; harmless "
        "and world-scoped"),
}

#: Deliberately session-scoped: gone on restart, so a reset need not touch it.
SESSION_STATE_OWNERSHIP = {
    "cartovox.animationJobs": ("animation-exports.js", "session only", "active animation export jobs"),
    "cartovox.rollTableDrafts.v1": ("roll-tables.js", "session only",
                                  "unsaved author tables recover in this tab"),
    "cartovox.lastJob": ("generation-runner.js", "session only", ""),
    "cartovox.jobDockCollapsed": ("generation-jobs.js", "session only", ""),
    "cartovox.createSession.v1": ("create-remembered.js", "session only",
                                  "which remembered Create inputs this window has "
                                  "answered for, so a reload does not ask again"),
    "cartovox.mapView": ("map-catalog.js", "session only",
                         "the map each world was left on, kept across a "
                         "return from Scenes and the other separate pages"),
    "cartovox.titleScreenSeen": ("title-screen.js", "session only",
                                 "the title screen shows once per launch; a "
                                 "reload in the same window goes straight back "
                                 "to the app"),
}


def _resolve_storage_keys(kind):
    """Every `kind` key the client uses, resolved through its constants.

    The receiver is matched loosely on purpose. `app-settings.js` takes its
    store as an argument so the failure modes are testable, so a scanner that
    only recognised a literal `localStorage.` would have declared the app
    preference record absent — exactly the blind spot this guard exists to
    close. Anything not literally `sessionStorage` is treated as persisted.
    """
    found, dynamic = {}, []
    sources = sorted(WEB.glob("*.js"))
    for path in sources:
        src = path.read_text(encoding="utf-8")
        # Constants are resolved per file: two modules may both call their
        # key STORAGE_KEY, and the last one read must not rename the first.
        consts = {}
        for match in re.finditer(
                r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                r"['\"]([^'\"]+)['\"]", src):
            consts[match.group(1)] = match.group(2)
        for match in re.finditer(
                r"([A-Za-z_$][\w$.]*)(?:\?\.|\.)(?:getItem|setItem|removeItem)"
                r"(?:\?\.)?\(\s*([^,)\s]+)", src):
            receiver, token = match.group(1), match.group(2).strip()
            alias = receiver.split(".")[-1]
            session_alias = re.search(
                rf"(?:const|let|var)\s+{re.escape(alias)}\s*=\s*[^;]*sessionStorage", src)
            is_session = alias == "sessionStorage" or bool(session_alias)
            if (kind == "sessionStorage") != is_session:
                continue
            if token[:1] in "'\"":
                key = token.strip("'\"")
                # Supplemental optional accesses do not replace a previously
                # discovered canonical owner in another module.
                if receiver + "?." not in match.group(0) or key not in found:
                    found[key] = path.name
            elif token in consts:
                key = consts[token]
                if receiver + "?." not in match.group(0) or key not in found:
                    found[key] = path.name
            else:
                dynamic.append((token, path.name))
    return found, dynamic


class StateOwnershipTests(unittest.TestCase):
    """The ownership table is the contract; the client must match it."""

    def test_every_persisted_key_is_classified(self):
        found, _ = _resolve_storage_keys("localStorage")
        undocumented = sorted(set(found) - set(STATE_OWNERSHIP))
        self.assertEqual(
            undocumented, [],
            "these keys are persisted but not classified in STATE_OWNERSHIP; "
            "add each one and decide whether a settings reset may clear it")

    def test_the_table_describes_no_key_the_client_stopped_using(self):
        found, _ = _resolve_storage_keys("localStorage")
        stale = sorted(set(STATE_OWNERSHIP) - set(found))
        self.assertEqual(
            stale, [],
            "these keys are in the table but no longer written by the client")

    def test_each_key_is_owned_by_the_file_the_table_names(self):
        found, _ = _resolve_storage_keys("localStorage")
        for key, owner in sorted(found.items()):
            self.assertEqual(STATE_OWNERSHIP[key][0], owner, key)

    def test_runtime_built_keys_are_accounted_for(self):
        _, dynamic = _resolve_storage_keys("localStorage")
        self.assertTrue(dynamic, "expected per-world keys to exist")
        templates = "".join(
            path.read_text(encoding="utf-8") for path in sorted(WEB.glob("*.js")))
        for prefix in PREFIXED_STATE_OWNERSHIP:
            self.assertIn(
                prefix, templates,
                f"{prefix} is documented but no code builds a key from it")

    def test_session_only_state_is_not_persisted(self):
        session, _ = _resolve_storage_keys("sessionStorage")
        self.assertEqual(sorted(session), sorted(SESSION_STATE_OWNERSHIP))
        persisted, _ = _resolve_storage_keys("localStorage")
        for key in SESSION_STATE_OWNERSHIP:
            self.assertNotIn(
                key, persisted,
                f"{key} is documented as session-only but is also persisted")

    def test_authored_work_is_never_scheduled_for_a_preference_reset(self):
        # The point of the table: a reset that promises "restore defaults" must
        # not be able to delete named recipes, unsaved edits or the open world.
        protected = {
            "cartovox.recipes.v1", "cartovox.renderRecipes.v1",
            "cartovox.stagedEdits.v1", "fantasymap.activeWorldId",
        }
        for key in protected:
            self.assertEqual(STATE_OWNERSHIP[key][1], RETAIN, key)
            self.assertTrue(STATE_OWNERSHIP[key][2], f"{key} needs a reason")
        self.assertEqual(
            PREFIXED_STATE_OWNERSHIP["fantasymap.pendingEdits."][1], RETAIN)

    def test_the_reset_clears_everything_create_remembers(self):
        # Owner decision 2026-10-24: nothing typed in an earlier session may
        # ride into a later world unseen, so the reset clears the very list
        # Start a new brief clears (web/app-create-settings.js).
        create = (WEB / "app-create-settings.js").read_text(encoding="utf-8")
        block = code_between(create, "const CREATE_STORAGE_KEYS = Object.freeze([", "]")
        remembered = set(re.findall(r"'([^']+)'", block))
        self.assertIn("cartovox.nationBrief", remembered)
        self.assertIn("fantasymap.worldBrief", remembered)
        for key in remembered:
            self.assertEqual(STATE_OWNERSHIP[key][1], CLEAR, key)

    def test_the_new_preference_record_is_classified_like_everything_else(self):
        # Phase 1 added it, so it has to appear in the table like any other key
        # rather than being special-cased by the feature that introduced it.
        self.assertIn("cartovox.appPreferences.v1", STATE_OWNERSHIP)
        self.assertEqual(
            STATE_OWNERSHIP["cartovox.appPreferences.v1"][1], CLEAR)


@unittest.skipUnless(NODE, "node is required to exercise the browser module")
class PreferenceSchemaTests(unittest.TestCase):
    """web/app-settings.js: what a malformed record may and may not cost."""

    def test_defaults_are_complete_and_callers_cannot_mutate_them(self):
        result = _run_settings("""
            const a = settings.defaults();
            a.appearance.theme = 'vandalised';
            process.stdout.write(JSON.stringify({
                first: a.appearance.theme,
                second: settings.defaults().appearance.theme,
                frozen: Object.isFrozen(settings.DEFAULTS),
            }));
        """)
        self.assertEqual(result["first"], "vandalised")
        self.assertEqual(result["second"], "system",
                         "defaults() handed out a shared object")
        self.assertTrue(result["frozen"])

    def test_a_valid_record_round_trips_without_changing_a_value(self):
        record = {
            "version": 1,
            "appearance": {"theme": "system", "density": "compact",
                           "language": "de",
                           "textScale": 1.25, "motion": "reduced",
                           "units": "imperial", "explanations": "always"},
            "workspace": {"startup": "create", "rememberWorkspaceTabs": False,
                          "surface": "essentials", "titleScreen": False,
                          "titleSounds": True},
        }
        result = _run_settings(f"""
            const input = {json.dumps(record)};
            process.stdout.write(JSON.stringify(settings.normalize(input)));
        """)
        self.assertEqual(result, record)

    def test_malformed_json_falls_back_without_throwing(self):
        result = _run_settings("""
            const store = { getItem: () => '{not json at all', setItem() {} };
            process.stdout.write(JSON.stringify(settings.read(store)));
        """)
        self.assertEqual(result, json.loads(json.dumps(
            _run_settings("process.stdout.write("
                          "JSON.stringify(settings.defaults()))"))))

    def test_one_bad_field_does_not_discard_the_other_choices(self):
        # The whole point of per-field fallback: a corrupt theme should cost
        # the author their theme, not their density and text size too.
        result = _run_settings("""
            process.stdout.write(JSON.stringify(settings.normalize({
                appearance: { theme: 'chartreuse', density: 'compact',
                              textScale: 1.25, motion: 'reduced',
                              units: 'nautical' },
            }).appearance));
        """)
        self.assertEqual(result, {"theme": "system", "density": "compact",
                                  "language": "en",
                                  "textScale": 1.25, "motion": "reduced",
                                  "units": "metric", "explanations": "folded"})

    def test_unknown_and_future_values_fall_back_but_are_not_destroyed(self):
        result = _run_settings("""
            process.stdout.write(JSON.stringify(settings.normalize({
                version: 99,
                appearance: { theme: 'holographic', experimentalGlow: true },
                somethingFromLater: { keep: 'me' },
            })));
        """)
        self.assertEqual(result["appearance"]["theme"], "system")
        self.assertTrue(result["appearance"]["experimentalGlow"],
                        "an unknown key inside a known section was dropped")
        self.assertEqual(result["somethingFromLater"], {"keep": "me"},
                         "an unknown section was dropped")
        self.assertEqual(result["version"], 1)

    def test_a_storage_that_throws_on_every_call_cannot_stop_startup(self):
        result = _run_settings("""
            const hostile = {
                getItem() { throw new Error('private browsing'); },
                setItem() { throw new Error('quota exceeded'); },
                removeItem() { throw new Error('no'); },
            };
            process.stdout.write(JSON.stringify({
                read: settings.read(hostile).appearance.theme,
                wrote: settings.write(hostile, {
                    appearance: { density: 'compact' } }).appearance.density,
                cleared: settings.clear(hostile).appearance.theme,
                missing: settings.read(null).appearance.theme,
            }));
        """)
        self.assertEqual(result, {"read": "system", "wrote": "compact",
                                  "cleared": "system",
                                  "missing": "system"})

    def test_following_the_system_is_stored_as_a_choice_not_a_result(self):
        result = _run_settings("""
            process.stdout.write(JSON.stringify({
                stored: settings.normalize(
                    { appearance: { theme: 'system' } }).appearance.theme,
                dark: settings.resolveTheme('system', true),
                light: settings.resolveTheme('system', false),
                unknownSystem: settings.resolveTheme('system', undefined),
                fixed: settings.resolveTheme('parchment-light', true),
            }));
        """)
        self.assertEqual(result["stored"], "system",
                         "a resolved value was written back over the choice")
        self.assertEqual(result["dark"], "cartovox-dark")
        self.assertEqual(result["light"], "parchment-light")
        self.assertEqual(result["unknownSystem"], "cartovox-dark")
        self.assertEqual(result["fixed"], "parchment-light",
                         "a fixed choice must ignore the system preference")

    def test_a_system_request_to_reduce_motion_can_never_be_overridden(self):
        result = _run_settings("""
            process.stdout.write(JSON.stringify({
                savedReduced: settings.resolveMotion('reduced', false),
                systemReduced: settings.resolveMotion('system', true),
                neither: settings.resolveMotion('system', false),
            }));
        """)
        self.assertEqual(result["savedReduced"], "reduced")
        self.assertEqual(result["systemReduced"], "reduced",
                         "the operating system asked for reduced motion")
        self.assertEqual(result["neither"], "full")

    def test_the_document_root_description_matches_the_resolved_theme(self):
        result = _run_settings("""
            const attrs = settings.rootAttributes(
                { appearance: { theme: 'system', density: 'compact',
                                textScale: 1.1, motion: 'system',
                                units: 'imperial' } },
                { prefersDark: false, prefersReducedMotion: true });
            process.stdout.write(JSON.stringify({
                attrs,
                scheme: settings.colorScheme(attrs['data-app-theme']),
                color: settings.themeColor(attrs['data-app-theme']),
            }));
        """)
        self.assertEqual(result["attrs"], {
            "data-app-theme": "parchment-light",
            "data-theme-choice": "system",
            "data-ui-density": "compact",
            "data-text-scale": "1.1",
            "data-motion": "reduced",
            "data-unit-system": "imperial",
            "data-explanations": "folded",
        })
        self.assertEqual(result["scheme"], "light")
        self.assertEqual(result["color"], "#f4ece0")

    def test_a_previewed_identity_theme_is_shown_but_never_a_preference(self):
        # The 1.0 directions come only from ?theme_preview=<id>: they paint
        # the page over the chosen theme, and a stored record naming one
        # reads back as the default.
        result = _run_settings("""
            const prefs = { appearance: { theme: 'cartovox-dark' } };
            process.stdout.write(JSON.stringify({
                shown: settings.rootAttributes(prefs,
                    { previewTheme: 'v1-modern-light' })['data-app-theme'],
                choice: settings.rootAttributes(prefs,
                    { previewTheme: 'v1-modern-light' })['data-theme-choice'],
                unknown: settings.rootAttributes(prefs,
                    { previewTheme: 'not-a-theme' })['data-app-theme'],
                stored: settings.normalize(
                    { appearance: { theme: 'v1-midnight-dark' } }).appearance.theme,
                scheme: settings.colorScheme('v1-notebook-light'),
                night: settings.colorScheme('v1-notebook-dark'),
                offered: settings.THEMES.filter(id => id.startsWith('v1-')),
                previews: settings.PREVIEW_THEMES.length,
            }));
        """)
        self.assertEqual(result["shown"], "v1-modern-light")
        self.assertEqual(result["choice"], "cartovox-dark")
        self.assertEqual(result["unknown"], "cartovox-dark")
        self.assertEqual(result["stored"], "system")
        self.assertEqual((result["scheme"], result["night"]), ("light", "dark"))
        self.assertEqual(result["offered"], [], "Settings must not offer a preview theme")
        self.assertEqual(result["previews"], 6)


class FirstPaintBootstrapTests(unittest.TestCase):
    """The inline bootstrap, and the drift it is allowed to have: none."""

    def setUp(self):
        self.index = (WEB / "index.html").read_text(encoding="utf-8")
        self.scene = (WEB / "scene-studio.html").read_text(encoding="utf-8")
        self.module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        start = self.index.index("<script data-atlas-theme-bootstrap>")
        self.bootstrap = self.index[start:self.index.index("</script>", start)]
        scene_start = self.scene.index("<script data-atlas-theme-bootstrap>")
        self.scene_bootstrap = self.scene[
            scene_start:self.scene.index("</script>", scene_start)]

    def test_the_bootstrap_runs_before_any_stylesheet_is_requested(self):
        # After the first stylesheet link it would be too late to prevent the
        # flash it exists to prevent.
        self.assertLess(
            self.index.index("<script data-atlas-theme-bootstrap>"),
            self.index.index('<link rel="stylesheet"'))
        self.assertLess(
            self.scene.index("<script data-atlas-theme-bootstrap>"),
            self.scene.index('<link rel="stylesheet"'))

    def test_scene_studio_uses_the_same_first_paint_contract(self):
        def body(source):
            return textwrap.dedent(source[source.index(">") + 1:]).strip()

        self.assertEqual(body(self.scene_bootstrap), body(self.bootstrap))
        self.assertIn('<meta name="theme-color"', self.scene)
        self.assertIn('href="survey-sheet.css"', self.scene)

    def test_every_standalone_page_carries_the_same_bootstrap(self):
        # Settlement Studio and its guide joined in Delta V5; before that
        # they stayed dark whatever theme the author had chosen.
        def body(source):
            start = source.index("<script data-atlas-theme-bootstrap>")
            block = source[start:source.index("</script>", start)]
            return textwrap.dedent(block[block.index(">") + 1:]).strip()

        expected = body(self.index)
        # Every page that carries one, not a list: the Campaign player page
        # (V11) had a bootstrap that no test compared.
        pages = sorted(path.name for path in WEB.glob("*.html") if path.name != "index.html"
                       and "<script data-atlas-theme-bootstrap>" in path.read_text(encoding="utf-8"))
        self.assertTrue({"scene-studio.html", "city-builder.html", "tabletop.html", "table-player.html",
                         "campaign-player.html"} <= set(pages), pages)
        for name in pages:
            source = (WEB / name).read_text(encoding="utf-8")
            self.assertEqual(body(source), expected, name)
            self.assertLess(source.index("<script data-atlas-theme-bootstrap>"),
                            source.index('<link rel="stylesheet"'), name)
            self.assertIn('<meta name="theme-color"', source, name)

    def test_the_bootstrap_is_inline_rather_than_a_blocking_request(self):
        self.assertNotIn("theme-bootstrap.js", self.index)
        self.assertNotIn("src=", self.bootstrap.split(">", 1)[0])

    def test_the_bootstrap_and_the_module_allow_exactly_the_same_values(self):
        # There is no way to import anything this early, so the whitelists are
        # necessarily restated. This is the test that keeps them honest.
        def listed(source, name):
            # Tolerates both `NAME = [...]` and `NAME = Object.freeze([...])`.
            start = source.index(f"{name} =")
            opened = source.index("[", start)
            body = source[opened + 1:source.index("]", opened)]
            return {value.strip().strip("'\"")
                    for value in body.split(",") if value.strip()}

        for name in ("THEMES", "PREVIEW_THEMES", "DENSITIES", "TEXT_SCALES",
                     "MOTIONS", "UNIT_SYSTEMS"):
            self.assertEqual(
                listed(self.bootstrap, name), listed(self.module, name),
                f"{name} has drifted between the bootstrap and app-settings.js")

    def test_the_bootstrap_uses_the_same_key_and_colours_as_the_module(self):
        self.assertIn("'cartovox.appPreferences.v1'", self.bootstrap)
        for theme in ("cartovox-dark", "parchment-light", "abyssal-cartographer",
                      "ember-forge", "sage-observatory"):
            colour = re.search(
                rf"'{theme}': '(#[0-9a-f]{{6}})'", self.module).group(1)
            self.assertIn(f"'{theme}': '{colour}'", self.bootstrap,
                          f"{theme} theme-color drifted from the module")

    def test_the_bootstrap_sets_every_attribute_the_module_would(self):
        for attribute in ("data-app-theme", "data-theme-choice",
                          "data-ui-density", "data-text-scale", "data-motion",
                          "data-unit-system", "data-explanations"):
            self.assertIn(attribute, self.bootstrap)
            self.assertIn(attribute, self.module)
        self.assertIn("colorScheme", self.bootstrap)
        self.assertIn('meta[name="theme-color"]', self.bootstrap)

    def test_nothing_in_the_bootstrap_can_throw_past_its_own_guard(self):
        # Every read of storage, matchMedia, or the meta tag is wrapped, because
        # a throw here happens before any error handling exists.
        for risky in ("localStorage.getItem", "JSON.parse", "matchMedia"):
            self.assertIn(risky, self.bootstrap)
        self.assertGreaterEqual(self.bootstrap.count("try {"), 3)
        self.assertEqual(self.bootstrap.count("try {"),
                         self.bootstrap.count("catch"))

    def test_the_reset_list_matches_the_keys_classified_as_clearable(self):
        # The plan promises a reset that restores defaults without touching
        # authored work. That promise is only kept if the list the client
        # actually clears is the list the table says it clears.
        module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        block = code_between(module, "const RESET_KEYS = [", "]")
        # Entries may be literals or module constants; resolve both, so adding
        # a key by constant cannot slip past this guard.
        constants = dict(re.findall(
            r"const\s+([A-Z][A-Z0-9_]*)\s*=\s*'([^']+)'", module))
        listed = set(re.findall(r"'([^']+)'", block))
        for name in re.findall(r"^\s*([A-Z][A-Z0-9_]*),\s*$", block, re.M):
            self.assertIn(name, constants, f"{name} is not a string constant")
            listed.add(constants[name])
        expected = {key for key, (_, disposition, _) in STATE_OWNERSHIP.items()
                    if disposition == CLEAR}
        self.assertEqual(listed, expected)

    def test_reset_cannot_reach_authored_work(self):
        module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        block = module[module.index("const RESET_KEYS = ["):]
        block = block[:block.index("]")]
        # Create's remembered inputs are cleared on purpose (owner, 2026-10-24);
        # named recipes, pending sculpt edits and live state never are.
        for protected in ("cartovox.recipes.v1", "cartovox.renderRecipes.v1",
                          "cartovox.stagedEdits.v1", "fantasymap.pendingEdits",
                          "fantasymap.activeWorldId", "cartovox.playerMode"):
            self.assertNotIn(protected, block)
        for remembered in ("cartovox.nationBrief", "fantasymap.worldBrief",
                           "fantasymap.worldBriefTouched", "cartovox.tectonicIntent"):
            self.assertIn(remembered, block)

    def test_the_module_is_loaded_before_the_controllers_that_use_it(self):
        self.assertLess(self.index.index('src="app-settings.js"'),
                        self.index.index('src="dashboard-shell.js"'))
        shell = (WEB / "dashboard-shell.js").read_text(encoding="utf-8")
        self.assertIn("AtlasAppSettings?.install(window)", shell)

    def test_every_root_preference_selector_keys_on_an_attribute_that_is_set(self):
        # Three reduced-motion rules once keyed on `data-ui-motion`, the name of
        # the radio group, while the bootstrap and the settings module set
        # `data-motion`. The rules could never fire and nothing said so. A
        # root attribute a stylesheet waits for must be one the app writes.
        written = set()
        for path in list(WEB.glob("*.js")) + list(WEB.glob("*.html")):
            written.update(re.findall(r"['\"](data-[a-z-]+)['\"]",
                                      path.read_text(encoding="utf-8")))
        awaited = {}
        for sheet in WEB.glob("*.css"):
            for name in re.findall(r"(?::root|html)\[(data-[a-z-]+)",
                                   sheet.read_text(encoding="utf-8")):
                awaited.setdefault(name, sheet.name)
        self.assertIn("data-motion", awaited)
        missing = {name: sheet for name, sheet in awaited.items()
                   if name not in written}
        self.assertEqual(missing, {}, "stylesheets wait for root attributes "
                         "that nothing sets")


class SettingsSurfaceTests(unittest.TestCase):
    """The dialog: a global utility, not a fifth author destination."""

    def setUp(self):
        self.index = workspace_markup(ROOT)
        self.module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.css = (WEB / "app-settings.css").read_text(encoding="utf-8")
        start = self.index.index('<aside id="app-settings"')
        self.dialog = self.index[start:self.index.index("</aside>", start)]

    def test_it_is_a_modal_dialog_with_a_name_and_a_description(self):
        for attribute in ('role="dialog"', 'aria-modal="true"',
                          'aria-labelledby="app-settings-title"'):
            self.assertIn(attribute, self.dialog)

    def test_it_names_its_scope_without_an_essay(self):
        # The eyebrow says whose settings these are; the standing paragraph
        # that repeated it on every section was cut (user, 2026-10-02).
        self.assertRegex(self.dialog, r'<span\b[^>]*class="eyebrow"[^>]*>This installation</span>')
        self.assertNotIn('id="app-settings-scope"', self.dialog)

    def test_it_is_not_a_workspace(self):
        # It must not appear in the workspace navigation or the layout
        # customiser's destination list.
        nav = self.index[self.index.index('<nav class="workspace-nav"'):]
        nav = nav[:nav.index("</nav>")]
        self.assertNotIn("app-settings", nav)
        shell = (WEB / "dashboard-shell.js").read_text(encoding="utf-8")
        self.assertNotIn("'settings'", shell.split("WORKSPACES")[1][:400])

    def test_every_control_is_a_real_input_with_a_visible_label(self):
        # Styled spans that only look like a choice are not reachable by
        # keyboard or announced as a group.
        for name in ("app-theme", "ui-density", "text-scale", "ui-motion",
                     "unit-system"):
            self.assertIn(f'name="{name}"', self.dialog)
        self.assertGreaterEqual(len(re.findall(r"<legend\b[^>]*>", self.dialog)), 4)
        self.assertGreaterEqual(self.dialog.count('type="radio"'), 9)

    def test_focus_is_trapped_moved_in_and_given_back(self):
        surface = self.module[self.module.index("function mountSurface"):]
        self.assertIn("event.key === 'Escape'", surface)
        self.assertIn("event.key !== 'Tab'", surface)
        self.assertIn("lastLauncher = source || doc.activeElement", surface)
        # A click does not always move focus, so the launcher is passed in
        # rather than read back from the document.
        self.assertIn("open(null, launcher)", surface)

    def test_the_platform_shortcut_is_bound(self):
        surface = self.module[self.module.index("function mountSurface"):]
        self.assertIn("event.metaKey || event.ctrlKey", surface)
        self.assertIn("event.key === ','", surface)

    def test_player_safe_presentation_cannot_reveal_it(self):
        surface = self.module[self.module.index("function mountSurface"):]
        self.assertIn("campaign-player-presenting", surface,
                      "the shortcut must be blocked, not only the button")
        self.assertIn("body.campaign-player-presenting .app-settings-launcher",
                      self.css)

    def test_changes_apply_immediately_and_say_so(self):
        self.assertIn("Saved automatically", self.index)
        # No global Save button that could disagree with what is on screen.
        self.assertNotIn("data-settings-save", self.index)

    def test_the_reset_confirmation_names_what_survives(self):
        surface = self.module[self.module.index("function mountSurface"):]
        self.assertIn("will not", surface)
        self.assertIn("worlds, maps, lore, saved history and project backups",
                      surface)

    def test_phone_layouts_reach_the_44px_touch_target(self):
        # Measured at 390x844 during Phase 7: the rail tabs and radio pills came
        # in at 34px and the small buttons at 40, against the 44 section 9 asks
        # for. Raised inside the settings surface only — `--control-h-sm` is
        # correct at a pointer and is shared by the whole dashboard.
        phone = self.css[self.css.index("@media (max-width: 760px)"):]
        self.assertIn("min-height: 44px", phone)
        for selector in (".app-settings-tab", ".app-settings .settings-option",
                         ".app-settings .btn", ".app-settings .icon-btn"):
            self.assertIn(selector, phone)
        self.assertIn("min-width: 44px", phone)

    def test_reduced_motion_is_honoured_by_the_stylesheet_not_only_stored(self):
        self.assertIn(':root[data-motion="reduced"]', self.css)
        self.assertIn("transition-duration: .001ms !important", self.css)


class WorkspaceAndCreationDefaultsTests(unittest.TestCase):
    """Phase 4: adapters, not second copies."""

    def setUp(self):
        self.index = workspace_markup(ROOT)
        self.module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.shell = (WEB / "dashboard-shell.js").read_text(encoding="utf-8")

    def test_layout_is_reached_through_verbs_not_a_shared_mutable_set(self):
        # Two modules holding a reference to the same Set is how two features
        # end up disagreeing about what is hidden.
        api = self.shell[self.shell.index("window.atlasLayout = Object.freeze({"):]
        api = api[:api.index("\n    });")]
        for verb in ("open()", "hiddenCount()", "showEverything()",
                     "resetCollapsedPanels()", "applyStartupDestination(",
                     "forgetRememberedTabs()"):
            self.assertIn(verb, api)
        # `layoutHidden.size` is a number and fine to hand out; the Set itself
        # is not.
        self.assertRegex(api, r"return layoutHidden\.size")
        self.assertNotRegex(api, r"return layoutHidden\s*[;,)]")
        self.assertNotIn("layoutZones", api)

    def test_generation_defaults_have_exactly_one_owner(self):
        # The settings section drives the Create controls; it must not read or
        # write the generation record itself.
        surface = self.module[self.module.index("function mountSurface"):]
        self.assertIn("GENERATION_BINDINGS", surface)
        # The simulation tier is a radio group in Create, so the binding
        # addresses it by name; the settings select still only drives it.
        self.assertIn("'gen-tier': 'name:header-tier'", surface)
        self.assertIn("'gen-atlas-label-output': 'header-atlas-label-output'",
                      surface)
        self.assertIn('dialog.querySelector(`[name="${name}"]`)', surface)
        self.assertIn("source.dispatchEvent", surface)
        # The surface never touches the generation record. The reset list names
        # it, which is a different thing: clearing a key is not owning it.
        # Comments are stripped first — prose explaining the rule is not a
        # breach of it.
        self.assertNotIn("cartovox.generationOptions", _code(surface))
        self.assertIn("'cartovox.generationOptions',",
                      self.module[self.module.index("const RESET_KEYS = ["):])

    def test_both_surfaces_follow_each_other(self):
        surface = self.module[self.module.index("function mountSurface"):]
        self.assertIn("Object.values(GENERATION_BINDINGS).forEach", surface)
        self.assertIn("if (isOpen()) syncGenerationControls()", surface)

    def test_creation_defaults_say_they_do_not_touch_a_built_world(self):
        panel = self.index[self.index.index('data-settings-panel="creation"'):]
        panel = panel[:panel.index("</section>")]
        self.assertIn("Defaults for new generation runs", panel)
        self.assertIn("built worlds are never changed", panel)

    def test_reset_names_the_fields_it_owns_not_the_record_shape(self):
        # Accessibility shows text size and motion, which live under
        # `appearance`. Assuming section names match record sections would have
        # made "Restore accessibility defaults" do nothing.
        block = self.module[self.module.index("const OWNS = {"):]
        block = block[:block.index("};")]
        self.assertIn("accessibility: { appearance: ['textScale', 'motion'] }",
                      block)
        self.assertIn(
            "appearance: { appearance: ['theme', 'density', 'units', 'language'] }", block)

    def test_resume_reads_the_destination_before_anything_navigates(self):
        # The shell's first sync sets `home`, so reading the remembered
        # destination lazily would make Resume always mean Library.
        self.assertIn("const BOOT_WORKSPACE = (() => {", self.shell)
        self.assertIn("return BOOT_WORKSPACE;", self.shell)

    def test_turning_remembering_off_ignores_rather_than_destroys(self):
        surface = self.module[self.module.index("function mountSurface"):]
        self.assertIn("forgetRememberedTabs", surface)
        shell_api = self.shell[self.shell.index("forgetRememberedTabs()"):]
        self.assertIn("delete workspaceTabs[key]", shell_api[:300])

    def test_app_settings_survives_hidden_chrome(self):
        # Section 4.1: hiding the top bar hides the launcher, so the fixed
        # recovery handle has to offer a way back to settings as well. Since
        # Layout lives in Settings, the handle opens Settings on it.
        self.assertIn("recoveryLauncher.dataset.layoutLauncher = 'true'", self.shell)
        self.assertIn("launcher.addEventListener('click', () => { openLayoutDrawer(); })", self.shell)
        self.assertIn("window.atlasAppSettingsSurface?.open?.('workspace')", self.shell)


class DataPrivacyAndSupportTests(unittest.TestCase):
    """Phase 5: one support panel, an honest browser mode, and a version."""

    def setUp(self):
        self.index = workspace_markup(ROOT)
        self.module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.app = (WEB / "app.js").read_text(encoding="utf-8")
        self.studio = (ROOT / "studio.py").read_text(encoding="utf-8")

    def test_the_version_is_available_without_the_native_bridge(self):
        # `get_app_info()` is a pywebview method, so a browser tab had no way
        # to learn the version. That is not a native capability — it is a
        # constant that was never served.
        from studio_routes import read
        from studio_routes.registry import EXACT_ROUTES
        routes = {(route.method, route.path): route for route in EXACT_ROUTES}
        self.assertIs(routes[("GET", "/api/app-info")].adapter,
                      read.get_app_info)
        adapter = (ROOT / "studio_routes" / "read.py").read_text(
            encoding="utf-8")
        self.assertIn("from desktop.version import", adapter)
        self.assertIn("APP_VERSION", adapter)
        # One source of truth: the route must not restate the number.
        self.assertNotRegex(adapter, r'"version":\s*"\d')

    def test_the_version_route_answers_with_only_what_it_should(self):
        adapter = (ROOT / "studio_routes" / "read.py").read_text(
            encoding="utf-8")
        route = adapter[adapter.index("def get_app_info"):]
        route = route[:route.index("\n\ndef ", 20)]
        for leaked in ("path", "environ", "logs", "worlds_path", "tester"):
            self.assertNotIn(f'"{leaked}"', route)

    def test_support_lives_in_exactly_one_place(self):
        # Two full support panels drift. The Manual keeps a pointer.
        self.assertEqual(self.index.count('id="desktop-support"'), 1)
        settings_start = self.index.index('id="settings-panel-updates"')
        settings_end = self.index.index("</section>", self.index.index(
            'data-settings-copy-app-info'))
        self.assertLess(settings_start, self.index.index('id="desktop-support"'))
        self.assertLess(self.index.index('id="desktop-support"'), settings_end)
        self.assertIn('data-open-app-settings-section="updates"', self.index)

    def test_no_preference_gates_a_network_check_that_no_longer_happens(self):
        # The automatic-update preference existed to stop a daily GitHub poll.
        # The poll is gone, so the switch would promise a choice about nothing.
        desktop = (WEB / "desktop-integration.js").read_text(encoding="utf-8")
        for retired in ("automaticChecks", "check_for_updates", "api.github.com"):
            self.assertNotIn(retired, desktop)
        self.assertNotIn('name="auto-updates"', self.index)
        self.assertNotIn("updates.automaticChecks", self.module)

    def test_browser_mode_explains_rather_than_showing_broken_controls(self):
        surface = self.module[self.module.index("function renderAbout"):]
        self.assertIn("appInfo.mode === 'Browser'", surface)
        self.assertIn("settings-updates-browser-note", surface)
        for note in ("settings-updates-browser-note", "settings-data-browser-note"):
            self.assertIn(f'id="{note}"', self.index)

    def test_copied_app_info_carries_nothing_sensitive(self):
        block = _between(self.module, "function copyAppInfo", "\n    }")
        # Version and build only; every path, and the usage report's id, are
        # excluded by construction rather than by hoping they are absent.
        self.assertIn("label === 'Version'", block)
        for leaked in ("worlds_path", "data_path", "logs_path", "beta", "install_id",
                       "delta_access"):
            self.assertNotIn(leaked, block)

    def test_about_values_are_rendered_as_text_not_markup(self):
        block = _between(self.module, "function renderAbout", "function copyAppInfo")
        self.assertIn("detail.textContent = String(value)", block)
        self.assertNotIn("innerHTML", block)

    def test_the_privacy_statement_claims_no_request_and_the_code_makes_none(self):
        panel = self.index[self.index.index('data-settings-panel="data"'):]
        panel = panel[:panel.index("</section>")]
        # Usage and crash reports are off unless the author turns them on;
        # the panel says so, says what is in them, and still promises the
        # author's work never leaves.
        self.assertIn("stays on this computer", panel)
        self.assertIn("Send anonymous usage and crash reports", panel)
        self.assertIn("Off unless you turn it on", panel)
        self.assertIn("never leave it", panel)
        self.assertIn("no network", panel)
        self.assertNotIn("access code", panel)
        self.assertNotIn("Delta", panel)
        # A claim this strong is checked against the code, not trusted. The
        # daily update check was the last request CartoVox made on its own, so
        # every remaining call must address the loopback server it started
        # itself -- never a literal remote host.
        root = Path(__file__).resolve().parents[1]
        opened = []
        for module in sorted((root / "desktop").glob("*.py")):
            source = module.read_text(encoding="utf-8")
            self.assertNotIn("api.github.com", source)
            # The address can sit on the line after the call, so match the
            # argument text rather than the line the call opens on.
            opened += [(module.name, call) for call
                       in re.findall(r"urlopen\(\s*([^,)]+)", source)]
        self.assertTrue(opened, "expected the loopback health checks to exist")
        for name, argument in opened:
            if name == "usage_report.py":
                continue  # the one remote address, checked below
            self.assertIn(
                "url", argument,
                f"{name} opens an address that is not the local session:"
                f" {argument}")
        # The one remote address is the opt-in usage service, fixed per
        # build and reached only from its own module.
        remote = [path.relative_to(root).as_posix()
                  for path in sorted(root.glob("desktop/**/*.py"))
                  if not {"build", ".build", "dist"} & set(path.parts)
                  and re.search(r"urllib\.request\.urlopen\(\s*request", path.read_text(encoding="utf-8"))]
        self.assertEqual(remote, ["desktop/usage_report.py"])


if __name__ == "__main__":
    unittest.main()
