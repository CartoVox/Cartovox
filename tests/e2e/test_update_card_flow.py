"""After an update: the "Updated to CartoVox" card (web/update-card.js).

A launch whose last-run build is older than this one opens on the title
screen with the card on it: a few highlights, "See everything new" reading
every version's notes since in the same card, "Take the tour" opening this
version's What's new when it has not been seen, × and Esc to put it away,
reachable from the keyboard and never cut off. It is shown once; with the
title screen turned off it is a notice in the window's corner instead.
The WebKit check runs the same card in Playwright's WebKit, the engine
whose auto grid column pushed the welcome's text off the window on macOS.
"""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap

import pytest

pytestmark = pytest.mark.e2e

SEEN = "cartovox.tourSeenVersion.v1"
WHATS_NEW = "cartovox.whatsNewSeen.v1"
TITLE_SEEN = "cartovox.titleScreenSeen"
#: The build "last run": two releases back, so the notes list both since.
PREVIOUS = "1.0.0"

#: Every text box in the card that overflows its own width, or the card
#: leaving the window sideways.
CLIPPED = """() => {
  const card = document.getElementById('update-card');
  const box = card.getBoundingClientRect();
  const cut = [...card.querySelectorAll('h2, h3, li, p, span, button')]
    .filter(node => node.getClientRects().length && node.scrollWidth > node.clientWidth + 1)
    .map(node => node.textContent.trim().slice(0, 40));
  if (box.left < 0 || box.right > window.innerWidth + 0.5) cut.push(`card ${box.left}-${box.right}`);
  return cut;
}"""


def launch_updated(atlas_page, *, title: bool = True):
    page = atlas_page.page
    page.evaluate("""([seen, whatsNew, titleSeen, previous, title]) => {
      localStorage.setItem(seen, previous);
      localStorage.setItem(whatsNew, '1.0');
      if (title) sessionStorage.removeItem(titleSeen);
      else sessionStorage.setItem(titleSeen, '1');
    }""", [SEEN, WHATS_NEW, TITLE_SEEN, PREVIOUS, title])
    atlas_page.reload()
    page.locator("#update-card").wait_for(state="visible")
    return page


@pytest.mark.viewports("desktop", reason="two-part versions use the same card at every size")
def test_minor_release_shows_its_highlights_after_a_patch(atlas_page):
    from playwright.sync_api import expect

    page = atlas_page.page
    page.route("**/api/app-info", lambda route: route.fulfill(json={"version": "1.1", "name": "CartoVox"}))
    page.route("**/api/release-notes", lambda route: route.fulfill(json={"releases": [
        {"version": "1.1", "title": "CartoVox 1.1", "highlights": ["A new shelf"], "body": "A new shelf"},
        {"version": "1.0.1", "title": "CartoVox 1.0.1", "body": "Older changes"}]}))
    page.evaluate("key => localStorage.setItem(key, '1.0.1')", SEEN)
    atlas_page.reload()
    card = page.locator("#update-card")
    expect(card.locator("h2")).to_have_text("Updated to CartoVox 1.1")
    expect(card.locator(".update-card-highlights li")).to_have_text("A new shelf")
    card.locator("[data-update-card-more]").click()
    expect(card.locator(".update-card-release h3")).to_have_text(["CartoVox 1.1"])


