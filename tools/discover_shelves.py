"""Rebuild local Discover shelf previews using the editors' own renderers."""
from __future__ import annotations

import base64
import io
import json
import shutil
import tempfile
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


def published(studio, world_id: str, label: str) -> None:
    """Wait until the Library has finished writing a world it handed over.

    A completed job has handed over its map; city plans, goods, the vault,
    books and the saved-world checks are still being written behind it
    (world/publication_work.py). The world is measured, pictured and
    deleted only after that, as a reader that waits for the strip would."""
    while True:
        state = studio.get(f"/api/worlds/{world_id}/publication")
        if state.get("available") is False:
            return  # A flat world is written whole before its job completes.
        if state.get("state") == "complete" and not state.get("refining"):
            return
        if state.get("state") in ("failed", "paused"):
            raise RuntimeError(f"{label} did not finish writing: {state}")
        time.sleep(1)


def world_pictures(row, folder, world):
    from world.collection_artwork import render_card
    from world.manifest import load_manifest
    if row["kind"] == "flat":
        # A ring's globe picture is its portrait, the belt seen through its
        # opening; a doughnut planet's is the doughnut.
        portrait = next((world / f"maps/{name}.png" for name in ("ringworld", "torus")
                         if (world / f"maps/{name}.png").is_file()), world / "maps/sunlight.png")
        files = {"map": world / "maps/biomes.png", "plate": world / "maps/relief.png", "globe": portrait}
    else:
        from world.region_worlds import MANIFEST_KEY, card_paths
        record = load_manifest(str(world))[MANIFEST_KEY]
        picture = Path(card_paths(str(world), record["region"])[0])
        from world.region_atlas import plate_png
        plate = plate_png(str(world), record["region"], record["level"], "region", thumb=True)
        # The host's globes are a data sheet drawn on first view (world/data_sheets.py).
        from world.data_sheets import ensure
        ensure(str(world), "03_globes.png")
        files = {"map": picture, "globe": world / "03_globes.png", "plate": Path(plate)}
    card = {"id": "card_" + str(row["recipe"]["seed"]).zfill(32), "edition": "common",
            "name": row["name"], "seed": row["recipe"]["seed"], "traits": [], "origin": "discover"}
    files["card"] = io.BytesIO(render_card(card, files["map"]))
    # Every picture is made before any old one is replaced.
    made = {}
    for part, source in files.items():
        with Image.open(source) as image:
            made[part] = shelf_picture(image)
    for part, data in made.items():
        path = folder / row["previews"][part]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


#: Every shelf card shares one compressed asset budget with the globe worlds.
SHELF_PX = 640
SHELF_QUALITY = 72


