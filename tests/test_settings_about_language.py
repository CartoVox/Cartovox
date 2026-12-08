"""Settings › Updates › About speaks the reader's language.

The labels were plain English in every language, and "Build" would have
picked up the catalogue's verb ("Aufbauen"), so it has its own noun key,
`Build|app`. The copied support text stays English.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def german():
    data = json.loads((WEB / "locales" / "de.json").read_text(encoding="utf-8"))
    return data.get("messages", data)


@pytest.fixture
def about(playwright_browser):
    page = playwright_browser.new_page(viewport={"width": 1280, "height": 800})
    body = ("<!doctype html><html><body><button data-app-settings-launcher>Settings</button>"
            + (WEB / "app-settings.html").read_text(encoding="utf-8") + "</body></html>")
    page.route("http://cartovox.test/**", lambda route: route.fulfill(
        status=200, content_type="text/html; charset=utf-8", body=body)
        if route.request.url == "http://cartovox.test/" else route.fulfill(status=404, body="{}"))
    page.goto("http://cartovox.test/")
    page.evaluate("""(german) => {
      window.language = 'en';
      window.AtlasInterfaceLanguage = {
        t: key => window.language === 'de' && german[key] ? german[key] : key.replace(/\\|[a-z0-9-]+$/, ''),
      };
    }""", german())
    page.add_script_tag(content=(WEB / "app-settings.js").read_text(encoding="utf-8"))
    page.add_script_tag(content=(WEB / "app-settings-surface.js").read_text(encoding="utf-8"))
    page.evaluate("""() => {
      localStorage.clear();
      window.controller = AtlasAppSettings.install(window);
      window.surface = AtlasAppSettings.mountSurface(window, window.controller);
      window.dispatchEvent(new CustomEvent('atlas:desktop-info', {detail: {
        version: '1.1.5', packaged: true, platform: 'macOS', architecture: 'arm64',
        worlds_path: '/w', data_path: '/d', logs_path: '/l'}}));
    }""")
    try:
        yield page
    finally:
        page.close()


def labels(page):
    return page.evaluate("""() => [
      ...[...document.querySelectorAll('#settings-about dt, #settings-about dd')].map(node => node.textContent),
      ...[...document.querySelectorAll('#settings-data-paths span')].map(node => node.textContent)]""")


def test_about_labels_follow_a_live_language_switch(about):
    about.wait_for_function("() => document.querySelectorAll('#settings-about dt').length === 3")
    assert labels(about) == ["Version", "1.1.5", "Build", "Installed app", "Platform", "macOS · arm64",
                             "Worlds", "App data", "Logs"]
    about.evaluate("""() => { window.language = 'de';
      window.dispatchEvent(new CustomEvent('atlas:interface-language-changed', {detail: {language: 'de'}})); }""")
    assert labels(about) == ["Version", "1.1.5", "Ausführungsart", "Installierte App", "Plattform",
                             "macOS · arm64", "Welten", "App-Daten", "Protokolle"]


def test_build_has_a_noun_key_apart_from_the_verb():
    messages = german()
    assert messages["Build"] == "Aufbauen"
    assert messages["Build|app"] not in ("", messages["Build"])


@pytest.mark.parametrize(("locale", "word"), [
    ("en", "unknown"), ("de", "unbekannt"), ("es", "desconocida"),
    ("fr", "inconnue"), ("pl", "nieznana"), ("pt", "desconhecida"),
])
def test_unknown_version_matches_the_version_label(locale, word):
    messages = json.loads((WEB / "locales" / f"{locale}.json").read_text(encoding="utf-8"))["messages"]
    assert messages["unknown|version"] == word
