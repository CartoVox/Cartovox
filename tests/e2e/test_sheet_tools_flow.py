"""Tools on sheets and their own closer maps."""
import re
import shutil
from pathlib import Path

import pytest
from map_shell import GRID, open_world_export_formats, press
from playwright.sync_api import expect

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.viewports("desktop", "minimum", reason="Whole and closer map tools at both toolbar widths"),
]


def _sheet(kind):
    from world import continent_generation, continents, ringworld, torus_world
    from world.config import PlanetConfig
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.planar_grid import measuring
    from world.flat_closer import sheet_for

    world = worlds_root() / f"world_tools_{kind}"
    options = dict(world_shape="flat", flat_width_km=6000, flat_height_km=3000)
    if kind == "torus":
        options = torus_world.settings({})
    elif kind == "ring":
        options = ringworld.settings({"flat_width_km": 6000, "flat_height_km": 3000, "ring_rim_height_m": 0})
    build(PlanetConfig(**options, width=180, height=90, seed=11, out_dir=str(world)))
    ensure_manifest(str(world), world_id=world.name, name=kind, seed=11, project_status="completed")
    record_revision(str(world), kind="generate", label=kind,
                    resolved_config=read_json(str(world / "world_config.json"), {}))
    number = None
    if kind != "torus":
        with measuring(sheet_for(str(world))):
            rows = continents.list_continents(str(world))["continents"]
            number = rows[0]["number"]
            continent_generation.generate(str(world), number, workers=1)
    rebuild_index()
    return world.name, number


def _open(atlas_page, world_id):
    atlas_page.reload()
    page = atlas_page.page
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
    page.wait_for_function("id => state.activeWorldId === id && window.AtlasFlatSheet", arg=world_id)
    atlas_page.wait_for_map_ready()


def _check_world_ink(page, card):
    """Isolate the visible overlay, including the viewport's own ruling.
    Compare with plain canvas, ignoring only pixels touched by the image."""
    from io import BytesIO
    from PIL import Image, ImageChops

    # The previous terrain download's status can expire between frames.
    # Keep that fixed notification out of both images of the grid.
    hide = "#interaction-notices, #map-viewport * { visibility: hidden !important }"
    ink = "#map-viewport :is(.map-grid-overlay, .map-grid-overlay *, .map-grid-label) { visibility: visible !important }"
    plain = "#map-viewport { background-image: none !important }"

    def shot(style):
        return Image.open(BytesIO(page.screenshot(style=hide + style, scale="css"))).convert("RGB")

    for mode in ("square", "hex"):
        if mode == "hex":
            card.locator(".map-grid-mode:visible").click()
        for zoom, pan in [(1, 0), (0.75, -9), (1.6, 47)]:
            page.evaluate("""([zoom, pan]) => {
              state.mapZoom = zoom;
              state.mapPan = {x: -pan, y: pan};
              updateMapTransform();
            }""", [zoom, pan])
            page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
            box, plate = page.evaluate("""() => {
              const img = document.getElementById('active-map-img');
              const b = img.getBoundingClientRect();
              const k = Math.min(b.width / img.naturalWidth, b.height / img.naturalHeight);
              const x = (b.width - k * img.naturalWidth) / 2, y = (b.height - k * img.naturalHeight) / 2;
              const v = document.getElementById('map-viewport').getBoundingClientRect();
              return [[Math.ceil(v.left)+1, Math.ceil(v.top)+1, Math.floor(v.right)-1, Math.floor(v.bottom)-1],
                      [Math.floor(b.left+x), Math.floor(b.top+y), Math.ceil(b.right-x), Math.ceil(b.bottom-y)]];
            }""")
            if mode == "square":
                labels = page.locator(".map-grid-label:visible").evaluate_all("""nodes => nodes.map(node => {
                  const r = node.getBoundingClientRect();
                  return [r.left, r.top, r.right, r.bottom];
                })""")
                assert labels and all(x >= plate[0] and y >= plate[1] and r <= plate[2] and b <= plate[3]
                                      for x, y, r, b in labels), (zoom, plate, labels)
            pixels = ImageChops.difference(shot(ink), shot(plain))
            assert pixels.crop(box).getbbox(), (mode, zoom, "empty grid")
            pixels.paste((0, 0, 0), tuple(plate))
            assert pixels.crop(box).getbbox() is None, (mode, zoom, plate, pixels.crop(box).getbbox())
    card.locator(".map-grid-mode:visible").click()


