"""Regional styles preview as recoverable drafts, then travel with the map."""
import hashlib
import json
import re
from urllib.parse import urljoin

import pytest
from playwright.sync_api import expect

from test_regional_refinement_followups_flow import _child_map
from test_child_map_workspace_flow import open_child_maps

pytestmark = pytest.mark.e2e


def test_regional_styles_keep_refinement_drafts_and_saved_selection(atlas_page, tmp_path):
    page = atlas_page.page
    _child_map(atlas_page, 'Artful reach')
    atlas_page.set_theme('light' if atlas_page.viewport['name'] == 'compact' else 'dark')
    path = atlas_page.server.world_dir / 'regional_projects.json'
    project = json.loads(path.read_text())['projects'][-1]
    identity = project['id']
    saved = lambda: next(row for row in json.loads(path.read_text())['projects'] if row['id'] == identity)
    view = page.locator('#region-project-view')
    status = page.locator('#region-project-draft-status')
    image = page.locator('#region-project-image')
    def loaded(name, refined=False):
        page.wait_for_function("""({name, refined}) => {
          const img = document.getElementById('region-project-image');
          return img.src.includes('view=' + name) && (!refined || img.src.includes('project_id='))
            && img.complete && img.naturalWidth > 0
            && (!(refined || name.startsWith('art_')) || img.naturalWidth === 1800);
        }""", arg={'name':name, 'refined':refined})
    cards = page.locator('#region-project-art-cards')
    from world.regional_art import ART_VIEWS
    families = [view_id.removeprefix('art_') for view_id in ART_VIEWS]
    buttons = cards.locator('[data-direction]')
    expect(buttons).to_have_count(len(families))
    assert set(buttons.evaluate_all('els => els.map(el => el.dataset.direction)')) == set(families)
    original = saved()['view']
    # The existing selector has the same draft semantics as the new cards.
    view.select_option('biomes')
    loaded('biomes')
    expect(status).to_contain_text('Unsaved edits')
    assert saved()['view'] == original
    cards.locator('[data-direction="engraved"]').click()
    loaded('art_engraved')
    expect(view).to_have_value('art_engraved')
    expect(cards.locator('[data-direction="engraved"]')).to_have_attribute('aria-pressed', 'true')
    assert saved()['view'] == original
    atlas_page.reload()
    atlas_page.open_fixture_world()
    open_child_maps(page)
    expect(view).to_have_value('art_engraved')
    expect(status).to_contain_text('Unsaved edits')
    expect(image).to_have_attribute('src', re.compile(r'view=art_engraved'))
    loaded('art_engraved')
    page.locator('#region-project-save').click()
    expect(status).to_contain_text('Saved with this world')
    assert saved()['view'] == 'art_engraved'
    page.locator('#region-project-refine-factor').select_option('4')
    page.locator('#region-project-refine').click()
    expect(page.locator('#region-project-refine-note')).to_contain_text('4× finer', timeout=60_000)
    loaded('art_engraved', refined=True)
    refinement = saved()['refinement']
    hashes = set()
    for family in families:
        cards.locator(f'[data-direction="{family}"]').click()
        loaded(f'art_{family}', refined=True)
        url = image.get_attribute('src')
        assert page.locator('#region-project-open-base').get_attribute('href') == url
        response = page.request.get(urljoin(atlas_page.server.url, url))
        assert response.ok and response.body().startswith(b'\x89PNG')
        hashes.add(hashlib.sha256(response.body()).hexdigest())
        assert saved()['refinement'] == refinement
    assert len(hashes) == len(families)
    cards.locator('[data-direction="tabletop"]').click()
    loaded('art_tabletop', refined=True)
    page.locator('#region-project-save').click()
    expect(status).to_contain_text('Saved with this world')
    assert saved()['view'] == 'art_tabletop'
    # All original scientific views remain directly available and refined.
    for name in ('relief', 'biomes', 'realms', 'precipitation'):
        view.select_option(name)
        loaded(name, refined=True)
        assert f'view={name}' in image.get_attribute('src')
        assert 'project_id=' in image.get_attribute('src')
    cards.locator('[data-direction="tabletop"]').click()
    loaded('art_tabletop', refined=True)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.screenshot(path=str(tmp_path / 'regional-art.png'), full_page=True)
