"""Actual Chromium author controls in the existing market editor and CSS."""
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('width,height', [(1440, 900), (1280, 800), (390, 844)])
def test_town_specialty_controls_all_settlements_restore_and_save_failure(playwright_browser, width, height):
    context = playwright_browser.new_context(viewport={'width': width, 'height': height})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.set_content('''<meta name="viewport" content="width=device-width, initial-scale=1">
      <div id="lore-editor" style="max-width:390px;padding:12px;box-sizing:border-box">
      <div class="le-group"><label>Realm<select id="le-realm-select"><option value="r1">Realm</option></select></label></div>
      <div id="le-regiments"></div></div>''')
    page.add_style_tag(path=str(ROOT / 'web/styles.css'))
    page.add_script_tag(path=str(ROOT / 'web/market-editor.js'))
    page.evaluate('''() => {
      const names = {C1: 'Capital', ...Object.fromEntries(Array.from({length: 12}, (_, i) => ['t' + (i + 1), 'Town ' + (i + 1)]))};
      window.testState = {loreOverrides: {notes: {private: 'Kept note'}, markets: {edits: {market_other: {notes: 'Other realm'}}}},
        activeWorldData: {summary: {names: {cities: names}}, lore: {realms: [{id:'r1', name:'Realm'}], markets: [{
          id:'market_C1', settlement:'C1', name:'Capital', realm_id:'r1', towns:Array.from({length:11}, (_,i) => 't'+(i+1)),
          supply:{wine:1}, generated_supply:{wine:1}, famous_for:'Wine', generated_famous_for:'Wine',
          specialties:[{settlement:'t1', name:'Town wine', good:'wine', description:'Generated proposal'}]}]}}};
      window.failSave = false; window.saved = [];
      const escapeHtml = value => String(value).replace(/[&<>"']/g, ch => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[ch]));
      window.editor = AtlasMarketEditor.create({document, state:testState, escapeHtml, save: async () => {
        if (failSave) return false;
        saved.push(JSON.parse(JSON.stringify(testState.loreOverrides)));
        return true;
      }});
      editor.render();
    }''')
    assert page.locator('#le-specialty-town option').count() == 13  # no six-town cutoff, no-market t12 included
    page.locator('#le-specialty-town').select_option('t12')
    assert 'None recorded' in page.locator('#le-specialty-fields').inner_text()
    page.locator('[data-town-specialty-name]').fill('<script>Clockwork birds</script>')
    page.locator('[data-town-specialty-description]').fill('Author narrative; no production claim.')
    page.locator('#le-specialty-town').select_option('t1')
    assert 'Town wine' in page.locator('#le-specialty-fields').inner_text()
    page.locator('[data-town-specialty-name]').fill('Festival bells')
    page.locator('#le-specialty-town').select_option('t12')
    assert page.locator('[data-town-specialty-name]').input_value() == '<script>Clockwork birds</script>'
    page.evaluate('failSave = true')
    page.locator('#le-markets-keep').click()
    assert 'draft is still here' in page.locator('#le-markets-status').inner_text()
    assert page.evaluate('testState.loreOverrides.markets.town_specialties || null') is None
    assert not page.locator('#le-markets-keep').is_disabled()
    assert page.locator('[data-town-specialty-name]').input_value() == '<script>Clockwork birds</script>'
    page.evaluate('failSave = false')
    page.locator('#le-markets-keep').click()
    assert 'Town specialties kept' in page.locator('#le-markets-status').inner_text()
    saved = page.evaluate('saved.at(-1)')
    assert page.locator('#le-markets-keep').is_disabled()
    assert set(saved['markets']['town_specialties']) == {'t1', 't12'}
    assert saved['markets']['edits']['market_other']['notes'] == 'Other realm'
    assert saved['notes']['private'] == 'Kept note'
    assert not page.locator('#le-specialty-fields script').count()
    # Restore one town without altering another town or either market.
    page.locator('[data-specialty-default]').click()
    page.locator('#le-markets-keep').click()
    after = page.evaluate('saved.at(-1)')
    assert set(after['markets']['town_specialties']) == {'t1'}
    assert after['markets']['edits'] == saved['markets']['edits']
    # Browser reload of the renderer reads saved author values from stable IDs.
    page.evaluate('editor.render()')
    page.locator('#le-specialty-town').select_option('t1')
    assert page.locator('[data-town-specialty-name]').input_value() == 'Festival bells'
    assert 'Town wine' in page.locator('#le-specialty-fields').inner_text()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    evidence = os.environ.get('TOWN_SPECIALTY_EVIDENCE')
    if evidence:
        target = Path(evidence)
        target.mkdir(parents=True, exist_ok=True)
        page.locator('#le-town-specialties').scroll_into_view_if_needed()
        page.screenshot(path=str(target / f'browser-{width}x{height}.png'), full_page=True)
        (target / f'browser-{width}x{height}.json').write_text(json.dumps({'viewport':[width,height], 'saved': saved, 'restored': after,
            'town_count':13, 'browser':'Chromium', 'errors':errors, 'scope':'real module and stylesheet in isolated DOM; save callback harness'}, indent=2))
    assert not errors
    context.close()


