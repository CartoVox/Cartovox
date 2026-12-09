"""Edit a section, see it go stale on the map, bake it, and see the outline clear."""

import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def test_an_edit_marks_a_section_until_it_is_baked(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    panel = page.locator("#detail-sections-panel")
    panel.locator("#detail-section-name").fill("The Reach")
    panel.locator("#detail-section-south").fill("-15")
    panel.locator("#detail-section-north").fill("15")
    panel.locator("#detail-section-west").fill("-15")
    panel.locator("#detail-section-east").fill("15")
    panel.locator("#detail-section-factor").select_option("2")
    panel.locator("#detail-section-add").click()
    page.locator("#detail-sections-list [data-section-id]").wait_for()
    page.evaluate("""() => {
      const editor = window.mapEditor;
      editor.pendingEdits.elevation_nudges.push({
        id: 'edit_reachraise01',
        mode: 'stroke',
        tool: 'raise',
        radius_km: 400,
        delta_m: 300,
        strength: 1,
        path: [{lat: 0, lon: 0, p: 1}],
      });
      document.dispatchEvent(new CustomEvent('cartovox:pending-edits', {
        detail: {worldId: state.activeWorldId, pending: 1},
      }));
    }""")
    page.locator('#detail-section-overlay[data-stale="1"] path').wait_for()
    page.locator("#detail-sections-list").get_by_role("button", name="Bake").click()
    page.locator('#detail-section-overlay[data-stale="0"]').wait_for(timeout=120_000)
    assert page.locator('#detail-section-overlay[data-stale="1"]').count() == 0
