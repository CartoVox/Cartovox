"""Out of "generation limbo" (Discord, Dec 2026).

Someone with a particular world in mind searched again and again and lost
the worlds that came close. Starred worlds now stay through a new search of
the same brief, and after a few searches the step offers drawing or
importing the coastline instead, once, until Not now.
"""
import copy
import os
from pathlib import Path

import pytest

from e2e.candidate_helpers import _brief, candidate_packet  # noqa: F401  (fixture)

pytestmark = pytest.mark.e2e


def test_starred_worlds_stay_and_the_step_offers_other_ways_in(atlas_page, candidate_packet):
    page = _brief(atlas_page)
    calls = []

    def answer(route):
        # Each search answers with a different twelve, as a new roll does.
        calls.append(1)
        packet = copy.deepcopy(candidate_packet)
        for row in packet['results']:
            row['seed'] = int(row['seed']) + 100_000 * len(calls)
        route.fulfill(json=packet)

    page.route('**/api/search', answer)
    page.locator('#create-step-candidates').click()
    hint = page.locator('#candidate-shape-hint')

    def search():
        with page.expect_response(lambda response: response.url.endswith('/api/search')):
            page.locator('#btn-roll-batch').click()
        page.wait_for_function("!state.isScanning && document.querySelectorAll('#seed-grid .candidate-card').length >= 12")

    search()
    star = page.locator('#seed-grid .card-fav').nth(2)
    starred = star.get_attribute('data-seed')
    star.click()
    page.wait_for_function(f"state.candidateCuration['{starred}']?.favorite === true")
    search()
    assert hint.is_hidden()
    assert page.locator(f'#seed-grid .card-fav[data-seed="{starred}"]').count() == 1
    search()
    hint.wait_for(state='visible')
    assert page.locator(f'#seed-grid .card-fav[data-seed="{starred}"].starred').count() == 1
    assert page.locator('#seed-grid .candidate-card').count() == 13
    shots = os.environ.get('CVX_SHOTS')
    if shots:
        page.screenshot(path=str(Path(shots) / f'd7-shape-hint-{atlas_page.viewport["name"]}.png'))
    page.locator('#candidate-shape-hint-draw').click()
    page.wait_for_function("document.getElementById('tab-explorer').dataset.createPath === 'draw'")
    assert hint.is_hidden()
    if shots:
        page.screenshot(path=str(Path(shots) / f'd7-after-draw-{atlas_page.viewport["name"]}.png'))
