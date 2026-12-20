"""The studio pages that open on their own show the app's tooltip.

The owner (20 Dec): "In the city generator, the tools on the left hand side
don't show text on hover, so it's hard to know what each one does." The tool
rail is icons and a key; its words were native titles, which the desktop
webview does not reliably show. The main window has one styled tooltip
(web/ui-hints.js) for every title and data-tip; City Builder, Scene Studio,
Tabletop and the Empire Builder now load it too (with their notes left
standing: `data-no-hints`). Each page here is hovered at one titled control
and the styled tip must be on screen, in the page's theme, saying the title's
words -- in German for the city tools as well, and inside the app window's
frame, where the owner met it.
"""
import pytest
from playwright.sync_api import expect

from conftest import FIXTURE_ID
from test_standalone_scene_flow import navigating, studio_frame

pytestmark = pytest.mark.e2e

TIP = '.ui-tip.is-visible'

#: The city tools, their English and German tips (tools/localisation/messages.tsv).
CITY_TOOLS = (
    ('select', 'Select and move (V)', 'Auswählen und verschieben (V)'),
    ('district', 'Paint districts (D; F to fill)', 'Viertel malen (D; F zum Füllen)'),
    ('arterial', 'Draw arterial roads (A)', 'Hauptstraßen zeichnen (A)'),
    ('walls', 'Wall circuits and gates (W)', 'Mauerringe und Tore (W)'),
    ('plaza', 'Place squares (P)', 'Plätze setzen (P)'),
    ('landmark', 'Place landmarks (L)', 'Wahrzeichen setzen (L)'),
    ('terrain', 'Shape the ground (T)', 'Gelände formen (T)'),
)

#: One titled control per page, visible as the page first opens.
PAGES = {
    'city-builder': ('/city-builder.html', '[data-tool="district"]', 'Paint districts (D; F to fill)'),
    'scene-studio': ('/scene-studio.html', '#scene-settlement-from-world',
                     "The town's own terrain, water and roads shape the plan"),
    'tabletop': ('/tabletop.html', '#tabletop-players', 'Choose a saved scene above.'),
    'empire-sim': (f'/empire-sim.html?world={FIXTURE_ID}', '#btn-zoom-in', 'Zoom in'),
}


def hover_tip(page, selector, text):
    """Hover a control from somewhere neutral; its styled tip says `text`,
    on screen, drawn from the page's tip tokens, and leaves with the pointer."""
    page.mouse.move(1, 1)
    expect(page.locator(TIP)).to_have_count(0)
    page.locator(selector).first.hover(force=True)
    tip = page.locator(TIP)
    expect(tip).to_have_text(text)
    box = tip.bounding_box()
    size = page.viewport_size
    assert box and box['x'] >= 0 and box['y'] >= 0, box
    assert box['x'] + box['width'] <= size['width'] and box['y'] + box['height'] <= size['height'], (box, size)
    look = tip.evaluate("""el => { const s = getComputedStyle(el), root = getComputedStyle(document.documentElement);
      return {bg: s.backgroundColor, opacity: s.opacity, position: s.position,
              want: root.getPropertyValue('--tip-bg').trim()}; }""")
    assert look['position'] == 'fixed' and look['want'], look
    assert look['bg'] not in ('rgba(0, 0, 0, 0)', 'transparent'), look
    # The native title is gone, so the webview cannot draw a second tip.
    assert page.locator(selector).first.get_attribute('title') is None
    page.mouse.move(1, 1)
    expect(page.locator(TIP)).to_have_count(0)


@pytest.mark.parametrize('name', sorted(PAGES))
def test_each_studio_page_shows_the_styled_tip(atlas_page, name):
    page = atlas_page.page
    path, selector, text = PAGES[name]
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + path)
    page.locator(selector).first.wait_for(state='visible', timeout=60000)
    page.wait_for_function('!!window.AtlasUiHints?.instance')
    hover_tip(page, selector, text)
    # Notes stay where the page was designed: nothing folds behind a mark.
    assert page.locator('.hint-mark').count() == 0
    assert page.locator('.hint-collapsed').count() == 0


def test_every_city_tool_names_itself_and_its_key_in_english_and_german(atlas_page):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
    page.locator('#city-tools').wait_for(state='visible')
    page.wait_for_function('!!window.AtlasUiHints?.instance')
    for tool, english, _german in CITY_TOOLS:
        hover_tip(page, f'#city-tools [data-tool="{tool}"]', english)
    # Beside the rail, not over the next tool down.
    page.locator('#city-tools [data-tool="district"]').hover()
    expect(page.locator(TIP)).to_be_visible()
    tool = page.locator('#city-tools [data-tool="district"]').bounding_box()
    tip = page.locator(TIP).bounding_box()
    assert tip['x'] >= tool['x'] + tool['width'], (tool, tip)

    page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    page.wait_for_function("document.documentElement.lang === 'de'")
    for tool, _english, german in CITY_TOOLS:
        hover_tip(page, f'#city-tools [data-tool="{tool}"]', german)
    page.evaluate("window.__atlasInterfaceLanguage.set('en')")


def test_keyboard_focus_shows_the_tip_on_a_studio_page(atlas_page):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/empire-sim.html?world={FIXTURE_ID}')
    page.locator('#btn-zoom-out').wait_for(state='visible', timeout=60000)
    page.wait_for_function('!!window.AtlasUiHints?.instance')
    page.locator('#btn-zoom-out').focus()
    page.keyboard.press('Tab')
    expect(page.locator('#btn-zoom-in')).to_be_focused()
    expect(page.locator(TIP)).to_have_text('Zoom in')


def test_the_city_tools_explain_themselves_inside_the_app_window(atlas_page):
    """Where the owner met it: the builder in its frame in the app window."""
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.evaluate("""() => { const a = document.createElement('a'); a.href = '/city-builder.html';
      a.id = 'journey-open-city'; a.textContent = 'Open city'; document.body.append(a); }""")
    page.locator('#journey-open-city').click()
    frame = studio_frame(atlas_page, 'settlement')
    frame.locator('#city-tools').wait_for(state='visible')
    frame.wait_for_function('!!window.AtlasUiHints?.instance')
    frame.locator('#city-tools [data-tool="walls"]').hover()
    tip = frame.locator(TIP)
    expect(tip).to_have_text('Wall circuits and gates (W)')
    # Inside the frame's own box, so the frame cannot clip it.
    box = tip.bounding_box()
    host = page.locator('#settlement-frame').bounding_box()
    assert host['x'] <= box['x'] and box['x'] + box['width'] <= host['x'] + host['width'], (box, host)
    assert host['y'] <= box['y'] and box['y'] + box['height'] <= host['y'] + host['height'], (box, host)
