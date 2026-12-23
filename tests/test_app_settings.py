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
    "cartovox.tabletopLastScene.v1": (
        "tabletop.js", RETAIN,
        "the scene each campaign's table was last run on; resetting preferences must not lose the table in play"),
    "cartovox.workspaceTabs.v1": ("dashboard-shell.js", CLEAR, ""),
    "cartovox.worldPanelCollapsed": (
        "workspace-navigation.js", CLEAR, ""),
    "cartovox.mapClassesCollapsed": ("map-catalog.js", CLEAR, ""),
    "cartovox.mapDiscovery.v1": ("map-discovery.js", CLEAR, ""),
    "cartovox.mapTaskChoice.v1": ("map-tasks.js", CLEAR, ""),
    "cartovox.vectorMapChoices.v1": ("map-exports.js", CLEAR, ""),
    "cartovox.largeMapChoices.v1": ("large-map-export.js", CLEAR, ""),
    "cartovox.cityExportChoices.v1": ("city-export.js", CLEAR, ""),
    "cartovox.exportChoices.v1": ("map-export-guide.js", CLEAR, ""),
    "cartovox.canvasWheel.v1": ("cartovox-canvas.js", CLEAR, ""),
    "cartovox.cityLight.v1": ("city-view.js", CLEAR, ""),
    "cartovox.empire_sim.prefs.v1": ("empire-sim.js", CLEAR, ""),
    "cartovox.polyhedralMapChoices.v1": ("map-exports.js", CLEAR, ""),
    "cartovox.hexcrawlChoices.v1": ("map-exports.js", CLEAR, ""),
    "cartovox.advancedGroup.v1": ("advanced-settings.js", CLEAR, ""),
    "cartovox.generationOptions": (
        "create-generation-controls.js", CLEAR, ""),
    "cartovox.creationChecklist": ("creation-checklist.js", CLEAR, ""),
    "cartovox.createRoute": ("create-routing.js", CLEAR, ""),
    "cartovox.regionChoices.v1": ("region-create.js", CLEAR, ""),
    "cartovox.ringSystemDefaultView.v1": (
        "ring-system-view.js", CLEAR,
        "whether a ring system opens on the 3D System view by default (per world); a reset restores the default"),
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
        "whether the welcome has offered workspace interests "
        "(Put first). A preference reset is a request to be "
        "treated as a newcomer again, so the next welcome offers it again"),
    "cartovox.focusTourOffered.v1": (
        "first-run-tour.js", CLEAR,
        "whether the welcome has offered the one-minute tour for the "
        "workspace focus just chosen. A preference reset is a request to be "
        "treated as a newcomer again, so the next welcome offers it again"),
    "cartovox.tourSeenVersion.v1": (
        "first-run-tour.js", CLEAR,
        "which version's welcome tour has been dismissed. A preference reset "
        "is a request to be shown the introduction again"),
    "cartovox.whatsNewSeen.v1": (
        "first-run-tour.js", CLEAR,
        "which version's What's new tour has been shown, so the update card "
        "offers it once. A preference reset is a request to be shown the "
        "introduction again"),
    "cartovox.titleTipsOpen.v1": (
        "title-backdrop.js", CLEAR,
        "whether the title screen's tips were left open. A preference reset "
        "closes them again, as a first launch has them"),
    "cartovox.tutorialProgress.v1": (
        "guided-tutorial.js", CLEAR,
        "which guided tutorial is unfinished and the step it was closed on, "
        "for Help's Resume the tutorial. A preference reset is a request to be "
        "treated as a newcomer again, so the tutorials start from the top"),
    "cartovox.makeGuideProgress.v1": (
        "make-guides.js", RETAIN,
        "which Make guide steps were followed for each saved world; resetting "
        "preferences must not forget that work"),
    "cartovox.commandRecent.v1": ("atlas-command.js", CLEAR, ""),
    "cartovox.libraryView.v1": ("library.js", CLEAR, ""),
    "cartovox.compendium.v1:": (
        "compendium-reading.js", RETAIN,
        "Compendium reading state per world (recent pages, questions); no "
        "journal text, chapter text or answers; harmless and world-scoped"),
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
    "cartovox.submapLook": (
        "continent-maps.js", CLEAR,
        "a closer map's frame, name placement and biome tints; a preference, "
        "so a reset clears it"),
    "cartovox.mapGrid": ("map-extras.js", CLEAR, ""),
    "cartovox.panSmoothing": (
        "pan-smoothing.js", CLEAR,
        "what Auto measured of this computer's moving map frames (FK-10); a "
        "reset measures again"),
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
    "cartovox.cityInspectorOpen": (
        "city-builder.js", CLEAR,
        "whether the City builder's right-hand Inspector panel is shown; "
        "a reset restores the default"),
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
    "cartovox.compendiumMapsEra": (
        "compendium-maps.js", CLEAR, "whether the Compendium maps show the present or a past era; "
        "a view choice, not the author's work"),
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
    "cartovox.issueDraft.v1": (
        "title-screen.js", RETAIN, "Unsent issue text belongs to the author."),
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
    "cartovox:creature-unsaved": (
        "bestiary.js", RETAIN, "a creature being written, per world — authored work"),
    "cartovox:chronicle-unsaved": (
        "chronicle.js", RETAIN, "events and eras being written, per world and history — authored work"),
    "cartovox:family-unsaved": (
        "family-chart.js", RETAIN, "a relation being written, per world — authored work"),
    "cartovox:lore-entries-unsaved": (
        "lore-catalog.js", RETAIN, "a new lore entry being written, per world — authored work"),
    "cartovox:place-notes-unkept": (
        "place-canon.js", RETAIN, "notes on a place not kept yet, per world and place — authored work"),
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
    "cartovox.lastSubmap": ("continent-maps.js", "session only",
                            "the closer map last open in this window"),
    "cartovox.pendingSubmap": ("continent-maps.js", "session only",
                               "a Library card's closer map, opened once with its world"),
    "cartovox.titleScreenSeen": ("title-screen.js", "session only",
                                 "the title screen shows once per launch; a "
                                 "reload in the same window goes straight back "
                                 "to the app"),
    "cartovox.townsmith.v1": ("townsmith-library.js", "session only",
                              "a Town & Terrain map handed from the Library to "
                              "the city builder; city-builder.js reads and "
                              "removes it on open"),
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
                           "units": "imperial", "explanations": "always", "ringworldLoop": True},
            "workspace": {"startup": "create", "rememberWorkspaceTabs": False,
                          "surface": "essentials", "candidateResultsFolded": True,
                          "focus": "gm", "titleScreen": False,
                          "titleSounds": True, "sounds": False, "undoDepth": "deep",
                          "writingSave": "pause", "mapDetail": "sharpest", "frameRate": True,
                          "gpuMap": "off", "panSmoothing": "fast",
                          "customise": {"visibility": {"tool:btn-climate-lab": False},
                                        "pins": ["tool:btn-map-measure"],
                                        "firstViews": {"world": "atlas"}}},
            "defaults": {"vectorMap": {"style": "wall", "format": "pdf", "size": "custom",
                                       "pageUnit": "mm", "pageWidth": "600", "pageHeight": "900",
                                       "seaChartProjection": "waterman"},
                         "mapLook": {"map_style": "ink_wash", "shallows": "ripples"}},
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
                                  "units": "metric", "explanations": "folded", "ringworldLoop": True})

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
        self.assertEqual(result["dark"], "atlas-dark")
        self.assertEqual(result["light"], "atlas-light")
        self.assertEqual(result["unknownSystem"], "atlas-dark")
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
            "data-app-theme": "atlas-light",
            "data-theme-choice": "system",
            "data-ui-density": "compact",
            "data-text-scale": "1.1",
            "data-motion": "reduced",
            "data-unit-system": "imperial",
            "data-explanations": "folded",
        })
        self.assertEqual(result["scheme"], "light")
        self.assertEqual(result["color"], "#f6efdf")

    def test_delta_themes_stay_choosable_beside_the_atlas_default(self):
        # 1.0 makes Atlas the default; an author who chose Delta's look
        # (cartovox-dark / parchment-light) keeps it, and an id nobody
        # publishes reads back as the default.
        result = _run_settings("""
            process.stdout.write(JSON.stringify({
                delta: settings.rootAttributes(
                    { appearance: { theme: 'cartovox-dark' } }, { prefersDark: false })['data-app-theme'],
                deltaDay: settings.normalize(
                    { appearance: { theme: 'parchment-light' } }).appearance.theme,
                stale: settings.normalize(
                    { appearance: { theme: 'v1-midnight-dark' } }).appearance.theme,
                fresh: settings.defaults().appearance.theme,
                scheme: settings.colorScheme('atlas-light'),
                night: settings.colorScheme('atlas-dark'),
                order: settings.THEMES.slice(0, 3),
            }));
        """)
        self.assertEqual(result["delta"], "cartovox-dark")
        self.assertEqual(result["deltaDay"], "parchment-light")
        self.assertEqual(result["stale"], "system")
        self.assertEqual(result["fresh"], "system")
        self.assertEqual((result["scheme"], result["night"]), ("light", "dark"))
        self.assertEqual(result["order"], ["atlas-dark", "atlas-light", "system"])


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


