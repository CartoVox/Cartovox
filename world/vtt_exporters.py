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
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from PIL import Image

ROLL20_GRID_PX = 70
DEFAULT_GRID_PX = 140
_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")


#: Letters that are one letter, not a letter and a mark, in plain ASCII.
_ASCII = str.maketrans({"ß": "ss", "æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "œ": "oe", "Œ": "OE", "ł": "l",
                        "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ı": "i"})


def _slug(value: str, fallback: str = "cartovox_map") -> str:
    """The name of a file inside a pack, in plain ASCII: "Terra Ñova" is
    ``Terra_Nova``, and a name in another alphabet is ``fallback`` (the pack
    itself is saved under the name as it is written)."""
    plain = unicodedata.normalize("NFKD", str(value or "").translate(_ASCII))
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    s = _SAFE_SLUG_RE.sub("_", plain.strip()).strip("._-")
    return s[:60] or fallback


def _stable_uuid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://cartovox.local/vtt/{seed}"))


def _image_dimensions(image_bytes: bytes) -> Tuple[int, int]:
    with Image.open(io.BytesIO(image_bytes)) as img:
        return int(img.width), int(img.height)


def _normalize_png(image_bytes: bytes) -> Tuple[bytes, int, int]:
    with Image.open(io.BytesIO(image_bytes)) as img:
        if img.format == "PNG" and img.mode in ("RGB", "RGBA"):
            return bytes(image_bytes), int(img.width), int(img.height)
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
        body = str(row.get("body") or row.get("description") or row.get("text") or "").strip()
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


