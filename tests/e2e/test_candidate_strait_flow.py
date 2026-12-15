"""Box a real candidate passage and compare the registered native grids and the shoreline trace."""
import base64
import hashlib
import math
from pathlib import Path

import numpy as np

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v082_flow import open_create

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


def choose_strait_fixture(atlas_page):
    page = open_create(atlas_page)
    atlas_page.open_create_step("build")
    page.locator(".create-make-option:has(#create-make-sketch)").click()
    atlas_page.open_create_step("candidates")

    def one_seed(route):
        body = {**route.request.post_data_json, "progressive": False, "width": 240, "height": 120,
                "seed_plan": {"mode": "list", "seeds": [1808296636]}}
        answer = route.fetch(post_data=body, timeout=120_000)
        assert answer.ok
        route.fulfill(json={**answer.json(), "status": "completed"})

    page.route("**/api/search", one_seed)
    page.locator("#btn-roll-batch").click()
    page.locator("#seed-grid .candidate-pick").first.click()
    page.unroute("**/api/search")
    page.locator("#btn-create-to-choose").click()
    page.wait_for_function("""() => {
        const row = candidateResultsDomain.findCandidate(state.candidateSelected);
        const detail = candidateViewDomain.detailFor(row);
        const image = document.getElementById('create-choose-sharp');
        return detail?.preview?.tier === 'sketch' && detail?.inputs_hash === row?.inputs_hash
          && image.complete && image.getAttribute('src') === detail.thumbnail;
    }""", timeout=120_000)
    return page


@pytest.mark.viewports("desktop", reason="the passage and its two registered masks fit a desktop card")
def test_strait_selection_uses_real_sketch_and_shortlist_masks(atlas_page, tmp_path):
    page = atlas_page.page
    world_dir = atlas_page.server.world_dir
    names = ("world_data.npz", "world_config.json", "world_lore.json")
    hashes = {name: hashlib.sha256((world_dir / name).read_bytes()).hexdigest() for name in names}
    choose_strait_fixture(atlas_page)
    trigger = page.get_by_role("button", name="Inspect a strait", exact=True)
    trigger.click()
    sheet = page.locator("#candidate-strait-map")
    expect(sheet).to_be_focused()
    expect(page.locator("#candidate-strait-help")).to_be_in_viewport()
    expect(page.locator("#candidate-strait-uncertainty")).to_be_in_viewport()
    rect = sheet.bounding_box()
    page.mouse.move(rect["x"] + rect["width"] * .47, rect["y"] + rect["height"] * .37)
    page.mouse.down()
    page.mouse.move(rect["x"] + rect["width"] * .55, rect["y"] + rect["height"] * .50, steps=7)
    page.mouse.up()
    extent = page.locator("#candidate-strait-extent").inner_text()
    sheet.press("Shift+ArrowRight")
    assert page.locator("#candidate-strait-extent").inner_text() != extent

    with page.expect_response(lambda r: r.url.endswith("/api/preview/strait"), timeout=120_000) as pending:
        page.locator("#candidate-strait-compare").click()
    response = pending.value
    assert response.ok
    payload = response.json()
    assert payload["shortlist"]["resolution"] == [240, 120]
    assert payload["build"]["resolution"] == [360, 180]
    assert payload["box"][2] == pytest.approx(.08 + 2 / 360, abs=.004)
    assert payload["shortlist"]["picture"].startswith("data:image/png;")
    assert payload["build"]["picture"] != payload["shortlist"]["picture"]
    # Inspect the same box on the actual ground. The editor stays private
    # until Build accepts edits, so load its transport only in this test.
    page.evaluate("() => { " + (Path(__file__).parents[2] / "web/candidate-shape.js").read_text() + " }")
    recipe = {k: v for k, v in response.request.post_data_json.items() if k not in ("box", "shortlist")}
    x, y, width, height = payload["box"]
    left, top = math.floor(x * 360), math.floor(y * 180)
    box = [left, top, math.ceil((x + width) * 360) - left, math.ceil((y + height) * 180) - top]
    native = page.evaluate("""async ({recipe, box}) => {
        const client = AtlasCandidateShape.create(window.fetch.bind(window));
        try {
            const opened = await client.open(recipe);
            const read = await client.read({tile: box});
            return {frame: opened.frame, total: opened.total, ...read.tile};
        } finally { await client.close(); }
    }""", {"recipe": recipe, "box": box})
    assert [native["frame"]["width"], native["frame"]["height"]] == payload["build"]["resolution"]
    assert native["picture"].startswith("data:image/png;")
    mask = np.frombuffer(base64.b64decode(native["labels_u32le"]), dtype="<u4").reshape(box[3], box[2])
    assert mask.max() <= native["total"] and mask.any() and not mask.all()
    expect(page.locator("#candidate-strait-results")).to_be_visible()
    expect(page.locator("#candidate-strait-uncertainty")).to_be_in_viewport()
    expect(page.locator("#candidate-strait-uncertainty")).to_contain_text("Erosion and coastal processes")
    expect(page.locator("#candidate-strait-trace")).to_be_checked()
    assert payload["trace"]["picture"] != payload["build"]["picture"]
    view = page.locator("#candidate-strait-build-plate img")
    expect(view).to_have_attribute("src", payload["trace"]["picture"])
    expect(page.locator("#candidate-strait-build-land")).to_contain_text("Land crossing")
    expect(page.locator("#candidate-strait-trace-note")).to_be_visible()
    page.locator("#candidate-strait-results").screenshot(path=str(tmp_path / "traced.png"))
    page.locator("#candidate-strait-trace").uncheck()
    expect(view).to_have_attribute("src", payload["build"]["picture"])
    expect(page.locator("#candidate-strait-trace-note")).to_be_hidden()
    view.evaluate("(image) => image.decode()")
    compare_feature(atlas_page, "create-native-strait", locator=page.locator("#candidate-strait-results"))
    page.locator("#candidate-strait-results").screenshot(path=str(tmp_path / "native.png"))
    page.keyboard.press("Escape")
    expect(page.locator("#candidate-strait-dialog")).to_be_hidden()
    expect(trigger).to_be_focused()
    assert hashes == {name: hashlib.sha256((world_dir / name).read_bytes()).hexdigest() for name in names}
