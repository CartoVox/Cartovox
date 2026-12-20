"""Tester requests exercised through the real map and atlas controls."""
import json
import re
from urllib.parse import parse_qs, urlsplit
import numpy as np
from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import select_tiled_choice, wait_for_tiled_choice, map_layer_search

pytestmark=pytest.mark.e2e


def select_layer(app,layer):
    page=app.page
    app.open_map_library()
    title=page.evaluate('id=>state.mapCatalog.find(row=>row.id===id).title',layer)
    map_layer_search(page).fill(title)
    page.locator(f'#layer-bar [data-layer="{layer}"]').click()
    app.wait_for_map_ready()
    if 'is-panel-collapsed' not in page.locator('#generated-map-library').get_attribute('class'):
        show_tasks(page)
        page.locator('.world-task-button[data-world-task="maps"]').click()


def map_point(page, alternate=False):
    """Pick exposed map pixels without scrolling a zoomed raster's box."""
    return page.evaluate("""alternate => {
      const image=document.getElementById('active-map-img');
      const viewport=document.getElementById('map-viewport').getBoundingClientRect();
      const box=image.getBoundingClientRect();
      const left=Math.max(0,viewport.left,box.left),right=Math.min(innerWidth,viewport.right,box.right);
      const top=Math.max(0,viewport.top,box.top),bottom=Math.min(innerHeight,viewport.bottom,box.bottom);
      const xs=alternate?[.7,.6,.5,.4,.3]:[.4,.5,.3,.6,.7];
      for(const fy of [.3,.4,.2,.5,.6])for(const fx of xs){
        const x=left+(right-left)*fx,y=top+(bottom-top)*fy;
        if(document.elementFromPoint(x,y)===image && AtlasMapGeometry.pointToLatLon(
            mapInteractionsDomain.currentGeoRect(),x,y,{slack:1}))return {x,y};
      }
      throw new Error('No exposed map point');
    }""", alternate)


def seed_plates(folder):
    with np.load(folder/'world_data.npz',allow_pickle=False) as saved:fields={key:saved[key] for key in saved.files}
    fields['plate_id']=np.where(np.indices(fields['land'].shape)[1]<24,0,1).astype(np.int16)
    fields['plate_velocity_east']=np.full(fields['land'].shape,.01,dtype=np.float32)
    fields['plate_velocity_north']=np.zeros_like(fields['plate_velocity_east'])
    np.savez_compressed(folder/'world_data.npz',**fields)
    (folder/'tectonic_provenance.json').write_text(json.dumps({'plates':[dict(id=0,area_mkm2=100,
        oceanic_crust_reference_age_myr=50,angular_speed_deg_per_myr=.5)]}))


