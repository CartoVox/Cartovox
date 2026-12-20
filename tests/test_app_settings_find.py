"""Find a setting: one search field across every App settings section."""
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"


@pytest.fixture
def settings(playwright_browser):
    page = playwright_browser.new_page(viewport={"width": 1280, "height": 800})
    body = ("<!doctype html><html><body><button data-app-settings-launcher>Settings</button>"
            + (WEB / "app-settings.html").read_text(encoding="utf-8") + "</body></html>")
    # A page of its own origin, so the dialog's reads of /api answer (404)
    # instead of failing as a blank page's would.
    page.route("http://cartovox.test/**", lambda route: route.fulfill(
        status=200, content_type="text/html", body=body)
        if route.request.url == "http://cartovox.test/" else route.fulfill(status=404, body="{}"))
    page.goto("http://cartovox.test/")
    page.add_style_tag(content=(WEB / "app-settings.css").read_text(encoding="utf-8"))
    page.add_script_tag(content=(WEB / "app-settings.js").read_text(encoding="utf-8"))
    page.add_script_tag(content=(WEB / "app-settings-surface.js").read_text(encoding="utf-8"))
    page.evaluate("""() => {
      const controller = AtlasAppSettings.install(window);
      window.surface = AtlasAppSettings.mountSurface(window, controller);
      window.surface.open();
    }""")
    try:
        yield page
    finally:
        page.close()


def shown_panels(page):
    return page.evaluate("""() => [...document.querySelectorAll('[data-settings-panel]')]
      .filter(panel => !panel.hidden).map(panel => panel.dataset.settingsPanel)""")


def test_the_search_field_is_where_focus_lands(settings):
    assert settings.evaluate("document.activeElement.id") == "app-settings-find"


def test_a_word_finds_its_settings_in_every_section(settings):
    settings.fill("#app-settings-find", "atlas")
    # The Theme field lists the Atlas palettes, and Your fonts names atlas
    # plates. Atlas build and memory settings also match under Creation and
    # Performance, and so does the new world's Map projection (Robinson is
    # "the classic atlas look").
    assert shown_panels(settings) == ["appearance", "creation", "performance"]
    assert settings.inner_text("#app-settings-find-count") == "8 settings found"
    settings.fill("#app-settings-find", "motion")
    assert shown_panels(settings) == ["accessibility"]
    # The licence and the release notes are documents, never results.
    settings.fill("#app-settings-find", "licence")
    assert "legal" not in shown_panels(settings)
    assert "releases" not in shown_panels(settings)


def test_a_sections_name_finds_all_of_it(settings):
    settings.fill("#app-settings-find", "accessibility")
    assert shown_panels(settings) == ["accessibility"]
    visible = settings.evaluate("""() => [...document.querySelectorAll(
      '#settings-panel-accessibility .settings-field')].filter(f => f.getClientRects().length).length""")
    assert visible == 5  # Text, motion, sound, explanations and shortcuts.


def test_no_match_says_so(settings):
    settings.fill("#app-settings-find", "zzzz")
    assert shown_panels(settings) == []
    assert settings.inner_text("#app-settings-find-count") == "No setting matches."


def test_escape_empties_the_search_before_it_closes_the_dialog(settings):
    settings.fill("#app-settings-find", "motion")
    settings.keyboard.press("Escape")
    assert settings.input_value("#app-settings-find") == ""
    assert shown_panels(settings) == ["appearance"]
    assert settings.evaluate("surface.isOpen()")
    settings.keyboard.press("Escape")
    assert not settings.evaluate("surface.isOpen()")


def test_choosing_a_section_leaves_the_search(settings):
    settings.fill("#app-settings-find", "atlas")
    settings.click('[data-settings-section="workspace"]')
    assert settings.input_value("#app-settings-find") == ""
    assert shown_panels(settings) == ["workspace"]


def test_accessibility_opens_the_shortcut_sheet(settings):
    settings.evaluate("""() => {
      window.AtlasCommand = {instance: {showCheat: open => { window.__sheet = open; }}};
    }""")
    settings.fill("#app-settings-find", "keyboard")
    assert shown_panels(settings) == ["accessibility"]
    settings.click("[data-open-shortcuts]")
    assert settings.evaluate("window.__sheet") is True
    assert not settings.evaluate("surface.isOpen()")


def test_first_open_explains_each_section_and_empty_search_offers_a_way_back(settings):
    tabs = settings.locator("[data-settings-section]")
    assert tabs.count() > 0
    assert all(tab.get_attribute("data-tip") for tab in tabs.all())
    field = settings.locator("#app-settings-find")
    field.fill("zzq no match")
    clear = settings.locator(".app-settings-panels [data-clear-settings-search]")
    assert clear.is_visible()
    clear.click()
    assert field.input_value() == ""
    assert settings.evaluate("document.activeElement.id") == "app-settings-find"
    assert shown_panels(settings) == ["appearance"]