def _check_closer_ink(page):
    """Switch the two grids over the same ground and settled camera."""
    for zoom in (1, 1.35):
        result = page.evaluate("""async factor => {
          const viewer = AtlasContinentMaps.instance;
          const canvas = document.getElementById('continent-canvas');
          const stage = document.getElementById('continent-stage');
          viewer.zoomBy(factor, 12, 12);
          const pixels = async mode => {
            viewer.setGridMode(mode);
            if (mode === 'hex') {
              const width = document.getElementById('continent-hex-width');
              width.value = '150';
              width.dispatchEvent(new Event('change'));
            }
            const started = performance.now();
            do {
              if (performance.now() - started > 30000) throw Error("Grid did not settle");
              await new Promise(resolve => requestAnimationFrame(resolve));
            } while (stage.getAttribute('aria-busy') === 'true' || stage.dataset.gridMode !== mode);
            if (!Number(stage.dataset.gridLines)) throw Error('Empty ' + mode + ' grid');
            return new Uint32Array(canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.buffer);
          };
          const hex = await pixels('hex'), square = await pixels('square');
          const {width, height, clientWidth: w, clientHeight: h} = canvas;
          const {cx, cy, scale, frame} = viewer.camera();
          const x = (w/2 - cx*scale) * width/w, y = (h/2 - cy*scale) * height/h;
          const right = x + frame.width*scale*width/w, bottom = y + frame.height*scale*height/h;
          let inside = 0, outside = 0;
          for (let i = 0; i < hex.length; i++) {
            if (hex[i] === square[i]) continue;
            const a = i % width, b = Math.floor(i / width);
            if (a + 1 <= x || b + 1 <= y || a >= right || b >= bottom) outside++;
            else inside++;
          }
          return {inside, outside};
        }""", zoom)
        assert result["inside"] > 0 and result["outside"] == 0, (zoom, result)


def _check_reasons(page, destination="World map", own_climate=False):
    page.locator("#map-tools-menu > summary").click()
    for button, word in [("#btn-director-audit", "plates"), ("#btn-climate-lab", "climate")]:
        control = page.locator(button)
        if own_climate and word == "climate":
            # A region world's climate is changed from its own map
            # (test_region_climate_flow.py).
            expect(control).to_be_enabled()
            continue
        expect(control).to_be_disabled()
        for attr in ("data-tip", "data-disabled-reason", "aria-description"):
            expect(control).to_have_attribute(attr, re.compile(destination + ".*" + word))
    page.locator("#map-tools-menu > summary").click()


@pytest.fixture(scope="module")
def region_snapshot(tmp_path_factory):
    # Keep the expensive settled region outside the per-journey library.
    return tmp_path_factory.mktemp("tool-region") / "home"


def test_region_tools_explain_the_host_planet(atlas_page, tmp_path, region_snapshot):
    from test_region_world_lifecycle_flow import WORLD_ID, _on_its_region, _region_world
    from world.manager import rebuild_index
    from world.paths import worlds_root

    if region_snapshot.exists():
        world = Path(worlds_root()) / WORLD_ID
        shutil.copytree(region_snapshot, world)
        rebuild_index()
    else:
        world = _region_world()
        shutil.copytree(world, region_snapshot)
    page = atlas_page.page
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world.name}"]').click()
    _on_its_region(page, world.name)
    _check_reasons(page, "Show the planet", own_climate=True)
    page.locator("#map-tools-menu > summary").click()
    page.screenshot(path=str(tmp_path / "region.png"))


def test_torus_sky_reads_its_sun(atlas_page, tmp_path):
    page = atlas_page.page
    world_id, _ = _sheet("torus")
    _open(atlas_page, world_id)
    with page.expect_response(lambda r: "/observatory?" in r.url) as reading:
        atlas_page.open_world_tool("#btn-day-night")
    assert reading.value.ok, reading.value.text()[:200]
    expect(page.locator("#sky-report")).to_contain_text("Sun altitude")
    expect(page.locator("#sky-limits")).to_contain_text("doughnut")
    page.screenshot(path=str(tmp_path / "sky.png"))


