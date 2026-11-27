"""Server-written sentences and script-built names follow the interface language.

The Travel journal's days are written on the server and carry their message
beside the English (world/ui_text.py); the map dock and the open map's names
are set as the page loads, before the reader's catalogue arrives; the
Gallery dates its sheets in a script. In German none of them stays English.
"""
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_journal_map_controls_and_gallery_read_in_german(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    english_viewport = page.locator('#map-viewport').get_attribute('aria-label')
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(page.locator('html')).to_have_attribute('lang', 'de')

    # The dock and the open map were named in English before German loaded.
    expect(page.locator('#map-dock-corner')).to_have_attribute('aria-label', 'Kartenansicht')
    expect(page.locator('#btn-map-toolbar')).to_have_attribute('aria-label', 'Werkzeugleiste')
    expect(page.locator('#map-dock')).to_have_attribute('aria-label', 'Karten-Werkzeugleiste')
    expect(page.locator('#map-dock-grip')).to_have_attribute('aria-label', 'Werkzeugleiste verschieben')
    german_viewport = page.evaluate("""() => {
      const live = globalThis.__atlasInterfaceLanguage;
      const view = document.getElementById('map-view-name').textContent;
      return live.t('{map} map', { map: view });
    }""")
    assert german_viewport != english_viewport
    expect(page.locator('#map-viewport')).to_have_attribute('aria-label', german_viewport)

    evidence = page.locator('#active-map-evidence-definition')
    expect(evidence).to_contain_text("Ein Wert, den Wetter")
    expect(page.locator('#active-map-evidence-limitation')).to_contain_text("Im Simulationsraster gespeichert")

    # The journal's days are said from the messages the server sent.
    atlas_page.open_fixture_journey_setup()
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option('s1')
    with page.expect_response(lambda response: '/travel/route' in response.url) as response:
        page.locator('#travel-solve').click()
    solved = response.value.json()
    days = page.locator('#travel-journal li')
    expect(days).to_have_count(len(solved['journal']))
    first, last = solved['journal'][0], solved['journal'][-1]
    assert first['text'].startswith('Through ') and last['text'].endswith("; journey's end.")
    # With a campaign open, each day is also headed with the campaign's own
    # dates (b204b70d2), in German too.
    head = days.first.locator('strong')
    expect(head).to_contain_text(first['title'].replace('Days', 'Tage').replace('Day', 'Tag'))
    expect(head).to_contain_text('Monat 1, Tag 1')
    expect(days.first.locator('span')).to_have_text(re.compile(r'^(Durch|Über|Entlang) '))
    expect(days.last.locator('span')).to_have_text(re.compile(r'; Ziel erreicht\.$'))

    # The Gallery's sheets are dated in German.
    page.evaluate("switchTab('gallery')")
    card = page.locator('#gallery-grid .gallery-card').first
    expect(card.locator('small')).to_contain_text('Gezeichnet am ')
    expect(page.locator('#gallery-count')).to_contain_text('Blätter in 1 Welt')
