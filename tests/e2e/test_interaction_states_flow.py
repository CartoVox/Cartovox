"""Real-browser coverage for shared status and prerequisite communication."""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.e2e


def test_empty_states_disabled_reasons_and_notices_are_actionable(atlas_page):
    page = atlas_page.page

    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="Generate a new world").click()
    page.get_by_role(
        "button", name="Writing and world building").click()
    empty = page.locator('#seed-grid [data-interaction-state="empty"]')
    empty.wait_for(state="visible")
    assert "No candidates yet" in empty.inner_text()
    assert "Results stay here" in empty.inner_text()
    empty.get_by_role("button", name="Find strong matches", exact=True).click()
    assert page.locator("#btn-roll-batch").evaluate(
        "element => document.activeElement === element")

    atlas_page.open_workspace("world", "studio")
    atlas_page.open_tab("travel")
    solve = page.locator("#travel-solve")
    assert solve.is_disabled()
    reason = solve.get_attribute("data-disabled-reason")
    assert "Open a committed world" in reason
    assert solve.get_attribute("aria-description") == reason
    solve.hover()
    tooltip = page.locator("#disabled-action-tooltip")
    tooltip.wait_for(state="visible")
    assert tooltip.inner_text() == reason

    atlas_page.open_workspace("write", "dossier")
    obsidian = page.locator("#btn-export-obsidian-zip")
    assert obsidian.is_disabled()
    assert "Open a committed world" in obsidian.get_attribute(
        "data-disabled-reason")

    # Exercise the notice through a real recoverable operation failure. The
    # fixture remains untouched because the request never reaches Studio.
    atlas_page.open_workspace("home", "archive")
    atlas_page.open_fixture_world()
    page.route(
        "**/api/worlds/*/checkpoint",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body="simulated malformed response",
        ),
    )
    # The dashboard lives in the World drawer, which the map-first shell
    # keeps collapsed until an author opens it.
    atlas_page.open_world_panel()
    page.get_by_role("button", name="Create named checkpoint").click()
    page.locator("#text-input-value").fill("Notice recovery check")
    page.get_by_role("button", name="Create checkpoint", exact=True).click()
    notice = page.locator("#interaction-notices .interaction-notice").last
    notice.wait_for(state="visible")
    assert "Checkpoint was not created" in notice.inner_text()
    assert "active revision is unchanged" in notice.inner_text()


def test_destructive_settings_reset_uses_the_atlas_confirmation(atlas_page):
    page = atlas_page.page
    page.locator("#app-settings-launcher").click()
    settings = page.locator("#app-settings")
    settings.wait_for(state="visible")
    settings.locator("[data-settings-reset-all]").scroll_into_view_if_needed()
    settings.locator("[data-settings-reset-all]").click()

    confirmation = page.locator("#text-input-modal")
    confirmation.wait_for(state="visible")
    assert "Reset every app setting" in confirmation.locator(
        "#text-input-title").inner_text()
    description = confirmation.locator("#text-input-description").inner_text()
    # The copy says "saved history" now; the promise is the same one.
    assert "worlds, maps, lore, saved history and project backups" in description
    assert confirmation.get_by_role(
        "button", name="Reset app settings", exact=True).is_visible()
    assert settings.get_attribute("inert") is not None
    assert settings.get_attribute("aria-hidden") == "true"
    confirmation.get_by_role("button", name="Cancel", exact=True).last.click()
    confirmation.wait_for(state="hidden")
    assert settings.is_visible()
    assert settings.get_attribute("inert") is None
    assert settings.get_attribute("aria-hidden") is None
