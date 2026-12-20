"""Browser journey for Your fonts: import, preview, rename, select and remove."""

from __future__ import annotations

import shutil
import pytest
from test_art_capacity_flow import open_scene
from world.paths import resource_path

pytestmark = pytest.mark.e2e


def _open_fonts_panel(page):
    page.wait_for_selector("#author-font-upload", state="attached")
    tab = page.get_by_role("tab", name="Tool", exact=True)
    if tab.count() and tab.first.get_attribute("aria-selected") != "true":
        tab.first.click()
    page.evaluate("""() => {
      let node = document.getElementById('author-fonts-panel');
      while (node) {
        if (node.tagName === 'DETAILS') node.open = true;
        if (node.getAttribute('role') === 'tabpanel' && node.id) {
          const t = document.querySelector(`[role="tab"][aria-controls="${node.id}"]`);
          if (t && t.getAttribute('aria-selected') !== 'true') t.click();
        }
        node = node.parentElement;
      }
    }""")
    page.wait_for_selector("#author-font-upload", state="visible")


def test_import_preview_rename_select_and_remove_author_font(atlas_page, tmp_path):
    shutil.rmtree(atlas_page.server.data_root / "fonts", ignore_errors=True)
    page = open_scene(atlas_page)
    _open_fonts_panel(page)

    ttf_path = resource_path("web", "vendor", "fonts", "AtkinsonHyperlegible-Regular.ttf")
    page.locator("#author-font-upload").set_input_files(str(ttf_path))
    page.locator("#author-font-status").get_by_text("Imported", exact=False).wait_for()
    assert page.locator("#author-font-list option").count() == 1
    assert page.locator("#author-font-preview").is_visible()
    specimen_family = page.locator("#author-font-specimen").evaluate("el => el.style.fontFamily")
    assert "cvx-font_" in specimen_family
    assert "Characters supported:" in page.locator("#author-font-meta").inner_text()

    # Rename the imported font and verify the updated name shows in the list and Render Studio lettering picker.
    page.locator("#author-font-rename-input").fill("Eldoria Book")
    page.locator("#author-font-rename").click()
    page.locator("#author-font-status").get_by_text("Renamed font to “Eldoria Book”.", exact=False).wait_for()
    assert "Eldoria Book" in page.locator("#author-font-list option").first.text_content()

    # The imported font is selectable in Render Studio place lettering picker.
    assert page.locator("#render-place-font optgroup[data-author-fonts='1'] option").count() == 1
    assert page.locator("#render-place-font optgroup[data-author-fonts='1'] option").first.text_content() == "Eldoria Book"

    # Remove the font (confirming the dialog) and verify it disappears cleanly.
    page.locator("#author-font-delete").click()
    page.locator("#scene-confirm").get_by_role("button", name="Remove", exact=True).click()
    page.locator("#author-font-status").get_by_text("Removed “Eldoria Book”.", exact=False).wait_for()
    assert page.locator("#author-font-list option").count() == 0
    assert page.locator("#render-place-font optgroup[data-author-fonts='1'] option").count() == 0
