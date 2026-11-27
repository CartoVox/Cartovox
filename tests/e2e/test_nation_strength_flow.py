"""A new nation's claim, previewed before it is founded (tester request, Delta V11).

"It would be cool if you could apply some parameters to a new nation that you
add ... 'strength' ... 'naval strength' ... 'stopping expansion' at natural
borders. A preview of the new nation before generating, just to see the
claimed territory depending on the parameter set."

This builds seed 991 at Sketch and, on the saved world, opens Nations, clicks
where a new nation's capital stands, and reads the preview the panel grows
on the map at once; moving the strength slider grows it again, larger; and
the nation is added to the roster with the strength it was given. Nothing
is rebuilt. The owner then asked for the sliders on the generated nations
and in Create's roster too: a generated nation's are previewed the same way
and kept on its realm, not the roster, with an Undo; Create's roster sets
them before there is a world.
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


def _open_nations(atlas_page):
    page = atlas_page.page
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
    return page


@pytest.mark.viewports('desktop', reason="the sliders and the map preview are the point; the panel's text is checked at every size elsewhere")
def test_a_generated_nations_claim_is_previewed_kept_on_the_realm_and_undone(atlas_page):
    """The owner asked for the sliders on generated nations too. Selecting a
    generated nation shows them; moving strength previews more ground; Keep
    saves it on the realm (lore_overrides realm_powers), not on the roster;
    the nation waits for the rebuild of the peoples; Undo puts it back."""
    world_dir = _build_world()
    base = atlas_page.server.url.rstrip("/")
    listing = json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/nations").read())
    generated = next(row for row in listing["nations"]
                     if row["founding"] and row["origin"] == "generated")
    value, key = generated["value"], generated["key"]
    roster_before = (world_dir / "nation_brief.json").read_bytes() if (
        world_dir / "nation_brief.json").exists() else None
    page = _open_nations(atlas_page)

    with page.expect_response(_is_preview, timeout=30_000) as first:
        page.locator(f'.nations-row-main[data-nation="{value}"]').click()
        page.evaluate("""() => {
          const input = document.getElementById('nations-power-row-strength');
          input.value = '1';
          input.dispatchEvent(new Event('input', {bubbles: true}));
        }""")
    plain = _preview(first.value)
    for name in ("strength", "naval_reach", "natural_borders"):
        assert page.locator(f"#nations-power-row-{name}").is_visible()
    with page.expect_response(_is_preview, timeout=30_000) as second:
        page.evaluate("""() => {
          const input = document.getElementById('nations-power-row-strength');
          input.value = '3';
          input.dispatchEvent(new Event('input', {bubbles: true}));
        }""")
    strong = _preview(second.value)
    assert strong["shares"].get(str(value), 0) > plain["shares"].get(str(value), 0)
    body = second.value.request.post_data_json
    assert body["powers"] == {key: {"strength": 3, "naval_reach": 1, "natural_borders": 1}}
    page.locator("#nations-preview-note").filter(has_text="Preview:").wait_for(timeout=15_000)

    # Kept on the realm, for the rebuild of the peoples; the roster untouched.
    with page.expect_response(lambda r: "/nation-powers" in r.url, timeout=30_000) as saved:
        page.locator('[data-nations-action="save-powers"]').click()
    assert saved.value.ok
    lore = json.loads((world_dir / "lore_overrides.json").read_text())
    assert lore["realm_powers"] == {key: {"strength": 3.0, "naval_reach": 1.0, "natural_borders": 1.0}}
    roster_after = (world_dir / "nation_brief.json").read_bytes() if (
        world_dir / "nation_brief.json").exists() else None
    assert roster_after == roster_before
    waiting = page.locator(".nations-staged li").filter(has_text=f"Grow {generated['name']} with its new claim")
    waiting.wait_for(timeout=15_000)

    # Undo returns it to the values it was built with, and nothing waits.
    with page.expect_response(lambda r: "/nation-powers" in r.url, timeout=30_000):
        waiting.locator('[data-nations-action="undo-powers"]').click()
    waiting.wait_for(state="detached", timeout=15_000)
    assert json.loads((world_dir / "lore_overrides.json").read_text())["realm_powers"] == {}


def test_the_create_roster_sets_a_realms_claim_with_the_panels_sliders(atlas_page):
    """Create's realm roster carries the same three sliders, with a line on
    what each does in place of a preview; the values go out with the roster
    and come back after a reload."""
    from tests.e2e.test_v082_flow import open_create
    page = open_create(atlas_page)
    page.locator('#brief-tab-peoples').click()
    page.locator('#nation-brief-panel').evaluate('el => el.open = true')
    page.locator('#btn-add-realm').click()
    row = page.locator('.nation-realm').last
    row.locator('[data-realm-field=name]').fill('Stormhold')
    for name, label in (("strength", "Strength"), ("naval_reach", "Naval reach"),
                        ("natural_borders", "Natural borders")):
        slider = row.locator(f'input[data-realm-field="{name}"]')
        assert slider.is_visible() and slider.get_attribute("step") == "0.25"
        assert label in row.locator(f'label[for$="-{name}"]').inner_text()
    strength = row.locator('[data-realm-field="strength"]')
    for theme in ("dark", "light"):
        atlas_page.set_theme(theme)
        strength.focus()
        strength.press("Shift+Tab")
        page.keyboard.press("Tab")
        assert strength.evaluate("el => el === document.activeElement")
        assert strength.evaluate("el => getComputedStyle(el).outlineStyle") == "solid"
    assert "At 0 it claims nothing overseas." in row.inner_text()
    for name, value in (("strength", "2.5"), ("naval_reach", "0")):
        row.locator(f'input[data-realm-field="{name}"]').evaluate("""(input, value) => {
          input.value = value;
          input.dispatchEvent(new Event('input', {bubbles: true}));
          input.dispatchEvent(new Event('change', {bubbles: true}));
        }""", value)
    assert row.locator('label[for$="-strength"] output').inner_text() == "×2.5"
    assert row.locator('label[for$="-naval_reach"] output').inner_text() == "none"
    realm = page.evaluate('nationBriefDomain.payload().realms.at(-1)')
    assert (realm["strength"], realm["naval_reach"]) == (2.5, 0)
    assert "natural_borders" not in realm
    atlas_page.reload()
    page = open_create(atlas_page)
    page.locator('#brief-tab-peoples').click()
    page.locator('#nation-brief-panel').evaluate('el => el.open = true')
    realm = page.evaluate('nationBriefDomain.payload().realms.at(-1)')
    assert (realm["name"], realm["strength"], realm["naval_reach"]) == ("Stormhold", 2.5, 0)
    row = page.locator('.nation-realm').last
    assert row.locator('input[data-realm-field="strength"]').input_value() == "2.5"
