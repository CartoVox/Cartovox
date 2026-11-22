"""A label redraw that finishes while the author is typing.

A saved name can redraw the atlas lettering in the background. When the
redraw lands the page reads the world again and redraws the Lore editor and
the Compendium (lore-editor.js refreshWorldData). That read used to put the
saved world name and raw JSON back over the author's unsaved drafts, reset
the place chosen for a rename to the first in the list (so the typed name
went to another place), and take the author out of a Compendium box they
were typing in. The drafts, the choice, the focus and the caret now stay.

The job-status polls are held while the author types, so the page learns
that the redraw has finished exactly when the journey says so.
"""
import json
import re

from compendium_helpers import open_compendium_section
from test_write_flow import _open_lore_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


class HeldStatus:
    """Hold the page's job-status polls until released."""

    def __init__(self, page):
        self.page = page
        self.held = []
        self.holding = True
        page.route("**/api/generate/status**", self._hold)

    def _hold(self, route):
        if self.holding:
            self.held.append(route)
        else:
            route.continue_()

    def release(self):
        self.holding = False
        for route in self.held:
            route.continue_()
        self.page.unroute("**/api/generate/status**", self._hold)


def _rename(page, index, name):
    """Save a rename from the Lore editor; it starts a label redraw."""
    _open_lore_section(page, "Rename a place or people")
    page.locator("#le-rename-kind").select_option("city")
    page.locator("#le-rename-target").select_option(index=index)
    page.locator("#le-rename-new").fill(name)
    held = HeldStatus(page)
    with page.expect_response(lambda response: response.request.method == "PATCH"
                              and response.url.endswith("/lore_overrides")) as saved:
        page.locator("#le-apply-rename").click()
    assert saved.value.ok, saved.value.text()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")
    if not saved.value.json().get("atlas_label_job"):
        # The small fixture can omit the renamed label. Exercise the same
        # background refresh explicitly so this still tests the draft at finish.
        page.evaluate("atlasPlateBrowserDomain.refreshLabels({background: true})")
    page.wait_for_function("() => state.isGenerating && state.activeJobId")
    return held


def _land(atlas_page, held):
    """Let the redraw's finish reach the page and wait for its reload."""
    held.release()
    atlas_page.finish_label_refresh()


def _caret(page):
    return page.evaluate("""() => {
      const box = document.activeElement;
      return [box?.id || box?.getAttribute('aria-label') || box?.tagName,
              box?.selectionStart, box?.selectionEnd];
    }""")


