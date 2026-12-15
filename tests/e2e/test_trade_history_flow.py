"""Preview and discard a century of trade without filing it in the world."""
import hashlib

import pytest
from playwright.sync_api import expect

from test_living_history_flow import WORLD_ID, _open_chronicle, history_page

pytestmark = pytest.mark.e2e


def test_trade_preview_scrubs_the_main_map_and_discards(history_page, viewport):
    page = _open_chronicle(history_page)
    world = history_page.server.data_root / "worlds" / WORLD_ID

    def hashes():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in world.iterdir() if p.is_file()}

    before = hashes()
    page.locator("#chronicle-history-span").fill("100")
    page.locator("#trade-panel summary").click()
    page.locator("#trade-seed").fill("17")
    page.locator("#trade-run").click()
    expect(page.locator("#trade-status")).not_to_contain_text("Growing trade", timeout=30000)
    expect(page.locator("#trade-status")).to_have_text("Trade preview ready")
    expect(page.locator("#trade-key span")).to_have_count(13)
    expect(page.locator("#chronicle-map-overlay .trade-layer")).to_have_attribute("data-year", "99")
    page.locator("#trade-year").press("Home")
    expect(page.locator("#chronicle-map-overlay .trade-layer")).to_have_attribute("data-year", "0")
    assert page.locator("#trade-panel").evaluate("e => e.scrollWidth <= e.clientWidth + 1"), viewport
    page.locator("#trade-map").click()
    expect(page.locator("#trade-overlay .trade-layer")).to_have_attribute("data-year", "0")
    page.locator("#trade-bar input").press("End")
    expect(page.locator("#trade-overlay .trade-layer")).to_have_attribute("data-year", "99")
    expect(page.locator("#trade-overlay circle").first).to_be_visible()
    page.locator("#trade-bar button").click()
    expect(page.locator("#trade-year")).to_have_value("99")
    page.locator("#trade-discard").click()
    expect(page.locator("#trade-result")).to_be_hidden()
    assert hashes() == before


def test_trade_shortcut_uses_the_point_and_localised_controls(history_page, viewport):
    page = history_page.page
    page.get_by_role("button", name="Open Living History World", exact=True).click()
    page.locator("#active-world-badge").wait_for(state="hidden")
    page.locator("#world-dashboard .eyebrow[data-active-revision^='r']").wait_for(state="attached")
    area = page.locator("#map-viewport")
    box = area.bounding_box()
    x, y = round(box["x"]+box["width"]*.56), round(box["y"]+box["height"]*.47)
    place = page.evaluate("([x,y]) => AtlasMapGeometry.pointToLatLon(currentGeoRect(), x, y)", [x, y])
    page.mouse.click(x, y, button="right")
    page.get_by_role("menuitem", name="Grow trade from here").click()
    expect(page.locator("#trade-scope")).to_contain_text(f"{place['lon']:.2f}°")
    expect(page.locator("#trade-scope")).to_contain_text(f"{place['lat']:.2f}°")
    for lang in ("de", "fr", "pl", "es", "pt", "en"):
        page.evaluate("l => window.atlasAppSettings.set({appearance:{language:l}})", lang)
        expect(page.locator("html")).to_have_attribute("lang", lang)
        expect(page.locator("#trade-run")).to_have_text(page.evaluate("AtlasInterfaceLanguage.t('Preview trade')"))
        assert page.locator("#trade-panel").evaluate("e => e.scrollWidth <= e.clientWidth + 1"), (viewport, lang)


@pytest.mark.viewports("desktop", reason="one real rebuild with saved names, routes and a Chronicle entry")
def test_trade_rebuild_and_filing_are_independent(atlas_page):
    from dataclasses import replace
    from conftest import _remove_fixture_tree
    from e2e.prebuilt import build_world
    from world.config import CONFIG
    from world.gazetteer import build_gazetteer_index
    from world.generation_performance import worker_limit
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, record_revision, read_json

    root = atlas_page.server.data_root / "worlds" / WORLD_ID
    if root.exists():
        _remove_fixture_tree(root)
    try:
        with worker_limit(1):
            build_world(replace(CONFIG, seed=11, width=180, height=90, out_dir=str(root),
                                moisture_iterations=20, current_iterations=40, erosion_passes=1,
                                n_cradles=6, n_secondary=10, n_towns=25),
                        atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(root), world_id=WORLD_ID, seed=11, name="Living History World",
                        project_status="completed")
        record_revision(str(root), kind="generate", label="Trade fixture",
                        resolved_config=read_json(str(root/"world_config.json"), {}))
        rebuild_index()
        atlas_page.reload()
        page = _open_chronicle(atlas_page)
        page.locator("#chronicle-history-span").fill("100")
        page.locator("#trade-panel summary").click()
        page.locator("#trade-seed").fill("17")
        page.locator("#trade-run").click()
        expect(page.locator("#trade-apply")).to_be_visible(timeout=60000)
        page.locator("#trade-apply").click()
        page.locator("#text-input-submit").click()
        expect(page.locator("#trade-file")).to_be_visible(timeout=240000)
        archive = root/"history"/"trade"
        assert not list(archive.glob("*.json"))
        edits = read_json(str(root/"overrides.json"), {})["feature_removals"]
        towns = {op["author_name"] for op in edits if op.get("trade_town")}
        assert towns and any(op.get("action") == "draw" for op in edits)
        names = {row["name"] for row in build_gazetteer_index(str(root), write_cache=False)["entries"]}
        assert towns <= names
        page.locator("#trade-file").click()
        expect(page.locator("#trade-status")).to_have_text("Filed in Chronicle", timeout=15000)
        record, = archive.glob("*.json")
        event_id = "trade_"+record.stem
        assert any(event.get("source_event_id") == event_id
                   for era in read_json(str(root/"historical_map.json"), {})["eras"] for event in era["events"])
    finally:
        _remove_fixture_tree(root)
        rebuild_index()
