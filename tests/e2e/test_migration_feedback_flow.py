"""Actual Save/import actions preserve the tester's maps, notes and source world."""
import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark=pytest.mark.e2e


def exports(page):
    for button in reversed(page.get_by_role('button',name='Dismiss status message').all()):
        if button.is_visible():
            button.click()
    if page.locator('#btn-export-dropdown').get_attribute('aria-expanded') != 'true':
        page.locator('#btn-export-dropdown').click()
    expect(page.locator('#export-dropdown-menu')).to_be_visible()


def choose_backup(page,path):
    page.locator('.workspace-btn[data-workspace="home"]').click()
    page.locator('#tab-archive.active').wait_for()
    with page.expect_file_chooser() as chooser:
        page.locator('#btn-import-project').click()
    chooser.value.set_files(str(path))


def imported_world(atlas_page,previous):
    page=atlas_page.page
    page.wait_for_function('id=>state.activeWorldId && state.activeWorldId!==id && state.activeWorldData?.id===state.activeWorldId',arg=previous)
    world=page.evaluate('state.activeWorldId')
    page.wait_for_function("document.getElementById('world-dashboard')?.getAttribute('aria-busy')!=='true'")
    page.wait_for_function("id=>document.getElementById('active-map-img')?.src.includes('/'+id+'/')",arg=world)
    atlas_page.wait_for_map_ready()
    return world


def test_atlas_world_migration_and_complete_backup_round_trip(atlas_page,tmp_path):
    page=atlas_page.page
    root=atlas_page.server.world_dir
    note=root/'codex'/'migration-tester.md'; note.parent.mkdir(exist_ok=True)
    note.write_text('---\nstatus: author_canon\n---\n\nTester migration history and notes.')
    picture=(root/'01_relief.png').read_bytes()
    cached=[f'projections/{kind}/presentation-v1/01_relief.png'
            for kind in ('mercator','robinson','mollweide')]
    for name in cached:
        target=root/name; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(picture)
    expected={name:(root/name).read_bytes() for name in
        ['world_data.npz','world_lore.json','01_relief.png','codex/migration-tester.md',*cached]}
    atlas_page.open_fixture_world()
    source_id=page.evaluate('state.activeWorldId')
    exports(page)
    page.locator('#btn-dl-hexcrawl').click()
    page.locator('#hexcrawl-format').select_option('atlas')
    page.locator('#hexcrawl-region').select_option('world')
    page.locator('#hexcrawl-size').fill('600')
    page.locator('#hexcrawl-pixels').select_option('4096')
    expect(page.locator('#hexcrawl-world-material')).to_be_checked()
    expect(page.locator('#hexcrawl-vtt-pins')).to_have_value('sparse')
    expect(page.locator('#btn-hexcrawl-export')).to_be_enabled()
    plan=page.locator('#hexcrawl-plan').inner_text()
    page.screenshot(path=str(tmp_path/'atlas-world-setup.png'))
    with page.expect_download(timeout=90_000) as event:
        page.locator('#btn-hexcrawl-export').click()
    path=tmp_path/'world.atlas-collection.zip'; event.value.save_as(str(path))
    expect(page.locator('#hexcrawl-modal')).to_be_hidden()
    with zipfile.ZipFile(path) as archive:
        manifest=json.loads(archive.read('manifest.json'))
        metadata_path=next(row['vaultPath'] for row in manifest['files'] if row['vaultPath'].endswith('/cartovox-grid.json'))
        meta=json.loads(archive.read('files/'+metadata_path))
        counts=re.search(r'([\d,]+) hexes, (\d+) × (\d+)',plan)
        assert tuple(int(v.replace(',','')) for v in counts.groups())==(meta['hexes'],meta['columns'],meta['rows'])
        dimensions=re.search(r'Picture ([\d,]+) × ([\d,]+) px',plan)
        assert tuple(int(v.replace(',','')) for v in dimensions.groups())==(meta['width_px'],meta['height_px'])
        scene_path=next(row['vaultPath'] for row in manifest['files'] if row['role']=='scene-map')
        scene=json.loads(archive.read('files/'+scene_path))['state']
        assert 0 < len(scene['objects']['pins']) <= 128
        assert manifest['cartovoxProject']['counts']['maps'] > 1
        # Opening a legacy fixture can migrate its lore field-status metadata.
        # The committed source actually captured by Save is the restore baseline.
        with zipfile.ZipFile(io.BytesIO(archive.read('files/'+manifest['cartovoxProject']['vaultPath']))) as original:
            expected['world_lore.json']=original.read('project/world_lore.json')
    with page.expect_response('**/api/project-backup/import',timeout=90_000) as response:
        choose_backup(page,path)
    assert response.value.ok,response.value.text()
    imported=imported_world(atlas_page,source_id)
    restored=root.parent/imported
    assert {name:(restored/name).read_bytes() for name in expected}==expected
    exports(page)
    with page.expect_download(timeout=90_000) as event:
        page.locator('#btn-dl-project-backup').click()
    backup=tmp_path/'complete.cartovox'; event.value.save_as(str(backup))
    with zipfile.ZipFile(backup) as archive:
        assert archive.testzip() is None
        assert json.loads(archive.read('atlas-project.json'))['includes_display_cache'] is True
        assert all(archive.read('project/'+name)==data for name,data in expected.items())
    with page.expect_response('**/api/project-backup/import',timeout=90_000) as response:
        choose_backup(page,backup)
    assert response.value.ok,response.value.text()
    final=imported_world(atlas_page,imported)
    assert all((root.parent/final/name).read_bytes()==data for name,data in expected.items())
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
