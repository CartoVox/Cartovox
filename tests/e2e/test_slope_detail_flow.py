"""The Slope Detail Curve on a ringworld (web/slope-detail-curve.js,
world/world_slope_detail.py).

A small ringworld opens on the map; Tools › Closer maps › Slope detail
stands only there (the fixture globe has none). The panel measures the
world and this computer, draws the curve, and prices it. A curve whose
finer ground fits is rebuilt into the world through the build window,
the world keeps its name and author notes, and Swap with previous puts
the version before back -- and swaps again. In German at the minimum
window (960 x 640) no control in the panel is cut off.
"""
import dataclasses
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e

WORLD_ID = "e2e-slope-ring"
#: The panel's own words beside the scan's standard controls (a checkbox's
#: value "on" is not text an author reads).
PANEL_TEXT = "#slope-detail-panel :is(p, span, strong, dt, dd, output)"
WORLD_NAME = "E2E Slope Ring"


def _build_ring():
    from e2e.prebuilt import build_world
    from world.config import CONFIG
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        world_dir.mkdir(parents=True, exist_ok=True)
        cfg = dataclasses.replace(
            CONFIG, out_dir=str(world_dir), seed=4242, width=180, height=90,
            world_shape="flat", flat_outline="rectangle", flat_edge="ring",
            flat_width_km=1600.0, flat_height_km=400.0, ring_globe="",
            ring_light_source="central", ring_air_holder="field", ring_rim_height_m=0.0,
            stellar_irradiance_wm2=660.0, target_land_fraction=0.45)
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=4242,
                        name=WORLD_NAME, project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


@pytest.mark.viewports('desktop', reason='one ring build and a world rebuild; the German check sets its own size')
def test_slope_detail_rebuilds_a_ringworld_and_swaps_back(atlas_page):
    page = atlas_page.page
    world_dir = _build_ring()
    try:
        # The fixture globe has no Slope detail.
        atlas_page.open_fixture_world()
        assert page.locator('#btn-slope-detail').is_hidden()

        atlas_page.reload()
        page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
        page.wait_for_function("() => document.body.classList.contains('flat-world-open')",
                               timeout=240_000)
        atlas_page.wait_for_map_ready()
        from world.manifest import load_manifest
        name_before = load_manifest(str(world_dir))["name"]
        assert name_before == WORLD_NAME

        # Tools › Closer maps › Slope detail.
        page.locator('#map-tools-menu > summary').click()
        button = page.locator('#btn-slope-detail')
        expect(button).to_be_visible()
        group = button.evaluate("node => node.closest('.world-tool-section')"
                                "?.querySelector('.world-tool-group')?.dataset.i18n || ''")
        assert group == 'Closer maps'
        button.click()
        panel = page.locator('#slope-detail-panel')
        expect(panel).to_be_visible()
        expect(page.locator('#slope-detail-machine')).to_contain_text('cores')
        expect(page.locator('#slope-detail-scope')).to_have_value('world')
        expect(page.locator('#slope-detail-disk')).not_to_have_text('—', timeout=60_000)
        assert page.locator('#slope-detail-floor option').count() >= 1
        assert page.evaluate("() => AtlasSlopeDetailCurve.instance.state().knots.length") >= 2
        cut = [row for row in scan(page, PANEL_TEXT)
               if "slope-detail" in row["selector"] or row["selector"].startswith("#btn-slope")]
        assert not cut, "Cut-off text in the Slope Detail Curve:\n" + format_rows(cut)

        initial = page.evaluate("AtlasSlopeDetailCurve.instance.state().knots")
        page.locator('#slope-coordinates summary').click()
        page.locator('#slope-add').press('Enter')
        rows = page.locator('#slope-knots .slope-knot')
        expect(rows).to_have_count(len(initial) + 1)
        rows.nth(1).locator('input').last.fill('0.5')
        rows.nth(1).locator('input').last.press('Tab')
        page.locator('#slope-reset').click()
        assert page.evaluate("AtlasSlopeDetailCurve.instance.state().knots") == initial
        page.locator('#slope-coordinates summary').click()

        # A ready-made curve prices itself again.
        with page.expect_response(lambda r: r.request.method == 'POST'
                                  and r.url.endswith('/world-slope-curve')) as priced:
            page.locator('#slope-detail-preset').select_option('cliffs')
        assert priced.value.ok, priced.value.text()

        # Rebuild, confirmed, followed in the build window.
        run = page.locator('#btn-slope-detail-run')
        expect(run).to_be_enabled()
        with page.expect_response(lambda r: r.request.method == 'POST'
                                  and r.url.endswith('/world-slope-detail')) as started:
            run.click()
            expect(page.locator('#text-input-title')).to_contain_text('Rebuild the world map')
            page.locator('#text-input-submit').click()
        assert started.value.ok, started.value.text()
        page.wait_for_function(
            "() => !AtlasSlopeDetailCurve.instance.state().running", timeout=600_000)
        # The build window ends on its finished state; the author opens the map.
        view = page.locator('#generation-modal.is-revealed #btn-view-generated-world')
        view.wait_for(timeout=120_000)
        view.click()
        page.locator('#generation-modal').wait_for(state="hidden")
        atlas_page.wait_for_map_ready()
        record = (world_dir / "world_slope_detail.json")
        assert record.exists()
        assert (world_dir / ".slope-detail" / "previous").is_dir()
        assert not (world_dir / ".slope-detail" / "staging").exists()
        assert load_manifest(str(world_dir))["name"] == name_before
        assert page.evaluate("() => state.activeWorldId") == WORLD_ID

        # Swap with previous, and back.
        if panel.is_hidden():
            atlas_page.open_world_tool('#btn-slope-detail')
        swap = page.locator('#btn-slope-detail-swap')
        expect(swap).to_be_enabled(timeout=60_000)
        with page.expect_response(lambda r: r.request.method == 'POST'
                                  and r.url.endswith('/world-slope-curve')) as swapped:
            swap.click()
        assert swapped.value.ok, swapped.value.text()
        expect(page.locator('#slope-detail-status')).to_contain_text('Swapped')
        expect(swap).to_be_enabled(timeout=60_000)

        # German, at the smallest window: nothing in the panel is cut off.
        page.set_viewport_size({"width": 960, "height": 640})
        page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
        page.wait_for_function("document.documentElement.lang === 'de'")
        if panel.is_hidden():
            atlas_page.open_world_tool('#btn-slope-detail')
        expect(page.locator('#slope-detail-panel .eyebrow')).to_have_text('Hangdetailkurve')
        expect(page.locator('#btn-slope-detail-run')).to_have_text('Weltkarte neu aufbauen')
        # Script-written choices are said again in the new language.
        expect(page.locator('#slope-detail-scope option').first).to_have_text('Die ganze Weltkarte')
        expect(page.locator('#slope-detail-disk')).not_to_have_text('—', timeout=60_000)
        cut = [row for row in scan(page, PANEL_TEXT)
               if "slope-detail" in row["selector"] or row["selector"].startswith("#btn-slope")]
        assert not cut, "Cut-off text in the Slope Detail Curve:\n" + format_rows(cut)
    finally:
        page.evaluate("atlasAppSettings.set({appearance: {language: 'en'}})")
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)


