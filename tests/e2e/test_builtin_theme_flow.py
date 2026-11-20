"""One-click palettes preserve the workbench and the rendered world."""
import hashlib
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

PALETTES = [
    ("lamplight-dark", "#1d1915", "dark"),
    ("lamplight-light", "#f6efdf", "light"),
    ("abyssal-cartographer", "#061820", "dark"),
    ("ember-forge", "#191511", "dark"),
    ("sage-observatory", "#f0ead8", "light"),
]


def geometry(page):
    return page.evaluate("""() => Object.fromEntries(
      ['.app-header', '.context-nav-row', '#active-map-img'].map(selector => {
        const r = document.querySelector(selector).getBoundingClientRect();
        return [selector, [r.x, r.y, r.width, r.height].map(n => Math.round(n * 100) / 100)];
      }))""")


@pytest.mark.parametrize("theme,surface,scheme", PALETTES)
def test_builtin_theme_switch_persists_without_moving_controls_or_recoloring_map(
    atlas_page, theme, surface, scheme
):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.fonts.ready")
    archive = atlas_page.server.world_dir / "world_data.npz"
    world_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
    before = geometry(page)
    map_image = page.locator("#active-map-img")
    map_state = map_image.evaluate("""el => ({
      src: el.src, filter: getComputedStyle(el).filter,
      blend: getComputedStyle(el).mixBlendMode
    })""")
    page.locator("[data-app-settings-launcher]:visible").click()
    choice = page.locator('input[name="app-theme"][value="' + theme + '"]')
    choice.check()
    expect(choice).to_be_checked()
    expect(page.locator("html")).to_have_attribute("data-app-theme", theme)
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--sheet').trim()") == surface
    assert page.evaluate("document.documentElement.style.colorScheme") == scheme
    page.locator("[data-app-settings-close]").click()
    assert geometry(page) == before
    assert map_image.evaluate("""el => ({
      src: el.src, filter: getComputedStyle(el).filter,
      blend: getComputedStyle(el).mixBlendMode
    })""") == map_state
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    directory = os.environ.get("ATLAS_THEME_SCREENSHOTS")
    if directory and atlas_page.viewport["name"] == "desktop":
        Path(directory).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(directory) / (theme + ".png")))
    atlas_page.failures.ignore_navigation_aborts = True
    page.reload(wait_until="domcontentloaded")
    page.locator("#archive-grid article.world-card").first.wait_for(state="visible")
    expect(page.locator("html")).to_have_attribute("data-app-theme", theme)
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--sheet').trim()") == surface
    page.locator("[data-app-settings-launcher]:visible").click()
    expect(page.locator('input[name="app-theme"][value="' + theme + '"]')).to_be_checked()
    # Each standalone document must begin with the same palette.
    for route in ("scene-studio.html", "city-builder.html", "tabletop.html"):
        page.goto(atlas_page.server.url + route, wait_until="load")
        expect(page.locator("html")).to_have_attribute("data-app-theme", theme)
        assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--sheet').trim()") == surface
        assert page.evaluate("document.documentElement.style.colorScheme") == scheme
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == world_hash


def test_builtin_choice_replaces_custom_preview_and_keeps_legacy_choices(atlas_page):
    page = atlas_page.page
    page.locator("[data-app-settings-launcher]:visible").click()
    page.locator('[data-theme-action="create"]').click()
    assert page.evaluate("document.documentElement.style.getPropertyValue('--bg')")
    page.locator('input[name="app-theme"][value="sage-observatory"]').check()
    assert page.evaluate("document.documentElement.style.getPropertyValue('--bg')") == ""
    expect(page.locator("#custom-theme-editor")).to_be_hidden()
    page.locator('[data-theme-action="create"]').click()
    assert page.evaluate("document.documentElement.style.getPropertyValue('--bg')")
    # Re-selecting the same radio must also dismiss the preview; it emits no
    # change event, so exercise a real click rather than check().
    page.locator('input[name="app-theme"][value="sage-observatory"]').click()
    assert page.evaluate("document.documentElement.style.getPropertyValue('--bg')") == ""
    expect(page.locator("#custom-theme-editor")).to_be_hidden()
    directory = os.environ.get("ATLAS_THEME_SCREENSHOTS")
    if directory and atlas_page.viewport["name"] == "desktop":
        Path(directory).mkdir(parents=True, exist_ok=True)
        for theme, _, _ in PALETTES:
            page.locator('input[name="app-theme"][value="' + theme + '"]').check()
            page.screenshot(path=str(Path(directory) / (theme + "-settings.png")))
    for theme in ("lamplight-dark", "lamplight-light", "cartovox-dark", "parchment-light"):
        page.locator('input[name="app-theme"][value="' + theme + '"]').check()
        expect(page.locator("html")).to_have_attribute("data-app-theme", theme)
    page.locator('input[name="app-theme"][value="system"]').check()
    page.emulate_media(color_scheme="light")
    expect(page.locator("html")).to_have_attribute("data-app-theme", "lamplight-light")
    page.emulate_media(color_scheme="dark")
    expect(page.locator("html")).to_have_attribute("data-app-theme", "lamplight-dark")
