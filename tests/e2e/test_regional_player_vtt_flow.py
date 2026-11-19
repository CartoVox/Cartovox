"""Download players' gridless references through the real export controls."""
from tests.e2e.map_shell import open_world_export_formats
import hashlib
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_regional_player_vtt import seed, unpack, material

pytestmark = pytest.mark.e2e


def test_players_copy_reference_downloads_and_option_layout(atlas_page, tmp_path):
    root = atlas_page.server.world_dir
    seed(root)
    before = hashlib.sha256((root / 'world_data.npz').read_bytes()).hexdigest()
    page = atlas_page.page
    atlas_page.open_fixture_world()
    evidence = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', '/tmp/regional-player-vtt')) / atlas_page.viewport['name']
    evidence.mkdir(parents=True, exist_ok=True)
    for kind in ('dd2vtt', 'foundry', 'atlas'):
        open_world_export_formats(page)
        page.locator('#btn-dl-hexcrawl').click()
        page.locator('#hexcrawl-format').select_option(kind)
        page.locator('#hexcrawl-vtt-map').select_option('reference')
        page.locator('#hexcrawl-region').select_option('child:east')
        expect(page.locator('#hexcrawl-players')).to_be_visible()
        page.locator('#hexcrawl-players').check()
        expect(page.locator('#hexcrawl-plan')).to_contain_text("Players' copy")
        expect(page.locator('#hexcrawl-plan')).to_contain_text('gridless')
        page.screenshot(path=str(evidence / f'{kind}-setup.png'))
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        with page.expect_download(timeout=30000) as event:
            page.locator('#btn-hexcrawl-export').click()
        target = evidence / f'players-reference-{kind}.zip'
        event.value.save_as(str(target))
        expect(page.locator('#hexcrawl-modal')).to_be_hidden()
        files = unpack(target.read_bytes(), kind)
        material(files, kind)
        content = b'\n'.join(files.values())
        assert b'Public regional pin' in content and b'Explicit player pin' in content
        assert b'Hidden regional pin' not in content and b'Private scene' not in content
        assert b'Secret ley well' not in content and b'Hidden story marker' not in content
        assert b'Public sea' in content and b'OCEAN_SECRET_REASON' not in content
    # Existing PNG / hexcrawl controls still show or hide the option appropriately.
    open_world_export_formats(page)
    page.locator('#btn-dl-hexcrawl').click()
    page.locator('#hexcrawl-format').select_option('png')
    page.locator('#hexcrawl-region').select_option('world')
    page.locator('#hexcrawl-size').fill('1500')
    expect(page.locator('#hexcrawl-players')).to_be_visible()
    page.screenshot(path=str(evidence / 'png-options.png'))
    page.locator('#hexcrawl-format').select_option('foundry')
    page.locator('#hexcrawl-vtt-map').select_option('hex')
    expect(page.locator('#hexcrawl-players')).to_be_visible()
    page.screenshot(path=str(evidence / 'hex-options.png'))
    page.locator('#hexcrawl-format').select_option('sheet')
    expect(page.locator('#hexcrawl-players')).to_be_hidden()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert hashlib.sha256((root / 'world_data.npz').read_bytes()).hexdigest() == before
    (evidence / 'journey.json').write_text(json.dumps(dict(viewport=atlas_page.viewport,
        formats=['dd2vtt','foundry','atlas'], hidden_material_absent=True,
        player_option_visible_reference_png_hex=True, saved_arrays_unchanged=True), indent=2))
