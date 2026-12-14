"""Desktop close checks the live editor queues, including a delayed write."""
import pytest
from playwright.sync_api import expect

from desktop.launcher import _AUTHOR_DOCUMENT_FLUSH
from e2e.test_manuscript_drafting_flow import setup_book, saved

pytestmark = pytest.mark.e2e


def edit(page):
    if page.locator("#manuscript-side").is_visible():
        page.locator("#manuscript-side-close").click()
    page.locator("#manuscript-editor-pane .manuscript-prose p").first.click()
    page.keyboard.insert_text("Quiet harbour ")


def test_autosaved_chapter_closes_quietly(atlas_page):
    page = atlas_page.page
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []
    book = setup_book(atlas_page)
    with page.expect_response(lambda r: r.request.method == "PATCH" and r.url.endswith("/manuscript")
                              and r.request.post_data_json["action"] == "save_chapter"):
        edit(page)
    assert "Quiet harbour" in saved(atlas_page, book, "First")["markdown"]
    page.wait_for_function("!CartoVoxClose.remaining().length")
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []


def test_close_names_a_pending_chapter_and_retries(atlas_page):
    page = atlas_page.page
    book = setup_book(atlas_page)
    held = []

    def pause_save(route):
        if route.request.method == "PATCH" and route.request.post_data_json["action"] == "save_chapter":
            held.append(route)
        else:
            route.continue_()

    page.route("**/manuscript", pause_save)
    edit(page)
    items = page.evaluate(_AUTHOR_DOCUMENT_FLUSH)
    assert items == ["1 chapter in Write"] and len(held) == 1
    page.evaluate("items => { window.answer = CartoVoxClose.ask(items, false); }", items)
    expect(page.get_by_role("dialog", name="Save before closing?")).to_contain_text(items[0])
    page.get_by_role("button", name="Save and close", exact=True).click()
    assert page.evaluate("window.answer") == "save"
    held.pop().continue_()
    assert page.evaluate("CartoVoxClose.check(true)") == []
    assert "Quiet harbour" in saved(atlas_page, book, "First")["markdown"]


def test_close_flushes_a_comment_before_its_own_timer(atlas_page):
    page = atlas_page.page
    book = setup_book(atlas_page, with_notes=True)
    page.locator('#manuscript-notes-list [data-note-text="n1"]').evaluate("""input => {
        input.value = 'Remember the lantern';
        input.dispatchEvent(new Event('input', {bubbles:true}));
    }""")
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []
    assert "Remember the lantern" in str(saved(atlas_page, book, "First"))


def test_close_asks_before_keeping_a_new_city(atlas_page):
    page = atlas_page.page
    # Exercise the actual embedded editor from its host, including a check
    # before any city is chosen, without asking the user to navigate to it.
    page.locator("#settlement-frame").evaluate("frame => { frame.src = 'city-builder.html'; }")
    city = page.frame_locator("#settlement-frame")
    page.wait_for_function("!!document.querySelector('#settlement-frame').contentWindow.CartoVoxCityBuilder")
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []
    city.locator("#city-name").evaluate("input => { input.value = 'Saltmere'; }")
    city.locator("#city-population").evaluate("input => { input.value = '600'; }")
    city.locator("#city-generate").evaluate("button => button.click()")
    expect(city.locator("#city-status")).to_contain_text("Planned", timeout=60000)
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == ["Edits to the city Saltmere"]
    assert page.evaluate("CartoVoxClose.check(true)") == []
    expect(city.locator("#city-status")).to_contain_text("Saved Saltmere")


def test_close_retries_storage_failure_without_applying_sculpt(atlas_page):
    from test_sculpt_protection_flow import raise_sculptor

    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.wait_for_function("window.mapEditor?.storageKey()")
    page.evaluate("""() => {
        window.put = Storage.prototype.setItem;
        Storage.prototype.setItem = function(key, value) {
            if ([mapEditor.storageKey(), 'cartovox.appPreferences.v1'].includes(key)) {
                throw new DOMException('full', 'QuotaExceededError');
            }
            return put.call(this, key, value);
        };
        atlasAppSettings.set({workspace: {undoDepth: 64}});
        mapEditor.pendingEdits.elevation_nudges.push({delta: 0.3, x: 10, y: 10});
        mapEditor.persistPending();
    }""")
    assert sorted(page.evaluate(_AUTHOR_DOCUMENT_FLUSH)) == ["Changes in Settings", "Terrain edits in Sculpt"]
    page.evaluate("() => { Storage.prototype.setItem = window.put; }")
    assert page.evaluate("CartoVoxClose.check(true)") == []
    assert page.evaluate("""() => JSON.parse(localStorage.getItem(mapEditor.storageKey()))
        .pendingEdits.elevation_nudges.at(-1).delta""") == 0.3
    assert page.evaluate("mapEditor.pendingEdits.elevation_nudges.at(-1).delta") == 0.3


@pytest.mark.viewports('minimum', reason='the translated close question must fit over an open form')
def test_translated_close_question_keeps_the_underlying_form_on_escape(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    page.wait_for_function("document.documentElement.lang === 'de'")
    page.evaluate("""() => {
        const form = document.createElement('dialog');
        form.id = 'unfinished-form';
        document.body.append(form);
        form.showModal();
        CartoVoxClose.watch('form', () => ['Edits to the city {name}', {name:'<b>Saltmere</b>'}], () => {});
        window.choice = (async () => {
            let result = 'waiting';
            while (result === 'waiting') result = await CartoVoxClose.ask(CartoVoxClose.remaining(), false);
            return result;
        })();
    }""")
    dialog = page.get_by_role("dialog", name="Vor dem Schließen speichern?")
    expect(dialog).to_contain_text("Änderungen an der Stadt <b>Saltmere</b>")
    for word in ["Speichern und schließen", "Trotzdem schließen", "Abbrechen"]:
        button = dialog.get_by_role("button", name=word)
        expect(button).to_be_in_viewport(ratio=1)
        assert button.get_attribute("data-tip")
    page.keyboard.press("Escape")
    assert page.evaluate("window.choice") == "cancel"
    expect(page.locator("#unfinished-form")).to_be_visible()
