"""Old names in the books: a renamed port found in a chapter and changed there."""

from compendium_helpers import open_compendium_section
import json

import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def test_a_chapter_is_brought_up_to_date_with_a_rename(province_page):
    from world.manuscript import list_manuscript, read_chapter, save_chapter, update_manuscript
    world = province_page.server.data_root / "worlds" / WORLD_ID
    registry = json.loads((world / "name_registry.json").read_text())
    for row in registry["records"]:
        if row["id"] == "C1":
            row["generated"], row["canonical"] = row["canonical"], "Saltmere"
    (world / "name_registry.json").write_text(json.dumps(registry))
    book = update_manuscript(str(world), {"action": "create_book", "title": "The Salt Road"})["book"]["id"]
    update_manuscript(str(world), {"action": "create_chapter", "book": book, "title": "Arrival"})
    chapter = list_manuscript(str(world))["books"][0]["chapters"][0]["file"]
    save_chapter(str(world), book, chapter, "They reached Westhaven at dusk.\n")

    page = province_page.page
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    province_page.open_workspace("write", "dossier")
    open_compendium_section(page, 'impact')
    row = page.locator(".impact-row")
    expect(row).to_contain_text("Westhaven → Saltmere")
    expect(row).to_contain_text("reached Westhaven at dusk")
    row.get_by_role("button", name="Change them in The Salt Road").click()
    expect(page.locator("#impact-status")).to_contain_text("Changed 1")
    expect(page.locator("#impact-none")).to_be_visible()
    assert "reached Saltmere at dusk" in read_chapter(str(world), book, chapter)["markdown"]
