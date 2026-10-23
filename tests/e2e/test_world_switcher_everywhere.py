"""The world switcher in the section bar, from every place that shows it.

A tester reported the switcher "not working". It opened everywhere, but it
offered projects that cannot be opened -- a world still generating (listed
first, because it is the newest), a failed or interrupted run -- as if they
could, and a click on one closed the menu and did nothing else. It also
listed only the first twelve worlds, and with a full library its way out
("Open Library", "Create a world") sat below the fold of the scrolling list.

Each journey here opens the menu the way an author does, checks that what
it shows is the topmost thing on screen, and uses it.
"""
from __future__ import annotations

import shutil

import pytest
from playwright.sync_api import expect

from conftest import VIEWPORTS, _build_saved_fixture

pytestmark = pytest.mark.e2e

SECOND_ID = "world_switch_second"
SECOND_NAME = "Second Switcher World"
LONG_ID = "world_switch_long"
LONG_NAME = ("The Exceedingly Long And Wandering Name Of The Southern "
             "Archipelago Of Many Shores")
FAILED_ID = "world_switch_failed"
FAILED_NAME = "Failed Switcher Run"
#: Enough worlds that the old twelve-world cap would leave some out.
EXTRA_IDS = tuple(f"world_switch_extra_{index:02d}" for index in range(11))


@pytest.fixture
def switcher_worlds(atlas_server):
    """A library fuller than one screen of the menu, with a failed run in it.

    Built for each journey: the harness empties the library before every
    journey (conftest.isolated_library), so worlds built once per module
    were gone from the second journey on.
    """
    from world.manager import rebuild_index
    from world.manifest import update_manifest

    root = atlas_server.data_root / "worlds"
    ids = (SECOND_ID, LONG_ID, FAILED_ID, *EXTRA_IDS)

    def remove():
        # The browser context is closed at teardown, but a previously
        # accepted read may still publish a lazy arms image. Drain it before
        # deleting the worlds and rebuilding the shared fixture index.
        with atlas_server.request_lifecycle.quiesce():
            for world_id in ids:
                if (root / world_id).exists():
                    shutil.rmtree(root / world_id)
            rebuild_index()

    remove()
    try:
        _build_saved_fixture(SECOND_ID, SECOND_NAME, "Switcher fixture")
        _build_saved_fixture(LONG_ID, LONG_NAME, "Switcher fixture")
        for index, world_id in enumerate(EXTRA_IDS):
            _build_saved_fixture(world_id, f"Shelf World {index}", "Switcher fixture")
        failed = _build_saved_fixture(FAILED_ID, FAILED_NAME, "Switcher fixture")
        update_manifest(str(failed), {
            "project_status": "failed",
            "last_failure": {"error": "The simulation ran out of memory."},
        })
        rebuild_index()
        yield ids
    finally:
        remove()


# Below 821 px the section bar folds away and the chip with it (the command
# palette and the Library switch worlds there), so these journeys drive the
# two desktop sizes. The per-surface matrix runs at the tighter of them.
_DESKTOP = [size for size in VIEWPORTS if size["width"] > 820]
on_desktop_sizes = pytest.mark.parametrize(
    "viewport", _DESKTOP, ids=[size["name"] for size in _DESKTOP])
on_laptop_size = pytest.mark.parametrize(
    "viewport", [size for size in _DESKTOP if size["name"] == "laptop"],
    ids=["laptop"])


def _open_menu(page):
    page.locator(".world-chip-button").click()
    menu = page.locator(".world-chip-menu")
    expect(menu).to_be_visible()
    expect(page.locator(".world-chip-button")).to_have_attribute("aria-expanded", "true")
    return menu


