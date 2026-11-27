"""Two deserts, one white and one black (tester request, 2026-09-28).

"one of my deserts is made of white sand, and the other is black volcanic
sand i want to be able to tell the program thats what i want". This builds
seed 991 at Sketch, describes one region as a white gypsum sand desert and
another as a black volcanic sand desert through the Sculptor's own dialogs,
rebuilds, and reads back what the world made of them: both colours on the
map, and the ground temperatures in the cell inspector.
"""
import dataclasses
from pathlib import Path

import pytest

from biome_places import two_deserts
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_sand_journey"
# The two deserts are read from the built world (biome_places), not
# hard-coded: moving continents (A-29) shifted seed 991's deserts.


def _build_world():
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=991, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=991,
                        name="Sand Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _describe(page, where, text):
    """Draw a circle and describe it, through the region dialogs."""
    # Not awaited: the prompt resolves only when its dialogs are answered.
    page.evaluate("""where => { window.mapEditor.promptDescribedRegion(
        {shape: 'circle', lat: where.lat, lon: where.lon, radius_km: 550}); }""", where)
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    assert "What is here?" in page.locator("#text-input-title").inner_text()
    assert page.locator("#text-input-modal").get_by_role("button", name="black volcanic sand", exact=True).is_visible()
    page.locator("#text-input-textarea").fill(text)
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "document.getElementById('text-input-title').textContent === 'Name this region'")
    reading = page.locator("#text-input-description").inner_text()
    page.locator("#text-input-submit").click()
    page.locator("#text-input-modal").wait_for(state="hidden")
    return reading


def _ground(page, where):
    page.evaluate("([lat, lon]) => inspectMapCell(lat, lon)", [where["lat"], where["lon"]])
    page.locator("#cell-inspector").wait_for(state="visible")
    climate = page.locator("#cell-section-climate")
    climate.get_by_text("Ground at midday in summer", exact=True).wait_for()
    return climate.inner_text()


@pytest.mark.viewports('desktop', reason='one real rebuild is the point; the dialogs are covered elsewhere')
def test_a_white_and_a_black_sand_desert_are_read_built_drawn_and_inspected(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    WHITE, BLACK = two_deserts(world_dir)
    atlas_page.reload()
    card = page.get_by_role("button", name="Open Sand Journey", exact=True)
    card.wait_for(state="visible")
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('Sand Journey')")

    # Before: an ordinary desert, and the inspector says so.
    before = _ground(page, WHITE)
    assert "Desert ground" in before and "White gypsum sand" not in before

    raise_sculptor(page)
    white = _describe(page, WHITE, "white gypsum sand desert")
    assert "white gypsum sand" in white and "throws back over half the sunlight" in white
    assert "Kept as written" not in white
    black = _describe(page, BLACK, "black volcanic sand desert")
    assert "black volcanic sand" in black and "hottest of any desert" in black
    assert page.evaluate("window.mapEditor.pendingEdits.region_briefs.length") == 2

    plate_before = page.evaluate("document.getElementById('active-map-img').src")
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    assert page.locator("#text-input-eyebrow").inner_text() == "Rebuild review"
    with page.expect_response("**/resimulate") as started:
        page.locator("#text-input-submit").click()
    assert started.value.ok
    # Done when the server has folded the batch into the world's edits.
    page.wait_for_function(
        "window.mapEditor.pendingEdits.region_briefs.length === 0", timeout=300_000)
    page.locator("#btn-view-generated-world").click()
    page.wait_for_function(
        "src => document.getElementById('active-map-img').src !== src", arg=plate_before)

    # The world keeps what the ground is made of, only where it was said.
    import numpy as np
    from world.desert_ground import MATERIAL_INDEX
    with np.load(world_dir / "world_data.npz") as saved:
        surface = saved["ground_surface"]
    height, width = surface.shape

    def cell(where):
        return (int((90 - where["lat"]) / 180 * height),
                int((where["lon"] + 180) / 360 * width))

    assert surface[cell(WHITE)] == MATERIAL_INDEX["gypsum"]
    assert surface[cell(BLACK)] == MATERIAL_INDEX["basalt"]

    # Both colours on the map the studio draws: the same drawing the plate
    # shows (its view, scale and look), unwarped from the world's projection
    # so a latitude and longitude name a pixel.
    colours = page.evaluate("""async ([white, black]) => {
      const shown = new URL(document.getElementById('active-map-img').src);
      shown.searchParams.set('projection', 'equirectangular');
      shown.searchParams.set('fresh', String(Date.now()));
      const image = new Image();
      image.src = shown.toString();
      await image.decode();
      const canvas = document.createElement('canvas');
      canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
      const context = canvas.getContext('2d');
      context.drawImage(image, 0, 0);
      // The median of a small patch, not one pixel: the relief's hill
      // shading lights a single pixel on a sunward slope.
      const at = where => {
        const x = Math.floor((where.lon + 180) / 360 * canvas.width) - 4;
        const y = Math.floor((90 - where.lat) / 180 * canvas.height) - 4;
        const data = context.getImageData(x, y, 9, 9).data;
        return [0, 1, 2].map(channel => {
          const values = [];
          for (let i = channel; i < data.length; i += 4) values.push(data[i]);
          values.sort((a, b) => a - b);
          return values[values.length >> 1];
        });
      };
      return {white: at(white), black: at(black),
              relief: shown.pathname.endsWith('/01_relief.png')
                || shown.searchParams.get('view') === 'relief'};
    }""", [WHITE, BLACK])
    assert colours["relief"], colours
    brightness = {name: sum(colours[name]) / 3 for name in ("white", "black")}
    assert brightness["white"] > 190, colours
    # Black sand (58, 55, 56) is blended into the relief, so its shade depends
    # on the ground under it; what must hold is that it reads dark and far
    # darker than the white.
    assert brightness["black"] < 110, colours
    assert brightness["white"] - brightness["black"] > 100, colours

    # And the ground temperatures in the inspector.
    white_reading = _ground(page, WHITE)
    assert "White gypsum sand" in white_reading
    assert "ordinary desert ground here" in white_reading
    assert "walkable at midday" in white_reading
    black_reading = _ground(page, BLACK)
    assert "Black volcanic sand" in black_reading
    assert "Ground before dawn in summer" in black_reading
    artifact = Path("out/test-artifacts/desert-sand")
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / "black-sand-inspector.png"))
    page.locator("#map-container").screenshot(path=str(artifact / "two-deserts-map.png"))
