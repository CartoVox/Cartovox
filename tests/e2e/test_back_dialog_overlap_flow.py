"""The universal Back never covers a dialog or sheet heading.

The rail's Back is carried into an open dialog (navigation-history.js) so it
stays the reader's way out. It is fixed, and a transformed host -- the
centred App settings panel -- becomes its containing block; the rail's
coordinates then land it over the panel title ("A‹ settings"). These
journeys open the dialogs named in the item (App settings, the 5-minute
manual, a workshop and the unsaved-changes confirm) at desktop, laptop,
docked and compact widths and measure the Back's box against each dialog's
own heading: they may touch the page, never the words.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step

pytestmark = pytest.mark.e2e


def _measure(page, dialog_id: str) -> dict:
    """The Back's box, the dialog's labelled heading and whether they meet."""
    return page.evaluate(
        """id => {
          const dialog = document.getElementById(id);
          const back = document.getElementById('app-back');
          const ids = (dialog?.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean);
          const title = ids.map(value => document.getElementById(value))
            .find(node => node && node.getClientRects().length)
            || [...(dialog?.querySelectorAll('h1, h2, h3') || [])]
              .find(node => node.getClientRects().length);
          const box = node => node ? node.getBoundingClientRect() : null;
          const b = box(back), t = box(title);
          return {
            title: title?.textContent?.trim() || '',
            over: back?.classList.contains('is-over-dialog') || false,
            back: b ? {left: b.left, top: b.top, right: b.right, bottom: b.bottom} : null,
            heading: t ? {left: t.left, top: t.top, right: t.right, bottom: t.bottom} : null,
            overlap: Boolean(b && t && b.right > t.left && b.left < t.right
              && b.bottom > t.top && b.top < t.bottom),
          };
        }""",
        dialog_id,
    )


def _assert_clear(page, dialog_id: str, *, over: bool = True) -> None:
    result = _measure(page, dialog_id)
    assert result["title"], f"{dialog_id} has no visible heading"
    assert result["back"], "the Back control is not visible"
    assert result["overlap"] is False, (
        f"Back {result['back']} covers {result['title']!r} "
        f"at {result['heading']} in #{dialog_id}")
    if over:
        assert result["over"], f"#{dialog_id} did not carry the Back"


@pytest.mark.viewports("desktop", reason="resizes one page to the laptop, docked and compact widths")
def test_back_never_covers_any_dialog_heading(atlas_page):
    page = atlas_page.page
    page.wait_for_function("() => window.AtlasUiHints")
    for width, height in ((1440, 1000), (1280, 720), (1024, 768), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        atlas_page.reload()

        # App settings: the panel's transform made fixed Back coordinates
        # land on the title ("A‹ settings").
        page.locator("#app-settings-launcher").click()
        page.locator(".app-settings").wait_for(state="visible")
        _assert_clear(page, "app-settings")
        page.locator("[data-app-settings-close]").click()
        page.locator(".app-settings").wait_for(state="hidden")

        # Help: the 5-minute manual.
        page.locator(".app-header [data-open-manual]").first.click()
        page.locator("#manual-modal").wait_for(state="visible")
        _assert_clear(page, "manual-modal")
        page.locator("[data-close-manual]").first.click()
        page.locator("#manual-modal").wait_for(state="hidden")

        # A workshop: its heading sits in a panel-title-row.
        open_library_shape(page, "ringworld")
        workshop = page.locator("#ringworld-dialog")
        workshop.wait_for(state="visible")
        _assert_clear(page, "ringworld-dialog")

        # The unsaved-changes confirm, opened by leaving an edited workshop.
        workshop.locator("[name=controls]").select_option("advanced")
        ring_step(workshop, "light")
        workshop.locator("[name=atmospheric_greenhouse_c]").fill("8.5")
        ring_step(workshop, "terrain")
        page.keyboard.press("Alt+ArrowLeft")
        page.evaluate("history.back()")
        page.locator("#app-back").click()
        question = page.locator("#back-confirm")
        question.wait_for(state="visible", timeout=10_000)
        _assert_clear(page, "back-confirm", over=False)
        question.get_by_role("button", name="Cancel").click()
        question.wait_for(state="hidden")

        workshop.locator("[data-panel-close]").first.click()
        workshop.wait_for(state="hidden")


def test_a_panel_docked_on_the_map_leaves_back_beside_the_logo(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator("#map-tools-menu > summary").click()
    page.locator("#btn-trade-flows").click()
    expect(page.locator("#trade-flows")).to_be_visible()
    expect(page.locator(".brand-group > #app-back")).to_be_enabled()
    # Its handle and buttons are drawn in the light panel's own ink.
    page.evaluate("atlasAppSettings.set({appearance: {theme: 'atlas-light'}})")
    ink = page.evaluate("""() => { const probe = document.createElement('i'); probe.style.color = 'var(--ink-3)';
      document.getElementById('trade-flows').append(probe); const c = getComputedStyle(probe).color; probe.remove(); return c; }""")
    expect(page.locator("#trade-flows .map-panel-control").first).to_have_css("color", ink)
    page.locator("#app-back").click()
    expect(page.locator("#trade-flows")).to_be_hidden()


def test_back_stays_clear_when_a_dialog_fills_in_after_it_opens(atlas_page):
    """The project review opens short, reads its reports and grows upward:
    its heading moved under the Back that had stood clear of it."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#ask-bar').wait_for()
    page.evaluate("document.getElementById('review-open').click()")
    dialog = page.locator('#project-review')
    expect(dialog).to_be_visible()
    # Past the frames that measure the opening, then grown as a long report
    # grows it: the heading now stands level with the Back.
    page.wait_for_timeout(500)
    page.evaluate("""() => Object.assign(document.getElementById('project-review').style,
      {width: '98vw', maxWidth: 'none', height: '98vh', maxHeight: 'none'})""")
    page.wait_for_function("""() => {
      const b = document.getElementById('app-back').getBoundingClientRect();
      return document.getElementById('project-review').matches('[data-back-clear]')
        && document.getElementById('review-title').getBoundingClientRect().left >= b.right;
    }""", timeout=5000)
