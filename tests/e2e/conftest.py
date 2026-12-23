"""Isolated real-browser fixtures for CartoVox.

The ordinary unit suite collects these tests but skips them unless
``ATLAS_E2E=1``.  That keeps a browser download out of normal development and
release dependencies while giving CI one explicit, reproducible browser job.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit

import pytest


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
#: Each session's disposable library (see atlas_server); out/ is ignored.
E2E_DATA_PARENT = REPOSITORY_ROOT / "out" / "e2e-data"
TESTS_ROOT = REPOSITORY_ROOT / "tests"
if str(TESTS_ROOT) not in sys.path:
    sys.path.insert(0, str(TESTS_ROOT))

# Pytest imports nested conftests under the short module name ``conftest``.
# Re-export the source helpers expected by older suites so collecting E2E and
# unit tests together cannot make collection order change the available API.
from source_helpers import code_between, strip_comments  # noqa: E402,F401

E2E_ENABLED = os.environ.get("ATLAS_E2E") == "1"
#: The saved world every journey starts from, reset before each one.
FIXTURE_ID = "world_professionalization"
FIXTURE_NAME = "Meridian Test World"
#: Every world id the harness has built this session (_build_saved_fixture).
_BUILT_FIXTURES: set[str] = {FIXTURE_ID}
VIEWPORTS = (
    {"name": "desktop", "width": 1440, "height": 1000},
    {"name": "laptop", "width": 1280, "height": 720},
    # The smallest supported desktop window. Every ordinary journey runs it;
    # the 390 x 844 phone layout (compact) is opt-in with CVX_PHONE=1.
    {"name": "minimum", "width": 960, "height": 640},
    {"name": "compact", "width": 390, "height": 844},
    # A 2560 x 1440 screen: the layout grows with it rather than leaving a
    # laptop column in the middle (tests/e2e/selection.py runs it only
    # where a journey names it).
    {"name": "wide", "width": 2560, "height": 1440},
)


#: Journey files read once each to see whether they build a world.
_BUILDS_A_WORLD: dict[str, bool] = {}


def _build_group(item: pytest.Item) -> str | None:
    """The shard group of a journey whose file builds a real world.

    Its journeys go to one shard together, so the file's world is built
    once there and copied for the rest (tests/e2e/prebuilt.py).
    """
    path = str(getattr(item, "path", "") or item.fspath)
    if path not in _BUILDS_A_WORLD:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError:
            text = ""
        _BUILDS_A_WORLD[path] = "prebuilt" in text or "_build_world" in text
    return path if _BUILDS_A_WORLD[path] else None


# Balance the selected group after pytest has applied its -m expression.
@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config,
                                  items: list[pytest.Item]) -> None:
    """Make the browser suite opt-in, and divisible across CI jobs."""
    from e2e.selection import rotate_viewports, rotation_seed, select_viewports
    from e2e.viewport_classes import is_layout

    select_viewports(items)
    if E2E_ENABLED:
        # A logic journey runs at one of its layouts per run, in rotation
        # (tests/e2e/viewport_classes.py); unset, every layout runs.
        dropped = rotate_viewports(items, rotation_seed(), is_layout)
        if dropped:
            gone = set(map(id, dropped))
            config.hook.pytest_deselected(items=dropped)
            items[:] = [item for item in items if id(item) not in gone]
    for item in items:
        if (item.get_closest_marker('capacity')
                and os.environ.get('CARTOVOX_LARGE_REBUILD_TEST') != '1'):
            item.add_marker(pytest.mark.skip(reason='set CARTOVOX_LARGE_REBUILD_TEST=1 for large-data workflows'))
    if not E2E_ENABLED:
        reason = "set ATLAS_E2E=1 to run the real-browser suite"
        skip = pytest.mark.skip(reason=reason)
        for item in items:
            if item.get_closest_marker("e2e"):
                item.add_marker(skip)
        return

    # One job cannot finish eight hundred journeys inside a runner's patience,
    # so CI runs several and each keeps its own share. Every job collects the
    # whole suite and divides it the same way, which is what makes the shares
    # add back up to exactly the suite.
    from e2e.shard import ISOLATED, _isolated, selection

    browser = [item for item in items if item.get_closest_marker("e2e")]
    groups = {item.nodeid: group for item in browser
              if (group := _build_group(item)) is not None}
    mine = selection([item.nodeid for item in browser], groups=groups)
    if mine is None:
        return
    keep = set(mine)
    items[:] = [item for item in items
                if not item.get_closest_marker("e2e") or item.nodeid in keep]
    # A shard that holds the tests which must stand alone runs them first,
    # before any other journey has touched its library (tests/e2e/shard.py).
    items.sort(key=lambda item: not _isolated(item.nodeid, ISOLATED))


def pytest_terminal_summary(terminalreporter) -> None:
    """Say how many journey worlds this run built and how many it copied."""
    prebuilt = sys.modules.get("e2e.prebuilt")
    if E2E_ENABLED and prebuilt is not None and any(prebuilt.COUNTS.values()):
        terminalreporter.write_line(
            f"journey worlds: {prebuilt.COUNTS['built']} built, "
            f"{prebuilt.COUNTS['copied']} copied (tests/e2e/prebuilt.py)")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]):
    """Expose the call outcome to fixture teardown for failure-only artifacts."""
    outcome = yield
    report = outcome.get_result()
    setattr(item, f"rep_{report.when}", report)


@dataclass
class AtlasServer:
    url: str
    data_root: Path
    world_dir: Path
    logs: list[str]
    #: The release the first-run tour offers itself for. Every fresh browser
    #: context is a first run, so without it the tour opens a modal over the
    #: journey each test is trying to drive.
    version: str = ""
    request_lifecycle: Any = None


#: Mark individual loopback reads in the browser fixture so two requests
#: against the same endpoint cannot excuse each other's network failure.
OPEN_READ_HEADER = "x-cvx-e2e-open-read"
WATCH_OPEN_ABORTS = """
    () => {
      const fetch = window.fetch;
      const worldReads = new RegExp('^/api/worlds/[^/]+'
        + '(/(maps|travel/places|lore-map|regions|campaigns|regional-projects|historical-map))?$');
      window.fetch = function (input, init) {
        if (!init?.signal || typeof input !== 'string' || location.protocol !== 'http:') {
          return fetch.call(this, input, init);
        }
        const url = new URL(input, location.href);
        const method = (init.method || 'GET').toUpperCase();
        const worldRead = method === 'GET' && worldReads.test(url.pathname);
        const settingsRead = method === 'POST' && url.pathname === '/api/config';
        if (url.origin !== location.origin || !(worldRead || settingsRead)) {
          return fetch.call(this, input, init);
        }
        const ticket = crypto.randomUUID();
        const headers = new Headers(init.headers);
        headers.set('x-cvx-e2e-open-read', ticket);
        const signal = init.signal;
        signal.addEventListener('abort', () => {
          if (signal.reason?.name === 'AbortError' && signal.reason.message === 'World open superseded') {
            window.__cvxReportOpenAbort(ticket, method, url.href).catch(() => {});
          }
        }, { once: true });
        return fetch.call(this, input, { ...init, headers });
      };
    }
