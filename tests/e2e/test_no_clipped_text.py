"""No text in CartoVox is ever cut off.

The author (2026-10-02), on the build window's foot: "No text should ever be
cut off in our app in any buttons or options. Make the button a bit large,
or shorten text." A trailing "..." on a label reads as cut off too.

This journey opens every workspace and its main panels, menus and dialogs on
the fixture world -- at 1440 x 900, 1280 x 720 and 390 x 844, in the dark
theme, and the light theme on the surfaces whose type differs -- and asks
`clipped_text.js` for every button, option, tab, chip, label, menu item and
heading whose words do not all show. It fails with the list: viewport,
surface, selector, text and what is wrong. The 3D tools only a ringworld
or flat world offers (Explore in 3D, View the Arch) are measured on a
Sketch ring, with its card and Map appearance controls.

A real build's progress window and dock are not here: a build is minutes,
not seconds. The audit that produced this guard (Delta V5, 2026-10-02) ran
one at every viewport; `scan` is the same measurement it used.
"""

from __future__ import annotations

from tests.e2e.map_shell import open_world_export_formats
import os
import re
import shutil
from pathlib import Path
from typing import Callable
from unittest.mock import patch

from e2e.candidate_helpers import candidate_packet  # noqa: F401
from e2e.map_shell import show_tasks
import pytest

from clipped_text import CANDIDATES, USER_TEXT, format_rows, scan
from conftest import FIXTURE_ID


pytestmark = pytest.mark.e2e

THEME_KEY = "cartovox.appPreferences.v1"
#: The interface language the sweep reads in. German labels run longer than
#: the English ("Prüfen und neu simulieren"), so the guard is run in German
#: too: CARTOVOX_E2E_LANGUAGE=de. Controls are found by id, never by words.
LANGUAGE = os.environ.get("CARTOVOX_E2E_LANGUAGE", "en")
RELIEF = Path(__file__).resolve().parents[1] / "fixtures" / "images" / "world-relief.png"
SIZES = {"desktop": (1440, 900), "laptop": (1280, 720),
         "minimum": (960, 640), "compact": (390, 844)}


def _wait_for_rendered_controls(page) -> None:
    """Measure finished typography and reveals, never a timed guess at them."""
    page.wait_for_function("() => !document.fonts || document.fonts.status === 'loaded'",
                           timeout=15_000)
    page.evaluate("""async candidates => {
      const deadline = performance.now() + 15000;
      if (document.fonts) await document.fonts.ready;
      const visible = node => node.getClientRects().length
        && getComputedStyle(node).visibility !== 'hidden';
      let previous = null, stable = 0;
      while (stable < 2) {
        if (performance.now() >= deadline)
          throw Error('Controls did not finish rendering before the clipping scan');
        await new Promise(resolve => requestAnimationFrame(resolve));
        const busy = [...document.querySelectorAll('[aria-busy="true"]')].some(visible);
        const animating = document.getAnimations({subtree: true}).some(animation =>
          animation.playState === 'running'
            && Number.isFinite(animation.effect?.getComputedTiming().endTime));
        const measured = JSON.stringify([...document.querySelectorAll(candidates)]
          .filter(visible).map(node => {
            const box = node.getBoundingClientRect(), style = getComputedStyle(node);
            return [node.textContent, node.value, box.x, box.y, box.width, box.height,
              style.fontFamily, style.fontSize, style.lineHeight];
          }));
        stable = !busy && !animating && measured === previous ? stable + 1 : 0;
        previous = measured;
      }
    }""", CANDIDATES)


def _wait_for_saved_world(atlas_page) -> None:
    # Library cards can appear while the last world's startup requests are
    # still running. This sweep deliberately reloads between surfaces; wait
    # for restoration and the trailing atlas work before cutting that page
    # off. Keep genuine loading errors visible to the strict collectors.
    if atlas_page.page.evaluate("localStorage.getItem('fantasymap.activeWorldId')"):
        atlas_page.page.wait_for_function("""() =>
          document.querySelector('#active-world-title')?.textContent
            ?.includes('Meridian Test World')
          && ['world-dashboard', 'atlas-plate-list', 'atlas-style-list',
              'atlas-pack-list'].every(id =>
            document.getElementById(id)?.getAttribute('aria-busy') !== 'true')
        """, timeout=30_000)


class Sweep:
    """Visit surfaces, scan each, and keep every row (and every surface that
    could not be reached, which is a hole in the guarantee, not a pass)."""

    def __init__(self, atlas_page, theme: str):
        self.atlas = atlas_page
        self.page = atlas_page.page
        self.theme = theme
        self.rows: list[dict] = []
        self.allowed: list[dict] = []
        self.unreached: list[str] = []

    def scan(self, surface: str, also: str = "", *, frame=None) -> None:
        """`also`: selectors beyond the controls to measure here too (a
        3D view's help line, which is a paragraph over its picture)."""
        doc = frame or self.page
        _wait_for_rendered_controls(doc)
        for row in scan(doc, also):
            row.update(viewport=self.atlas.viewport["name"], theme=self.theme,
                       surface=surface)
            (self.allowed if row["userText"] else self.rows).append(row)

    def visit(self, surface: str, steps: Callable[[], None]) -> None:
        try:
            steps()
        except Exception as error:  # noqa: BLE001 - reported, not swallowed
            self.unreached.append(f"{surface}: {str(error).splitlines()[0][:160]}")
        finally:
            self.home()

    def home(self) -> None:
        self.page.keyboard.press("Escape")
        self.page.keyboard.press("Escape")
        _wait_for_saved_world(self.atlas)
        self.atlas.reload()

    # -- helpers ---------------------------------------------------------
    def click(self, selector: str) -> None:
        self.page.locator(selector).first.click()
        _wait_for_rendered_controls(self.page)

    def world(self) -> None:
        self.atlas.open_fixture_world()
        _wait_for_saved_world(self.atlas)
        self.atlas.wait_for_map_ready()

    def create(self) -> None:
        page = self.page
        self.atlas.open_workspace("create", "explorer")
        if page.locator("#create-start-question").is_visible():
            self.scan("create-start-question")
            page.locator('#create-start-choices [data-route-choice="generate"]').click()
            self.scan("create-purpose-question")
            page.locator('#create-start-choices [data-route-choice="writing"]').click()
        # A route chosen earlier in the sweep (Import/Draw) is remembered.
        segment = page.locator('.create-route-segment[data-create-segment="generate"]')
        if segment.is_visible() and segment.get_attribute("aria-pressed") != "true":
            segment.click()
        if not page.locator("#create-stage-describe").is_visible():
            page.locator("#create-step-describe").click()
        page.locator("#create-stage-describe").wait_for(state="visible")


#: Extra nodes the 1.3.1 surfaces put words in that the control scan
#: would otherwise skip: the refinement line, the renderer diagnostic,
#: Submaps row names, and the Lexicon rename badges.
REFINEMENT_TEXT = "#publication-strip span"
RENDERER_TEXT = "#settings-map-renderer"
SHEET_TEXT = ("#world-map-sheet h2, #world-map-sheet h3, #world-map-sheet button, "
              "#world-map-sheet strong, #world-map-sheet span")
LEXICON_RENAME_TEXT = (".lexicon-rename strong, .lexicon-rename-summary, "
                       ".lexicon-rename-old, .lexicon-rename-new, .lexicon-rename-badge")


def _scan_map_sheets(sweep: Sweep) -> None:
    """Submaps list, opened from the World task strip."""
    page = sweep.page
    show_tasks(page)
    sheet = page.locator("#world-map-sheet")
    with page.expect_response("**/api/worlds/*/continents"):
        page.locator("#world-task-rail #btn-submaps").click()
    sheet.wait_for(state="visible")
    page.wait_for_function("""() => {
      const content = document.querySelector('#world-map-sheet .map-sheet-content');
      return Boolean(content && content.childElementCount
        && content.textContent.trim());
    }""")
    sweep.scan("submaps-list", SHEET_TEXT)
    page.keyboard.press("Escape")
    sheet.wait_for(state="hidden")


