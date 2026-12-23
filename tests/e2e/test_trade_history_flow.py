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
    expect(page.locator("#trade-key span")).to_have_count(18)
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


def test_trade_empire_life_reads_by_year_and_the_freight_chart_picks_a_year(history_page, viewport):
    """ES-2: forms of rule, trade ties, great works and ruins follow the year;
    the freight chart under the slider sets the year it is clicked at."""
    from world import trade_preview
    try:
        page = _open_chronicle(history_page)
        page.locator("#chronicle-history-span").fill("200")
        page.locator("#trade-panel summary").click()
        page.locator("#trade-seed").fill("17")
        page.locator("#trade-run").click()
        expect(page.locator("#trade-status")).to_have_text("Trade preview ready", timeout=60000)
        empire = page.locator("#trade-empire")
        expect(empire).to_contain_text("Trade ties:")
        expect(empire).to_contain_text("Forms of rule:")
        expect(empire).to_contain_text("Great works")
        for name in ("Wild ground", "Raided route", "Great work", "Ruin"):
            expect(page.locator("#trade-key span", has_text=name).first).to_be_visible()
        chart = page.locator("#trade-trend")
        expect(chart.locator("path")).to_have_count(1)
        year = page.locator("#trade-year")
        expect(year).to_have_value("199")
        chart.click(position={"x": 2, "y": 20})
        assert int(year.input_value()) <= 2
        expect(page.locator("#chronicle-map-overlay .trade-layer")).to_have_attribute("data-year", year.input_value())
        early = empire.inner_text()
        width = chart.bounding_box()["width"]
        chart.click(position={"x": width-2, "y": 20})
        assert int(year.input_value()) >= 196
        line = chart.locator("line")
        assert float(line.get_attribute("x1")) > 190
        late = empire.inner_text()
        assert early != late, (early, late)
        # The text and the chart stay inside the panel in every language.
        for lang in ("de", "pt", "pl", "en"):
            page.evaluate("l => window.atlasAppSettings.set({appearance:{language:l}})", lang)
            expect(page.locator("html")).to_have_attribute("lang", lang)
            expect(empire).to_contain_text(page.evaluate("AtlasInterfaceLanguage.t('Forms of rule: {forms}', {forms: ''})").strip())
            assert page.locator("#trade-panel").evaluate("e => e.scrollWidth <= e.clientWidth + 1"), (viewport, lang)
            assert chart.evaluate("e => e.getBoundingClientRect().right <= e.parentElement.getBoundingClientRect().right + 1")
        page.locator("#trade-discard").click()
        expect(page.locator("#trade-result")).to_be_hidden()
    finally:
        # A failure must not leave its preview to the next viewport's world.
        trade_preview._slot(history_page.server.data_root/"worlds"/WORLD_ID).unlink(missing_ok=True)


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
@pytest.mark.parametrize("shape", ["globe", "flat", "region"])
def test_accept_trade_and_undo_together(atlas_page, shape, monkeypatch):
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
        if shape == "flat":
            from world.flat_world import build
            build(replace(CONFIG, seed=11, width=180, height=90, out_dir=str(root),
                          flat_width_km=6000, flat_height_km=3000, world_shape="flat"))
        else:
            with worker_limit(1):
                build_world(replace(CONFIG, seed=11, width=180, height=90, out_dir=str(root),
                                    moisture_iterations=20, current_iterations=40, erosion_passes=1,
                                    n_cradles=6, n_secondary=10, n_towns=25),
                            atlas_enabled=False, prepare_deferred_atlas=False)
        if shape == "region":
            from world import region_maps, region_generation, region_peoples
            monkeypatch.setattr(region_maps, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
            seat = read_json(str(root/"world_summary.json"), {})["cradles"][0]
            region = region_maps.create_region(str(root), dict(kind="centre", lat=seat["lat"],
                         lon=seat["lon"], width=450, height=400), "Trade coast")["id"]
            region_generation.generate(str(root), region, "standard", workers=1)
            region_peoples.build(str(root), region, "standard")
        ensure_manifest(str(root), world_id=WORLD_ID, seed=11, name="Living History World",
                        project_status="completed")
        record_revision(str(root), kind="generate", label="Trade fixture",
                        resolved_config=read_json(str(root/"world_config.json"), {}))
        rebuild_index()
        atlas_page.reload()
        if shape == "region":
            page = atlas_page.page
            page.get_by_role("button", name="Open Living History World", exact=True).click()
            page.locator("#active-world-badge").wait_for(state="hidden")
            page.locator("#world-dashboard .eyebrow[data-active-revision^='r']").wait_for(state="attached")
            atlas_page.wait_for_map_ready()
            # The stage can still say idle before its first animation frame.
            # Let the region draw before navigating away to Living History.
            with page.expect_response(lambda r: "/region-tile?region="+region in r.url and r.ok) as tile:
                assert page.evaluate("r => AtlasContinentMaps.instance.openRegion(r, 'standard')", region)
            tile.value.finished()
            page.wait_for_function("document.getElementById('continent-stage').getAttribute('aria-busy') === 'false'",
                                   timeout=60000)
            page.locator("#continent-canvas").focus()
            page.keyboard.press("Shift+F10")
            page.get_by_role("menuitem", name="Grow trade from here").click()
            expect(page.locator("#trade-scope")).to_contain_text("Region")
        else:
            page = _open_chronicle(atlas_page)
        page.locator("#chronicle-history-span").fill("100")
        if shape != "region":
            page.locator("#trade-panel summary").click()
        page.locator("#trade-seed").fill("17")
        page.locator("#trade-run").click()
        expect(page.locator("#trade-apply")).to_be_visible(timeout=60000)
        page.locator("#trade-apply").click()
        page.locator("#text-input-submit").click()
        expect(page.locator("#trade-status")).not_to_contain_text("Saving", timeout=240000)
        expect(page.locator("#trade-status")).to_have_text("Filed in Chronicle")
        archive = root/"history"/"trade"
        record, = archive.glob("*.json")
        saved = read_json(str(record), {})
        assert saved["geometry"]["kind"] == {"flat": "sheet"}.get(shape, shape)
        edits = read_json(str(root/"overrides.json"), {}).get("feature_removals", [])
        works = lambda: [pin for pin in read_json(str(root/"overrides.json"), {}).get("custom_pois", [])
                         if pin.get("origin") == "trade"]
        pinned = works()
        assert len(pinned) == sum(w["completed"] is not None and w["ended"] is None
                                  for w in saved["empire"]["works"])
        towns = {op["author_name"] for op in edits if op.get("trade_town")}
        if shape == "globe":
            assert 0 < len(towns) < 45 and 0 < sum(op["action"] == "draw" for op in edits) < 60
            names = {row["name"] for row in build_gazetteer_index(str(root), write_cache=False)["entries"]}
            assert towns <= names
        elif shape == "flat":
            assert edits
        else:
            assert saved["region"] == [region, "standard"]
            assert all(op["domain"] == "region" for op in edits)
        event_id = "trade_"+record.stem
        assert any(event.get("source_event_id") == event_id
                   for era in read_json(str(root/"historical_map.json"), {})["eras"] for event in era["events"])
        atlas_page.open_chronicle_context("read")
        page.locator("#chronicle-undo").click()
        expect(page.locator("#chronicle-redo")).to_be_enabled(timeout=30000)
        assert not record.exists()
        assert not read_json(str(root/"overrides.json"), {}).get("feature_removals") and not works()
        page.locator("#chronicle-redo").click()
        expect(page.locator("#chronicle-undo")).to_be_enabled(timeout=30000)
        assert record.exists()
        assert edits == read_json(str(root/"overrides.json"), {}).get("feature_removals", [])
        assert works() == pinned
    finally:
        from world import trade_preview
        trade_preview._slot(root).unlink(missing_ok=True)
        _remove_fixture_tree(root)
        rebuild_index()


@pytest.mark.viewports("desktop", reason="the live job exclusion applies to the world across all windows")
def test_accept_refuses_while_another_job_is_running(history_page):
    import threading
    from world.jobs import JobLaunch, LIGHT_MEMORY, REGISTRY
    page = _open_chronicle(history_page)
    page.locator("#trade-panel summary").click()
    page.locator("#trade-run").click()
    apply = page.locator("#trade-apply")
    expect(apply).to_be_visible(timeout=60000)
    url = history_page.server.url + f"api/worlds/{WORLD_ID}/history/"
    run_id = page.request.get(url+"trade").json()["preview"]["run_id"]
    gate, started, done = threading.Event(), threading.Event(), threading.Event()

    def wait(handle):
        started.set()
        gate.wait(45)
        handle.complete("Ready")
        done.set()

    REGISTRY.launch(JobLaunch(world_id=WORLD_ID, seed=11, preset="balanced", runner=wait,
                              first_line="Refining", first_step="Refining", memory_class=LIGHT_MEMORY))
    try:
        assert started.wait(5)
        apply.click()
        page.locator("#text-input-submit").click()
        reason = "Wait for this world's current job to finish before accepting trade."
        expect(page.locator("#trade-status")).to_have_text(reason)
        headers = {"X-Atlas-Session": page.locator('meta[name="atlas-session-token"]').get_attribute("content")}
        reply = page.request.post(url+"run", headers=headers, data={"mode": "trade_apply", "run_id": run_id})
        assert reply.status == 409 and reply.json()["error"] == reason
        assert page.request.get(url+"trade").json()["preview"]["run_id"] == run_id
    finally:
        gate.set()
        assert done.wait(5)
    page.locator("#trade-discard").click()


@pytest.mark.viewports("desktop", reason="a fixed pair of navigable reaches in the history fixture")
def test_trade_draws_the_river_course_between_landings(history_page):
    import json
    import numpy as np

    root = history_page.server.data_root/"worlds"/WORLD_ID
    # Two connected reaches at the t36 and t41 landings. Competing
    # resources on the two banks give this service sustained traffic.
    cells = [[[43, 125], [44, 126], [44, 127], [45, 128], [45, 129], [46, 130]],
             [[43, 125], [43, 126], [44, 127], [44, 128], [44, 129], [44, 130],
              [44, 131], [45, 132], [45, 133]]]
    reaches = [dict(id=i, cells=line, mean_discharge_m3s=100, minimum_discharge_m3s=30,
                    bankfull_width_m=24, bankfull_depth_m=2, channel_gradient=.0003)
               for i, line in enumerate(cells, 84)]
    (root/"hydrology_graph.json").write_text(json.dumps(dict(river_reaches=reaches)))
    with np.load(root/"world_data.npz") as saved:
        fields = dict(saved)
    for i, key in enumerate(("canopy", "resource_precious", "resource_iron", "resource_coal")):
        fields[key] = np.random.default_rng(i).random(fields["land"].shape, dtype=np.float32)**3
    np.savez_compressed(root/"world_data.npz", **fields)
    page = _open_chronicle(history_page)
    page.locator("#chronicle-history-span").fill("100")
    page.locator("#trade-panel summary").click()
    # Whether a river's service earns its keep is the run's own story: in this
    # one it opens in the first years and still carries freight in the last.
    page.locator("#trade-seed").fill("23")
    page.locator("#trade-run").click()
    expect(page.locator("#trade-apply")).to_be_visible(timeout=45000)
    expect(page.locator("#trade-review")).to_contain_text("River service")
    path = page.locator('#chronicle-map-overlay path[data-mode="4"]').first
    expect(path).to_be_visible()
    assert path.get_attribute("d").count("L") >= 2
    page.locator("#trade-year").press("Home")
    expect(path).to_have_count(0)
    page.locator("#trade-discard").click()
