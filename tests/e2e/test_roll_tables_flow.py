"""Campaign story tables keep edits and export real native Foundry documents."""
from tests.e2e.map_shell import open_world_export_formats
import hashlib
import json
import os
from pathlib import Path
import zipfile

import pytest
from playwright.sync_api import expect
from axe_probe import audit

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_campaign_roll_tables_edit_roll_reload_and_export(atlas_page, tmp_path, theme):
    page = atlas_page.page
    atlas_page.set_theme(theme)
    atlas_page.open_fixture_world()
    before = hashlib.sha256((atlas_page.server.world_dir / 'world_data.npz').read_bytes()).hexdigest()
    atlas_page.open_tab('campaign')
    panel = page.locator('#campaign-roll-tables')
    panel.locator('summary').click()
    scope = page.locator('#roll-table-scope')
    expect(scope).to_be_enabled()
    scope.select_option('realm:0')
    page.locator('#roll-table-generate').click()
    expect(page.locator('#roll-table-title')).to_have_value('Westreach — Encounters')
    page.locator('#roll-table-title').fill('River watch')
    page.get_by_label('Roll result 1', exact=True).fill('The ferryman has a secret <script>hello</script>')
    page.get_by_label('Weight for result 1', exact=True).fill('7')
    page.locator('#roll-table-notes').fill('GM only: approach by night')
    # A browser reload recovers the unsaved edition in this tab without
    # silently writing it into the project.
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    panel.locator('summary').click()
    expect(page.locator('#roll-table-title')).to_have_value('River watch')
    expect(page.locator('#roll-table-status')).to_contain_text('Recovered unsaved draft')
    page.locator('#roll-table-save').click()
    expect(page.locator('#roll-table-status')).to_have_text('Table saved with the world.')
    page.locator('#roll-table-roll').click()
    expect(page.locator('#roll-table-result')).to_contain_text('Rolled')
    with page.expect_download() as event:
        page.locator('#roll-table-export').click()
    output = tmp_path / 'table.json'; event.value.save_as(str(output))
    native = json.loads(output.read_text())
    assert native['name'] == 'River watch' and native['ownership'] == {'default':0}
    assert native['results'][0]['range'] == [1, 7]
    assert '&lt;script&gt;' in native['results'][0]['text']
    assert native['formula'] == '1d' + str(sum(row['weight'] for row in native['results']))
    # Reload the actual saved edition, then add both other kinds without
    # replacing the edited encounter table.
    page.locator('#roll-table-reload').click()
    expect(page.locator('#roll-table-title')).to_have_value('River watch')
    for kind in ('foraging', 'hazards'):
        page.locator('#roll-table-kind').select_option(kind)
        page.locator('#roll-table-generate').click()
        expect(page.locator('#roll-table-title')).to_have_value('Westreach — ' + kind.capitalize())
    saved = json.loads((atlas_page.server.world_dir / 'roll_tables.json').read_text())
    assert len(saved['tables']) == 3
    first = saved['tables'][0]
    assert first['title'] == 'River watch' and first['entries'][0]['weight'] == 7
    page.locator('#roll-table-select').select_option(first['id'])
    expect(page.locator('#roll-table-title')).to_have_value('River watch')
    reports = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', '/tmp/cartovox-e06-browser'))
    audit(page, reports / (theme + '-' + atlas_page.viewport['name']) / 'axe.json')
    page.screenshot(path=str(reports / (theme + '-' + atlas_page.viewport['name']) / 'roll-tables.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.locator('#campaign-present').click()
    expect(panel).to_be_hidden()
    page.locator('#campaign-exit-present').click()
    expect(panel).to_be_visible()
    # The world module carries the same native edition; no simulation data
    # or author note is changed by either export.
    atlas_page.open_tab('studio')
    open_world_export_formats(page)
    with page.expect_download(timeout=30000) as event:
        page.locator('#btn-dl-foundry-module').click()
    archive_path = tmp_path / 'world.zip'; event.value.save_as(str(archive_path))
    with zipfile.ZipFile(archive_path) as archive:
        name = next(name for name in archive.namelist() if name.endswith('/content.json'))
        content = json.loads(archive.read(name))
        assert len(content['rollTables']) == 3
        assert content['rollTables'][0]['document'] == native
    assert hashlib.sha256((atlas_page.server.world_dir / 'world_data.npz').read_bytes()).hexdigest() == before
