"""Islands from an SVG drawing (tester request, Delta V15).

"Still a svg import to add islands would be nice." This journey picks Add
island › From an SVG file, chooses a drawing with two islands in one path
(and a lake inside the first), a circle, an open line, a speck and a script,
reads what the panel says it found, clicks open sea to place it at the typed
size, and drags a second copy out to size and turn it: every closed shape is
one drawn island, the lake, the line and the speck are left out, and nothing
in the file runs.
"""
import json
import math
from pathlib import Path

import pytest

from test_built_island_flow import _hide_controls, _on_map, _open_sea, _screen, _show_controls
from test_crisp_island_flow import _fresh_world
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

DRAWING = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100" width="200" height="100">
  <script>window.__svgIslandRan = true;</script>
  <g transform="translate(10 10)">
    <path d="M0 0 L60 0 L60 60 L0 60 Z M20 20 L40 20 L40 40 L20 40 Z
             M100 0 C130 0 140 30 120 60 L90 50 Z" fill="#000"/>
  </g>
  <circle cx="175" cy="50" r="18" onload="window.__svgIslandRan = true"/>
  <polyline points="0,95 200,95" fill="none" stroke="#000"/>
  <rect x="190" y="2" width="1" height="1"/>
</svg>
"""


@pytest.mark.viewports('desktop', reason='the drawing and its placement are the point; the Sculptor layout is covered elsewhere')
def test_an_svg_drawing_becomes_islands_placed_by_a_click_or_a_drag(atlas_page, tmp_path):
    page = atlas_page.page
    world_dir = _fresh_world()
    sea = _open_sea(world_dir)
    atlas_page.reload()
    page.get_by_role("button", name="Open Crisp Island Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()

    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("land")
    page.wait_for_function("window.mapEditor.live?.ready === true", timeout=120_000)
    page.locator("#editor-island-shape").select_option("svg")
    controls = page.locator('[data-sculpt-control="island-svg"]')
    controls.wait_for(state="visible")
    assert page.locator('[data-sculpt-control="irregularity"]').is_hidden()

    drawing = tmp_path / "archipelago.svg"
    drawing.write_text(DRAWING, encoding="utf-8")
    page.locator("#editor-island-svg-file").set_input_files(str(drawing))
    status = page.locator("#editor-island-svg-status")
    status.filter(has_text="archipelago.svg: 3 islands").wait_for(timeout=15_000)
    said = status.inner_text()
    for left_out in ("1 shape inside another", "1 open line", "1 speck"):
        assert left_out in said, said
    assert page.evaluate("window.__svgIslandRan === undefined")
    # The measuring copy is gone once read.
    assert page.evaluate("document.querySelectorAll('circle[cx=\"175\"]').length") == 0

    # A click places the drawing at the typed size, north up.
    page.locator("#editor-island-svg-size").fill("600")
    page.locator("#editor-island-svg-turn").fill("0")
    _hide_controls(page)
    centre = _screen(page, sea["lat"], sea["lon"])
    _on_map(page, centre)
    page.mouse.click(*centre)
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 3")
    records = page.evaluate("window.mapEditor.pendingEdits.elevation_nudges")
    assert all(row["mode"] == "island" and row["shape"] == "polygon" for row in records)
    assert all(3 <= len(row["polygon"]) <= 180 for row in records)
    # The square came first (the largest), its corners straight from the drawing.
    square = records[0]["polygon"]
    assert 4 <= len(square) <= 8, square
    radius = float(json.loads((world_dir / "world_config.json").read_text()).get("radius_km") or 6100.0)
    km = math.pi * radius / 180.0
    lats = [p["lat"] for p in square]
    # 60 of the drawing's 190 units across is 600 * 60 / 190 km tall on the ground.
    assert abs((max(lats) - min(lats)) * km - 600 * 60 / 190) < 12, square
    # North up: the circle (drawn on the right) lies east of the square.
    assert records[2]["lon"] > records[0]["lon"]
    page.wait_for_function(
        "([lat, lon]) => window.mapEditor.live.heightAt(lat, lon) > 0",
        arg=[records[1]["lat"], records[1]["lon"]])

    # A drag sizes the drawing to the pointer and turns it; the panel keeps it.
    frame_width = page.evaluate("""() => AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'), AtlasEditorBridge.currentGeoFrame()).width""")
    reach = max(30.0, frame_width * 0.04)
    start = (centre[0], centre[1] + reach * 3)
    _on_map(page, start)
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + reach * 0.5, start[1], steps=3)
    page.mouse.move(start[0] + reach, start[1], steps=3)
    page.mouse.up()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 6")
    assert page.locator("#editor-island-svg-turn").input_value() == "90"
    assert int(page.locator("#editor-island-svg-size").input_value()) != 600
    artifact = Path("out/test-artifacts/svg-islands")
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / f"svg-islands-{atlas_page.viewport['name']}.png"))
    _show_controls(page)
    controls.screenshot(path=str(artifact / f"svg-islands-controls-{atlas_page.viewport['name']}.png"))
