"""Fly a bounded sequence of oblique cameras over a saved artwork bundle."""
from __future__ import annotations

import io
import json
import math
from pathlib import Path
import tempfile
import zipfile

import numpy as np
from PIL import Image, ImageOps

from . import oblique, render_studio
from .ui_text import Text

FPS = 10
STEPS = 10
SIZE = (480, 270)
BACKGROUND = (27, 33, 41)
FORMATS = {"webp": "image/webp", "zip": "application/zip", "mp4": "video/mp4"}


def cameras(points):
    if not isinstance(points, list) or not 2 <= len(points) <= 8:
        raise ValueError(Text("Choose between two and eight camera positions."))
    keys = []
    for point in points:
        if not isinstance(point, dict):
            raise ValueError(Text("Invalid camera position."))
        key = []
        for field, low, high in (("x", 0, 1), ("y", 0, 1), ("pitch", 0, 75), ("zoom", 1, 5)):
            value = point.get(field)
            if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(Text("Invalid camera position."))
            key.append(float(value))
        keys.append(np.array(key))
    for start, end in zip(keys, keys[1:]):
        for i in range(STEPS):
            t = i / STEPS
            yield start + (end - start) * t * t * (3 - 2 * t)
    yield keys[-1]


def frames(sheet, heights, metres, poses):
    w, h = sheet.size
    source = Image.fromarray(np.asarray(heights, dtype=np.float32))
    relief = oblique.exaggeration_for(heights, rows=h, pitch_deg=58,
                                      metres_per_pixel=metres)
    for x, y, pitch, zoom in poses:
        span = min(w, h * SIZE[0] / SIZE[1]) / zoom
        depth = span * SIZE[1] / SIZE[0]
        left = min(max(x*w - span/2, 0), w-span)
        top = min(max(y*h - depth/2, 0), h-depth)
        box = (left, top, min(w, left+span), min(h, top+depth))
        ground = source.resize(SIZE, Image.Resampling.BILINEAR, box)
        colour = sheet.resize(SIZE, Image.Resampling.BILINEAR, box)
        view = oblique.project_sheet(np.asarray(colour), np.asarray(ground),
                                     pitch_deg=pitch, metres_per_pixel=metres * span / SIZE[0],
                                     exaggeration=relief, sea_level=0, supersample=1,
                                     sky=(*BACKGROUND, 255))
        yield ImageOps.pad(Image.fromarray(view["image"]).convert("RGB"), SIZE,
                           color=BACKGROUND)


def export(world_dir, name, points, fmt):
    if fmt not in FORMATS:
        raise ValueError(Text("Choose WebP, PNG frames or MP4."))
    poses = list(cameras(points))
    bundle = Path(render_studio.resolve_render(world_dir, name))
    doc = json.loads((bundle / "render_manifest.json").read_text(encoding="utf-8"))
    layers = [r for r in doc["layers"] if r["id"] not in render_studio.FLAT_FURNITURE]
    if not layers or doc.get("tiled") or (doc.get("coordinates") or {}).get("space") == "local":
        raise ValueError(Text("Choose a terrain sheet for the flyover."))
    art = render_studio.flatten({**doc, "layers": layers}, str(bundle)).convert("RGBA")
    art.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
    heights, metres = render_studio.sheet_elevation(render_studio.Source(world_dir),
        {**doc, "resolution": {"width": art.width, "height": art.height}})
    sequence = frames(art, heights, metres, poses)
    out = io.BytesIO()
    if fmt == "webp":
        first = next(sequence)
        first.save(out, "WEBP", save_all=True, append_images=list(sequence), duration=1000//FPS, loop=0)
    elif fmt == "zip":
        with zipfile.ZipFile(out, "w") as archive:
            for i, image in enumerate(sequence, 1):
                with archive.open(f"frame-{i:04}.png", "w") as file:
                    image.save(file, "PNG")
    else:
        from .animation_exports import encode_mp4
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "flyover.mp4"
            encode_mp4(destination, sequence, FPS, lambda: None)
            return destination.read_bytes()
    return out.getvalue()
