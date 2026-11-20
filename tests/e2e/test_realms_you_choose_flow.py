"""Remove the generated realms and draw your own (tester request, Delta V4).

"I was wanting to remove the pre-generated realms and make my own, and
[support] indicated you could, but I still can't find that option, or is
there a way to disable that layer on world generation."

This builds seed 991 at Sketch, and on the saved world: reads Realms &
settlements on the world dashboard ("Generated realms · N realms"), clears
the generated realms there -- every town stays and no realm is invented --
and finds the same choice in the Lore editor, the command palette and at the
top of the Sculptor's Realm tool; then traces a realm with that tool, names
it and its capital, founds it, and reads the realm back from the rebuilt
world as its only realm. The terrain is the same file member for member
throughout: neither rebuild ran tectonics.
"""
import dataclasses
import hashlib
import json
from browser_helpers import wait_until
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_realms_journey"
GROUND = ("elevation", "temp_annual", "precip_annual", "biome_id", "river_discharge_m3s")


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
                        name="Realms Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _ground(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        return {name: hashlib.sha256(saved[name].tobytes()).hexdigest()
                for name in GROUND if name in saved.files}


def _peoples_rebuilds(world_dir):
    return sum(1 for path in (world_dir / "revisions").glob("*/revision.json")
               if json.loads(path.read_text()).get("kind") == "civilisation")


def _wait_for_rebuild(world_dir, count, timeout=300):
    wait_until(lambda: _peoples_rebuilds(world_dir) >= count,
               "The rebuild of the peoples", timeout=timeout, interval=0.5)


def _settle(page):
    """Let the job dock finish and open the rebuilt world."""
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=300_000)
    view = page.locator("#btn-view-generated-world")
    if view.is_visible():
        view.click()


