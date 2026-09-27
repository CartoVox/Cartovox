"""Campaign templates: a campaign's setup saved and a new campaign started from it."""
import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def modal(page, title, value, button):
    page.locator("#text-input-title").filter(has_text=title).wait_for(state="visible")
    if value is not None:
        page.locator("#text-input-value").fill(value)
    expect(page.locator("#text-input-submit")).to_have_text(button)
    page.locator("#text-input-submit").click()


def test_a_setup_is_kept_and_started_again(province_page):
    page = province_page.page
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    page.locator("#world-dashboard .eyebrow").filter(has_text="Active r0001").wait_for(state="attached")
    province_page.open_tab("campaign")
    page.locator("#campaign-templates-panel > summary").click()
    page.locator("#campaign-template-save").click()
    modal(page, "Save this setup as a template", "Harbour starter", "Save template")
    status = page.locator("#campaign-status")
    expect(status).to_contain_text("Template “Harbour starter” saved")
    row = page.locator(".campaign-template").filter(has_text="Harbour starter")
    expect(row).to_be_visible()
    row.locator("[data-template-start]").click()
    modal(page, "A campaign from", "The second voyage", "Create campaign")
    expect(status).to_contain_text("started from “Harbour starter”")
    expect(page.locator("#campaign-select")).to_contain_text("The second voyage")
    if not page.locator("#campaign-templates").is_visible():
        page.locator("#campaign-templates-panel > summary").click()
    page.locator(".campaign-template").filter(has_text="Harbour starter").locator("[data-template-delete]").click()
    modal(page, "Delete the template", None, "Delete template")
    expect(status).to_contain_text("deleted")