def _assert_on_top(page):
    """Every entry the menu shows is what a click there would reach, and the
    way out is shown without scrolling the list."""
    report = page.evaluate("""() => {
      const menu = document.querySelector('.world-chip-menu');
      const box = menu.getBoundingClientRect();
      const foot = menu.querySelector('.world-chip-foot').getBoundingClientRect();
      const blocked = [];
      const items = [...menu.querySelectorAll('.world-chip-row, .world-chip-foot .btn')];
      let seen = 0;
      for (const item of items) {
        const r = item.getBoundingClientRect();
        const y = r.top + r.height / 2;
        const inFoot = item.closest('.world-chip-foot');
        // Rows scrolled away inside the list, or passing under the pinned foot.
        if (!inFoot && (y < box.top || y > foot.top)) continue;
        seen += 1;
        const hit = document.elementFromPoint(r.left + r.width / 2, y);
        if (!hit || !item.contains(hit)) {
          blocked.push([item.textContent.trim().slice(0, 30),
                        hit ? (hit.id || String(hit.className)) : 'nothing']);
        }
      }
      return {
        blocked, seen,
        inViewport: box.top >= 0 && box.bottom <= innerHeight + 1
          && box.left >= 0 && box.right <= innerWidth + 1,
        footInMenu: foot.bottom <= box.bottom + 1 && foot.top >= box.top,
      };
    }""")
    assert report["seen"] >= 3, report
    assert report["blocked"] == [], report
    assert report["inViewport"], report
    assert report["footInMenu"], report


def _assert_switched_to(page, world_id, name):
    page.wait_for_function(
        "id => state.activeWorldId === id", arg=world_id, timeout=20_000)
    expect(page.locator("#active-world-title")).to_have_text(name)
    expect(page.locator(".world-chip-name")).to_have_text(name, timeout=5_000)
    expect(page.locator("#tab-studio.active")).to_be_visible()
    expect(page.locator(".world-chip-menu")).to_be_hidden()


def _open_create(atlas_page, tab="explorer"):
    atlas_page.open_workspace("create", tab)


def _advanced(atlas_page):
    _open_create(atlas_page)
    atlas_page.page.locator("#brief-tab-advanced").click()
    atlas_page.page.locator("#brief-section-advanced").wait_for(state="visible")


def _build_review(atlas_page):
    page = atlas_page.page
    _open_create(atlas_page)
    if page.locator("#create-start").is_visible():
        page.locator("#create-start-skip").click()
    page.locator("#create-step-build").click()
    page.locator("#create-cost-details > summary").click()
    page.locator("#create-build-review").wait_for(state="visible")


def _preview(atlas_page):
    page = atlas_page.page
    _open_create(atlas_page)
    # Preview is on Choose, which "I have a seed" opens (Delta V5 steps).
    if page.locator("#create-start").is_visible():
        page.locator("#create-start-skip").click()
    page.locator("#create-step-build").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    page.locator("#btn-quick-preview").click()
    page.wait_for_function("document.body.dataset.worldState === 'preview'")
    # Let the rough map land, so the switch below is not also a cancelled
    # request (that path has its own journeys in the Create flow).
    expect(page.locator("#candidate-preview-status")).to_contain_text(
        "preview ready", timeout=60_000)


def _compare(atlas_page):
    """The comparison opens over Create's step 2 (Delta V5), not as a tab."""
    page = atlas_page.page
    _open_create(atlas_page)
    if page.locator("#create-start").is_visible():
        page.locator("#create-start-skip").click()
    page.evaluate("""() => {
      state.candidateWorlds = [11, 12].map((seed, index) => ({ seed,
        label: `World ${'AB'[index]}`, preset: 'balanced', stats: {},
        metrics: {}, contract: { checks: [] } }));
      state.compareSeeds = new Set([11, 12]);
      renderSeedGrid(state.candidateWorlds);
      syncGenerationAction();
      window.AtlasCreateWorkspaceController.go('candidates');
    }""")
    page.locator("#btn-open-compare").click()
    page.locator("#candidate-compare").wait_for(state="visible")


