"""Same-parent choices survive actual preview, save/reload and Sketch builds.

Only initial search delivery is intercepted: one actual 60x30 backend search
result and two actual controlled_variations results replace the expensive
default 12/24-card search. Preview, generation, jobs and saved-world reads use
the real local server. No pictures, metrics or build outputs are fabricated.
The known-seed route is activated with the app's production restore-seed
event, retaining a stale selected choice as a restored-workspace regression.
"""
import json

import pytest
from playwright.sync_api import expect

from conftest import opened_world_id
from e2e.candidate_helpers import _brief

pytestmark = pytest.mark.e2e


def _prepared_search(route, results, kind):
    from world.search import controlled_variations, search_candidates, wire_result
    body = route.request.post_data_json
    kwargs = {"width": 60, "height": 30,
              "expert_overrides": body.get("overrides"),
              "planet_profile": body.get("planet_profile"),
              "tectonic_intent": body.get("tectonic_intent"),
              "taste_profile": body.get("taste_profile")}
    if kind == "parent":
        result = search_candidates(body.get("brief"), count=1, budget=1,
                                   search_seed=60613, **kwargs)
    else:
        result = controlled_variations(body["parent_seed"], body.get("brief"), count=2, **kwargs)
    result = wire_result(result)
    result.update(status="completed", completed=result["budget"])
    results[kind] = {"submitted": body, "answer": result}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(result))


def _sharp_candidate(page):
    page.wait_for_function("""() => {
      const host = document.querySelector('#create-choose');
      const image = document.querySelector('#create-choose-sharp');
      return host?.dataset.preview === 'sharp' && host.dataset.checks === 'detail'
        && image?.complete && image.naturalWidth >= 720;
    }""", timeout=120_000)


def _assert_overrides(body, chosen, base):
    assert body["seed"] == chosen["parent_seed"] == chosen["seed"]
    assert body["overrides"] == {**base, **chosen["variation_overrides"]}


def _build_sketch(atlas_page):
    page = atlas_page.page
    page.locator(".create-make-option:has(#create-make-sketch)").click()
    with page.expect_response(lambda response: response.url.endswith("/api/generate"),
                              timeout=30_000) as submitted:
        page.get_by_role("button", name="Create Sketch world", exact=True).click()
    response = submitted.value
    assert response.ok
    body, world_id = response.request.post_data_json, response.json()["world_id"]
    assert body["tier"] == "sketch" and body["atlas"] is False
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=180_000)
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=30_000)
    world_id = opened_world_id(page, world_id, timeout=30_000)
    if page.locator("#generation-modal:not(.hidden)").is_visible():
        page.locator("#btn-close-modal").click()
    return body, atlas_page.server.data_root / "worlds" / world_id