def _refinement_strip(sweep: Sweep) -> None:
    """The Sketch-first strip: Refining to Full, Keep Sketch, and the
    longer Preparing line that shows before a percent arrives."""
    page = sweep.page
    progress = {"state": "complete", "refining": "full", "percent": 43}

    def status(_directory, action=None):
        return dict(progress)

    from world import publication_work
    with patch.object(publication_work, "status", status):
        # A world opened earlier in the sweep keeps its head, which had no
        # publication. Return to the Library and open again so the head
        # carries the refining status.
        page.evaluate("() => localStorage.removeItem('fantasymap.activeWorldId')")
        sweep.atlas.reload()
        sweep.world()
        strip = page.locator("#publication-strip")
        strip.wait_for(state="visible")
        page.locator("#publication-toggle").wait_for(state="visible")
        page.wait_for_function("""() => {
          const text = document.querySelector('#publication-strip span')?.textContent || '';
          return text.includes('43');
        }""")
        sweep.scan("refinement-strip", REFINEMENT_TEXT)
        progress["percent"] = 0
        page.wait_for_function("""() => {
          const text = document.querySelector('#publication-strip span')?.textContent || '';
          return Boolean(text) && !/\\d/.test(text);
        }""")
        sweep.scan("refinement-strip-preparing", REFINEMENT_TEXT)


def _lexicon_rename(sweep: Sweep) -> None:
    """Lexicon rename preview, with a generated name and an author-chosen one."""
    from test_lexicon_flow import WORLD_ID, _seed_author_choice, _seed_vahlen_names
    from compendium_helpers import open_compendium_section

    page = sweep.page
    world = sweep.atlas.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_names(world)
    _seed_author_choice(world)
    sweep.world()
    sweep.atlas.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")
    button = page.locator('[data-lexicon-action="rename-preview"]')
    button.wait_for(state="visible")
    sweep.scan("lexicon-rename-bar", LEXICON_RENAME_TEXT)
    button.click()
    page.locator("[data-lexicon-rename-panel]").wait_for(state="visible")
    sweep.scan("lexicon-rename-preview", LEXICON_RENAME_TEXT)


def _apply_language_theme(atlas_page, language: str, theme: str) -> None:
    _wait_for_saved_world(atlas_page)
    atlas_page.page.evaluate(
        """([key, language]) => {
          const prefs = JSON.parse(localStorage.getItem(key) || '{}');
          prefs.appearance = { ...(prefs.appearance || {}), language };
          localStorage.setItem(key, JSON.stringify(prefs));
        }""", [THEME_KEY, language])
    atlas_page.reload()
    atlas_page.page.wait_for_function(
        "language => document.documentElement.lang === language", arg=language)
    atlas_page.set_theme(theme)


