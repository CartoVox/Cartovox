"""The reality check (TP-6): an Earth-like world's saved seasons beside
Earth's in the health report, by season, quantity and ground; the view
holds through a redraw, the world's files are only read, and nothing in the
fold is cut off at the minimum 960x640 window."""
import hashlib

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def _digest(world):
    """The saved files the reality check reads. (Opening a world may write
    its own caches and cards; tests/test_earth_seasons.py holds the read
    to every file of the world, byte for byte.)"""
    digest = hashlib.sha256()
    for name in ("world_data.npz", "world_config.json"):
        digest.update((world / name).read_bytes())
    return digest.hexdigest()


def test_the_seasons_are_read_beside_earth_by_season_and_ground(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_panel()
    before = _digest(atlas_page.world_dir_now())
    fold = page.locator("[data-reality-check]")
    expect(fold.locator("summary")).to_have_text("Reality check by season")
    fold.locator("summary").click()
    body = fold.locator("[data-reality-body]")
    expect(body.get_by_text("Largest differences", exact=True)).to_be_visible()
    expect(body.get_by_text("Reading the seasons beside Earth…")).to_have_count(0)
    expect(body.locator(".reality-table caption")).to_have_text("This world less Earth: Air temperature")
    expect(body.get_by_role("button", name="Midsummer", exact=True)).to_have_attribute("aria-pressed", "true")

    # Another season, another quantity, another ground.
    body.get_by_role("button", name="Midwinter", exact=True).click()
    expect(body.get_by_role("button", name="Midwinter", exact=True)).to_have_attribute("aria-pressed", "true")
    body.locator("select[data-reality-variable]").select_option("precip")
    expect(body.locator(".reality-table caption")).to_have_text("This world less Earth: Rainfall")
    body.get_by_role("button", name="At sea", exact=True).click()
    expect(body.get_by_role("button", name="At sea", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(body.locator(".reality-chart svg")).to_be_visible()
    # Quantities this fixture never saved cannot be chosen.
    expect(body.locator('select[data-reality-variable] option[value="pressure"]')).to_have_attribute("disabled", "")

    # The dashboard redraws (a language change, a new revision row): the
    # fold stays open on the same view, from what it already read.
    page.evaluate("worldDashboardDomain.render(state.activeWorldData)")
    expect(fold).to_have_attribute("open", "")
    expect(body.locator(".reality-table caption")).to_have_text("This world less Earth: Rainfall")
    expect(body.get_by_role("button", name="At sea", exact=True)).to_have_attribute("aria-pressed", "true")

    # At the smallest supported window nothing in it is cut off.
    page.set_viewport_size({"width": 960, "height": 640})
    fold.locator("summary").scroll_into_view_if_needed()
    clipped = [row for row in scan(page, ".reality-check *") if "reality" in row["selector"]]
    assert not clipped, format_rows(clipped)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    body.locator(".reality-headlines").scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / "reality-check-960x640.png"))

    assert _digest(atlas_page.world_dir_now()) == before
