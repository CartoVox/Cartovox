"""The workspaces read in the reader's language when it was chosen before launch.

A language chosen in an earlier session loads after the page has drawn its
first words: the catalogue arrives a moment later. Words a script wrote
once, before it came, stayed English until the next language change: Make's
three choices, Scene Studio's new-scene form, the World map's tool tabs, a
panel toggle's "Hide Atlas plates" (2026-11-27 language sweep). This walks
every workspace after a reload in Polish (the longest words with German)
and asks untranslated_text.js for catalogue messages still showing in
English.
"""
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

UNTRANSLATED = (Path(__file__).with_name("untranslated_text.js")).read_text(encoding="utf-8")

#: Every workspace section an author reaches from the bar: (workspace, tab).
SECTIONS = (
    ("home", "archive"), ("discover", "discover"), ("create", "explorer"),
    ("create", "history"), ("world", "studio"), ("world", "atlas"),
    ("world", "travel"), ("world", "campaign"), ("world", "scenes"),
    ("write", "chronicle"), ("write", "dossier"), ("write", "manuscript"),
    ("make", "make"),
)

#: The World map's tools whose panels share the tool tabs; opening two
#: shows the row of tabs.
TOOLS = ("btn-nations", "btn-regions")


def _english(page, language):
    return page.evaluate(UNTRANSLATED, {"root": "body", "language": language, "suspects": False})


@pytest.mark.viewports("desktop", reason="the words are the same at every size")
def test_every_workspace_reads_polish_when_polish_was_chosen_before_launch(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance: {language: 'pl'}})")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'pl'")
    atlas_page.open_fixture_world()
    problems = []
    for workspace, tab in SECTIONS:
        page.locator(f'.workspace-btn[data-workspace="{workspace}"]:visible').first.click()
        target = page.locator(f"#tab-{tab}")
        if "active" not in (target.get_attribute("class") or "").split():
            page.locator(f'.tab-btn[data-tab="{tab}"]:visible').first.click()
        page.locator(f"#tab-{tab}.active").wait_for(state="visible")
        problems += [f"[{tab}] {row['where']} {row['selector']}: {row['text']!r}"
                     for row in _english(page, "pl")]
        if tab == "scenes":
            # Scene Studio is its own page in a frame, with its own catalogue.
            page.frame_locator("#scenes-frame").locator("#scene-size-note").wait_for(state="visible")
            studio = page.frame(url=lambda url: "scene-studio.html" in url)
            studio.wait_for_function("document.documentElement.lang === 'pl'")
            problems += [f"[scene studio] {row['where']} {row['selector']}: {row['text']!r}"
                         for row in _english(studio, "pl")]
    atlas_page.open_workspace("world", "studio")
    for tool in TOOLS:
        atlas_page.open_world_tool(tool)
    page.locator(".map-tool-tabs .map-tool-tab").nth(1).wait_for(state="visible")
    problems += [f"[tools] {row['where']} {row['selector']}: {row['text']!r}"
                 for row in _english(page, "pl")]
    assert not problems, "English left in a Polish interface:\n" + "\n".join(problems)
