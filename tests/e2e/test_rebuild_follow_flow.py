"""What a rebuild changed under a regional project, and the links it could not follow.

A rebuild moves the marks drawn on a place with the place and notes, on each
regional project, what changed there (world/rebuild_follow.py). The panel
shows the note until the author dismisses it. A link in the author's writing
to a place the rebuild did not find is listed in the naming studio's
Released in a rebuild.
"""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"
NOTE = ["The ground changed under 40% of this region: raised up to 900 m.",
        "Moved a little: Westhaven; the pins and route points on it moved too."]


def test_a_regional_project_shows_what_the_rebuild_changed_until_dismissed(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    (world / "regional_projects.json").write_text(json.dumps({"active_id": "changed", "projects": [
        {"id": "changed", "title": "Keep district", "center": {"lat": 5, "lon": 10},
         "rebuild_changes": {"at": 1790000000, "lines": NOTE}},
        {"id": "quiet", "title": "Quiet coast", "center": {"lat": -20, "lon": 40}}]}))
    atlas_page.open_fixture_world()
    page.evaluate("async () => { await regionalProjectsDomain.load(); switchTab('region-project'); }")
    note = page.locator("#region-project-inherited .regional-rebuild-note")
    expect(note).to_contain_text("Changed by the rebuild")
    for line in NOTE:
        expect(note).to_contain_text(line)

    note.get_by_role("button", name="Dismiss", exact=True).click()
    expect(note).to_have_count(0)
    saved = json.loads((world / "regional_projects.json").read_text())
    assert [row.get("rebuild_changes") for row in saved["projects"]] == [None, None]

    # A project the rebuild left alone never shows one.
    page.locator("#region-project-select").select_option("quiet")
    expect(page.locator("#region-project-heading")).to_contain_text("Quiet coast")
    expect(note).to_have_count(0)


def test_a_link_to_a_place_the_rebuild_did_not_find_is_listed(atlas_page):
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    # The naming studio opens on a world with a name registry, as a rebuilt one has.
    summary = json.loads((world / "world_summary.json").read_text())
    summary["name_registry"] = write_name_registry(str(world), summary["names"], 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)
    (world / "world_name_reconciliation.json").write_text(json.dumps({
        "version": 1, "released_names": [],
        "released_entries": [{"section": "link", "bucket": "cities", "feature_id": "t9",
                              "name": "Kurahara", "owner": "The Long Road — Harbour",
                              "released_by": "rebuild"}]}))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "names")
    card = page.locator("article.name-record:visible").filter(
        has=page.locator("h3", has_text="Kurahara")).first
    expect(card).to_contain_text("link · settlement")
    expect(card).to_contain_text("The Long Road — Harbour links to it; the link is left as you wrote it")
