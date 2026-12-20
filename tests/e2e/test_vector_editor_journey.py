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
    page.select_option("#vec-kind-filter", "all")
    expect(page.locator("#vec-feature-select option")).not_to_have_count(0, timeout=15_000)

    svg = page.locator("#vec-svg")
    expect(svg.locator(".vec-node").first).to_be_visible()
    before_nodes = svg.locator(".vec-node").count()

    # Insert a new Bezier control node and verify it saves & updates metrics and undo state.
    page.locator("#vec-add-node").click()
    expect(page.locator("#vec-status")).to_contain_text("Saved vector edit", timeout=15_000)
    assert svg.locator(".vec-node").count() == before_nodes + 1
    expect(page.locator("#vec-rebuild-notice")).to_be_visible()

    # Undo rolls back the edit cleanly.
    page.locator("#vec-undo").click()
    expect(page.locator("#vec-status")).to_contain_text("Undid", timeout=15_000)
    assert svg.locator(".vec-node").count() == before_nodes

    page.locator("#vec-close").click()
    expect(dialog).not_to_be_visible()