class SettingsSurfaceTests(unittest.TestCase):
    """The dialog: a global utility, not a fifth author destination."""

    def setUp(self):
        self.index = workspace_markup(ROOT)
        self.module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.css = (WEB / "app-settings.css").read_text(encoding="utf-8")
        start = self.index.index('<aside id="app-settings"')
        self.dialog = self.index[start:self.index.index("</aside>", start)]


class WorkspaceAndCreationDefaultsTests(unittest.TestCase):
    """Phase 4: adapters, not second copies."""

    def setUp(self):
        self.index = workspace_markup(ROOT)
        self.module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.shell = (WEB / "dashboard-shell.js").read_text(encoding="utf-8")


class DataPrivacyAndSupportTests(unittest.TestCase):
    """Phase 5: one support panel, an honest browser mode, and a version."""

    def setUp(self):
        self.index = workspace_markup(ROOT)
        self.module = (WEB / "app-settings.js").read_text(encoding="utf-8")
        self.app = (WEB / "app.js").read_text(encoding="utf-8")
        self.studio = (ROOT / "studio.py").read_text(encoding="utf-8")


def _options(markup, select_id):
    """The values a <select> in the markup offers, in order."""
    start = markup.index(f'id="{select_id}"')
    body = markup[start:markup.index("</select>", start)]
    return re.findall(r'<option value="([^"]*)"', body)


