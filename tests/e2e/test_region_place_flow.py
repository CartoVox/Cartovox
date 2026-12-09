"""One Region place, opened from Tools and from Sculpt Story.

Draw, name, describe and list a region in the Regions panel, including a
biome. Describe a region in Sculpt opens that same panel on the same region.
"""
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def _create_region(page):
    created = page.evaluate("""async () => {
      const id = state.activeWorldId;
      const listing = await fetch(`/api/worlds/${encodeURIComponent(id)}/own-regions`).then(r => r.json());
      const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/own-regions`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          revision: listing.revision, action: 'create', name: 'Westwater', kind: 'cultural',
          shape: { ring: [[-30, 25], [30, 25], [30, -25], [-30, -25]] },
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || 'the region was not saved');
      return body.selected;
    }""")
    assert created and created.startswith('own_')
    return created


def _reading_shows_the_whole_sentence(page):
    reading = page.locator('#regions-panel .regions-reading')
    reading.wait_for()
    text = reading.inner_text()
    assert 'lake' in text.lower()
    assert 'dragon' in text.lower() or 'purple' in text.lower()
    style = page.evaluate("""() => {
      const node = document.querySelector('#regions-panel .regions-reading');
      const computed = getComputedStyle(node);
      return { overflow: computed.overflow, textOverflow: computed.textOverflow,
        whiteSpace: computed.whiteSpace, lineClamp: computed.webkitLineClamp };
    }""")
    assert style['textOverflow'] != 'ellipsis'
    assert style['whiteSpace'] != 'nowrap'
    assert style['lineClamp'] in ('none', 'unset', '')
    return text


def test_tools_and_sculpt_open_one_region_place(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    region_id = _create_region(page)
    atlas_page.open_world_tool('#btn-regions')
    page.locator('#regions-panel:not(.hidden)').wait_for()
    page.locator(f'#regions-panel [data-regions-action="select"][data-id="{region_id}"]').click()
    kind = page.locator('#regions-panel [data-regions-field="kind"]')
    kind.wait_for()
    kind.select_option('biome')
    page.locator('#regions-panel [data-regions-field="biome"]').wait_for()
    description = page.locator('#regions-panel [data-regions-field="description"]')
    description.fill('a deep lake and a purple dragon')
    page.locator('#regions-panel [data-regions-action="read"]').click()
    page.wait_for_function("""() => {
      const node = document.querySelector('#regions-panel .regions-reading');
      const text = node?.textContent || '';
      return /lake/i.test(text) && !text.includes('Reading the description');
    }""")
    _reading_shows_the_whole_sentence(page)
    assert description.input_value() == 'a deep lake and a purple dragon'

    page.locator('#btn-close-regions').click()
    page.locator('#regions-panel').wait_for(state='hidden')
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('region')
    page.locator('#regions-panel:not(.hidden)').wait_for()
    page.locator('#regions-describe:not([hidden])').wait_for()
    page.locator(f'#regions-panel [data-regions-action="select"][data-id="{region_id}"]').wait_for()
    assert page.locator('#regions-panel [data-regions-field="description"]').input_value() == 'a deep lake and a purple dragon'
    assert page.evaluate('window.AtlasRegionPlace.id') == region_id

    page.locator('#btn-close-regions').click()
    atlas_page.open_world_tool('#btn-regions')
    page.locator('#regions-panel:not(.hidden)').wait_for()
    assert page.locator('#regions-panel [data-regions-field="description"]').input_value() == 'a deep lake and a purple dragon'
    assert page.evaluate('window.AtlasRegionPlace.id') == region_id
