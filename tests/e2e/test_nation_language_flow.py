"""A built nation's language, chosen in the Nations panel (tester request, Delta V15).

"Is there currently a means of editing which languages a country speaks? I
haven't been able to find it." This builds seed 991 at Sketch and, on the
saved world, opens Nations, gives the largest nation a language no nation
speaks and a second one in half of it, reads what waits, and applies it:
the rebuild starts at the names, the nation, its capital and its towns are
named in its languages, and no town outside its borders changes name.
"""
import dataclasses
import json
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import pytest

pytestmark = pytest.mark.e2e

WORLD_ID = "world_nation_language_journey"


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
                        name="Nation Language Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _towns_by_realm(world_dir, summary):
    """Each settlement id's realm value, from the cell it stands on."""
    with np.load(world_dir / "world_data.npz") as saved:
        realm = np.asarray(saved["realm"])
    out = {}
    for prefix, group in (("s", "secondary_centres"), ("t", "towns")):
        for index, row in enumerate(summary.get(group) or [], 1):
            out[f"{prefix}{index}"] = int(realm[int(row["row"]), int(row["col"])])
    return out


@pytest.mark.viewports('desktop', reason="the choice and the rebuild are the point; the panel's text is checked at every size elsewhere")
def test_a_nation_is_given_its_languages_and_renamed_in_them(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    base = atlas_page.server.url.rstrip("/")
    listing = json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/nations").read())
    biggest = max(listing["nations"], key=lambda row: row["share"])
    spoken = {row["speaks"] for row in listing["nations"]}
    family = next(row["id"] for row in listing["tongues"] if row["id"] not in spoken)
    second = next(row["id"] for row in listing["tongues"]
                  if row["id"] not in spoken and row["id"] != family)
    before = json.loads((world_dir / "world_summary.json").read_text())

    atlas_page.reload()
    page.get_by_role("button", name="Open Nation Language Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("""() => {
      const image = document.getElementById('active-map-img');
      return image?.complete && image.naturalWidth && window.mapEditor && window.AtlasNations;
    }""", timeout=60_000)
    atlas_page.open_world_tool("#btn-nations")
    page.locator("#nations-panel").wait_for(state="visible")
    page.locator(f'.nations-row-main[data-nation="{biggest["value"]}"]').click()
    block = page.locator(".nations-language")
    block.wait_for(state="visible")
    assert biggest["speaks_label"] in block.inner_text()

    # 1. A language: saved on the nation at once, waiting for the names.
    with page.expect_response(lambda r: "/nation-tongue" in r.url and r.request.method == "PATCH",
                              timeout=30_000) as saved:
        page.locator(f'[data-nations-field="tongue"][data-nation="{biggest["value"]}"]').select_option(family)
    assert saved.value.ok, saved.value.text()
    staged = page.locator(".nations-staged li").filter(has_text=f"Rename {biggest['name']} in its language")
    staged.wait_for(timeout=30_000)

    # 2. A second language, in half of it.
    with page.expect_response(lambda r: "/nation-tongue" in r.url and r.request.method == "PATCH",
                              timeout=30_000):
        page.locator(f'[data-nations-field="tongue-also"][data-nation="{biggest["value"]}"]').select_option(second)
    share = page.locator(f'[data-nations-field="tongue-share"][data-nation="{biggest["value"]}"]')
    page.wait_for_function("""value => !document.querySelector(
      `[data-nations-field="tongue-share"][data-nation="${value}"]`)?.disabled""", arg=biggest["value"])
    with page.expect_response(lambda r: "/nation-tongue" in r.url and r.request.method == "PATCH",
                              timeout=30_000):
        share.select_option("half")
    saved_lore = json.loads((world_dir / "lore_overrides.json").read_text())
    assert saved_lore["realm_tongues"][biggest["key"]] == {"family": family, "also": second, "share": "half"}

    # 3. Only names wait, so Apply draws the names again.
    apply = page.locator(".nations-apply-button")
    page.wait_for_function("""() => /draw the names again/.test(
      document.querySelector('.nations-apply-button')?.textContent || '')""", timeout=30_000)
    assert "Apply 1 change" in apply.inner_text()
    with page.expect_response(lambda r: r.url.endswith("/nation-tongues") and r.request.method == "POST",
                              timeout=30_000) as started:
        apply.click()
    assert started.value.json()["price"]["starts_at"] == "names"
    page.wait_for_function("() => typeof state !== 'undefined' && !state.isGenerating", timeout=300_000)
    page.locator(".nations-staged li").filter(has_text="in its language").wait_for(state="detached", timeout=120_000)

    after = json.loads((world_dir / "world_summary.json").read_text())
    names_before, names_after = before["names"], after["names"]
    key = biggest["key"]
    assert names_after["languages"][key] == family
    assert names_after["etymology"]["realms"][key]["lang"] == family
    applied = names_after["language_intent"]["realm_tongues"][key]
    assert applied["also"] == second and applied["zone"]["km"] > 0
    where = _towns_by_realm(world_dir, after)
    inside = {town: names_after["etymology"]["cities"][town]["lang"]
              for town, owner in where.items() if owner == biggest["value"]
              and town in names_after["etymology"]["cities"]}
    assert inside and set(inside.values()) <= {family, second} and family in inside.values()
    outside = [town for town, owner in where.items() if owner != biggest["value"]
               and town in names_before["cities"] and town in names_after["cities"]]
    assert outside
    assert all(names_after["cities"][town] == names_before["cities"][town] for town in outside)
    page.locator(".nations-language .side-note").first.filter(
        has_text=f"Speaks {next(row['label'] for row in listing['tongues'] if row['id'] == family)}").wait_for(
        timeout=60_000)

    # Re-seat the same nation through the ordinary staged edit and review.
    current = json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/nations").read())
    nation = next(row for row in current["nations"] if row["key"] == key)
    capital_ids = {row["capital"]["id"] for row in current["nations"]}
    destination = next(place for place in nation["settlements"] if place["id"] not in capital_ids)
    page.locator('[data-nations-field="capital-destination"]').select_option(destination["id"])
    with page.expect_response(lambda r: r.url.endswith("/nation-operation") and r.request.method == "POST") as staged:
        page.get_by_role("button", name="Make capital", exact=True).click()
    assert staged.value.ok, staged.value.text()
    page.locator(".nations-staged li").filter(has_text=f"Make {destination['name']} the capital").wait_for()
    page.locator('.nations-staged [data-nations-action="undo"]').click()
    page.locator(".nations-staged li").filter(has_text=f"Make {destination['name']} the capital").wait_for(state="detached")

    page.evaluate("id => openGazetteerEntry(id)", destination["id"])
    dossier = page.locator(".gazetteer-article")
    dossier.get_by_role("button", name="Make capital", exact=True).click()
    dossier.locator("[data-gazetteer-capital-status]").filter(has_text="Capital change staged.").wait_for()
    # The dossier stages into the same world-scoped draft. Reopen it
    # before applying, so an in-memory-only seat change cannot pass.
    atlas_page.reload()
    page.get_by_role("button", name="Open Nation Language Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    atlas_page.open_world_tool("#btn-nations")
    page.locator(".nations-staged li").filter(has_text=f"Make {destination['name']} the capital").wait_for()
    apply.click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=120_000)
    page.locator("#text-input-submit").click(timeout=120_000)
    page.wait_for_function("() => state.isGenerating", timeout=60_000)
    page.wait_for_function("() => !state.isGenerating", timeout=600_000)
    saved = json.loads(urlopen(f"{base}/api/worlds/{WORLD_ID}/nations").read())
    reseated = next(row for row in saved["nations"] if row["key"] == key)
    assert reseated["capital"]["id"] == destination["id"]
    assert (reseated["value"], reseated["name"], reseated["colour"]) == (
        nation["value"], nation["name"], nation["colour"])
    lore = json.loads((world_dir / "world_lore.json").read_text())
    assert next(row["capital"] for row in lore["realms"] if row["id"] == reseated["lore_id"]) == destination["name"]