def test_camera_gradients_hover_lettering_and_moving_lens(atlas_page,tmp_path):
    app=atlas_page;page=app.page;seed_plates(app.server.world_dir)
    app.open_fixture_world()
    page.locator('#btn-zoom-in').click(click_count=2)
    before=page.evaluate('mapInteractionsDomain.captureCamera()')
    select_layer(app,'temperature')
    after=page.evaluate('mapInteractionsDomain.captureCamera()')
    assert after==pytest.approx(before,abs=.02)
    gradient=page.locator('#map-layer-legend [data-map-parameter="palette"]')
    select_tiled_choice(page, 'temperature', 'palette', 'cividis',
                        lambda: gradient.select_option('cividis'))
    assert page.evaluate("localStorage.getItem('cartovox.mapPalette.temperature')")=='cividis'
    select_layer(app,'biomes');select_layer(app,'temperature')
    expect(gradient).to_have_value('cividis')
    wait_for_tiled_choice(page, 'temperature', 'palette', 'cividis')
    select_layer(app,'uv_exposure')
    point=map_point(page);page.mouse.move(**point)
    expect(page.locator('#map-hover-reading')).to_contain_text(re.compile('UV|No saved value at this cell'),timeout=15000)
    expect(page.locator('#map-hover-reading')).to_be_visible()
    select_layer(app,'vegetation_types')
    point=map_point(page);page.mouse.move(**point)
    expect(page.locator('#map-hover-reading')).to_be_visible()
    expect(page.locator('#map-hover-reading')).not_to_contain_text('No saved reading')
    select_layer(app,'tectonics')
    fill=page.locator('[data-map-parameter="land_fill"]');expect(fill).to_have_value('50')
    # Tectonics is a dynamic sheet, so its live Land fill changes the
    # decoded raster rather than scheduling World map tiles.
    def filled_tectonics(response):
        url = urlsplit(response.url)
        query = parse_qs(url.query)
        return (response.ok and response.request.method == 'GET'
                and url.path.endswith(('/dynamic-map', '/scaled-map')) and query.get('view') == ['tectonics']
                and query.get('land_fill') == ['100'])

    with page.expect_response(filled_tectonics):
        fill.press('End')
    app.wait_for_map_ready()
    expect(fill).to_have_value('100')
    assert parse_qs(urlsplit(page.locator('#active-map-img').get_attribute('src')).query).get(
        'land_fill') == ['100']
    select_layer(app,'realms')
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-lettering').click()
    page.locator('#map-lettering-text').uncheck()
    expect(page.locator('#lore-map-overlay')).to_have_class(re.compile('hide-text'))
    page.locator('#map-lettering-icons').uncheck()
    assert page.locator('#lore-map-overlay .lore-marker').evaluate_all("rows=>rows.length>0 && rows.every(el=>getComputedStyle(el).display==='none')")
    page.locator('#map-lettering-icons').check()
    page.locator('#map-lettering-text').check()
    page.locator('#map-lettering-iconSize').fill('1.5');page.locator('#map-lettering-iconSize').dispatch_event('input')
    assert page.locator('#lore-map-overlay').evaluate("el=>el.style.getPropertyValue('--lore-icon-size')")=='1.5'
    page.locator('#map-lettering-text').uncheck()
    page.locator('#map-lettering-textSize').fill('1.4');page.locator('#map-lettering-textSize').dispatch_event('input')
    page.locator('#map-view-menu > summary').click()
    show_tasks(page)
    page.locator('#btn-map-views').click()
    page.locator('#saved-map-name').fill('Independent lettering')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    page.keyboard.press('Escape')
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-lettering').click()
    page.locator('#map-lettering-text').check()
    page.locator('#map-lettering-fixedSize').uncheck()
    page.locator('#map-lettering-iconSize').fill('0.8');page.locator('#map-lettering-iconSize').dispatch_event('input')
    page.locator('#map-view-menu > summary').click()
    app.failures.ignore_navigation_aborts=True
    page.reload();app.open_fixture_world()
    show_tasks(page)
    page.locator('#btn-map-views').click();page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-views')).to_be_hidden(timeout=45000)
    app.wait_for_map_ready()
    expect(page.locator('#lore-map-overlay')).to_have_class(re.compile('hide-text'))
    assert page.evaluate('state.mapLettering')==dict(text=False,icons=True,fixedSize=True,textSize=1.4,iconSize=1.5)
    glyph=page.locator('#lore-map-overlay .lore-marker-glyph').first
    height=glyph.bounding_box()['height']
    # Saved views can reopen with both lettering and Real detail docked.
    # Step out from Fit so this always tests a glyph below fit scale.
    page.locator('#btn-zoom-reset').click();app.wait_for_map_ready()
    page.locator('#btn-zoom-out').click();app.wait_for_map_ready()
    assert page.evaluate('state.mapZoom')<1
    assert glyph.bounding_box()['height']==pytest.approx(height,abs=1)
    page.locator('#btn-zoom-reset').click();app.wait_for_map_ready()
    app.open_world_tool('#btn-region-lens');app.wait_for_map_ready()
    point=map_point(page);page.mouse.click(**point)
    expect(page.locator('#region-explorer')).to_be_visible()
    page.wait_for_function('state.activeRegion !== null')
    previous=page.evaluate('state.activeRegion.center')
    page.locator('#btn-move-region-lens').click();page.keyboard.press('Escape')
    expect(page.locator('#region-explorer')).to_be_visible()
    assert page.evaluate('state.activeRegion.center')==previous
    page.locator('#btn-move-region-lens').click()
    assert page.evaluate('state.regionLensArmed')
    expect(page.locator('#region-explorer')).to_be_hidden()
    with page.expect_response(lambda response:'/region?' in response.url):
        point=map_point(page,alternate=True);page.mouse.click(**point)
    assert page.evaluate('state.regionLensArmed') is False
    page.wait_for_function('previous=>state.activeRegion && JSON.stringify(state.activeRegion.center)!==JSON.stringify(previous)',arg=previous)
    expect(page.locator('#region-explorer')).to_be_visible()
    expect(page.locator('#cell-inspector')).to_be_hidden()
    page.screenshot(path=str(tmp_path/'map-feedback.png'))
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')


