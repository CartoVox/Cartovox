"""Normal/Key map choices and reliable individual classes in the shipped app."""
import hashlib
import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def settled(page, keyed):
    page.wait_for_function("""keyed => {
      const image=document.getElementById('active-map-img');
      return image?.complete && image.naturalWidth && !state.mapDetailPending
        && new URL(image.src).searchParams.has('key') === keyed;
    }""", arg=keyed)


def test_key_sheets_restore_normal_filters_and_preserve_saved_world(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    sources = ('world_data.npz', 'world_config.json', 'world_summary.json')
    before = {name: hashlib.sha256((world/name).read_bytes()).hexdigest() for name in sources}
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    header = page.locator('#map-key-toggle')
    expect(header).to_have_attribute('aria-pressed', 'false')
    # The static relief key has a measured ramp; the Key sheet has no cell grid.
    header.click(); settled(page, True)
    expect(header).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('#active-map-view-title')).to_contain_text('Key')
    expect(page.locator('#map-layer-legend')).to_be_hidden()
    assert page.evaluate('currentMapView().inspectable') is False
    assert page.evaluate('currentMapView().turnable') is False
    assert page.evaluate('currentMapView().resolution.tiles') is None
    assert page.evaluate('currentMapIsInspectable()') is False
    assert page.evaluate('mapEditor.mapCoordinate({clientX:200,clientY:300},false)') is None
    assert page.locator('#map-projection-select').is_disabled()
    header.click(); settled(page, False)
    assert page.evaluate('currentMapIsInspectable()') is True
    assert page.locator('#map-projection-select').is_enabled()

    atlas_page.select_map_group('life_society')
    page.locator('#layer-bar .layer-btn[data-layer="biomes"]').click(); settled(page, False)
    # Whole-map source is the pixel witness; viewport tiles have separate URLs.
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-detail-select').select_option('original')
    settled(page, False)
    page.locator('#map-view-menu > summary').click()
    classes = page.locator('#map-layer-legend [data-map-class]')
    show_classes = page.locator('#map-layer-legend').get_by_role('button', name='Show classes', exact=True)
    if show_classes.is_visible():
        show_classes.click()
    expected = page.evaluate("state.mapCatalog.find(v=>v.id==='biomes').dynamic.categories.map(v=>v.key)")
    assert classes.evaluate_all('rows=>rows.map(row=>row.dataset.mapClass)') == expected
    # Ordinary class label clicks update immediately and retain both exclusions.
    first, second = classes.nth(0), classes.nth(1)
    removed = [first.get_attribute('data-map-class'), second.get_attribute('data-map-class')]
    first.locator('..').click(); expect(first).not_to_be_checked()
    second.locator('..').click(); expect(second).not_to_be_checked()
    settled(page, False)
    query = parse_qs(urlsplit(page.locator('#active-map-img').get_attribute('src')).query)
    included = query['include'][0].split(',')
    assert all(key not in included for key in removed)
    page.locator('#layer-bar [data-map-key="biomes"]').click(); settled(page, True)
    expect(page.locator('#map-layer-legend')).to_be_hidden()
    key_url = page.locator('#active-map-img').get_attribute('src')
    response = page.request.get(atlas_page.server.url.rstrip('/') + key_url)
    assert response.ok
    keyed = Image.open(io.BytesIO(response.body())).convert('RGB')
    plain_url = key_url.replace('&key=1', '').replace('?key=1&', '?')
    plain = page.request.get(atlas_page.server.url.rstrip('/') + plain_url)
    assert plain.ok
    original = Image.open(io.BytesIO(plain.body())).convert('RGB')
    assert keyed.height > original.height and keyed.width >= original.width
    assert keyed.crop((0, 0, original.width, original.height)).tobytes() == original.tobytes()
    final_query = parse_qs(urlsplit(key_url).query)
    assert final_query['include'][0].split(',') == included
    output = Path('/tmp/cartovox-map-key-feedback'); output.mkdir(exist_ok=True)
    name = atlas_page.viewport['name']
    (output/f'biomes-key-{name}.png').write_bytes(response.body())
    page.screenshot(path=str(output/f'key-ui-{name}.png'), full_page=True)
    # Key paper must fit its own frame rather than grow a grid's intrinsic row.
    assert page.evaluate("""compact => {
      const image=document.getElementById('active-map-img'), stage=document.getElementById('map-container');
      return image.clientWidth <= stage.clientWidth + 1
        && (compact ? stage.scrollHeight >= image.clientHeight : image.clientHeight <= stage.clientHeight + 1);
    }""", atlas_page.viewport['width'] < 900)
    page.locator('#btn-close-map-library').click()
    page.screenshot(path=str(output/f'key-sheet-{name}.png'), full_page=True)
    if atlas_page.viewport['width'] < 900:
        assert page.locator('#world-planet').is_hidden()
        # Since the key was made compact (16 October 2026) a small sheet's
        # key usually fits a phone's stage; a taller one still scrolls.
        if page.locator('#map-container').evaluate('stage=>stage.scrollHeight > stage.clientHeight + 1'):
            page.locator('#map-container').hover()
            page.mouse.wheel(0, 400)
            page.wait_for_function('document.getElementById("map-container").scrollTop > 0')
            page.locator('#map-container').evaluate('stage=>stage.scrollTop=stage.scrollHeight')
            page.screenshot(path=str(output/f'key-sheet-bottom-{name}.png'), full_page=True)
    atlas_page.open_map_library()
    header.click(); settled(page, False)
    assert page.locator('#map-container').evaluate('stage=>stage.scrollTop') == 0
    expect(page.locator('#map-layer-legend')).to_be_visible()
    for key in removed:
        expect(page.locator(f'[data-map-class="{key}"]')).not_to_be_checked()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    after = {name: hashlib.sha256((world/name).read_bytes()).hexdigest() for name in sources}
    assert after == before
    (output/f'{name}.json').write_text(json.dumps({'removed': removed, 'key_url': key_url,
       'classes_order': expected, 'source_before': before, 'source_after': after,
       'key_size': keyed.size, 'source_size': original.size}, indent=2)+'\n')


@pytest.mark.viewports('desktop', 'laptop', reason='the planet card floats beside the map key only at desktop widths')
def test_an_open_map_key_leaves_the_planet_card_its_height(atlas_page):
    """The map key opens at the bottom left; the planet card at the top right
    stops above only what stands under its own column (map-dock.js)."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    atlas_page.select_map_group('life_society')
    page.locator('#layer-bar .layer-btn[data-layer="biomes"]').click()
    settled(page, False)
    page.keyboard.press('Escape')
    expect(page.locator('#map-layer-legend')).to_be_visible()
    expect(page.locator('#world-planet')).to_be_visible()
    page.wait_for_function("""() => {
      const style = getComputedStyle(document.querySelector('#tab-studio .studio-layout'));
      const planet = parseFloat(style.getPropertyValue('--world-planet-clearance'));
      const readout = parseFloat(style.getPropertyValue('--world-readout-clearance'));
      return planet > 0 && planet < readout;
    }""")
    card = page.locator('#world-planet')
    key = page.locator('#map-layer-legend').bounding_box()
    box = card.bounding_box()
    assert key['x'] + key['width'] < box['x'], (key, box)
    assert card.evaluate('el => el.scrollHeight <= el.clientHeight + 1')
