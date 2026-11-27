"""Real map controls, geology authoring, recovery and compact reachability."""
import json
import numpy as np
from e2e.map_shell import show_tasks
import pytest
from e2e.browser_helpers import open_map_classes

pytestmark = pytest.mark.e2e


def test_named_rocks_authoring_cover_and_reopen(atlas_page,tmp_path):
    page=atlas_page.page
    archive=atlas_page.server.world_dir/'world_data.npz'
    with np.load(archive) as data:
        fields={name:data[name] for name in data.files}
    fields['bedrock_id']=np.where(fields['land'],1,0).astype(np.int16)
    fields['continental_crust']=fields['land'].copy()
    fields['glacial_deposition_m']=np.full(fields['land'].shape,2.)
    np.savez_compressed(archive,**fields)
    before=archive.read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    atlas_page.select_map_group("terrain")
    page.locator('[data-layer="rock_types"]').click()
    page.wait_for_function("""() => {
      const image=document.querySelector('#active-map-img');
      return image.src.includes('view=rock_types') && image.complete && image.naturalWidth>0;
    }""")
    assert 'older saved fields' in page.locator('.map-reading-note').inner_text()
    open_map_classes(page.locator('#map-layer-legend'))
    page.locator('[data-map-overlay="marine_sediments"]').uncheck()
    page.wait_for_function("""() => {
      const image=document.querySelector('#active-map-img');
      return new URL(image.src).searchParams.get('marine_sediments')==='0' && image.complete;
    }""")
    page.locator('#map-download-menu > summary').click()
    with page.expect_download() as download:
        page.locator('#btn-download-current-map').click()
    download.value.save_as(tmp_path/'rock-types.png')
    assert (tmp_path/'rock-types.png').read_bytes().startswith(b'\x89PNG')
    # Collapse the Maps drawer before opening the cell inspector on a phone.
    library = page.locator('#generated-map-library')
    if 'is-panel-collapsed' not in (library.get_attribute('class') or ''):
        show_tasks(page)
        page.locator('.world-task-button[data-world-task="maps"]').click()
    page.evaluate('() => inspectMapCell(0,-45)')
    editor=page.locator('.rock-editor')
    editor.get_by_text('Author a rock region', exact=True).click()
    form=editor.locator('[data-rock-region-form]')
    form.wait_for(state='visible')
    form.get_by_label('Rock type',exact=True).select_option('marble')
    form.get_by_label('Region name',exact=True).fill('White mountains')
    form.get_by_label('Radius (km)',exact=True).fill('1800')
    def delayed_preview(route):
        response=route.fetch()
        # Keep the response pending until the shared disabled-control enhancer
        # has seen busy fields, making the old label replacement reproducible.
        page.wait_for_function("document.querySelector('#rock-region-radius').getAttribute('aria-disabled')==='true'")
        assert form.get_by_label('Radius (km)',exact=True).is_disabled()
        assert form.get_by_label('Region name',exact=True).is_disabled()
        route.fulfill(response=response)
    page.route('**/geology',delayed_preview,times=1)
    form.get_by_role('button',name='Preview region',exact=True).click()
    page.wait_for_function("document.querySelector('[data-rock-status]').textContent.includes('saved cells will use')")
    assert editor.locator('[data-rock-preview] img').is_visible()
    assert editor.locator('[data-rock-save]').is_enabled()
    assert form.get_by_label('Region name',exact=True).input_value()=='White mountains'
    # Any changed draft invalidates its reviewed preview.
    form.get_by_label('Radius (km)',exact=True).fill('2000')
    assert editor.locator('[data-rock-save]').is_disabled()
    form.get_by_role('button',name='Preview region',exact=True).click()
    page.wait_for_function("document.querySelector('[data-rock-save]').disabled===false")
    for theme in ('cartovox-dark','parchment-light'):
        page.evaluate("theme => document.documentElement.setAttribute('data-app-theme',theme)",theme)
        editor.locator('[data-rock-save]').scroll_into_view_if_needed()
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert editor.locator('[data-rock-save]').is_visible()
        preview_button = form.get_by_role('button',name='Preview region',exact=True)
        preview_button.hover()
        colours=preview_button.evaluate('el => { const style=getComputedStyle(el); return {background:style.backgroundColor,color:style.color}; }')
        # Map instruments keep dark control fills under either shell theme.
        import re
        assert max(map(float,re.findall(r'[\d.]+',colours['background'])[:3])) < 80, colours
        page.locator('#cell-inspector').screenshot(path=str(tmp_path/f"rocks-{theme}.png"))
    editor.locator('[data-rock-save]').click()
    page.wait_for_function("document.querySelector('[data-rock-status]').textContent==='Rock region saved.'")
    page.wait_for_function("document.querySelector('[data-rock-reading]').textContent.includes('Author region')")
    assert 'Marble' in page.locator('[data-rock-reading]').inner_text()
    assert 'White mountains' in editor.locator('[data-rock-regions]').inner_text()
    saved=json.loads((atlas_page.server.world_dir/'rock_overrides.json').read_text())
    assert saved['regions'][0]['rock']=='marble'
    assert archive.read_bytes()==before
    atlas_page.reload()
    atlas_page.open_fixture_world()
    # Collapse the Maps drawer before opening the cell inspector on a phone.
    library = page.locator('#generated-map-library')
    if 'is-panel-collapsed' not in (library.get_attribute('class') or ''):
        show_tasks(page)
        page.locator('.world-task-button[data-world-task="maps"]').click()
    page.evaluate('() => inspectMapCell(0,-45)')
    page.wait_for_function("document.querySelector('[data-rock-reading]')?.textContent.includes('Author region')")
    editor=page.locator('.rock-editor')
    editor.get_by_text('Author a rock region', exact=True).click()
    editor.get_by_role('button',name='Remove White mountains',exact=True).click()
    page.wait_for_function("document.querySelector('[data-rock-status]').textContent.startsWith('Region removed')")
    page.wait_for_function("!document.querySelector('[data-rock-reading]').textContent.includes('Author region')")
    editor.get_by_role('button',name='Undo removal',exact=True).click()
    page.wait_for_function("document.querySelector('[data-rock-status]').textContent==='Rock region restored.'")
    assert json.loads((atlas_page.server.world_dir/'rock_overrides.json').read_text())['regions']==saved['regions']
    page.locator('#cell-inspector').evaluate('el => el.scrollTop = 0')
    page.locator('#btn-close-cell-inspector').click()
    atlas_page.open_map_library()
    atlas_page.select_map_group("terrain")
    page.locator('[data-layer="rock_families"]').click()
    page.wait_for_function("""() => {
      const image=document.querySelector('#active-map-img');
      return image.src.includes('view=rock_families') && image.complete && image.naturalWidth>0;
    }""")
    assert 'authored regions' in page.locator('.map-reading-note').inner_text()
