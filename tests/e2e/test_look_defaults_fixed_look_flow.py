"""Make these my defaults keeps only a look the world offers (menu audit,
1.2). A ring world draws in one fixed look with none to choose; the button
said "Saved. New worlds start in this look." there while the preferences
dropped the look. It now waits and says why; on a planet it saves the look.
"""
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

RING_ID = "world_look_defaults_ring"
REASON = "This map draws in one fixed look. Open a planet’s map to make its look your default."


def _build_ring():
    from world.config import PlanetConfig
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root

    world_dir = Path(worlds_root()) / RING_ID
    if not (world_dir / "world_data.npz").exists():
        build(PlanetConfig(width=360, height=90, world_shape="flat", flat_edge="ring", seed=11,
                           ring_landform="many", out_dir=str(world_dir),
                           flat_width_km=24000.0, flat_height_km=6000.0))
        ensure_manifest(str(world_dir), world_id=RING_ID, seed=11, name=RING_ID,
                        project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()


def _defaults_button(page):
    menu = page.locator("#map-view-menu")
    if menu.get_attribute("open") is None:
        menu.locator("summary").first.click()
    button = page.locator("#btn-map-look-defaults")
    button.scroll_into_view_if_needed()
    return button


@pytest.mark.viewports("desktop", "minimum")
def test_a_ring_has_no_look_to_make_the_default(atlas_page):
    page = atlas_page.page
    _build_ring()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {RING_ID}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    atlas_page.wait_for_map_ready()
    button = _defaults_button(page)
    expect(button).to_be_disabled()
    expect(button).to_have_attribute("aria-description", REASON)
    assert page.evaluate("() => atlasAppSettings.get().defaults?.mapLook ?? null") is None

    # On a planet the look on screen is one it offers, and it is kept.
    atlas_page.reload()
    atlas_page.open_fixture_world()
    button = _defaults_button(page)
    expect(button).to_be_enabled()
    button.click()
    expect(page.locator("#map-look-defaults-status")).to_contain_text("Saved.")
    look = page.evaluate("() => atlasAppSettings.get().defaults.mapLook")
    assert look["map_style"] == page.evaluate("state.mapPresentation.map_style")