#: What XML 1.0 has no place for: control characters, and half of a character
#: outside the basic plane, as cutting a label at a length leaves.
_NOT_XML = re.compile(r"[\x00-\x08\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _xml_text(value: Any) -> str:
    """An author's words as an XML file may hold them. A line break pasted
    from Word (a vertical tab) stays a line break."""
    return _NOT_XML.sub("", str(value).replace("\x0b", "\n"))


# ==========================================================================
# 1. Fantasy Grounds Unity (.mod)
# ==========================================================================

def fgu_module(image_png: bytes, *, name: str = "CartoVox Map",
               grid_px: int = DEFAULT_GRID_PX,
               walls: Sequence[Mapping[str, Any]] = (),
               terrain: Sequence[Mapping[str, Any]] = (),
               lights: Sequence[Mapping[str, Any]] = (),
               pins: Sequence[Mapping[str, Any]] = (),
               author: str = "CartoVox", grid_distance: float = 5.0) -> bytes:
    """Build a Fantasy Grounds Unity .mod (ZIP) archive with definition.xml, db.xml,
    XML occluders (wall/door/terrain), lights, and linked encounter story pins.

    FGU image layer coordinates are centered at the image midpoint with +Y upward:
    ``fx = px - width/2``, ``fy = height/2 - py``, to one decimal place.

    An occluder says what it is with empty tags: none is a wall,
    ``toggleable`` a door (``closed`` while it is shut), ``allow_vision`` a
    window and ``terrain`` an object seen but not seen past. FGU shows every
    toggleable occluder as a door to the players, so a secret door is a plain
    wall with a game master's pin on it. A light's ``range`` is its bright and
    dim radius in grid squares, each with its falloff; ``grid_distance`` is
    what one square of the lights' own unit is.
    """
    png_bytes, width, height = _normalize_png(image_png)
    slug = _slug(name)
    name, author = _xml_text(name).strip() or "CartoVox Map", _xml_text(author)
    bitmap_rel = f"images/{slug}.png"
    grid = max(10, int(grid_px or DEFAULT_GRID_PX))

    all_occluders = _norm_wall_segments(walls) + _norm_wall_segments(
        [{**t, "kind": "terrain", "closed": True} for t in (terrain or ())]
    )
    norm_lights = _norm_lights(lights)
    norm_pins = _norm_pins(pins, width, height)

    def to_fgu(px: float, py: float) -> Tuple[float, float]:
        # "+ 0.0" writes minus zero as zero.
        return round(px - width / 2.0, 1) + 0.0, round(height / 2.0 - py, 1) + 0.0

    norm_pins += [{
        "id": f"secret_{idx}", "label": "Secret door",
        "body": "The wall here is a secret door. Once it is found, change this piece of the wall into a door.",
        "x": sum(p[0] for p in occ["points"]) / len(occ["points"]),
        "y": sum(p[1] for p in occ["points"]) / len(occ["points"]),
    } for idx, occ in enumerate(all_occluders, 1) if occ["kind"] == "secret"]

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
    # Lighting with no light, or sight with nothing to block it, is a black map.
    ET.SubElement(img_el, "lighting").text = "on" if norm_lights else "off"
    ET.SubElement(img_el, "los").text = "on" if all_occluders else "off"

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
        points = [list(p) for p in occ["points"]]
        if occ["closed"] and points[0] != points[-1]:
            points.append(points[0])
        for px, py in points:
            fx, fy = to_fgu(px, py)
            coords.append(f"{fx},{fy}")
        ET.SubElement(occ_el, "points").text = ",".join(coords)
        kind = occ["kind"]
        tags = {"door": ("toggleable",) if occ["is_open"] else ("toggleable", "closed"),
                "window": ("toggleable", "closed", "allow_vision"),
                "terrain": ("terrain",)}.get(kind, ())
        for tag in tags:
            ET.SubElement(occ_el, tag)

    if norm_lights:
        lights_el = ET.SubElement(layer_el, "lights")
        for idx, lt in enumerate(norm_lights, 1):
            lt_el = ET.SubElement(lights_el, "light")
            ET.SubElement(lt_el, "id").text = str(idx)
            fx, fy = to_fgu(lt["x"], lt["y"])
            ET.SubElement(lt_el, "position").text = f"{fx},{fy}"
            # Alpha first: #AARRGGBB.
            ET.SubElement(lt_el, "color").text = "#ff" + lt["color"].lstrip("#").lower()
            bright, dim = (round(lt[key] / (float(grid_distance) or 5.0), 2) for key in ("bright", "dim"))
            ET.SubElement(lt_el, "range").text = f"{bright},0.75,{dim},0.5"
            ET.SubElement(lt_el, "on")

    encounter_sec = ET.SubElement(db_root, "encounter")
    shortcuts_el = ET.SubElement(img_el, "shortcuts")
    for idx, pin in enumerate(norm_pins, 1):
        rec_id = f"id-{idx:05d}"
        enc_rec = ET.SubElement(encounter_sec, rec_id)
        ET.SubElement(enc_rec, "name", {"type": "string"}).text = _xml_text(pin["label"]).strip()
        ft = ET.SubElement(enc_rec, "text", {"type": "formattedtext"})
        for para in _xml_text(pin["body"]).split("\n\n"):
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
                 pins: Sequence[Mapping[str, Any]] = (),
                 grid_distance: float = 5.0, grid_units: str = "ft") -> bytes:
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
            "text": {"richText": [], "plainText": "", "style": {}, "type": "PLAIN", "width": "AUTO", "height": "AUTO"},
            "textItemType": "LABEL",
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
        radius_px = round((lt["dim"] / (float(grid_distance) or 5.0)) * dpi, 2)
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
                "cartovox/light": {"bright": lt["bright"], "dim": lt["dim"], "units": grid_units, "color": lt["color"]},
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
            "scale": f"{float(grid_distance):g}{grid_units}",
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
                pins: Sequence[Mapping[str, Any]] = (),
                grid_distance: float = 5.0, grid_units: str = "ft") -> bytes:
    """Build a Roll20 Updated Dynamic Lighting Mod/API script + 70px grid-aligned WebP pack.

    The script writes objects the way Roll20's own UniversalVTTImporter does:
    a ``pathv2``'s points are measured from the top left of its own box and
    its ``x``/``y`` are the middle of that box; a ``door``'s ``y``, and its
    handles', count up the page, so they are negated; and a game still on
    Roll20's older table takes the older ``path`` for both.
    """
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
        "scaleNumber": float(grid_distance),
        "scaleUnits": grid_units,
        # With nothing to block or give light, lighting is a black page.
        "lighting": bool(r20_walls or r20_doors or r20_lights),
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
        "  const jumpgate = () => Campaign().get('release') === 'jumpgate';\n\n"
        "  function createWall(pageId, pts, stroke) {\n"
        "    if (!pts || pts.length < 2) return null;\n"
        "    const xs = pts.map(p => p[0]);\n"
        "    const ys = pts.map(p => p[1]);\n"
        "    const minX = Math.min.apply(null, xs);\n"
        "    const maxX = Math.max.apply(null, xs);\n"
        "    const minY = Math.min.apply(null, ys);\n"
        "    const maxY = Math.max.apply(null, ys);\n"
        "    const cx = +((minX + maxX) / 2).toFixed(2);\n"
        "    const cy = +((minY + maxY) / 2).toFixed(2);\n"
        "    const rel = pts.map(p => [+(p[0] - minX).toFixed(2), +(p[1] - minY).toFixed(2)]);\n"
        "    const shared = { pageid: pageId, layer: 'walls', stroke: stroke || '#ff9900', stroke_width: 5, fill: 'transparent' };\n"
        "    if (jumpgate()) {\n"
        "      return createObj('pathv2', Object.assign(shared, { shape: 'pol', x: cx, y: cy, points: JSON.stringify(rel), barrierType: 'wall' }));\n"
        "    }\n"
        "    return createObj('path', Object.assign(shared, {\n"
        "      left: cx, top: cy, width: maxX - minX, height: maxY - minY,\n"
        "      path: JSON.stringify(rel.map((p, i) => [i ? 'L' : 'M', p[0], p[1]])),\n"
        "    }));\n"
        "  }\n\n"
        "  function createDoor(pageId, d) {\n"
        "    if (!d.points || d.points.length < 2) return null;\n"
        "    const [p1, p2] = d.points;\n"
        "    if (!jumpgate()) return d.isOpen ? null : createWall(pageId, d.points, d.secret ? '#aa44ff' : '#44cc88');\n"
        "    const cx = (p1[0] + p2[0]) / 2;\n"
        "    const cy = (p1[1] + p2[1]) / 2;\n"
        "    const handle = p => ({ x: +(p[0] - cx).toFixed(2), y: +(cy - p[1]).toFixed(2) });\n"
        "    return createObj('door', {\n"
        "      pageid: pageId,\n"
        "      x: +cx.toFixed(2),\n"
        "      y: -cy.toFixed(2),\n"
        "      path: { handle0: handle(p1), handle1: handle(p2) },\n"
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
        "    page.set({ width: DATA.cols, height: DATA.rows, scale_number: DATA.scaleNumber, scale_units: DATA.scaleUnits });\n"
        "    if (DATA.lighting) page.set({ dynamic_lighting_enabled: true });\n"
        "    DATA.walls.forEach(w => createWall(pageId, w.points, w.kind === 'terrain' ? '#44aaee' : '#ff9900'));\n"
        "    DATA.doors.forEach(d => createDoor(pageId, d));\n"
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

