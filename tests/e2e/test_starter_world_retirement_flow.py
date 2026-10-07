"""Saved starter copies stay ordinary library projects after removing the pack."""
import hashlib

import pytest

from test_standalone_scene_flow import navigating
from world.manifest import update_manifest

pytestmark = pytest.mark.e2e


def test_old_copy_opens_and_create_remains_available_without_gallery(atlas_page):
    page = atlas_page.page
    folder = atlas_page.server.world_dir
    update_manifest(str(folder), {'starter_world': {'id': 'epic', 'sha256': 'v6-origin'}})
    before = hashlib.sha256((folder / 'world_data.npz').read_bytes()).hexdigest()
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    with navigating(atlas_page):
        page.reload(wait_until='domcontentloaded')
    page.locator('#archive-grid article.world-card').first.wait_for(state='visible')
    assert page.locator('#starter-world-gallery').count() == 0
    atlas_page.open_fixture_world()
    assert hashlib.sha256((folder / 'world_data.npz').read_bytes()).hexdigest() == before
    page.locator('.workspace-btn[data-workspace="create"]').click()
    page.locator('#tab-explorer.active').wait_for(state='visible')
    assert not [url for url in requests if 'starter-worlds' in url]
