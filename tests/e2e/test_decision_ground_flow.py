"""Native decision maps disclose their scope and work without vector exports."""
import hashlib
import json
from types import SimpleNamespace

import numpy as np
import pytest
from playwright.sync_api import expect
from e2e.browser_helpers import map_layer_search

pytestmark = pytest.mark.e2e


def test_native_decision_maps_preserve_sources_and_disclose_proxy_costs(atlas_page,tmp_path):
    from world.transport_facts import write_transport_source
    world=atlas_page.server.world_dir
    path=world/'world_data.npz'
    with np.load(path) as archive:
        fields={key:archive[key] for key in archive.files}
    shape=fields['land'].shape
    fields['aridity']=np.full(shape,1.1,dtype=np.float32)
    fields['resource_prospectivity']=np.full(shape,.7,dtype=np.float32)
    for season in ('midwinter','spring','midsummer','autumn'):
        for key in ('wind_u','wind_v'):
            fields[f'season_{season}_{key}']=fields[key][::2,::2]
    np.savez_compressed(path,**fields)
    summary=json.loads((world/'world_summary.json').read_text())
    write_transport_source(world,SimpleNamespace(
        roads=[np.array([(12,c) for c in range(8,29)])],road_ends=[['C1','s1']]),
        SimpleNamespace(h=shape[0],w=shape[1],radius_km=6371.),summary['names'])
    (world/'world_features.geojson').unlink()
    sources=['world_data.npz','world_summary.json','transport_source.json']
    hashes={key:hashlib.sha256((world/key).read_bytes()).hexdigest() for key in sources}
    page=atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()

    def settled(view):
        page.wait_for_function('''view => state.activeLayer === view
            && document.querySelector('#active-map-img')?.complete
            && document.querySelector('#active-map-img')?.naturalWidth > 0
            && !state.mapDetailPending''',arg=view,timeout=60_000)

    for view,query,unit in [('border_trade','Border friction','equivalent caravan days'),
                             ('maritime_accessibility','Maritime','equivalent sailing days')]:
        atlas_page.open_map_library()
        map_layer_search(page).fill(query)
        button=page.locator(f'#layer-bar [data-layer="{view}"]')
        expect(button).to_be_enabled()
        button.click();settled(view)
        page.locator('[data-map-variant="travel_days"]').check()
        settled(view)
        expect(page.locator('.map-property-head')).to_contain_text(unit)
        # The view's own reading note; a seasonal map (Maritime, da9c7c2b)
        # also shows the shared season's note above its key.
        note=page.locator('.map-reading-note:not([data-map-season-note])')
        expect(note).to_contain_text("Travel's itinerary time")
        note.scroll_into_view_if_needed()
        expect(note).to_be_visible()
        recipe=page.evaluate('view=>state.mapCatalog.find(v=>v.id===view).dynamic.derived_recipe',view)
        assert recipe['model_version'] == 2
        # Capture the real rendered map and controls, with optional vectors absent.
        page.screenshot(path=str(tmp_path/f'{view}.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        if view=='maritime_accessibility':
            before=page.locator('#active-map-img').get_attribute('src')
            page.locator('[data-map-parameter="direction"]').select_option('inbound')
            settled(view)
            assert page.locator('#active-map-img').get_attribute('src') != before
            expect(page.locator('[data-map-parameter="direction"]')).to_have_value('inbound')
    assert hashes=={key:hashlib.sha256((world/key).read_bytes()).hexdigest() for key in sources}