#: The most places a pack pins. A page of every place of a world this full
#: opens slowly; the pack's own list says when some were left out.
MAX_WORLD_PINS = 5000


def world_picture(world_dir: str, view: str = "relief") -> str:
    """The path of the plain picture of the whole world a tabletop shows.

    The saved relief source has one pixel a cell, so a sketch was a map 360
    pixels across. The same view is drawn from the world's own fields at up
    to four pixels a cell, as the World map draws it.
    """
    from .planar_grid import sheet_of
    if sheet_of(world_dir):
        return os.path.join(world_dir, "maps", f"{view}.png")
    single = os.path.join(world_dir, "projection_sources",
                          "01_relief.png" if view == "relief" else "02_biomes.png")
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return single
    from .upsample import sharp_source
    try:
        return sharp_source(world_dir, view)
    except (OSError, KeyError, ValueError):
        pass    # a view this world keeps no field for
    if not os.path.isfile(single):
        from .projection import render_saved_projection_source
        render_saved_projection_source(world_dir, view)
    return single


def _world_map_and_pins(world_dir: str) -> Tuple[bytes, str, List[Dict[str, Any]], float]:
    """The world's picture, its name, its places as pins on that picture, and
    the kilometres one pixel is (on the equator)."""
    from .manifest import read_json
    from .planar_grid import sheet_of
    cfg = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    # A built world's name is in its manifest; its config holds only the
    # settings it was built with.
    world_name = str(manifest.get("name") or cfg.get("name")
                     or os.path.basename(os.path.realpath(world_dir)) or "CartoVox World")

    # The pins below are placed by longitude and latitude, so the picture is
    # the whole world drawn plain (equirectangular), as the Foundry module's
    # is: a flat world's own sheet, or a globe's relief.
    path = next((name for name in ("world_map.png", os.path.join("maps", "relief.png"))
                 if os.path.isfile(os.path.join(world_dir, name))), None)
    path = os.path.join(world_dir, path) if path else world_picture(world_dir)
    if not os.path.isfile(path):
        path = os.path.join(world_dir, "01_relief.png")
    img_bytes = b""
    if os.path.isfile(path):
        with open(path, "rb") as fh:
            img_bytes = fh.read()
    if not img_bytes:
        raise FileNotFoundError("Complete and save the world map before exporting to a VTT.")

    width, height = _image_dimensions(img_bytes)
    rows: List[Dict[str, Any]] = []
    # The author's own pins come first: a capped or crowded map keeps them. A
    # pin of one regional map belongs to that map's sheet, not to this one.
    hotspots = read_json(os.path.join(world_dir, "world_hotspots.json"), {}) or {}
    for row in hotspots.get("pins") or []:
        if not isinstance(row, Mapping) or row.get("map"):
            continue
        target = row.get("target") if isinstance(row.get("target"), Mapping) else {}
        rows.append({"id": row.get("id"), "label": row.get("label") or row.get("name") or "Pin", "kind": "Story pin",
                     "body": row.get("note") or target.get("name") or target.get("title") or "",
                     "lat": row.get("lat"), "lon": row.get("lon")})
    try:
        from .gazetteer import build_gazetteer_index
        entries = build_gazetteer_index(world_dir, write_cache=False).get("entries") or []
    except Exception:  # noqa: BLE001
        entries = []
    # "Capital · Hold of Mearhawald · Tropical savanna", not the index's
    # category id ("cities").
    rows += [{"id": row.get("id"), "label": row.get("name") or "Place", "kind": row.get("kind_label") or "",
              "body": row.get("subtitle") or row.get("kind_label") or row.get("name") or "",
              "lat": row.get("lat"), "lon": row.get("lon")} for row in entries]
    pins: List[Dict[str, Any]] = []
    for row in rows:
        if row["lat"] is None or row["lon"] is None:
            continue
        pins.append({
            **row, "id": str(row["id"] or f"pin_{len(pins) + 1}"), "label": str(row["label"]), "body": str(row["body"]),
            "x": round((float(row["lon"]) + 180.0) / 360.0 * width, 2),
            "y": round((90.0 - float(row["lat"])) / 180.0 * height, 2),
        })
    sheet = sheet_of(world_dir)
    around = float(sheet.width_km) if sheet else 2.0 * math.pi * float(cfg.get("radius_km") or 6371.0)
    return img_bytes, world_name, pins, around / width


