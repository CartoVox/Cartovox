"""A new nation's claim, previewed before it is founded (tester request, Delta V11).

"It would be cool if you could apply some parameters to a new nation that you
add ... 'strength' ... 'naval strength' ... 'stopping expansion' at natural
borders. A preview of the new nation before generating, just to see the
claimed territory depending on the parameter set."

This builds seed 991 at Sketch and, on the saved world, opens Nations, clicks
where a new nation's capital stands, and reads the preview the panel grows
on the map at once; moving the strength slider grows it again, larger; and
the nation is added to the roster with the strength it was given. Nothing
is rebuilt.
"""
import dataclasses
import json
import struct
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import pytest

from e2e.test_nations_flow import _cell, _find_in_view, _km

pytestmark = pytest.mark.e2e

WORLD_ID = "world_nation_strength_journey"


def _build_world():
    from generate import build_world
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
                        name="Nation Strength Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _preview(response):
    """What a preview response measured (world/nation_preview.payload)."""
    assert response.ok, response.text()
    body = response.body()
    length = struct.unpack("<I", body[4:8])[0]
    return json.loads(body[8:8 + length])["preview"]


def _is_preview(response):
    return "/nations/preview" in response.url and response.request.method == "POST"


@pytest.mark.viewports('desktop', reason="the map click and the sliders are the point; the panel's text is checked at every size elsewhere")
def test_a_new_nations_claim_is_previewed_and_grows_with_its_strength(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    base = atlas_page.server.url.rstrip("/")
    listing = json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/nations").read())
    atlas_page.reload()
    page.get_by_role("button", name="Open Nation Strength Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("""() => {
      const image = document.getElementById('active-map-img');
      return image?.complete && image.naturalWidth && window.mapEditor && window.AtlasNations;
    }""", timeout=60_000)
    atlas_page.open_world_tool("#btn-nations")
    page.locator("#nations-panel").wait_for(state="visible")
    page.locator(".nations-row").first.wait_for(state="visible")

    # Open land far from every founding capital, in view.
    with np.load(world_dir / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
    height, width = land.shape
    capitals = [(row["capital"]["lat"], row["capital"]["lon"]) for row in listing["nations"]
                if row["founding"]]
    far = [_cell(row, col, height, width) for row, col in np.argwhere(land)[::3]]
    far = [place for place in far
           if min(_km(place, capital) for capital in capitals) > listing["capital_spacing_km"] + 200]
    spot = (_find_in_view(page, far) or [None])[0]
    assert spot, "no open land far enough from every capital is in view"

    # 1. Placing the capital previews the ground it would claim, at once.
    page.locator('.nations-tools [data-nations-action="add"]').click()
    with page.expect_response(_is_preview, timeout=30_000) as first:
        page.mouse.click(spot["x"], spot["y"])
    plain = _preview(first.value)
    new_value = plain["new_value"]
    assert new_value is not None and plain["approximate"]
    page.locator("#nations-preview-note").filter(has_text="Preview:").wait_for(timeout=15_000)
    for key in ("strength", "naval_reach", "natural_borders"):
        assert page.locator(f"#nations-power-new-{key}").is_visible()
    # The ground it claims is drawn as changed (215), its frontier solid (245).
    page.wait_for_function("""() => {
      const canvas = document.getElementById('nations-map-overlay');
      if (!canvas || canvas.classList.contains('hidden')) return false;
      const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
      let lit = 0; for (let i = 3; i < data.length; i += 4) if (data[i] === 215 || data[i] === 245) lit += 1;
      return lit > 0;
    }""", timeout=15_000)

    # 2. A stronger nation claims more, previewed again when the slider settles.
    with page.expect_response(_is_preview, timeout=30_000) as second:
        page.evaluate("""() => {
          const input = document.getElementById('nations-power-new-strength');
          input.value = '3';
          input.dispatchEvent(new Event('input', {bubbles: true}));
        }""")
    strong = _preview(second.value)
    assert strong["shares"].get(str(new_value), 0) > plain["shares"].get(str(new_value), 0)
    assert page.locator('label[for="nations-power-new-strength"] output').inner_text() == "×3"

    # 3. Added with the strength it was given; nothing is rebuilt.
    revision = json.loads((world_dir / "world.json").read_text()).get("active_revision")
    page.fill("#nations-new-name", "Stormhold")
    page.locator('[data-nations-action="save-new"]').click()
    page.locator(".nations-staged li").filter(has_text="Found Stormhold").wait_for(timeout=30_000)
    roster = json.loads((world_dir / "nation_brief.json").read_text())
    added = [row for row in roster["realms"] if row["name"] == "Stormhold"]
    assert added and added[0]["strength"] == 3.0 and added[0]["naval_reach"] == 1.0
    assert json.loads((world_dir / "world.json").read_text()).get("active_revision") == revision
