"""Rebuild every Discover world from its recipe and refresh the catalogue.

Run at each release (a new generator epoch can change what a recipe
builds), with the application's Python, from the repository root::

    python tools/build_discover_catalogue.py            # every entry
    python tools/build_discover_catalogue.py --only ice-age disc-world

It starts a studio server on a spare port with its own throwaway library
(``--sandbox``, default a new folder under the system's temporary folder),
builds each entry through ``POST /api/generate`` with the request Discover's
own Build button sends (world/discover_catalogue.py ``generation_body``),
one world at a time, and from the built world takes:

* its name (the simulation's), measured traits (the collection card's,
  world/world_collection.py) and the measured build time and size;
* the reference time and disk band Create's preflight quotes for it;
* four small WebP pictures in web/assets/discover/<id>/: a globe, the biome
  map, its illustrated world plate and its card art (world/collection_artwork.py
  in the entry's catalogue rarity).

A finished job hands over an openable map before the Library has finished
writing (world/publication_work.py), and the data sheets (the biome map, the
globes, the relief) and atlas plates are drawn the first time something
looks at them (world/data_sheets.py, world/deferred_atlas.py). So each world
is measured once its publication is complete, and the sheets and the world
plate the pictures need are drawn the way a first view draws them. The pictures are made in a staging folder and replace the
entry's old ones only once all four exist.

Each world is deleted as soon as its pictures are taken. The hand-written
parts of each entry (pitch, what makes it special, tags, rarity and the
recipe's inputs and seed) are kept as they are; tags come from
world/discover_catalogue.py ``TAGS`` and the result is validated before it
is written. The pitch and special
texts keep their translations, which tools/localisation/messages.tsv files
under their English; ``catalogue.json`` is
rewritten with the current ``GENERATOR_EPOCH``. The whole folder must stay
under world/discover_catalogue.py ``MAX_CATALOGUE_BYTES``.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world.discover_catalogue import (  # noqa: E402
    CATALOGUE_KIND, CATALOGUE_PATH, CATALOGUE_SCHEMA_VERSION, MAX_CATALOGUE_BYTES,
    generation_body, validate,
)

CATALOGUE = ROOT / "web" / CATALOGUE_PATH
FOLDER = CATALOGUE.parent
GLOBE_PX = 520
MAP_PX = 720
PLATE_PX = 1000
CARD_PX = 400


def arguments():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="*", default=[], help="rebuild only these entry ids or shelf kinds (world, flat, region, disc, city, dungeon, ship, scene, tabletop, style)")
    parser.add_argument("--catalogue-dir", type=Path, help="stage rebuilt entries in this catalogue folder")
    parser.add_argument("--port", type=int, default=8267)
    parser.add_argument("--sandbox", type=Path, help="the throwaway library (default: a new temporary folder)")
    parser.add_argument("--keep", action="store_true", help="keep each built world (for a look)")
    return parser.parse_args()


class Studio:
    """A studio server over a throwaway library, and its session token."""

    def __init__(self, sandbox: Path, port: int):
        self.base = f"http://127.0.0.1:{port}"
        self.sandbox = sandbox
        env = dict(os.environ, CARTOVOX_DATA_DIR=str(sandbox))
        self.log = open(sandbox / "studio.log", "w", encoding="utf-8")
        self.process = subprocess.Popen(
            [sys.executable, str(ROOT / "studio.py"), "--port", str(port)],
            cwd=ROOT, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        page = ""
        for _attempt in range(120):
            try:
                page = urllib.request.urlopen(self.base + "/", timeout=5).read().decode("utf-8")
                break
            except OSError:
                time.sleep(0.5)
        marker = 'atlas-session-token" content="'
        if marker not in page:
            self.close()
            raise RuntimeError("The sandbox studio did not start; see " + str(sandbox / "studio.log"))
        self.token = page.split(marker, 1)[1].split('"', 1)[0]

    def get(self, path: str):
        return json.loads(urllib.request.urlopen(self.base + path, timeout=60).read())

    def post(self, path: str, body):
        request = urllib.request.Request(
            self.base + path, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "X-Atlas-Session": self.token})
        return json.loads(urllib.request.urlopen(request, timeout=120).read())

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.log.close()


def build(studio: Studio, row) -> tuple:
    """Build one entry; its world folder and the job's own elapsed seconds."""
    started = studio.post("/api/generate", generation_body(row))
    world_id = started["world_id"]
    while True:
        time.sleep(2)
        status = studio.get(f"/api/generate/status?world_id={world_id}")
        if status.get("status") == "completed":
            world_id = status["world_id"]
            from tools.discover_shelves import published
            published(studio, world_id, row["id"])
            return studio.sandbox / "worlds" / world_id, float(status.get("elapsed") or 0)
        if status.get("status") in ("failed", "cancelled", "error"):
            raise RuntimeError(f"{row['id']} did not build: {status.get('error') or status}")


