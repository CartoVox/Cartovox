"""Nothing Create remembers from an earlier session rides into a world unseen.

An author found their own online handle in a world they had just generated,
as a nation they had not named in it: a realm typed into Create's roster in
an earlier session was kept in the browser and went into every world since.
Describe now shows what an earlier session left, Build asks once before it
goes in, and Start a new brief clears everything Create keeps.
"""
import json

import pytest
from playwright.sync_api import expect

from e2e.conftest import opened_world_id
from e2e.test_brief_describe_choices_flow import _describe


pytestmark = pytest.mark.e2e

OLD_ROSTER = {"realms": [{"name": "Orvanne", "capital": "Arc", "identity": "magical"}]}

#: Every key Create keeps for the next world (web/app-create-settings.js).
CREATE_KEYS = (
    "fantasymap.worldBrief", "fantasymap.worldBriefTouched", "cartovox.nationBrief",
    "cartovox.generationOptions", "fantasymap.planetProfile", "cartovox.settingsDraft.v1",
    "cartovox.tectonicIntent", "cartovox.tectonicIntentDraft",
    "fantasymap.candidateWorkspace", "cartovox.worldCanvasDraft",
)


def api(page, path):
    return page.evaluate("async (path) => (await fetch(path)).json()", path)


def _remember_old_roster(atlas_page):
    """Leave a roster in the browser as an earlier session would have."""
    atlas_page.page.evaluate("roster => localStorage.setItem('cartovox.nationBrief', roster)",
                             json.dumps(OLD_ROSTER))
    atlas_page.reload()


def _stored(page):
    return page.evaluate("keys => keys.filter(key => localStorage.getItem(key) !== null)",
                         list(CREATE_KEYS))


def test_an_earlier_roster_is_shown_asked_about_and_removed_from_the_build(atlas_page, tmp_path):
    page = atlas_page.page
    _remember_old_roster(atlas_page)
    _describe(atlas_page)

    notice = page.locator("#create-remembered")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("1 nation you named earlier will be in this world")
    expect(notice.locator(".create-remembered-name")).to_have_text(["Orvanne · capital Arc"])
    expect(notice.get_by_role("button", name="Remove Orvanne")).to_be_visible()
    expect(notice.get_by_role("button", name="Clear all")).to_be_visible()
    page.screenshot(path=str(tmp_path / f"remembered-describe-{atlas_page.viewport['name']}.png"))
    # The roster row says where it came from too.
    page.locator("#brief-tab-peoples").click()
    expect(page.locator("#nation-brief-realms .nation-earlier-tag")).to_have_text(
        "Named in an earlier session")

    page.locator("#create-step-build").click()
    expect(page.locator("#create-stage-build")).to_be_visible()
    build = page.locator("#create-build-nations")
    expect(build).to_contain_text("1 nation you named")
    expect(build).to_contain_text("Orvanne (capital Arc)")
    expect(build).to_contain_text("Include these nations from an earlier session?")
    build.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / f"remembered-build-{atlas_page.viewport['name']}.png"))

    page.locator(".create-make-option:has(#create-make-sketch)").click()
    with page.expect_response("**/api/generate") as started:
        page.locator("#btn-generate-full").click()
        dialog = page.locator("#text-input-modal")
        expect(dialog).to_contain_text("Include these nations from an earlier session?")
        expect(dialog).to_contain_text("Orvanne")
        dialog.get_by_role("button", name="Remove them", exact=True).click()
    payload = started.value.request.post_data_json
    assert not payload.get("nation_brief")
    started_id = started.value.json()["world_id"]
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=300_000)

    world_id = opened_world_id(page, started_id, timeout=120_000)
    roster = api(page, f"/api/worlds/{world_id}/nation-brief")["brief"] or {}
    assert not [realm for realm in roster.get("realms") or [] if realm.get("name") == "Orvanne"]
    found = api(page, f"/api/worlds/{world_id}/gazetteer?q=Orvanne")["entries"]
    assert not [row for row in found if row["name"] == "Orvanne"]
    # Gone from Create too, so the next world does not carry it either.
    assert page.evaluate("JSON.parse(localStorage.getItem('cartovox.nationBrief')).realms") == []


