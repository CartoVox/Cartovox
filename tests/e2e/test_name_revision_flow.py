"""Names and meanings survive competing windows without silent replacement."""
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from test_lore_revision_flow import _second_window
from name_meaning_helpers import _seed_etymology, submit_name

pytestmark = pytest.mark.e2e


def _open(session, section):
    session.open_fixture_world()
    session.open_workspace('write', 'dossier')
    open_compendium_section(session.page, section)


def _apply(page, status):
    with page.expect_response(lambda r: r.url.endswith('/names/batch')
                              and r.request.method == 'PATCH' and r.status == status):
        page.locator('[data-rename-apply]').click()


def _expected_conflict(session):
    expected = 'Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert session.failures.console_errors.count(expected) == 1
    session.failures.console_errors.remove(expected)


def test_a_stale_rename_dialog_keeps_its_name_and_meaning_for_review(atlas_page):
    world = atlas_page.server.world_dir
    _seed_etymology(world)
    fields = (world / 'world_data.npz').read_bytes()
    _open(atlas_page, 'names')
    first = atlas_page.page
    card = first.locator('article.name-record:visible').filter(
        has=first.locator('h3', has_text='Westhaven')).first
    card.get_by_role('button', name='Write my own & lock').click()
    first.locator('#text-input-value').fill('My Draft Haven')
    first.locator('#text-input-second').fill('a sheltered ford')
    other = _second_window(atlas_page)
    try:
        _open(other, 'renames')
        other.page.locator('[data-rename-entity="cities:C1"]').fill('Newer Haven')
        _apply(other.page, 200)
        # The other window owns its redraw. Finish that write while the
        # first window still holds the original revision and its draft.
        other.finish_label_refresh()
        submit_name(first, first.locator('#text-input-submit'), expected_status=409)
        newer = first.locator('article.name-record:visible').filter(
            has=first.locator('h3', has_text='Newer Haven')).first
        expect(newer).to_be_visible()
        choices = json.loads((world / 'name_choices.json').read_text())['entities']
        assert choices['cities:C1']['selected'] == 'Newer Haven'
        newer.get_by_role('button', name='Write my own & lock').click()
        expect(first.locator('#text-input-value')).to_have_value('My Draft Haven')
        expect(first.locator('#text-input-second')).to_have_value('a sheltered ford')
        submit_name(first, first.locator('#text-input-submit'))
        expect(first.locator('article.name-record:visible').filter(
            has=first.locator('h3', has_text='My Draft Haven')).first).to_contain_text('a sheltered ford')
        assert (world / 'world_data.npz').read_bytes() == fields
        _expected_conflict(atlas_page)
        atlas_page.finish_label_refresh()
        assert other.failures.messages() == []
    finally:
        other.page.close()


def test_bulk_conflict_keeps_pending_rows_and_a_reviewed_retry_survives_reopen(atlas_page):
    world = atlas_page.server.world_dir
    _seed_etymology(world)
    fields = (world / 'world_data.npz').read_bytes()
    _open(atlas_page, 'renames')
    first = atlas_page.page
    first.locator('[data-rename-entity="cities:C1"]').fill('My Pending Haven')
    first.locator('[data-rename-meaning="cities:C1"]').fill('the safe quay')
    other = _second_window(atlas_page)
    try:
        _open(other, 'renames')
        other.page.locator('[data-rename-entity="cities:C1"]').fill('Newer Haven')
        other.page.locator('[data-rename-entity="cities:s1"]').fill('Other Author Town')
        _apply(other.page, 200)
        _apply(first, 409)
        expect(first.locator('[data-rename-entity="cities:C1"]')).to_have_value('My Pending Haven')
        expect(first.locator('[data-rename-meaning="cities:C1"]')).to_have_value('the safe quay')
        row = first.locator('[data-rename-row="cities:C1"]')
        expect(row.locator('.bulk-rename-was')).to_have_text('was Newer Haven')
        expect(first.locator('[data-rename-entity="cities:s1"]')).to_have_value('Other Author Town')
        _apply(first, 200)
        expect(first.locator('.bulk-rename-count')).to_have_text('No changes yet')
        _expected_conflict(atlas_page)
        atlas_page.finish_label_refresh()
        atlas_page.reload()
        atlas_page.open_workspace('write', 'dossier')
        # After a fresh start Write asks which world the author means.
        first.get_by_role('button', name='Write in this world', exact=True).click()
        open_compendium_section(first, 'renames')
        expect(first.locator('[data-rename-entity="cities:C1"]')).to_have_value('My Pending Haven')
        expect(first.locator('[data-rename-meaning="cities:C1"]')).to_have_value('the safe quay')
        expect(first.locator('[data-rename-entity="cities:s1"]')).to_have_value('Other Author Town')
        assert (world / 'world_data.npz').read_bytes() == fields
        assert other.failures.messages() == []
    finally:
        other.page.close()
