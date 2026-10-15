"""Author currency presentation leaves the relative market model intact."""
import copy
import json
from pathlib import Path

import pytest

from tests.test_markets import marketed
from world import markets
from world.codex import _write_trade
from world.lore_override import save_lore_overrides, get_lore_overrides


def test_currency_persists_reapplies_resets_without_changing_model_or_narrative(tmp_path):
    summary, lore = marketed()
    lore['trade'] = {'currency_system': 'Shell debts, negotiated by the tide.'}
    markets.apply(lore, {})
    baseline = copy.deepcopy(lore)
    currency = {'name': 'silver crowns', 'per_index': 3, 'bases': {'grain': '1 sack of 20 kg'}}
    save_lore_overrides(str(tmp_path), {'markets': {'currency': currency}})
    overrides = get_lore_overrides(str(tmp_path))['markets']
    markets.apply(lore, overrides)
    assert lore['trade']['currency_system'] == baseline['trade']['currency_system']
    for original, current in zip(baseline['markets'], lore['markets']):
        for good, price in current['prices'].items():
            assert {key: value for key, value in price.items() if key != 'suggested_currency'} == original['prices'][good]
            quote = price['suggested_currency']
            assert quote['amount'] == (round(price['price'] * 3, 6) if price['price'] is not None and good == 'grain' else None)
        assert current['supply'] == original['supply']
    _write_trade(str(tmp_path), 'Test', lore['trade'], lore['markets'])
    # The exporter chooses its established filename.
    text = '\n'.join(path.read_text() for path in tmp_path.glob('*.md'))
    assert 'silver crowns per 1 sack of 20 kg' in text
    assert 'not measured monetary prices' in text
    assert 'Shell debts, negotiated by the tide.' in text
    rebuilt = copy.deepcopy(baseline)
    markets.apply(rebuilt, overrides)
    assert rebuilt['markets'] == lore['markets']
    markets.apply(lore, {'currency': {}})
    assert lore['markets'] == baseline['markets']


def test_unreachable_goods_and_undefined_lots_never_get_currency_amounts():
    rows = [{'prices': {'grain': {'price': None, 'word': 'unknown'}, 'fish': {'price': 1.2}}}]
    markets.present_prices(rows, {'name': 'shells', 'per_index': 1, 'bases': {'grain': '1 kg'}})
    assert all(price['suggested_currency']['amount'] is None for price in rows[0]['prices'].values())
    assert 'no recorded route' in markets.price_line('grain', rows[0]['prices']['grain'])
    assert 'author must define a lot' in markets.price_line('fish', rows[0]['prices']['fish'])


@pytest.mark.parametrize('change', [{'per_index': value} for value in [True, 0, -1, float('nan'), float('inf'), '2', 1000001]] + [
    {'name': ''}, {'name': 'x' * 61}, {'name': 'a\nb'}, {'bases': {'unknown': '1 kg'}},
    {'bases': {'grain': ''}}, {'bases': {'grain': 'x' * 101}}, {'extra': 2}, {'bases': []}])
def test_invalid_currency_rejected_before_save(tmp_path, change):
    value = {'name': 'crowns', 'per_index': 1, 'bases': {'grain': '1 kg'}, **change}
    with pytest.raises(ValueError):
        save_lore_overrides(str(tmp_path), {'markets': {'currency': value}})
    assert not (tmp_path / 'lore_overrides.json').exists()


