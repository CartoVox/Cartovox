"""A renamed place changed across every chapter from Book tools: every use is
listed, a lowercase one starts unticked, the open chapter takes up the new
words, and one Undo puts every chapter back."""
import json
import shutil

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

RENAMED = ("name_registry.json", "world_summary.json", "world_lore.json")


def test_renamed_places_are_reviewed_changed_and_undone(atlas_page, tmp_path):
    from world.manuscript import create_book, create_chapter
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Renamed book {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'Arrival', markdown='Westhaven at dawn.\n')
    create_chapter(str(world), book, 'Departure', markdown='They left WESTHAVEN behind on the westhaven road.\n')
    # The shared fixture world is renamed for this journey only.
    for name in RENAMED:
        shutil.copy2(world / name, tmp_path / name)
    try:
        registry = json.loads((world / 'name_registry.json').read_text())
        for row in registry['records']:
            if row['id'] == 'C1':
                row['generated'], row['canonical'] = 'Westhaven', 'Saltmere'
        (world / 'name_registry.json').write_text(json.dumps(registry))
        for name in RENAMED[1:]:
            (world / name).write_text((world / name).read_text().replace('Westhaven', 'Saltmere'))
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('#manuscript-title').filter(has_text='Arrival').wait_for()
        page.locator('#write-book-menu > summary').click()
        page.locator('#manuscript-rename-review').click()
        dialog = page.locator('dialog.continuity-review')
        expect(dialog).to_be_visible()
        boxes = dialog.locator('input[data-continuity-hit]')
        expect(boxes).to_have_count(3)
        expect(dialog.locator('input[data-continuity-hit]:checked')).to_have_count(2)
        dialog.locator('[data-continuity-do="apply"]').click()
        expect(dialog.locator('[data-continuity-status]')).to_contain_text('Changed 2')
        folder = world / 'codex' / 'novels' / book
        assert (folder / 'Arrival.md').read_text() == 'Saltmere at dawn.\n'
        assert (folder / 'Departure.md').read_text() == 'They left SALTMERE behind on the westhaven road.\n'
        prose = page.locator('#manuscript-editor-pane .manuscript-prose')
        expect(prose).to_contain_text('Saltmere at dawn.')
        dialog.locator('[data-continuity-do="undo-names"]').click()
        expect(dialog.locator('[data-continuity-status]')).to_contain_text('undone in 2 chapters')
        assert (folder / 'Departure.md').read_text() == 'They left WESTHAVEN behind on the westhaven road.\n'
        expect(prose).to_contain_text('Westhaven at dawn.')
        dialog.locator('[data-continuity-page="maps"]').click()
        expect(dialog.locator('[data-continuity-body]')).to_contain_text('No chapter embeds a map yet.')
        dialog.locator('[data-panel-close]').click()
        expect(dialog).to_be_hidden()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        for name in RENAMED:
            shutil.copy2(tmp_path / name, world / name)