def draw_world_plate(studio: Studio, world: Path, row) -> None:
    """Draw the world's planned world plate as the atlas reader's Open does.

    A build saves its plates' framing and leaves them to be drawn the first
    time someone looks (``atlas_render.on_demand``); the reader then asks
    ``POST /api/worlds/<id>/atlas/render-deferred`` for that one plate."""
    from tools.discover_shelves import wait_for_build
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    waiting = [plate for plate in (summary.get("atlas_render") or {}).get("deferred") or []
               if plate.get("kind") == "world"]
    if not waiting:
        return
    lettering = (row["recipe"].get("atlas_options") or {}).get("label_output") or "named"
    job = studio.post(f"/api/worlds/{world.name}/atlas/render-deferred",
                      {"only_plate": waiting[0]["file"], "label_output": lettering})
    wait_for_build(studio, job)


def folder_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def webp(image, path: Path, width: int, quality: int) -> None:
    from PIL import Image
    image = image.convert("RGB")
    if image.width > width:
        image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "WEBP", quality=quality, method=6)


def landiest_globe(path: Path):
    """The globe of the four views (03_globes.png) that shows most land."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as sheet:
        sheet = sheet.convert("RGB")
    half_w, half_h = sheet.width // 2, sheet.height // 2
    best, best_share = None, -1.0
    for left, top in ((0, 0), (half_w, 0), (0, half_h), (half_w, half_h)):
        view = sheet.crop((left, top, left + half_w, top + half_h))
        pixels = np.asarray(view, dtype=np.int16)
        # Land is warmer than the sea's blues; the black sky is neither.
        share = float(np.mean((pixels[..., 0] > pixels[..., 2]) & (pixels.sum(-1) > 90)))
        if share > best_share:
            best, best_share = view, share
    return best


#: The globe sheet's views look down from this latitude (world/render.py
#: ``render_globes``), so an equatorial ring is an ellipse this flat.
GLOBE_VIEW_LAT_DEG = 20.0


def ringed_globe(globe, spec):
    """The globe shrunk into the sky and girdled by its rings.

    The globe sheet does not draw rings, so a ringed world's picture adds
    them: an ellipse round the equator as seen from the views' latitude,
    the far half hidden behind the planet and the near half across it.
    """
    import math
    import numpy as np
    from PIL import Image, ImageDraw
    size = globe.width
    pixels = np.asarray(globe.convert("RGB"), dtype=np.float32)
    sky = pixels[2, 2].copy()
    planet_px = math.sqrt(float(np.count_nonzero(pixels.sum(-1) > 90)) / math.pi)
    outer, inner = float(spec["outer_radii"]), float(spec["inner_radii"])
    radius = 0.48 * size / outer
    shrunk = globe.convert("RGB").resize(
        (max(1, round(size * radius / planet_px)),) * 2, Image.LANCZOS)
    canvas = Image.new("RGB", (size, size), tuple(int(v) for v in sky))
    mask = Image.new("L", shrunk.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, shrunk.width - 1, shrunk.height - 1), fill=255)
    canvas.paste(shrunk, ((size - shrunk.width) // 2, (size - shrunk.height) // 2), mask)
    out = np.asarray(canvas, dtype=np.float32)
    flat = math.sin(math.radians(GLOBE_VIEW_LAT_DEG))
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    x = (xx - size / 2) / radius
    y = (yy - size / 2) / radius
    rho = np.sqrt(x * x + (y / flat) ** 2)
    across = (rho - inner) / max(outer - inner, 1e-6)
    ring = (across >= 0) & (across <= 1)
    behind = (y < 0) & (x * x + y * y < 1.0)
    # Bands of differing thickness and one dark gap, as Saturn's rings show.
    bands = 0.78 + 0.22 * np.sin(across * 19.0) * np.sin(across * 5.0 + 1.0)
    bands = np.where(np.abs(across - 0.68) < 0.035, 0.12, bands)
    opacity = 1.0 - math.exp(-float(spec["optical_depth"]) / flat)
    alpha = np.where(ring & ~behind, opacity * bands, 0.0)[..., None]
    colour = np.array([int(spec["colour"][i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32)
    out = out * (1 - alpha) + colour * alpha
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def ring_spec(row):
    """The entry's rings (world/planetary_system.py ``rings``), or None."""
    from world.brief import normalize_brief
    from world.composition import compose
    from world.planetary_system import rings
    body = generation_body(row)
    cfg = compose(normalize_brief(body["brief"]), body["planet_profile"], body["overrides"])["config"]
    return rings(cfg)


