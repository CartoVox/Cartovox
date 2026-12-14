"""Native VTT exporters beside Foundry: Fantasy Grounds Unity (.mod),
Owlbear Rodeo 2.0 (scene + fog JSON pack), and Roll20 (Updated Dynamic Lighting
Mod/API wall script + 70px grid-aligned WebP pack).

All three exporters accept either scene geometry (walls, doors, terrain
occluders, lights, story pins, map PNG) or a saved world folder (world map +
gazetteer/hotspot story pins), using only standard-library XML/JSON/ZIP and
bundled Pillow.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import math
import os
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from PIL import Image

ROLL20_GRID_PX = 70
DEFAULT_GRID_PX = 140
_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _slug(value: str, fallback: str = "cartovox_map") -> str:
    s = _SAFE_SLUG_RE.sub("_", str(value or "").strip()).strip("._-")
    return s[:60] or fallback


def _stable_uuid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://cartovox.local/vtt/{seed}"))


def _image_dimensions(image_bytes: bytes) -> Tuple[int, int]:
    with Image.open(io.BytesIO(image_bytes)) as img:
        return int(img.width), int(img.height)


def _normalize_png(image_bytes: bytes) -> Tuple[bytes, int, int]:
    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGBA")
        w, h = rgb.size
        buf = io.BytesIO()
        rgb.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), w, h


def _grid_aligned_webp(image_bytes: bytes, source_grid_px: float = DEFAULT_GRID_PX,
                       target_grid_px: int = ROLL20_GRID_PX) -> Tuple[bytes, int, int, int, int, float]:
    """Scale and pad an image so its dimensions are exact multiples of Roll20's 70px grid.

    Returns ``(webp_bytes, out_w, out_h, cols, rows, scale_factor)``.
    """
    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGB")
        src_w, src_h = rgb.size
        grid = max(8.0, float(source_grid_px or DEFAULT_GRID_PX))
        scale = float(target_grid_px) / grid
        scaled_w = max(target_grid_px, int(round(src_w * scale)))
        scaled_h = max(target_grid_px, int(round(src_h * scale)))
        cols = max(1, int(math.ceil(scaled_w / float(target_grid_px))))
        rows = max(1, int(math.ceil(scaled_h / float(target_grid_px))))
        out_w = cols * target_grid_px
        out_h = rows * target_grid_px
        resized = rgb.resize((scaled_w, scaled_h), Image.Resampling.LANCZOS)
        if scaled_w != out_w or scaled_h != out_h:
            canvas = Image.new("RGB", (out_w, out_h), (18, 20, 24))
            canvas.paste(resized, (0, 0))
            resized = canvas
        buf = io.BytesIO()
        resized.save(buf, format="WEBP", quality=88, method=4)
        return buf.getvalue(), out_w, out_h, cols, rows, scale


def _norm_wall_segments(walls: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Normalise wall/door/terrain occluder inputs into a unified pixel list.

    Accepts either Foundry-style ``{"c": [x1, y1, x2, y2], "door": 0|1|2, "ds": 0|1|2}``
    or polyline-style ``{"points": [[x, y], ...], "kind": "wall"|"door"|"terrain", ...}``.
    """
    out: List[Dict[str, Any]] = []
    for idx, row in enumerate(walls or ()):
        if not isinstance(row, Mapping):
            continue
        if isinstance(row.get("points"), (list, tuple)) and len(row["points"]) >= 2:
            pts = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in row["points"] if len(p) >= 2]
            if len(pts) < 2:
                continue
            kind = str(row.get("kind") or "wall").strip().lower()
            if kind not in ("wall", "door", "terrain", "window", "secret"):
                kind = "wall"
            out.append({
                "id": str(row.get("id") or f"occ_{idx + 1}"),
                "kind": kind,
                "points": pts,
                "closed": bool(row.get("closed", kind == "terrain")),
                "is_open": bool(row.get("is_open", False)),
                "is_locked": bool(row.get("is_locked", False)),
            })
        elif isinstance(row.get("c"), (list, tuple)) and len(row["c"]) == 4:
            x1, y1, x2, y2 = [round(float(v), 2) for v in row["c"]]
            door_code = int(row.get("door") or 0)
            if not door_code and not row.get("sight", row.get("sense", 20)) and not row.get("light", 20):
                # A Foundry wall that blocks movement only (a barrel, a low
                # wall): these tabletops' walls all block sight, so a token
                # would be blind behind a barrel. It stays in the picture.
                continue
            ds_code = int(row.get("ds") or 0)
            kind = "door" if door_code == 1 else ("secret" if door_code == 2 else "wall")
            out.append({
                "id": str(row.get("id") or f"wall_{idx + 1}"),
                "kind": kind,
                "points": [[x1, y1], [x2, y2]],
                "closed": False,
                "is_open": ds_code == 1,
                "is_locked": ds_code == 2,
            })
    return out


