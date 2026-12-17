"""The coastline page's own tools: clear a scatter of islands, undo it, and
click a colour on the picture to say what it means.

A tester's fragmented map read as 341 separate landmasses with no way to
clear them but tracing; the colour legend could be corrected only by
matching tiny swatches; and nothing on the page could be undone.
"""
from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from tests.e2e.test_v082_flow import open_create

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one layout covers the review tools; the page layout has its own journeys')]

SEA = (30, 35, 40)
GREY = (150, 150, 150)


def _png(image) -> bytes:
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def _scattered_map() -> bytes:
    """Two grey lands on a dark sea strewn with two hundred grey crumbs,
    as the tester's map was."""
    image = Image.new('RGB', (1024, 512), SEA)
    draw = ImageDraw.Draw(image)
    draw.ellipse((120, 120, 470, 400), fill=GREY)
    draw.ellipse((560, 100, 900, 380), fill=GREY)
    rng = np.random.default_rng(5)
    for x, y in rng.integers((10, 10), (1014, 502), (450, 2)):
        x, y = int(x), int(y)
        if 100 <= y <= 410 and (110 <= x <= 480 or 550 <= x <= 910):
            continue
        draw.polygon([(x - 5, y), (x + 5, y - 2), (x + 2, y + 5), (x - 2, y + 5)], fill=GREY)
    return _png(image)


def _painted_map() -> bytes:
    """Two painted lands, tan and green, with a range, an ice cap and a
    meadow, on a blue sea with a little paper grain."""
    image = Image.new('RGB', (1024, 512), (60, 110, 170))
    draw = ImageDraw.Draw(image)
    draw.ellipse((120, 120, 470, 400), fill=(222, 200, 150))
    draw.ellipse((560, 100, 900, 380), fill=(70, 140, 70))
    draw.ellipse((200, 160, 300, 240), fill=(120, 96, 78))
    draw.ellipse((640, 140, 720, 200), fill=(236, 244, 250))
    draw.ellipse((330, 260, 430, 350), fill=(150, 186, 88))
    grain = np.random.default_rng(2).integers(-12, 12, (512, 1024, 1))
    pixels = np.clip(np.asarray(image).astype(int) + grain, 0, 255).astype(np.uint8)
    return _png(Image.fromarray(pixels))


def _settled(page) -> None:
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")


def _reread(page, action):
    with page.expect_response('**/api/import-workshop/inspect', timeout=90_000) as response:
        action()
    _settled(page)
    return response.value.json()


def test_clear_a_scatter_undo_it_and_name_a_colour(atlas_page):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    first = _reread(page, lambda: page.locator('#terrain-heightfield-file').set_input_files(
        {'name': 'scatter.png', 'mimeType': 'image/png', 'buffer': _scattered_map()}))
    assert first['after']['landmasses'] > 150
    assert not page.locator('[data-import-undo]').count()

    cleared = _reread(page, lambda: page.locator('[data-import-clear-scatter]').click())
    assert cleared['after']['landmasses'] < 10
    assert not page.locator('[data-import-clear-scatter]').count()

    undone = _reread(page, lambda: page.locator('[data-import-undo]').click())
    assert undone['after']['landmasses'] == first['after']['landmasses']

    # A painted map: a click on the green land offers the classes for
    # green, and the author's answer travels with the next reading.
    _reread(page, lambda: page.locator('#terrain-heightfield-file').set_input_files(
        {'name': 'painted.png', 'mimeType': 'image/png', 'buffer': _painted_map()}))
    figure = page.locator('[data-import-pick-figure]').first
    figure.scroll_into_view_if_needed()
    box = figure.bounding_box()
    page.mouse.click(box['x'] + box['width'] * 730 / 1024, box['y'] + box['height'] * 240 / 512)
    picker = page.locator('[data-import-colour-pick]').first
    picker.wait_for(state='visible')
    with page.expect_request('**/api/import-workshop/inspect') as request:
        picker.locator('[data-import-pick-class="wetland"]').click()
    legend = request.value.post_data_json['legend']
    assert any(row['class'] == 'wetland' for row in legend)
    # A row names its colour, so it survives the clusters renumbering.
    assert all(row.get('hex', '').startswith('#') for row in legend)
    _settled(page)
    assert page.locator('.import-legend-row.is-set').count() >= 1


def test_naming_the_dark_ocean_water_moves_the_coastline(atlas_page):
    """A tester's open ocean was painted near black beyond a teal coastal
    sea; read as a continent, it stayed one after they named the colour
    Water. Naming it now moves the coastline the review shows."""
    from tests.test_import_author_water import _ocean_map
    rgb, _land, _ocean, _lake = _ocean_map()
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    first = _reread(page, lambda: page.locator('#terrain-heightfield-file').set_input_files(
        {'name': 'dark-ocean.png', 'mimeType': 'image/png', 'buffer': _png(Image.fromarray(rgb))}))
    assert first['after']['land_share'] > 0.5
    figure = page.locator('[data-import-pick-figure]').first
    figure.scroll_into_view_if_needed()
    box = figure.bounding_box()
    # The open ocean between the four landmasses.
    page.mouse.click(box['x'] + box['width'] * 250 / 512, box['y'] + box['height'] * 140 / 256)
    picker = page.locator('[data-import-colour-pick]').first
    picker.wait_for(state='visible')
    with page.expect_response('**/api/import-workshop/inspect', timeout=90_000) as response:
        with page.expect_request('**/api/import-workshop/inspect') as request:
            picker.locator('[data-import-pick-class="water"]').click()
    _settled(page)
    legend = request.value.post_data_json['legend']
    assert [row['class'] for row in legend] == ['water'] and legend[0]['hex'].startswith('#')
    named = response.value.json()
    assert named['after']['land_share'] < 0.32
    assert named['after']['landmasses'] <= 6
