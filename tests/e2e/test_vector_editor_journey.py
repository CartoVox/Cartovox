"""Browser journey for B14 Direct vector editing of borders, coasts, rivers, roads and sea lanes."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_direct_vector_editor_edit_node_recalculate_and_undo(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    # Open the direct vector editor from the World map tools menu.
    atlas_page.open_world_tool("#btn-vector-editor")

    dialog = page.locator("#vector-editor-dialog")
    expect(dialog).to_be_visible()
    expect(page.locator("#vec-kind-filter")).to_have_value("choose")
    svg = page.locator("#vec-svg")
    # Nothing but the sea draws before a layer is chosen (owner, 20 Dec:
    # stray dashed crest guides sat over an empty editor).
    expect(svg.locator(".vec-ocean-bg")).to_have_count(1, timeout=15_000)
    expect(svg.locator(".vec-guide, .vec-feature, .vec-node")).to_have_count(0)
    page.select_option("#vec-kind-filter", "all")
    expect(page.locator("#vec-feature-select option")).not_to_have_count(0, timeout=15_000)
    # No drawn piece jumps across the map: a line leaving one edge is cut
    # there and comes back on the other side.
    assert svg.evaluate("""svg => [...svg.querySelectorAll('path')].every(path => {
      const pieces = (path.getAttribute('d') || '').split('M').slice(1);
      return pieces.every(piece => {
        const xs = [...piece.matchAll(/(-?[\\d.]+),(-?[\\d.]+)/g)].map(m => Number(m[1]));
        return xs.every((x, i) => i < 3 || Math.abs(x - xs[i - 3]) < 450);
      });
    })""")
    page.evaluate("""() => {
      const m = window.AtlasVectorEditor;
      const d = m.bezierPathD([[170, 0], [179, 10], [-179, 12], [-170, 0]], false);
      if (d.split('M').length !== 3) throw new Error('a date-line crossing must split: ' + d);
    }""")

    expect(svg.locator(".vec-node").first).to_be_visible()
    expect(page.locator("#vec-revision")).to_have_text("Saved · revision 0")
    before_nodes = svg.locator(".vec-node").count()

    # Insert a new Bezier control node and verify it saves & updates metrics and undo state.
    page.locator("#vec-add-node").click()
    expect(page.locator("#vec-status")).to_contain_text("Saved vector edit", timeout=15_000)
    expect(page.locator("#vec-revision")).to_have_text("Saved · revision 1")
    assert svg.locator(".vec-node").count() == before_nodes + 1
    expect(page.locator("#vec-rebuild-notice")).to_be_visible()

    # Undo rolls back the edit cleanly.
    page.locator("#vec-undo").click()
    expect(page.locator("#vec-status")).to_contain_text("Undid", timeout=15_000)
    assert svg.locator(".vec-node").count() == before_nodes

    expect(page.locator("#vec-revision")).to_have_text("Saved · revision 2")
    page.locator("#vec-close").click()
    expect(dialog).not_to_be_visible()
