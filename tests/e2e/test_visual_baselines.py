"""Visual baselines: the screens a stylesheet change must leave alone.

The studio's styling is two layers -- ``styles.css`` and the ``redesign.css``
that overrides it -- and folding them into one cannot be done by reading:
a rule that looks redundant is often the one holding a screen together. So
the fold is proven the way lettering and plates already are, by pixels.

Each journey here screenshots a screen at both viewports and compares it
with the baseline recorded for this platform. A missing baseline is recorded
rather than failed, because Chromium's text rendering differs between
macOS and Linux and one platform's pixels are not evidence about another's.
Set ``ATLAS_UPDATE_BASELINES=1`` to re-record after a *deliberate* visual
change; never to make a stylesheet refactor pass.
"""

from __future__ import annotations

import io
import os
import platform
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e
#: Every layout, the 2560 x 1440 screen included: the page grows to fill a
#: large screen (1.0) and these pixels hold it there.
EVERY_LAYOUT = pytest.mark.viewports(
    "desktop", "laptop", "minimum", "compact", "wide",
    reason="the screens at every layout")

BASELINES = Path(__file__).resolve().parent / "baselines"
# Eight parallel shards compete for the first raster/vector tile batch. Keep
# a bounded rendering budget distinct from Playwright's 30s interaction budget.
MAP_DRAW_TIMEOUT = 120_000

#: The one saved world every screen here is photographed against. `atlas_page`
#: resets the entire disposable library before every journey. The same
#: baseline applies regardless of what another journey created beforehand.
FIXTURE_WORLD = "world_professionalization"

#: How many cards the Library is photographed with. Asserted rather than
#: assumed: if the shared isolation boundary fails, this says so in one line
#: instead of as a percentage of moved pixels.
LIBRARY_CARDS = 1
#: Share of pixels allowed to differ by more than ``PIXEL_TOLERANCE`` before
#: a screen counts as changed. Anti-aliasing and cursor blink noise sit well
#: below this; a moved control or a changed colour sits well above it.
CHANGED_SHARE_LIMIT = 0.002
PIXEL_TOLERANCE = 24

SCREENS = (
    ("home-library", ("home", "archive"), None),
    ("create-sheet", ("create", "explorer"), None),
    ("create-route", ("create", "explorer"), "route"),
    ("make-guides", ("make", "make"), "world"),
    ("app-settings", ("home", "archive"), "settings"),
    ("world-map", ("world", "studio"), "world"),
    ("world-atlas", ("world", "atlas"), "world"),
    ("world-travel", ("world", "travel"), "world"),
    ("world-campaign", ("world", "campaign"), "world"),
    ("write-codex", ("write", "dossier"), "world"),
    ("write-chronicle", ("write", "chronicle"), "world"),
    ("draw-canvas", ("create", "explorer"), "canvas"),
    # Recorded before the stylesheet stack was layered and redesign.css was
    # folded into survey-sheet.css, so the fold is held on the surfaces that
    # carry most of its rules too: the map instruments, the manuscript desk,
    # Deep Time, and Scene Studio, which loads survey-sheet.css on its own.
    ("create-deep-time", ("create", "history"), None),
    ("world-sculptor", ("world", "studio"), "sculptor"),
    ("world-render", ("world", "studio"), "render"),
    ("write-manuscript", ("write", "manuscript"), "world"),
    ("scene-studio", None, "scene"),
)

#: Screens that open the saved world before they are photographed.
NEEDS_WORLD = ("world", "sculptor", "render")


def _platform_dir() -> Path:
    return BASELINES / f"{platform.system().lower()}-{platform.machine().lower()}"


def _compare(expected: bytes, actual: bytes) -> tuple[float, "object"]:
    """Share of pixels that differ beyond tolerance, and a diff image."""
    from PIL import Image, ImageChops

    left = Image.open(io.BytesIO(expected)).convert("RGB")
    right = Image.open(io.BytesIO(actual)).convert("RGB")
    if left.size != right.size:
        return 1.0, right
    diff = ImageChops.difference(left, right).convert("L")
    changed = diff.point(lambda value: 255 if value > PIXEL_TOLERANCE else 0)
    histogram = changed.histogram()
    share = histogram[255] / max(1, left.width * left.height)
    return share, changed




