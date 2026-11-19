"""Edit and create nations from one panel (tester request, Delta V9).

"Not sure if this is already in, but if not, can we get a way to easily
edit/create nations on our maps? I'm finding it rather hard right now sadly."

This builds seed 991 at Sketch and, on the saved world, opens Nations from
the dock's Tools: every nation is listed; one is renamed and recoloured at
once (the colour reaches the realm map's key and drawing, with no rebuild);
a new nation is added by clicking where its capital stands; ground is painted
to another nation with the brush and previewed on the map as it is drawn;
and the one Apply rebuilds the peoples only. Afterwards the new nation is
founded, the painted ground is the nation's, and the terrain is the same
file member for member.
"""
import dataclasses
import hashlib
import json
import math
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

pytestmark = pytest.mark.e2e

WORLD_ID = "world_nations_journey"
GROUND = ("elevation", "temp_annual", "precip_annual", "biome_id", "land")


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
                        name="Nations Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _ground(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        return {name: hashlib.sha256(saved[name].tobytes()).hexdigest()
                for name in GROUND if name in saved.files}


def _find_in_view(page, places, count=1, timeout=30_000):
    """Up to ``count`` screen points of the places that are on the open map,
    uncovered by any panel, card or dock, once the map has finished drawing
    and at least one is; none when no place shows within ``timeout`` ms."""
    try:
        found = page.wait_for_function("""([places, count]) => {
          const img = document.getElementById('active-map-img');
          if (!(img?.complete && img.naturalWidth && !state.mapDetailPending)) return false;
          const rect = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
          const points = places.map(([lat, lon]) => {
            const point = AtlasMapGeometry.latLonToPoint(rect, lat, lon);
            if (!point || point.x < 0 || point.y < 0 || point.x > innerWidth || point.y > innerHeight) return null;
            const hit = document.elementFromPoint(point.x, point.y);
            if (hit && hit.closest('#map-container')) return point;
            window.__nationsCovered = [hit?.id || '', String(hit?.className?.baseVal ?? hit?.className ?? '')];
            return null;
          }).filter(Boolean).slice(0, count);
          return points.length ? points : false;
        }""", arg=[[list(place) for place in places], count], polling=250, timeout=timeout)
    except PlaywrightTimeoutError:
        return []
    return found.json_value()


def _cell(row, col, height, width):
    return 90 - (row + 0.5) * 180 / height, -180 + (col + 0.5) * 360 / width


def _km(a, b, radius=6371.0):
    p, q = math.radians(a[0]), math.radians(b[0])
    d = math.radians(b[1] - a[1])
    cos = math.sin(p) * math.sin(q) + math.cos(p) * math.cos(q) * math.cos(d)
    return math.acos(max(-1.0, min(1.0, cos))) * radius


