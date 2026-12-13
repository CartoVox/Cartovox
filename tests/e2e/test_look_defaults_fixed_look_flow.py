"""Make these my defaults keeps only a look the map offers (menu audit,
1.2). A sheet drew in one fixed look ('flat', no map look at all); the
button said "Saved. New worlds start in this look." there while the
preferences dropped the look. A sheet with no looks to choose waits and
says why (tests/test_map_catalog_module.py); a ring that offers looks
saves one of them, as a planet does.
"""
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

RING_ID = "world_look_defaults_ring"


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


def _keeps_an_offered_look(page):
    button = _defaults_button(page)
    expect(button).to_be_enabled()
    button.click()
    expect(page.locator("#map-look-defaults-status")).to_contain_text("Saved.")
    saved = page.evaluate("() => atlasAppSettings.get().defaults.mapLook")
    offered = page.evaluate("() => (state.mapPresentation.style_options || []).map(row => row.id)")
    assert saved["map_style"] == page.evaluate("state.mapPresentation.map_style || 'natural'")
    assert saved["map_style"] in offered, (saved, offered)


@pytest.mark.viewports("desktop", "minimum")
def test_make_these_my_defaults_keeps_a_look_the_map_offers(atlas_page):
    page = atlas_page.page
    _build_ring()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {RING_ID}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    atlas_page.wait_for_map_ready()
    _keeps_an_offered_look(page)

    atlas_page.reload()
    atlas_page.open_fixture_world()
    _keeps_an_offered_look(page)