def shelf_picture(image) -> bytes:
    image.thumbnail((SHELF_PX, SHELF_PX), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.convert("RGB").save(out, "WEBP", quality=SHELF_QUALITY, method=6)
    return out.getvalue()


def save_picture(image, path):
    data = shelf_picture(image)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def refresh_world(studio, row, folder, keep):
    recipe = {**row["recipe"], "name": row["name"]}
    started = time.monotonic()
    region = row["kind"] in {"region", "disc"}
    host = studio.post("/api/region-world/host" if region else "/api/flat-world/build", recipe)
    world_id = wait_for_build(studio, host)
    world = studio.sandbox / "worlds" / world_id
    try:
        if row["kind"] == "region" and "lat" not in recipe and "lon" not in recipe:
            # A new brief has no location yet. Freeze the best matching window
            # in its recipe so the shipped card always rebuilds this terrain.
            matches = studio.post(f"/api/worlds/{world_id}/region-world/candidates", recipe)
            best = matches["candidates"][0]
            coords = {"lat": best["lat"], "lon": best["lon"]}
            row["recipe"].update(coords)
            recipe.update(coords)
        if region:
            result = studio.post(f"/api/worlds/{world_id}/region-world", recipe)
            if result.get("status") != "ready":
                world_id = wait_for_build(studio, {"world_id": world_id})
                world = studio.sandbox / "worlds" / world_id
        # The Library finishes writing behind a handed-over map; measure and
        # delete the world only once it has.
        published(studio, world_id, row["id"])
        world_pictures(row, folder, world)
        row["measured_seconds"] = round(time.monotonic() - started, 1)
        row["measured_bytes"] = sum(p.stat().st_size for p in world.rglob("*") if p.is_file())
    finally:
        if not keep:
            shutil.rmtree(world, ignore_errors=True)


def city_picture(studio, row, folder):
    """The city builder's own whole-plan export of the entry's city."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 760}, reduced_motion="reduce")
        # A submission is photographed before it exists in the installed catalogue.
        page.route("**/api/discover", lambda route: route.fulfill(json={"entries": [row]}))
        if "city" in row["recipe"]:
            city = row["recipe"]["city"]
            page.route("**/" + city, lambda route: route.fulfill(
                content_type="application/json", body=(folder.parents[1] / city).read_bytes()))
        page.goto(studio.base + "/city-builder.html?discover=" + row["id"])
        page.wait_for_function("window.CartoVoxCityBuilder?.state.doc && !CartoVoxCityBuilder.state.busy",
                               timeout=300_000)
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
        browser.close()
        return base64.b64decode(data)


def refresh_entry(studio, row, folder, keep=False):
    from world.discover_shelves import SHAPES
    kind = row["kind"]
    if kind in SHAPES:
        refresh_world(studio, row, folder, keep)
        return
    if kind == "style" and "manifest" in row["recipe"]:
        # A shared style is pictured by the swatch of its map look.
        from world.web_assets import WebAssets
        started = time.monotonic()
        style = row["recipe"]["manifest"]
        swatch = WebAssets.default().read("assets/map-looks/" + style["map_look"]["map_style"] + ".webp")
        with Image.open(io.BytesIO(swatch[0])) as image:
            save_picture(image, folder.parents[1] / row["picture"])
        row["measured_seconds"] = round(time.monotonic() - started, 3)
        return
    if kind == "style":
        if not (folder.parents[1] / row["picture"]).is_file():
            raise ValueError("Missing map look swatch: " + row["picture"])
        return
    started = time.monotonic()
    if kind == "city":
        data = city_picture(studio, row, folder)
    else:
        from studio_routes.world_actions import render_studio_options
        from world import map_documents, render_studio, scene_projects, site_builder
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
            # Photograph the map the author opens; a whole printable handout
            # makes deck fittings and encounter terrain unreadable at card size.
            location = scene_projects.resolve(scene_id)
            saved = map_documents.read_document(location, "composition")
            with tempfile.TemporaryDirectory() as scratch:
                thumb = Path(scratch) / "scene.png"
                render_studio.preview(str(location), str(thumb), width=SHELF_PX,
                                      **render_studio_options(saved["settings"]))
                data = thumb.read_bytes()
        finally:
            for scene_id in ids:
                shutil.rmtree(scene_projects.resolve(scene_id))
    with Image.open(io.BytesIO(data)) as image:
        save_picture(image, folder.parents[1] / row["picture"])
    row["measured_seconds"] = round(time.monotonic() - started, 1)


def photograph_style(row, folder, world):
    """Print the pack on generated geography and deliver the very same manifest."""
    import copy
    import zipfile
    from world.cartography import ART_DIRECTIONS
    from world import render_studio, style_packs

    manifest = style_packs.clean_manifest(row["recipe"]["manifest"])
    studio = manifest["studio"]
    direction = next(d for d in ART_DIRECTIONS if d["id"] == studio["art_direction"])
    appearance = copy.deepcopy(direction["world"]["appearance"])
    appearance.update(map_style=manifest["map_look"]["map_style"], stamp_style=studio["stamp_style"])
    styles = appearance.setdefault("layer_styles", {})
    styles.setdefault("paper", {}).update(studio["paper"])
    for layer, font in studio["fonts"].items():
        styles.setdefault(layer, {})["font"] = font
    for design in manifest["furniture_designs"]:
        kind = design["kind"]
        if design["name"] == studio.get(kind):
            styles.setdefault(kind, {}).update(design="custom", custom=design["params"])
    height = next((r for r in manifest["colour_ramps"] if r["kind"] == "height"), None)
    if height:
        appearance["custom_ramp"] = height["stops"]
    layers = ["land", "ocean", "relief", "lakes", "rivers", "coastline", "mountains",
              "labels", "paper", "compass", "border", "cartouche"]
    with tempfile.TemporaryDirectory() as scratch:
        preview = Path(scratch) / "sheet.png"
        render_studio.preview(str(world), str(preview), width=1000, base="full",
                              layers=layers, appearance=appearance, detail=direction["world"]["detail"])
        with Image.open(preview) as image:
            save_picture(image, folder.parents[1] / row["picture"])
    file = folder.parents[1] / row["style_file"]
    with zipfile.ZipFile(file, "w") as archive:
        member = zipfile.ZipInfo(style_packs.MANIFEST)
        member.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(member, json.dumps(manifest, ensure_ascii=False).encode("utf-8"))