"""


@dataclass
class BrowserFailures:
    console_errors: list[str] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)
    request_failures: list[str] = field(default_factory=list)
    dialogs: list[str] = field(default_factory=list)
    ignore_navigation_aborts: bool = False
    superseded_reads: set[tuple[str, str, str]] = field(default_factory=set)
    tagged_aborts: list[tuple[str, str, str, str]] = field(default_factory=list)

    def report_superseded_read(self, ticket: str, method: str, url: str) -> None:
        if method == "GET" or (method == "POST" and urlsplit(url).path == "/api/config"):
            self.superseded_reads.add((ticket, method, url))

    def messages(self) -> list[str]:
        rows: list[str] = []
        rows.extend(f"console: {value}" for value in self.console_errors)
        rows.extend(f"page: {value}" for value in self.page_errors)
        rows.extend(f"request: {value}" for value in self.request_failures)
        canceled = self.superseded_reads.copy()
        for ticket, method, url, detail in self.tagged_aborts:
            key = ticket, method, url
            if key in canceled:
                canceled.remove(key)
            else:
                rows.append(f"request: {method} {url}: {detail}")
        rows.extend(f"dialog: {value}" for value in self.dialogs)
        return rows


@dataclass
class AtlasBrowserPage:
    page: Any
    context: Any
    viewport: dict[str, Any]
    server: AtlasServer
    failures: BrowserFailures
    # Set by as_newcomer: the Library is answered empty from then on.
    newcomer: bool = False

    def set_theme(self, theme: str) -> None:
        """Use canonical preference values and verify the applied theme."""
        chosen = {'dark': 'atlas-dark', 'light': 'atlas-light'}[theme]
        self.page.evaluate('theme=>atlasAppSettings.set({appearance:{theme}})', chosen)
        actual = self.page.locator('html').get_attribute('data-app-theme')
        assert actual == chosen, f'Requested {chosen}; browser applied {actual}'

    def open_fixture_world(self, *, map_timeout: float | None = None) -> None:
        # Found by the world's id, which is neither words (the button's name
        # follows the interface language) nor unique to it: any world can be
        # called "Meridian Test World", and a copy of the fixture is.
        card = self.page.locator(
            f'#archive-grid button.card-media-open[data-world-id="{FIXTURE_ID}"]')
        card.wait_for(state="visible")
        card.click()
        self.page.locator("#tab-studio.active").wait_for(state="visible")
        self.page.wait_for_function(
            "id => state.activeWorldId === id", arg=FIXTURE_ID)
        self.page.locator("#active-world-badge").wait_for(state="hidden")
        self.page.locator("#world-dashboard .eyebrow[data-active-revision='r0001']").wait_for(
            state="attached")
        # Opening is complete only once the initial raster and viewport tiles
        # finish. Tests can then author or change workspaces without racing old
        # canonical reads. Strict error collectors remain active throughout.
        self.wait_for_map_ready(timeout=map_timeout)

    def wait_for_map_ready(self, *, timeout: float | None = None) -> None:
        """Finish the selected picture and queued automatic detail reads."""
        self.page.wait_for_function("""() => {
          const image = document.getElementById('active-map-img');
          return image?.complete && image.naturalWidth > 0
            && image.getAttribute('aria-busy') !== 'true'
            && document.getElementById('map-viewport')?.getAttribute('aria-busy') !== 'true'
            && !state.mapDetailPending && !state.mapDetailDebounceTimer;
        }""", timeout=timeout)

    #: The map instruments the World shell moves into the dock's Tools menu.
    #: They are still the same buttons with the same ids -- the shell adopts
    #: the originals rather than making copies -- but they are behind a menu
    #: now, so a test that clicks one where it used to live clicks nothing.
    #: Kept beside `world-workspace.js`'s own list, which a test compares
    #: this against so the two cannot drift apart unnoticed.
    DOCK_TOOLS = (
        "btn-map-measure", "btn-lore-overlay", "btn-deposits", "btn-climate-explain",
        "btn-region-lens", "btn-atlas-rectangle", "btn-saved-child-maps", "btn-add-hotspot",
        "btn-report-map", "btn-turn-world",
        "btn-open-voxels", "btn-open-render",
        "btn-climate-lab", "btn-weather-year", "btn-director-audit",
        "btn-erosion-lab", "btn-planet-advisor", "btn-nations", "btn-political-hierarchy",
        "btn-world-facts", "btn-coast-lab", "btn-cataclysm-lab", "btn-ruin-home", "btn-contagion-map", "btn-day-night", "btn-continents", "btn-regions",
        "btn-name-forge", "btn-trade-flows", "world-sketch-toggle", "btn-vector-editor",
        "btn-flat-explore3d", "btn-ringworld-arch", "btn-slope-detail",
        # Map aids' Tools tiles (owner, 20 Dec; world-workspace.js TOOL_AIDS).
        "btn-tool-compare", "btn-tool-time-strip", "btn-tool-detail-preview",
    )

    def open_world_tool(self, selector: str):
        """Reach a map instrument the way an author does.

        The World shell keeps these behind the dock's Tools menu. Clicking
        the button where it used to sit is not a shortcut to the same thing;
        it is a click on a hidden element, which is why a fifth of the
        browser suite timed out after the shell shipped.
        """
        name = selector.lstrip("#")
        button = self.page.locator(f"#{name}")
        if not button.is_visible():
            assert name in self.DOCK_TOOLS, (
                f"#{name} is not visible and the dock does not own it, so "
                "this is a real fault rather than a moved control")
            self.page.locator("#map-tools-menu > summary").click()
            button.wait_for(state="visible")
        button.click()
        return button

    def show_map_tasks(self):
        from e2e.map_shell import show_tasks
        show_tasks(self.page)

    def open_world_panel(self):
        """Open the World drawer, where the dashboard and its actions live.

        The map-first shell opens on the map with this drawer collapsed, so
        everything on the dashboard -- checkpoints, revisions, the brief --
        is present but not reachable until an author asks for it.
        """
        layout = self.page.locator("#tab-studio .studio-layout")
        if "world-panel-collapsed" in (layout.get_attribute("class") or ""):
            self.show_map_tasks()
            self.page.locator(
                '.world-task-button[data-world-task="world"]').click()
        self.page.locator("#world-context-panel").wait_for(state="visible")
        return self.page.locator("#world-dashboard")

    def open_map_library(self):
        """Open the Maps drawer that holds the map library.

        Its own toggle is inside the drawer, so a test that reaches for the
        toggle when the drawer is shut is reaching for something as hidden as
        the thing it wants to reveal. The rail button is the way in.
        """
        library = self.page.locator("#generated-map-library")
        if "is-panel-collapsed" in (library.get_attribute("class") or ""):
            self.show_map_tasks()
            self.page.locator(
                '.world-task-button[data-world-task="maps"]').click()
        library.wait_for(state="visible")
        return library

    def select_map_group(self, group_id: str, before_settle=None) -> None:
        """Settle the group's first map, optionally inspecting its pending state."""
        self.page.locator(f'[data-map-group="{group_id}"]').click()
        if before_settle is not None:
            before_settle()
        self.page.wait_for_function("""() => {
          const image = document.getElementById('active-map-img');
          return image?.complete && image.naturalWidth && !state.mapDetailPending;
        }""")

    def open_chronicle_context(self, name: str):
        """Reach one of the Chronicle panel's three contexts.

        The panel reads first: Read holds the year's events and the border
        tracer, Edit the event and era editors and the line of history, Run
        history the run, its pins and its health. A control in a context that
        is not shown is still in the page but hidden, and clicking it where it
        used to sit is a 30-second timeout, not a broken feature.
        """
        self.page.locator(f"#chronicle-context-{name}").click()
        section = self.page.locator(f"#chronicle-{name}")
        section.wait_for(state="visible")
        return section

    def open_chronicle_era_editor(self):
        """Select the era being read, which opens its editor in Edit."""
        self.open_chronicle_context("read")
        self.page.locator("#chronicle-edit-era").click()
        self.page.locator("#chronicle-era-block").wait_for(state="visible")

    def open_chronicle_event_editor(self):
        """Edit's Event side: a new event, or the one already selected."""
        self.open_chronicle_context("edit")
        self.page.locator("#chronicle-edit-focus-event").click()
        self.page.locator("#chronicle-event-block").wait_for(state="visible")

    def open_campaign_exports(self) -> None:
        if not self.page.locator('#campaign-player-exports').is_visible():
            self.page.locator('#campaign-share-tab').click()
        menu = self.page.locator('#campaign-player-exports')
        if menu.get_attribute('open') is None:
            menu.locator(':scope > summary').click()

    def open_workspace(self, name: str, tab_id: str) -> None:
        self.page.locator(
            f'.workspace-btn[data-workspace="{name}"]').click()
        # Primary workspaces deliberately resume their last contextual tab.
        # Journey helpers request an exact surface, so route there after the
        # resume behaviour has had its turn.
        target = self.page.locator(f"#tab-{tab_id}")
        if "active" not in (target.get_attribute("class") or "").split():
            self.page.locator(f'.tab-btn[data-tab="{tab_id}"]').click()
        self.page.locator(f"#tab-{tab_id}.active").wait_for(state="visible")

    #: Create shows one step's stage at a time (Delta V5): the stage each
    #: step bar button opens. Import/Draw's steps before Build share a stage:
    #: step 1 shows the two doors, steps 2-5 the map review's pages (its
    #: coastline, the planet, guide layers, details).
    CREATE_STAGES = {
        "describe": "#create-stage-describe",
        "candidates": "#tab-explorer .candidate-stage",
        "build": "#create-stage-build",
        "map": "#create-doors .create-doors-cards",
        "review": '#import-workshop .import-page[data-import-page="review"]',
        "placement": '#import-workshop .import-page[data-import-page="placement"]',
        "guides": '#import-workshop .import-page[data-import-page="guides"]',
        "details": '#import-workshop .import-page[data-import-page="details"]',
        "choices": "#create-stage-choices",
        "own-build": "#create-stage-build",
    }

    def open_create_step(self, step: str) -> None:
        """Open a Create step from the step bar and wait for its stage."""
        self.page.locator(f"#create-step-{step}").click()
        self.page.locator(self.CREATE_STAGES[step]).wait_for(state="visible")

    def open_tab(self, tab_id: str) -> None:
        self.page.locator(f'.tab-btn[data-tab="{tab_id}"]').click()
        self.page.locator(f"#tab-{tab_id}.active").wait_for(state="visible")

    def open_fixture_journey_setup(self) -> None:
        """Open the planning controls after the fixture's suggested journey arrives."""
        self.open_workspace('world', 'travel')
        self.page.locator('#travel-route-overlay .travel-route-line').first.wait_for(state='attached')
        solve = self.page.locator('#travel-solve')
        if not solve.is_visible():
            self.page.locator('#travel-setup-toggle').click()
        solve.wait_for(state='visible')

    def world_dir_now(self) -> Path:
        """The open world's folder as it is now.

        Renaming a world moves its folder to follow its name
        (world/world_move.py), so a journey that renames the fixture reads
        its files from where the page says the world now is.
        """
        world_id = self.page.evaluate("() => state.activeWorldId")
        return self.server.data_root / "worlds" / str(world_id)

    def finish_label_refresh(self, timeout: float = 60.0) -> None:
        """Wait for the atlas lettering redraw that a name save starts.

        A save that changes a name marks the saved maps stale, and the page
        answers by redrawing the named sheets as a background job
        (lore-editor.js, atlas-browser.js). The journey that saved owns that
        job: one that ends while the redraw runs leaves it drawing over the
        fixture the next journey has just rebuilt, and that journey's
        library reset refuses to start (isolated_library). The saved
        manifest is the record of an owed redraw -- stale from the save
        until a redraw lands -- so this waits for it to clear and for the
        job registry to go quiet. That also covers the moment between the
        save's answer and the redraw's request. Then the page itself: a
        finished redraw reloads the world into the open editors, and a
        journey that carries on before that reload lands races it.
        """
        from browser_helpers import wait_until
        from world.jobs import REGISTRY
        from world.manifest import load_manifest

        seen = {}

        def redrawn():
            world_dir = self.world_dir_now()
            seen["health"] = (load_manifest(str(world_dir)) or {}).get("health") or {}
            with REGISTRY.lock:
                seen["active"] = [key for key, job in REGISTRY.jobs.items()
                                  if job.get("status") in ("running", "queued")]
            return not seen["health"].get("maps_stale") and not seen["active"]

        wait_until(redrawn, lambda: (
            "The atlas labels' redraw after the name save "
            f"(maps_stale={seen['health'].get('maps_stale')!r}, "
            f"active jobs={seen['active']})"), timeout=timeout)
        self.page.wait_for_function("""() => !state.isGenerating
          && state.activeWorldData?.manifest?.health?.maps_stale !== true""",
                                    timeout=timeout * 1000)

    def reload(self, *, wait_for_settled: bool = True) -> None:
        """Reload deliberately without treating superseded fetches as faults."""
        self.failures.ignore_navigation_aborts = True
        try:
            self.page.reload(wait_until="domcontentloaded")
        finally:
            self.failures.ignore_navigation_aborts = False
        if self.newcomer:
            self.page.locator('#tab-archive[data-library-state="ready"]').wait_for(
                state="attached")
        else:
            self.page.locator("#archive-grid article.world-card").first.wait_for(
                state="visible")
        if wait_for_settled:
            self.wait_until_settled()

    def as_newcomer(self) -> None:
        """From the next load on, open as someone who never ran CartoVox:
        the Library lists no worlds and no welcome has been seen.

        The newcomer's welcome steps aside for anyone with saved worlds
        (1.0.2, UI audit 3.5), and every journey's Library holds the
        fixture world. Its list is answered empty instead; nothing on disk
        is deleted."""
        self.newcomer = True
        self.page.route("**/api/worlds",
                        lambda route: route.fulfill(json={"worlds": []}))
        self.page.evaluate(
            "() => localStorage.removeItem('cartovox.tourSeenVersion.v1')")

    def wait_until_settled(self) -> None:
        """Wait for atlas:ready: the Library, the world a reload reopens
        and Create's restored sheet have all landed."""
        self.page.wait_for_function("window.__cartovoxSettled === true", timeout=30_000)

    def leave(self) -> None:
        """Leave the app for a page of the server's that runs none of it,
        before a journey deletes a world the page may still be reading (the
        Library reopens the last world; its reads then answer 404 and 409
        as its folder goes). Nothing the old page started is a fault."""
        self.failures.ignore_navigation_aborts = True
        self.page.goto(f"{self.server.url}api/app-info")


