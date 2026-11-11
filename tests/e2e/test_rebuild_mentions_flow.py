"""A chapter that names a place the rebuild moved is in the rebuild review (F-7).

A link follows its place through a rebuild; a plain sentence cannot. The
Naming studio's rebuild review lists each chapter's plain mentions of a
place the last rebuild moved a long way or did not find, quotes the
sentence, and opens the chapter.
"""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_mention_to_check_quotes_its_sentence_and_opens_its_chapter(atlas_page):
    from world.manuscript import list_manuscript, update_manuscript
    from world.rebuild_follow import plain_mentions, write_mentions
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / "world_professionalization"
    # The Naming studio reads the registry from the summary, as a built world has it.
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry
    summary = json.loads((world / "world_summary.json").read_text())
    summary["name_registry"] = write_name_registry(str(world), summary["names"], 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)
    book = update_manuscript(str(world), {"action": "create_book", "title": "Harbours"})["book"]["id"]
    update_manuscript(str(world), {"action": "create_chapter", "book": book, "title": "Arrival"})
    chapter = list_manuscript(str(world))["books"][0]["chapters"][0]["file"]
    (world / "codex" / "novels" / book / f"{chapter}.md").write_text(
        "The boats came into Westhaven at dusk.\n", encoding="utf-8")
    # What a rebuild that moved Westhaven 560 km writes (world/override.py).
    write_mentions(str(world), plain_mentions(str(world), [
        {"bucket": "cities", "feature_id": "C1", "name": "Westhaven", "fate": "moved", "km": 560}]))
    assert json.loads((world / "rebuild_mentions.json").read_text())["mentions"]

    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "names")
    review = page.locator("section.rebuild-mentions")
    expect(review).to_contain_text("Mentions to check")
    expect(review).to_contain_text("The rebuild moved this settlement 560 km.")
    expect(review.locator("blockquote")).to_have_text("The boats came into Westhaven at dusk.")
    review.get_by_role("button", name="Open the chapter").click()
    expect(page.locator("#tab-manuscript")).to_have_class("tab-view active")
    expect(page.locator("#tab-manuscript .ProseMirror").first).to_contain_text(
        "The boats came into Westhaven at dusk.")
