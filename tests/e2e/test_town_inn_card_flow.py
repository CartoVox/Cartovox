"""An inn on the services sheet opens its card: bill of fare, rooms and
prices, who is there and the talk at the bar; it downloads as Markdown."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason="one viewport proves the card")
def test_an_inn_opens_its_card_and_goes_back_to_the_town(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # The fixture's realms speak no tongue; its inns are named in one.
    path = atlas_page.world_dir_now() / 'world_summary.json'
    summary = json.loads(path.read_text(encoding='utf-8'))
    summary.setdefault('names', {})['languages'] = {'C1': 'vahlen', 'C2': 'vahlen'}
    path.write_text(json.dumps(summary), encoding='utf-8')
    page.wait_for_function("Boolean(globalThis.AtlasTownServices)")
    page.evaluate("AtlasTownServices.open({place: {id: 'C1', name: 'Westhaven'}})")
    dialog = page.locator('#town-services')
    expect(dialog).to_be_visible()
    inn = dialog.locator('[data-town-inn]').first
    expect(inn).to_be_visible()
    with page.expect_response(lambda response: '/town-services/inn?' in response.url) as answer:
        inn.click()
    card = answer.value.json()
    body = dialog.locator('#town-services-body')
    expect(body).to_contain_text(card['name'])
    expect(body).to_contain_text('Bill of fare')
    expect(body).to_contain_text(card['house_rule'])
    expect(dialog.locator('#town-services-roll')).to_be_hidden()
    with page.expect_download() as event:
        dialog.locator('#town-services-file').click()
    assert event.value.suggested_filename.endswith('.md')
    dialog.locator('#town-services-back').click()
    expect(body).to_contain_text('Notable people')
    expect(dialog.locator('#town-services-roll')).to_be_visible()
