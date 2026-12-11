"""The capability tour's untried tools, counted in the World workspace.

The suite's start-up script dismisses the line so no other journey has to
step round it; these journeys put it back.
"""

import json
import re

import pytest


pytestmark = pytest.mark.e2e


def _show_the_line(atlas_page):
    page = atlas_page.page
    page.evaluate("""() => localStorage.setItem('cartovox.untriedTools.v1',
        JSON.stringify({ tried: [], dismissed: false }))""")
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.locator("#untried-tools").wait_for(state="visible")
    return page


def _count(page):
    text = page.locator("#untried-tools-count").text_content()
    match = re.fullmatch(r"(\d+) tools to try", text)
    assert match, text
    return int(match.group(1))


def test_using_a_tool_retires_it_and_opening_the_list_moves_nothing(atlas_page):
    page = _show_the_line(atlas_page)
    start = _count(page)
    assert start >= 9
    before = page.evaluate("""() => ['#map-viewport', '#world-task-rail',
        '#untried-tools-toggle'].map(sel =>
          JSON.stringify(document.querySelector(sel).getBoundingClientRect()))""")

    tray = page.locator("#untried-tools-list")
    page.locator("#untried-tools-toggle").click()
    tray.wait_for(state="visible")
    after = page.evaluate("""() => ['#map-viewport', '#world-task-rail',
        '#untried-tools-toggle'].map(sel =>
          JSON.stringify(document.querySelector(sel).getBoundingClientRect()))""")
    assert after == before, "opening the list moved the map or the line"
    rail = json.loads(before[1])
    line = json.loads(before[2])
    assert line["left"] >= rail["right"], "the line sits on the World/Maps pill"
    tray_items = tray.locator("[data-untried-task]")
    help_items = page.locator("#help-untried-tools-items [data-untried-task]")
    assert tray_items.count() == start
    read_ids = "(items) => items.map(item => item.dataset.untriedTask)"
    assert help_items.evaluate_all(read_ids) == tray_items.evaluate_all(read_ids)

    # Being sent to the Tools menu is not having used it.
    tray.locator('[data-untried-task="tools_overview"]').click()
    page.locator("#map-tools-menu[open]").wait_for(state="attached")
    assert _count(page) == start

    # Opening it yourself is.
    page.locator("#map-tools-menu > summary").click()
    page.locator("#map-tools-menu > summary").click()
    page.wait_for_function(
        f"() => document.getElementById('untried-tools-count')"
        f".textContent === '{start - 1} tools to try'")
    assert _count(page) == start - 1
    assert tray_items.count() == start - 1
    assert help_items.evaluate_all(read_ids) == tray_items.evaluate_all(read_ids)
    stored = json.loads(page.evaluate(
        "() => localStorage.getItem('cartovox.untriedTools.v1')"))
    assert stored["tried"] == ["tools_overview"]


def test_dismissing_the_line_is_remembered(atlas_page):
    page = _show_the_line(atlas_page)
    page.locator("#untried-tools-dismiss").click()
    page.locator("#untried-tools").wait_for(state="hidden")
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.wait_for_function("() => untriedToolsDomain.isDismissed() === true")
    assert not page.locator("#untried-tools").is_visible()


def test_the_line_moves_aside_when_the_pill_grows(atlas_page):
    """A region world's home map adds "Show the planet" to the pill after the
    line is placed; the line sat on Chronicle (QA116S turn 3)."""
    page = _show_the_line(atlas_page)
    page.evaluate("""() => {
      const wide = document.createElement('span');
      wide.id = 'qa-wide-pill-part';
      wide.style.cssText = 'display:inline-block;width:180px';
      document.getElementById('world-task-rail').appendChild(wide);
    }""")
    page.wait_for_function("""() => {
      const rail = document.getElementById('world-task-rail').getBoundingClientRect();
      const line = document.getElementById('untried-tools-toggle').getBoundingClientRect();
      return line.left >= rail.right;
    }""", timeout=5_000)