def _norm_lights(lights: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for idx, row in enumerate(lights or ()):
        if not isinstance(row, Mapping):
            continue
        cfg = row.get("config") if isinstance(row.get("config"), Mapping) else {}
        x = row.get("x")
        y = row.get("y")
        if x is None or y is None:
            continue
        bright = float(row.get("bright", cfg.get("bright", 20.0)) or 20.0)
        dim = float(row.get("dim", cfg.get("dim", bright * 2.0)) or (bright * 2.0))
        color = str(row.get("color") or cfg.get("color") or "#ffd28a").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = "#ffd28a"
        out.append({
            "id": str(row.get("id") or f"light_{idx + 1}"),
            "x": round(float(x), 2),
            "y": round(float(y), 2),
            "bright": round(max(0.0, bright), 2),
            "dim": round(max(bright, dim), 2),
            "color": color.lower(),
        })
    return out


def _norm_pins(pins: Sequence[Mapping[str, Any]], width: int, height: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for idx, row in enumerate(pins or ()):
        if not isinstance(row, Mapping):
            continue
        label = str(row.get("label") or row.get("text") or row.get("name") or f"Pin {idx + 1}").strip()[:120]
        body = str(row.get("body") or row.get("description") or row.get("text") or "").strip()[:2000]
        if row.get("px") is not None and row.get("py") is not None:
            px, py = float(row["px"]), float(row["py"])
        elif row.get("x") is not None and row.get("y") is not None:
            rx, ry = float(row["x"]), float(row["y"])
            # Accept either percentage (0..100 with percent flag) or pixel coords
            if row.get("percent"):
                px, py = rx / 100.0 * width, ry / 100.0 * height
            else:
                px, py = rx, ry
        else:
            continue
        out.append({
            "id": str(row.get("id") or f"pin_{idx + 1}"),
            "label": label,
            "body": body or label,
            "x": round(max(0.0, min(float(width), px)), 2),
            "y": round(max(0.0, min(float(height), py)), 2),
        })
    return out


# ==========================================================================
# 1. Fantasy Grounds Unity (.mod)
# ==========================================================================

def fgu_module(image_png: bytes, *, name: str = "CartoVox Map",
               grid_px: int = DEFAULT_GRID_PX,
               walls: Sequence[Mapping[str, Any]] = (),
               terrain: Sequence[Mapping[str, Any]] = (),
               lights: Sequence[Mapping[str, Any]] = (),
               pins: Sequence[Mapping[str, Any]] = (),
               author: str = "CartoVox") -> bytes:
    """Build a Fantasy Grounds Unity .mod (ZIP) archive with definition.xml, db.xml,
    XML occluders (wall/door/terrain), lights, and linked encounter story pins.

    FGU image layer coordinates are centered at the image midpoint with +Y upward:
    ``fx = px - width/2``, ``fy = height/2 - py``.
    """
    png_bytes, width, height = _normalize_png(image_png)
    slug = _slug(name)
    bitmap_rel = f"images/{slug}.png"
    grid = max(10, int(grid_px or DEFAULT_GRID_PX))

    all_occluders = _norm_wall_segments(walls) + _norm_wall_segments(
        [{**t, "kind": "terrain", "closed": True} for t in (terrain or ())]
    )
    norm_lights = _norm_lights(lights)
    norm_pins = _norm_pins(pins, width, height)

    def to_fgu(px: float, py: float) -> Tuple[float, float]:
        return round(px - width / 2.0, 2), round(height / 2.0 - py, 2)

    # definition.xml
    def_root = ET.Element("root", {"version": "4.5", "dataversion": "20230911", "release": "8.1|CoreRPG:6"})
    ET.SubElement(def_root, "name").text = name[:120]
    ET.SubElement(def_root, "displayname").text = name[:120]
    ET.SubElement(def_root, "category").text = "Maps"
    ET.SubElement(def_root, "author").text = author[:80]
    ET.SubElement(def_root, "ruleset").text = "Any"
    definition_xml = b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(def_root, encoding="utf-8")

    # db.xml
    db_root = ET.Element("root", {"version": "4.5", "dataversion": "20230911", "release": "8.1|CoreRPG:6"})
    image_sec = ET.SubElement(db_root, "image")
    img_rec = ET.SubElement(image_sec, "id-00001")
    ET.SubElement(img_rec, "name", {"type": "string"}).text = name[:120]
    img_el = ET.SubElement(img_rec, "image", {"type": "image"})
    ET.SubElement(img_el, "grid").text = "on"
    ET.SubElement(img_el, "gridsize").text = f"{grid},{grid}"
    ET.SubElement(img_el, "gridoffset").text = "0,0"
    ET.SubElement(img_el, "gridsnap").text = "on"
    ET.SubElement(img_el, "lighting").text = "on"
    ET.SubElement(img_el, "los").text = "on"

    layers_el = ET.SubElement(img_el, "layers")
    layer_el = ET.SubElement(layers_el, "layer")
    ET.SubElement(layer_el, "name").text = name[:120]
    ET.SubElement(layer_el, "id").text = "0"
    ET.SubElement(layer_el, "parentid").text = "-1"
    ET.SubElement(layer_el, "type").text = "image"
    ET.SubElement(layer_el, "bitmap").text = bitmap_rel
    ET.SubElement(layer_el, "matrix").text = "1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1"

    occluders_el = ET.SubElement(layer_el, "occluders")
    for idx, occ in enumerate(all_occluders, 1):
        occ_el = ET.SubElement(occluders_el, "occluder")
        ET.SubElement(occ_el, "id").text = str(idx)
        coords: List[str] = []
        for px, py in occ["points"]:
            fx, fy = to_fgu(px, py)
            coords.append(f"{fx},{fy}")
        ET.SubElement(occ_el, "points").text = ",".join(coords)
        kind = occ["kind"]
        if kind == "door":
            ET.SubElement(occ_el, "door").text = "true"
            ET.SubElement(occ_el, "closed").text = "false" if occ["is_open"] else "true"
            ET.SubElement(occ_el, "locked").text = "true" if occ["is_locked"] else "false"
        elif kind == "secret":
            ET.SubElement(occ_el, "secret").text = "true"
            ET.SubElement(occ_el, "closed").text = "false" if occ["is_open"] else "true"
        elif kind == "terrain":
            ET.SubElement(occ_el, "terrain").text = "true"
            ET.SubElement(occ_el, "closedpolygon").text = "true"
        elif kind == "window":
            ET.SubElement(occ_el, "window").text = "true"
        else:
            ET.SubElement(occ_el, "wall").text = "true"
            if occ["closed"]:
                ET.SubElement(occ_el, "closedpolygon").text = "true"

    if norm_lights:
        lights_el = ET.SubElement(layer_el, "lights")
        for idx, lt in enumerate(norm_lights, 1):
            lt_el = ET.SubElement(lights_el, "light")
            ET.SubElement(lt_el, "id").text = str(idx)
            fx, fy = to_fgu(lt["x"], lt["y"])
            ET.SubElement(lt_el, "position").text = f"{fx},{fy}"
            # FGU uses AARRGGBB hex without '#'
            ET.SubElement(lt_el, "color").text = "FF" + lt["color"].lstrip("#").upper()
            ET.SubElement(lt_el, "bright").text = str(lt["bright"])
            ET.SubElement(lt_el, "dim").text = str(lt["dim"])
            ET.SubElement(lt_el, "falloff").text = "0.5"
            ET.SubElement(lt_el, "type").text = "point"

    encounter_sec = ET.SubElement(db_root, "encounter")
    shortcuts_el = ET.SubElement(img_el, "shortcuts")
    for idx, pin in enumerate(norm_pins, 1):
        rec_id = f"id-{idx:05d}"
        enc_rec = ET.SubElement(encounter_sec, rec_id)
        ET.SubElement(enc_rec, "name", {"type": "string"}).text = pin["label"]
        ft = ET.SubElement(enc_rec, "text", {"type": "formattedtext"})
        for para in pin["body"].split("\n\n"):
            if para.strip():
                ET.SubElement(ft, "p").text = para.strip()
        sc_el = ET.SubElement(shortcuts_el, "shortcut")
        fx, fy = to_fgu(pin["x"], pin["y"])
        ET.SubElement(sc_el, "x").text = str(fx)
        ET.SubElement(sc_el, "y").text = str(fy)
        ET.SubElement(sc_el, "class").text = "encounter"
        ET.SubElement(sc_el, "recordname").text = f"encounter.{rec_id}"

    db_xml = b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(db_root, encoding="utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("definition.xml", definition_xml)
        zf.writestr("db.xml", db_xml)
        zf.writestr(bitmap_rel, png_bytes)
    return buf.getvalue()


# ==========================================================================
# 2. Owlbear Rodeo 2.0 scene + fog JSON pack (.zip)
# ==========================================================================

def owlbear_pack(image_png: bytes, *, name: str = "CartoVox Map",
                 grid_px: int = DEFAULT_GRID_PX,
                 walls: Sequence[Mapping[str, Any]] = (),
                 terrain: Sequence[Mapping[str, Any]] = (),
                 lights: Sequence[Mapping[str, Any]] = (),
                 pins: Sequence[Mapping[str, Any]] = ()) -> bytes:
    """Build an Owlbear Rodeo 2.0 scene + fog JSON pack (.zip).

    Follows Owlbear Rodeo 2.0's documented Scene / Image / Curve (FOG layer) /
    Text (NOTE layer) item data structures.
    """
    png_bytes, width, height = _normalize_png(image_png)
    slug = _slug(name)
    img_rel = f"images/{slug}.png"
    dpi = max(10, int(grid_px or DEFAULT_GRID_PX))

    all_occluders = _norm_wall_segments(walls) + _norm_wall_segments(
        [{**t, "kind": "terrain", "closed": True} for t in (terrain or ())]
    )
    norm_lights = _norm_lights(lights)
    norm_pins = _norm_pins(pins, width, height)

    items: List[Dict[str, Any]] = [
        {
            "id": _stable_uuid(f"map:{slug}"),
            "type": "IMAGE",
            "name": name[:120],
            "layer": "MAP",
            "locked": True,
            "visible": True,
            "position": {"x": 0, "y": 0},
            "rotation": 0,
            "scale": {"x": 1, "y": 1},
            "zIndex": 0,
            "image": {
                "width": width,
                "height": height,
                "mime": "image/png",
                "url": img_rel,
            },
            "grid": {
                "dpi": dpi,
                "offset": {"x": 0, "y": 0},
            },
            "text": {"richText": [], "plainText": "", "style": {}},
            "metadata": {"cartovox/source": "map"},
        }
    ]

    fog_count = 0
    for idx, occ in enumerate(all_occluders, 1):
        if occ["kind"] == "door" and occ["is_open"]:
            continue
        fog_count += 1
        items.append({
            "id": _stable_uuid(f"fog:{slug}:{idx}"),
            "type": "CURVE",
            "name": f"{occ['kind'].capitalize()} {idx}",
            "layer": "FOG",
            "locked": True,
            "visible": True,
            "position": {"x": 0, "y": 0},
            "rotation": 0,
            "scale": {"x": 1, "y": 1},
            "zIndex": idx,
            "points": [{"x": p[0], "y": p[1]} for p in occ["points"]],
            "style": {
                "closed": bool(occ["closed"]),
                "fillColor": "#000000" if occ["closed"] else "transparent",
                "fillOpacity": 0.9 if occ["closed"] else 0.0,
                "strokeColor": "#000000",
                "strokeOpacity": 1.0,
                "strokeWidth": 5,
                "strokeDash": [12, 8] if occ["kind"] == "door" else [],
                "tension": 0,
            },
            "metadata": {
                "cartovox/occluderKind": occ["kind"],
                "cartovox/locked": bool(occ["is_locked"]),
            },
        })

    for idx, lt in enumerate(norm_lights, 1):
        radius_px = round((lt["dim"] / 5.0) * dpi, 2)
        items.append({
            "id": _stable_uuid(f"light:{slug}:{idx}"),
            "type": "SHAPE",
            "name": f"Light {idx}",
            "layer": "PROP",
            "locked": False,
            "visible": True,
            "position": {"x": lt["x"], "y": lt["y"]},
            "rotation": 0,
            "scale": {"x": 1, "y": 1},
            "zIndex": 1000 + idx,
            "shapeType": "CIRCLE",
            "width": round(radius_px * 2.0, 2),
            "height": round(radius_px * 2.0, 2),
            "style": {
                "fillColor": lt["color"],
                "fillOpacity": 0.22,
                "strokeColor": lt["color"],
                "strokeOpacity": 0.65,
                "strokeWidth": 2,
                "strokeDash": [],
            },
            "metadata": {
                "cartovox/light": {"brightFt": lt["bright"], "dimFt": lt["dim"], "color": lt["color"]},
            },
        })

    for idx, pin in enumerate(norm_pins, 1):
        items.append({
            "id": _stable_uuid(f"note:{slug}:{idx}"),
            "type": "TEXT",
            "name": pin["label"],
            "layer": "NOTE",
            "locked": False,
            "visible": False,  # GM-only by default
            "position": {"x": pin["x"], "y": pin["y"]},
            "rotation": 0,
            "scale": {"x": 1, "y": 1},
            "zIndex": 2000 + idx,
            "text": {
                "plainText": f"{pin['label']}\n{pin['body']}" if pin["body"] != pin["label"] else pin["label"],
                "richText": [{"type": "paragraph", "children": [{"text": pin["label"]}]}],
                "style": {
                    "fillColor": "#f5eedc",
                    "fillOpacity": 1,
                    "strokeColor": "#1b1d24",
                    "strokeOpacity": 1,
                    "strokeWidth": 1,
                    "textAlign": "CENTER",
                    "textAlignVertical": "MIDDLE",
                    "fontFamily": "Roboto",
                    "fontSize": 18,
                    "fontWeight": 600,
                    "lineHeight": 1.25,
                    "padding": 8,
                },
                "type": "PLAIN",
                "width": "AUTO",
                "height": "AUTO",
            },
            "metadata": {"cartovox/pinId": pin["id"]},
        })

    scene_doc = {
        "schemaVersion": 2,
        "id": _stable_uuid(f"scene:{slug}"),
        "name": name[:120],
        "grid": {
            "dpi": dpi,
            "type": "SQUARE",
            "measurement": "CHEBYSHEV",
            "scale": "5ft",
            "style": {
                "lineType": "SOLID",
                "lineOpacity": 0.35,
                "lineColor": "LIGHT",
                "lineWidth": 1,
            },
        },
        "fog": {
            "style": {
                "color": "#111319",
                "strokeWidth": 5,
            },
            "filled": False,
        },
        "items": items,
    }
    manifest = {
        "format": "owlbear-rodeo-scene-pack",
        "schemaVersion": 2,
        "name": name[:120],
        "sceneFile": "scene.json",
        "imageFile": img_rel,
        "gridDpi": dpi,
        "width": width,
        "height": height,
        "fogShapeCount": fog_count,
        "lightCount": len(norm_lights),
        "markerCount": len(norm_pins),
    }
    readme = (
        f"{name} — Owlbear Rodeo 2.0 Scene + Fog Pack\n\n"
        f"Contents:\n"
        f"- {img_rel} ({width}×{height} px, {dpi} px/grid)\n"
        f"- scene.json (Owlbear Rodeo 2.0 Scene, MAP image, {fog_count} FOG occluders, "
        f"{len(norm_lights)} lights, {len(norm_pins)} GM NOTE markers)\n"
        f"- manifest.json\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("scene.json", json.dumps(scene_doc, ensure_ascii=False, indent=2))
        zf.writestr(img_rel, png_bytes)
        zf.writestr("README.txt", readme)
    return buf.getvalue()


# ==========================================================================
# 3. Roll20 dynamic-lighting wall script + grid-aligned WebP pack (.zip)
# ==========================================================================

def roll20_pack(image_png: bytes, *, name: str = "CartoVox Map",
                grid_px: int = DEFAULT_GRID_PX,
                walls: Sequence[Mapping[str, Any]] = (),
                terrain: Sequence[Mapping[str, Any]] = (),
                lights: Sequence[Mapping[str, Any]] = (),
                pins: Sequence[Mapping[str, Any]] = ()) -> bytes:
    """Build a Roll20 Updated Dynamic Lighting Mod/API script + 70px grid-aligned WebP pack."""
    webp_bytes, out_w, out_h, cols, rows, scale = _grid_aligned_webp(image_png, grid_px, ROLL20_GRID_PX)
    slug = _slug(name)
    webp_rel = f"images/{slug}.webp"
    src_w, src_h = _image_dimensions(image_png)

    all_occluders = _norm_wall_segments(walls) + _norm_wall_segments(
        [{**t, "kind": "terrain", "closed": True} for t in (terrain or ())]
    )
    norm_lights = _norm_lights(lights)
    norm_pins = _norm_pins(pins, src_w, src_h)

    r20_walls: List[Dict[str, Any]] = []
    r20_doors: List[Dict[str, Any]] = []
    for occ in all_occluders:
        pts = [[round(p[0] * scale, 2), round(p[1] * scale, 2)] for p in occ["points"]]
        if occ["closed"] and len(pts) >= 3 and pts[0] != pts[-1]:
            pts.append(list(pts[0]))
        if occ["kind"] in ("door", "secret"):
            r20_doors.append({
                "id": occ["id"],
                "secret": occ["kind"] == "secret",
                "isOpen": bool(occ["is_open"]),
                "isLocked": bool(occ["is_locked"]),
                "points": pts,
            })
        else:
            r20_walls.append({
                "id": occ["id"],
                "kind": occ["kind"],
                "points": pts,
            })

    r20_lights = [
        {
            "x": round(lt["x"] * scale, 2),
            "y": round(lt["y"] * scale, 2),
            "bright": lt["bright"],
            "dim": lt["dim"],
            "color": lt["color"],
        }
        for lt in norm_lights
    ]
    r20_pins = [
        {
            "label": pin["label"],
            "body": pin["body"],
            "x": round(pin["x"] * scale, 2),
            "y": round(pin["y"] * scale, 2),
        }
        for pin in norm_pins
    ]

    payload_json = json.dumps({
        "name": name[:120],
        "gridPx": ROLL20_GRID_PX,
        "cols": cols,
        "rows": rows,
        "width": out_w,
        "height": out_h,
        "walls": r20_walls,
        "doors": r20_doors,
        "lights": r20_lights,
        "pins": r20_pins,
    }, ensure_ascii=False, indent=2)

    script_js = (
        f"// CartoVox Roll20 Updated Dynamic Lighting Importer — {name}\n"
        f"// Grid-aligned to {cols}x{rows} units ({out_w}x{out_h} px at 70px/unit).\n"
        f"// Paste into Roll20 Mod (API) Scripts, upload {webp_rel} onto the Map layer,\n"
        f"// set the page size to {cols}x{rows} units, then run !cartovox-import in chat.\n"
        "(function cartovoxRoll20DynamicLighting() {\n"
        "  'use strict';\n"
        f"  const DATA = {payload_json};\n\n"
        "  function createPathV2(pageId, pts, stroke) {\n"
        "    if (!pts || pts.length < 2) return null;\n"
        "    const xs = pts.map(p => p[0]);\n"
        "    const ys = pts.map(p => p[1]);\n"
        "    const minX = Math.min.apply(null, xs);\n"
        "    const maxX = Math.max.apply(null, xs);\n"
        "    const minY = Math.min.apply(null, ys);\n"
        "    const maxY = Math.max.apply(null, ys);\n"
        "    const cx = (minX + maxX) / 2;\n"
        "    const cy = (minY + maxY) / 2;\n"
        "    const rel = pts.map(p => [+(p[0] - cx).toFixed(2), +(p[1] - cy).toFixed(2)]);\n"
        "    return createObj('pathv2', {\n"
        "      _pageid: pageId,\n"
        "      layer: 'walls',\n"
        "      shape: 'pol',\n"
        "      x: +cx.toFixed(2),\n"
        "      y: +cy.toFixed(2),\n"
        "      points: JSON.stringify(rel),\n"
        "      stroke: stroke || '#ff9900',\n"
        "      stroke_width: 5,\n"
        "      fill: 'transparent',\n"
        "      barrierType: 'wall',\n"
        "    });\n"
        "  }\n\n"
        "  function createDoorObj(pageId, d) {\n"
        "    if (!d.points || d.points.length < 2) return null;\n"
        "    const [p1, p2] = d.points;\n"
        "    const cx = (p1[0] + p2[0]) / 2;\n"
        "    const cy = (p1[1] + p2[1]) / 2;\n"
        "    return createObj('door', {\n"
        "      _pageid: pageId,\n"
        "      x: +cx.toFixed(2),\n"
        "      y: +cy.toFixed(2),\n"
        "      path: JSON.stringify({ handle0: { x: p1[0] - cx, y: p1[1] - cy }, handle1: { x: p2[0] - cx, y: p2[1] - cy } }),\n"
        "      color: d.secret ? '#aa44ff' : '#44cc88',\n"
        "      isOpen: !!d.isOpen,\n"
        "      isLocked: !!d.isLocked,\n"
        "      isSecret: !!d.secret,\n"
        "    });\n"
        "  }\n\n"
        "  on('chat:message', function handleCartoVoxImport(msg) {\n"
        "    if (msg.type !== 'api' || !/^!cartovox-import\\b/i.test(msg.content)) return;\n"
        "    if (!playerIsGM(msg.playerid)) { sendChat('CartoVox', '/w ' + msg.who + ' GM permission required.'); return; }\n"
        "    const pageId = Campaign().get('playerpageid');\n"
        "    const page = getObj('page', pageId);\n"
        "    if (!page) return;\n"
        "    page.set({ width: DATA.cols, height: DATA.rows, dynamic_lighting_enabled: true, showlighting: true });\n"
        "    DATA.walls.forEach(w => createPathV2(pageId, w.points, w.kind === 'terrain' ? '#44aaee' : '#ff9900'));\n"
        "    DATA.doors.forEach(d => createDoorObj(pageId, d));\n"
        "    DATA.lights.forEach(lt => createObj('graphic', {\n"
        "      _pageid: pageId, _subtype: 'token', layer: 'walls', left: lt.x, top: lt.y, width: 35, height: 35,\n"
        "      name: 'CartoVox Light', emits_bright_light: true, bright_light_distance: lt.bright,\n"
        "      emits_low_light: true, low_light_distance: lt.dim, lightColor: lt.color,\n"
        "      imgsrc: 'https://s3.amazonaws.com/files.d20.io/images/4277467/iQYjFOsYC5JsuOPUCI9RGA/thumb.png?1401938659',\n"
        "    }));\n"
        "    DATA.pins.forEach(pin => createObj('text', {\n"
        "      _pageid: pageId, layer: 'gmlayer', left: pin.x, top: pin.y, text: pin.label, font_size: 16, color: '#ffffff',\n"
        "    }));\n"
        "    sendChat('CartoVox', `/w gm Imported ${DATA.walls.length} walls, ${DATA.doors.length} doors, ${DATA.lights.length} lights, and ${DATA.pins.length} GM pins.`);\n"
        "  });\n"
        "}());\n"
    )

    manifest = {
        "format": "roll20-dynamic-lighting-pack",
        "name": name[:120],
        "grid_px": ROLL20_GRID_PX,
        "grid_cols": cols,
        "grid_rows": rows,
        "pixel_width": out_w,
        "pixel_height": out_h,
        "image_file": webp_rel,
        "script_file": "roll20-dynamic-lighting.js",
        "walls": len(r20_walls),
        "doors": len(r20_doors),
        "lights": len(r20_lights),
        "pins": len(r20_pins),
    }
    readme = (
        f"{name} — Roll20 Dynamic Lighting + Grid-Aligned WebP Pack\n\n"
        f"1. Create a Roll20 page sized {cols} × {rows} units ({out_w} × {out_h} px at 70 px/unit).\n"
        f"2. Upload {webp_rel} onto the Map & Background layer and align to top-left.\n"
        f"3. Paste roll20-dynamic-lighting.js into your game's Mod (API) Scripts and run !cartovox-import in chat.\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("roll20-dynamic-lighting.js", script_js)
        zf.writestr(webp_rel, webp_bytes)
        zf.writestr("README.txt", readme)
    return buf.getvalue()


# ==========================================================================
# World-level convenience exports (beside world/foundry_module.py)
# ==========================================================================

def _world_map_and_pins(world_dir: str) -> Tuple[bytes, str, List[Dict[str, Any]]]:
    from .manifest import read_json
    cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    # A built world's name is in its manifest; its config holds only the
    # settings it was built with.
    world_name = str(manifest.get("name") or cfg.get("name")
                     or os.path.basename(os.path.realpath(world_dir)) or "CartoVox World")

    # The pins below are placed by longitude and latitude, so the picture is
    # the whole world drawn plain (equirectangular), as the Foundry module's
    # is: a flat world's own sheet, or a globe's saved relief source. None
    # of the names this used to look for is written by a build, so every
    # VTT export of a real world was refused.
    from .planar_grid import sheet_of
    if not sheet_of(world_dir) and not os.path.isfile(
            os.path.join(world_dir, "projection_sources", "01_relief.png")) and os.path.isfile(
            os.path.join(world_dir, "world_data.npz")):
        from .projection import render_saved_projection_source
        render_saved_projection_source(world_dir, "relief")
    img_bytes: Optional[bytes] = None
    for candidate in ("world_map.png", "maps/relief.png", "projection_sources/01_relief.png",
                      "01_relief.png"):
        p = os.path.join(world_dir, candidate)
        if os.path.isfile(p):
            with open(p, "rb") as fh:
                img_bytes = fh.read()
            break
    if not img_bytes:
        raise FileNotFoundError("Complete and save the world map before exporting to a VTT.")

    width, height = _image_dimensions(img_bytes)
    pins: List[Dict[str, Any]] = []
    try:
        from .gazetteer import build_gazetteer_index
        entries = build_gazetteer_index(world_dir, write_cache=False).get("entries") or []
    except Exception:  # noqa: BLE001
        entries = []

    for row in entries[:120]:
        lat, lon = row.get("lat"), row.get("lon")
        if lat is None or lon is None:
            continue
        px = (float(lon) + 180.0) / 360.0 * width
        py = (90.0 - float(lat)) / 180.0 * height
        pins.append({
            "id": str(row.get("id") or f"gz_{len(pins) + 1}"),
            "label": str(row.get("name") or "Place"),
            # "Capital · Hold of Mearhawald · Tropical savanna", not the
            # index's category id ("cities").
            "body": str(row.get("subtitle") or row.get("kind_label") or row.get("name") or ""),
            "x": round(px, 2),
            "y": round(py, 2),
        })

    # Include saved world hotspots if present.
    hotspots = read_json(os.path.join(world_dir, "world_hotspots.json"), {}) or {}
    for row in (hotspots.get("pins") or hotspots.get("hotspots") or [])[:60]:
        if not isinstance(row, Mapping):
            continue
        if row.get("x") is not None and row.get("y") is not None:
            pins.append({
                "id": str(row.get("id") or f"hs_{len(pins) + 1}"),
                "label": str(row.get("label") or row.get("name") or "Hotspot"),
                "body": str(row.get("note") or row.get("description") or ""),
                "x": float(row["x"]),
                "y": float(row["y"]),
                "percent": True,
            })

    return img_bytes, world_name, pins


def export_world_vtt(world_dir: str, platform: str) -> Dict[str, Any]:
    """Export a saved world map, its story pins, and any composed character/creature tokens
    for FGU (.mod), Owlbear Rodeo, or Roll20."""
    from .token_composer import export_vtt_tokens
    kind = str(platform or "").strip().lower()
    img_bytes, world_name, pins = _world_map_and_pins(world_dir)
    slug = _slug(world_name)
    if kind == "fgu":
        raw = fgu_module(img_bytes, name=world_name, grid_px=DEFAULT_GRID_PX, pins=pins)
        dl = f"{slug}_fgu.mod"
    elif kind == "owlbear":
        raw = owlbear_pack(img_bytes, name=world_name, grid_px=DEFAULT_GRID_PX, pins=pins)
        dl = f"{slug}_owlbear.zip"
    elif kind == "roll20":
        raw = roll20_pack(img_bytes, name=world_name, grid_px=DEFAULT_GRID_PX, pins=pins)
        dl = f"{slug}_roll20.zip"
    else:
        raise ValueError(f"Unsupported VTT target: {platform}")
    vtt_tokens = export_vtt_tokens(world_dir, size_px=ROLL20_GRID_PX * 2 if kind == "roll20" else DEFAULT_GRID_PX)
    if vtt_tokens:
        buf = io.BytesIO(raw)
        with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as zf:
            for tok in vtt_tokens:
                zf.writestr(tok["filename"], tok["bytes"])
        raw = buf.getvalue()
    return {"bytes": raw, "download_name": dl, "content_type": "application/zip"}
