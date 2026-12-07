"""Browser journey: several moons, with physics.

A Universe Sandbox player read Create's moon settings and concluded CartoVox
models one moon. Create's moon group now points at the Sky setup, which has
held up to eight more moons since 1.1.3, and opens it at those moons; there
the setup says plainly whether the saved set keeps its orbits, what tide the
moons raise together and whether they steady the tilt
(world/sky_observatory.py ``moon_set`` and ``screen``).
"""
from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", reason="one link and one readout; layout is covered elsewhere")
def test_create_points_to_the_sky_setup_moons_and_says_whether_they_hold(atlas_page, tmp_path):
    folder = atlas_page.server.world_dir
    archive = folder / "world_data.npz"
    before = archive.read_bytes()
    atlas_page.open_fixture_world()
    page = open_create(atlas_page)
    page.locator("#brief-tab-planet").click()
    designer = page.locator("#celestial-designer")
    if not designer.evaluate("el => el.open"):
        designer.locator(":scope > summary").click()
    moons = page.locator('[data-celestial-group="satellite"]')
    expect(moons.locator(".celestial-more-moons")).to_contain_text("Sky setup holds up to eight more")
    link = moons.locator("[data-open-sky-moons]")
    expect(link).to_be_visible()
    moons.screenshot(path=tmp_path / "create-moons.png")
    link.click()

    sky = page.locator("#sky-observatory")
    expect(sky).to_be_visible()
    expect(page.locator("#sky-setup-section")).to_have_js_property("open", True)
    readout = page.locator("#sky-moon-set")
    expect(readout).to_contain_text("Plausibly stable", timeout=30_000)
    expect(readout).to_contain_text("of the pull that turns the axis")
    expect(readout).to_contain_text("This checks the saved moons")
    expect(page.locator('[data-sky-fieldset="moons"] [data-sky-add="moons"]')).to_be_focused()
    page.locator('[data-sky-fieldset="moons"]').screenshot(path=tmp_path / "sky-moons-stable.png")

    # A lunar-mass twin close beside the dominant moon: the run throws one out.
    # Add from the keyboard, where the link left it: the setup redraws its
    # fields and the keyboard goes on in the new moon's name, not the page.
    page.keyboard.press("Enter")
    twin = page.locator('[data-sky-kind="moons"]').first
    expect(twin.locator('[data-sky-body="name"]')).to_be_focused()
    twin.locator('[data-sky-body="name"]').fill("Twin")
    twin.locator('[data-sky-body="mass_lunar"]').fill("1")
    twin.locator('[data-sky-body="radius_km"]').fill("1737")
    twin.locator('[data-sky-body="distance_km"]').fill("300000")
    page.locator("#sky-save").click()
    expect(page.locator("#sky-status")).to_have_text("Saved", timeout=30_000)
    assert json.loads((folder / "sky_scenario.json").read_text())["moons"][0]["name"] == "Twin"
    expect(readout).to_contain_text("Not stable", timeout=30_000)
    expect(readout).to_contain_text("Together the moons raise")
    expect(readout.locator('[data-tone="warn"]')).to_be_visible()
    readout.screenshot(path=tmp_path / "sky-moons-unstable.png")
    # Removing a moon leaves the keyboard on Add, not the page.
    page.locator('[data-sky-add="moons"]').click()
    page.locator('[data-sky-kind="moons"]').nth(1).locator('[data-sky-remove="moons"]').click()
    expect(page.locator('[data-sky-kind="moons"]')).to_have_count(1)
    expect(page.locator('[data-sky-fieldset="moons"] [data-sky-add="moons"]')).to_be_focused()
    # Reading and saving the sky never rewrites the built world.
    assert archive.read_bytes() == before
