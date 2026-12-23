"""A tie drawn in the web of relations by dragging from one realm to another, then removed."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def test_a_tie_is_drawn_named_and_removed(province_page):
    page = province_page.page
    world = province_page.server.data_root / "worlds" / WORLD_ID
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    province_page.open_workspace("write", "dossier")
    open_compendium_section(page, 'relations')
    web = page.locator("#relations-graph")
    realms = web.locator(".relations-node")
    expect(realms.first).to_be_visible()
    page.locator("#relations-draw").click()
    expect(page.locator("#relations-draw")).to_have_attribute("aria-pressed", "true")
    # Draw mode remounts the graph. Resolve the circles at the gesture,
    # after Playwright has scrolled them into view and checked stability.
    first = realms.nth(0).locator("circle")
    second = realms.nth(1).locator("circle")
    # The open world's background refresh can arrive between the two pointer events.
    web.evaluate('''svg => svg.addEventListener('pointerdown', () => {
        relationsGraphDomain.render();
    }, {once: true})''')
    first.drag_to(second)
    label = page.locator("#relations-pending-label")
    label.fill("sworn to")
    assert label.evaluate("""input => {
      relationsGraphDomain.render();
      return document.getElementById('relations-pending-label') === input
        && document.activeElement === input;
    }""")
    expect(label).to_have_value("sworn to")
    with page.expect_response(lambda response: response.url.endswith('/drawn-relations')
                              and response.request.method == 'PATCH') as saved_tie:
        page.locator("#relations-pending-save").click()
    assert saved_tie.value.ok
    assert saved_tie.value.request.post_data_json['label'] == 'sworn to'
    expect(page.locator(".relations-drawn [data-relation-id]")).to_have_count(1)
    expect(page.locator("#relations-edit-status")).to_have_text("Saved.")
    saved = json.loads((world / "relations.json").read_text())
    assert [row["label"] for row in saved["relations"]] == ["sworn to"]
    expect(web.locator(".relations-edge.is-drawn")).to_have_count(1)
    page.locator(".relations-drawn [data-relation-remove]").click()
    page.locator("#text-input-submit").click()
    expect(page.locator(".relations-drawn [data-relation-id]")).to_have_count(0)
    assert json.loads((world / "relations.json").read_text())["relations"] == []
