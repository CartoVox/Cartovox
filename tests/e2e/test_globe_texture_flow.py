"""Saved-world globe uses a clean spherical texture across map switches."""
import pytest

pytestmark = pytest.mark.e2e


def test_globe_texture_closes_seam_and_poles_and_refreshes_filters(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'studio')
    page.locator('#world-planet').scroll_into_view_if_needed()
    # Short viewports intentionally start with the planet folded. Reveal it
    # through its control so deferred textures are loaded the way users do.
    if page.locator('#btn-fold-planet').get_attribute('aria-expanded') == 'false':
        page.locator('#btn-unfold-planet').click()
    page.wait_for_function("""() => planetGlobe?.material?.map?.image?.src?.includes('globe=1')
        && document.getElementById('globe-status').classList.contains('hidden')""", timeout=60000)
    # Equal Earth on the flat map must still be a full equirectangular plate
    # on the globe. The polar row represents one point, not varying wedges.
    sample = page.evaluate("""() => {
        const image = planetGlobe.material.map.image;
        const canvas = document.createElement('canvas');
        canvas.width=image.width; canvas.height=image.height;
        const ctx=canvas.getContext('2d'); ctx.drawImage(image,0,0);
        const a=ctx.getImageData(0,0,image.width,1).data;
        const b=ctx.getImageData(0,image.height-1,image.width,1).data;
        const uniform = row => Array.from(row).every((v,i)=>v===row[i%4]);
        return {url:image.src, width:image.width,height:image.height,
            poles:uniform(a)&&uniform(b)};
    }""")
    assert sample['poles']
    assert 'projection=' not in sample['url']
    assert 'centre_lon=' not in sample['url']
    page.locator('#globe-canvas').screenshot(path=str(tmp_path / 'globe-opening.png'))
    page.evaluate('selectMapView("biomes")')
    page.wait_for_function("""() => planetGlobe.material.map.image.src.includes('view=biomes')
        && planetGlobe.material.map.image.src.includes('globe=1')""", timeout=60000)
    before = page.evaluate('planetGlobe.material.map.image.src')
    page.evaluate("""() => {
        const view=state.mapCatalog.find(v=>v.id==='biomes');
        dynamicMapFilter(view).overlays.rivers=false;
        refreshActiveDynamicMap();
    }""")
    page.wait_for_function("""previous => planetGlobe.material.map.image.src !== previous
        && planetGlobe.material.map.image.src.includes('rivers=0')
        && planetGlobe.material.map.image.src.includes('globe=1')""", arg=before, timeout=60000)
    # The double-disk mode shares this same texture preparation.
    mode = page.locator('#btn-globe-mode')
    mode.click()
    assert page.evaluate('planetGlobe.mode') == 'disks'
    assert mode.get_attribute('aria-pressed') == 'true'
    assert page.evaluate('planetGlobe.diskMaterial.uniforms.map.value.image === planetGlobe.material.map.image')
    page.wait_for_function('planetGlobe.renderer.info.render.triangles === 2')
    page.locator('#globe-canvas').screenshot(path=str(tmp_path / 'globe-disks.png'))
    mode.click()
    assert page.evaluate('planetGlobe.mode') == 'sphere'
    assert mode.get_attribute('aria-pressed') == 'false'
    page.wait_for_function('planetGlobe.renderer.info.render.triangles > 2')