@pytest.mark.viewports("desktop", "compact", reason="the card at a laptop window and on a phone")
def test_an_update_opens_on_its_card_once(atlas_page):
    from playwright.sync_api import expect

    page = atlas_page.page
    if atlas_page.viewport["name"] == "desktop":
        # The laptop window the welcome was clipped at.
        page.set_viewport_size({"width": 1180, "height": 720})
    version = atlas_page.server.version
    page = launch_updated(atlas_page)
    card = page.locator("#update-card")
    card.scroll_into_view_if_needed()
    expect(page.locator("#update-card-title")).to_have_text(f"Updated to CartoVox {version}")
    expect(card.locator(".update-card-eyebrow")).to_have_text(f"New since {PREVIOUS}")
    assert 3 <= card.locator(".update-card-highlights li").count() <= 5
    # Never with the newcomer's welcome or the big What's new.
    expect(page.locator("#title-welcome")).to_be_hidden()
    expect(page.locator("#whats-new-modal")).to_be_hidden()
    assert page.evaluate("key => localStorage.getItem(key)", SEEN) == version
    assert page.evaluate(CLIPPED) == []
    assert card.locator(".update-card-body").bounding_box()["width"] >= 280

    # Keyboard: Tab reaches See everything new, Enter reads the notes of
    # every version since the one last run, in the same card.
    more = card.locator("[data-update-card-more]")
    for _ in range(40):
        if more.evaluate("node => node === document.activeElement"):
            break
        page.keyboard.press("Tab")
    assert more.evaluate("node => node === document.activeElement")
    page.keyboard.press("Enter")
    notes = card.locator(".update-card-notes")
    expect(notes).to_be_visible()
    headings = notes.locator(".update-card-release h3").all_inner_texts()
    assert len(headings) >= 2 and headings[0].startswith(f"CartoVox {version}")
    assert any(text.startswith("CartoVox 1.0.1") for text in headings)
    assert page.evaluate(CLIPPED) == []
    box = card.bounding_box()
    assert box["y"] + box["height"] <= page.viewport_size["height"] + 1 or atlas_page.viewport["name"] == "compact"
    card.locator("[data-update-card-back]").click()
    expect(card.locator(".update-card-highlights")).to_be_visible()

    # Esc puts it away and leaves the title screen up.
    card.locator("[data-update-card-close]").focus()
    page.keyboard.press("Escape")
    expect(card).to_have_count(0)
    expect(page.locator("#title-screen")).to_be_visible()

    # Once per version: the next launch opens on the menu alone.
    page.evaluate("key => sessionStorage.removeItem(key)", TITLE_SEEN)
    atlas_page.reload()
    page.locator("#title-screen").wait_for(state="visible")
    page.wait_for_function(
        "performance.getEntriesByName('cartovox.title.interactive').length === 1")
    # The version has been read and answered: nothing was asked to load.
    page.wait_for_function("""() => performance.getEntriesByType('resource')
      .some(entry => new URL(entry.name).pathname === '/api/app-info')""")
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert not page.evaluate("""() => performance.getEntriesByType('resource')
      .some(entry => new URL(entry.name).pathname.endsWith('/update-card.js'))""")
    expect(page.locator("#update-card")).to_have_count(0)

    # With the title screen skipped, the same card is a corner notice that
    # holds nothing up, and its × closes it.
    page = launch_updated(atlas_page, title=False)
    expect(page.locator("#title-screen")).to_be_hidden()
    notice = page.locator("#update-card.is-notice")
    expect(notice).to_be_visible()
    assert page.evaluate(CLIPPED) == []
    notice.locator("[data-update-card-close]").click()
    expect(page.locator("#update-card")).to_have_count(0)

    # A patch can offer the previous minor edition's tour to a returning author.
    page = launch_updated(atlas_page)
    card = page.locator("#update-card")
    card.locator("[data-update-card-tour]").click()
    expect(page.locator("#whats-new-modal")).to_be_visible()
    expect(page.locator("#update-card")).to_have_count(0)
    edition = page.evaluate("CartoVoxFirstRunTour.WHATS_NEW_EDITION")
    expect(page.locator("#whats-new-eyebrow")).to_have_text(f"What’s new in CartoVox {edition}")
    assert page.evaluate("key => localStorage.getItem(key)", WHATS_NEW) == edition
    page.keyboard.press("Escape")
    expect(page.locator("#whats-new-modal")).to_be_hidden()


WEBKIT_PROBE = textwrap.dedent("""
    import json, sys
    from playwright.sync_api import sync_playwright
    url, previous, shots = sys.argv[1], sys.argv[2], sys.argv[3]
    widths = {}
    with sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        for name, size in (("laptop", (1180, 720)), ("phone", (390, 844))):
            context = browser.new_context(viewport={"width": size[0], "height": size[1]})
            context.add_init_script('''(previous => {
              if (sessionStorage.getItem('probe')) return;
              localStorage.clear();
              localStorage.setItem('cartovox.tourSeenVersion.v1', previous);
              localStorage.setItem('cartovox.whatsNewSeen.v1', '1.0');
              localStorage.setItem('cartovox.capabilityTourDismissed.v1', 'true');
              sessionStorage.setItem('probe', '1');
            })(%s)''' % json.dumps(previous))
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded")
            card = page.locator("#update-card")
            card.wait_for(state="visible", timeout=30000)
            page.locator("#title-screen").evaluate("node => node.classList.add('is-settled')")
            card.scroll_into_view_if_needed()
            body = card.locator(".update-card-body").bounding_box()
            box = card.bounding_box()
            card.screenshot(path=f"{shots}/update-card-webkit-{name}.png")
            widths[name] = {"text": body["width"], "left": box["x"],
                            "right": box["x"] + box["width"], "window": size[0]}
            context.close()
        browser.close()
    print(json.dumps(widths))
""")


@pytest.mark.viewports("desktop", reason="one WebKit probe covers both window sizes")
def test_the_card_keeps_its_text_column_in_webkit(atlas_page, tmp_path):
    result = subprocess.run(
        [sys.executable, "-c", WEBKIT_PROBE, atlas_page.server.url, PREVIOUS, str(tmp_path)],
        capture_output=True, text=True, timeout=180)
    if result.returncode != 0 and "Executable doesn't exist" in result.stderr:
        pytest.skip("Playwright WebKit is not installed")
    assert result.returncode == 0, result.stderr[-2000:]
    widths = json.loads(result.stdout.strip().splitlines()[-1])
    for name, row in widths.items():
        assert row["text"] >= 280, (name, row)
        assert row["left"] >= 0 and row["right"] <= row["window"] + 0.5, (name, row)
        assert (tmp_path / f"update-card-webkit-{name}.png").stat().st_size > 0