#: Parchment Light is a shipped, selectable theme, and until Delta V5 no
#: journey ever rendered it: every baseline was dark, so the light theme
#: drifted unwatched while the dark one was held (DESIGN-REVIEW.md finding
#: 4). These screens are photographed again in it -- one per workspace, plus
#: the settings dialog and Scene Studio, which loads the tokens on its own.
LIGHT_SCREENS = ("home-library", "create-sheet", "make-guides", "app-settings", "world-map",
                 "world-atlas", "write-manuscript", "scene-studio")


@EVERY_LAYOUT
@pytest.mark.parametrize("screen", SCREENS, ids=[row[0] for row in SCREENS])
def test_screens_match_their_recorded_baselines(atlas_page, screen, request):
    _photograph_and_compare(atlas_page, screen)


@EVERY_LAYOUT
@pytest.mark.parametrize(
    "screen", [row for row in SCREENS if row[0] in LIGHT_SCREENS],
    ids=[row[0] for row in SCREENS if row[0] in LIGHT_SCREENS])
def test_screens_match_their_recorded_baselines_in_parchment_light(
        atlas_page, screen):
    _photograph_and_compare(atlas_page, screen, theme="light")


def test_every_light_screen_is_a_screen():
    names = {row[0] for row in SCREENS}
    assert set(LIGHT_SCREENS) <= names, set(LIGHT_SCREENS) - names


