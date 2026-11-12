"""The Import route items of the 22 October author-experience audit.

A river-free outline used to be said to hold rivers, with "Keep the rivers I
drew" chosen for the author; its straits and inlets were filled in as land.
"""
import pytest

from e2e.test_v082_flow import open_create
from test_map_rivers import outline, sheet

pytestmark = pytest.mark.e2e


def _upload(page, name, data):
    with page.expect_response("**/api/import-workshop/inspect") as inspected:
        page.locator("#terrain-heightfield-file").set_input_files({
            "name": name, "mimeType": "image/png", "buffer": data})
    page.wait_for_function(
        "document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    return inspected.value.json()


def test_a_river_free_outline_keeps_its_water_and_says_what_rivers_would_change(atlas_page):
    from playwright.sync_api import expect

    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    # The plain outline: since c45176a20 reads ink inside the land as rivers,
    # the inked coast holds no candidate stroke at all, so there would be no
    # change to describe (tests/test_map_rivers.py uses the same sheet).
    review = _upload(page, "outline.png", outline())
    rivers = review["map_rivers"]
    assert rivers["chosen"] == "auto" and rivers["mode"] == "water"
    assert rivers["confidence"] == "low" and rivers["found"] > 0

    field = page.locator("[data-import-rivers-field]")
    expect(field.locator('[data-import-river-confidence="low"]')).to_be_visible()
    water = field.locator('[data-import-rivers][value="water"]')
    expect(water).to_be_checked()
    expect(field.locator('label:has([data-import-rivers][value="water"]) '
                         '[data-import-river-recommended]')).to_be_visible()
    change = field.locator("[data-import-river-change]")
    expect(change).to_be_visible()
    expect(change).to_contain_text("landmasses")
    # The candidates are drawn over the author's own map whichever answer stands.
    assert page.locator("[data-import-river-overlay]").count() == 1

    with page.expect_response("**/api/import-workshop/inspect") as kept:
        field.locator('[data-import-rivers][value="author"]').check()
    page.wait_for_function(
        "document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    answered = kept.value.json()
    assert answered["map_rivers"]["chosen"] == "author"
    assert answered["map_rivers"]["mode"] == "author"
    assert answered["after"]["land_share"] >= review["after"]["land_share"]
    expect(page.locator('[data-import-rivers][value="author"]')).to_be_checked()


def test_rivers_drawn_in_their_own_colour_are_kept_by_default(atlas_page):
    from playwright.sync_api import expect

    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    review = _upload(page, "rivers.png", sheet())
    assert review["map_rivers"]["confidence"] == "high"
    assert review["map_rivers"]["mode"] == "author"
    field = page.locator("[data-import-rivers-field]")
    expect(field.locator('[data-import-river-confidence="high"]')).to_be_visible()
    expect(field.locator('[data-import-rivers][value="author"]')).to_be_checked()


def _plate_map(page):
    """Import a coastline with three plate regions read as plate colours."""
    from test_plate_map_motions import three_sectors
    from test_tectonic_import_guide import coast

    page.locator('.create-route-segment[data-create-segment="own"]').click()
    _upload(page, "coast.png", coast()[1])
    page.locator("#create-step-guides").click()
    row = page.locator('[data-import-guide-row="tectonic"]')
    with page.expect_file_chooser() as chooser:
        row.locator('[data-import-guide-choose="tectonic"]').click()
    with page.expect_response("**/api/import-workshop/inspect"):
        chooser.value.set_files({"name": "sectors.png", "mimeType": "image/png",
                                 "buffer": three_sectors()["tectonic"]["data"]})
    page.wait_for_function(
        "document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    with page.expect_response("**/api/import-workshop/inspect") as read:
        row.locator("[data-import-tectonic-format]").select_option("plate-colors")
    page.wait_for_function(
        "document.getElementById('import-workshop').getAttribute('aria-busy') !== 'true'")
    return row, read.value.json()


def test_a_plate_map_fills_the_tectonic_director_and_its_motions_reach_the_build(atlas_page):
    """The audit's nine accepted plate regions left the Director at zero
    plates. Its regions are the Director's plates now, and a motion given to
    two of them is previewed along their edge and sent with the build."""
    from playwright.sync_api import expect

    page = open_create(atlas_page)
    row, review = _plate_map(page)
    # Placed where the map sits on the planet, west to east.
    regions = sorted(review["guides"]["layers"]["tectonic"]["world"]["regions"],
                     key=lambda region: region["lon"])
    west, middle = regions[0], regions[1]

    row.locator("[data-import-plate-motions]").click()
    guide = page.locator("#director-guide")
    expect(guide).to_contain_text("3 regions")
    expect(page.locator("#director-map .director-seed.is-guide")).to_have_count(3)
    expect(guide).to_contain_text("wait on a simulated motion")
    # Nothing given yet: the plan asks nothing of the build.
    assert page.evaluate("tectonicDirectorDomain.payload()") is None

    page.locator("#director-stage-toggle-motion").click()
    for region, bearing in ((west, 90), (middle, 270)):
        plate = "plate-map-%d" % (region["id"] + 1)
        bearing_input = page.locator(
            '#director-stage-motion [data-director-id="%s"] input[type="number"]' % plate).first
        bearing_input.fill(str(bearing))
        bearing_input.dispatch_event("change")
    with page.expect_response("**/api/tectonic-director/preflight"):
        page.locator("#btn-director-apply").click()
    expect(guide).to_contain_text("converge along 100%")
    payload = page.evaluate("tectonicDirectorDomain.payload()")
    assert sorted((plate["guide_region"], plate["drift_bearing_deg"]) for plate in payload["plates"]) \
        == sorted([(west["id"], 90), (middle["id"], 270)])

    atlas_page.open_create_step("review")
    page.locator("[data-confirm-import]").click()
    page.locator("[data-import-continue]").click()
    expect(page.locator("#create-stage-build")).to_be_visible()
    # One account of what the world is built from, and the recipe's land
    # shape no longer named as though it were built.
    summary = page.locator("#create-import-summary")
    expect(summary).to_be_visible()
    expect(summary).to_contain_text("coast.png, read as a coastline mask")
    expect(summary).to_contain_text("Generated by CartoVox inside your coastline")
    expect(summary).to_contain_text("Tectonic plate map, 3 plate regions, 2 given a motion")
    expect(summary).to_contain_text("its land shape and its search checks are not used")
    expect(page.locator("#create-build-time")).to_contain_text("Your imported map")
    page.route("**/api/generate", lambda route: route.fulfill(json={"world_id": "plate-map-browser"}))
    page.route("**/api/generate/status?*", lambda route: route.fulfill(json={
        "kind": "generation", "world_id": "plate-map-browser", "status": "queued",
        "progress": 0, "logs": [], "log_from": 0, "log_total": 0}))
    with page.expect_request("**/api/generate") as request:
        page.locator("#btn-generate-full").click()
        page.locator("#text-input-value").fill("Three Plates")
        page.get_by_role("button", name="Build world", exact=True).click()
    sent = request.value.post_data_json["tectonic_intent"]
    assert sorted(plate["guide_region"] for plate in sent["plates"]) == sorted([west["id"], middle["id"]])
    assert sent["cratons"] == []


def test_choosing_generate_with_a_map_attached_asks_to_keep_it_or_start_clean(atlas_page):
    """The audit chose Generate with an import draft still attached: the label
    changed and everything else stayed the import's. Now the switch says the
    map is kept, and offers a clean generated world instead."""
    from playwright.sync_api import expect
    from test_tectonic_import_guide import coast

    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    _upload(page, "coast.png", coast()[1])
    generate = page.locator('.create-route-segment[data-create-segment="generate"]')
    dialog = page.locator("#text-input-modal")

    generate.click()
    expect(dialog).to_be_visible()
    expect(page.locator("#text-input-title")).to_have_text("Your map is still in Create")
    expect(page.locator("#text-input-description")).to_contain_text(
        "coast.png is kept as your Import/Draw draft")
    expect(page.locator("#text-input-description")).to_contain_text("Saved worlds")
    page.locator("#text-input-alternative").click()
    expect(dialog).to_be_hidden()
    # Kept: the map, its route and its steps.
    assert page.evaluate("Boolean(state.terrainImportUpload)")
    expect(page.locator('.create-route-segment[data-create-segment="own"]')).to_have_attribute(
        "aria-pressed", "true")
    assert page.evaluate("document.getElementById('tab-explorer').dataset.createPath") == "import"

    generate.click()
    expect(dialog).to_be_visible()
    page.locator("#text-input-submit").click()
    expect(dialog).to_be_hidden()
    page.wait_for_function("document.getElementById('tab-explorer').dataset.createPath === 'generate'")
    assert page.evaluate("state.terrainImportUpload") is None
    expect(generate).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#create-step-describe")).to_be_visible()