def test_rectangle_and_all_realm_plates_render_after_generation(atlas_page):
    app=atlas_page;page=app.page;folder=app.server.world_dir
    config=json.loads((folder/'world_config.json').read_text());config.update(plate_width_world=600,plate_width_region=600,plate_max_regions=1)
    (folder/'world_config.json').write_text(json.dumps(config))
    summary=json.loads((folder/'world_summary.json').read_text())
    source=json.loads((folder/'atlas_source.json').read_text())
    source['civilization']=dict(cradles=summary['cradles'],secondary=summary['secondary_centres'],towns=[])
    (folder/'atlas_source.json').write_text(json.dumps(source))
    expected=(folder/'world_data.npz').read_bytes()
    app.open_fixture_world();app.open_world_tool('#btn-atlas-rectangle');app.wait_for_map_ready()
    box=page.locator('#active-map-img').bounding_box()
    page.locator('#active-map-img').click(position={'x':box['width']*.4,'y':box['height']*.4})
    expect(page.locator('#btn-atlas-rectangle')).to_have_text('Choose opposite atlas corner')
    page.locator('#active-map-img').click(position={'x':box['width']*.65,'y':box['height']*.6})
    frame = page.locator('.atlas-frame-actions')
    expect(frame).to_contain_text('2 / 2')
    expect(page.locator('.atlas-frame-outline')).to_be_visible()
    frame.get_by_role('button',name='Undo last point').click()
    expect(frame).to_contain_text('1 / 2')
    page.locator('#active-map-img').click(position={'x':box['width']*.65,'y':box['height']*.6})
    frame.get_by_role('button',name='Finish').click()
    expect(frame).to_be_hidden()
    expect(page.locator('#tab-atlas')).to_have_class(re.compile('active'))
    expect(page.locator('#atlas-generate-subject')).to_have_value('rectangle')
    page.locator('#atlas-region-title').fill('Tester coast')
    page.locator('#atlas-generate-lettering').select_option('both')
    page.locator('#atlas-generate-quality').select_option('draft')
    with page.expect_response('**/atlas/render-variants') as started:page.locator('#atlas-generate-submit').click()
    assert started.value.ok
    page.wait_for_function("document.getElementById('generation-modal').dataset.interactionState==='completed'",timeout=120000)
    summary=json.loads((folder/'world_summary.json').read_text())
    rectangles=[row for row in summary['atlas_plates'] if row.get('custom_bounds')]
    assert len(rectangles)==2 and all((folder/row['path']).is_file() for row in rectangles)
    page.locator('#btn-view-generated-world').click()
    app.open_workspace('world','atlas')
    if not page.locator('.atlas-generate').evaluate('el=>el.open'):
        page.locator('.atlas-generate > summary').click()
    page.locator('#atlas-generate-subject').select_option('realms')
    with page.expect_response('**/atlas/render-variants') as started:page.locator('#atlas-generate-submit').click()
    assert started.value.ok
    page.wait_for_function("document.getElementById('generation-modal').dataset.interactionState==='completed'",timeout=120000)
    summary=json.loads((folder/'world_summary.json').read_text())
    assert {row['subject']['realm'] for row in summary['atlas_plates'] if row.get('realm_subject')}=={0,1}
    assert all((folder/row['path']).is_file() for row in rectangles)
    assert (folder/'world_data.npz').read_bytes()==expected
    page.locator('#btn-view-generated-world').click();app.open_workspace('world','atlas')
    if not page.locator('.atlas-generate').evaluate('el=>el.open'):page.locator('.atlas-generate > summary').click()
    page.locator('#atlas-generate-subject').select_option('hearths')
    with page.expect_response('**/atlas/render-variants') as started:page.locator('#atlas-generate-submit').click()
    assert started.value.ok
    page.wait_for_function("document.getElementById('generation-modal').dataset.interactionState==='completed'",timeout=120000)
    current=json.loads((folder/'world_summary.json').read_text())
    assert current['atlas_render']['selection'].get('region_plates','hearths')=='hearths'
    assert 'region_bounds' not in current['atlas_render']['selection']
    page.locator('#btn-view-generated-world').click();app.open_workspace('world','atlas')
    if not page.locator('.atlas-generate').evaluate('el=>el.open'):page.locator('.atlas-generate > summary').click()
    page.locator('#atlas-generate-subject').select_option('rectangle')
    page.locator('#atlas-region-north').fill('999')
    page.locator('#atlas-generate-regions').uncheck();page.locator('#atlas-generate-world').check()
    expect(page.locator('#atlas-rectangle-fields')).to_be_disabled()
    with page.expect_response('**/atlas/render-variants') as started:page.locator('#atlas-generate-submit').click()
    assert started.value.ok and 'region_plates' not in started.value.request.post_data_json['atlas_options']
    page.wait_for_function("document.getElementById('generation-modal').dataset.interactionState==='completed'",timeout=120000)
    assert all((folder/row['path']).is_file() for row in rectangles)
    assert (folder/'world_data.npz').read_bytes()==expected