def _sweep(atlas_page, theme: str, everything: bool) -> Sweep:
    page = atlas_page.page
    sweep = Sweep(atlas_page, theme)
    compact = atlas_page.viewport["name"] == "compact"

    def library():
        sweep.scan("library")
        # The World shapes card's menu: each shape's name and its line.
        page.locator('#library-new-world').click()
        page.locator("#home-start-shapes").click()
        page.locator("#home-shapes-menu").wait_for(state="visible")
        sweep.scan("library-world-shapes")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        hero = page.locator('#library-continue')
        title = 'The Drowned Principalities of the Long Southern Reach'
        hero.locator('h2').evaluate('(el, name) => el.textContent = name', title)
        sweep.scan('library-continue')
        hero.locator('[data-world-details]').click()
        panel = page.locator('#library-details')
        panel.locator('h2').evaluate('(el, name) => el.textContent = name', title)
        panel.locator('summary').click()
        sweep.scan('library-details')
        panel.locator('[data-close-details]').click()

    def settings():
        page.locator("[data-app-settings-launcher]:visible").first.click()
        dialog = page.locator("#app-settings")
        dialog.wait_for(state="visible")
        for section in dialog.locator("[data-settings-section]").evaluate_all(
                "nodes => nodes.map(node => node.dataset.settingsSection)"):
            dialog.locator(f'[data-settings-section="{section}"]').first.click()
            also = "#settings-map-renderer" if section == "performance" else ""
            sweep.scan(f"settings-{section}", also)
            if section == "performance":
                page.locator("#settings-gpu-map").wait_for(state="visible")
                sweep.scan("settings-performance-gpu", "#settings-map-renderer")

    def palette():
        page.keyboard.press("ControlOrMeta+k")
        page.locator(".cmdk:not([hidden])").first.wait_for()
        sweep.scan("palette")
        page.locator(".cmdk-input").fill("map")
        sweep.scan("palette-map")

    def create():
        sweep.create()
        sweep.scan("create-describe")
        for tab in ("story", "planet", "land", "peoples", "tongues",
                    "tectonics", "limits"):
            page.locator(f"#brief-tab-{tab}").click()
            sweep.scan(f"create-brief-{tab}")
        for step in ("candidates", "choose", "build"):
            button = page.locator(f"#create-step-{step}")
            if button.is_visible() and button.is_enabled():
                button.click()
                sweep.scan(f"create-{step}")

    def doors():
        sweep.create()
        page.locator('.create-route-segment[data-create-segment="own"]').click()
        page.locator("#create-doors .create-doors-cards").wait_for(state="visible")
        sweep.scan("create-import-or-draw")
        page.locator("#create-doors [data-open-tracing-drafts]").click()
        page.locator("#tracing-drafts-modal").wait_for(state="visible")
        sweep.scan("create-resume-tracing")

    def deep_time():
        atlas_page.open_workspace("create", "history")
        sweep.scan("deep-time")

    def world_map():
        sweep.world()
        sweep.scan("world-map")
        # Both dock menus are scanned with a hex grid on, the longest state
        # the map aids reach.
        page.evaluate("window.AtlasMapExtras?.instance?.setGrid('hex')")
        for menu in ("#map-view-menu", "#map-tools-menu"):
            page.locator(f"{menu} > summary").click()
            sweep.scan(f"world{menu.replace('#map', '')}")
            page.locator(f"{menu} > summary").click()
        page.locator("#btn-export-dropdown").click()
        page.locator("#export-dropdown-menu").wait_for(state="visible")
        sweep.scan("world-export-menu")
        page.keyboard.press("Escape")
        page.evaluate("window.AtlasMapExtras?.instance?.setGrid('off')")
        show_tasks(page)
        for task in ("world", "maps"):
            button = page.locator(f'.world-task-button[data-world-task="{task}"]').first
            button.click()
            sweep.scan(f"world-rail-{task}")
            if task == "maps":
                # Maps by question, open on its longest question.
                if not page.locator("#map-tasks").evaluate("el => el.open"):
                    page.locator("#map-tasks > summary").click()
                page.locator('[data-map-task="climate"]').click()
                sweep.scan("world-maps-by-question")
                # The search, opened from its button in the header.
                page.locator("#btn-map-search").click()
                sweep.scan("world-maps-search")
                page.keyboard.press("Escape")
            button.click()
        _scan_map_sheets(sweep)

    def exports():
        sweep.world()
        for control, modal in (("btn-dl-vector-map", "vector-map-modal"),
                               ("btn-dl-atlas-pdf", "atlas-pdf-modal"),
                               ("btn-dl-hexcrawl", "hexcrawl-modal"),
                               ("btn-dl-layer-zip", "import-export-page"),
                               ("btn-dl-print-stl", "print-stl-modal")):
            open_world_export_formats(page)
            page.locator(f"#{control}").click()
            page.locator(f"#{modal}").wait_for(state="visible")
            sweep.scan(f"export-{control}")
            page.keyboard.press("Escape")
            page.locator(f"#{modal}").wait_for(state="hidden")

    def tools():
        sweep.world()
        # A tool the open world has no use for is hidden, not offered: the
        # fixture is a globe, so a ring's or flat world's 3D tools
        # (flat-world-3d.js) stay out of its menu; _ring_sweep opens them
        # on a ring.
        ids = page.evaluate("""() => [...document.querySelectorAll(
            '#map-tools-menu .map-dock-tool-list button')]
            .filter(b => !b.hidden).map(b => b.id)
            .filter(id => id && id !== 'btn-open-voxels')""")
        # These Tools actions navigate to another tab instead of opening
        # a panel on the World map. Scan their destination before returning.
        destinations = {
            "btn-saved-child-maps": "#tab-region-project.active #region-project-library[open]",
            "btn-political-hierarchy": "#tab-dossier.active #le-provinces-realm",
        }
        for control in ids:
            try:
                atlas_page.open_world_tool(f"#{control}")
            except Exception:  # noqa: BLE001 - a panel left open; start clean
                sweep.home()
                sweep.world()
                atlas_page.open_world_tool(f"#{control}")
            if destination := destinations.get(control):
                page.locator(destination).wait_for(state="visible")
            sweep.scan(f"tool-{control}")
            if destination:
                atlas_page.open_workspace("world", "studio")
                atlas_page.wait_for_map_ready()
            else:
                page.keyboard.press("Escape")

    def nations():
        # The Nations panel (nations.js): a chosen nation's actions, the
        # painting strip and a new nation's form, besides its resting list.
        sweep.world()
        atlas_page.open_world_tool("#btn-nations")
        page.locator(".nations-row").first.wait_for(state="visible")
        page.locator(".nations-row-main").first.click()
        page.locator(".nations-row-actions").wait_for(state="visible")
        sweep.scan("nations-selected")
        page.locator('.nations-tools [data-nations-action="paint"]').click()
        page.locator(".nations-paint").wait_for(state="visible")
        sweep.scan("nations-paint")
        page.locator('[data-nations-action="shape"][data-shape="lasso"]').click()
        sweep.scan("nations-lasso")
        page.locator('.nations-paint [data-nations-action="cancel"]').click()
        page.evaluate("AtlasEditorBridge.nations.addAt(0, 30)")
        page.locator("#nations-new-name").wait_for(state="visible")
        page.fill("#nations-new-name", "The Long Shattered Highlands of the Western Reach")
        sweep.scan("nations-add")

    def world_facts():
        # World facts (world-facts.js): every section's tabs, headline
        # figures, table headers and Show on map / CSV buttons.
        sweep.world()
        atlas_page.open_world_tool("#btn-world-facts")
        page.locator('#world-facts-body [role="tab"]').first.wait_for(state="visible")
        for index, section in enumerate(page.locator('#world-facts-body [role="tab"]').all()):
            if index:
                section.click()
            sweep.scan(f"world-facts-{index}")

    def continents():
        # Continents (continent-maps.js): the fixture was made before
        # continent maps, so the drawer offers Update to this version; the
        # cards and the open map's bar are checked in
        # test_continent_map_flow.py, on a world that has continents.
        sweep.world()
        atlas_page.open_world_tool("#btn-continents")
        page.locator("#continents-body .continents-update, #continents-body .continent-card"
                     ).first.wait_for(state="visible")
        sweep.scan("continents")

    def coast_lab():
        # The Coast Lab (coast-lab.js): its modes, zoom buttons and overlay
        # picker, a cross-section, and Try settings' sliders, try-detail
        # choice and Tried column.
        sweep.world()
        atlas_page.open_world_tool("#btn-coast-lab")
        page.locator("#coast-lab-counts tbody tr").first.wait_for(state="visible")
        # On a phone the drawer is short and scrolls: the depth view sits
        # below its fold, where a click at its old place lands on the map.
        page.locator("#coast-lab-depth").scroll_into_view_if_needed()
        box = page.locator("#coast-lab-depth").bounding_box()
        page.mouse.click(box["x"] + box["width"] * (30 / 360), box["y"] + box["height"] * 0.5)
        page.locator("#coast-lab-section svg").wait_for(state="visible")
        sweep.scan("coast-lab")
        page.locator('[data-coast-mode="try"]').click()
        page.locator("#coast-lab-counts thead th").nth(3).wait_for(state="visible")
        sweep.scan("coast-lab-try")

    def inspector():
        # The cell inspector names the place beside its actions (Pin, Report
        # this place, ×); "Freshwater lake · la…" was cut there at every size.
        # The name is shown whole, even one as long as an author can give.
        sweep.world()
        page.evaluate("inspectMapCell(0, -90)")
        page.locator("#cell-inspector").wait_for(state="visible")
        page.locator("#cell-inspector-body .cell-loading").wait_for(state="detached")
        sweep.scan("cell-inspector")
        page.evaluate("""() => {
          document.getElementById('cell-inspector-title').textContent =
            'The Long Shattered Highlands of the Western Reach · land';
        }""")
        sweep.scan("cell-inspector-long-name")

    def sculptor():
        sweep.world()
        atlas_page.open_world_tool("#btn-open-sculptor")
        page.locator("#editor-toolbar[open]").wait_for(state="attached")
        sweep.scan("sculptor")
        # The River line tool's list: a staged line with a long name, its
        # state and its Edit points / Delete buttons.
        page.locator("#sculpt-tool-select").select_option("river-line")
        page.evaluate("""() => {
          window.mapEditor.recordOperation('feature_removals', {
            domain: 'hydrology', action: 'draw', feature_type: 'river',
            feature_name: 'The Long Winding Tributary of the Western Reach',
            points: [[10, 10], [11, 11]], lat: 10.5, lon: 10.5 });
          window.mapEditor.updateEditsBadge();
        }""")
        page.locator("#editor-river-line-list .river-line-item").first.wait_for(state="attached")
        sweep.scan("sculptor-river-line")
        page.evaluate("() => window.mapEditor.undo()")
        # Add island's Shape and Crisp edge (world/crisp_coasts.py), drawn as
        # a polygon with its sides, and a staged crisp ring in Edits.
        page.locator("#sculpt-tool-select").select_option("land")
        page.locator("#editor-island-shape").select_option("sided")
        page.locator("#editor-island-crisp").check()
        sweep.scan("sculptor-crisp-island")
        page.locator("#editor-island-shape").select_option("round")
        page.locator("#editor-island-crisp").uncheck()
        page.evaluate("""() => {
          window.mapEditor.recordOperation('elevation_nudges', {
            mode: 'island', shape: 'ring', inner_share: 0.5, crisp: true, lat: 10, lon: 10,
            radius_km: 400, delta_m: 1200, aspect: 1, bearing_deg: 0, irregularity: 0,
            label: 'island' });
          window.mapEditor.updateEditsBadge();
        }""")
        page.locator("#sculpt-open-edits").click()
        page.locator("#sculpt-pending-list li").first.wait_for(state="attached")
        sweep.scan("sculptor-crisp-island-edits")
        page.evaluate("() => window.mapEditor.undo()")
        page.locator("#sculpt-open-settings").click()
        # The Built island tool's height and name, and a staged island with
        # a long name, with its Move / Larger / Smaller buttons in Edits.
        page.locator("#sculpt-tool-select").select_option("built-island")
        sweep.scan("sculptor-built-island")
        page.evaluate("""() => {
          window.mapEditor.recordOperation('elevation_nudges',
            window.AtlasSculptPreview.builtIslandRecord(
              [{lat: 10, lon: 10}, {lat: 10, lon: 14}, {lat: 13, lon: 14}, {lat: 13, lon: 10}],
              {heightM: 6, name: 'The Great Harbour Mole of the Western Reach'}));
          window.mapEditor.updateEditsBadge();
        }""")
        page.locator("#sculpt-open-edits").click()
        page.locator('#sculpt-pending-list [data-built-action="move"]').first.wait_for(state="attached")
        sweep.scan("sculptor-built-island-edits")
        page.evaluate("() => window.mapEditor.undo()")
        # Move island: a staged move with its Adjust button in Edits.
        page.evaluate("""() => {
          window.mapEditor.recordOperation('elevation_nudges', {
            mode: 'island_move', source: {lat: 11, lon: 12}, target: {lat: -20, lon: 60},
            rotation_deg: 30, area_km2: 120000, lat: -20, lon: 60,
            polygon: [{lat: 10, lon: 10}, {lat: 10, lon: 14}, {lat: 13, lon: 14}, {lat: 13, lon: 10}]});
          window.mapEditor.updateEditsBadge();
        }""")
        page.locator('#sculpt-pending-list [data-island-move-action="adjust"]').first.wait_for(
            state="attached")
        sweep.scan("sculptor-move-island-edits")
        page.evaluate("() => window.mapEditor.undo()")
        page.locator("#sculpt-open-settings").click()
        page.locator("#sculpt-tool-select").select_option("move-island")
        sweep.scan("sculptor-move-island")
        # The Wall tool: its name, its kinds and what it does not change.
        page.locator("#sculpt-tool-select").select_option("wall")
        page.locator("#editor-wall-control").wait_for(state="visible")
        sweep.scan("sculptor-wall")
        # A brush finer than the world's cells: the limit line and its
        # Refine a child map here button.
        page.locator("#sculpt-tool-select").select_option("raise")
        page.wait_for_function("() => window.mapEditor.live?.ready === true")
        page.evaluate("""() => {
          window.mapEditor.pointerCoordinate = { lat: 10, lon: 10 };
          window.mapEditor.setBrushRadiusKm(10);
        }""")
        page.locator("#sculpt-ground-limit").wait_for(state="visible")
        sweep.scan("sculptor-ground-limit")

    def render():
        sweep.world()
        atlas_page.open_world_tool("#btn-open-render")
        page.locator("#render-studio[open]").wait_for(state="attached")
        sweep.scan("render-studio")

    def tab(workspace: str, tab_id: str):
        def steps():
            sweep.world()
            atlas_page.open_workspace(workspace, tab_id)
            sweep.scan(tab_id)
            for index, context in enumerate(
                    page.locator(f"#tab-{tab_id} [role=tab]").all()[:8]):
                if context.is_visible() and context.get_attribute("aria-selected") != "true":
                    context.click()
                    sweep.scan(f"{tab_id}-tab{index}")
        return steps

    def layout():
        sweep.world()
        page.evaluate("atlasLayout.open()")
        page.locator("#layout-drawer").wait_for(state="visible")
        sweep.scan("layout-drawer")

    def tour():
        # The welcome: a card on the title screen (1.0), before and after
        # the map is asked why. It is a newcomer's, so since 1a5bec3e5 it
        # steps aside over a Library with worlds: the Library answers empty
        # here, as it does on a first run.
        _wait_for_saved_world(atlas_page)
        opened = page.evaluate("""() => {
          const opened = localStorage.getItem('fantasymap.activeWorldId');
          localStorage.removeItem('fantasymap.activeWorldId');
          localStorage.removeItem('cartovox.tourSeenVersion.v1');
          sessionStorage.removeItem('cartovox.titleScreenSeen');
          return opened;
        }""")

        def no_worlds(route):
            response = route.fetch()
            body = response.json()
            body["worlds"] = []
            route.fulfill(response=response, json=body)

        listing = re.compile(r".*/api/worlds$")
        page.route(listing, no_worlds)
        try:
            # Not atlas_page.reload(): it waits for a world card the empty
            # Library does not show.
            atlas_page.failures.ignore_navigation_aborts = True
            try:
                page.reload(wait_until="domcontentloaded")
            finally:
                atlas_page.failures.ignore_navigation_aborts = False
            # The tour is opt-in even for a new Library.
            page.locator('[data-title-action="help"]').click()
            page.locator('[data-title-welcome-open]').click()
            page.locator("#title-welcome").wait_for(state="visible")
            sweep.scan("welcome")
            page.wait_for_function(
                "() => !document.querySelector('[data-tour-why-pick=\"dry\"]').disabled")
            page.locator('[data-tour-why-pick="dry"]').click()
            sweep.scan("welcome-asked")
            page.locator("#title-welcome-close").click()
            page.keyboard.press("Escape")
        finally:
            # Back to the author's Library and world for the next surface.
            page.unroute(listing)
            page.evaluate("""([version, opened]) => {
              localStorage.setItem('cartovox.tourSeenVersion.v1', version);
              if (opened) localStorage.setItem('fantasymap.activeWorldId', opened);
            }""", [atlas_page.server.version, opened])
            atlas_page.reload()

    def title_screen():
        # What CartoVox opens on: each item highlighted in turn, which is
        # when it shows the line saying what it opens.
        _wait_for_saved_world(atlas_page)
        page.evaluate("() => sessionStorage.removeItem('cartovox.titleScreenSeen')")
        atlas_page.reload()
        page.locator("#title-screen").wait_for(state="visible")
        page.wait_for_function("!document.getElementById('title-tip').hidden")
        items = page.locator("#title-screen .title-item:visible")
        for index in range(items.count()):
            items.nth(index).hover()
            sweep.scan(f"title-screen-{index}")
        page.keyboard.press("Escape")

    def map_review():
        # The map review's four pages, before and after the coastline is
        # confirmed, with a Köppen guide read onto its card.
        sweep.create()
        page.locator('.create-route-segment[data-create-segment="own"]').click()
        with page.expect_response("**/api/import-workshop/inspect", timeout=90_000):
            page.locator("#terrain-heightfield-file").set_input_files(str(RELIEF))
        page.wait_for_function(
            "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
        sweep.scan("create-map-coastline")
        for step in ("placement", "guides", "details"):
            atlas_page.open_create_step(step)
            sweep.scan(f"create-map-{step}")
        from tests.e2e.test_import_steps_flow import _choose_guide, _koppen_map
        atlas_page.open_create_step("guides")
        _choose_guide(page, "koppen", "zones.png", _koppen_map())
        sweep.scan("create-map-guides-read")
        atlas_page.open_create_step("review")
        page.locator("[data-confirm-import]").click()
        page.locator("[data-import-next]").wait_for(state="visible")
        sweep.scan("create-map-confirmed")
        # The Candidates step: seven steps on the bar, its head with Find,
        # Cards and the close, and what stays and what varies beside it.
        with page.expect_response("**/api/import-workshop/candidates", timeout=90_000):
            atlas_page.open_create_step("choices")
        page.locator("#import-choices-plan").wait_for(state="visible", timeout=90_000)
        sweep.scan("create-map-candidates")

    surfaces = [("title-screen", title_screen), ("library", library), ("settings", settings),
                ("create", create), ("import-or-draw", doors),
                ("map-review", map_review), ("world-map", world_map),
                ("refinement-strip", lambda: _refinement_strip(sweep))]
    if everything:
        surfaces += [
            ("palette", palette), ("deep-time", deep_time),
            ("exports", exports), ("tools", tools), ("nations", nations),
            ("world-facts", world_facts), ("continents", continents), ("coast-lab", coast_lab),
            ("inspector", inspector),
            ("sculptor", sculptor),
            ("render-studio", render),
            ("atlas", tab("world", "atlas")), ("travel", tab("world", "travel")),
            ("campaign", tab("world", "campaign")), ("scenes", tab("world", "scenes")),
            ("manuscript", tab("write", "manuscript")),
            ("compendium", tab("write", "dossier")),
            ("chronicle", tab("write", "chronicle")),
            ("discover", tab("discover", "discover")),
            ("layout", layout), ("tour", tour),
        ]
    # Seeded Vahlen names stay on the fixture for the rest of this test.
    surfaces.append(("lexicon-rename", lambda: _lexicon_rename(sweep)))
    for name, steps in surfaces:
        sweep.visit(name, steps)
    return sweep


#: Every select under a root set to its longest option, as a menu's widest
#: choice shows once picked. Set as a value, which fires no change: a 3D
#: view's Ground detail would otherwise load the ground again.
_LONGEST_OPTIONS = """root => {
  window.__clipChosen = [...document.querySelectorAll(`${root} select`)]
    .filter(select => select.options.length).map(select => {
      const was = select.value;
      const longest = [...select.options].reduce((a, b) =>
        b.textContent.trim().length > a.textContent.trim().length ? b : a);
      select.value = longest.value;
      return [select, was];
    });
}"""
_CHOSEN_BACK = """() => {
  for (const [select, was] of window.__clipChosen || []) select.value = was;
  delete window.__clipChosen;
}"""
#: The 3D view's paragraphs over its picture and in its panel: its key
#: help, its status and its notes.
FLY_TEXT = ("#flythrough-dialog .flythrough-help, #flythrough-dialog .flythrough-status, "
            "#flythrough-dialog .flythrough-note, #flythrough-dialog .flythrough-message")


def _ring_sweep(atlas_page, sweep: Sweep) -> None:
    """The 3D tools, which only a ringworld or flat world offers (the
    fixture is a globe, so `tools` above never sees them): Explore in 3D
    and View the Arch, the ring's card, its Map appearance controls and
    its Folded belt, and the place inspector's 3D row.

    A flat world's Explore in 3D is the same dialog (web/flythrough.js
    markup) less the Arch camera and plus the Season field, so that field
    is shown and measured here instead of building a second world. The
    ring is the Sketch ring test_ringworld_3d_flow.py builds, made once a
    session (e2e/prebuilt.py) and copied for each viewport."""
    from browser_helpers import show_flat_world_card
    from test_ringworld_3d_flow import WORLD_ID, _build_ring
    from world.manager import rebuild_index

    page = atlas_page.page
    compact = atlas_page.viewport["name"] == "compact"
    world_dir = _build_ring()

    def open_ring():
        atlas_page.reload()
        card = page.locator(
            f'#archive-grid button.card-media-open[data-world-id="{WORLD_ID}"]')
        card.wait_for(state="visible")
        card.click()
        page.wait_for_function("""id => state.activeWorldId === id
          && document.body.classList.contains('flat-world-open')
          && AtlasFlatWorld3d.instance.state().ring""", arg=WORLD_ID, timeout=240_000)
        atlas_page.wait_for_map_ready()

    def fly_ready():
        dialog = page.locator("#flythrough-dialog")
        dialog.wait_for(state="visible", timeout=60_000)
        # Its ground and picture are in (or it says why they are not:
        # WebGL refused is a message over the controls, which are still
        # measured).
        page.wait_for_function("""() => {
          const dialog = document.getElementById('flythrough-dialog');
          const part = name => dialog.querySelector(`[data-fly="${name}"]`);
          return (dialog.dataset.ready === 'true' && part('loading').hidden)
            || !part('message').hidden;
        }""", timeout=180_000)

    def fly_scan(name):
        # The panel scrolls: its foot (Video, Save this view as PNG) too.
        body = page.locator("#flythrough-dialog .flythrough-body")
        body.evaluate("node => { node.scrollTop = 0; }")
        sweep.scan(name, FLY_TEXT)
        body.evaluate("node => { node.scrollTop = node.scrollHeight; }")
        sweep.scan(f"{name}-foot", FLY_TEXT)
        body.evaluate("node => { node.scrollTop = 0; }")

    def fly_close():
        page.locator('#flythrough-dialog [data-fly="close"]').click()
        page.locator("#flythrough-dialog").wait_for(state="hidden")

    def explore():
        atlas_page.open_world_tool("#btn-flat-explore3d")
        fly_ready()
        fly_scan("tool-btn-flat-explore3d")
        # Every menu at its longest choice, with a flat world's Season.
        page.evaluate("""() => {
          const season = document.querySelector('#flythrough-dialog [data-fly="season"]');
          season.closest('label').hidden = false;
        }""")
        page.evaluate(_LONGEST_OPTIONS, "#flythrough-dialog")
        fly_scan("explore3d-longest-choices")
        page.evaluate(_CHOSEN_BACK)
        # A kept view's row: its name, Go and remove.
        page.locator('#flythrough-dialog [data-fly="keep"]').click()
        page.locator("#flythrough-dialog [data-fly-go]").first.wait_for(state="visible")
        fly_scan("explore3d-kept-view")
        fly_close()

    def arch():
        atlas_page.open_world_tool("#btn-ringworld-arch")
        fly_ready()
        fly_scan("tool-btn-ringworld-arch")
        fly_close()

    def ring_card():
        show_flat_world_card(page)
        sweep.scan("ringworld-card")
        card = page.locator("#flat-world-card")
        for details in ("#flat-world-night", "#ring-night-animation-export", "#flat-world-sculpt"):
            node = card.locator(details)
            if not node.is_visible():
                continue
            node.evaluate("node => { node.open = true; }")
            node.locator(":scope > summary").scroll_into_view_if_needed()
            page.evaluate(_LONGEST_OPTIONS, details)
            sweep.scan(f"ringworld-card-{details.lstrip('#')}")
            page.evaluate(_CHOSEN_BACK)
            node.evaluate("node => { node.open = false; }")
        if compact:
            # Put away again, so it does not cover the map for what follows.
            card.locator("#btn-close-flat-world").click()

    def appearance():
        page.locator("#map-view-menu > summary").click()
        page.locator("#ringworld-loop-control").scroll_into_view_if_needed()
        sweep.scan("ringworld-map-appearance")
        page.locator("#ringworld-folded-view").click()
        page.locator("#folded-belt").wait_for(state="visible")
        sweep.scan("ringworld-folded-belt")
        page.keyboard.press("Escape")
        page.locator("#folded-belt").wait_for(state="hidden")
        if page.locator("#map-view-menu").get_attribute("open") is not None:
            page.locator("#map-view-menu > summary").click()

    def inspector():
        # A tap on the map: the inspector's Explore in 3D / View the Arch row.
        image = page.locator("#active-map-img")
        box = image.bounding_box()
        frame = page.locator("#map-container").bounding_box()
        y = min(max(frame["y"] + frame["height"] / 2, box["y"] + 4), box["y"] + box["height"] - 4)
        image.dblclick(position={"x": box["width"] / 2, "y": y - box["y"]})
        page.locator("#btn-cell-arch").wait_for(state="visible")
        page.locator("#cell-inspector-body .cell-loading").wait_for(state="detached")
        sweep.scan("ringworld-cell-inspector")

    try:
        opened = False
        for name, steps in (("ringworld-explore3d", explore), ("ringworld-arch", arch),
                            ("ringworld-card", ring_card),
                            ("ringworld-map-appearance", appearance),
                            ("ringworld-inspector", inspector)):
            try:
                if not opened:
                    open_ring()
                    opened = True
                steps()
            except Exception as error:  # noqa: BLE001 - reported, not swallowed
                sweep.unreached.append(f"{name}: {str(error).splitlines()[0][:160]}")
                opened = False
    finally:
        # Back to the fixture for the light sweep, the ring gone.
        page.evaluate("id => localStorage.setItem('fantasymap.activeWorldId', id)", FIXTURE_ID)
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)
        rebuild_index()
        atlas_page.failures.ignore_navigation_aborts = True
        try:
            page.goto(atlas_page.server.url, wait_until="domcontentloaded")
        finally:
            atlas_page.failures.ignore_navigation_aborts = False
        page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
        atlas_page.wait_until_settled()
        _wait_for_saved_world(atlas_page)


