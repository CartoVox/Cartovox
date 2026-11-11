"""Lore that is not a point on the map, and generated lore changed where it is read.

A tester: "I submitted a lore about something that covers nearly all land in
the world, but I can only add it to a physical location on the map and shows
up in no other categories or even elsewhere in the Codex", and "I can't find an
option to, say, change the generated lore." These walk both as that author
would: an imported page filed as a phenomenon of the whole world, found under
its category and on the Overview; and a realm's history written from the
realm's own page, kept through a rebuild.
"""

from compendium_helpers import open_compendium_section
import json

import pytest
from playwright.sync_api import expect

from test_lore_import_flow import open_import

pytestmark = pytest.mark.e2e

BLIGHT = ("# The Grey Blight\n\nA mould that has crept over nearly every field in the world.\n\n"
          "It spares only the salt marshes.\n")


def codex_view(page, view):
    open_compendium_section(page, view)


def test_a_world_spanning_page_is_filed_as_a_phenomenon_of_the_whole_world(atlas_page, tmp_path):
    page = open_import(atlas_page)
    source = tmp_path / "blight.md"
    source.write_text(BLIGHT, encoding="utf-8")
    page.get_by_label("Choose lore files").set_input_files(source)
    status = page.locator("#lore-import-status")
    expect(status).to_contain_text("Review ready")
    page.get_by_label("Record type for row 1", exact=True).select_option("phenomenon")
    expect(status).to_contain_text("Conversion review updated")
    page.get_by_label("Applies to for row 1", exact=True).select_option("world")
    expect(page.get_by_label("Applies to for row 1", exact=True)).to_have_value("world")
    page.locator(".lore-import-rows article").first.screenshot(path=str(tmp_path / "review-row.png"))
    page.get_by_role("button", name="Import selected lore pages", exact=True).click()
    expect(status).to_contain_text("Lore imported.")

    # Under its category in Your lore, applying to the whole world.
    codex_view(page, "lore")
    catalog = page.locator(".lore-catalog")
    phenomena = catalog.locator("#lore-category-phenomenon")
    expect(phenomena.get_by_role("heading", name="Phenomena")).to_be_visible()
    entry = phenomena.locator("article.lore-entry", has_text="The Grey Blight")
    expect(entry).to_contain_text("Phenomenon · applies to the whole world")
    catalog.screenshot(path=str(tmp_path / "your-lore.png"))

    # On the Overview, among the lore of the whole world.
    codex_view(page, "overview")
    content = page.locator("#dossier-content")
    expect(content.get_by_role("heading", name="Across the whole world")).to_be_visible()
    world_wide = content.get_by_role("link", name="The Grey Blight", exact=True)
    expect(world_wide).to_be_visible()

    # And on its category's page of the Codex.
    codex_view(page, "places_of_power")
    expect(content.get_by_role("heading", name="Your phenomena, magic and laws")).to_be_visible()
    expect(content).to_contain_text("The Grey Blight — Phenomenon, applies to the whole world")

    # The world's own dossier carries it, and search finds it.
    found = page.evaluate("""fetch('/api/worlds/world_professionalization/gazetteer?q=grey')
      .then(r => r.json()).then(d => d.entries.map(e => [e.name, e.kind_label]))""")
    assert ["The Grey Blight", "Phenomenon"] in found
    planet = page.evaluate("""fetch('/api/worlds/world_professionalization/gazetteer/entry?id=world:world')
      .then(r => r.json())""")
    lore = next(row for row in planet["sections"] if row["id"] == "lore")
    assert lore["entries"][0]["name"] == "The Grey Blight"

    # Moved afterwards: another category and one realm, from the entry itself.
    codex_view(page, "overview")
    world_wide.click()
    entry = page.locator("article.lore-entry", has_text="The Grey Blight")
    expect(entry).to_be_visible()
    entry.get_by_role("button", name="Change the category or scope of The Grey Blight").click()
    entry.get_by_label("Category of The Grey Blight").select_option("magic")
    entry.get_by_label("Applies to for The Grey Blight").select_option("entries")
    entry.get_by_label("Find a region, people or place for The Grey Blight").fill("Westr")
    entry.locator('[data-scope-add="realms:C1"]').click()
    entry.get_by_role("button", name="Save the category and scope of The Grey Blight").click()
    expect(page.locator("#lore-catalog-status")).to_contain_text("The Grey Blight is filed as Magic or law.")
    moved = page.locator("#lore-category-magic article.lore-entry", has_text="The Grey Blight")
    expect(moved).to_contain_text("Magic or law · applies to Westreach")
    dossier = page.evaluate("""fetch('/api/worlds/world_professionalization/gazetteer/entry?id=realms:C1')
      .then(r => r.json())""")
    assert next(row for row in dossier["sections"] if row["id"] == "lore")["entries"][0]["name"] == "The Grey Blight"


