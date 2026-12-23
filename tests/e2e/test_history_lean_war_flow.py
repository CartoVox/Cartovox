"""Read an actual controlled food/war receipt through the existing Chronicle UI."""
import json
import os
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from test_living_history_flow import history_page, _open_chronicle, _wait_for_the_run, WORLD_ID
from world.history_engine import Engine, LABOUR_YIELD

pytestmark = pytest.mark.e2e


def controlled_food_war_run(self, *, progress=None, stop=None, checkpoint=None):
    """Finite UI fixture: conserved annual food, one real contact, actual war code.

    We isolate war opportunity instead of claiming an ordinary free-running
    world will necessarily experience this war or this hunger pattern.
    """
    contacts = self._contacts()
    pair = next(pair for pair, row in sorted(contacts.items()) if row['land'])
    a, b = pair
    self._contacts = lambda: {pair: contacts[pair]}
    self.g.capacity[:] = 1000.
    self.pop[:] = 100.
    self.pop[self.owner == a] *= 8
    self.peak[:] = self.pop
    self.food_store[:] = 0.
    # Fields only: the fixture's coasts would otherwise fish away the lean year.
    self.fish[:] = self.herds[:] = self.forage[:] = 0.
    self.rain = np.ones(self.P)
    self.dcap[:] = 0.
    for realm in self.realms:
        realm.update(stability=.6, treasury=2., weariness=0., last_war=-100)
    class WarDraw:
        def permutation(self, count): return np.arange(count)
        def random(self): return 0.
        def integers(self, *_): return 1
    for year in range(self.params.start_year, self.params.start_year + self.params.span):
        self.year = year
        self.food_store[:] = 0.
        harvest = np.full(self.P, 1 / LABOUR_YIELD)
        if year == 10:
            harvest[self.owner == b] = .992 / LABOUR_YIELD
        self._food(year, harvest)
        if year == 10:
            self._wars(year, WarDraw(), self._sums())
        if progress:
            progress(year + 1, self.params.span)


def test_lean_war_annual_receipt_and_model_rule_are_reachable(history_page, monkeypatch, viewport, tmp_path):
    monkeypatch.setattr(Engine, 'run', controlled_food_war_run)
    packet = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', str(tmp_path))) / 'lean-war'
    packet.mkdir(parents=True, exist_ok=True)
    page = _open_chronicle(history_page)
    page.locator('#chronicle-history-span').fill('100')
    page.locator('#chronicle-history-run').click()
    page.get_by_role("dialog").get_by_role("button", name="Run history", exact=True).click()
    _wait_for_the_run(page)
    world = history_page.server.data_root / 'worlds' / WORLD_ID
    run = json.loads((world/'history_run.json').read_text())
    war = next(e for e in run['events'] if e.get('hunger_opening'))
    lean = next(e for e in run['events'] if e['id'] == war['hunger_opening']['event_id'])
    assert war['hunger_opening']['year'] == lean['annual_tolls'][0]['year'] == 10
    assert war['prominence'] >= 2 and war['parcels']
    conditions = page.locator('.history-starting-conditions')
    conditions.locator(':scope > summary').click()
    conditions.get_by_text('Food and granaries', exact=True).click()
    rule = conditions.get_by_text('After reachable stores', exact=False)
    expect(rule).to_contain_text('Repeated years and famine plus lean years do not stack')
    expect(rule).to_contain_text('not a calibrated forecast')
    rule.scroll_into_view_if_needed()
    expect(rule).to_be_visible()
    assert conditions.evaluate('el => el.scrollWidth <= el.clientWidth + 2')
    page.screenshot(path=str(packet/f"{viewport['name']}-model-rule.png"))
    ledger = conditions.locator('.history-food-ledger')
    ledger.scroll_into_view_if_needed()
    expect(ledger).to_contain_text('Unmet need:')
    expect(ledger).to_be_visible()
    page.screenshot(path=str(packet/f"{viewport['name']}-food-stats.png"))
    conditions.locator(':scope > summary').click()
    page.locator('#chronicle-timeline').fill('10')
    history_page.open_chronicle_context('read')
    chosen = page.locator(f'#chronicle-events [data-chronicle-edit-event="lh_{war["id"]}"]')
    expect(chosen.locator('.chronicle-provenance')).to_have_text('From your history run')
    chosen.click()
    page.locator('#chronicle-connections [data-connection-edit]').click()
    description = page.locator('#chronicle-event-description')
    # The form shows its years in the calendar's words, without the marks
    # that carry them in the saved text (3636f60bc).
    said = __import__('world.history_events', fromlist=['describe']).describe(war)
    expect(description).to_have_value(said.replace('\ue0f0', '').replace('\ue0f1', ''))
    assert 'recorded lean year' in description.input_value()
    assert 'war remains a chance' in description.input_value()
    description.scroll_into_view_if_needed()
    expect(description).to_be_visible()
    expect(page.locator('#chronicle-event-provenance')).to_contain_text('From your history run')
    assert page.locator('#tab-chronicle').evaluate('el => el.scrollWidth <= el.clientWidth + 2')
    page.screenshot(path=str(packet/f"{viewport['name']}-war-explanation.png"))
    description.evaluate('el => { el.setSelectionRange(el.value.length, el.value.length); el.scrollTop = el.scrollHeight; }')
    page.screenshot(path=str(packet/f"{viewport['name']}-war-explanation-tail.png"))
    (packet/f"{viewport['name']}-server.log").write_text('\n'.join(history_page.server.logs)+'\n')
    (packet/f"{viewport['name']}-browser-failures.json").write_text(json.dumps(history_page.failures.messages())+'\n')
    (packet/f"{viewport['name']}-saved-receipts.json").write_text(json.dumps({
        'scope': 'Controlled conserved-food/war UI fixture; not an ordinary stochastic world run.',
        'viewport': viewport, 'lean': lean, 'war': war,
        'food_model': run['model']['food'], 'food_stats': run['stats']['food_budget'],
        'health': run['health'], 'visible_description': description.input_value()}, indent=2)+'\n')