def test_cancelled_realm_atlas_resumes_selected_realms(atlas_page,monkeypatch):
    import threading
    from world import atlas
    app=atlas_page;page=app.page;folder=app.server.world_dir
    config=json.loads((folder/'world_config.json').read_text());config.update(plate_width_region=600,plate_max_regions=1)
    (folder/'world_config.json').write_text(json.dumps(config))
    fields=(folder/'world_data.npz').read_bytes()
    drawn=threading.Event();release=threading.Event();original=atlas.render_atlas;calls=[]
    def hold_first(*args,**kwargs):
        result=original(*args,**kwargs);calls.append(True)
        if len(calls)==1:
            drawn.set()
            if not release.wait(20):raise RuntimeError('Cancellation test did not release the renderer')
        return result
    monkeypatch.setattr(atlas,'render_atlas',hold_first)
    app.open_fixture_world();app.open_workspace('world','atlas')
    page.locator('.atlas-generate > summary').click()
    page.locator('#atlas-generate-world').uncheck();page.locator('#atlas-generate-continents').uncheck()
    page.locator('#atlas-generate-subject').select_option('realms')
    page.locator('#atlas-generate-quality').select_option('draft')
    try:
        page.locator('#atlas-generate-submit').click()
        assert drawn.wait(15)
        with page.expect_response('**/api/generate/cancel') as cancelled:page.locator('#btn-cancel-generation').click()
        assert cancelled.value.ok
    finally:release.set()
    page.wait_for_function("document.getElementById('generation-modal').dataset.interactionState==='completed'",timeout=120000)
    paused=json.loads((folder/'world_summary.json').read_text())
    assert len(paused['atlas_render']['deferred'])==1
    assert paused['atlas_render']['deferred'][0]['realm_subject']
    page.locator('#btn-view-generated-world').click();app.open_workspace('world','atlas')
    expect(page.locator('#deferred-atlas-region-frame')).to_be_disabled()
    page.locator('#deferred-atlas-region-outline').select_option('none')
    with page.expect_response('**/atlas/render-deferred') as resumed:page.locator('#btn-render-deferred-atlas-draft').click()
    assert resumed.value.ok and 'region_plates' not in resumed.value.request.post_data_json
    page.wait_for_function("document.getElementById('generation-modal').dataset.interactionState==='completed'",timeout=120000)
    summary=json.loads((folder/'world_summary.json').read_text())
    assert {row['realm_id'] for row in summary['atlas_plates'] if row.get('realm_subject')}=={0,1}
    assert not summary['atlas_render']['deferred']
    assert (folder/'world_data.npz').read_bytes()==fields