def _photograph_and_compare(atlas_page, screen, theme="dark"):
    # Set the actual preference before opening the screen. Its palette,
    # canvases and selected theme must agree even when the OS uses light.
    atlas_page.set_theme(theme)
    name, surface, needs = screen
    workspace, tab = surface or (None, None)
    if needs in NEEDS_WORLD:
        atlas_page.open_fixture_world()
        # Finish the initial drawing before leaving World for a writing screen.
        # Cancelling a still-loading raster would pollute the strict request
        # collector and leave the visual fixture dependent on machine load.
        atlas_page.page.wait_for_function("""() => {
          const image = document.getElementById('active-map-img');
          return image?.complete && image.naturalWidth
            && !state.mapDetailPending && state.mapViewportDrawing;
        }""", timeout=MAP_DRAW_TIMEOUT)
    if workspace:
        atlas_page.open_workspace(workspace, tab)
    page = atlas_page.page
    if needs == "sculptor":
        atlas_page.open_world_tool("#btn-open-sculptor")
        page.locator("#editor-toolbar[open]").wait_for(state="visible")
    if needs == "render":
        atlas_page.open_world_tool("#btn-open-render")
        page.locator('#render-art-direction option[value="engraved"]').wait_for(
            state="attached")
        preview_home = ('#render-preview-dock' if atlas_page.viewport['name'] == 'compact'
                        else '#render-preview-stage-body')
        page.locator(f'{preview_home} #render-preview-img').wait_for(
            state="visible", timeout=MAP_DRAW_TIMEOUT)
        page.locator('#render-studio[open] [data-render-task][aria-selected="true"]').wait_for(
            state="visible", timeout=MAP_DRAW_TIMEOUT)
    # These workspaces open directly onto a composed sheet. Its pixels must
    # be decoded before capturing either the full stage or a compact layout.
    if name in ("world-atlas", "world-render"):
        image_id = "atlas-plate-img" if name == "world-atlas" else "render-preview-img"
        page.wait_for_function("""id => {
          const image = document.getElementById(id);
          return image?.complete && image.naturalWidth > 0;
        }""", arg=image_id, timeout=MAP_DRAW_TIMEOUT)
    if name == "world-travel":
        # The fixture's land route has a height profile. Wait for its result
        # even on a narrow layout where the chart is below the visible map.
        page.locator("#travel-map-foot .travel-elevation-chart").wait_for(state="attached")
    if needs == "scene":
        # Scene Studio is its own page. One new, empty scene: the list, the
        # canvas, the task rail and the inspector, and nothing drawn yet.
        shutil.rmtree(Path(atlas_page.server.data_root) / "scenes",
                      ignore_errors=True)
        atlas_page.failures.ignore_navigation_aborts = True
        try:
            page.goto(atlas_page.server.url + "scene-studio.html",
                      wait_until="domcontentloaded")
            page.get_by_text("No scenes yet. Create a canvas above.",
                             exact=True).wait_for()
            page.get_by_role("button", name="Create scene", exact=True).click()
            page.wait_for_function(
                "document.querySelector('#map-document-status')"
                ".textContent.startsWith('Saved with')")
        finally:
            atlas_page.failures.ignore_navigation_aborts = False
    if needs == "route":
        # The guided route: a chosen purpose reveals the brief and its steps.
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
        page.locator("#create-route-title").wait_for(state="visible")
        if atlas_page.viewport["name"] == "compact":
            # The preview can defer generation until the picture intersects
            # the compact viewport. settle() restores the initial scroll.
            land_picture = page.locator("#brief-reading-land-img")
            land_picture.scroll_into_view_if_needed()
            expect(land_picture).to_be_in_viewport()
        # The reading replaces its sample land with a map drawn from seed
        # 60613 after a debounce. Both images can be fully loaded.
        page.wait_for_function("""() => {
          const image = document.querySelector('#brief-reading-land-img[data-live="1"]');
          return image?.complete && image.naturalWidth > 0;
        }""", timeout=MAP_DRAW_TIMEOUT)
    if needs == "settings":
        page.locator("#app-settings-launcher").click()
        page.locator(".app-settings-tab").first.wait_for(state="visible")
    if needs == "canvas":
        # The blank canvas desk: rail, strip, an empty sheet and the foot.
        page.evaluate("document.querySelector('[data-open-draw]').click()")
        page.locator("#world-canvas-canvas").wait_for(state="visible")
        page.wait_for_function("""() => {
          const drawing = worldCanvasDomain.state;
          const canvas = document.querySelector('#world-canvas-canvas');
          return drawing.open && drawing.surface && !drawing.frame
            && drawing.shown?.length === drawing.width * drawing.height
            && canvas.width > 0 && canvas.height > 0;
        }""")
    if (workspace, tab) == ("home", "archive"):
        # Both screens photographed here show the Library grid, and its card
        # count decides how the whole page lays out. Said here so that a stray
        # world reads as "the Library is not what this test photographs"
        # rather than as a share of moved pixels on a stylesheet comparison.
        cards = page.locator("#archive-grid .world-card")
        cards.first.wait_for(state="visible")
        assert cards.count() == LIBRARY_CARDS, (
            f"{cards.count()} worlds in the Library, expected {LIBRARY_CARDS}. "
            "Something created a world that outlived its own test, and this "
            "screen cannot be compared against a recorded baseline until the "
            "grid is back to a known size.")
    if (workspace, tab) == ("home", "archive"):
        # The world-card image is requested after the library response. A
        # screenshot must wait for that lazy preview rather than sometimes
        # recording its empty media background and sometimes its finished map.
        # App settings photographs the same Library behind its dialog: the
        # first map drawn in a session builds matplotlib's font cache in the
        # suite's fresh MPLCONFIGDIR (about 8 s), so the first screen of a
        # file run on its own caught the card still empty.
        page.locator("#archive-grid .card-media img").first.wait_for(
            state="visible")
        page.wait_for_function("""() => [...document.querySelectorAll(
          '#library-continue .library-continue-media img, #archive-grid .card-media img'
        )].every(img => img.complete && img.naturalWidth && img.dataset.pictureSized === 'true')
        """)
    if theme == "light":
        name = f"{name}-parchment"
    settle(page)
    if screen[0] in ('world-map', 'world-sculptor', 'world-render'):
        # These views now sharpen asynchronously. Compare the completed
        # viewport drawing rather than a scheduling-dependent base preview.
        page.wait_for_function('() => !state.mapDetailPending && state.mapViewportDrawing',
                               timeout=MAP_DRAW_TIMEOUT)
    if atlas_page.viewport['name'] == 'wide' and screen[0] in ('world-map', 'world-sculptor'):
        # Equal Earth over 2048 CSS pixels replaces the original picture
        # with a full-fit raster. A side dock can shrink this same window
        # into the normal tile range, where the saved picture stays visible.
        page.wait_for_function("""() => {
          const drawing = state.mapViewportDrawing;
          const raster = document.querySelector('#map-viewport > .map-fit-raster:not([hidden])');
          const ink = document.querySelector('#map-viewport .map-sharp-layer');
          const preview = document.querySelector('#active-map-img');
          const ready = !state.mapDetailPending && state.mapZoom === 1
            && AtlasMapProjection.activeId() === 'equal-earth'
            && drawing?.view === 'relief' && drawing.tiles > 0
            && ink?.querySelectorAll('.map-sharp-tile').length === drawing.tiles;
          if (!ready || !preview?.complete || !preview.naturalWidth) return false;
          const viewport = document.querySelector('#map-viewport');
          if (viewport.clientWidth <= 2048) {
            return !raster && !preview.classList.contains('is-covered-fit-preview');
          }
          return drawing.tiles === drawing.width * drawing.height / drawing.tileSize ** 2
            && raster?.width > 0 && raster.height > 0 && raster.getBoundingClientRect().width > 0
            && ink.classList.contains('is-fit-picture') && preview.classList.contains('is-covered-fit-preview');
        }""", timeout=MAP_DRAW_TIMEOUT)
    if screen[0] == 'world-render':
        assert page.locator('#render-preview-img').evaluate("""(image, compact) => {
          if (!image.complete || !image.naturalWidth) return false;
          const rect = image.getBoundingClientRect();
          let {left, top, right, bottom} = rect;
          if (compact) {
            // The dock scrolls under the tabs and above the fixed actions.
            // Test the exposed pixels at the screenshot's unscrolled position.
            const pane = image.closest('.render-task-scroll');
            if (!pane) return false;
            const clip = pane.getBoundingClientRect();
            left = Math.max(left, clip.left, 0);
            top = Math.max(top, clip.top, 0);
            right = Math.min(right, clip.right, document.documentElement.clientWidth);
            bottom = Math.min(bottom, clip.bottom, document.documentElement.clientHeight);
            if (right - left < 32 || bottom - top < 32) return false;
          }
          return right > left && bottom > top
            && document.elementFromPoint((left + right) / 2, (top + bottom) / 2) === image;
        }""", atlas_page.viewport['name'] == 'compact')
    compare_screen(atlas_page, name)


