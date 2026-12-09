"""Browser journeys for female succession laws and a law the author writes."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _open_dynasty(atlas_page):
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
    return page


def _add_member(page, name, sex, born, parent=None):
    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill(name)
    page.locator("#dynasty-member-sex").select_option(sex)
    page.locator("#dynasty-member-born").fill(born)
    if parent:
        value = page.locator("#dynasty-member-parent option", has_text=parent).first.get_attribute("value")
        page.locator("#dynasty-member-parent").select_option(value)
    page.locator("#dynasty-apply-member").click()


def _choose_ruler(page, name):
    value = page.locator("#dynasty-throne-ruler option", has_text=name).first.get_attribute("value")
    page.locator("#dynasty-throne-ruler").select_option(value)


def _choice_fits(page, selector):
    """The closed choice shows its whole label inside the control."""
    fits = page.locator(selector).evaluate(
        """el => {
          const cs = getComputedStyle(el);
          const canvas = document.createElement('canvas').getContext('2d');
          canvas.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
          const text = (el.selectedOptions[0]?.textContent || '').replace(/\\s+/g, ' ').trim();
          const width = canvas.measureText(text).width;
          const arrow = cs.appearance === 'none' ? 0 : 18;
          const room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - arrow;
          return width <= room + 1;
        }"""
    )
    assert fits, selector


def test_female_preference_and_female_only_change_the_heir(atlas_page):
    page = _open_dynasty(atlas_page)
    law = page.locator("#dynasty-throne-law")
    expect(law.locator("option[value='female_preference']")).to_have_text("Female-preference primogeniture")
    expect(law.locator("option[value='female_only']")).to_have_text("Female-only primogeniture")
    expect(page.locator("#dynasty-custom-law")).to_be_hidden()

    _add_member(page, "Aldric", "M", "400")
    _add_member(page, "Elara", "F", "422", parent="Aldric")
    _add_member(page, "Corvin", "M", "425", parent="Aldric")
    page.locator("#dynasty-throne-name").fill("Crown of Valoria")
    _choose_ruler(page, "Aldric")

    law.select_option("female_preference")
    _choice_fits(page, "#dynasty-throne-law")
    expect(page.locator("#dynasty-custom-law")).to_be_hidden()
    page.locator("#dynasty-save").click()
    expect(page.locator("#dynasty-heir-result")).to_contain_text("Current heir: Elara", timeout=15_000)

    law.select_option("female_only")
    page.locator("#dynasty-save").click()
    heir = page.locator("#dynasty-heir-result")
    expect(heir).to_contain_text("Current heir: Elara", timeout=15_000)
    expect(heir).not_to_contain_text("Corvin")

    # The realm's previous law is still there and still prefers the son.
    law.select_option("primogeniture")
    page.locator("#dynasty-save").click()
    expect(heir).to_contain_text("Current heir: Corvin", timeout=15_000)


def test_author_writes_a_succession_law(atlas_page):
    page = _open_dynasty(atlas_page)
    _add_member(page, "Mara", "F", "340")
    _add_member(page, "Edmund", "M", "370", parent="Mara")
    _add_member(page, "Ulric", "M", "375", parent="Mara")
    _add_member(page, "Aldric", "M", "400", parent="Edmund")
    _add_member(page, "Torin", "M", "398", parent="Edmund")
    _add_member(page, "Cress", "F", "397", parent="Ulric")

    page.locator("#dynasty-throne-name").fill("Crown of the March")
    page.locator("#dynasty-throne-law").select_option("custom")
    custom = page.locator("#dynasty-custom-law")
    expect(custom).to_be_visible()
    page.locator("#dynasty-custom-name").fill("Cousin right")
    page.locator("#dynasty-custom-sex").select_option("female")
    page.locator("#dynasty-custom-order").select_option("eldest")
    page.locator("#dynasty-custom-kin").select_option("children")
    _choice_fits(page, "#dynasty-custom-kin")
    _choice_fits(page, "#dynasty-custom-order")
    _choose_ruler(page, "Aldric")
    page.locator("#dynasty-save").click()

    heir = page.locator("#dynasty-heir-result")
    expect(heir).to_contain_text("No eligible living heir", timeout=15_000)
    expect(page.locator("#dynasty-custom-name")).to_have_value("Cousin right")
    expect(page.locator("#dynasty-throne-law")).to_have_value("custom")

    page.locator("#dynasty-custom-kin").select_option("siblings")
    _choice_fits(page, "#dynasty-custom-kin")
    page.locator("#dynasty-save").click()
    expect(heir).to_contain_text("No eligible living heir", timeout=15_000)
    expect(heir).not_to_contain_text("Cress")

    page.locator("#dynasty-custom-kin").select_option("cousins")
    _choice_fits(page, "#dynasty-custom-kin")
    page.locator("#dynasty-save").click()
    expect(heir).to_contain_text("Current heir: Cress", timeout=15_000)