@pytest.mark.viewports('desktop', reason="one real rebuild is the point; the panel's text is checked at every size elsewhere")
def test_nations_are_listed_renamed_recoloured_added_painted_and_applied(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    ground = _ground(world_dir)
    base = atlas_page.server.url.rstrip("/")
    listing = json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/nations").read())
    assert listing["price"]["starts_at"] == "peoples"
    atlas_page.reload()
    page.get_by_role("button", name="Open Nations Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("""() => {
      const image = document.getElementById('active-map-img');
      return image?.complete && image.naturalWidth && window.mapEditor && window.AtlasNations;
    }""", timeout=60_000)

    # 1. Every nation, from the dock's Tools.
    atlas_page.open_world_tool("#btn-nations")
    panel = page.locator("#nations-panel")
    panel.wait_for(state="visible")
    rows = page.locator(".nations-row")
    rows.first.wait_for(state="visible")
    assert rows.count() == len(listing["nations"])
    biggest = max(listing["nations"], key=lambda row: row["share"])
    first = page.locator(f'.nations-row-main[data-nation="{biggest["value"]}"]')
    assert biggest["name"] in first.inner_text()

    # 2. Renamed at once, everywhere.
    first.click()
    page.locator(f'[data-nations-action="rename"][data-nation="{biggest["value"]}"]').click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    page.locator("#text-input-value").fill("Ashmark")
    page.locator("#text-input-submit").click()
    page.locator(f'.nations-row-main[data-nation="{biggest["value"]}"]').filter(
        has_text="Ashmark").wait_for(timeout=30_000)
    # The row can show the new name before the rename's own status lands;
    # wait for it, or it can overwrite the colour's status below.
    page.locator("#nations-status").filter(has_text="now Ashmark everywhere").wait_for()
    summary = json.loads((world_dir / "world_summary.json").read_text())
    assert summary["names"]["realms"][biggest["key"]] == "Ashmark"

    # 3. Recoloured at once: the realm map's key and drawing follow.
    before = urlopen(f"{base}/api/worlds/{WORLD_ID}/dynamic-map?view=realms").read()
    if not page.locator(".nations-row-actions").is_visible():
        page.locator(f'.nations-row-main[data-nation="{biggest["value"]}"]').click()
    page.evaluate("""value => {
      const input = document.querySelector(`[data-nations-field="colour"][data-nation="${value}"]`);
      input.value = '#e01060';
      input.dispatchEvent(new Event('change', {bubbles: true}));
    }""", biggest["value"])
    page.locator("#nations-status").filter(has_text="new colour").wait_for()
    page.wait_for_function("""value => {
      const swatch = document.querySelector(`.nations-row-main[data-nation="${value}"] .nations-swatch`);
      return swatch && getComputedStyle(swatch).backgroundColor === 'rgb(224, 16, 96)';
    }""", arg=biggest["value"], timeout=15_000)
    catalog = json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/maps").read())
    realms_view = next(view for view in catalog["views"] if view["id"] == "realms")
    key = next(row for row in realms_view["dynamic"]["categories"]
               if row["key"] == f"realm_{biggest['value']}")
    assert key["color"] == "#e01060"
    after = urlopen(f"{base}/api/worlds/{WORLD_ID}/dynamic-map?view=realms").read()
    assert after != before
    overrides = json.loads((world_dir / "lore_overrides.json").read_text())
    assert any(fields.get("colour") == "#e01060" for fields in overrides["realms"].values())
    assert _ground(world_dir) == ground

    # 4. Add a nation by clicking where its capital stands: land, in view,
    #    and further from every founding capital than founding capitals stand.
    with np.load(world_dir / "world_data.npz") as saved:
        land = saved["land"].astype(bool)
        realm = saved["realm"]
    height, width = land.shape
    capitals = [(row["capital"]["lat"], row["capital"]["lon"]) for row in listing["nations"]
                if row["founding"]]
    far = [_cell(row, col, height, width) for row, col in np.argwhere(land)[::3]]
    far = [place for place in far
           if min(_km(place, capital) for capital in capitals) > listing["capital_spacing_km"] + 200]
    spot = (_find_in_view(page, far) or [None])[0]
    assert spot, ("no open land far enough from every capital is in view; covered by "
                  f"{page.evaluate('window.__nationsCovered')}")
    page.locator('.nations-tools [data-nations-action="add"]').click()
    page.mouse.click(spot["x"], spot["y"])
    page.locator("#nations-new-name").wait_for(state="visible")
    assert not page.locator(".nations-warning").is_visible()
    page.fill("#nations-new-name", "Emberhold")
    page.fill("#nations-new-capital", "Cinderfall")
    page.locator('[data-nations-action="save-new"]').click()
    page.locator(".nations-staged li").filter(has_text="Found Emberhold").wait_for(timeout=30_000)
    roster = json.loads((world_dir / "nation_brief.json").read_text())
    assert [(row["name"], row["capital"]) for row in roster["realms"]] == [("Emberhold", "Cinderfall")]

    # 5. Paint another nation's ground: previewed as it is drawn, then staged.
    stroke = []
    for giver in sorted(listing["nations"], key=lambda row: -row["cells"]):
        if giver["value"] == biggest["value"] or giver["capital"]["lat"] is None:
            continue
        seat = (giver["capital"]["lat"], giver["capital"]["lon"])
        places = [_cell(row, col, height, width)
                  for row, col in np.argwhere(land & (realm == giver["value"]))]
        places = [place for place in places if _km(place, seat) > 150]
        stroke = _find_in_view(page, places, 3, timeout=5_000)
        if stroke:
            break
    assert stroke, "no other nation's ground is in view"
    page.locator('.nations-tools [data-nations-action="paint"]').click()
    page.select_option("#nations-paint-target", str(biggest["value"]))
    page.mouse.move(stroke[0]["x"], stroke[0]["y"])
    page.mouse.down()
    for point in stroke[1:]:
        page.mouse.move(point["x"], point["y"], steps=4)
    tinted = page.evaluate("""() => {
      const canvas = document.getElementById('nations-map-overlay');
      if (!canvas || canvas.classList.contains('hidden')) return 0;
      const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
      // Changed ground is drawn at 215; the chosen nation at 140, its frontier at 245.
      let lit = 0; for (let i = 3; i < data.length; i += 4) if (data[i] === 215) lit += 1;
      return lit;
    }""")
    assert tinted > 0, "the stroke is not previewed while it is drawn"
    page.mouse.up()
    page.locator(".nations-staged li").filter(has_text="Give ground to Ashmark").wait_for(timeout=30_000)
    staged = page.evaluate("mapEditor.pendingEdits.feature_removals.map(row => [row.action, row.feature_changed_cells])")
    assert staged and staged[0][0] == "assign" and staged[0][1] > 0
    page.locator('.nations-paint [data-nations-action="cancel"]').click()

    # The realm and states maps were open before the rebuild, so their
    # class filters were kept from the old world (the tester: these layers
    # did not update after a rebuild until the app restarted).
    for shown in ("states", "realms"):
        page.evaluate("view => selectMapView(view)", shown)
        # Drawn before the next is asked for, so no request is cut short.
        page.wait_for_function("""view => {
          const img = document.getElementById('active-map-img');
          return state.dynamicMapFilters[`${state.activeWorldId}:${view}`]
            && img?.complete && img.naturalWidth && img.src.includes(`view=${view}`);
        }""", arg=shown, timeout=60_000)
    # The realm shapes overlay (every realm tinted by its stance toward a
    # chosen one) is read before the rebuild too, so it must be read again.
    page.evaluate("""() => {
      const select = document.getElementById('lore-overlay-relations');
      select.value = select.options[1].value;
      select.dispatchEvent(new Event('change', {bubbles: true}));
    }""")
    page.wait_for_function("""() => state.realmShapes?.worldId === state.activeWorldId
      && document.querySelectorAll('.lore-realm-tint').length > 0""", timeout=60_000)
    assert not page.evaluate("state.realmShapes.realms.some(shape => shape.name === 'Emberhold')")

    # 6. One Apply, one review, one rebuild of the peoples.
    apply = page.locator(".nations-apply-button")
    assert "Apply 2 changes: rebuild the peoples" in apply.inner_text()
    apply.click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=60_000)
    page.locator("#text-input-submit").click()
    page.wait_for_function("() => typeof state !== 'undefined' && !state.isGenerating", timeout=300_000)
    view = page.locator("#btn-view-generated-world")
    if view.is_visible():
        view.click()
    after_summary = json.loads((world_dir / "world_summary.json").read_text())
    # Each map draws every class of the rebuilt world: the new nation and
    # the provinces drawn again, none of the old world's keys.
    catalog = json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/maps").read())
    for shown in ("realms", "states"):
        keys = sorted(row["key"] for row in next(
            view for view in catalog["views"] if view["id"] == shown)["dynamic"]["categories"]
            if row.get("default", True) is not False)
        page.evaluate("view => selectMapView(view)", shown)
        page.wait_for_function("""([view, keys]) => {
          const img = document.getElementById('active-map-img');
          const include = new URL(img?.src || '', location.href).searchParams.get('include');
          return state.activeLayer === view && include === keys.join(',')
            && img.complete && img.naturalWidth;
        }""", arg=[shown, keys], timeout=60_000)
    # The overlay traces the rebuilt realms: the new nation is tinted, and
    # there is one tint for every realm of the rebuilt world.
    realm_count = len(json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/realm-shapes").read())["realms"])
    page.wait_for_function("""count => state.realmShapes?.realms?.some(shape => shape.name === 'Emberhold')
      && document.querySelectorAll('.lore-realm-tint').length === count""", arg=realm_count, timeout=60_000)
    painted = [row for row in after_summary["feature_edits"]["settlement"]
               if row.get("action") == "assign"]
    assert painted and painted[0]["status"] == "applied" and painted[0]["affected_cells"] > 0
    names = after_summary["names"]["realms"]
    assert "Emberhold" in names.values() and "Ashmark" in names.values()
    assert _ground(world_dir) == ground
    report = json.loads((world_dir / "nation_brief_report.json").read_text())
    assert [row["realm"] for row in report["realms"]] == ["Emberhold"]
    # The panel reads the rebuilt world: the new nation is listed, none waits.
    page.locator(".nations-row").filter(has_text="Emberhold").first.wait_for(timeout=60_000)
    assert page.locator(".nations-staged li").count() == 0
