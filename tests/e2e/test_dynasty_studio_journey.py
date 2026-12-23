"""Browser journey for B10 Dynasty & succession studio canvas, heir calculation, and poster export."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_dynasty_studio_add_members_calculate_heir_and_export_svg(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")

    trigger = page.locator("#btn-open-dynasty")
    group = trigger.locator("xpath=ancestor::details[1]")
    if group.count() and group.get_attribute("open") is None:
        group.locator(":scope > summary").click()
    trigger.click()

    dialog = page.locator("#dynasty-dialog")
    expect(dialog).to_be_visible()
    expect(page.locator("#dynasty-member-select option").first).to_have_text("Select member")

    # Add ruler Aldric III and two children: Elara (elder daughter) and Corvin (younger son).
    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Aldric")
    page.locator("#dynasty-member-house").fill("Vane")
    page.locator("#dynasty-member-sex").select_option("M")
    page.locator("#dynasty-member-born").fill("400")
    page.locator("#dynasty-member-regnal").fill("III")
    page.locator("#dynasty-member-reign-start").fill("420")
    page.locator("#dynasty-apply-member").click()

    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Elara")
    page.locator("#dynasty-member-house").fill("Vane")
    page.locator("#dynasty-member-sex").select_option("F")
    page.locator("#dynasty-member-born").fill("422")
    page.locator("#dynasty-apply-member").click()

    # Select Aldric as ruler and save under absolute cognatic primogeniture.
    page.locator("#dynasty-throne-name").fill("Crown of Valoria")
    page.locator("#dynasty-throne-law").select_option("absolute")
    aldric_val = page.locator("#dynasty-throne-ruler option", has_text="Aldric").first.get_attribute("value")
    page.locator("#dynasty-throne-ruler").select_option(aldric_val)
    page.locator("#dynasty-save").click()

    expect(page.locator("#dynasty-heir-result")).to_contain_text("Elara", timeout=15_000)
    expect(page.locator("#dynasty-canvas")).to_contain_text("Aldric III")
    expect(page.locator("#dynasty-canvas")).to_contain_text("Elara")

    # Export SVG poster downloads cleanly.
    with page.expect_download(timeout=30_000) as dl_info:
        page.locator("#dynasty-export-svg").click()
    assert dl_info.value.suggested_filename.endswith(".svg")


def test_a_save_keeps_a_second_parent_and_a_member_can_leave_the_tree(atlas_page):
    """The form shows one parent; saving must not drop the other. A member added
    by mistake can be taken off again."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    read = """async members => {
      const url = `/api/worlds/${encodeURIComponent(state.activeWorldId)}/dynasty`;
      const now = await (await fetch(url)).json();
      if (!members) return now;
      const done = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({revision: now.revision, members})});
      return done.json();
    }"""
    page.evaluate(read, {
        "dyn-father": {"name": "Aldric", "born": "400"}, "dyn-mother": {"name": "Seraphina", "born": "402"},
        "dyn-child": {"name": "Elara", "born": "422", "parents": ["dyn-father", "dyn-mother"]},
        "dyn-stray": {"name": "Stray", "born": "430"}})
    trigger = page.locator("#btn-open-dynasty")
    group = trigger.locator("xpath=ancestor::details[1]")
    if group.count() and group.get_attribute("open") is None:
        group.locator(":scope > summary").click()
    trigger.click()
    member = page.locator("#dynasty-member-select")
    expect(member.locator("option")).to_have_count(5)
    member.select_option("dyn-stray")
    page.locator("#dynasty-remove-member").click()
    expect(page.locator("#dynasty-canvas")).not_to_contain_text("Stray")
    member.select_option("dyn-child")
    page.locator("#dynasty-member-died").fill("490")
    page.locator("#dynasty-save").click()
    expect(page.locator("#dynasty-status")).to_contain_text("saved", timeout=15_000)
    rows = {row["id"]: row for row in page.evaluate(read, None)["members"]}
    assert set(rows) == {"dyn-father", "dyn-mother", "dyn-child"}
    assert set(rows["dyn-child"]["parents"]) == {"dyn-father", "dyn-mother"}
    assert rows["dyn-child"]["died"] == "490"
    inspector = page.locator(".dynasty-inspector")
    assert inspector.evaluate("node => node.scrollWidth <= node.clientWidth")


def _open(page):
    trigger = page.locator("#btn-open-dynasty")
    group = trigger.locator("xpath=ancestor::details[1]")
    if group.count() and group.get_attribute("open") is None:
        group.locator(":scope > summary").click()
    trigger.click()
    expect(page.locator("#dynasty-save")).to_be_enabled()


def test_typed_details_stay_when_another_member_is_added_or_the_law_changes(atlas_page):
    """Only "Update member" used to keep what was typed: adding the next member,
    choosing another or changing the law put the old words back."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open(page)
    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Ysolde")
    page.locator("#dynasty-member-born").fill("610")
    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Berengar")
    page.locator("#dynasty-member-select").select_option(label="Ysolde")
    expect(page.locator("#dynasty-member-born")).to_have_value("610")
    expect(page.locator("#dynasty-canvas")).to_contain_text("Berengar")
    page.locator("#dynasty-throne-name").fill("The Amber Seat")
    page.locator("#dynasty-throne-law").select_option("absolute")
    expect(page.locator("#dynasty-throne-name")).to_have_value("The Amber Seat")


def test_closing_the_studio_asks_before_it_drops_unsaved_work(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open(page)
    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Ysolde")
    page.keyboard.press("Escape")
    question = page.locator("#text-input-modal")
    expect(question).to_be_visible()
    page.keyboard.press("Escape")
    expect(question).to_be_hidden()
    expect(page.locator("#dynasty-dialog")).to_be_visible()
    expect(page.locator("#dynasty-member-name")).to_have_value("Ysolde")
    page.locator("#dynasty-close").click()
    question.locator("button[type=submit]").click()
    expect(page.locator("#dynasty-dialog")).to_be_hidden()
    _open(page)
    expect(page.locator("#dynasty-canvas")).not_to_contain_text("Ysolde")
    page.locator("#dynasty-close").click()
    expect(page.locator("#dynasty-dialog")).to_be_hidden()


def test_a_family_that_cannot_be_read_leaves_nothing_to_save(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open(page)
    page.locator("#dynasty-close").click()
    page.route("**/dynasty", lambda route: route.fulfill(status=500, json={"error": "The disk is away."}))
    page.locator("#btn-open-dynasty").click()
    expect(page.locator("#dynasty-status")).to_have_text("The disk is away.")
    expect(page.locator("#dynasty-save")).to_be_disabled()
    atlas_page.failures.console_errors.clear()


@pytest.mark.viewports("laptop", reason="what a save keeps does not depend on the window")
def test_details_typed_while_a_save_is_out_are_kept(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open(page)
    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Ysolde")
    held = []
    page.route("**/dynasty", lambda route: held.append(route) if route.request.method == "PATCH" and not held
               else route.continue_())
    page.locator("#dynasty-save").click()
    page.wait_for_timeout(300)
    page.locator("#dynasty-member-house").fill("Tarn")
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        held[0].continue_()
    expect(page.locator("#dynasty-status")).to_contain_text("saved")
    expect(page.locator("#dynasty-member-house")).to_have_value("Tarn")
    with page.expect_response(lambda r: r.request.method == "PATCH") as again:
        page.locator("#dynasty-save").click()
    assert again.value.ok
    assert [row["house"] for row in again.value.json()["members"] if row["name"] == "Ysolde"] == ["Tarn"]
