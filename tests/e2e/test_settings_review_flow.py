"""Settings controls and safe exits on an isolated installation."""

import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_density_preview_and_reset_have_separate_safe_exits(atlas_page):
    page = atlas_page.page
    launcher = page.locator("#app-settings-launcher")
    launcher.click()
    page.locator('[data-settings-section="accessibility"]').click()
    sample = page.locator(".settings-sample")
    scale = page.locator('[name="text-scale"][value="1.25"]')
    density = sample.locator("select")
    size = sample.locator("h4").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
    scale.check()
    assert sample.locator("h4").evaluate("e => parseFloat(getComputedStyle(e).fontSize)") > size
    density.select_option("compact")
    expect(page.locator('input[name="ui-density"][value="compact"]')).to_be_checked()
    page.locator('[data-settings-section="appearance"]').click()
    page.locator('input[name="ui-density"][value="comfortable"]').check()
    expect(density).to_have_value("comfortable")
    page.locator('[data-theme-action="create"]').click()
    swatch = page.locator("[data-theme-pick]").first
    swatch.click()
    expect(page.locator("#custom-theme-picker-hue")).to_be_focused()
    page.keyboard.press("Escape")
    expect(swatch).to_be_focused()
    expect(page.locator("#custom-theme-editor")).to_be_visible()
    page.locator("#custom-theme-name").fill("Test ink")
    page.locator('[data-theme-action="apply"]').click()
    expect(page.locator("#custom-theme-list")).to_contain_text("Test ink")

    page.evaluate("""() => {
        localStorage.setItem('cartovox.worldCanvasDraft', 'private draft');
        localStorage.setItem('cartovox.recipes.v1', 'named recipe');
    }""")
    review = page.locator("[data-settings-reset-all]")
    review.click()
    modal = page.locator("#text-input-modal")
    summary = modal.locator("#settings-reset-review")
    cancel = modal.locator(".modal-foot [data-cancel-text-input]")
    expect(cancel).to_be_focused()
    for group in ("Create", "Custom themes", "Accessibility"):
        expect(summary).to_contain_text(group)
    expect(summary).not_to_contain_text("private draft")
    page.keyboard.press("Enter")
    expect(review).to_be_focused()
    review.click()
    with page.expect_download() as download:
        modal.locator("#text-input-alternative").click()
    profile = json.loads(download.value.path().read_text())
    assert profile["preferences"]["appearance"]["textScale"] == 1.25
    assert "private draft" not in json.dumps(profile)
    expect(review).to_be_focused()
    assert page.evaluate("localStorage.getItem('cartovox.worldCanvasDraft')") == "private draft"
    expect(page.locator("#custom-theme-list")).to_contain_text("Test ink")
    review.click()
    modal.locator("#text-input-submit").click()
    expect(review).to_be_focused()
    expect(page.locator("#custom-theme-list")).not_to_contain_text("Test ink")
    expect(page.locator("#custom-theme-editor")).to_be_hidden()
    assert page.evaluate("localStorage.getItem('cartovox.worldCanvasDraft')") is None
    assert page.evaluate("localStorage.getItem('cartovox.recipes.v1')") == "named recipe"
    expect(page.locator('[name="text-scale"][value="1"]')).to_be_checked()
    page.keyboard.press("Escape")
    expect(launcher).to_be_focused()


