"""Seasonal UV maps show their real source basis and leave saved evidence intact."""
import hashlib
import numpy as np
import pytest

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['cartovox-dark','parchment-light'])
def test_seasonal_uv_variants_and_source_note(atlas_page,tmp_path,theme):
    from world.snow_reflection import FIELDS, VERSION_FIELD
    archive=atlas_page.server.world_dir/'world_data.npz'
    with np.load(archive) as data: fields=dict(data)
    shape=fields['land'].shape
    fields[VERSION_FIELD]=np.array(1,np.int16)
    for i,name in enumerate(FIELDS):
        fields[name]=np.where(fields['land'],1. if i==0 else 0.,0.).astype(np.float32)
    fields['canopy']=np.full(shape,.75,np.float32)
    np.savez_compressed(archive,**fields)
    before=hashlib.sha256(archive.read_bytes()).hexdigest()
    page=atlas_page.page;atlas_page.open_fixture_world()
    page.evaluate('theme=>atlasAppSettings.set({appearance:{theme}})',theme)
    assert page.locator('html').get_attribute('data-app-theme')==theme
    page.evaluate("()=>selectMapView('uv_exposure')")
    page.wait_for_function("""()=>state.activeLayer==='uv_exposure'&&document.querySelector('#active-map-img').complete
        &&document.querySelector('#active-map-img').naturalWidth>0&&!state.mapDetailPending""")
    legend=page.locator('#map-layer-legend')
    legend.get_by_text('Snow reflection follows saved season means',exact=False).wait_for(state='visible')
    assert 'duration-weighted rainfall' in legend.inner_text()
    assert 'not measured albedo' in legend.inner_text()
    legend.locator('[data-map-variant="canopy"]').check()
    page.wait_for_function("""()=>new URL(document.querySelector('#active-map-img').src).searchParams.get('variant')==='canopy'
        &&document.querySelector('#active-map-img').complete&&document.querySelector('#active-map-img').naturalWidth>0
        &&!state.mapDetailPending&&!state.mapDetailDebounceTimer""")
    assert page.evaluate("""async()=>{
        const image=document.querySelector('#active-map-img');await image.decode();
        return new URL(image.currentSrc).searchParams.get('variant')==='canopy';
    }""")
    page.screenshot(path=str(tmp_path/f'seasonal-uv-{theme}.png'))
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==before
    contract=page.evaluate("()=>state.mapCatalog.find(v=>v.id==='uv_exposure').contract")
    assert contract['evidence']['provenance']['derivation_version']==2
    sources={f['id'] for f in contract['source']['fields']}
    assert set(FIELDS)<=sources
    assert {'canopy','season_midwinter_precip_raw'}<=sources and 'snowpack_mm' not in sources