def _set_theme(atlas_page, theme: str | None) -> None:
    _wait_for_saved_world(atlas_page)
    atlas_page.page.evaluate(
        """([key, theme, language]) => {
          const prefs = JSON.parse(localStorage.getItem(key) || '{}');
          prefs.appearance = { ...(prefs.appearance || {}), language,
                               ...(theme ? { theme } : {}) };
          localStorage.setItem(key, JSON.stringify(prefs));
        }""", [THEME_KEY, theme, LANGUAGE])
    atlas_page.reload()
    atlas_page.page.wait_for_function(
        "language => document.documentElement.lang === language", arg=LANGUAGE)


@pytest.mark.merge_on_demand
def test_no_button_option_or_label_is_cut_off(atlas_page):
    width, height = SIZES[atlas_page.viewport["name"]]
    atlas_page.page.set_viewport_size({"width": width, "height": height})
    atlas_page.viewport = {**atlas_page.viewport, "width": width, "height": height}
    if LANGUAGE != "en":
        _set_theme(atlas_page, None)
    dark = _sweep(atlas_page, "dark", everything=True)
    _ring_sweep(atlas_page, dark)
    _set_theme(atlas_page, "parchment-light")
    light = _sweep(atlas_page, "light", everything=False)

    rows = dark.rows + light.rows
    unreached = dark.unreached + light.unreached
    problems = []
    if rows:
        problems.append(
            f"{len(rows)} control(s) show cut-off text -- make the control "
            "room or shorten the words; never hide the overflow:\n"
            + format_rows(rows))
    if unreached:
        problems.append("Surfaces this journey could not reach (so could not "
                        "check):\n  " + "\n  ".join(unreached))
    _wait_for_saved_world(atlas_page)
    assert not problems, "\n\n".join(problems)
    # Deliberate shortening is only for the author's own words, and only
    # where the whole of them is a hover away.
    for row in dark.allowed + light.allowed:
        assert row["userText"] in USER_TEXT, row


