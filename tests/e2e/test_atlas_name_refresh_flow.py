"""An ordinary name save updates atlas ink through the real drawing job."""
import json

import pytest
from playwright.sync_api import expect

from test_write_flow import _open_lore_editor
from test_lexicon_flow import _seed_vahlen_names
from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def test_world_name_save_refreshes_atlas_without_opening_a_modal(atlas_page):
    page = atlas_page.page
    root = atlas_page.server.world_dir
    fields = (root / 'world_data.npz').read_bytes()
    original = (root / 'plates/00-world.png').read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    image = page.locator('#atlas-plate-img')
    expect(image).to_be_visible()
    before = image.get_attribute('src')
    atlas_page.open_workspace('write', 'dossier')
    _open_lore_editor(page)
    name = f'Renamed Atlas {atlas_page.viewport["name"]}'
    page.locator('#le-world-name').fill(name)
    redraw_posts = []

    def record_redraw(request):
        if '/atlas/render-variants' in request.url and request.method == 'POST':
            redraw_posts.append(request.url)

    page.on('request', record_redraw)
    with page.expect_response(lambda reply: reply.url.endswith('/lore_overrides')
                              and reply.request.method == 'PATCH') as saved:
        page.locator('#le-apply-world-name').click()
    assert saved.value.ok
    receipt = saved.value.json()
    world_id = receipt['folder']['world_id']
    assert receipt['atlas_label_job'] == world_id
    expect(page.locator('#generation-modal')).to_be_hidden()
    expect(page.locator('#generation-dock')).to_be_visible()
    page.wait_for_function("""() =>
      document.getElementById('generation-modal').dataset.interactionState === 'completed'
      && state.activeWorldData?.manifest?.health?.maps_stale === false
    """, timeout=60_000)
    # The world's folder followed its new name (world/world_move.py).
    root = atlas_page.world_dir_now()
    assert root.name == world_id and world_id.startswith('renamed-atlas-')
    summary = json.loads((root / 'world_summary.json').read_text())
    assert summary['atlas_plates'][0]['title'] == name
    assert (root / 'world_data.npz').read_bytes() == fields
    # The fixture's PNG is redrawn as lossless WebP (world/sheet_files.py).
    assert (root / 'plates/00-world.webp').read_bytes() != original
    assert not (root / 'plates/00-world.png').exists()
    atlas_page.open_workspace('world', 'atlas')
    expect(image).to_be_visible()
    page.wait_for_function('(old) => document.getElementById("atlas-plate-img").getAttribute("src") !== old', arg=before)
    assert f'/api/worlds/{world_id}/' in image.get_attribute('src')
    assert '?rev=' in image.get_attribute('src')
    image.evaluate('(image) => image.decode()')
    expect(page.locator('#btn-refresh-atlas-labels')).to_have_count(0)
    assert not redraw_posts


def test_lexicon_respelling_refreshes_atlas_from_current_names(atlas_page):
    page = atlas_page.page
    root = atlas_page.server.world_dir
    original_plate = (root / 'plates/00-world.png').read_bytes()
    fields = (root / 'world_data.npz').read_bytes()
    _seed_vahlen_names(root)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_section(page, 'lexicon')
    lexicon = page.locator('[data-lexicon]')
    lexicon.get_by_role('button', name='Hav, the open sea').click()
    detail = lexicon.locator('.lexicon-detail')
    detail.locator('[data-lexicon-field="form"]').fill('haf')
    detail.get_by_role('button', name='Preview renames').click()
    expect(lexicon.locator('.lexicon-preview')).to_contain_text('Steinhaf')
    with page.expect_response(lambda reply: '/atlas/render-variants' in reply.url
                              and reply.request.method == 'POST') as started:
        lexicon.get_by_role('button', name='Respell and rename 2 names').click()
    assert started.value.status in (200, 202)
    expect(page.locator('#generation-modal')).to_be_hidden()
    page.wait_for_function("""() =>
      document.getElementById('generation-modal').dataset.interactionState === 'completed'
      && state.activeWorldData?.manifest?.health?.maps_stale === false
    """, timeout=60_000)
    assert (root / 'plates/00-world.webp').read_bytes() != original_plate
    assert (root / 'world_data.npz').read_bytes() == fields
    summary = json.loads((root / 'world_summary.json').read_text())
    assert summary['names']['cities']['C1'] == 'Steinhaf'
    assert summary['names']['cities']['s1'] == 'Varghaf'
    from world.atlas_freshness import freshness, label_refresh_plates

    filename = '00-world.webp'
    provenance = json.loads((root / 'atlas-provenance.json').read_text())
    assert isinstance(provenance['plates'][filename]['name_refs'], list)
    plate = {'file': filename, 'path': root / 'plates' / filename,
             'title': summary['atlas_plates'][0]['title']}
    assert freshness(str(root), [plate])['plates'][0]['status'] == 'current'
    assert label_refresh_plates(str(root)) == ()
