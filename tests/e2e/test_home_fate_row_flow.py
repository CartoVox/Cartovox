"""The home-fate choices are their own labelled row under the planet types.

Create › Describe › Planet: Living world / Ruined home / Recovering home
used to flatten into the Planet type grid as a loose cell after "Dim star",
with their heading below them. They belong in a row of their own, under the
types, with a visible translated heading and a hover explanation on each
choice. This journey measures that row in English and German at desktop.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

LOCALES = Path(__file__).resolve().parents[2] / "web" / "locales"
MESSAGES = ("After a fall", "Living world", "Ruined home", "Recovering home")


def _expected(language: str) -> dict[str, str]:
    catalog = json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))
    return {key: catalog["messages"][key] for key in MESSAGES}


def _open_planet(atlas_page) -> None:
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start-question").is_visible():
        page.locator('#create-start-choices [data-route-choice="generate"]').click()
    page.locator("#brief-tab-planet").click()
    page.locator("#brief-section-planet").wait_for(state="visible")
    page.locator("#home-fate-pills").wait_for(state="visible")


def _row(page) -> dict:
    return page.evaluate("""() => {
      const pills = document.getElementById('home-fate-pills');
      const row = pills.closest('.archetypes');
      const label = row.querySelector('.field-label');
      const copy = label.cloneNode(true);
      copy.querySelectorAll('.hint-mark').forEach(mark => mark.remove());
      const box = node => node.getBoundingClientRect();
      const buttons = [...pills.querySelectorAll('[data-home-fate]')];
      const planets = [...document.querySelectorAll('#planet-pills .pill-btn')];
      return {
        label: copy.textContent.trim(),
        display: getComputedStyle(row).display,
        gridColumn: getComputedStyle(row).gridColumn,
        labelBottom: box(label).bottom,
        pillsTop: box(pills).top,
        pillsParentIsRow: pills.parentElement === row,
        rowBelowTypes: Math.min(...buttons.map(button => box(button).top))
          > Math.max(...planets.map(button => box(button).bottom)),
        pillsInOneRow: Math.max(...buttons.map(button => box(button).top))
          - Math.min(...buttons.map(button => box(button).top)) < 2,
        texts: buttons.map(button => button.textContent.trim()),
        tips: buttons.map(button => (button.getAttribute('data-tip')
          || button.getAttribute('title') || '').trim()),
      };
    }""")


@pytest.mark.viewports("desktop", reason="the Create Planet sheet's row placement")
def test_home_fate_choices_have_their_own_labelled_row(atlas_page):
    page = atlas_page.page
    page.wait_for_function("() => window.AtlasUiHints")
    _open_planet(atlas_page)
    for language in ("en", "de"):
        page.evaluate("language => atlasAppSettings.set({appearance:{language}})", language)
        page.wait_for_function("language => document.documentElement.lang === language", arg=language)
        page.wait_for_timeout(300)
        result = _row(page)
        expected = _expected(language)
        assert result["label"] == expected["After a fall"], (language, result["label"])
        assert result["texts"] == [expected[key] for key in MESSAGES[1:]], (language, result["texts"])
        assert result["display"] != "contents" and result["pillsParentIsRow"], result
        assert result["gridColumn"].replace(" ", "") == "1/-1", result["gridColumn"]
        assert result["rowBelowTypes"], "the home-fate row is still inside the planet type grid"
        assert result["pillsInOneRow"], "the home-fate choices wrapped on desktop"
        assert result["labelBottom"] <= result["pillsTop"] + 1, "the heading is below its choices"
        for tip, text in zip(result["tips"], result["texts"]):
            assert tip and tip != text, (language, text, tip)
