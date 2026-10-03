"""The web of relations narrowed to one name and its neighbours, zoomed and moved."""

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def test_the_web_focuses_on_one_name_and_zooms(province_page, tmp_path):
    from world.lore_override import reapply_to_world, save_lore_overrides
    from world.manager import rebuild_index
    from world.manifest import update_manifest
    world = province_page.server.data_root / "worlds" / WORLD_ID
    save_lore_overrides(str(world), {"diplomacy": {"pairs": {"realm_0|realm_1": "war"}}})
    reapply_to_world(str(world))
    characters = world / "codex" / "characters"
    characters.mkdir(parents=True, exist_ok=True)
    (characters / "Ada.md").write_text("---\nname: Ada\nparents: Bran\n---\nA pilot.\n", encoding="utf-8")
    update_manifest(str(world), {"name": "Province Test World"})
    rebuild_index()
    province_page.reload()

    page = province_page.page
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    province_page.open_workspace("write", "dossier")
    open_compendium_section(page, 'relations')
    web = page.locator("#relations-graph")
    expect(web.locator(".relations-node")).to_have_count(4)
    focus = page.get_by_label("Focus the web on one name")
    focus.select_option(label="Westreach · Realm")
    expect(web.locator(".relations-node")).to_have_count(2)
    expect(web.locator(".relations-node.is-focus")).to_contain_text("Westreach")
    whole = web.get_attribute("viewBox")
    page.get_by_role("button", name="Zoom in", exact=True).click()
    zoomed = web.get_attribute("viewBox")
    assert zoomed != whole and float(zoomed.split()[2]) < float(whole.split()[2])
    page.get_by_role("button", name="Whole web", exact=True).click()
    assert web.get_attribute("viewBox") == whole
    page.locator(".relations-view").screenshot(path=str(tmp_path / "relations-focus.png"))
    focus.select_option("")
    expect(web.locator(".relations-node")).to_have_count(4)