def _named_options(markup, name):
    start = markup.index(f'<select name="{name}"')
    body = markup[start:markup.index("</select>", start)]
    return re.findall(r'<option value="([^"]*)"', body)


class YourDefaultsTests(unittest.TestCase):
    """M3: every saved default is a value the dialog it feeds offers."""

    def setUp(self):
        self.index = workspace_markup(ROOT)
        self.settings_markup = (WEB / "app-settings.html").read_text(encoding="utf-8")

    def test_the_allow_lists_are_the_dialogs_own_lists(self):
        from world.map_appearance import MAP_STYLES, SHALLOWS
        from world.presentation import BUTTERFLY_IDS
        groups = _run_settings("""
            process.stdout.write(JSON.stringify(settings.DEFAULT_GROUPS));
        """)
        vector = groups["vectorMap"]
        for key, select in (("style", "vector-map-style"), ("format", "vector-map-format"),
                            ("land", "vector-map-land"), ("size", "vector-map-size"),
                            ("colour", "vector-map-colour"), ("edges", "vector-map-edges"),
                            ("pageUnit", "vector-map-page-unit")):
            self.assertEqual(vector[key], _options(self.index, select), key)
        self.assertEqual(vector["seaChartProjection"], list(BUTTERFLY_IDS))
        self.assertEqual(groups["mapLook"]["map_style"], list(MAP_STYLES))
        self.assertEqual(groups["mapLook"]["shallows"], list(SHALLOWS))
        self.assertEqual(groups["mapLook"]["shallows"], _options(self.index, "map-shallows-select"))
        # Settings shows Create's projection control, not a copy with fewer.
        self.assertEqual(_named_options(self.settings_markup, "gen-map-projection"),
                         _options(self.index, "header-map-projection"))

    def test_every_saved_value_has_plain_words(self):
        result = _run_settings("""
            const missing = [];
            for (const [group, fields] of Object.entries(settings.DEFAULT_GROUPS)) {
              for (const [key, values] of Object.entries(fields)) {
                if (key === 'pageUnit') continue;
                const label = settings.DEFAULT_LABELS[`${group}.${key}`];
                if (!label) { missing.push(`${group}.${key}`); continue; }
                for (const value of values) if (!label[1][value]) missing.push(`${group}.${key}=${value}`);
              }
            }
            process.stdout.write(JSON.stringify(missing));
        """)
        self.assertEqual(result, [])

    def test_unknown_keys_and_values_are_dropped_and_good_ones_kept(self):
        result = _run_settings("""
            process.stdout.write(JSON.stringify([
              settings.normalize({ defaults: {
                vectorMap: { style: 'wall', format: 'tiff', size: 'custom', pageWidth: '24',
                             pageHeight: '99999', pageUnit: 'in', layers: ['ocean'] },
                mapLook: { map_style: 'dusk', shallows: 'neon', projection: 'robinson' },
                exports: { anything: true } } }).defaults,
              settings.normalize({ defaults: { vectorMap: { size: 'a1', pageWidth: '24',
                pageUnit: 'mm' } } }).defaults,
              settings.normalize({ defaults: 'everything' }).defaults,
              settings.normalize({ defaults: { mapLook: { map_style: 'nope' } } }).defaults,
            ]));
        """)
        full, sized, garbage, emptied = result
        self.assertEqual(full, {"vectorMap": {"style": "wall", "size": "custom",
                                              "pageUnit": "in", "pageWidth": "24"},
                                "mapLook": {"map_style": "dusk"}})
        # A custom sheet's sides and unit ride only with a custom sheet.
        self.assertEqual(sized, {"vectorMap": {"size": "a1"}})
        self.assertEqual(garbage, {})
        self.assertEqual(emptied, {}, "an emptied group must not linger")

    def test_the_rows_name_what_is_saved(self):
        rows = _run_settings("""
            process.stdout.write(JSON.stringify(settings.defaultRows({
              vectorMap: { format: 'pdf', size: 'custom', pageWidth: '600', pageHeight: '900',
                           pageUnit: 'mm', seaChartProjection: 'waterman' },
              mapLook: { shallows: 'ripples' } })));
        """)
        self.assertEqual(rows, [
            {"group": "vectorMap", "keys": ["format"], "label": "Vector map format",
             "value": "PDF, one page"},
            {"group": "vectorMap", "keys": ["size", "pageUnit", "pageWidth", "pageHeight"],
             "label": "Vector map sheet size", "value": "Custom poster size",
             "sheet": {"width": "600", "height": "900", "unit": "mm"}},
            {"group": "vectorMap", "keys": ["seaChartProjection"], "label": "Sea chart projection",
             "value": "Waterman butterfly"},
            {"group": "mapLook", "keys": ["shallows"], "label": "Shallows for new worlds",
             "value": "Ripple lines"},
        ])

    def test_restoring_the_block_resets_only_the_block(self):
        result = _run_settings("""
            const saved = new Map();
            const storage = { getItem: key => saved.get(key) ?? null,
              setItem: (key, value) => saved.set(key, value), removeItem: key => saved.delete(key) };
            const root = { setAttribute() {}, style: { removeProperty() {} } };
            const win = { localStorage: storage, document: { documentElement: root,
                querySelector: () => null }, matchMedia: null,
              dispatchEvent() {}, CustomEvent: function () {} };
            const controller = settings.install(win);
            controller.set({ appearance: { units: 'imperial' },
              defaults: { vectorMap: { format: 'pdf' }, mapLook: { map_style: 'dusk' } } });
            const before = controller.get().defaults;
            const after = controller.resetSection('defaults');
            const stored = JSON.parse(saved.get(settings.STORAGE_KEY));
            process.stdout.write(JSON.stringify({ before, defaults: after.defaults,
              units: after.appearance.units, stored: stored.defaults }));
        """)
        self.assertEqual(result["before"], {"vectorMap": {"format": "pdf"},
                                            "mapLook": {"map_style": "dusk"}})
        self.assertEqual(result["defaults"], {})
        self.assertEqual(result["stored"], {})
        self.assertEqual(result["units"], "imperial", "the block reset reached Appearance")

    def test_worlds_never_read_the_preferences(self):
        # Saved defaults only pre-fill choices in the browser; the server and
        # the simulation never see them, so worlds stay byte-identical.
        for folder in ("world", "studio_routes"):
            for path in (ROOT / folder).rglob("*.py"):
                text = path.read_text(encoding="utf-8")
                for word in ("appPreferences", "vectorMap", "mapLook", "seaChartProjection"):
                    self.assertNotIn(word, text, f"{path.name} reads {word}")


if __name__ == "__main__":
    unittest.main()
