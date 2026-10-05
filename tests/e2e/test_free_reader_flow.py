"""Downloaded standalone reader opens real backups and packets with no server."""
import hashlib
import io
import os
from pathlib import Path
import zipfile
import pytest
from playwright.sync_api import expect
from axe_probe import audit
from compendium_helpers import open_compendium_section

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['dark','light'])
def test_downloaded_offline_reader_keeps_world_and_packet_unchanged(atlas_page,tmp_path,theme):
    from world.reader_packet import build
    from world.project_backup import export_project_backup
    from world.free_reader import FILENAME
    page=atlas_page.page;root=atlas_page.server.world_dir
    atlas_page.set_theme(theme);atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier')
    open_compendium_section(page,'companion')
    with page.expect_download() as downloading:
        page.get_by_role('button',name='Download free offline reader',exact=True).click()
    standalone=tmp_path/FILENAME;downloading.value.save_as(standalone)
    source_hash=hashlib.sha256((root/'world_data.npz').read_bytes()).hexdigest()
    bundle=Path(export_project_backup(str(root)))
    backup_hash=hashlib.sha256(bundle.read_bytes()).hexdigest()
    packet=tmp_path/'companion.zip';packet.write_bytes(build(str(root),['realms:C1'],'Selected Coast',parts=['map'])['zip'])
    with zipfile.ZipFile(packet) as archive:
        assert 'Selected Coast/'+FILENAME in archive.namelist()
    packet_hash=hashlib.sha256(packet.read_bytes()).hexdigest()
    # Files are viewed through file://. No app route, account or live server is used.
    viewer=atlas_page.context.new_page();requests=[];errors=[]
    viewer.on('request',lambda request:requests.append(request.url))
    viewer.on('pageerror',lambda error:errors.append(str(error)))
    viewer.goto(standalone.as_uri());viewer.get_by_label('Appearance',exact=True).select_option(theme)
    expect(viewer.locator('#reader-status')).to_have_text('No file is open.')
    viewer.locator('#reader-file').set_input_files(str(packet))
    expect(viewer.locator('#reader-title')).to_have_text('Selected Coast')
    expect(viewer.locator('#reader-status')).to_contain_text('File is unchanged.')
    expect(viewer.locator('#reader-scope')).to_contain_text('only the files its author included')
    viewer.locator('#reader-content').get_by_role('button',name='Westreach',exact=True).click()
    expect(viewer.locator('#reader-status')).to_contain_text('Realms/Westreach.md')
    viewer.get_by_label('Find a map or page',exact=True).fill('Map.png')
    viewer.locator('#reader-list').get_by_role('button',name='Map.png',exact=True).click()
    expect(viewer.locator('#reader-map-image')).to_be_visible()
    viewer.get_by_role('button',name='Zoom in',exact=True).click()
    with viewer.expect_download() as downloading:
        viewer.get_by_role('button',name='Save this original file',exact=True).click()
    saved=tmp_path/'Map.png';downloading.value.save_as(saved)
    with zipfile.ZipFile(packet) as archive:assert saved.read_bytes()==archive.read('Selected Coast/Map.png')
    # An untrusted text page remains text; scripts/links do not execute or fetch.
    hostile=tmp_path/'hostile.zip'
    with zipfile.ZipFile(hostile,'w',zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('Test/Companion.md','# Test\n<script>window.readerPwned=true</script>\n![](https://invalid.example/track.png)\n[go](javascript:alert(1))')
    viewer.locator('#reader-file').set_input_files(str(hostile))
    expect(viewer.locator('#reader-content')).to_contain_text('window.readerPwned=true')
    assert viewer.evaluate('window.readerPwned===undefined')
    viewer.locator('#reader-file').set_input_files(str(bundle))
    expect(viewer.locator('#reader-scope')).to_contain_text('private author notes and manuscripts')
    expect(viewer.locator('#reader-status')).to_contain_text('File is unchanged.')
    viewer.get_by_label('Find a map or page',exact=True).fill('01_relief.png')
    viewer.locator('#reader-list').get_by_role('button',name='01_relief.png',exact=True).click()
    expect(viewer.locator('#reader-map-image')).to_be_visible()
    target=Path(os.environ.get('ATLAS_E2E_ARTIFACTS','/tmp/cartovox-e10-browser'))/(theme+'-'+atlas_page.viewport['name'])
    audit(viewer,target/'reader-axe.json',csp_safe=True)
    viewer.screenshot(path=str(target/'reader.png'))
    assert viewer.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert not errors and not any(url.startswith(('http:','https:')) for url in requests)
    viewer.get_by_role('button',name='Close file',exact=True).click()
    expect(viewer.locator('#reader-content')).to_be_empty()
    assert hashlib.sha256(packet.read_bytes()).hexdigest()==packet_hash
    assert hashlib.sha256(bundle.read_bytes()).hexdigest()==backup_hash
    assert hashlib.sha256((root/'world_data.npz').read_bytes()).hexdigest()==source_hash
    viewer.close()