def settle(page):
    """Wait for the styled, idle, unscrolled page a screenshot compares."""
    # The stylesheets must have applied: under load a screenshot can land on
    # the unstyled document, which is a race, not a regression.
    page.wait_for_function(
        "() => getComputedStyle(document.documentElement).getPropertyValue('--line').trim() !== ''"
        " && document.styleSheets.length >= 2", timeout=15000)
    # Settle: fonts, lazy images, pending requests and the reveal
    # transitions of the shell; then a known scroll position, because a
    # screen mid-scroll is not evidence about a stylesheet.
    # The studio polls while a world is open, so "idle" is bounded, not awaited.
    try:
        page.wait_for_load_state("networkidle", timeout=2500)
    except Exception:  # pragma: no cover - a busy page is fine, we settle below
        pass
    page.evaluate("""async () => {
      if (document.fonts) await document.fonts.ready;
      const deadline = performance.now() + 15000;
      while (document.getAnimations({subtree: true}).some(animation =>
        animation.playState === 'running'
          && Number.isFinite(animation.effect?.getComputedTiming().endTime))) {
        if (performance.now() >= deadline) throw Error('Finite screen animations did not finish');
        await new Promise(resolve => requestAnimationFrame(resolve));
      }
    }""")
    # The pointer is left where the last click was; a control drawn there
    # since (a hint mark, a tool) would be photographed with its tooltip.
    page.mouse.move(0, 0)
    page.evaluate("""() => {
      document.activeElement && document.activeElement.blur();
      window.scrollTo(0, 0);
      document.querySelectorAll('main, section, .tab-view, .workspace-body')
        .forEach(node => { if (node.scrollTop) node.scrollTop = 0; });
    }""")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert page.evaluate("""() => window.scrollY === 0 && [...document.querySelectorAll(
      'main, section, .tab-view, .workspace-body')].every(node => node.scrollTop === 0)""")