@pytest.mark.parametrize("kind", ["ring", "flat"])
def test_sheet_tools(atlas_page, tmp_path, kind):
    page = atlas_page.page
    world_id, number = _sheet(kind)
    _open(atlas_page, world_id)
    open_world_export_formats(page)
    for selector in ("#btn-dl-planet-turntable", '[data-export-format="btn-dl-planet-turntable"]'):
        expect(page.locator(selector)).to_be_hidden()
    page.locator("#btn-export-dropdown").click()
    page.locator("#btn-export-dropdown").click()
    rebuild = page.locator('[data-export-format="btn-dl-rebuild-map"]')
    page.locator('#export-intent-backup').click()
    expect(rebuild).to_contain_text("terrain only")
    expect(rebuild).to_have_attribute("data-tip", re.compile("only the terrain"))
    with page.expect_download() as result:
        rebuild.click()
    assert result.value.suggested_filename.endswith(".npz")
    import numpy as np
    with np.load(result.value.path()) as data:
        assert "authored_land" in data and "elevation" in data

    press(page, GRID)
    card = page.locator("#map-viewport .map-grid-card:not(.continent-grid):visible").first
    select = card.locator(".map-grid-pick").first
    expect(select).to_be_visible()
    labels = page.locator(".map-grid-label:visible")
    expect(labels.first).to_contain_text("km")
    texts = labels.all_text_contents()
    assert any(text.startswith("X ") for text in texts)
    assert any(text.startswith("Y ") for text in texts)
    assert "°" not in "".join(texts)
    assert "°" not in select.text_content()
    overlay = page.locator(".map-grid-overlay").first
    old = overlay.inner_html()
    select.select_option("200")
    assert overlay.inner_html() != old
    page.screenshot(path=str(tmp_path / "grid.png"))
    _check_world_ink(page, card)
    page.evaluate("atlasAppSettings.set({appearance: {units: 'imperial'}})")
    expect(labels.first).to_contain_text("mi")
    expect(select.locator("option:checked")).to_contain_text("mi")
    _open(atlas_page, world_id)
    expect(select).to_have_value("200")
    expect(labels.first).to_contain_text("mi")
    card.locator(".map-grid-off").click()
    page.locator("#map-view-menu > summary").click()
    looks = page.locator('[data-look-gallery-for="map-style-select"]')
    if looks.is_disabled():
        expect(looks).to_have_attribute("data-disabled-reason", re.compile("no alternative looks"))
    if kind == "ring":
        expect(page.locator("#ringworld-loop-control")).to_be_visible()
        expect(page.locator("#ringworld-folded-view")).to_be_visible()
    page.locator("#map-view-menu > summary").click()
    page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    stage = page.locator("#continent-stage")
    expect(stage).to_have_attribute("aria-busy", "false", timeout=60000)
    _check_reasons(page)
    page.locator("#map-view-menu > summary").click()
    expect(page.locator("#ringworld-loop-control")).to_be_hidden()
    expect(page.locator("#ringworld-folded-view")).to_be_hidden()
    page.locator("#map-view-menu > summary").click()
    press(page, GRID)
    picked = page.locator("#continent-grid-size")
    expect(picked.locator("option:checked")).to_contain_text("mi")
    expect(stage).to_have_attribute("data-grid-lines", re.compile("[1-9]"))
    assert "°" not in picked.text_content()
    page.screenshot(path=str(tmp_path / "closer.png"))
    _check_closer_ink(page)
    # A close sheet keeps its own spacing independently of the world grid.
    step = "200" if picked.input_value() != "200" else "500"
    picked.select_option(step)
    expect(stage).to_have_attribute("data-grid-step", step)
    _open(atlas_page, world_id)
    page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    expect(stage).to_have_attribute("aria-busy", "false", timeout=60000)
    expect(picked).to_have_value(step)
    expect(stage).to_have_attribute("data-grid-step", step)
    page.locator("#map-tools-menu > summary").click()
    expect(page.locator("#btn-flat-explore3d")).to_be_hidden()
    page.locator("#continent-explore-3d").click()
    expect(page.locator("#flythrough-dialog")).to_have_attribute("data-ready", "true", timeout=60000)
    page.screenshot(path=str(tmp_path / "explore.png"))


def test_spinning_globe_header(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-planet-turntable").click()
    title = page.locator("#globe-turntable .continent-panel-head")
    expect(title).to_be_visible()
    page.screenshot(path=str(tmp_path / "turntable.png"))
    rail = page.locator(".world-task-rail").bounding_box()
    assert title.bounding_box()["y"] >= rail["y"] + rail["height"] - 1
    page.locator("#globe-turntable [data-turntable-close]").click()
    expect(title).to_be_hidden()