@pytest.mark.viewports("desktop", "minimum",
                       reason="1.3.1 surfaces at 1440 x 900 and 960 x 640")
def test_1_3_1_surfaces_keep_their_words_in_german_and_polish(atlas_page):
    """Settings Performance, the refinement strip, Submaps and
    Lexicon rename preview, in the two longest languages, light and dark."""
    width, height = ((1440, 900) if atlas_page.viewport["name"] == "desktop"
                     else (960, 640))
    atlas_page.page.set_viewport_size({"width": width, "height": height})
    atlas_page.viewport = {**atlas_page.viewport, "width": width, "height": height}

    def settings_performance(sweep: Sweep) -> None:
        page = sweep.page
        page.locator("[data-app-settings-launcher]:visible").first.click()
        dialog = page.locator("#app-settings")
        dialog.wait_for(state="visible")
        dialog.locator('[data-settings-section="performance"]').click()
        page.locator("#settings-gpu-map").wait_for(state="visible")
        sweep.scan("settings-performance", RENDERER_TEXT)
        page.keyboard.press("Escape")
        sweep.world()
        page.locator("[data-app-settings-launcher]:visible").first.click()
        dialog.wait_for(state="visible")
        dialog.locator('[data-settings-section="performance"]').click()
        page.locator("#settings-gpu-map").wait_for(state="visible")
        sweep.scan("settings-performance-map-open", RENDERER_TEXT)

    def sheets(sweep: Sweep) -> None:
        sweep.world()
        sweep.scan("world-map")
        _scan_map_sheets(sweep)

    rows: list[dict] = []
    allowed: list[dict] = []
    unreached: list[str] = []
    for language in ("de", "pl"):
        for theme in ("dark", "light"):
            _apply_language_theme(atlas_page, language, theme)
            sweep = Sweep(atlas_page, f"{theme}-{language}")
            for name, steps in (
                    ("settings-performance", lambda sweep=sweep: settings_performance(sweep)),
                    ("refinement-strip", lambda sweep=sweep: _refinement_strip(sweep)),
                    ("map-sheets", lambda sweep=sweep: sheets(sweep)),
                    ("lexicon-rename", lambda sweep=sweep: _lexicon_rename(sweep))):
                sweep.visit(name, steps)
            rows.extend(sweep.rows)
            allowed.extend(sweep.allowed)
            unreached.extend(f"{language}/{theme}/{item}" for item in sweep.unreached)

    problems = []
    if rows:
        problems.append(
            f"{len(rows)} control(s) show cut-off text -- make the control "
            "room or shorten the words; never hide the overflow:\n"
            + format_rows(rows))
    if unreached:
        problems.append("Surfaces this journey could not reach (so could not "
                        "check):\n  " + "\n  ".join(unreached))
    assert not problems, "\n\n".join(problems)
    for row in allowed:
        assert row["userText"] in USER_TEXT, row