def compare_screen(atlas_page, name):
    """Compare a workspace screen at the active viewport."""
    _compare_screen(atlas_page.page, name, atlas_page.viewport["name"])


def _compare_screen(page, name, viewport, *, locator=None, transient_mask=False):
    """Use the platform's existing pixel threshold and reference policy."""
    # The publication and storage notices intentionally remove themselves
    # after a short reading interval.  A screen captured while that timer is
    # expiring compares browser scheduling rather than the persistent layout;
    # their content and interaction have focused coverage elsewhere.
    notice_mask = ".preflight-notice { display: none !important; }"
    # The fixture world is saved when the run starts, so the Library's
    # "Last saved <date, time>" line and the card's "Saved · <date, time>"
    # change every run; they are hidden in place (their space kept) so the
    # comparison is about the layout. The card's time fell inside the
    # tolerance while the card was a short row; the card grid shows it whole.
    # Repair comparisons also display the local time their build began.
    saved_time_mask = (
        ".library-continue-when, #archive-grid .card-activity time, .rebuild-draft-card time"
        " { visibility: hidden !important; }")
    # The Compendium home features a different realm each UTC day (the
    # fixture has two, so it flips at midnight UTC), and its Recent changes
    # list dates the fixture's save. Both are hidden in place for the same
    # reason: the macOS recording of 12 Nov showed Eastmark and the next
    # day's run showed Westreach on every platform.
    compendium_mask = (
        ".compendium-home-featured h3, .compendium-home-featured p:not(.eyebrow),"
        " .compendium-home-featured-arms, .compendium-home-recent small"
        " { visibility: hidden !important; }")
    # The Planet globe is a live WebGL scene whose frame is not repeatable;
    # it is masked so the comparison is about the stylesheet, not the globe.
    # Its readout names the longitude it has turned to, which is as
    # repeatable as the frame: it read 109.6°W in one recording and 116.0°W
    # in the next.
    globe_mask = (
        "#world-planet canvas, #globe-canvas, .planet-globe canvas, .globe-canvas, "
        "#globe-coords { visibility: hidden !important; }")
    masks = (notice_mask, saved_time_mask, compendium_mask, globe_mask)
    options = {"animations": "disabled", "caret": "hide"}
    if transient_mask:
        # The feature's functional journey continues after the snapshot.
        options["style"] = "\n".join(masks)
    else:
        for mask in masks:
            page.add_style_tag(content=mask)
    if locator is None:
        actual = page.screenshot(full_page=False, **options)
    else:
        actual = locator.screenshot(**options)

    baseline = _platform_dir() / f"{name}-{viewport}.png"
    update = os.environ.get("ATLAS_UPDATE_BASELINES") == "1"
    if update or not baseline.is_file():
        if not update and os.environ.get("ATLAS_REQUIRE_BASELINES") == "1":
            # In CI a missing baseline is a hole in the gate, not a first
            # run: the screen would be recorded and skipped on every build.
            pytest.fail(
                f"no recorded baseline at {baseline}. Run "
                "`ATLAS_UPDATE_BASELINES=1 python3 -m pytest tests/e2e/test_visual_baselines.py` on this "
                "platform, review the images, and commit them.")
        baseline.parent.mkdir(parents=True, exist_ok=True)
        baseline.write_bytes(actual)
        if not update:
            pytest.skip(f"recorded a new baseline at {baseline}")
        return actual

    share, changed = _compare(baseline.read_bytes(), actual)
    if share > CHANGED_SHARE_LIMIT:
        artifacts = Path(os.environ.get("ATLAS_E2E_ARTIFACTS")
                         or Path(__file__).resolve().parents[2]
                         / "out" / "test-artifacts" / "e2e") / "visual"
        artifacts.mkdir(parents=True, exist_ok=True)
        stem = f"{name}-{viewport}"
        (artifacts / f"{stem}-actual.png").write_bytes(actual)
        changed.save(artifacts / f"{stem}-diff.png")
        pytest.fail(
            f"{stem}: {share:.2%} of pixels changed against {baseline}; "
            f"actual and diff written under {artifacts}. If the change is "
            "deliberate, re-record with ATLAS_UPDATE_BASELINES=1.")
    return actual