def _remove_fixture_tree(fixture_path: Path) -> None:
    """Delete the saved fixture, allowing for the server still writing to it.

    The previous journey's page is gone but the server it talked to is not:
    a request already in flight can still land a file inside this directory
    while `rmtree` is part-way through walking it, and the directory it was
    about to remove is then no longer empty. Under six parallel shards that
    lost the race often enough to fail a run that had nothing wrong with it
    -- `OSError: [Errno 66] Directory not empty` at *setup*, so the journey
    reported as an error without ever having started.

    Retrying is the whole fix. Whatever landed is written in milliseconds and
    the next attempt sweeps it up.
    """
    from browser_helpers import wait_until

    def removed():
        shutil.rmtree(fixture_path)
        return True

    try:
        wait_until(removed, f"Removing {fixture_path}", timeout=0.5,
                   ignore=(OSError,), interval=0.1)
    except AssertionError:
        shutil.rmtree(fixture_path)  # the last try says why it fails


def _remove_moved_fixtures(worlds: Path) -> None:
    """A journey that renamed a harness world moved its folder with the name
    (world/world_move.py); the next journey starts from the fixture alone.

    Every world the harness has built counts, not only the Meridian fixture:
    a journey's own fixture (a province world, a recovery world) renamed and
    moved is left behind by teardown code that removes it by its old id, and
    the Library then shows a stranger in every later journey.
    """
    if not worlds.is_dir():
        return
    for folder in worlds.iterdir():
        if folder.name.startswith(".") or not folder.is_dir():
            continue
        try:
            manifest = json.loads((folder / "world.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if _BUILT_FIXTURES.intersection(manifest.get("former_ids") or []):
            _remove_fixture_tree(folder)
    (worlds / ".moved.json").unlink(missing_ok=True)


def _fixture_world(data_root: Path) -> Path:
    fixture_path = data_root / "worlds" / FIXTURE_ID
    _remove_moved_fixtures(data_root / "worlds")
    if fixture_path.exists():
        _remove_fixture_tree(fixture_path)
    return _build_saved_fixture(
        FIXTURE_ID, FIXTURE_NAME, "Browser fixture baseline")


def _build_saved_fixture(world_id: str, display_name: str,
                         revision_label: str) -> Path:
    from professionalization_world import build_professionalization_world
    from world.manifest import read_json, record_revision, update_manifest
    from world.manager import rebuild_index
    from world.paths import worlds_root

    _BUILT_FIXTURES.add(world_id)
    world_dir = build_professionalization_world(
        worlds_root(), world_id=world_id, name=display_name)
    if display_name != FIXTURE_NAME:
        update_manifest(str(world_dir), {
            "tags": ["fixture", "browser-recovery"],
            "notes": "Disposable recovery-path browser fixture.",
        })
    config = read_json(str(world_dir / "world_config.json"), {})
    record_revision(
        str(world_dir), kind="generate", label=revision_label,
        resolved_config=config,
    )
    rebuild_index()
    from atlas_helpers import stamp_atlas
    stamp_atlas(world_dir)
    # A finished build issues its collection card (world/job_runners.py);
    # the Library listing only reads cards.
    from world.world_collection import ensure
    ensure(world_dir)
    return world_dir


@pytest.fixture
def _recovery_world(atlas_server: AtlasServer, isolated_library) -> Iterator[None]:
    """Own the recovery world before the browser opens and after it closes."""
    from world.manager import rebuild_index
    from world.trash import delete_trash_entry, list_trash

    world_id = "world_recovery_fixture"
    world_path = atlas_server.data_root / "worlds" / world_id

    def remove_recovery_state() -> None:
        # A disconnected browser can still have a request finishing on the
        # server. Drain it before touching the world, its trash or the index.
        with atlas_server.request_lifecycle.quiesce():
            if world_path.exists():
                _remove_fixture_tree(world_path)
            for entry in list_trash():
                if entry.get("world_id") == world_id:
                    delete_trash_entry(entry["entry_id"])
            rebuild_index()

    remove_recovery_state()
    try:
        _build_saved_fixture(world_id, "Recovery Test World", "Recovery fixture baseline")
        yield
    finally:
        remove_recovery_state()


@pytest.fixture
def recovery_page(_recovery_world, atlas_page: AtlasBrowserPage) -> AtlasBrowserPage:
    """Run recovery controls on a world that outlives the page's diagnostics."""
    atlas_page.reload()
    return atlas_page


@pytest.fixture(scope="session")
def atlas_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[AtlasServer]:
    """Serve one disposable CartoVox library on an ephemeral loopback port."""
    if not E2E_ENABLED:
        pytest.skip("set ATLAS_E2E=1 to run the real-browser suite")

    # The library sits on the drive that holds the checkout, as an author's
    # worlds sit on a real drive. The importer's source limit is a share of
    # the free space where the worlds are (world/import_limits.py); a
    # memory-backed /tmp (tmpfs, ~16 GB on the Linux box) gave a 68 MB limit
    # and refused the 81 MB map of the large-trace journey before any trace.
    E2E_DATA_PARENT.mkdir(parents=True, exist_ok=True)
    data_root = Path(tempfile.mkdtemp(prefix="atlas-e2e-data-",
                                      dir=E2E_DATA_PARENT))
    from e2e import prebuilt
    # Journey worlds built once this session wait here (tests/e2e/prebuilt.py).
    prebuilt.CACHE = tmp_path_factory.mktemp("atlas-e2e-prebuilt")
    from e2e.library_state import OWNER
    (data_root / OWNER).write_text(str(data_root.resolve()))
    matplotlib_root = tmp_path_factory.mktemp("atlas-e2e-matplotlib")
    prior_data = os.environ.get("CARTOVOX_DATA_DIR")
    prior_matplotlib = os.environ.get("MPLCONFIGDIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(data_root)
    os.environ["MPLCONFIGDIR"] = str(matplotlib_root)
    # As the app does, the World map's tiles are drawn on worker processes
    # (world/map_tile_pool.py): two a shard, beside the other shards.
    prior_map_workers = os.environ.get("CARTOVOX_MAP_WORKERS")
    os.environ.setdefault("CARTOVOX_MAP_WORKERS", "2")

    import studio

    logs: list[str] = []
    log_lock = threading.Lock()
    original_log_message = studio.StudioHandler.log_message

    def capture_log(_handler: Any, format_string: str, *args: Any) -> None:
        with log_lock:
            logs.append(format_string % args)

    studio.StudioHandler.log_message = capture_log
    server = None
    thread = None
    try:
        world_dir = _fixture_world(data_root)
        server, port = studio.create_server(port=0, host="127.0.0.1")
        # As the app does when it starts (studio.run_server): the map stack
        # and Matplotlib's font cache (a fresh MPLCONFIGDIR builds one, 8 s)
        # are imported before the first journey, not inside its first
        # request, where an edit holding the project's documents waited on
        # the import and every other save in those seconds was refused (409).
        studio.warm_map_stack().join()
        studio.start_map_tile_pool()
        from http_request_lifecycle import RequestLifecycle
        request_lifecycle = RequestLifecycle().install(server)
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name="atlas-e2e-server",
            daemon=True,
        )
        thread.start()
        # Match the bound address and the desktop shell. localhost may choose
        # IPv6, where this IPv4 server is not listening; an ephemeral client
        # port collision can then connect back to the browser's own socket.
        url = f"http://{server.server_address[0]}:{port}/"
        from browser_helpers import wait_until

        def answers():
            with urllib.request.urlopen(url, timeout=1) as response:
                return response.status == 200

        wait_until(answers, "The CartoVox test server's start", timeout=10,
                   ignore=(OSError,))
        version = ""
        try:
            with urllib.request.urlopen(f"{url}api/app-info", timeout=2) as info:
                version = str(json.loads(info.read()).get("version") or "")
        except (OSError, ValueError):
            # A tour that cannot be pre-dismissed is a visible modal, not a
            # silent failure: the journeys say so plainly when they fail.
            version = ""
        yield AtlasServer(
            url=url, data_root=data_root, world_dir=world_dir, logs=logs,
            version=version, request_lifecycle=request_lifecycle)
    finally:
        # A hundred megabytes a world, a few worlds a shard: not kept.
        shutil.rmtree(prebuilt.CACHE, ignore_errors=True)
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        from world import map_tile_pool
        if map_tile_pool.active() is not None:
            map_tile_pool.active().close()
            map_tile_pool._POOL = None
        shutil.rmtree(data_root, ignore_errors=True)
        if prior_map_workers is None:
            os.environ.pop("CARTOVOX_MAP_WORKERS", None)
        else:
            os.environ["CARTOVOX_MAP_WORKERS"] = prior_map_workers
        studio.StudioHandler.log_message = original_log_message
        if prior_data is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = prior_data
        if prior_matplotlib is None:
            os.environ.pop("MPLCONFIGDIR", None)
        else:
            os.environ["MPLCONFIGDIR"] = prior_matplotlib


@pytest.fixture(scope="session")
def browser_engine(playwright_browser) -> Iterator[Any]:
    """Share the root browser runtime without opening a nested sync loop."""
    if not E2E_ENABLED:
        pytest.skip("set ATLAS_E2E=1 to run the real-browser suite")
    yield playwright_browser


@pytest.fixture(params=VIEWPORTS, ids=lambda value: value["name"])
def viewport(request: pytest.FixtureRequest) -> dict[str, Any]:
    return dict(request.param)


def _artifact_directory(request: pytest.FixtureRequest,
                        viewport: dict[str, Any]) -> Path:
    configured = os.environ.get("ATLAS_E2E_ARTIFACTS")
    root = Path(configured) if configured else (
        REPOSITORY_ROOT / "out" / "test-artifacts" / "e2e")
    safe_node = re.sub(r"[^a-zA-Z0-9_.-]+", "-", request.node.nodeid)
    return root / f"{safe_node}-{viewport['name']}"


def _write_failure_artifacts(session: AtlasBrowserPage,
                             directory: Path, server_log_start: int) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    try:
        session.page.screenshot(
            path=str(directory / "page.png"), full_page=True)
    except Exception as error:  # pragma: no cover - only a diagnostic fallback
        (directory / "screenshot-error.txt").write_text(
            str(error), encoding="utf-8")
    try:
        (directory / "page.html").write_text(
            session.page.content(), encoding="utf-8")
    except Exception as error:  # pragma: no cover - only a diagnostic fallback
        (directory / "dom-error.txt").write_text(str(error), encoding="utf-8")
    (directory / "browser-failures.json").write_text(
        json.dumps(session.failures.messages(), indent=2) + "\n",
        encoding="utf-8",
    )
    (directory / "server.log").write_text(
        "\n".join(session.server.logs[server_log_start:]) + "\n",
        encoding="utf-8",
    )


def _active_jobs() -> list[str]:
    from world.jobs import REGISTRY
    with REGISTRY.lock:
        return [key for key, job in REGISTRY.jobs.items()
                if job.get('status') in ('running', 'queued')]


def _stop_active_jobs(timeout: float = 180.0) -> list[str]:
    """Cancel every running or queued build and wait for each to stop.

    Returns the jobs that were active. A job that protects a world mid-commit
    refuses the cancel and is waited out instead. Raises if one is still
    running at the deadline: the next library reset would delete its folder
    from under it.
    """
    from browser_helpers import wait_until
    from world.jobs import REGISTRY
    active = _active_jobs()
    for key in active:
        REGISTRY.request_cancel(key)
    wait_until(lambda: not _active_jobs(),
               lambda: f'Stopping the leftover jobs {_active_jobs()}',
               timeout=timeout, interval=0.25)
    return active


@pytest.fixture
def isolated_library(atlas_server):
    """One owned filesystem baseline per journey, including non-world data.

    Custom journey fixtures run after this autouse boundary. A journey that
    ends with a build still running fails in its own teardown, and the build
    is cancelled there, so the leak is reported once, against the journey
    that made it, and the journeys after it still run.
    """
    from e2e.library_state import drain_library_writers, reset_library
    from world.jobs import REGISTRY
    # Nothing should be left by now (each journey's teardown stops its own),
    # but a module fixture's build would otherwise be deleted mid-write.
    with atlas_server.request_lifecycle.quiesce():
        # A handler accepted before quiescence can still start a job.
        leftover = _stop_active_jobs()
        drain_library_writers()
        with REGISTRY.lock:
            if any(job.get('status') in ('running', 'queued')
                   for job in REGISTRY.jobs.values()):
                raise AssertionError('A job started while the library was quiescent')
            REGISTRY.jobs.clear()
            REGISTRY.aliases.clear()
            REGISTRY._checkpoints.clear()
        reset_library(atlas_server.data_root)
        _fixture_world(atlas_server.data_root)
    if leftover:
        raise AssertionError(
            f'Jobs were running before this journey began (cancelled): {leftover}')
    yield
    # A build-size preview is a synchronous HTTP request. Closing Chromium
    # cannot stop its terrain calculation. Give it the same bounded drain
    # as a build job before the next journey can replace the library.
    with atlas_server.request_lifecycle.quiesce(timeout=180):
        leaked = _stop_active_jobs()
        drain_library_writers()
    if leaked:
        pytest.fail(f'This journey left active jobs (cancelled them): {leaked}',
                    pytrace=False)


@pytest.fixture(autouse=True)
def _journey_library(isolated_library):
    """Order library reset before every function-scoped journey fixture."""


@pytest.fixture
def atlas_page(
    browser_engine: Any,
    atlas_server: AtlasServer,
    viewport: dict[str, Any],
    request: pytest.FixtureRequest,
    isolated_library,
) -> Iterator[AtlasBrowserPage]:
    """Give each test clean storage, strict failure collectors, and tracing."""
    context = browser_engine.new_context(
        viewport={"width": viewport["width"], "height": viewport["height"]},
        device_scale_factor=getattr(request.node, "callspec", None).params.get("pixel_ratio", 1)
        if getattr(request.node, "callspec", None) else 1,
        # The viewport was pinned and the clock was not, so a screen showing
        # a date rendered it in whoever's timezone ran the suite. The visual
        # baselines caught it the only way they could: a saved world's
        # "Generated" line photographed as "Dec 31, 1969, 7:00 PM" here and
        # as some other hour anywhere else, so two developers on the same
        # platform disagreed about pixels neither of them had changed.
        timezone_id="UTC",
        locale="en-GB")
    failures = BrowserFailures()
    context.expose_binding(
        "__cvxReportOpenAbort",
        lambda _source, ticket, method, url: failures.report_superseded_read(ticket, method, url),
    )
    context.add_init_script(f"({WATCH_OPEN_ABORTS})()")
    context.add_init_script("""
        performance.setResourceTimingBufferSize(3000);
        // The app has settled: the Library, the world it reopens and Create's
        // restored sheet (app-startup.js); wait_until_settled reads it.
        window.addEventListener('atlas:ready', () => { window.__cartovoxSettled = true; });
        if (!sessionStorage.getItem('cartovox.e2eInitialized')) {
          localStorage.clear();
          localStorage.setItem('cartovox.capabilityTourDismissed.v1', 'true');
          localStorage.setItem('cartovox.untriedTools.v1',
                               JSON.stringify({ tried: [], dismissed: true }));
          localStorage.setItem('cartovox.tourSeenVersion.v1', %s);
          // Journeys start at the Library, as a reload in the same window
          // does: the title screen shows once per launch
          // (test_title_screen_flow.py drives it).
          sessionStorage.setItem('cartovox.titleScreenSeen', '1');
          // The cell inspector folds its readings into task groups; the
          // journeys that read them open every group, and
          // test_cell_inspector_groups_flow.py drives the folding itself.
          localStorage.setItem('cartovox.cellInspectorGroups.v1',
                               JSON.stringify(['why', 'terrain', 'climate', 'water', 'life', 'story']));
          // Below 1100 px the campaign desk is a drawer, closed until opened
          // (campaign.js). The journeys use the desk, so it starts open as an
          // author who has opened it once finds it; on the compact layout it
          // then sits in the page as it always has.
          // test_campaign_desk_drawer_flow.py drives the drawer itself.
          localStorage.setItem('cartovox.campaignDesk.v1', 'open');
          sessionStorage.setItem('cartovox.e2eInitialized', 'true');
        }
    """ % json.dumps(atlas_server.version))
    # Network/DOM snapshots are enough to reproduce a UI failure. Embedding
    # every source file made teardown slower than the journeys themselves.
    # A capacity test sends hundreds of MiB. Recording another copy of every
    # upload through DevTools distorts its memory measurement and can exhaust
    # the browser. Keep collectors, screenshots and RSS receipts active.
    tracing = request.node.get_closest_marker('capacity') is None
    if tracing:
        context.tracing.start(screenshots=True, snapshots=True, sources=False)
    page = context.new_page()
    server_log_start = len(atlas_server.logs)

    def on_console(message: Any) -> None:
        if message.type != "error":
            return
        if failures.ignore_navigation_aborts and "TypeError: Failed to fetch" in message.text:
            # A deliberate reload cancels the old page's reads; a page that
            # reports a failed read says so as it goes (library.js's
            # "Could not reconnect to updates"). The request collector
            # excuses the aborted request itself; this is its echo.
            return
        source = str((getattr(message, "location", None) or {}).get("url") or "")
        if ("status of 400" in message.text and "kind=radar" in source
                and ("/region-weather?" in source or "/continent-weather?" in source)):
            # A weather year read again drops its radar frames still loading
            # (continent-weather.js dropRadar) and the server refuses frames
            # of the old year. Chromium cancels them unsent; WebKit has often
            # sent them already, and logs the refusal as it lands.
            return
        failures.console_errors.append(message.text)

    def on_dialog(dialog: Any) -> None:
        failures.dialogs.append(f"{dialog.type}: {dialog.message}")
        dialog.dismiss()

    page.on("console", on_console)
    page.on("pageerror", lambda error: failures.page_errors.append(str(error)))
    # When the page last navigated (ms since the epoch, as request timings are).
    navigated = {"at": 0.0}

    def on_frame_navigated(frame: Any) -> None:
        if frame == page.main_frame:
            navigated["at"] = time.time() * 1000

    page.on("framenavigated", on_frame_navigated)

    def on_request_failed(request_: Any) -> None:
        detail = str(request_.failure)
        # Chromium says net::ERR_ABORTED; WebKit says "Load request cancelled"
        # or, since its 2026 builds, just "cancelled". One cancellation.
        aborted = "ERR_ABORTED" in detail or detail in ("Load request cancelled", "cancelled")
        if ("/map-tile?" in request_.url
                and aborted):
            # Zoom, turn and layer changes cancel superseded viewport reads.
            return
        if request_.resource_type == "image" and "/file/" in request_.url and aborted:
            # A rebuilt world's pictures replace the ones still on their way:
            # the element's new address cancels the old one's read.
            return
        if "/downscale/sharpen?" in request_.url and aborted:
            # Sharpen as I zoom (on unless turned off) asks for the window
            # the map came to rest on and cancels it when the map moves on
            # before it arrives (map-sharpen.js cancel(), counted in its
            # stats.cancelled): a repair's Show on map, then its preview
            # opening the Sculptor, each move the map.
            return
        if (("/continent-tile?" in request_.url or "/region-tile?" in request_.url)
                and aborted):
            # pumpTiles drops offscreen and prefetched tiles (letGo aborts
            # their fetch). WebKit spells this cancellation differently.
            return
        if (("/region-weather?" in request_.url or "/continent-weather?" in request_.url)
                and "kind=radar" in request_.url
                and aborted):
            # A weather year that shuts or is read again drops its radar
            # frames still loading (continent-weather.js dropRadar): a
            # rebuild from the What-if wind fold rewrites the year's inputs.
            return
        if "/coast-lab/image?" in request_.url and aborted:
            # The Coast Lab replaces its picture's src on every mode, zoom
            # and overlay change (coast-lab.js refreshImage), which cancels
            # the picture still loading.
            return
        if (request_.resource_type == "image" and "/cutaway-block?" in request_.url
                and aborted):
            # Measure's Cutaway block redraws its picture on every depth,
            # exaggeration and layer choice (cutaway-block.js showImage),
            # which cancels the drawing still loading for the last choice.
            return
        if (request_.resource_type == "image" and aborted
                and re.fullmatch(r"/api/worlds/[^/]+/file/[^/]+\.png", urlsplit(request_.url).path)
                and "rev=" in urlsplit(request_.url).query):
            # A world map's picture names what it is drawn from (rev=); a
            # rename, recolour or new nation gives the open map a new one,
            # and the <img> drops the picture it was still loading for it.
            return
        if (request_.resource_type == "image" and "/map-thumbnail?" in request_.url
                and "opening=1" in urlsplit(request_.url).query and aborted):
            # A closer map's inset reads its world's picture off the page
            # (continent-maps.js locatorImage) and drops it when another
            # world or map opens before it came.
            return
        if "/file/city_plans/" in request_.url and aborted:
            # The Atlas's plate list shows a city plan's thumbnail with
            # loading="lazy" (atlas-browser.js); one still waiting when the
            # list is hidden is cancelled before it is ever sent.
            return
        if (request_.method == "GET" and request_.url.endswith("/geology")
                and aborted):
            # Each inspected cell disposes the last one's rock editor, which
            # cancels its rock catalogue read (rock-editor.js AbortController).
            return
        if (request_.method == "GET" and "/omni-search?" in request_.url
                and aborted):
            # The command palette searches the open world as the author
            # types and cancels the search still on its way at each new
            # letter and when the palette closes (atlas-command.js askWorld),
            # so choosing a row before the answer comes cancels it.
            return
        if request_.method == "GET" and aborted:
            path = urlsplit(request_.url).path
            # The Create summary replaces its land-shape thumbnail with the
            # live preview. Opening another world aborts the old town-plan index.
            if ((request_.resource_type == "image" and re.fullmatch(r"/shapes/[\w-]+\.jpg", path))
                    or re.fullmatch(r"/api/worlds/[^/]+/town-plans", path)):
                return
        # WebKit calls the same navigation cancellation "Load request
        # cancelled". Keep the navigation and old-document guards below.
        navigation_abort = aborted
        if failures.ignore_navigation_aborts and navigation_abort:
            return
        if navigation_abort:
            # A request the previous page started, cancelled by the navigation
            # that replaced it. Playwright can report it after goto() returns,
            # outside the window that ignore_navigation_aborts covers.
            try:
                started = float(request_.timing.get("startTime") or 0)
            except Exception:  # pragma: no cover - timing is best effort
                started = 0.0
            if 0 < started < navigated["at"]:
                return
        if request_.resource_type == "fetch" and detail == "net::ERR_ABORTED":
            ticket = request_.headers.get(OPEN_READ_HEADER)
            if ticket:
                failures.tagged_aborts.append((ticket, request_.method, request_.url, detail))
                return
        failures.request_failures.append(
            f"{request_.method} {request_.url}: {detail}")

    page.on("requestfailed", on_request_failed)
    page.on("dialog", on_dialog)

    session = AtlasBrowserPage(
        page=page, context=context, viewport=viewport,
        server=atlas_server, failures=failures)
    collector_messages: list[str] = []
    ready = False
    try:
        page.goto(atlas_server.url, wait_until="domcontentloaded")
        page.locator("#tab-archive.active").wait_for(state="visible")
        page.locator("#archive-grid article.world-card").first.wait_for(
            state="visible")
        # CartoVox has long-lived pollers; its own ready state is the contract.
        # Create's sheet loads once the Library has painted (app-startup.js
        # bootCreateSheet); journeys start from a restored sheet, as a person
        # who reads the Library for a moment does.
        page.wait_for_function("""
          document.querySelector('#tab-explorer')?.dataset.createRouteState
            !== 'loading' && workspaceAssets.isLoaded('brief')
        """, timeout=10_000)
        ready = True
        yield session
    finally:
        collector_messages = failures.messages()
        call_report = getattr(request.node, "rep_call", None)
        call_failed = bool(call_report and call_report.failed)
        # Startup failures need the same DOM, logs and trace as failed
        # journeys, and must never leave a polling browser context behind.
        should_capture = not ready or call_failed or bool(collector_messages)
        artifact_dir = _artifact_directory(request, viewport)
        if should_capture:
            _write_failure_artifacts(session, artifact_dir, server_log_start)
            if tracing:
                try:
                    context.tracing.stop(path=str(artifact_dir / "trace.zip"))
                except Exception as error:  # pragma: no cover - diagnostic fallback
                    (artifact_dir / "trace-error.txt").write_text(
                        str(error), encoding="utf-8")
        elif tracing:
            context.tracing.stop()
        context.close()
        if collector_messages:
            pytest.fail(
                "Browser failure collectors were not empty:\n"
                + "\n".join(collector_messages), pytrace=False)


def opened_world_id(page, started_id: str, timeout: float = 60_000) -> str:
    """The id a new world opens under once its first build has finished.

    ``/api/generate`` answers with the id the build starts in
    (``world-<hex>``); at the end of the first build the folder takes the
    world's name and keeps the random part (``<name>-<hex>``,
    world/world_move.py), and the page opens it there. Call it once the
    build has finished; the page has learned of the move by then.
    """
    world_id = page.evaluate("id => window.AtlasWorldFolder.current(id)", started_id)
    page.wait_for_function("id => state.activeWorldId === id", arg=world_id,
                           timeout=timeout)
    return world_id


def reveal(page, selector):
    """Make a control reachable the way a user would.

    The unified scene inspector put most controls in a tab panel, often inside a
    collapsed disclosure, so tests written against the old single-column layout address
    elements that are present but not interactable. This selects the owning tab through
    its own aria wiring rather than a hard-coded name, then opens the ancestors.
    """
    # Some cross-page journeys try the world control id before using a scene task
    # with a different id. Missing page-specific controls should leave that fallback
    # available; controls that do exist still receive the strict visibility check.
    try:
        page.wait_for_selector(selector, state='attached', timeout=2000)
    except Exception:
        return False
    page.evaluate("""(sel) => {
      const el = document.querySelector(sel);
      if (!el) return;
      let node = el, panel = null;
      while (node) {
        if (node.getAttribute && node.getAttribute('role') === 'tabpanel') { panel = node; break; }
        if (node.id && node.id.startsWith('scene-inspector-')) { panel = node; break; }
        node = node.parentElement;
      }
      if (panel) {
        const tab = document.querySelector(`[role="tab"][aria-controls="${panel.id}"]`);
        if (tab && tab.getAttribute('aria-selected') !== 'true') tab.click();
      }
      node = el;
      while (node) { if (node.tagName === 'DETAILS') node.open = true; node = node.parentElement; }
      // A column folded away behind a toggle (Settlement Studio's plan
      // settings and tools): press the toggle that says it controls it.
      if (el.getClientRects().length) return;
      for (node = el; node; node = node.parentElement) {
        if (!node.id) continue;
        const toggle = document.querySelector(`[aria-controls~="${node.id}"][aria-expanded="false"]`);
        if (toggle && toggle.getClientRects().length) toggle.click();
      }
    }""", selector)
    try:
        page.wait_for_selector(selector, state='visible', timeout=5000)
    except Exception:
        return False


def open_section(page, summary):
    """Open the disclosure a <summary> heads, the way a user reaches it.

    `summary` is a Locator for the <summary> or text it contains. Render Studio
    (0.9.8) sorts its sections into Look, Layers, Artwork and Export task tabs, so a
    section can be in the page yet hidden behind a tab nobody selected: this selects
    the tab that owns it, opens any enclosing disclosure, then opens the section.
    Idempotent, unlike a bare click, which toggles.
    """
    if isinstance(summary, str):
        # has_text is a case-insensitive substring: "Saved versions" also matches
        # "Map document & saved versions". A summary that is exactly the text wins.
        exact = page.locator('summary').filter(
            has_text=re.compile(rf'^\s*{re.escape(summary)}\s*$'))
        summary = (exact if exact.count() else
                   page.locator('summary').filter(has_text=summary)).first
    summary.wait_for(state='attached')
    summary.evaluate("""el => {
      for (let node = el.parentElement; node; node = node.parentElement) {
        if (node.getAttribute('role') === 'tabpanel' && node.id) {
          const tab = document.querySelector(`[role="tab"][aria-controls="${node.id}"]`);
          if (tab && tab.getAttribute('aria-selected') !== 'true') tab.click();
        }
      }
      for (let node = el.parentElement.parentElement; node; node = node.parentElement) {
        if (node.tagName === 'DETAILS') node.open = true;
      }
    }""")
    if not summary.evaluate('el => el.parentElement.open'):
        summary.click()
    return summary


def open_object_panel(page):
    """Open the panel holding the stamp and object tools, whichever layout the page uses.

    Both the world editor and the scene workspace call it "Draw and arrange" (the
    world editor said "Stamps and shapes" until 0.9.2; that is still the name of the
    export layer the objects are drawn on). In Render Studio it sits in the Artwork task.
    """
    summary = page.locator('summary').filter(has_text='Draw and arrange')
    if not summary.count():
        return False
    # Scene Studio folds the task sidebar away through laptop size.
    # Its summaries cannot be clicked until the desk opens the sidebar.
    if summary.first.evaluate("el => !!el.closest('#scene-task-sidebar[hidden]')"):
        page.locator('#scene-inspector-reopen').click()
    open_section(page, summary.first)
    return True