def test_choosing_another_realm_keeps_unkept_currency_and_specialty_edits(playwright_browser):
    context = playwright_browser.new_context(viewport={'width': 1280, 'height': 800})
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.set_content('''<div id="lore-editor"><div class="le-group"><label>Realm<select id="le-realm-select">
      <option value="r1">First</option><option value="r2">Second</option></select></label></div>
      <div id="le-regiments"></div></div>''')
    page.add_script_tag(path=str(ROOT / 'web/market-editor.js'))
    page.evaluate('''() => {
      const market = (id, realm, town) => ({id, settlement: town, name: id, realm_id: realm, towns: [], supply: {wine: 1},
        generated_supply: {wine: 1}, famous_for: 'Wine', generated_famous_for: 'Wine', specialties: []});
      window.testState = {loreOverrides: {}, activeWorldData: {summary: {names: {cities: {C1: 'Capital', C2: 'Port'}}},
        lore: {realms: [{id: 'r1', name: 'First'}, {id: 'r2', name: 'Second'}],
               markets: [market('market_C1', 'r1', 'C1'), market('market_C2', 'r2', 'C2')]}}};
      window.saved = [];
      window.editor = AtlasMarketEditor.create({document, state: testState, escapeHtml: value => String(value),
        save: async () => { saved.push(JSON.parse(JSON.stringify(testState.loreOverrides))); return true; }});
      editor.render();
    }''')
    page.locator('summary', has_text='World currency for suggested prices').click()
    page.locator('#le-currency-name').fill('silver crowns')
    page.locator('#le-specialty-town').select_option('C2')
    page.locator('[data-town-specialty-name]').fill('Harbour lanterns')
    page.locator('#le-realm-select').select_option('r2')
    assert page.locator('#le-currency-name').input_value() == 'silver crowns'
    page.locator('#le-specialty-town').select_option('C2')
    assert page.locator('[data-town-specialty-name]').input_value() == 'Harbour lanterns'
    assert not page.locator('#le-markets-keep').is_disabled()
    page.locator('#le-markets-keep').click()
    kept = page.evaluate('saved.at(-1).markets')
    assert kept['currency']['name'] == 'silver crowns'
    assert kept['town_specialties'] == {'C2': {'name': 'Harbour lanterns', 'description': ''}}
    # With nothing unkept, choosing a realm shows the saved values as before.
    page.locator('#le-realm-select').select_option('r1')
    assert page.locator('#le-markets-keep').is_disabled()
    assert page.locator('#le-currency-name').input_value() == 'silver crowns'
    assert not errors
    context.close()
