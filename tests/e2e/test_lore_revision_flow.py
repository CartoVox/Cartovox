"""Two windows on one world: a stale Lore editor no longer saves over newer canon.

Every lore editor holds a copy of the one overrides document and saves it
whole. Before saves named the revision they were made from, a window opened
earlier wrote its copy over edits made in another (a currency, a government,
a rename). Now the stale save is answered 409: an edit to another entry is
put on top of what the other window saved, and an edit to the same entry is
not saved and the author is told, with a way to load the latest.
"""
import json

import pytest
from playwright.sync_api import expect

from conftest import documented_console_error
from test_write_flow import _open_lore_section

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def _second_window(atlas_page):
    """The same world in another tab of the same browser."""
    page = atlas_page.context.new_page()
    failures = type(atlas_page.failures)()
    page.on("console", lambda message: message.type == "error"
            and not documented_console_error(message)
            and failures.console_errors.append(message.text))
    page.on("pageerror", lambda error: failures.page_errors.append(str(error)))
    other = type(atlas_page)(page=page, context=atlas_page.context, viewport=atlas_page.viewport,
                             server=atlas_page.server, failures=failures)
    page.goto(atlas_page.server.url, wait_until="domcontentloaded")
    page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
    return other


def _realm_details(session):
    session.open_fixture_world()
    session.open_workspace("write", "dossier")
    _open_lore_section(session.page, "Realm details")
    return session.page.locator("#le-realm-select").input_value()


def _save_realm(page, *, motto="", ruler=""):
    page.locator("#le-realm-motto").fill(motto)
    page.locator("#le-realm-ruler").fill(ruler)
    with page.expect_response(lambda response: response.url.endswith("/lore_overrides")
                              and response.request.method == "PATCH"
                              and response.status == 200):
        page.locator("#le-apply-realm").click()


def _saved_realm(atlas_page, realm):
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    return json.loads((world / "lore_overrides.json").read_text())["realms"].get(realm, {})


def _without_refusals(failures):
    # A refused stale save is the scenario: the browser logs its 409.
    failures.console_errors[:] = [message for message in failures.console_errors
                                  if "409" not in message]


def test_a_stale_window_keeps_newer_canon_and_says_when_it_cannot(atlas_page, tmp_path):
    first = atlas_page.page
    realm = _realm_details(atlas_page)
    other = _second_window(atlas_page)
    second = other.page
    try:
        assert _realm_details(other) == realm

        # The first window keeps a motto; the second, still holding the copy
        # it opened with, keeps a ruler. Both survive.
        _save_realm(first, motto="We hold the ford.")
        _save_realm(second, ruler="Queen Ysolde")
        second.locator("#lore-editor-status").filter(
            has_text="with the changes made elsewhere kept").wait_for(state="attached")
        saved = _saved_realm(atlas_page, realm)
        assert saved["motto"] == "We hold the ford."
        assert saved["ruler"]["name"] == "Queen Ysolde"

        # The first window changes its motto again from its older copy: the
        # ruler it never saw stays.
        _save_realm(first, motto="We keep the ford.")
        saved = _saved_realm(atlas_page, realm)
        assert saved["motto"] == "We keep the ford." and saved["ruler"]["name"] == "Queen Ysolde"

        # The second window changes the same motto from its older copy: not
        # saved, the newer motto stays, and the author is told why.
        second.locator("#le-realm-motto").fill("The ford is ours.")
        second.locator("#le-realm-ruler").fill("")
        with second.expect_response(lambda response: response.url.endswith("/lore_overrides")
                                    and response.request.method == "PATCH"
                                    and response.status == 409):
            second.locator("#le-apply-realm").click()
        notice = second.locator("#le-conflict")
        expect(notice).to_be_visible()
        expect(notice).to_contain_text(
            "Not saved: another window or editor has changed the same realms since this one")
        expect(second.locator("#lore-editor-status")).to_have_text("not saved: changed elsewhere")
        # Said in full, in the editor's pinned head, whichever section is open.
        assert notice.evaluate("el => el.closest('.lore-desk-head') !== null")
        assert notice.evaluate("el => [el, ...el.children].every("
                               "node => node.scrollWidth <= node.clientWidth + 1)")
        second.locator(".lore-desk-head").screenshot(
            path=str(tmp_path / f"lore-conflict-{atlas_page.viewport['name']}.png"))
        assert _saved_realm(atlas_page, realm)["motto"] == "We keep the ford."
        assert second.evaluate("realm => state.loreOverrides.realms[realm].motto", realm) \
            == "The ford is ours."

        # Reloading takes the latest, and the notice goes.
        notice.get_by_role("button", name="Reload the latest lore", exact=True).click()
        expect(second.locator("#lore-editor-status")).to_have_text("reloaded the latest lore")
        expect(notice).to_be_hidden()
        assert second.evaluate("realm => state.loreOverrides.realms[realm].motto", realm) \
            == "We keep the ford."

        _without_refusals(other.failures)
        assert other.failures.messages() == []
    finally:
        second.close()
        _without_refusals(atlas_page.failures)
