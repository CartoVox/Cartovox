"""Offline Earth review and links between the existing terrain workbenches."""
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v082_flow import open_create
from test_sculpt_protection_flow import raise_sculptor, place

pytestmark = pytest.mark.e2e


def test_home_guidance_and_offline_earth_review(atlas_page, tmp_path):
    page = atlas_page.page
    page.locator('#library-new-world').click()
    cards = page.locator('.home-start-card')
    # Six routes; the shapes (Ringworld among them) share World shapes.
    expect(cards).to_have_count(6)
    expect(page.locator('#home-start-shapes')).to_be_visible()
    expect(page.locator('#home-shapes-menu [data-open-ringworld]')).to_have_count(1)
    for card in cards.all():
        card.scroll_into_view_if_needed()
        expect(card.locator('small')).to_have_count(0)
        assert card.get_attribute('title') is None
        assert card.locator('strong').inner_text().strip()
        assert card.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    expect(page.locator('#home-start-timing')).to_have_count(0)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.screenshot(path=str(tmp_path / 'home-guidance.png'), full_page=True)
    page.keyboard.press('Escape')
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    expect(page.locator('#earth-example-note')).to_be_visible()
    requests = []
    page.on('request', lambda request: requests.append((request.method, request.url)))
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        page.locator('#btn-import-earth-example').click()
    report = response.value.json()
    expect(page.locator('[data-confirm-import]')).to_be_visible()
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    upload = page.evaluate('state.terrainImportUpload')
    assert upload['name'] == 'Earth-NOAA-ETOPO-2022-1deg.npz'
    assert report['using_kind'] == 'elevation-metres'
    assert report['sea_level'] == 0
    assert report['source']['shape'] == [180, 360]
    assert upload['interpretation']['outcome'] == 'as_supplied'
    assert not upload['interpretation'].get('confirmed')
    expect(page.locator('[data-earth-reference]')).to_be_visible()
    expect(page.locator('[data-earth-reference]')).to_contain_text('NOAA ETOPO 2022')
    expect(page.locator('[data-earth-reference]')).to_contain_text('Small islands')
    expect(page.locator('#earth-example-note')).to_contain_text('NOAA ETOPO 2022')
    expect(page.locator('#earth-example-note')).to_contain_text('Small islands and peaks can be missed')
    assert all(urlsplit(url).netloc == urlsplit(atlas_page.server.url).netloc for _, url in requests)
    assert not any(method == 'POST' and '/generate' in url for method, url in requests)
    assert sum('/assets/reference/' in url for _, url in requests) == 2
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.screenshot(path=str(tmp_path / 'earth-coastline-review.png'), full_page=True)


def test_terrain_workshop_links_keep_pending_sculpt_and_existing_preview(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain')
    page.locator('#editor-radius-slider').fill('800')
    place(page)
    pending = page.locator('#sculpt-pending-list').inner_text()
    assert pending.strip()
    page.locator('.terrain-workflow-guide > summary').click()
    page.locator('[data-terrain-workshop="erosion"]').click()
    expect(page.locator('#erosion-lab-panel')).to_be_visible()
    page.get_by_label('Rounds of erosion', exact=False).fill('1')
    page.locator('#btn-erosion-run').click()
    expect(page.locator('#erosion-status')).to_contain_text('This is a preview', timeout=90000)
    expect(page.locator('#btn-erosion-accept')).to_be_enabled()
    page.screenshot(path=str(tmp_path / 'terrain-workshop-erosion.png'), full_page=True)
    page.locator('#erosion-lab-panel [data-terrain-workshop="sculpt"]').click()
    expect(page.locator('#editor-toolbar[open]')).to_be_visible()
    assert page.locator('#sculpt-pending-list').inner_text() == pending
    page.locator('#sculpt-open-preview').click()
    expect(page.locator('#sculpt-preview-summary')).to_contain_text('changed')
    assert page.locator('#btn-apply-resimulate').is_enabled()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.screenshot(path=str(tmp_path / 'terrain-workshop-return.png'), full_page=True)
    page.locator('#sculpt-open-settings').click()
    guide = page.locator('.terrain-workflow-guide')
    if not guide.evaluate('el => el.open'):
        guide.locator('summary').click()
    page.locator('[data-terrain-workshop="coasts"]').click()
    expect(page.locator('#coast-lab-panel')).to_be_visible()
    expect(page.locator('#coast-lab-depth')).to_be_visible(timeout=45000)
    page.screenshot(path=str(tmp_path / 'terrain-workshop-coasts.png'), full_page=True)
    page.locator('#coast-lab-panel [data-terrain-workshop="sculpt"]').click()
    expect(page.locator('#editor-toolbar[open]')).to_be_visible()
    assert page.locator('#sculpt-pending-list').inner_text() == pending
    assert page.locator('#btn-apply-resimulate').is_enabled()