@pytest.mark.viewports("minimum", reason="long translations at 125% in the shortest desktop window")
def test_localised_reset_and_every_settings_section_fit(atlas_page):
    page = atlas_page.page
    page.locator("#app-settings-launcher").click()
    page.locator("#app-settings").wait_for()
    page.evaluate("atlasAppSettings.set({appearance:{textScale:1.25,theme:'atlas-dark',motion:'reduced'}})")
    for lang in ("de", "es", "pt", "pl", "fr", "en"):
        page.locator('[data-settings-section="appearance"]').click()
        page.locator("#interface-language").select_option(lang)
        expect(page.locator("html")).to_have_attribute("lang", lang)
        for tab in page.locator("[data-settings-section]").all():
            tab.click()
            panel = page.locator("#" + tab.get_attribute("aria-controls"))
            expect(panel).to_be_visible()
            assert panel.evaluate("e => e.parentNode.scrollWidth <= e.parentNode.clientWidth + 1"), (
                lang, panel.get_attribute("id"))
        page.locator("[data-settings-reset-all]").click()
        expect(page.locator("#settings-reset-review")).to_be_visible()
        assert page.locator("#text-input-form").evaluate("""form => {
            const body = form.querySelector('.modal-body');
            const buttons = [...form.querySelectorAll('.modal-foot button')];
            return body.scrollWidth <= body.clientWidth + 1 && buttons.every(el => {
                const r = el.getBoundingClientRect();
                return el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1
                    && r.bottom <= innerHeight && r.right <= innerWidth
                    && el.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
            });
        }"""), lang
        page.keyboard.press("Escape")
        expect(page.locator("[data-settings-reset-all]")).to_be_focused()


@pytest.mark.viewports("minimum", reason="long sections share a single scroll pane")
def test_search_and_nested_documents_restore_the_reading_position(atlas_page):
    page = atlas_page.page
    page.locator("#app-settings-launcher").click()
    panels = page.locator(".app-settings-panels")
    panels.wait_for()
    position = panels.evaluate("e => {e.scrollTop = 200; return e.scrollTop}")
    assert position > 0
    page.locator("#app-settings-find").fill("motion")
    expect(page.locator('[name="ui-motion"]').first).to_be_visible()
    page.keyboard.press("Escape")
    assert panels.evaluate("e => e.scrollTop") == position
    page.locator('[data-settings-section="updates"]').click()
    expect(page.locator("#settings-panel-updates")).to_be_visible()
    assert panels.evaluate("e => e.scrollTop") == 0
    for button in ("btn-view-eula", "btn-view-third-party"):
        opener = page.locator("#" + button)
        opener.click()
        expect(page.locator("#legal-close")).to_be_focused()
        page.keyboard.press("Escape")
        expect(opener).to_be_focused()
    page.locator('[data-settings-section="appearance"]').click()
    assert panels.evaluate("e => e.scrollTop") == position
    page.keyboard.press("Escape")
    page.locator(".header-actions [data-open-manual]").click()
    body = page.locator(".manual-body")
    position = body.evaluate("e => {e.scrollTop = 300; return e.scrollTop}")
    assert position > 0
    search = page.locator("#manual-search")
    search.fill("deep time")
    search.press("Enter")
    search.press("Escape")
    expect(search).to_have_value("")
    assert body.evaluate("e => e.scrollTop") == position
    search.press("Escape")
    expect(page.locator("#manual-modal")).to_be_hidden()


@pytest.mark.viewports("laptop", reason="exercise storage errors without touching real preferences")
def test_failed_save_and_partial_reset_do_not_claim_success(atlas_page):
    page = atlas_page.page
    page.locator("#app-settings-launcher").click()
    page.locator('[data-settings-section="accessibility"]').click()
    page.evaluate("""() => {
        const original = Storage.prototype.setItem;
        Storage.prototype.setItem = function(k,v) {
            if (k === 'cartovox.appPreferences.v1') throw new Error('storage full');
            return original.call(this,k,v);
        };
        const remove = Storage.prototype.removeItem;
        Storage.prototype.removeItem = function(k) {
            if (k === 'cartovox.customThemes.v1') throw new Error('storage blocked');
            return remove.call(this,k);
        };
    }""")
    page.locator('[name="text-scale"][value="1.1"]').check()
    status = page.locator("#app-settings-status")
    expect(status).to_contain_text("could not be saved")
    page.locator("[data-settings-reset-all]").click()
    page.locator("#text-input-submit").click()
    expect(status).to_contain_text("could not be cleared")
