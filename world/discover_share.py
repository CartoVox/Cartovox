"""Portable, opt-in Discover submissions. Only JSON and four decoded pictures travel."""
from __future__ import annotations

import base64
import io
import json
import re
import zipfile
import zlib
from pathlib import Path

from PIL import Image, UnidentifiedImageError

KINDS = {"world", "flat", "region", "disc", "city", "ship", "dungeon", "scene", "tabletop", "style"}
PICTURES = ("map", "plate", "globe", "card")
MAX_FILE = 6 * 1024**2
MAX_JSON = 3 * 1024**2
MAX_PICTURE = 1024**2
WORLD_KEYS = {"kind", "schema_version", "seed", "tier", "memory_profile", "atlas", "atlas_options",
              "preset", "overrides", "brief", "planet_profile", "nation_brief", "tectonic_intent"}
PATH = re.compile(r"(?:file://|(?:^|\s|[\x22'])/(?:Users|home|private|tmp|Volumes|mnt|var)/|[A-Za-z]:[\\/]|\\\\[^\\]+\\)", re.I)
MEMBERS = {"submission.json", *(f"{key}.webp" for key in PICTURES)}


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def text(value, limit, *, optional=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(ch) < 32 for ch in value):
        raise ValueError("Enter short, printable submission text.")
    value = value.strip()
    if (not value and not optional) or PATH.search(value):
        raise ValueError("Check the submission text for missing words or personal paths.")
    return value