def _scrolled_brief(atlas_page):
    _open_create(atlas_page)
    atlas_page.page.evaluate("""() => {
      document.querySelectorAll('#tab-explorer *').forEach(node => {
        if (node.scrollHeight > node.clientHeight + 20
            && /auto|scroll/.test(getComputedStyle(node).overflowY)) node.scrollTop = 1e6;
      });
      window.scrollTo(0, 1e6);
    }""")


def _world(atlas_page, tab="studio"):
    atlas_page.open_workspace("world", tab)


def _tool(selector):
    def open_tool(atlas_page):
        _world(atlas_page)
        atlas_page.open_world_tool(selector)
    return open_tool


SURFACES = {
    "library": lambda p: p.open_workspace("home", "archive"),
    "create-brief": _open_create,
    "create-brief-scrolled": _scrolled_brief,
    "create-deep-time": lambda p: _open_create(p, "history"),
    "create-compare": _compare,
    "create-advanced-settings": _advanced,
    "create-build-review": _build_review,
    "create-seed-preview": _preview,
    "world-map": _world,
    "world-panel": lambda p: (_world(p), p.open_world_panel()),
    "world-maps-drawer": lambda p: (_world(p), p.open_map_library()),
    "world-sculptor": _tool("#btn-open-sculptor"),
    "world-render-studio": _tool("#btn-open-render"),
    # No "world-focus-mode": Focus is the map's fullscreen since Delta V5, so
    # the section bar and its chip are off screen until Esc, as they were
    # under Fullscreen.
    "world-atlas": lambda p: _world(p, "atlas"),
    "world-travel": lambda p: _world(p, "travel"),
    "world-campaign": lambda p: _world(p, "campaign"),
    "write-chronicle": lambda p: p.open_workspace("write", "chronicle"),
    "write-codex": lambda p: p.open_workspace("write", "dossier"),
    "write-manuscript": lambda p: p.open_workspace("write", "manuscript"),
}


