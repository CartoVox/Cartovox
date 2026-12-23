"""An imported or drawn map can be turned as a globe before it is simulated.

Tester, with a hand-drawn map half done: "I'd rather it wouldn't generate
biomes, rivers, etc before I even get to view it on a sphere and make
adjustments to the topography."

The coastline review has a Globe view beside Coastline and Your map. It wears
the reading as the server placed it on the whole 2:1 planet, follows a changed
reading, and is not offered where a planet would be the wrong picture: a disc,
or a region at its true size.
"""
import io
import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from playwright.sync_api import expect

from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e

BOTH = pytest.mark.viewports(
    "desktop", "minimum", reason="the globe shares the review with its options at both sizes")
GLOBE = '[data-import-preview-show="globe"]'
CANVAS = "#import-review-globe-canvas"


def _shots(tmp_path):
    folder = Path(os.environ.get("CARTOVOX_IMPORT_GLOBE_SHOTS") or tmp_path)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _sheet(size=(1200, 900)) -> bytes:
    """A 4:3 sheet, so one region of a planet: land in the middle, sea round it."""
    width, height = size
    image = Image.new("RGB", size, (70, 120, 190))
    pen = ImageDraw.Draw(image)
    pen.ellipse((width * .34, height * .3, width * .66, height * .7), fill=(120, 150, 80))
    pen.ellipse((width * .06, height * .08, width * .16, height * .2), fill=(120, 150, 80))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _settled(page) -> None:
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")


def _reread(page, act) -> dict:
    with page.expect_response("**/api/import-workshop/inspect", timeout=90_000) as response:
        act()
    assert response.value.ok, response.value.text()
    _settled(page)
    return response.value.json()


def _import(atlas_page) -> dict:
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    read = _reread(page, lambda: page.locator("#terrain-heightfield-file").set_input_files({
        "name": "coast.png", "mimeType": "image/png", "buffer": _sheet()}))
    page.locator("[data-confirm-import]").wait_for()
    return read


def _drawn(page) -> Image.Image:
    """The globe as it stands, once it wears the reading on screen."""
    page.wait_for_function("document.querySelector('#import-review-globe')?.dataset.state === 'ready'")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    return Image.open(io.BytesIO(page.locator(CANVAS).screenshot())).convert("RGB")


def _at(picture, x=.5, y=.5) -> str:
    red, green, blue = picture.getpixel((int(picture.width * x), int(picture.height * y)))
    if blue > green + 15 and blue > red + 30:
        return "sea"
    return "land" if green > blue + 15 else "unmade"