def test_a_finished_label_redraw_keeps_drafts_focus_and_caret(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    world = atlas_page.server.world_dir

    held = _rename(page, 0, "Saltmere")
    # A rename chosen for another place, not yet applied.
    target = page.locator("#le-rename-target")
    target.select_option(index=1)
    chosen = target.input_value()
    page.locator("#le-rename-new").fill("Second Haven")
    # The raw JSON with an unsaved note in it.
    _open_lore_section(page, "Raw JSON overrides")
    raw = page.locator("#le-json")
    draft = raw.input_value().replace('"notes": {}', '"notes": {"probe": "kept"}', 1)
    assert draft != raw.input_value()
    raw.fill(draft)
    # The world name, being typed when the redraw lands.
    _open_lore_section(page, "World name")
    name = page.locator("#le-world-name")
    name.fill("Half-typed World")
    name.evaluate("node => node.setSelectionRange(4, 4)")
    _land(atlas_page, held)

    assert page.evaluate("() => state.activeWorldData.summary.names.cities.C1") == "Saltmere"
    expect(name).to_have_value("Half-typed World")
    assert _caret(page) == ["le-world-name", 4, 4]
    expect(raw).to_have_value(draft)
    expect(target).to_have_value(chosen)
    expect(page.locator("#le-rename-new")).to_have_value("Second Haven")

    # Applying the JSON draft hands the box back to the saved document.
    _open_lore_section(page, "Raw JSON overrides")
    page.locator("#le-apply-json").click()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")
    saved = json.loads((world / "lore_overrides.json").read_text())
    assert saved["notes"]["probe"] == "kept"
    assert json.loads(raw.input_value())["notes"]["probe"] == "kept"

    # The rename goes to the place that was chosen, not the first in the list.
    _open_lore_section(page, "Rename a place or people")
    expect(target).to_have_value(chosen)
    page.locator("#le-apply-rename").click()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")
    renames = json.loads((world / "lore_overrides.json").read_text())["renames"]["cities"]
    assert renames == {"C1": "Saltmere", chosen: "Second Haven"}
    atlas_page.finish_label_refresh()

    held = _rename(page, 0, "Saltmere Ford")
    # A new lore entry, being written when that redraw lands.
    open_compendium_section(page, "lore")
    page.get_by_role("button", name="Write a new entry", exact=True).click()
    composer = page.locator("#lore-catalog-new")
    composer.get_by_label("Title of the new entry").fill("Harbour rumours")
    text = composer.get_by_label("Text of the new entry")
    text.fill("The tide brings word.")
    text.evaluate("node => node.setSelectionRange(9, 9)")
    _land(atlas_page, held)
    expect(text).to_have_value("The tide brings word.")
    assert _caret(page) == ["Text of the new entry", 9, 9]

    # A meaning, being typed in Rename everything when a third redraw lands.
    held = _rename(page, 0, "Saltmere Quay")
    open_compendium_section(page, "renames")
    meaning = page.locator('[data-rename-meaning="cities:s1"]')
    meaning.fill("the eastern lake")
    meaning.evaluate("node => node.setSelectionRange(3, 3)")
    _land(atlas_page, held)
    expect(meaning).to_have_value("the eastern lake")
    assert _caret(page) == ["What Eastmere means", 3, 3]


def _json_draft(page, note):
    """Start a raw JSON draft that adds one note, without saving it."""
    _open_lore_section(page, "Raw JSON overrides")
    raw = page.locator("#le-json")
    doc = json.loads(raw.input_value())
    doc["notes"] = {**doc.get("notes", {}), note: "kept"}
    raw.fill(json.dumps(doc, indent=2))
    return raw


def _save_rename(atlas_page, name):
    page = atlas_page.page
    _open_lore_section(page, "Rename a place or people")
    page.locator("#le-rename-kind").select_option("city")
    page.locator("#le-rename-target").select_option("C1")
    page.locator("#le-rename-new").fill(name)
    with page.expect_response(lambda response: response.request.method == "PATCH"
                              and response.url.endswith("/lore_overrides")) as saved:
        page.locator("#le-apply-rename").click()
    assert saved.value.ok, saved.value.text()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")
    atlas_page.finish_label_refresh()


def test_a_json_draft_older_than_the_saved_lore_asks_before_saving_over_it(atlas_page):
    """A raw JSON draft is the whole document: saved over a rename made
    after it was started, it would take the rename back without a word."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    world = atlas_page.server.world_dir

    def saved():
        return json.loads((world / "lore_overrides.json").read_text())

    conflict = page.locator("#le-conflict")
    apply = page.locator("#le-apply-json")

    # A rename saved after the draft began: Save JSON keeps the rename.
    raw = _json_draft(page, "first")
    _save_rename(atlas_page, "Saltmere")
    _open_lore_section(page, "Raw JSON overrides")
    apply.click()
    expect(conflict).to_be_visible()
    expect(conflict).to_contain_text("the lore has changed since this JSON was started")
    expect(apply).to_have_text("Save JSON anyway")
    assert saved()["renames"]["cities"] == {"C1": "Saltmere"}
    assert "first" not in saved().get("notes", {})
    # Reload the latest lore drops the draft and fills the box again.
    page.locator("#le-reload-latest").click()
    expect(conflict).to_be_hidden()
    expect(apply).to_have_text("Save JSON")
    expect(raw).not_to_have_value(re.compile("first"))
    assert json.loads(raw.input_value())["renames"]["cities"] == {"C1": "Saltmere"}

    # A draft from the lore as it is saved goes straight in.
    _json_draft(page, "second")
    apply.click()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")
    assert saved()["notes"]["second"] == "kept"
    assert saved()["renames"]["cities"] == {"C1": "Saltmere"}
    expect(conflict).to_be_hidden()

    # Saving over a newer save takes a second, explicit click.
    _json_draft(page, "third")
    _save_rename(atlas_page, "Saltmere Ford")
    _open_lore_section(page, "Raw JSON overrides")
    apply.click()
    expect(apply).to_have_text("Save JSON anyway")
    assert "third" not in saved()["notes"]
    apply.click()
    expect(page.locator("#lore-editor-status")).to_contain_text("saved & reapplied")
    assert saved()["notes"]["third"] == "kept"
    assert saved()["renames"]["cities"] == {"C1": "Saltmere"}
    expect(conflict).to_be_hidden()
    expect(apply).to_have_text("Save JSON")
    atlas_page.finish_label_refresh()
