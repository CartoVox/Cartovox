"""Your defaults (M3): the Settings block that lists every saved default.

The vector map and map look rows come from the app's preferences; the Create
rows are Create's own controls (stand-ins here), so Forget and Restore
defaults move those controls and Create's change handler keeps its record.
"""
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"

#: Create's controls, as index.html has them, reduced to what Settings binds.
CREATE_CONTROLS = """
<div id="create-stand-ins">
  <input type="radio" name="header-tier" value="sketch">
  <input type="radio" name="header-tier" value="quick">
  <input type="radio" name="header-tier" value="full" checked>
  <input type="checkbox" id="header-atlas" checked>
  <select id="header-map-projection">
    <option value="equirectangular">Stretched</option>
    <option value="equal-earth" selected>Equal Earth</option>
    <option value="robinson">Robinson</option>
  </select>
</div>
"""


@pytest.fixture
def settings(playwright_browser):
    page = playwright_browser.new_page(viewport={"width": 1280, "height": 800})
    body = ("<!doctype html><html><body><button data-app-settings-launcher>Settings</button>"
            + CREATE_CONTROLS
            + (WEB / "app-settings.html").read_text(encoding="utf-8") + "</body></html>")
    page.route("http://cartovox.test/**", lambda route: route.fulfill(
        status=200, content_type="text/html; charset=utf-8", body=body)
        if route.request.url == "http://cartovox.test/" else route.fulfill(status=404, body="{}"))
    page.goto("http://cartovox.test/")
    page.add_style_tag(content=(WEB / "app-settings.css").read_text(encoding="utf-8"))
    page.add_script_tag(content=(WEB / "app-settings.js").read_text(encoding="utf-8"))
    page.add_script_tag(content=(WEB / "app-settings-surface.js").read_text(encoding="utf-8"))
    page.evaluate("""() => {
      window.createChanges = [];
      for (const control of document.querySelectorAll('#create-stand-ins input, #create-stand-ins select')) {
        control.addEventListener('change', event => window.createChanges.push(
          [event.target.id || event.target.name, event.target.type === 'checkbox'
            ? event.target.checked : event.target.value]));
      }
      localStorage.clear();
      window.controller = AtlasAppSettings.install(window);
      window.surface = AtlasAppSettings.mountSurface(window, window.controller);
    }""")
    try:
        yield page
    finally:
        page.close()


def rows(page):
    return page.evaluate("""() => [...document.querySelectorAll('#settings-your-defaults-list li')]
      .map(row => [row.querySelector('span').textContent, row.querySelector('button').dataset.forgetDefault])""")


def test_nothing_saved_says_how_to_save(settings):
    settings.evaluate("surface.open('creation')")
    assert rows(settings) == []
    assert settings.is_visible("#settings-your-defaults-empty")


def test_saved_defaults_are_listed_in_plain_words_and_forgotten_one_by_one(settings):
    settings.evaluate("""() => {
      controller.set({ defaults: {
        vectorMap: { style: 'sea-chart', format: 'pdf', size: 'custom', pageWidth: '600',
                     pageHeight: '900', pageUnit: 'mm', seaChartProjection: 'waterman' },
        mapLook: { map_style: 'ink_wash' } } });
      document.getElementById('header-map-projection').value = 'robinson';
      document.getElementById('header-atlas').checked = false;
      surface.open('creation');
    }""")
    assert rows(settings) == [
        ["Illustrated atlas: Off", "create:gen-atlas"],
        ["Map projection: Robinson · the classic atlas look", "create:gen-map-projection"],
        ["Vector map sheet look: Sea chart for print", "vectorMap:style"],
        ["Vector map format: PDF, one page", "vectorMap:format"],
        ["Vector map sheet size: Custom poster size, 600 x 900 mm",
         "vectorMap:size,pageUnit,pageWidth,pageHeight"],
        ["Sea chart projection: Waterman butterfly", "vectorMap:seaChartProjection"],
        ["Map look for new worlds: Ink and wash", "mapLook:map_style"],
    ]
    assert not settings.is_visible("#settings-your-defaults-empty")
    # The Settings projection is Create's own control, shown.
    assert settings.input_value('select[name="gen-map-projection"]') == "robinson"

    settings.click('[data-forget-default="vectorMap:size,pageUnit,pageWidth,pageHeight"]')
    settings.click('[data-forget-default="mapLook:map_style"]')
    settings.click('[data-forget-default="create:gen-map-projection"]')
    saved = settings.evaluate("controller.get().defaults")
    assert saved == {"vectorMap": {"style": "sea-chart", "format": "pdf",
                                   "seaChartProjection": "waterman"}}
    # Forget moved Create's control the way the author would, so Create saves it.
    assert settings.evaluate("document.getElementById('header-map-projection').value") == "equal-earth"
    assert ["header-map-projection", "equal-earth"] in settings.evaluate("createChanges")
    assert settings.inner_text("#app-settings-status") == "Default forgotten"


def test_restore_defaults_clears_the_block_and_nothing_else(settings):
    settings.evaluate("""() => {
      controller.set({ appearance: { units: 'imperial' },
                       defaults: { vectorMap: { format: 'pdf' }, mapLook: { shallows: 'flat' } } });
      document.getElementById('header-atlas').checked = false;
      document.querySelector('input[name="header-tier"][value="sketch"]').checked = true;
      surface.open('creation');
    }""")
    assert len(rows(settings)) == 4
    settings.click('#settings-your-defaults [data-settings-reset-section="defaults"]')
    assert rows(settings) == []
    assert settings.evaluate("controller.get().defaults") == {}
    assert settings.evaluate("controller.get().appearance.units") == "imperial"
    assert settings.evaluate("document.getElementById('header-atlas').checked") is True
    assert settings.evaluate(
        "document.querySelector('input[name=\"header-tier\"]:checked').value") == "full"
    assert settings.inner_text("#app-settings-status") == (
        "Your defaults restored: vector maps, map look and new world choices.")
