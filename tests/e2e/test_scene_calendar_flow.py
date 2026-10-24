"""A scene's Day and Hour ask for the world's own calendar, not Earth's."""
import json

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = pytest.mark.e2e


def test_scene_day_and_hour_follow_a_402_day_year_of_26_hour_days(atlas_page):
    from world.manuscript import create_book, create_chapter
    page, world = atlas_page.page, atlas_page.server.world_dir
    config = json.loads((world / 'world_config.json').read_text())
    config.update(year_length_days=402.0, day_length_hours=26.0)
    (world / 'world_config.json').write_text(json.dumps(config))
    book = f"Lantern calendar {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'The First Lantern', markdown='Mira waited for the lamp.\n')

    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The First Lantern').wait_for()
    open_panel(page, 'plan')
    day, hour = page.locator('#manuscript-scene-day'), page.locator('#manuscript-scene-hour')
    expect(day).to_have_attribute('placeholder', '1–402')
    expect(day).to_have_attribute('max', '402')
    expect(hour).to_have_attribute('placeholder', '0–25')
    expect(hour).to_have_attribute('max', '25')

    # The world's last day and hour are kept; a day past its year is refused.
    day.fill('402')
    hour.fill('25')
    expect(page.locator('#manuscript-scene-save')).to_contain_text('Scene saved', timeout=10_000)
    manifest = json.loads((world / 'codex' / 'novels' / book / 'manuscript.json').read_text())
    scene, = manifest['chapters'][0]['scenes']
    assert (scene['day'], scene['hour']) == (402, 25)
    day.fill('403')
    refused = page.locator('.interaction-notice.is-failed').filter(has_text='Day of year runs from 1 to 402')
    expect(refused).to_have_count(1, timeout=10_000)
    expect(page.locator('#manuscript-scene-save')).to_have_text('Scene not saved')
    # Refused once, not asked again on a loop while nothing changed: the next
    # change saves, and the refusal is still the only one.
    day.fill('401')
    expect(page.locator('#manuscript-scene-save')).to_have_text('Scene saved', timeout=10_000)
    expect(refused).to_have_count(1)
    expected = 'Failed to load resource: the server responded with a status of 400 (Bad Request)'
    assert atlas_page.failures.console_errors.count(expected) == 1
    atlas_page.failures.console_errors.remove(expected)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
