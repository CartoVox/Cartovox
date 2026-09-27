"""The map tinted by relations: every realm coloured by its stance toward the one chosen."""
import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def test_a_war_shows_on_the_map(province_page, tmp_path):
    from world.lore_override import reapply_to_world, save_lore_overrides
    world = str(province_page.server.data_root / "worlds" / WORLD_ID)
    from world.manager import rebuild_index
    from world.manifest import update_manifest
    save_lore_overrides(world, {"diplomacy": {"pairs": {"realm_0|realm_1": "war"}}})
    reapply_to_world(world)
    # A lore save names the project after the world in its lore; this one
    # keeps its own name so it is not mistaken for the Meridian fixture.
    update_manifest(world, {"name": "Province Test World"})
    rebuild_index()
    province_page.reload()

    page = province_page.page
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    page.locator("#world-dashboard .eyebrow").filter(has_text="Active r0001").wait_for(state="attached")
    province_page.open_world_tool("#btn-lore-overlay")
    choice = page.locator("#lore-overlay-relations")
    choice.wait_for(state="visible")
    choice.select_option("realm_0")
    tints = page.locator(".lore-realm-tint")
    expect(tints).to_have_count(2)
    expect(page.locator(".lore-realm-tint.is-chosen")).to_have_count(1)
    war = page.locator(".lore-realm-tint:not(.is-chosen)")
    assert "#b0271f" in (war.get_attribute("style") or "")
    assert (war.get_attribute("d") or "").startswith("M")
    expect(page.locator("#lore-overlay-relations-key")).to_contain_text("At war")
    page.locator("#map-container").screenshot(path=str(tmp_path / "relations-map.png"))
    choice.select_option("")
    expect(tints).to_have_count(0)