@pytest.mark.viewports('desktop', reason='the measurement does not depend on the window')
def test_the_scan_sees_cut_text_and_spares_whole_text(atlas_page):
    """The measurement itself: what it must catch, and what it must not."""
    page = atlas_page.page
    page.evaluate("""() => {
      const host = document.createElement('div');
      host.id = 'clip-probe';
      host.style.cssText = 'position:fixed;left:20px;top:20px;z-index:99999;'
        + 'display:grid;gap:8px;background:#000;padding:8px;width:600px';
      host.innerHTML = `
        <button id="probe-ellipsis" style="width:80px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Printable terrain or globe</button>
        <div style="width:90px;overflow:hidden"><button id="probe-cut" style="white-space:nowrap">Shape while it builds</button></div>
        <button id="probe-dots">Vector map…</button>
        <button id="probe-whole" style="width:200px">Vector map</button>
        <button id="probe-wraps" style="width:80px">Printable terrain or globe</button>
        <p aria-live="polite"><button id="probe-live">Saving…</button></p>
        <select id="probe-select" style="width:70px"><option>As the climate grows them</option></select>
        <select id="probe-select-wraps" style="width:90px;white-space:normal;height:auto;overflow-wrap:anywhere"><option>As the climate grows them</option></select>
        <div style="width:90px;overflow:hidden"><select id="probe-select-cut" style="width:200px"><option>Physical relief</option></select></div>
        <p id="probe-clamp" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;width:120px">One great continent, ancient and eroded, with a vast arid interior and a ring of wet coasts</p>
        <button id="probe-hidden-text" style="width:20px;overflow:hidden;text-indent:-999px">Why this route</button>`;
      document.body.appendChild(host);
    }""")
    found = {row["selector"]: row["problems"] for row in scan(page)
             if row["selector"].startswith("#probe")}
    assert "ellipsis" in found["#probe-ellipsis"]
    assert any("cut by" in problem for problem in found["#probe-cut"])
    assert "label ends in an ellipsis" in found["#probe-dots"]
    assert any(problem.startswith("shows") for problem in found["#probe-select"])
    assert any(problem.startswith("cut by") for problem in found["#probe-select-cut"])
    assert "line clamp" in found["#probe-clamp"]
    for whole in ("#probe-whole", "#probe-wraps", "#probe-select-wraps", "#probe-live", "#probe-hidden-text"):
        assert whole not in found, (whole, found.get(whole))
    page.evaluate("document.getElementById('clip-probe').remove()")


@pytest.mark.viewports('laptop', reason='the shortest window the sweep measures, at the largest text')
@pytest.mark.merge_on_demand
def test_delta_v16_surfaces_keep_their_words_at_the_largest_text(atlas_page):
    """Every surface Delta V16 added or changed, with App settings' text size
    at its largest (125%), in the 1280 x 720 window: nothing is cut off."""
    from test_axe_accessibility import V16_SURFACES, _open_v16
    from test_standalone_scene_flow import navigating
    page = atlas_page.page
    page.evaluate("() => atlasAppSettings.set({appearance: {textScale: 1.25}})")
    assert page.locator("html").get_attribute("data-text-scale") == "1.25"
    sweep = Sweep(atlas_page, "dark")
    try:
        for surface in V16_SURFACES:
            def steps(surface=surface):
                _open_v16(atlas_page, surface)
                sweep.scan(surface)
            if surface != "scene-room":
                sweep.visit(surface, steps)
                continue
            # Scene Studio is a page of its own: come back to the app after.
            try:
                steps()
            except Exception as error:  # noqa: BLE001 - reported, not swallowed
                sweep.unreached.append(f"{surface}: {str(error).splitlines()[0][:160]}")
            with navigating(atlas_page):
                page.goto(atlas_page.server.url)
            page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
    finally:
        page.evaluate("() => atlasAppSettings.set({appearance: {textScale: 1}})")
    problems = []
    if sweep.rows:
        problems.append(f"{len(sweep.rows)} control(s) show cut-off text at 125%:\n"
                        + format_rows(sweep.rows))
    if sweep.unreached:
        problems.append("Surfaces this journey could not reach:\n  " + "\n  ".join(sweep.unreached))
    assert not problems, "\n\n".join(problems)


class ReviewSweep(Sweep):
    """Read the translated desktop UI at 125%, including embedded tools."""

    def __init__(self, atlas_page, language):
        width, height = SIZES[atlas_page.viewport["name"]]
        page = atlas_page.page
        page.set_viewport_size({"width": width, "height": height})
        theme = "dark" if language == "de" else "light"
        super().__init__(atlas_page, f"{theme}-{language}")
        self.language = language
        atlas_page.set_theme(theme)
        page.evaluate("""language => atlasAppSettings.set({
            appearance: {language, textScale: 1.25, motion: 'reduced'}
        })""", language)

    def check(self, surface, ready, also="", *, frame=None):
        # The scanner intentionally skips controls outside the window.
        # Bring the named stop into view, including in scrollable drawers.
        doc = frame or self.page
        doc.locator(f'html[lang="{self.language}"][data-text-scale="1.25"]').wait_for(state="attached")
        target = doc.locator(ready).first
        target.wait_for(state="visible")
        target.scroll_into_view_if_needed()
        self.scan(surface, also, frame=frame)