@pytest.mark.viewports('desktop', reason='two real rebuilds are the point; the controls are covered elsewhere')
def test_generated_realms_are_cleared_and_a_drawn_realm_is_founded(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    ground = _ground(world_dir)
    before = json.loads((world_dir / "world_summary.json").read_text())
    assert len(before["cradles"]) > 1
    atlas_page.reload()
    card = page.get_by_role("button", name="Open Realms Journey", exact=True)
    card.wait_for(state="visible")
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('Realms Journey')")

    # 1. The world dashboard says whose realms these are, in words, and
    #    changes it from the row itself.
    row = page.locator('#world-realms[data-realms-host="row"]')
    atlas_page.open_world_panel()
    row.wait_for(state="visible")
    realms = len(before["names"]["realms"])
    row.locator("[data-realms-line]").filter(
        has_text=f"Generated realms · {realms} realms").wait_for()
    row.locator('[data-realms-action="change"]').click()
    row.locator(".realms-form").wait_for(state="visible")
    assert row.locator('[data-realms-field="realms"]').input_value() == "generated"
    assert row.locator('[data-realms-field="towns"]').input_value() == "full"
    row.locator('[data-realms-field="realms"]').select_option("authored")
    row.locator("[data-realms-cost]").filter(has_text="Rebuilds from the peoples onward").wait_for()
    assert "Terrain, climate and rivers stay identical" in row.locator("[data-realms-cost]").inner_text()
    assert row.locator('[data-realms-action="apply"]').is_enabled()
    # Return the real price preview only after the action's response wait
    # starts. A late preview shares the endpoint, but cannot confirm a rebuild.
    delayed_preview = []

    def hold_preview(route):
        body = route.request.post_data_json
        if body.get("preview") and body.get("realm_source") == "generated":
            delayed_preview.append((route, route.fetch()))
        else:
            route.continue_()

    page.route("**/civilisation", hold_preview)
    row.locator('[data-realms-field="realms"]').select_option("generated")
    assert row.locator('[data-realms-action="apply"]').is_disabled()
    page.expose_function('__realmPreviewHeld', lambda: bool(delayed_preview))
    page.evaluate("""async () => {
      const deadline = performance.now() + 15000;
      while (!await window.__realmPreviewHeld()) {
        if (performance.now() >= deadline) throw Error('The real realm preview response was not retained');
        await new Promise(resolve => requestAnimationFrame(resolve));
      }
    }""")
    assert len(delayed_preview) == 1, "the real price preview must be held"

    # 2. Clear generated realms: every town stays, no realm is invented.
    with page.expect_response(
        lambda response: response.request.method == "POST"
        and response.url.endswith(f"/api/worlds/{WORLD_ID}/civilisation")
        and response.request.post_data_json.get("clear") is True
    ) as started:
        preview_route, preview_response = delayed_preview.pop()
        assert preview_response.ok
        assert preview_response.json()["wanted"]["realm_source"] == "generated"
        preview_route.fulfill(response=preview_response)
        row.locator('[data-realms-action="clear"]').click()
    page.unroute("**/civilisation", hold_preview)
    assert started.value.ok and started.value.json()["label"] == "Generated realms cleared"
    _wait_for_rebuild(world_dir, 1)
    _settle(page)
    cleared = json.loads((world_dir / "world_summary.json").read_text())
    config = json.loads((world_dir / "world_config.json").read_text())
    assert (config["civilisation"], config["realm_source"]) == ("full", "authored")
    assert cleared["cradles"] == [] and cleared["names"]["realms"] == {}
    assert len(cleared["towns"]) == len(before["towns"])
    with np.load(world_dir / "world_data.npz") as saved:
        assert (saved["realm"][saved["elevation"] > 0] < 0).all()
    assert _ground(world_dir) == ground
    page.locator('#world-realms [data-realms-line]').filter(
        has_text="Only the realms you draw · none drawn yet").wait_for(state="attached")

    # 3. The Lore editor says the same, and leads back to the row.
    atlas_page.open_workspace("write", "dossier")
    editor = page.locator("#lore-editor")
    editor.wait_for(state="visible")
    jump = page.get_by_label('Jump to a Lore editor section', exact=True)
    expect(jump).to_have_value('')
    arms = page.locator('#le-arms')
    expect(arms).to_have_attribute('hidden', '')
    unsolicited_arms = []

    def record_arms(request):
        if f'/api/worlds/{WORLD_ID}/file/arms/' in request.url and '?v=' in request.url:
            unsolicited_arms.append(request.url)

    page.on('request', record_arms)
    editor.locator(":scope > summary").click()
    expect(jump).not_to_have_value('')
    jump.select_option('le-peoples')
    lore = page.locator('#le-peoples [data-realms-host="lore"]')
    lore.locator("[data-realms-line]").filter(has_text="Only the realms you draw").wait_for()
    assert not unsolicited_arms
    page.remove_listener('request', record_arms)
    assert lore.locator('[data-realms-action="clear"]').is_disabled()
    lore.locator('[data-realms-action="reveal"]').click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.locator("#world-realms .realms-form").wait_for(state="visible")

    # 4. The command palette finds it by the words an author uses.
    page.keyboard.press("Escape")
    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("ControlOrMeta+k")
    page.locator(".cmdk-input").fill("kingdoms")
    page.locator(".cmdk-row").filter(has_text="Realms & settlements for this world").wait_for()
    page.locator(".cmdk-input").fill("clear generated realms")
    page.locator(".cmdk-row").filter(has_text="Clear generated realms").first.wait_for()
    page.keyboard.press("Escape")

    # 5. The Sculptor's Realm tool heads with the same choice, then traces,
    #    names, places the capital and founds.
    atlas_page.open_workspace("world", "studio")
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('realm')
    page.locator("#editor-realm-control").wait_for(state="visible")
    source = page.locator('#editor-realm-source[data-realms-host="panel"]')
    source.locator("[data-realms-line]").filter(has_text="Only the realms you draw").wait_for()
    assert source.locator('[data-realms-action="clear"]').is_disabled()
    assert source.locator('[data-realms-action="keep"]').is_enabled()
    seat = before["cradles"][1]
    lat, lon = seat["lat"], seat["lon"]
    corners = [{"lat": lat + 8, "lon": lon - 10}, {"lat": lat + 8, "lon": lon + 10},
               {"lat": lat - 8, "lon": lon + 10}, {"lat": lat - 8, "lon": lon - 10}]
    # Not awaited: the prompt resolves only when its dialogs are answered.
    page.evaluate("points => { window.mapEditor.promptRealm(points); }", corners)
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    assert page.locator("#text-input-title").inner_text() == "Name this realm"
    page.locator("#text-input-value").fill("Emberhold")
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "document.getElementById('text-input-title').textContent === 'Name its capital'")
    page.locator("#text-input-value").fill("Cinderfall")
    page.locator("#text-input-submit").click()
    page.locator("#text-input-modal").wait_for(state="hidden")
    # Enter lets CartoVox choose the best ground inside the border.
    page.locator("#editor-realm-hint").filter(has_text="Click inside Emberhold").wait_for()
    page.keyboard.press("Enter")
    page.locator("#editor-realm-list li").filter(has_text="Emberhold").wait_for()
    brief = json.loads((world_dir / "nation_brief.json").read_text())
    assert [realm["name"] for realm in brief["realms"]] == ["Emberhold"]
    assert len(brief["realms"][0]["border"]) == 4
    found = page.locator("#editor-realm-found")
    assert found.is_enabled()
    with page.expect_response(
        lambda response: response.request.method == "POST"
        and response.url.endswith(f"/api/worlds/{WORLD_ID}/civilisation")
        and response.request.post_data_json.get("found_drawn") is True
    ) as started:
        found.click()
    assert started.value.ok and started.value.json()["price"]["starts_at"] == "peoples"
    _wait_for_rebuild(world_dir, 2)
    _settle(page)

    after = json.loads((world_dir / "world_summary.json").read_text())
    report = json.loads((world_dir / "nation_brief_report.json").read_text())
    assert [row["realm"] for row in report["realms"]] == ["Emberhold"]
    assert not any(finding["request"] == "founded" for finding in report["realms"][0]["findings"])
    assert "Emberhold" in json.dumps(after["names"]["realms"])
    # Only the author's realm, and every generated town still beside it.
    assert len(after["cradles"]) == 1 and after["realm_reach"]["seats"] == 1
    assert len(after["towns"]) >= len(before["towns"]) - 1
    assert _ground(world_dir) == ground
    page.locator('#world-realms [data-realms-line]').filter(
        has_text="Only the realms you draw · 1 realm").wait_for(state="attached")

    # 6. Select a realm: beside Remove, every generated realm at once. On a
    #    world whose generated realms are cleared it says so.
    page.evaluate("""() => {
      window.mapEditor.selectedFeature = {id: 'settlement:realm:1:0-0', type: 'realm',
        domain: 'settlement', name: 'Emberhold', actions: ['remove', 'expand', 'shrink']};
      window.mapEditor.renderFeatureSelection();
    }""")
    clear_all = page.locator("#feature-selection-clear-realms")
    assert clear_all.is_visible() and clear_all.is_disabled()
    assert clear_all.inner_text() == "Generated realms are cleared"