def test_browser_currency_keep_failure_retry_and_reset(playwright_browser):
    page = playwright_browser.new_page()
    page.set_content('<select id="le-realm-select"><option value="r1">Realm</option></select><div id="le-regiments"></div>')
    page.add_script_tag(path=str(Path(__file__).resolve().parents[1] / 'web/market-editor.js'))
    page.evaluate("""() => {
      window.state = {activeWorldData:{lore:{realms:[{id:'r1',name:'Realm'}],markets:[]},summary:{names:{cities:{}}}},loreOverrides:{trade:{currency_system:'Narrative'},markets:{edits:{}}}};
      window.writes=[]; window.succeed=false;
      window.editor=AtlasMarketEditor.create({document,state,escapeHtml:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),save:async()=>{writes.push(JSON.parse(JSON.stringify(state.loreOverrides)));return succeed;}});
      editor.render();
    }""")
    page.locator('summary').filter(has_text='World currency').click()
    page.locator('#le-currency-name').fill('<crowns>')
    page.locator('#le-currency-scale').fill('3')
    page.locator('summary').filter(has_text='Per-good price lots').click()
    page.locator('[data-currency-basis="grain"]').fill('1 sack of 20 kg')
    page.locator('#le-markets-keep').click()
    assert 'Could not keep' in page.locator('#le-markets-status').inner_text()
    assert page.evaluate('state.loreOverrides.markets.currency') is None
    assert page.locator('#le-currency-name').input_value() == '<crowns>'
    page.evaluate('succeed=true')
    page.locator('#le-markets-keep').click()
    assert page.evaluate('state.loreOverrides.markets.currency') == {'name': '<crowns>', 'per_index': 3, 'bases': {'grain': '1 sack of 20 kg'}}
    assert page.evaluate('state.loreOverrides.trade.currency_system') == 'Narrative'
    page.evaluate("""() => {
      state.activeWorldData.lore.markets=[{id:'market_C1',name:'Market',realm_id:'r1',currency:{name:'<crowns>'},prices:{grain:{price:0.7,word:'cheap',suggested_currency:{amount:2.1,name:'<crowns>',basis:'1 sack of 20 kg'}},fish:{price:null,suggested_currency:{amount:null,basis:'1 kg'}}}}];
      editor.render();
    }""")
    page.locator('summary').filter(has_text='Suggested prices in your currency').click()
    assert '2.1 <crowns> per 1 sack of 20 kg' in page.locator('#le-markets-rows').inner_text()
    assert 'unpriced (no recorded route) per 1 kg' in page.locator('#le-markets-rows').inner_text()
    assert page.locator('#le-markets-rows crowns').count() == 0
    page.locator('#le-currency-name').fill('')
    page.locator('#le-markets-keep').click()
    assert page.evaluate('state.loreOverrides.markets.currency') == {}
    page.close()


def test_export_quotes_currency_text_as_literal(tmp_path):
    row = {'name': 'Market', 'prices': {'grain': {'price': 1, 'word': 'cheap'}}}
    markets.present_prices([row], {'name': '<script>alert(1)</script> **coin**', 'per_index': 1, 'bases': {'grain': '[1 kg](https://example.org)'}})
    _write_trade(str(tmp_path), 'World', {}, [row])
    text = '\n'.join(path.read_text() for path in tmp_path.glob('*.md'))
    assert '<script>' not in text
    assert '&lt;script&gt;' in text
    assert r'\*\*coin\*\*' in text
    assert r'\[1 kg\]' in text


def test_dossier_carries_currency_amount_lot_and_limit():
    from types import SimpleNamespace
    from world.gazetteer import _market_section
    summary, lore = marketed()
    markets.apply(lore, {'currency': {'name': 'crowns', 'per_index': 2, 'bases': {'grain': '1 sack'}}})
    row = next(row for row in lore['markets'] if 'grain' in row['prices'])
    section = _market_section(SimpleNamespace(lore=lore, names=summary['names']), row['settlement'])
    fact = next(fact for fact in section['facts'] if fact['label'] == 'Suggested prices')
    assert 'crowns per 1 sack' in fact['value']
    assert 'not measured monetary prices' in fact['note']


def test_compendium_currency_is_safe_literal_text():
    import shutil
    import subprocess
    node = shutil.which('node')
    if not node:
        pytest.skip('node unavailable')
    module = Path(__file__).resolve().parents[1] / 'web/codex-content.js'
    lore = {'markets': [{'name': '<Market>', 'prices': {'grain': {'price': 1, 'suggested_currency': {'amount': 2, 'name': '<coin>', 'basis': '<1 sack>'}}}}]}
    script = f"const c=require({json.dumps(str(module))}).create();process.stdout.write(c.trade({json.dumps(lore)}));"
    text = subprocess.run([node, '-e', script], capture_output=True, text=True, check=True).stdout
    assert '&lt;Market&gt;' in text
    assert '2 &lt;coin&gt; per &lt;1 sack&gt;' in text
    assert '<coin>' not in text


def test_price_lines_print_plain_grouped_amounts():
    """Large suggested prices read as numbers, not in exponent form."""
    quote = lambda amount: {'price': 2.555, 'word': 'dear', 'suggested_currency': {
        'amount': amount, 'name': 'copper pennies', 'basis': '1 kg'}}
    assert markets.price_line('grain', quote(2555000.0)).endswith(': 2,555,000 copper pennies per 1 kg')
    assert markets.price_line('grain', quote(0.125)).endswith(': 0.125 copper pennies per 1 kg')
    assert markets.price_line('grain', quote(12345.678901)).endswith(': 12,345.678901 copper pennies per 1 kg')
    assert ': 1,250,000 relative index (dear)' in markets.price_line('grain', {'price': 1250000.0, 'word': 'dear'})