@pytest.mark.viewports("desktop", "minimum", reason="Help, issue reporting and moved-world recovery")
@pytest.mark.parametrize("language", ("de", "pl"))
def test_ux_start_actions_and_locate(atlas_page, language):
    sweep = ReviewSweep(atlas_page, language)
    from tests.e2e.test_title_screen_flow import launch

    page = atlas_page.page

    page.evaluate("""() => {
        const id = 'world_relocated';
        localStorage.setItem('fantasymap.activeWorldId', id);
        localStorage.setItem('cartovox.titleWorld.v1', JSON.stringify({id, name:'South Reach'}));
    }""")
    launch(atlas_page, reduced=True)
    sweep.check("start", "[data-title-action=help]", ".title-item-label, .title-item-note")
    page.locator("[data-title-action=help]").click()
    sweep.check("start-help-discord", "[data-title-action=discord]", "#title-help p")
    page.locator("#title-report").click()
    sweep.check("start-issue", "#title-send", "#title-issue p")
    page.locator("#title-issue-close").click()
    page.locator("#title-help-close").click()
    page.locator("[data-title-action=continue]").click()
    sweep.check("start-locate", "#title-browse", "#title-missing p, #title-missing-name")
    assert not sweep.rows, format_rows(sweep.rows)


@pytest.mark.viewports("desktop", "minimum", reason="Write choosers, Library titles, details and release notes")
@pytest.mark.parametrize("language", ("de", "pl"))
def test_ux_write_choice_and_library(atlas_page, language):
    sweep = ReviewSweep(atlas_page, language)
    page = atlas_page.page
    page.locator(".workspace-btn[data-workspace=write]").click()
    page.locator(".write-welcome").wait_for()
    for tab in ("dossier", "manuscript", "chronicle"):
        page.locator(f'.tab-btn[data-tab="{tab}"]').click()
        sweep.check(f"write-{tab}", f"#tab-{tab}.active [data-write-open]",
                    ".write-recent strong, .write-welcome p")
    page.locator("[data-write-library]").click()
    page.locator("#tab-archive.active").wait_for()

    url = atlas_page.server.url.rstrip("/") + "/api/worlds"
    name = "The Drowned Principalities of the Long Southern Reach and the Hundred Harbours"

    # Three cards exercise the narrow columns. Keep the real world first so
    # Details and the release preview still go through the actual server.
    base = next(row for row in page.request.get(url).json()["worlds"]
                if row["id"] == FIXTURE_ID)
    worlds = [dict(base, name=name)]
    for i, title in enumerate(("Meridian", "North Reach")):
        worlds.append(dict(base, id=f"clip-{i}", name=title, updated_at=0, created_at=0))

    def fixture_assets(route):
        path = route.request.url.split("/api/worlds/", 1)[1].split("/", 1)[1]
        response = route.fetch(url=f"{atlas_page.server.url.rstrip('/')}/api/worlds/{FIXTURE_ID}/{path}")
        route.fulfill(response=response)

    page.route("**/api/worlds/clip-*/**", fixture_assets)
    page.route(url, lambda route: route.fulfill(json={"worlds": worlds}))
    atlas_page.reload()
    card = page.locator("#archive-grid article").filter(has_text=name).first
    page.locator("#archive-grid article").nth(2).wait_for()
    sweep.check("library-featured", "#library-continue-name", ".library-continue-when")
    sweep.check("library-grid", f".world-card:has([data-world-id={FIXTURE_ID}]) .card-title",
                ".card-activity")
    assert name in page.locator("#library-continue-name").inner_text()
    # The Studios menu is the one way into the studios (owner, 20 Dec).
    page.locator("#library-show-studios").click()
    sweep.check("library-studios", "#library-studios .library-studio-open",
                "#library-studios h4, #library-studios .btn, .library-studio-empty")
    page.keyboard.press("Escape")
    card.locator("[data-card-more]").click()
    card.locator(".card-more-menu [data-world-details]").click()
    sweep.check("library-details", "#library-detail-name", "#library-details dd")
    assert name in page.locator("#library-detail-name").inner_text()
    sweep.check("library-detail-facts", "#library-details .library-continue-facts", "#library-details dd")
    page.locator("#library-details [data-close-details]").click()
    card.locator("[data-card-more]").click()
    card.locator(".card-more-menu [data-ui-action=update-world-version]").click()
    page.locator("#version-update-notes summary").click()
    sweep.check("review-update", ".version-update-release", "#version-update-notes p, #version-update-notes li")
    page.keyboard.press("Escape")
    assert not sweep.rows, format_rows(sweep.rows)


@pytest.mark.viewports("desktop", "minimum", reason="Make's guides in the Library's type scale")
@pytest.mark.parametrize("language", ("de", "pl"))
def test_ux_make_guides(atlas_page, language):
    sweep = ReviewSweep(atlas_page, language)
    page = atlas_page.page
    page.locator("#make-open").click()
    for guide in ("region", "chapter", "artwork"):
        page.locator(f'[data-make-guide="{guide}"]').click()
        sweep.check(f"make-{guide}", "#make-heading",
                    "#make-guides h1, #make-guides p, .make-choice, .make-route, #make-steps h3, #make-steps .btn, #make-guides .btn-row .btn")
    assert not sweep.rows, format_rows(sweep.rows)


@pytest.mark.viewports("desktop", "minimum", reason="Follow the open world into Settings, Export, Campaign and Empire")
@pytest.mark.parametrize("language", ("de", "pl"))
def test_ux_settings_map_campaign_and_empire(atlas_page, language):
    sweep = ReviewSweep(atlas_page, language)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator("[data-app-settings-launcher]:visible").first.click()
    page.locator('[data-settings-section="customise"]').click()
    page.locator("#customise-search").fill("planet")
    sweep.check("settings-customise-search", '[data-customise-show="panel:world-planet"]',
                "#settings-panel-customise strong")
    page.locator('[data-settings-section="editing"]').click()
    sweep.check("settings-editing", "#settings-writing-save", "#settings-panel-editing small")
    page.locator('[data-settings-section="workspace"]').click()
    page.locator('input[name=startup][value=start]').check()
    sweep.check("settings-startup", "#startup-remembered", "#settings-panel-workspace small")
    page.keyboard.press("Escape")
    page.locator("#app-settings").wait_for(state="hidden")

    menu = page.locator("#map-view-menu")
    menu.locator("summary").first.click()
    page.locator("#btn-map-grid").click()
    if menu.get_attribute("open") is not None:
        menu.locator("summary").first.click()
    grid = page.locator("#map-viewport > .map-grid-card:not(.continent-grid)")
    grid.locator("button.map-grid-mode").first.click()
    grid.locator("select.map-grid-pick").first.select_option("1000")
    page.locator("#btn-export-dropdown").click()
    page.locator("#export-dropdown-menu .export-intent > summary").nth(4).wait_for()
    grid.wait_for(state="hidden")
    sweep.check("export-five-cards-and-grid", ".map-export-grid", ".export-intent summary span")
    rail = page.locator("#world-task-rail").bounding_box()
    folded = page.locator(".map-export-grid").bounding_box()
    assert folded["y"] >= rail["y"] + rail["height"] - 1, (rail, folded)
    sweep.check("export-last-card", "#export-intent-backup", ".export-intent summary span")
    open_world_export_formats(page)
    page.locator("#export-search").fill("geojson")
    sweep.check("export-search", "#geojson-features")
    page.keyboard.press("Escape")

    atlas_page.open_tab("campaign")
    page.locator("#campaign-player-summary").wait_for()
    if not page.locator("#campaign-tasks").is_visible():
        page.locator("#campaign-desk-toggle").click()
    for tab in ("prepare", "play", "share"):
        page.locator(f"#campaign-{tab}-tab").click()
        sweep.check(f"campaign-{tab}", f"#campaign-{tab}", "#campaign-player-summary")
    atlas_page.open_tab("studio")

    page.locator("#map-viewport").click(button="right")
    page.locator('[role=menuitem][data-i18n="Grow empires here"]').click()
    host = page.locator("#empire-frame")
    host.wait_for()
    frame = host.element_handle().content_frame()
    # The preceding region-loading message already contains the size in km.
    frame.locator("#status-line").filter(has_text=re.compile(r"^(Bereit|Gotowe):")).wait_for(timeout=60000)
    frame.locator("#btn-seed-cradles").click()
    frame.locator(".has-run .run-menu summary").click()
    frame.locator("#btn-reset").click()
    sweep.check("empire-confirmation", "#run-proceed", "#run-confirm p", frame=frame)
    frame.locator("#run-confirm [value=cancel]").click()
    assert not sweep.rows, format_rows(sweep.rows)