def portable(value, depth=0):
    if depth > 25:
        raise ValueError("This recipe is too deeply nested.")
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"source_world", "world_id", "world_dir", "file_path", "href", "url", "terrain_import"} or (key == "path" and isinstance(item, str)):
                raise ValueError("This recipe refers to files or worlds outside the submission.")
            portable(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            portable(item, depth + 1)
    elif isinstance(value, str) and (PATH.search(value) or value.startswith(("data:", "http:", "https:", "javascript:"))):
        raise ValueError("This recipe refers to files or worlds outside the submission.")


def recipe_for(kind, recipe):
    from .discover_shelves import check_recipe
    if kind not in KINDS or not isinstance(recipe, dict):
        raise ValueError("Unknown Discover submission kind.")
    portable(recipe)
    if kind == "city" and "snapshot" in recipe:
        from .city_document import portable_save
        if set(recipe) != {"snapshot"}:
            raise ValueError("Unknown Discover submission format.")
        return {"snapshot": portable_save(recipe["snapshot"])}
    if kind == "world":
        from .world_recipe import normalise_recipe
        if set(recipe) - WORLD_KEYS:
            raise ValueError("This world needs a portable generation recipe.")
        result = normalise_recipe(recipe)
        if not result["recipe"]:
            raise ValueError("This world needs a portable generation recipe.")
        return {k: v for k, v in result["recipe"].items() if k in WORLD_KEYS}
    if kind in {"scene", "tabletop"}:
        from .cartography import clean_appearance
        from .render_studio import LAYER_IDS
        if set(recipe) != ({"appearance", "setup"} if kind == "tabletop" else {"appearance"}):
            raise ValueError("Choose a saved scene for this submission.")
        appearance = recipe["appearance"]
        if not isinstance(appearance, dict) or not appearance.get("scene"):
            raise ValueError("Choose a saved scene for this submission.")
        allowed = {"scene", "objects", "object_layers", "object_groups", "lighting", "floors"}
        if set(appearance) - allowed:
            raise ValueError("This scene uses assets outside its portable drawing.")
        clean = clean_appearance(appearance, LAYER_IDS)
        result = {"appearance": {k: clean[k] for k in appearance if k in clean}}
        if kind == "tabletop":
            from .campaign_templates import setup_of
            setup = recipe["setup"]
            if not isinstance(setup, dict) or set(setup) - set(setup_of({})):
                raise ValueError("Choose a campaign template for this submission.")
            result["setup"] = setup
        return result
    if kind == "style":
        from .style_packs import clean_manifest
        manifest = clean_manifest(recipe)
        if manifest["fonts"] or manifest["symbol_packs"]:
            raise ValueError("Choose a style that uses built-in fonts and symbols.")
        return manifest
    allowed = {"city": {"seed", "population", "water", "farming"}, "dungeon": {"seed", "variant", "kind"},
               "ship": {"seed", "variant", "kind"}, "flat": {"seed", "detail", "settings"},
               "region": {"seed", "width", "height", "unit", "level", "lat", "lon", "brief", "choices", "orbit", "latitude_band"},
               "disc": {"seed", "shape", "disc", "level", "lat", "lon", "brief", "choices", "orbit", "latitude_band"}}
    if set(recipe) - allowed[kind]:
        raise ValueError("This recipe refers to files or worlds outside the submission.")
    check_recipe(kind, recipe)
    return recipe


def clean_manifest(value):
    fields = {"format", "version", "kind", "title", "pitch", "special", "credit", "consent", "recipe"}
    if not isinstance(value, dict) or set(value) != fields or value["format"] != "cvxshare" or type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("Unknown Discover submission format.")
    if value["consent"] is not True:
        raise ValueError("Consent is required to share this submission.")
    result = {**value, "recipe": recipe_for(value["kind"], value["recipe"])}
    for key, length in (("title", 80), ("pitch", 240), ("special", 500), ("credit", 80)):
        result[key] = text(value[key], length, optional=key == "credit")
    return result


def clean_picture(raw, *, submitted=False):
    if len(raw) > (MAX_PICTURE if submitted else 16 * MAX_PICTURE):
        raise ValueError("This preview picture is too large.")
    if submitted and (raw[:4] != b"RIFF" or raw[8:12] != b"WEBP"
                      or int.from_bytes(raw[4:8], "little") + 8 != len(raw)):
        raise ValueError("This preview picture could not be read.")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if ((submitted and image.format != "WEBP") or image.format not in {"PNG", "JPEG", "WEBP"}
                    or max(image.size) > (1024 if submitted else 8192) or image.width * image.height > 32_000_000
                    or getattr(image, "n_frames", 1) != 1):
                raise ValueError("Use a still picture within the preview size limit.")
            image.thumbnail((800, 800))
            clean = Image.new("RGB", image.size)
            clean.paste(image.convert("RGB"))
            buffer = io.BytesIO()
            clean.save(buffer, "WEBP", quality=78)
            return buffer.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError("This preview picture could not be read.") from exc


def pack(manifest, pictures):
    manifest = clean_manifest(manifest)
    payload = json.dumps(manifest, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(payload) > MAX_JSON or set(pictures) != set(PICTURES):
        raise ValueError("Use one small recipe and four preview pictures.")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("submission.json", payload)
        for key in PICTURES:
            archive.writestr(key + ".webp", clean_picture(pictures[key]))
    return out.getvalue()


def unpack(data):
    if len(data) > MAX_FILE:
        raise ValueError("This Discover submission exceeds the size limit.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) != len(MEMBERS) or {item.filename for item in entries} != MEMBERS:
                raise ValueError("A submission holds only submission.json and four WebP pictures.")
            for item in entries:
                if (item.flag_bits & 1 or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or item.file_size > (MAX_JSON if item.filename == "submission.json" else MAX_PICTURE)
                        or (item.external_attr >> 16) & 0o170000 not in (0, 0o100000)):
                    raise ValueError("Unsupported entry in Discover submission.")
            manifest = clean_manifest(json.loads(archive.read("submission.json")))
            pictures = {key: clean_picture(archive.read(key + ".webp"), submitted=True) for key in PICTURES}
    except (zipfile.BadZipFile, zlib.error, UnicodeError, RecursionError, TypeError, KeyError) as exc:
        raise ValueError("This Discover submission could not be read.") from exc
    return manifest, pictures


def views(raw):
    """The full sheet and closer readings of its centre and opposite corners."""
    source = clean_picture(raw)
    with Image.open(io.BytesIO(source)) as image:
        w, h = image.size
        boxes = ((0, 0, w, h), (0, 0, max(1, w*2//3), max(1, h*2//3)),
                 (w//3, h//3, w, h), (w//6, h//6, max(1, w*5//6), max(1, h*5//6)))
        pictures = {}
        for key, box in zip(PICTURES, boxes):
            stream = io.BytesIO()
            image.crop(box).save(stream, "WEBP", quality=80)
            pictures[key] = stream.getvalue()
        return pictures


def world_source(folder):
    from . import region_worlds, world_recipe
    from .manifest import load_manifest, read_json
    folder = Path(folder)
    manifest = load_manifest(str(folder)) or {}
    cfg = read_json(str(folder / "world_config.json"), {}) or {}
    seed = manifest.get("seed", cfg.get("seed"))
    region = manifest.get(region_worlds.MANIFEST_KEY)
    title = manifest.get("name") or "World"
    if region:
        if region.get("drawn") or not region.get("region"):
            raise ValueError("This world needs a portable generation recipe.")
        kind = "disc" if region.get("disc") else "region"
        recipe = {k: region[k] for k in ("brief", "level", "choices", "latitude_band", "orbit") if k in region}
        lat, lon = region["centre"]
        recipe.update(seed=seed, lat=lat, lon=lon)
        if kind == "disc":
            recipe.update(shape="disc", disc=region["disc"])
        else:
            recipe.update({k: region["size"][k] for k in ("width", "height", "unit")})
        main = Path(region_worlds.card_paths(str(folder), region["region"])[0])
    elif (folder / "flat_world.json").is_file():
        from studio_routes.flat_worlds import SHEET_FIELDS
        flat_recipe = read_json(str(folder / "world_recipe.json"), {}) or {}
        kind, recipe = "flat", {"settings": {k: cfg[k] for k in SHEET_FIELDS if k in cfg},
                                "detail": flat_recipe.get("tier") or "sketch", "seed": seed}
        main = folder / "maps/biomes.png"
    else:
        raw = world_recipe.build_recipe(str(folder), embed_terrain=False, preserve_world=False)
        if raw.get("terrain_import") or raw.get("geologic_history_id"):
            raise ValueError("This world needs a portable generation recipe.")
        kind, recipe = "world", {k: v for k, v in raw.items() if k in WORLD_KEYS}
        from .data_sheets import ensure
        ensure(str(folder), "02_biomes.png")
        main = folder / "02_biomes.png"
    from .collection_artwork import render_card
    pictures = views(main.read_bytes())
    if kind == "flat":
        extras = {"globe": folder / "maps/sunlight.png", "plate": folder / "maps/relief.png"}
    else:
        extras = {"globe": folder / "03_globes.png"}
        if region:
            cached = sorted(main.parent.glob("*/atlas/**/region-*-thumb.png"))
            if cached:
                extras["plate"] = cached[0]
        else:
            if not any((folder / "plates").glob("*.webp")):
                ensure(str(folder), "01_relief.png")
            extras["plate"] = next(iter(sorted((folder / "plates").glob("*.webp"))), folder / "01_relief.png")
    for key, path in extras.items():
        if path.is_file():
            pictures[key] = clean_picture(path.read_bytes())
    card = {"id": "card_" + str(recipe.get("seed", 0)).zfill(32), "edition": "common", "name": title,
            "seed": seed, "traits": [], "origin": "discover"}
    pictures["card"] = clean_picture(render_card(card, main))
    return kind, title, recipe, pictures


def scene_source(identifier):
    from . import map_documents, one_page_dungeon, scene_projects, site_builder
    folder = scene_projects.resolve(identifier)
    site = one_page_dungeon.gather(identifier)
    title = site["name"]
    record = site.get("record")
    if record:
        kind = "ship" if record["kind"] in site_builder.VESSELS else "dungeon"
        recipe = {key: record[key] for key in ("seed", "kind", "variant")}
    else:
        kind = "scene"
        source = map_documents.read_document(folder, "composition")["settings"]["appearance"]
        if (source.get("reference") or {}).get("data") or source.get("assets"):
            raise ValueError("This scene uses assets outside its portable drawing.")
        recipe = {"appearance": {k: source[k] for k in ("scene", "objects", "object_layers", "object_groups", "lighting")
                                 if k in source}}
    return kind, title, recipe, views(one_page_dungeon.render(site, thumbnail=True))


def prepare(body, worlds_root):
    from studio_routes.request import resolve_world_directory
    kind = body.get("kind")
    if kind == "city":
        raw = body.get("picture")
        if not isinstance(raw, str) or len(raw) > MAX_PICTURE * 4:
            raise ValueError("This preview picture is too large.")
        title, recipe = body["title"], body["recipe"]
        pictures = views(base64.b64decode(raw, validate=True))
    elif kind == "scene":
        kind, title, recipe, pictures = scene_source(body.get("scene_id"))
    else:
        folder, error = resolve_world_directory(str(worlds_root), str(body.get("world_id") or ""))
        if error:
            raise ValueError("Open a saved world first.")
        if kind == "world":
            kind, title, recipe, pictures = world_source(folder)
        elif kind == "style":
            from . import style_packs
            from .web_assets import WebAssets
            raw, _summary = style_packs.export_bytes(folder)
            recipe, _packs, _fonts = style_packs.read_pack(raw)
            title = recipe["name"]
            picture = WebAssets.default().read("assets/map-looks/" + recipe["map_look"]["map_style"] + ".webp")
            pictures = views(picture[0])
        elif kind == "tabletop":
            from . import campaign, campaign_templates, map_documents, scene_projects, one_page_dungeon
            saved = campaign.load_campaigns(folder, create_default=False)
            active = next((c for c in saved["campaigns"] if c["id"] == saved["active_id"]), None)
            if not active:
                raise ValueError("Choose a campaign template for this submission.")
            linked = scene_projects.listing(body["world_id"])["scenes"]
            if not body.get("scene_id"):
                return {"scenes": [{"id": s["id"], "name": s["name"]} for s in linked]}
            scene_id = body["scene_id"]
            if not any(s["id"] == scene_id for s in linked):
                raise ValueError("Choose a saved scene for this submission.")
            source = map_documents.read_document(scene_projects.resolve(scene_id), "composition")["settings"]["appearance"]
            if (source.get("reference") or {}).get("data") or source.get("assets"):
                raise ValueError("This scene uses assets outside its portable drawing.")
            recipe = {"setup": campaign_templates.setup_of(active), "appearance": {
                k: source[k] for k in ("scene", "objects", "object_layers", "object_groups", "lighting") if k in source}}
            title = active["name"]
            pictures = views(one_page_dungeon.render(one_page_dungeon.gather(scene_id), thumbnail=True))
        else:
            raise ValueError("Unknown Discover submission kind.")
    recipe = recipe_for(kind, recipe)
    if len(json.dumps(recipe).encode()) > MAX_JSON:
        raise ValueError("Use one small recipe and four preview pictures.")
    return {"kind": kind, "title": title, "recipe": recipe,
            "pictures": {key: encoded(value) for key, value in pictures.items()}}