def _apart(pins: Sequence[Mapping[str, Any]], size: float) -> List[Dict[str, Any]]:
    """The pins whose names can be read: each one that does not lie over a
    name already kept, in their own order."""
    kept: List[Dict[str, Any]] = []
    boxes: Dict[Tuple[int, int], List[Tuple[float, float, float]]] = {}
    tall, block = size * 1.4, size * 12
    for pin in pins:
        half = len(str(pin["label"])) * size * 0.3
        x, y = float(pin["x"]), float(pin["y"])
        cells = [(col, row) for col in range(int((x - half) // block), int((x + half) // block) + 1)
                 for row in range(int((y - tall) // block), int((y + tall) // block) + 1)]
        if any(abs(x - ox) < half + ohalf and abs(y - oy) < tall
               for cell in cells for ox, oy, ohalf in boxes.get(cell, ())):
            continue
        for cell in cells:
            boxes.setdefault(cell, []).append((x, y, half))
        kept.append(dict(pin))
    return kept


def _places_csv(pins: Sequence[Mapping[str, Any]], scale: float = 1.0) -> bytes:
    """Every place of the pack with where it is, for a spreadsheet."""
    import csv
    out = io.StringIO()
    table = csv.writer(out)
    table.writerow(["name", "kind", "about", "latitude", "longitude", "x_px", "y_px"])
    for pin in pins:
        table.writerow([pin["label"], pin["kind"], pin["body"], pin["lat"], pin["lon"],
                        round(pin["x"] * scale, 1), round(pin["y"] * scale, 1)])
    # The mark a spreadsheet reads as "these letters are UTF-8".
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")


def export_world_vtt(world_dir: str, platform: str) -> Dict[str, Any]:
    """Export a saved world map, its story pins, and any composed character/creature tokens
    for FGU (.mod), Owlbear Rodeo, or Roll20."""
    from .download_names import clean_name
    from .token_composer import export_vtt_tokens
    kind = str(platform or "").strip().lower()
    if kind not in ("fgu", "owlbear", "roll20"):
        raise ValueError(f"Unsupported VTT target: {platform}")
    img_bytes, world_name, places, km_per_px = _world_map_and_pins(world_dir)
    grid = ROLL20_GRID_PX
    # One square's side in kilometres, to three figures.
    square = km_per_px * grid
    square = round(square, 2 - int(math.floor(math.log10(square)))) if square > 0 else 1.0
    extras: Dict[str, bytes] = {}
    if kind == "fgu":
        # A Fantasy Grounds pin is a small mark that opens its story, so the
        # map holds them all.
        raw = fgu_module(img_bytes, name=world_name, grid_px=grid, pins=places[:MAX_WORLD_PINS])
        ending = "fgu.mod"
    else:
        # These two letter each place's name on the map, so a name that would
        # lie over another is left to the list beside it.
        pins = _apart(places, 18.0)[:MAX_WORLD_PINS]
        pack = owlbear_pack if kind == "owlbear" else roll20_pack
        raw = pack(img_bytes, name=world_name, grid_px=grid, pins=pins, grid_distance=square, grid_units="km")
        ending = f"{kind}.zip"
        extras["places.csv"] = _places_csv(places)
        extras["PLACES.txt"] = (
            f"{len(pins)} of {len(places)} places are lettered on the map, where their names do not lie over "
            "one another.\nplaces.csv lists every place with its latitude, longitude and position on the picture.\n"
            f"One grid square is {square:g} km at the equator.\n").encode("utf-8")
    for tok in export_vtt_tokens(world_dir, size_px=ROLL20_GRID_PX * 2 if kind == "roll20" else DEFAULT_GRID_PX):
        extras[tok["filename"]] = tok["bytes"]
    if extras:
        buf = io.BytesIO(raw)
        with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as zf:
            for filename, data in extras.items():
                zf.writestr(filename, data)
        raw = buf.getvalue()
    # The name as the author wrote it: "Terra Ñova & Sons_owlbear.zip".
    return {"bytes": raw, "download_name": f"{clean_name(world_name) or 'cartovox_map'}_{ending}",
            "content_type": "application/zip"}