def first(world: Path, *names: str) -> Path:
    """The first of these files the world has, drawing a data sheet that a
    first view would draw (world/data_sheets.py ``ensure``) when it is not
    on disk yet."""
    from world.data_sheets import ensure
    for name in names:
        if not (world / name).is_file():
            ensure(str(world), name)
        if (world / name).is_file():
            return world / name
    raise FileNotFoundError(f"{world.name} has none of {names}")


def replace_folder(staging: Path, target: Path) -> None:
    """Put a fully written staging folder where the entry's pictures live."""
    old = None
    if target.exists():
        old = target.with_name(f".{target.name}-old-{os.getpid()}")
        if old.exists():
            shutil.rmtree(old)
        target.rename(old)
    staging.rename(target)
    if old is not None:
        shutil.rmtree(old, ignore_errors=True)


def pictures(row, world: Path, traits) -> dict:
    """Make the entry's four pictures, replacing the old ones only once all exist."""
    target = FOLDER / row["id"]
    staging = Path(tempfile.mkdtemp(prefix=f".{row['id']}-", dir=FOLDER))
    staging.chmod(0o755)
    try:
        previews = draw_pictures(row, world, traits, staging)
        replace_folder(staging, target)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return previews


def draw_pictures(row, world: Path, traits, out: Path) -> dict:
    from PIL import Image
    from world.collection_artwork import render_card
    previews = {kind: f"{row['id']}/{kind}.webp" for kind in ("globe", "map", "plate", "card")}
    files = {kind: out / f"{kind}.webp" for kind in previews}
    map_source = first(world, "projection_sources/02_biomes.png", "02_biomes.png")
    try:
        globe = landiest_globe(first(world, "03_globes.png"))
    except FileNotFoundError:
        # A flat world has no globe: its map, squared, stands in.
        with Image.open(map_source) as image:
            side = min(image.size)
            left = (image.width - side) // 2
            globe = image.crop((left, 0, left + side, side)).copy()
    spec = ring_spec(row)
    if spec:
        globe = ringed_globe(globe, spec)
    webp(globe, files["globe"], GLOBE_PX, 74)
    with Image.open(map_source) as image:
        webp(image, files["map"], MAP_PX, 76)
    plates = sorted((world / "plates").glob("*.webp")) if (world / "plates").is_dir() else []
    with Image.open(plates[0] if plates else first(world, "01_relief.png")) as image:
        webp(image, files["plate"], PLATE_PX, 70)
    # The card the entry's rarity would print, from the receipt fields the
    # collection keeps; its ornament follows an id made from the entry's.
    card = {"id": "card_" + hashlib.sha256(row["id"].encode()).hexdigest()[:32],
            "edition": row["rarity"], "name": row["name"], "seed": row["recipe"]["seed"],
            "traits": traits, "origin": "discover"}
    art = render_card(card, map_source)
    with Image.open(io.BytesIO(art)) as image:
        webp(image, files["card"], CARD_PX, 78)
    return previews


def estimate(row) -> dict:
    """The band Create's preflight quotes for this recipe on the reference machine."""
    from world.brief import normalize_brief
    from world.composition import compose
    from world.generation_preflight import preflight
    body = generation_body(row)
    cfg = compose(normalize_brief(body["brief"]), body["planet_profile"], body["overrides"])["config"]
    quote = preflight(cfg=cfg, tier=body["tier"], atlas=body["atlas"],
                      atlas_options=body["atlas_options"], history=[],
                      memory_profile=body["memory_profile"])
    return {"seconds": list(quote["time"]["reference_range_seconds"]),
            "bytes": list(quote["storage"]["range_bytes"])}


