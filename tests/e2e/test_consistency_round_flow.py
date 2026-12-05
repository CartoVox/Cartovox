"""Controls that stay put, a quiet Focus, a legible Campaign overview and an
Insights report that leads with the next action (hands-on review U05, U08,
U12, U13, U14, 24 October 2026)."""
import shutil

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import manuscript_command, open_manuscript_panel
from test_manuscript_split_flow import _book
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def _left(page, selector):
    return page.locator(selector).bounding_box()['x']


def test_campaign_overview_writes_names_without_collisions(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-map-image[src]').wait_for(state='attached')
    page.wait_for_function("(state.loreMapData?.features || []).length > 0")
    # A crowded archipelago, as the review's overview was.
    page.evaluate("""() => {
      const base = state.loreMapData.features[0];
      for (let i = 0; i < 36; i += 1) {
        state.loreMapData.features.push({...base, id: 'crowd-' + i, name: 'Harbour of the isles ' + i,
          category: i % 2 ? 'capitals' : 'story_pins', lon: base.lon + (i % 6) * 1.6, lat: base.lat + Math.floor(i / 6) * 1.1});
      }
      campaignDomain.render();
    }""")
    page.wait_for_function("document.querySelectorAll('#campaign-map-overlay .campaign-label-more').length > 0")
    collisions = page.evaluate("""() => {
      const boxes = [...document.querySelectorAll('#campaign-map-overlay .campaign-pin text')]
        .filter(node => node.textContent).map(node => node.getBoundingClientRect());
      let count = 0;
      for (let i = 0; i < boxes.length; i += 1) for (let j = i + 1; j < boxes.length; j += 1) {
        const a = boxes[i], b = boxes[j];
        if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) count += 1;
      }
      return {count, written: boxes.length};
    }""")
    assert collisions['count'] == 0, collisions
    assert collisions['written'] >= 1
    # A folded group opens its names on click, and closes again.
    more = page.locator('#campaign-map-overlay .campaign-label-more').first
    folded = int(more.locator('text').text_content().strip('+'))
    more.dispatch_event('click')
    expect(page.locator('#campaign-map-overlay .campaign-label-list text')).to_have_count(folded)
    page.locator('#campaign-map-overlay .campaign-label-more[aria-expanded="true"]').dispatch_event('click')
    expect(page.locator('#campaign-map-overlay .campaign-label-list')).to_have_count(0)


