"""Completed rebuild and page-less reference journeys, with real saved state."""
import json
import shutil
from urllib.parse import quote

import numpy as np
import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = pytest.mark.e2e


def _prepare_rebuild(world):
    from world.lore_override import save_lore_overrides
    config = json.loads((world / 'world_config.json').read_text())
    config.update(width=180, height=90, moisture_iterations=40, current_iterations=60,
                  erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40)
    (world / 'world_config.json').write_text(json.dumps(config))
    # This journey tests the climate cascade; atlas composition has its own
    # workflows and would redraw the fixture's ten high-resolution plates.
    shutil.rmtree(world / 'plates')
    # The synthetic fixture has no generated-name registry. Record its name
    # as an author rename, through the same saved override a real rename uses.
    save_lore_overrides(str(world), {'renames': {'world': 'Meridian Test World'}})


def test_completed_climate_rebuild_refreshes_the_lab_and_keeps_travel_open(atlas_page):
    from world.manuscript import create_book, create_chapter

    page, world = atlas_page.page, atlas_page.server.world_dir
    _prepare_rebuild(world)
    create_book(str(world), 'Kept book')
    create_chapter(str(world), 'Kept book', 'Arrival', markdown='The captain kept her promise.\n')
    chapter = world / 'codex' / 'novels' / 'Kept book' / 'Arrival.md'
    before = chapter.read_bytes()

    atlas_page.open_fixture_world()
    title = page.locator('#active-world-title').inner_text()
    atlas_page.open_world_tool('#btn-climate-lab')
    page.locator('#climate-lab-season-readout strong').wait_for()
    page.locator('#climate-lab-value').fill('3')
    page.locator('#btn-climate-compare').click()
    page.locator('#btn-climate-apply').wait_for(state='visible', timeout=120_000)
    page.locator('#btn-climate-apply').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-submit').click()
    page.locator('#generation-modal:not(.hidden)').wait_for()
    page.locator('#btn-close-modal').click()
    atlas_page.open_tab('travel')
    page.evaluate("""() => {
      window.unwantedMapOpen = false;
      new MutationObserver(() => {
        if (document.querySelector('#tab-studio.active')) window.unwantedMapOpen = true;
      }).observe(document.querySelector('#tab-studio'), {attributes:true,attributeFilter:['class']});
    }""")
    page.wait_for_function("!state.isGenerating", timeout=600_000)
    assert page.locator('#generation-modal').get_attribute('data-interaction-state') == 'completed'
    expect(page.locator('#tab-travel')).to_have_class('tab-view active')
    assert not page.evaluate('window.unwantedMapOpen')
    expect(page.locator('#climate-lab-apply-status')).to_be_empty()
    expect(page.locator('#climate-lab-compare')).to_be_empty()
    assert chapter.read_bytes() == before
    assert page.locator('#active-world-title').inner_text() == title
    assert json.loads((world / 'world_config.json').read_text())['atmospheric_greenhouse_c'] == 3

    # The reopened lab must show the new archive, and the next comparison
    # must use the new setting as its baseline, rather than applying 0 -> 3 again.
    atlas_page.open_tab('studio')
    if page.locator('#climate-lab-panel').evaluate("el => el.classList.contains('hidden')"):
        atlas_page.open_world_tool('#btn-climate-lab')
    canonical = page.request.get(f'{atlas_page.server.url}/api/worlds/{world.name}/climate-seasons').json()
    # The readout gives the mean to a tenth of a degree (34495993e).
    mean = f"{canonical['frames'][0]['mean']:.1f}".rstrip('0').rstrip('.')
    expect(page.locator('#climate-lab-season-readout')).to_contain_text(f"global mean {mean} °C")
    # The field starts again from the rebuilt world, where a temperature
    # change starts empty (9c464e8e); the same +3 is then a step from 3.
    expect(page.locator('#climate-lab-value')).to_have_value('')
    page.locator('#climate-lab-value').fill('3')
    page.locator('#btn-climate-compare').click()
    expect(page.locator('#climate-lab-compare')).to_contain_text('greenhouse warming 3 → 6', timeout=120_000)