def refresh(studio: Studio, row, keep: bool) -> dict:
    from world.manifest import load_manifest
    from world.world_collection import discovery_stats, measured_traits
    from world.world_recipe import normalise_recipe
    print(f"[{row['id']}] building seed {row['recipe']['seed']}", flush=True)
    world, elapsed = build(studio, row)
    try:
        manifest = load_manifest(str(world)) or {}
        row["name"] = str(manifest.get("name") or row.get("name") or row["id"])
        # The traits the build's own card receipt measured (world_collection.ensure).
        receipt = (json.loads((world / "collection-card.json").read_text(encoding="utf-8"))
                   if (world / "collection-card.json").is_file() else {}).get("receipt") or {}
        traits = receipt.get("traits") or measured_traits(discovery_stats(world))
        recipe = normalise_recipe(row["recipe"])["recipe"]
        recipe.pop("source_world", None)
        recipe["world_name"] = row["name"]
        row["recipe"] = recipe
        row["traits"] = traits
        row["estimate"] = {**estimate(row), "measured_seconds": round(elapsed, 1),
                           "measured_bytes": folder_bytes(world)}
        draw_world_plate(studio, world, row)
        row["previews"] = pictures(row, world, traits)
        print(f"[{row['id']}] {row['name']}: {elapsed:.0f} s, "
              f"{row['estimate']['measured_bytes'] / 1e6:.0f} MB", flush=True)
    finally:
        if not keep:
            shutil.rmtree(world, ignore_errors=True)
    return row


def main():
    from world.build_stamp import GENERATOR_EPOCH
    global CATALOGUE, FOLDER
    args = arguments()
    if args.catalogue_dir:
        FOLDER = args.catalogue_dir.resolve()
        CATALOGUE = FOLDER / "catalogue.json"
    catalogue = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    sandbox = args.sandbox or Path(tempfile.mkdtemp(prefix="cvx-discover-"))
    sandbox.mkdir(parents=True, exist_ok=True)
    # The scene renderers in this process share the child server's throwaway library.
    os.environ["CARTOVOX_DATA_DIR"] = str(sandbox.resolve())
    selected = set(args.only)
    server_kinds = {"world", "flat", "region", "disc", "city"}
    needs_server = not selected or any(
        (row.get("kind", "world") in server_kinds or row.get("style_file"))
        and selected.intersection((row["id"], row.get("kind", "world")))
        for row in catalogue["worlds"] + catalogue.get("entries", []))
    studio = Studio(sandbox, args.port) if needs_server else None
    style_world = None
    try:
        rows = []
        for row in catalogue["worlds"]:
            if not args.only or "world" in args.only or row["id"] in args.only:
                row = refresh(studio, dict(row), args.keep)
            rows.append(row)
            # Written after every world, so an interrupted run keeps its work.
            catalogue.update(kind=CATALOGUE_KIND, schema_version=CATALOGUE_SCHEMA_VERSION,
                             worlds=rows + catalogue["worlds"][len(rows):])
            CATALOGUE.write_text(json.dumps(catalogue, indent=1, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
        from tools.discover_shelves import refresh_entry
        known = {"world"} | {r["id"] for r in catalogue["worlds"]}
        # Finish individual worlds before keeping one shared model for style sheets.
        for row in sorted(catalogue.get("entries", []), key=lambda entry: bool(entry.get("style_file"))):
            known.update((row["id"], row["kind"]))
            if not args.only or set(args.only).intersection((row["id"], row["kind"])):
                if row.get("style_file"):
                    # Compare papers and inks on the same generated land at the same scale.
                    if style_world is None:
                        style_world, _ = build(studio, catalogue["worlds"][0])
                    from tools.discover_shelves import photograph_style
                    photograph_style(row, FOLDER, style_world)
                else:
                    refresh_entry(studio, row, FOLDER, args.keep)
                CATALOGUE.write_text(json.dumps(catalogue, indent=1, ensure_ascii=False) + "\n",
                                     encoding="utf-8")
        unknown = set(args.only) - known
        if unknown:
            raise ValueError("Unknown Discover selection: " + ", ".join(sorted(unknown)))
    finally:
        if style_world is not None:
            shutil.rmtree(style_world, ignore_errors=True)
        if studio is not None:
            studio.close()
        if not args.keep and not args.sandbox:
            shutil.rmtree(sandbox, ignore_errors=True)
    if not args.only:
        catalogue["generator_epoch"] = GENERATOR_EPOCH
    CATALOGUE.write_text(json.dumps(catalogue, indent=1, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    problems = validate(catalogue)
    size = folder_bytes(FOLDER)
    print(f"catalogue: {len(catalogue['worlds'])} worlds, {size / 1e6:.2f} MB, epoch "
          f"{catalogue['generator_epoch']}")
    if problems or size > MAX_CATALOGUE_BYTES:
        sys.exit("\n".join(problems + ([f"over the {MAX_CATALOGUE_BYTES} byte budget"]
                                       if size > MAX_CATALOGUE_BYTES else [])))


if __name__ == "__main__":
    main()