@pytest.mark.viewports("desktop", "minimum", reason="Compare and advanced brief layouts")
@pytest.mark.parametrize("language", ("de", "pl"))
def test_ux_planets_advanced_and_comparison(atlas_page, language, candidate_packet):
    sweep = ReviewSweep(atlas_page, language)
    page = atlas_page.page
    sweep.create()
    sweep.check("create-route", "#create-route-title", "#create-route-title")
    # A title squeezed into a one-letter column still passes a clipping
    # check, but pushes the entire brief below the sticky step bar.
    lines = page.locator("#create-route-title").evaluate(
        "el => el.offsetHeight / parseFloat(getComputedStyle(el).lineHeight)")
    assert 0 < lines <= 3.1, lines
    page.locator("#brief-tab-planet").click()
    sweep.check("planet-shortlist", "#planet-show-all", "#planet-pills strong")
    assert page.locator("#planet-pills button:visible").count() == 5
    page.locator("#brief-tab-advanced").click()
    radius = page.locator('#settings-body [data-setting="radius_km"]')
    radius.press("ArrowUp")
    radius.press("Tab")
    page.locator("#brief-tab-land").click()
    page.locator("#brief-tab-advanced").click()
    sweep.check("advanced-changed-only", "#settings-changed-only:checked", "#settings-body .dirty small")
    assert radius.is_visible()
    page.route("**/api/search", lambda route: route.fulfill(json=candidate_packet))
    page.locator("#create-step-candidates").click()
    page.locator("#btn-roll-batch").click()
    cards = page.locator("#seed-grid .candidate-card")
    cards.nth(11).wait_for()
    for index in (0, 5):
        cards.nth(index).locator(".compare-choice").click()
    page.locator("#btn-open-compare").click()
    sweep.check("candidate-comparison", "#compare-grid thead th[scope=col]", "#compare-grid td")
    assert not sweep.rows, format_rows(sweep.rows)


@pytest.mark.viewports("desktop", "minimum", reason="Standalone headers, advanced city options and GM projection")
@pytest.mark.parametrize("language", ("de", "pl"))
def test_ux_city_scene_and_tabletop(atlas_page, language):
    sweep = ReviewSweep(atlas_page, language)
    from test_standalone_scene_flow import navigating
    from world import scene_projects

    page = atlas_page.page

    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip("/") + "/city-builder.html")
    sweep.check("city-header", "#city-quick-close")
    page.locator("#city-quick-close").click()
    page.locator("#city-expert summary").click()
    sweep.check("city-fine-tune", "#city-farming", "#city-expert small")

    scene = scene_projects.create("Moonlit arena")["id"]
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip("/") + "/scene-studio.html?scene=" + scene)
    sweep.check("scene-header", "#scene-open-tabletop", "#scene-editor header strong")
    with navigating(atlas_page):
        page.locator("#scene-open-tabletop").click()
    sweep.check("tabletop-gm-thumbnail", '#tabletop-monitor[data-state=blank] canvas',
                "#tabletop-name, #tabletop-save-state, #tabletop-monitor-state")
    assert page.locator("#tabletop-to-vision").is_visible()
    assert not sweep.rows, format_rows(sweep.rows)


@pytest.mark.viewports("minimum", reason="the shortest supported window at the largest text")
def test_render_studio_keeps_room_to_work_at_the_minimum_window_in_german(atlas_page):
    """960 x 640, German, 125% text: Render Studio's documents, history and
    tabs took the whole column and left each task 0 px, cutting Undo, Redo
    and the documents heading at its foot (20 Dec). The column scrolls and
    every task keeps room; nothing in it is cut off."""
    sweep = ReviewSweep(atlas_page, "de")
    page = atlas_page.page
    page.set_viewport_size({"width": 960, "height": 640})
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-open-render")
    page.locator("#render-studio[open]").wait_for(state="attached")
    for task in ("look", "layers", "artwork", "export"):
        page.locator(f"#render-task-{task}").click()
        room = page.locator(f"#render-task-view-{task}").evaluate(
            "el => el.getBoundingClientRect().height")
        assert room >= 150, (task, room)
        sweep.check(f"render-{task}", f"#render-task-{task}")
    page.locator(".render-document-details > summary").click()
    sweep.check("render-documents", ".render-document-details > summary")
    assert not sweep.rows, format_rows(sweep.rows)


@pytest.mark.viewports("desktop", "minimum", reason="the Render Studio header at 1440 x 900 and 960 x 640")
@pytest.mark.parametrize("language", ("en", "de"))
def test_render_studio_badge_fits_each_of_its_words(atlas_page, language):
    """The badge reads "whole-world layered export" while the plan loads,
    then the resolution; the sweep caught the first spilling 4 px past its
    168 px box at 960 x 640 (20 Dec). Each of its texts, in the narrowest
    header the panel gives it, stays inside the badge at 125% text."""
    sweep = ReviewSweep(atlas_page, language)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-open-render")
    page.locator("#render-studio[open]").wait_for(state="attached")
    say = "key => globalThis.AtlasInterfaceLanguage?.t?.(key) ?? key"
    texts = [page.evaluate(say, "whole-world layered export"),
             page.evaluate(say, "standalone scene"), "16384×8192"]
    for width in (None, 300):
        for text in texts:
            page.evaluate("""([text, width]) => {
              const badge = document.getElementById('render-studio-badge');
              badge.parentElement.style.width = width ? `${width}px` : '';
              badge.textContent = text;
            }""", [text, width])
            sweep.check(f"render-badge-{width or 'panel'}", "#render-studio-badge",
                        "#render-studio-badge")
    page.evaluate("document.getElementById('render-studio-badge').parentElement.style.width = ''")
    assert not sweep.rows, format_rows(sweep.rows)


@pytest.mark.viewports("desktop", "minimum", reason="the split card at 1440 x 900 and 960 x 640")
def test_split_view_menu_shows_every_map_name_whole_in_german(atlas_page):
    """The second-map menu shrank to 162 px and cut "Köppen climate
    classific..." (20 Dec); its card and map names stayed English in German.
    Every map name, chosen, shows whole, in the reader's language."""
    sweep = ReviewSweep(atlas_page, "de")
    page = atlas_page.page
    atlas_page.open_fixture_world()
    menu = page.locator("#map-view-menu")
    if menu.get_attribute("open") is None:
        menu.locator("summary").first.click()
    page.locator("#btn-map-split").click()
    if menu.get_attribute("open") is not None:
        menu.locator("summary").first.click()
    pick = page.locator("select.map-split-pick")
    pick.wait_for(state="visible")
    card = page.locator(".map-split-labels")
    assert "Vergleichen mit" in card.inner_text()
    assert page.locator('[data-split-mode="stack"]').inner_text() == "Überlagern"
    names = pick.evaluate("s => [...s.options].map(o => o.textContent)")
    assert "Physisches Relief" in names or "Biome" in names, names
    longest = pick.evaluate("""s => [...s.options].reduce((a, o) =>
      o.textContent.length > a.textContent.length ? o : a).value""")
    pick.select_option(longest)
    sweep.check("split-longest", "select.map-split-pick")
    assert not sweep.rows, format_rows(sweep.rows)
