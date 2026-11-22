"""Candidates for an imported or drawn map (Delta V12).

Owner: "currently importing a map, the app doesnt give option to choose which
render of the world they would like the app to build ... can we have
something similar to candidate search for import and draw section too where
app gives them 6-12 choices and user can select which choice of the world
they want to build?"

Import/Draw has a Candidates step between the map's details and Build. It
reads what the map leaves to choose, draws cards of a seed stream with
everything the author supplied the same on each, and the card chosen is the
world built: its seed, the inputs it was drawn from, its promise. A map whose
heights are the author's own says there is nothing to choose and offers
Build. At desktop the chosen card is built for real at Sketch and the saved
world is read back; the other sizes check what Build is asked for.
"""
from __future__ import annotations

import io
import json

import numpy as np
import pytest
from PIL import Image, ImageDraw

from e2e.test_v082_flow import open_create
from test_author_regions_flow import api

pytestmark = pytest.mark.e2e

CARDS = 6


def _png(image) -> bytes:
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _coastline() -> bytes:
    """A small blue sea with two white landmasses."""
    image = Image.new("RGB", (480, 240), (40, 90, 170))
    pen = ImageDraw.Draw(image)
    pen.ellipse((80, 50, 270, 180), fill="white")
    pen.ellipse((290, 80, 400, 160), fill="white")
    return _png(image)


def _settled(page) -> None:
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")


def _import(page, name, data) -> None:
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000):
        page.locator("#terrain-heightfield-file").set_input_files(
            {"name": name, "mimeType": "image/png", "buffer": data})
    _settled(page)
    page.locator("[data-confirm-import]").wait_for()


def _open_candidates(atlas_page):
    """The Candidates step, with its plan read."""
    page = atlas_page.page
    with page.expect_response("**/api/import-workshop/candidates", timeout=90_000):
        atlas_page.open_create_step("choices")
    page.locator("#import-choices-plan").wait_for(state="visible", timeout=90_000)
    return page


def _find(page, count=CARDS):
    choose = page.locator("#import-choices-count")
    if choose.is_visible():
        choose.select_option(str(count))
    else:
        count = 12
    page.locator("#btn-import-choices-find").click()
    page.wait_for_function(
        """count => document.querySelectorAll('#import-choices-grid .candidate-card').length === count
          && document.getElementById('import-choices-grid').getAttribute('aria-busy') === 'false'""",
        arg=count, timeout=180_000)
    return count


def _no_clipping(page) -> None:
    clipped = page.evaluate("""() => [...document.querySelectorAll(
        '#create-stage-choices button, #create-stage-choices .candidate-numbers, '
        + '#create-stage-choices .candidate-signature, #create-stage-choices h2, #create-stage-choices h3')]
      .filter(el => el.checkVisibility() && el.scrollWidth > el.clientWidth + 1)
      .map(el => el.textContent.trim())""")
    assert clipped == [], clipped


def _choose_third_and_build(atlas_page, tmp_path, label):
    """Card 3 chosen, compared, built; the built world is card 3's."""
    page = atlas_page.page
    cards = page.locator("#import-choices-grid .candidate-card")
    third = cards.nth(2)
    seed = int(third.get_attribute("data-seed"))
    seeds = [int(card.get_attribute("data-seed")) for card in cards.all()]
    assert len(set(seeds)) == len(seeds), "every card is its own seed"
    assert page.locator("#btn-import-choices-build").is_disabled()
    third.locator(".candidate-pick").click()
    assert third.locator(".candidate-pick").get_attribute("aria-checked") == "true"
    assert page.locator("#header-seed-input").input_value() == str(seed)
    assert "World C" in page.locator("#import-choices-detail-name").inner_text()
    promises = page.locator("#import-choices-detail-checks li")
    assert promises.count() == 2
    # Compare two cards side by side, then back to the grid.
    cards.nth(0).locator(".compare-choice").click()
    third.locator(".compare-choice").click()
    page.locator("#btn-import-choices-compare").click()
    table = page.locator("#import-choices-compare .compare-table")
    table.wait_for(state="visible")
    assert table.locator("thead th").count() == 2
    page.locator("#btn-import-choices-compare-clear").click()
    page.locator("#import-choices-grid").wait_for(state="visible")
    _no_clipping(page)
    page.screenshot(path=str(tmp_path / f"{label}-candidates-{atlas_page.viewport['name']}.png"))

    page.locator("#btn-import-choices-build").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    assert "World C" in page.locator("#create-build-lead").inner_text()
    page.locator(".create-make-option:has(#create-make-sketch)").click()
    real = atlas_page.viewport["name"] == "desktop"
    if not real:
        page.route("**/api/generate", lambda route: route.fulfill(json={"world_id": f"{label}-browser"}))
        page.route("**/api/generate/status?*", lambda route: route.fulfill(json={
            "kind": "generation", "world_id": f"{label}-browser", "status": "queued",
            "progress": 0, "logs": [], "log_from": 0, "log_total": 0}))
    world_name = f"Card three {label}"
    if label == "draw":
        page.get_by_label("Name this world").fill(world_name)
    with page.expect_request("**/api/generate") as started:
        page.locator("#btn-generate-full").click()
        if label != "draw":
            page.locator("#text-input-value").fill(world_name)
            page.get_by_role("button", name="Build world", exact=True).click()
    body = started.value.post_data_json
    assert body["name"] == world_name
    assert body["seed"] == seed
    candidate = body["candidate"]
    assert candidate["seed"] == seed and candidate["variation_kind"] == "import"
    assert candidate["inputs_hash"] == page.evaluate(
        "seed => state.importCandidates.results.find(card => card.seed === seed).inputs_hash", seed)
    if not real:
        return
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=400_000)
    world_id = page.evaluate("document.getElementById('generation-modal').dataset.jobWorldId")
    config = api(page, f"/api/worlds/{world_id}/file/world_config.json")
    assert config["seed"] == seed, "the built world is card 3's seed"
    promise = api(page, f"/api/worlds/{world_id}/file/candidate_promise.json")
    assert promise["kind"] == "import" and promise["seed"] == seed
    assert promise["inputs_match"] is True
    assert promise["inputs_hash"] == candidate["inputs_hash"]
    world = api(page, f"/api/worlds/{world_id}")
    report = (world.get("world") or world).get("candidate_promise")
    assert report["promised"] == 2 and report["held"] == 2, json.dumps(report)[:800]


