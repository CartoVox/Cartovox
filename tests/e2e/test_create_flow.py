"""First-run routing and a real approximate preview."""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.e2e


def test_first_run_routes_to_a_deliberate_preview(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")

    page.locator("#create-start-question").filter(
        has_text="How do you want to begin?").wait_for(state="visible")
    page.get_by_role(
        "button", name="Generate a new world").click()
    page.locator("#create-start-question").filter(
        has_text="What is this world for?").wait_for(
            state="visible")
    page.get_by_role(
        "button", name="Writing and world building").click()

    page.locator("#create-route-title").filter(
        has_text="Generate a new world · Writing and world building").wait_for(
            state="visible")
    assert page.locator("#header-quick").is_checked()
    assert not page.locator("#header-atlas").is_checked()
    assert page.locator("#nation-brief-panel").is_visible()
    assert page.locator("#domestication-intent").is_visible()
    assert page.locator(
        '#create-route-steps [aria-label="Go to Preview this seed"]').count() == 1
    assert page.locator(
        '#create-route-steps [aria-label="Go to Create Quick world"]').count() == 1

    page.locator("#brief-thesis").fill(
        "A warm inner sea connects rival ports beneath a glaciated north.")
    page.locator("#header-seed-input").fill("60613")
    page.get_by_role("button", name="Preview seed", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.locator("#candidate-preview-status").filter(
        has_text="Approximate preview ready.").wait_for(
            state="visible", timeout=30_000)
    assert page.locator("#candidate-preview-title").inner_text() == (
        "Candidate #60613 · not saved")
    assert page.locator("#active-world-badge").inner_text() == (
        "Approximate Preview")
    assert page.locator("#btn-open-sculptor").is_disabled()
    assert page.locator("#candidate-preview-generate").is_enabled()

    page.locator(
        '#candidate-preview-context [data-open-tab="explorer"]').click()
    page.locator("#tab-explorer.active").wait_for(state="visible")
    assert page.locator("#create-route-title").inner_text().endswith(
        "Writing and world building")