@on_laptop_size
@pytest.mark.parametrize("surface", list(SURFACES))
def test_the_switcher_opens_on_top_and_switches_world_from(
        surface, switcher_worlds, atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    SURFACES[surface](atlas_page)

    _open_menu(page)
    _assert_on_top(page)
    page.locator(f'.world-chip-row[data-world-id="{SECOND_ID}"]').click()
    _assert_switched_to(page, SECOND_ID, SECOND_NAME)


@on_desktop_sizes
def test_a_project_with_no_save_is_listed_but_cannot_be_chosen(
        switcher_worlds, atlas_page):
    page = atlas_page.page
    thumbnails = []
    page.on("request", lambda request: FAILED_ID in request.url
            and thumbnails.append(request.url))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("create", "explorer")
    _open_menu(page)

    row = page.locator(f'.world-chip-row[data-world-id="{FAILED_ID}"]')
    expect(row).to_be_disabled()
    expect(row).to_contain_text(FAILED_NAME)
    expect(row).to_contain_text("Generation failed")
    # No thumbnail is asked for: the project has no map to show.
    assert thumbnails == []
    row.click(force=True)
    expect(page.locator(".world-chip-menu")).to_be_visible()
    assert page.evaluate("state.activeWorldId") == "world_professionalization"
    expect(page.locator("#tab-explorer.active")).to_be_visible()


@on_desktop_sizes
def test_a_world_that_cannot_be_opened_says_so(switcher_worlds, atlas_page):
    """The command palette still offers every world by name; opening one that
    has no save now tells the author why, rather than logging it."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("create", "explorer")
    page.evaluate("id => loadWorldIntoStudio(id)", FAILED_ID)
    notice = page.locator(".interaction-notice.is-failed").filter(
        has_text=f"Could not open {FAILED_NAME}")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("no completed save")
    assert page.evaluate("state.activeWorldId") == "world_professionalization"
    # The refusal is also logged, as before; it is the expected one.
    expected = [line for line in atlas_page.failures.console_errors
                if "Failed to load world into studio" in line]
    assert expected
    for line in expected:
        atlas_page.failures.console_errors.remove(line)


@on_desktop_sizes
def test_every_world_is_listed_and_the_way_out_stays_in_reach(
        switcher_worlds, atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    _open_menu(page)
    _assert_on_top(page)
    saved = page.evaluate("state.savedWorlds.map(world => world.id)")
    assert len(saved) > 12
    rows = page.locator(".world-chip-row")
    expect(rows).to_have_count(len(saved))

    # The last world is reachable by scrolling the list, and a long name is
    # cut short inside its row rather than widening the menu.
    last = rows.nth(len(saved) - 1)
    last.scroll_into_view_if_needed()
    expect(last).to_be_visible()
    overflow = page.evaluate("""() => {
      const menu = document.querySelector('.world-chip-menu');
      return menu.scrollWidth - menu.clientWidth;
    }""")
    assert overflow <= 0
    page.locator(f'.world-chip-row[data-world-id="{LONG_ID}"]').click()
    _assert_switched_to(page, LONG_ID, LONG_NAME)
    width = page.locator(".world-chip-button").bounding_box()["width"]
    assert width <= 262
    assert page.evaluate("""() => {
      const name = document.querySelector('.world-chip-name');
      return name.scrollWidth > name.clientWidth;
    }""")


@on_desktop_sizes
def test_the_way_out_and_the_ways_to_close(switcher_worlds, atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")

    _open_menu(page)
    page.keyboard.press("Escape")
    expect(page.locator(".world-chip-menu")).to_be_hidden()
    expect(page.locator("#tab-dossier.active")).to_be_visible()

    _open_menu(page)
    page.locator("#workspace-context-label").click()
    expect(page.locator(".world-chip-menu")).to_be_hidden()

    # The world already open: it stays open and the map shows it.
    _open_menu(page)
    current = page.locator('.world-chip-row.is-current')
    expect(current).to_have_attribute("data-world-id", "world_professionalization")
    current.click()
    _assert_switched_to(page, "world_professionalization", "Meridian Test World")

    _open_menu(page)
    page.locator('.world-chip-foot [data-chip-action="library"]').click()
    expect(page.locator("#tab-archive.active")).to_be_visible()

    _open_menu(page)
    page.locator('.world-chip-foot [data-chip-action="create"]').click()
    expect(page.locator("#tab-explorer.active")).to_be_visible()


@on_desktop_sizes
def test_the_keyboard_opens_moves_through_and_leaves_the_menu(
        switcher_worlds, atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("create", "explorer")
    button = page.locator(".world-chip-button")
    focused = "document.activeElement?.dataset?.worldId || document.activeElement?.className"

    # Enter opens on the world that is open.
    button.focus()
    page.keyboard.press("Enter")
    expect(page.locator(".world-chip-menu")).to_be_visible()
    assert page.evaluate(focused) == "world_professionalization"
    # Arrows move through what can be chosen, skipping the failed run.
    ids = page.evaluate("""[...document.querySelectorAll('.world-chip-row:not(:disabled)')]
      .map(row => row.dataset.worldId)""")
    assert FAILED_ID not in ids
    start = ids.index("world_professionalization")
    page.keyboard.press("ArrowDown")
    assert page.evaluate(focused) == ids[start + 1]
    # Escape closes and hands focus back to the chip.
    page.keyboard.press("Escape")
    expect(page.locator(".world-chip-menu")).to_be_hidden()
    expect(button).to_be_focused()

    # ArrowDown on the chip opens on the first world; End reaches the foot.
    page.keyboard.press("ArrowDown")
    expect(page.locator(".world-chip-menu")).to_be_visible()
    assert page.evaluate(focused) == ids[0]
    page.keyboard.press("End")
    expect(page.locator('.world-chip-foot [data-chip-action="create"]')).to_be_focused()
    page.keyboard.press("Home")
    page.keyboard.press("ArrowDown")
    target = ids[1]
    assert page.evaluate(focused) == target
    page.keyboard.press("Enter")
    name = page.evaluate(
        "id => state.savedWorlds.find(world => world.id === id).name", target)
    _assert_switched_to(page, target, name)