@pytest.mark.viewports('desktop', reason='what the panel knows of a running rebuild does not depend on the window')
def test_a_rebuild_found_running_gives_its_buttons_back_when_it_ends(atlas_page):
    """The page was reloaded in the middle of a rebuild: the panel finds it
    running and waits. When it ended, Rebuild and Swap used to stay disabled."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    job = {"status": "running", "kind": "world_slope_detail"}
    estimate = {"estimated_bytes": 1000, "current_bytes": 0, "peak_ram_bytes": 1000, "estimated_seconds": 1,
                "fits_memory": True, "fits_budget": True, "tiers": []}
    page.route("**/api/worlds/slope-world/continents", lambda route: route.fulfill(json={"continents": []}))
    page.route("**/api/worlds/slope-world/world-slope-curve", lambda route: route.fulfill(json={
        "std_cell_km": 10, "hardware": {"cores": 4, "avail_ram_bytes": 1e9, "auto_max_per": 16},
        "curve": {"knots": [[0, 10], [60, 1]], "max_per": 16}, "estimate": estimate,
        "previous": {"exists": True, "timestamp": "today"}}))
    page.route("**/api/generate/status?world_id=slope-world", lambda route: route.fulfill(json=job))
    page.evaluate("""async () => {
      window.slopePanel = AtlasSlopeDetailCurve.create(document, window);
      slopePanel.worldOpened({id: 'slope-world', name: 'Slope'}, {});
      await slopePanel.open();
    }""")
    run, swap = page.locator('#btn-slope-detail-run'), page.locator('#btn-slope-detail-swap')
    expect(run).to_be_disabled()
    expect(swap).to_be_disabled()
    job["status"] = "completed"
    expect(run).to_be_enabled(timeout=15_000)
    expect(swap).to_be_enabled()
    expect(page.locator('#slope-detail-status')).not_to_contain_text('running')
    page.evaluate("slopePanel.worldOpened(null, null)")
