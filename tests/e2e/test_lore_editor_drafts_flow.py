"""Words typed in the Lore editor and never saved come back after a reload."""
import pytest
from playwright.sync_api import expect

from test_write_flow import _open_lore_editor, _open_lore_section, _raw_overrides_text

pytestmark = pytest.mark.e2e


def test_an_unsaved_author_note_survives_closing_the_app(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    _raw_overrides_text(page)
    _open_lore_section(page, "Author notes")
    words = f"Half a thought about the salt road ({atlas_page.viewport['name']})."
    page.locator("#le-note-text").fill(words)

    assert page.evaluate("CartoVoxClose.check()") == []
    atlas_page.reload()
    atlas_page.open_workspace("world", "studio")
    atlas_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    _raw_overrides_text(page)
    _open_lore_section(page, "Author notes")
    expect(page.locator("#le-note-text")).to_have_value(words)
    expect(page.locator("#lore-editor-status")).to_contain_text("kept from last time")
    # Setting it aside is the author's choice: Reload the latest lore.
    page.locator("#le-reload-latest").click()
    expect(page.locator("#lore-editor-status")).to_contain_text("reloaded the latest lore")
    assert page.evaluate("Object.keys(localStorage).filter(key => key.startsWith('cartovox.loreEditorDraft.v1:')).length") == 0


def test_saved_world_lore_shortcut_shows_the_failed_job_and_retries(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_panel()
    page.locator('#world-realms [data-realms-action="authored-world"]').click()
    dialog = page.locator("#text-input-modal")
    expect(dialog).to_contain_text("Remove generated settlements, realms, languages and suggested lore.")
    dialog.locator("button[data-cancel-text-input]").filter(has_text="Cancel").click()
    atlas_page.open_workspace("write", "dossier")
    page.locator(".compendium-suggestions > summary").click()
    page.locator("#btn-open-suggested-lore").click()
    toggle = page.locator("#le-generated-lore-toggle")
    expect(toggle).to_be_focused()
    expect(toggle).to_have_text("Remove suggested lore")
    expect(page.locator("#le-generated-lore-note")).to_be_visible()
    posts = []

    def change(route):
        posts.append(route.request.post_data_json)
        route.fulfill(json={"status": "started", "mode": "none"})

    error = "Saved road endpoint names an unsaved settlement: 's15'"
    page.route("**/generated-lore", change)
    page.route("**/api/generate/status?**", lambda route: route.fulfill(
        json={"kind": "lore", "status": "failed", "error": error, "logs": []}))
    toggle.click()
    expect(page.locator("#le-generated-lore-status")).to_have_text(error, timeout=15000)
    expect(page.locator("#le-generated-lore-status")).to_be_visible()
    expect(toggle).to_have_text("Remove suggested lore")
    toggle.click()
    expect(page.locator("#le-generated-lore-status")).to_have_text(error, timeout=15000)
    assert posts == [{"mode": "none", "retry": False}, {"mode": "none", "retry": True}]


@pytest.mark.viewports("minimum", "desktop", reason="Lore opens beside a sidebar that scales with the text")
def test_suggestion_controls_fit_beside_the_wide_sidebar(atlas_page):
    page = atlas_page.page
    page.set_viewport_size(dict(width=960, height=640) if atlas_page.viewport["name"] == "minimum"
                           else dict(width=1440, height=900))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25}})")
    launch = page.locator("#btn-open-suggested-lore")
    if not launch.is_visible():
        launch.locator("..").locator("summary").click()
    launch.click()
    editor = page.locator("#lore-editor-body")
    expect(editor).to_be_visible()
    expect(editor.locator(".lore-desk-jump option").first).to_have_text("Abschnitt wählen")
    expect(editor.locator("#le-redo")).to_be_in_viewport(ratio=0.99)
    assert editor.evaluate("""e => {
        const box = e.closest('.dossier-layout').getBoundingClientRect();
        return e.getBoundingClientRect().right <= box.right + 1 && e.scrollWidth <= e.clientWidth + 1;
    }""")
