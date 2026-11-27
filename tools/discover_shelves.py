"""Rebuild local Discover shelf previews using the editors' own renderers."""
from __future__ import annotations

import base64
import io
import json
import shutil
import time
from pathlib import Path

from PIL import Image


def wait_for_build(studio, started):
    world_id = started["world_id"]
    while True:
        job = studio.get(f"/api/generate/status?world_id={world_id}&since=999999")
        world_id = job.get("world_id") or world_id
        if job.get("status") == "completed":
            return world_id
        if job.get("status") in {"failed", "cancelled", "error"}:
            raise ValueError(job.get("error") or str(job["status"]))
        time.sleep(1)


def world_pictures(row, folder, world):
    from world.collection_artwork import render_card
    from world.manifest import load_manifest
    if row["kind"] == "flat":
        files = {"map": world / "maps/biomes.png", "plate": world / "maps/relief.png",
                 "globe": world / "maps/sunlight.png"}
    else:
        from world.region_worlds import MANIFEST_KEY, card_paths
        record = load_manifest(str(world))[MANIFEST_KEY]
        picture = Path(card_paths(str(world), record["region"])[0])
        from world.region_atlas import plate_png
        plate = plate_png(str(world), record["region"], record["level"], "region", thumb=True)
        files = {"map": picture, "globe": world / "03_globes.png", "plate": Path(plate)}
    card = {"id": "card_" + str(row["recipe"]["seed"]).zfill(32), "edition": "common",
            "name": row["name"], "seed": row["recipe"]["seed"], "traits": [], "origin": "discover"}
    files["card"] = io.BytesIO(render_card(card, files["map"]))
    for part, source in files.items():
        with Image.open(source) as image:
            save_picture(image, folder / row["previews"][part])


def save_picture(image, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    image.thumbnail((800, 800), Image.Resampling.LANCZOS)
    image.convert("RGB").save(path, "WEBP", quality=76, method=6)


def refresh_world(studio, row, folder, keep):
    recipe = {**row["recipe"], "name": row["name"]}
    started = time.monotonic()
    region = row["kind"] in {"region", "disc"}
    host = studio.post("/api/region-world/host" if region else "/api/flat-world/build", recipe)
    world_id = wait_for_build(studio, host)
    world = studio.sandbox / "worlds" / world_id
    try:
        if region:
            result = studio.post(f"/api/worlds/{world_id}/region-world", recipe)
            if result.get("status") != "ready":
                world_id = wait_for_build(studio, {"world_id": world_id})
                world = studio.sandbox / "worlds" / world_id
        world_pictures(row, folder, world)
        row["measured_seconds"] = round(time.monotonic() - started, 1)
        row["measured_bytes"] = sum(p.stat().st_size for p in world.rglob("*") if p.is_file())
    finally:
        if not keep:
            shutil.rmtree(world)


def browser_picture(studio, row, folder):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 760}, reduced_motion="reduce")
        if row["kind"] == "city":
            # A submission is photographed before it exists in the installed catalogue.
            page.route("**/api/discover", lambda route: route.fulfill(json={"entries": [row]}))
            if "city" in row["recipe"]:
                city = row["recipe"]["city"]
                page.route("**/" + city, lambda route: route.fulfill(
                    content_type="application/json", body=(folder.parents[1] / city).read_bytes()))
            page.goto(studio.base + "/city-builder.html?discover=" + row["id"])
            page.wait_for_function("window.CartoVoxCityBuilder?.state.doc && !CartoVoxCityBuilder.state.busy",
                                   timeout=120_000)
            data = page.evaluate("""async () => {
              const {exportArea, exportPng} = await import('./city-export.js');
              const view = CartoVoxCityBuilder.view;
              const area = exportArea(view, 'whole');
              const out = await exportPng(view, {area, mpp:Math.max(area[2]-area[0], area[3]-area[1])/800});
              const reader = new FileReader();
              return await new Promise(resolve => {
                reader.onload = () => resolve(reader.result.split(',')[1]);
                reader.readAsDataURL(new Blob(out.parts));
              });
            }""")
            result = base64.b64decode(data)
        else:
            page.add_init_script("""sessionStorage.setItem('cartovox.titleScreenSeen','1');
              localStorage.setItem('cartovox.tourSeenVersion.v1','1.0.2');
              localStorage.setItem('cartovox.appPreferences.v1',JSON.stringify({version:1,workspace:{titleScreen:false}}));""")
            page.goto(studio.base)
            page.locator("#app-settings-launcher").click()
            sample = page.locator(f'[data-theme-preview="{row["recipe"]["theme"]}"] .theme-swatch')
            sample.wait_for()
            result = sample.screenshot()
        browser.close()
        return result


def refresh_entry(studio, row, folder, keep=False):
    from world.discover_shelves import SHAPES
    kind = row["kind"]
    if kind in SHAPES:
        refresh_world(studio, row, folder, keep)
        return
    if kind == "style" and "manifest" in row["recipe"]:
        from world.web_assets import WebAssets
        started = time.monotonic()
        style = row["recipe"]["manifest"]
        swatch = WebAssets.default().read("assets/map-looks/" + style["map_look"]["map_style"] + ".webp")
        with Image.open(io.BytesIO(swatch[0])) as image:
            save_picture(image, folder.parents[1] / row["picture"])
        row["measured_seconds"] = round(time.monotonic() - started, 3)
        return
    if kind in {"look", "style"}:
        if not (folder.parents[1] / row["picture"]).is_file():
            raise ValueError("Missing map look swatch: " + row["picture"])
        return
    started = time.monotonic()
    if kind in {"theme", "city"}:
        data = browser_picture(studio, row, folder)
    else:
        from world import one_page_dungeon, scene_projects, site_builder
        if kind in {"ship", "dungeon"}:
            spec = {**row["recipe"], "name": row["name"]}
            site = site_builder.create({**spec, "token": site_builder.preview(spec)["token"]})
            scene_id = site["scene"]["id"]
            ids = [level["id"] for level in site["levels"]]
        else:
            appearance = json.loads((folder.parents[1] / row["recipe"]["scene"]).read_text())
            scene_id = scene_projects.create(row["name"], imported_appearance=appearance)["id"]
            ids = [scene_id]
        try:
            data = one_page_dungeon.render(one_page_dungeon.gather(scene_id), thumbnail=True)
        finally:
            for scene_id in ids:
                shutil.rmtree(scene_projects.resolve(scene_id))
    with Image.open(io.BytesIO(data)) as image:
        save_picture(image, folder.parents[1] / row["picture"])
    row["measured_seconds"] = round(time.monotonic() - started, 1)
