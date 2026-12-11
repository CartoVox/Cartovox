"""Chronicle branches: a what-if history made from year 25, changed apart from the canon one, compared with it and adopted."""
import json

import pytest
from playwright.sync_api import expect

from test_chronicle_years_flow import open_chronicle_with_a_war
from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def confirm(page, title, button):
    page.locator("#text-input-title").filter(has_text=title).wait_for(state="visible")
    expect(page.locator("#text-input-submit")).to_have_text(button)
    page.locator("#text-input-submit").click()


def test_a_history_that_never_was(province_page, tmp_path):
    page = open_chronicle_with_a_war(province_page)
    page.locator("#chronicle-scale").select_option("year")
    page.locator("#chronicle-timeline").fill("25")
    # Branching is editing: it lives in Edit, beside what it changes.
    province_page.open_chronicle_context("edit")
    expect(page.locator("#chronicle-branch")).to_have_value("canon")
    expect(page.locator("#chronicle-branch-note")).to_contain_text("Edits change the canon history")
    expect(page.locator("#chronicle-branch-delete")).to_be_disabled()

    page.locator("#chronicle-branch-add").click()
    page.locator("#text-input-title").filter(has_text="Branch the history here").wait_for(state="visible")
    page.locator("#text-input-value").fill("The salt stayed cheap")
    page.get_by_role("button", name="Make the branch", exact=True).click()
    page.locator("#chronicle-status").filter(has_text="Editing the branch").wait_for()
    expect(page.locator("#chronicle-branch")).not_to_have_value("canon")
    expect(page.locator("#chronicle-branch-note")).to_contain_text("canon is not touched")

    # In the branch the war never happens; canon keeps it. Read names the
    # branch being read; the war is read, then edited, and deleted there.
    province_page.open_chronicle_context("read")
    expect(page.locator("#chronicle-read-line")).to_contain_text("The branch “The salt stayed cheap”")
    page.locator("#chronicle-events [data-chronicle-edit-event]").filter(has_text="The Salt War").click()
    # Choosing it reads it first; Edit event is one click from there.
    page.locator("#chronicle-connections [data-connection-edit]").click()
    expect(page.locator("#chronicle-event-provenance")).to_contain_text("Your event.")
    page.locator("#chronicle-delete-event").click()
    confirm(page, "Delete the event", "Delete event")
    expect(page.locator("#chronicle-read")).to_be_visible()
    expect(page.locator("#chronicle-events")).not_to_contain_text("The Salt War")
    world = province_page.server.data_root / "worlds" / WORLD_ID
    saved = json.loads((world / "historical_map.json").read_text())
    assert any(row["title"] == "The Salt War" for row in saved["eras"][0]["events"])
    assert not any(row["title"] == "The Salt War" for row in saved["branches"][0]["eras"][0]["events"])
    assert saved["branches"][0]["fork_year"] == 25

    page.locator("#chronicle-compare-branch").select_option(label="Canon")
    changes = page.locator("#chronicle-changes")
    expect(changes).to_contain_text("Only in Canon: The Salt War")
    expect(page.locator("#chronicle-map-overlay .chronicle-war.is-ended")).to_have_count(1)
    page.locator(".chronicle-stage").screenshot(path=str(tmp_path / "chronicle-branches.png"))

    province_page.open_chronicle_context("edit")
    page.locator("#chronicle-branch-adopt").click()
    confirm(page, "the canon history?", "Make it canon")
    page.locator("#chronicle-status").filter(has_text="is the canon history now").wait_for()
    saved = json.loads((world / "historical_map.json").read_text())
    assert not any(row["title"] == "The Salt War" for row in saved["eras"][0]["events"])
    assert saved["branches"][0]["title"] == "Before “The salt stayed cheap”"

    page.locator("#chronicle-branch").select_option(saved["branches"][0]["id"])
    page.locator("#chronicle-status").filter(has_text="Reading").wait_for()
    page.locator("#chronicle-branch-delete").click()
    confirm(page, "Delete the branch", "Delete branch")
    page.locator("#chronicle-status").filter(has_text="reading the canon history").wait_for()
    assert "branches" not in json.loads((world / "historical_map.json").read_text())