def test_coast_try_apply_rebuild_preserves_writing_and_reopens_saved_coast(atlas_page):
    from world.manuscript import create_book, create_chapter

    page, world = atlas_page.page, atlas_page.server.world_dir
    _prepare_rebuild(world)
    create_book(str(world), 'Kept book')
    create_chapter(str(world), 'Kept book', 'Arrival', markdown='The captain kept her promise.\n')
    chapter = world / 'codex' / 'novels' / 'Kept book' / 'Arrival.md'
    before = chapter.read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-coast-lab')
    page.locator('[data-coast-mode="try"]').click()
    slider = page.locator('#coast-lab-control-wear')
    slider.evaluate("el => {el.value='1.2';el.dispatchEvent(new Event('input',{bubbles:true}));}")
    page.locator('#btn-coast-lab-try').click()
    page.locator('#btn-coast-lab-apply').wait_for(state='visible')
    page.locator('#btn-coast-lab-apply').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-submit').click()
    page.locator('#generation-modal:not(.hidden)').wait_for()
    page.locator('#btn-close-modal').click()
    atlas_page.open_workspace('write', 'manuscript')
    page.wait_for_function('!state.isGenerating', timeout=600_000)
    assert page.locator('#generation-modal').get_attribute('data-interaction-state') == 'completed'
    expect(page.locator('#tab-manuscript')).to_be_visible()
    assert chapter.read_bytes() == before
    assert json.loads((world / 'world_config.json').read_text())['coastal_erosion'] == 1.2
    atlas_page.open_workspace('world', 'studio')
    if atlas_page.viewport['name'] == 'compact':
        # The compact layout closes World panels on leaving the map
        # (world-panel-manager.js closeCompactWorldPanelsAfterNavigation).
        expect(page.locator('#coast-lab-panel')).to_be_hidden()
    else:
        page.locator('#btn-close-coast-lab').click()
    atlas_page.open_world_tool('#btn-coast-lab')
    expect(page.locator('#coast-lab-status')).to_be_empty()
    page.locator('[data-coast-mode="try"]').click()
    expect(slider).to_have_value('1.2')
    page.wait_for_function("""() => {
      const img=document.getElementById('coast-lab-depth');
      return img.complete && img.naturalWidth > 0;
    }""")


def test_fjord_search_insert_save_reload_open_and_check(atlas_page):
    from world.manuscript import create_book, create_chapter
    from world import gazetteer

    page, world = atlas_page.page, atlas_page.server.world_dir
    # Saved, measured glacial troughs in the fixture's northern sea inlet.
    with np.load(world / 'world_data.npz', allow_pickle=False) as saved:
        fields = {name: saved[name] for name in saved.files}
    density = np.zeros(fields['land'].shape, dtype=np.float32)
    density[5:9, 7] = 1
    fields['fjord_density'] = density
    np.savez_compressed(world / 'world_data.npz', **fields)
    index = gazetteer.build_gazetteer_index(str(world))
    fjord = next(row for row in index['entries'] if row.get('feature_kind') == 'fjord')
    assert not fjord['page']
    create_book(str(world), 'Coastal journey')
    create_chapter(str(world), 'Coastal journey', 'Arrival', markdown='We sailed toward ')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option('Coastal journey')
    page.locator('#manuscript-title').filter(has_text='Arrival').wait_for()
    editor = page.locator('#manuscript-editor-pane .manuscript-prose')
    editor.get_by_text('We sailed toward', exact=True).click()
    page.keyboard.press('ControlOrMeta+End')
    open_panel(page, 'world')
    page.locator('#manuscript-side-search').fill('fjord')
    rows = page.locator('#manuscript-side-results [data-gazetteer-id]')
    expect(rows.first).to_have_attribute('data-gazetteer-id', fjord['id'])
    rows.first.click()
    expect(page.locator('#manuscript-side-insert')).to_be_enabled()
    page.locator('#manuscript-side-insert').click()
    expect(editor.locator('.manuscript-wikilink')).to_contain_text(fjord['name'])
    page.keyboard.press('ControlOrMeta+s')
    chapter = world / 'codex' / 'novels' / 'Coastal journey' / 'Arrival.md'
    expect(page.locator('#manuscript-status')).to_contain_text('Saved')
    assert f"[[{fjord['name']}]]" in chapter.read_text()
    atlas_page.reload()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator("[data-write-open]").click()
    page.locator('#manuscript-title').filter(has_text='Arrival').wait_for()
    editor.locator('.manuscript-wikilink').click()
    expect(page.locator('#manuscript-side-title')).to_have_text(fjord['name'])
    expect(page.locator('#manuscript-side-kind')).to_have_text('Coastal landform')
    response = page.request.get(f'{atlas_page.server.url}/api/worlds/{world.name}/manuscript/continuity?book=' + quote('Coastal journey'))
    assert response.ok
    assert response.json()['chapters'][0]['unresolved_links'] == []