def test_an_imported_coastline_offers_cards_and_builds_the_one_chosen(atlas_page, tmp_path):
    page = open_create(atlas_page)
    _import(page, "two-lands.png", _coastline())
    page.locator("[data-confirm-import]").click()
    # The map's last page leads on to the Candidates; Build stays one step past.
    atlas_page.open_create_step("details")
    assert page.locator("[data-import-next]").inner_text() == "Next: Candidates →"
    page = _open_candidates(atlas_page)
    fixed = page.locator("#import-choices-fixed").inner_text()
    assert "Your coastline" in fixed
    assert "Where the mountains rise" in page.locator("#import-choices-varies").inner_text()
    # The step never traps: it has a close and a skip.
    assert page.get_by_role("button", name="Close Candidates").is_visible()
    assert page.locator("#btn-import-choices-skip").is_visible()
    count = _find(page)
    assert page.locator("#import-choices-grid .candidate-card").count() == count
    _choose_third_and_build(atlas_page, tmp_path, "import")


def test_a_drawn_world_offers_cards_and_builds_the_one_chosen(atlas_page, tmp_path):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-rail-reference").click()
    image = Image.new("RGB", (1024, 512), (70, 130, 180))
    ImageDraw.Draw(image).ellipse((250, 100, 560, 420), fill=(190, 175, 90))
    page.locator("#world-canvas-trace-file").set_input_files(
        {"name": "coast.png", "mimeType": "image/png", "buffer": _png(image)})
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    page.locator("#coast-detect-apply").click()
    page.locator("#world-canvas-apply").click()
    page.locator("[data-confirm-import]").wait_for()
    _settled(page)
    page.locator("[data-confirm-import]").click()
    page = _open_candidates(atlas_page)
    assert "The land you drew" in page.locator("#import-choices-fixed").inner_text()
    count = _find(page)
    assert page.locator("#import-choices-grid .candidate-card").count() == count
    _choose_third_and_build(atlas_page, tmp_path, "draw")


def test_a_heightmap_and_plate_map_leave_little_to_vary_and_skip_to_build(atlas_page, tmp_path):
    from test_plate_map_motions import three_sectors
    from test_tectonic_import_guide import coast

    page = open_create(atlas_page)
    land, main = coast()
    _import(page, "coast.png", main)
    # The whole planet: a regional map's generated surroundings would still
    # change from card to card.
    atlas_page.open_create_step("placement")
    planet = page.locator('[data-import-extent][value="planet"]')
    if not planet.is_checked():
        with page.expect_response("**/api/import-workshop/inspect"):
            planet.check()
        _settled(page)
    page.locator("#create-step-guides").click()
    row = page.locator('[data-import-guide-row="tectonic"]')
    with page.expect_file_chooser() as chooser:
        row.locator('[data-import-guide-choose="tectonic"]').click()
    with page.expect_response("**/api/import-workshop/inspect"):
        chooser.value.set_files({"name": "sectors.png", "mimeType": "image/png",
                                 "buffer": three_sectors()["tectonic"]["data"]})
    _settled(page)
    with page.expect_response("**/api/import-workshop/inspect"):
        row.locator("[data-import-tectonic-format]").select_option("plate-colors")
    _settled(page)
    heights = io.BytesIO()
    np.save(heights, np.where(land, 300.0 + 40.0 * np.arange(land.shape[1])[None, :], -800.0)
            .astype(np.float32))
    with page.expect_file_chooser() as chooser:
        page.locator('[data-import-guide-choose="height"]').click()
    with page.expect_response("**/api/import-workshop/inspect"):
        chooser.value.set_files({"name": "heights.npy", "mimeType": "application/octet-stream",
                                 "buffer": heights.getvalue()})
    _settled(page)
    atlas_page.open_create_step("review")
    page.locator("[data-confirm-import]").click()
    page = _open_candidates(atlas_page)
    message = page.locator('[data-import-choices="fixed"]')
    message.wait_for(state="visible")
    assert "Your map already decides this ground" in message.inner_text()
    fixed = page.locator("#import-choices-fixed").inner_text()
    for kept in ("Your coastline", "Your heightmap", "Your plate map"):
        assert kept in fixed
    assert page.locator("#btn-import-choices-find").is_hidden()
    assert page.locator("#import-choices-grid .candidate-card").count() == 0
    _no_clipping(page)
    page.screenshot(path=str(tmp_path / f"little-to-vary-{atlas_page.viewport['name']}.png"))
    # Skip: straight on to Build.
    message.get_by_role("button", name="Continue to Build →").click()
    page.locator("#create-stage-build").wait_for(state="visible")