def test_start_a_new_brief_empties_every_create_input_and_undo_brings_it_back(atlas_page, tmp_path):
    page = _describe(atlas_page)
    page.locator("#brief-tab-story").click()
    thesis = "A cold sea between two quarrelling crowns."

    def preview_of(text):
        def matches(request):
            if request.method != "POST" or not request.url.endswith("/api/preview"):
                return False
            payload = request.post_data_json
            return (payload.get("brief") or {}).get("thesis") == text
        return matches

    with page.expect_request(preview_of(thesis)):
        page.locator("#brief-thesis").fill(thesis)
    page.locator("#brief-tab-peoples").click()
    page.locator("#btn-add-realm").click()
    page.locator('#nation-brief-realms [data-realm-field="name"]').fill("Corvane")
    page.wait_for_function("nationBriefDomain.payload()?.realms?.length === 1")

    page.locator('#brief-actions').click()
    page.locator("#btn-reset-create-defaults").click()
    dialog = page.locator("#text-input-modal")
    expect(dialog).to_contain_text("Start a new brief?")
    # Drawing the cleared sheet must leave storage empty too.
    with page.expect_request(preview_of("")):
        dialog.get_by_role("button", name="Start a new brief", exact=True).click()
    # The roster and text fields clear before the asynchronous draft reset finishes.
    undo = page.locator("#create-new-brief-undo")
    expect(undo).to_be_visible()
    expect(page.locator("#brief-thesis")).to_have_value("")
    expect(page.locator("#nation-brief-realms [data-realm-index]")).to_have_count(0)
    assert page.evaluate("nationBriefDomain.payload()") is None
    assert _stored(page) == []
    expect(page.locator("#create-remembered")).to_be_hidden()
    expect(undo).to_contain_text("A new brief is started.")
    page.screenshot(path=str(tmp_path / f"new-brief-undo-{atlas_page.viewport['name']}.png"))

    undo.get_by_role("button", name="Undo", exact=True).click()
    page.wait_for_function(
        "document.getElementById('brief-thesis').value.startsWith('A cold sea')")
    page.wait_for_function("nationBriefDomain.payload()?.realms?.[0]?.name === 'Corvane'")
    expect(undo).to_be_hidden()
    # Typed in this session, so Undo does not turn it into a remembered one.
    expect(page.locator("#create-remembered")).to_be_hidden()


def test_a_nation_typed_this_session_goes_into_the_build_without_a_question(atlas_page):
    page = _describe(atlas_page)
    page.locator("#brief-tab-peoples").click()
    page.locator("#btn-add-realm").click()
    page.locator('#nation-brief-realms [data-realm-field="name"]').fill("Corvane")
    page.locator('#nation-brief-realms [data-realm-field="capital"]').fill("Hythe")
    expect(page.locator("#create-remembered")).to_be_hidden()

    page.locator("#create-step-build").click()
    build = page.locator("#create-build-nations")
    expect(build).to_contain_text("Corvane (capital Hythe)")
    expect(build).not_to_contain_text("earlier session")

    job = {"kind": "generation", "world_id": "world_remembered_fixture", "status": "running",
           "cancellable": True, "progress": 2, "current_step": "Tectonics", "elapsed": 1,
           "eta": 60, "logs": [], "log_from": 0, "log_total": 0}
    page.route("**/api/generate", lambda route: route.fulfill(json={"world_id": job["world_id"]}))
    page.route("**/api/generate/status?*", lambda route: route.fulfill(json=job))
    with page.expect_request("**/api/generate") as sent:
        page.locator("#btn-generate-full").click()
    assert [realm["name"] for realm in sent.value.post_data_json["nation_brief"]["realms"]] == ["Corvane"]
    expect(page.locator("#generation-modal")).to_be_visible()
    assert "earlier session" not in (page.locator("#text-input-modal").inner_text() or "")