@BOTH
def test_an_imported_coastline_turns_as_a_globe_and_follows_the_reading(atlas_page, tmp_path):
    shots = _shots(tmp_path)
    size = atlas_page.viewport["name"]
    read = _import(atlas_page)
    page = atlas_page.page
    assert read["placement"]["enabled"], "a 4:3 sheet is placed as a region of the planet"
    globe = page.locator(GLOBE)
    expect(globe).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#import-review-globe")).to_have_count(0)

    globe.focus()
    page.keyboard.press("Enter")
    expect(globe).to_have_attribute("aria-pressed", "true")
    view = _drawn(page)
    page.screenshot(path=str(shots / f"globe-{size}.png"))
    # It opens on the middle of the author's map, which is land in its sea.
    assert _at(view) == "land"
    assert _at(view, y=.14) == "sea"
    expect(page.locator("[data-import-globe] figcaption")).to_contain_text("Nothing is simulated yet")
    expect(page.locator("[data-import-original]")).to_be_hidden()
    page.locator(CANVAS).scroll_into_view_if_needed()
    box = page.locator(CANVAS).bounding_box()
    assert box["height"] > 150 and box["y"] + box["height"] <= page.viewport_size["height"]

    # A drag turns it, the keyboard turns it, and Recentre brings it back.
    middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.move(*middle)
    page.mouse.down()
    page.mouse.move(middle[0] + box["height"] * .4, middle[1], steps=8)
    page.wait_for_timeout(150)
    page.mouse.up()
    assert _at(_drawn(page)) != "land"
    page.locator("#import-review-globe-reset").click()
    assert _at(_drawn(page)) == "land"
    page.locator(CANVAS).focus()
    # Half way round is ground the build has yet to make: the sheet is
    # placed on the planet, not stretched about it.
    for _ in range(22):
        page.keyboard.press("ArrowRight")
    assert _at(_drawn(page)) == "unmade"
    page.keyboard.press("r")

    # Another reading of the same sheet is another globe, still on show.
    page.locator(".import-corrections summary").click()
    swapped = _reread(page, lambda: page.locator('[data-import-op="invert"]').evaluate("el => el.click()"))
    assert swapped["placement"]["globe_data_url"] != read["placement"]["globe_data_url"]
    expect(page.locator(GLOBE)).to_have_attribute("aria-pressed", "true")
    assert _at(_drawn(page)) == "sea"
    expect(page.locator(CANVAS)).to_have_count(1)
    _reread(page, lambda: page.locator("[data-import-undo]").click())
    assert _at(_drawn(page)) == "land"

    # The flat views and the way on are as they were.
    page.locator('[data-import-preview-show="source"]').click()
    expect(page.locator("[data-import-original]")).to_be_visible()
    expect(page.locator(CANVAS)).to_be_hidden()
    page.locator(GLOBE).click()
    page.locator("[data-confirm-import]").click()
    page.locator('#create-steps [data-create-step="placement"][data-step-state="current"]').wait_for()


@BOTH
def test_no_globe_for_a_region_at_its_true_size_or_a_disc(atlas_page):
    _import(atlas_page)
    page = atlas_page.page
    page.locator(GLOBE).click()
    _drawn(page)
    page.locator("[data-confirm-import]").click()

    def coastline():
        page.locator('#create-steps [data-create-step="review"] .create-step').click()
        expect(page.locator('[data-import-preview-show="placed"]')).to_be_visible()

    def planet():
        page.locator('#create-steps [data-create-step="placement"] .create-step').click()

    _reread(page, lambda: page.locator('[data-import-extent][value="region-world"]').check())
    coastline()
    expect(page.locator(GLOBE)).to_have_count(0)
    # The view it was on is gone, so the coastline is on show.
    expect(page.locator('[data-import-preview-show="placed"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("[data-world-placement]")).to_be_visible()

    planet()
    _reread(page, lambda: page.locator('[data-import-extent][value="planet"]').check())
    coastline()
    page.locator(GLOBE).click()
    assert _at(_drawn(page)) == "land"

    planet()
    _reread(page, lambda: page.locator("[data-import-world-shape]").select_option("disc"))
    coastline()
    expect(page.locator(GLOBE)).to_have_count(0)
    expect(page.locator("[data-world-placement]")).to_be_visible()


@pytest.mark.viewports("desktop", reason="the drawing hands over to the same review page")
def test_a_drawn_map_turns_as_a_globe_and_goes_back_to_its_canvas(atlas_page, tmp_path):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-rail-reference").click()
    page.locator("#world-canvas-trace-file").set_input_files({
        "name": "coast.png", "mimeType": "image/png", "buffer": _sheet((1024, 512))})
    page.wait_for_function("!document.getElementById('coast-detect-apply').disabled")
    page.locator("#coast-detect-apply").click()
    _reread(page, lambda: page.locator("#world-canvas-apply").click())
    page.locator(GLOBE).click()
    view = _drawn(page)
    page.screenshot(path=str(_shots(tmp_path) / "globe-drawn.png"))
    assert _at(view) == "land"
    assert _at(view, y=.14) == "sea"

    # Back to the drawing and forward again: the globe is still there.
    page.locator(".import-preview-actions [data-import-draw]").click()
    page.locator("#world-canvas-apply").wait_for()
    _reread(page, lambda: page.locator("#world-canvas-apply").click())
    assert _at(_drawn(page)) == "land"