def test_a_generated_realms_history_is_written_from_its_page_and_kept_through_a_rebuild(atlas_page, tmp_path):
    from world.lore_override import reapply_to_world
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    codex_view(page, "realms")
    content = page.locator("#dossier-content")
    heading = content.get_by_role("heading", name="Westreach")
    # The shared provenance words (Delta V5): Suggested, Your canon.
    expect(heading.locator(".codex-provenance")).to_have_text("Suggested")
    heading.get_by_role("button", name="Edit Westreach", exact=True).click()

    history = content.get_by_label("History for Westreach", exact=True)
    expect(history).to_be_focused()
    expect(content.get_by_role("heading", name="Edit Westreach")).to_be_visible()
    history.fill("The harbour council was founded by exiles from the drowned east.")
    # Words save on their own a moment after typing stops, or at once on
    # leaving the box; the button saves them now, and the bar says so.
    content.get_by_role("button", name="Save 1 change now", exact=True).click()
    expect(content.get_by_role("button", name="Saved", exact=True)).to_be_disabled()
    expect(content.locator(".bulk-describe-count")).to_have_text("All changes saved")
    # The save is a step the Lore editor's Undo takes back.
    expect(page.locator("#le-undo")).to_be_enabled()
    content.get_by_role("button", name="Back to Realms", exact=True).click()
    heading = content.get_by_role("heading", name="Westreach")
    expect(heading.locator(".codex-provenance")).to_have_text("Suggested, partly your canon")
    expect(content).to_contain_text("The harbour council was founded by exiles from the drowned east.")
    content.screenshot(path=str(tmp_path / "realm-history.png"))

    # A rebuild: the forge writes the lore afresh, and the author's edits are
    # laid on top of it, as after every regeneration.
    world = atlas_page.server.world_dir
    generated = json.loads((world / "world_lore.generated.json").read_text())
    generated["realms"][0]["strategic_strength"] = "Controls the western harbor, rebuilt from the seed."
    (world / "world_lore.generated.json").write_text(json.dumps(generated))
    reapply_to_world(str(world))
    saved = json.loads((world / "world_lore.json").read_text())
    assert saved["realms"][0]["history"] == "The harbour council was founded by exiles from the drowned east."
    assert saved["realms"][0]["field_status"]["history"] == "author"

    atlas_page.reload()
    # The edit recorded a revision, so the world opens past r0001.
    page.locator('#archive-grid .card-media-open[data-world-id="world_professionalization"]').click()
    page.wait_for_function("document.getElementById('active-world-title')?.textContent?.includes('Meridian Test World')")
    page.locator("#active-world-badge").wait_for(state="hidden")
    atlas_page.open_workspace("write", "dossier")
    codex_view(page, "realms")
    expect(content).to_contain_text("The harbour council was founded by exiles from the drowned east.")
    expect(content).to_contain_text("Controls the western harbor, rebuilt from the seed.")
    # The realm's dossier says whose words they are.
    dossier = page.evaluate("""fetch('/api/worlds/world_professionalization/gazetteer/entry?id=realms:C1')
      .then(r => r.json())""")
    facts = [fact for row in dossier["sections"] if row["id"] == "realm" for fact in row["facts"]]
    assert {"label": "History", "status": "authored"}.items() <= next(
        fact for fact in facts if fact["label"] == "History").items()
    assert dossier["edit"] == {"bucket": "realms", "id": "realm_0"}
