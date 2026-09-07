"""Original vector map decorations shared by the editor and bundle renderer.

These are author artwork, never settlements or solved terrain. Geometry is
expressed around an object's center and transformed in absolute sheet space.
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageColor, ImageDraw


def path(points, closed=False, fill=False):
    return {"points": points, "closed": closed, "fill": fill}


SYMBOLS = {
    "mountain": {"label": "Mountain", "paths": [path([[-1,.8],[0,-1],[1,.8]], True, True), path([[-.35,-.35],[-.1,-.15],[0,-.4],[.25,-.1],[.4,-.25]])]},
    "tree": {"label": "Pine tree", "paths": [path([[0,.5],[0,1]]), path([[-.8,.65],[0,-1],[.8,.65]], True, True), path([[-.55,.15],[.55,.15]])]},
    "castle": {"label": "Castle", "paths": [path([[-1,.9],[-1,-.7],[-.7,-.7],[-.7,-.4],[-.4,-.4],[-.4,-.7],[.4,-.7],[.4,-.4],[.7,-.4],[.7,-.7],[1,-.7],[1,.9]], True, True), path([[-.25,.9],[-.25,.2],[.25,.2],[.25,.9]])]},
    "house": {"label": "Village house", "paths": [path([[-.7,-.1],[-.7,.9],[.7,.9],[.7,-.1]], True, True), path([[-1,0],[0,-1],[1,0]], True, True), path([[-.2,.9],[-.2,.3],[.2,.3],[.2,.9]])]},
    "ruins": {"label": "Ruins", "paths": [path([[-1,.9],[-1,-.5],[-.6,-.7],[-.4,-.3],[-.1,-.6],[.1,-.1],[.7,-.3],[.7,.9]], True, True), path([[-.65,.9],[-.65,.25],[-.25,.25],[-.25,.9]]), path([[.85,.6],[1,.9]])]},
    "ship": {"label": "Sailing ship", "paths": [path([[-1,.5],[-.6,.9],[.65,.9],[1,.5]], True, True), path([[0,.5],[0,-1]]), path([[.1,-.9],[.1,.3],[.85,.3]], True, True), path([[-.15,-.7],[-.15,.3],[-.8,.3]], True, True)]},
    "camp": {"label": "Camp", "paths": [path([[-1,.8],[0,-.8],[1,.8]], True, True), path([[-.4,.8],[0,-.3],[.4,.8]]), path([[-.15,-1],[.2,-.6]])]},
    "banner": {"label": "Banner", "paths": [path([[-.65,1],[-.65,-1]]), path([[-.65,-1],[1,-1],[.55,-.4],[1,.2],[-.65,.2]], True, True)]},
    "rectangle": {"label": "Rectangle", "paths": [path([[-1,-1],[1,-1],[1,1],[-1,1]], True, True)]},
    "ellipse": {"label": "Ellipse", "paths": [path([[round(math.cos(i*math.tau/64),6),round(math.sin(i*math.tau/64),6)] for i in range(64)], True, True)]},
    "arrow": {"label": "Arrow", "paths": [path([[-1,0],[1,0]]), path([[.4,-.45],[1,0],[.4,.45]])]},
    "line": {"label": "Straight line", "paths": [path([[-1,0],[1,0]])]},
}

DEFAULT = {"kind": "mountain", "name": "Mountain", "x": 50, "y": 50, "size": 2,
           "aspect": 1, "angle": 0, "flip": False, "opacity": 1, "visible": True,
           "locked": False, "stroke": "#493d30", "fill": "#eee0bb", "width": 1.5}


def clean_objects(value):
    from .cartography import _number
    if not isinstance(value, list) or len(value) > 200:
        raise ValueError("use at most 200 map objects")
    result, seen = [], set()
    for entry in value:
        if not isinstance(entry, dict) or set(entry) - (set(DEFAULT) | {"id"}):
            raise ValueError("unknown map object option")
        item = {**DEFAULT, **entry}
        identifier = item.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", identifier) or identifier in seen:
            raise ValueError("invalid or duplicate map object ID")
        seen.add(identifier)
        if item["kind"] not in SYMBOLS:
            raise ValueError("unknown map object symbol")
        if not isinstance(item["name"], str) or not item["name"].strip() or len(item["name"]) > 80 or any(ord(c) < 32 for c in item["name"]):
            raise ValueError("map objects need a printable name of 1–80 characters")
        item["name"] = item["name"].strip()
        for key in ("visible", "locked", "flip"):
            if not isinstance(item[key], bool):
                raise ValueError(f"object {key} must be true or false")
        for key, lo, hi in (("x",0,100),("y",0,100),("size",.25,10),("aspect",.25,4),
                            ("angle",-180,180),("opacity",0,1),("width",.25,8)):
            if isinstance(item[key], bool):
                raise ValueError(f"object {key} must be a number")
            item[key] = _number(item[key], lo, hi, f"object {key}")
        for key in ("stroke", "fill"):
            if key == "fill" and item[key] == "none":
                continue
            if not isinstance(item[key], str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", item[key]):
                raise ValueError(f"object {key} must be a six-digit color")
            item[key] = item[key].lower()
        result.append(item)
    return result


def geometry(item, width, height):
    angle = math.radians(item["angle"])
    rotate = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    scale = width * item["size"] / 200
    factors = [scale * item["aspect"] * (-1 if item["flip"] else 1), scale]
    origin = [width * item["x"] / 100, height * item["y"] / 100]
    return [(np.asarray(p["points"]) * factors @ rotate.T + origin, p)
            for p in SYMBOLS[item["kind"]]["paths"]]


def render_objects(window, cache):
    width, height = (window.plan["resolution"][k] for k in ("width", "height"))
    key = "map_object_geometry"
    if key not in cache:
        cache[key] = [(item, geometry(item, width, height)) for item in window.plan["appearance"]["objects"] if item["visible"]]
    image = Image.new("RGBA", window.size)
    ox, oy = window.origin
    for item, paths in cache[key]:
        weight = max(1, round(width / 1000 * item["width"]))
        points = np.concatenate([points for points, _ in paths])
        left = max(ox, math.floor(points[:,0].min()) - weight - 2)
        top = max(oy, math.floor(points[:,1].min()) - weight - 2)
        right = min(ox+window.size[0], math.ceil(points[:,0].max())+weight+3)
        bottom = min(oy+window.size[1], math.ceil(points[:,1].max())+weight+3)
        if right <= left or bottom <= top:
            continue
        sprite = Image.new("RGBA", (right-left, bottom-top))
        draw = ImageDraw.Draw(sprite)
        stroke = ImageColor.getrgb(item["stroke"]) + (255,)
        fill = None if item["fill"] == "none" else ImageColor.getrgb(item["fill"]) + (255,)
        for points, spec in paths:
            local = [tuple(p) for p in np.rint(points).astype(int) - [left, top]]
            if spec["closed"]:
                if spec["fill"] and fill:
                    draw.polygon(local, fill=fill)
                local.append(local[0])
            draw.line(local, fill=stroke, width=weight, joint="curve")
        if item["opacity"] < 1:
            sprite.putalpha(sprite.getchannel("A").point(lambda a: round(a*item["opacity"])))
        image.alpha_composite(sprite, (left-ox, top-oy))
    return np.asarray(image)


def svg_document(appearance, width, height):
    """Standalone editable object layer, with no linked art, code or fonts."""
    root = ET.Element("svg", {"xmlns":"http://www.w3.org/2000/svg", "width":str(width), "height":str(height), "viewBox":f"0 0 {width} {height}"})
    ET.SubElement(root, "desc").text = "Atlas author decorations; not simulated terrain or settlement data. Apply the composition global filter after combining layers."
    style = appearance.get("layer_styles", {}).get("objects", {})
    parent = ET.SubElement(root, "g", {"opacity":str(style.get("opacity", 1))})
    for item in appearance["objects"]:
        group = ET.SubElement(parent, "g", {"id": "object-"+item["id"], "opacity":str(item["opacity"]), "display":"inline" if item["visible"] else "none"})
        ET.SubElement(group, "title").text = item["name"]
        for points, spec in geometry(item, width, height):
            ET.SubElement(group, "polygon" if spec["closed"] else "polyline", {
                "points":" ".join(f"{x:.4f},{y:.4f}" for x,y in points),
                "stroke":style.get("color",item["stroke"]),
                "fill":style.get("color",item["fill"]) if spec["fill"] and item["fill"] != "none" else "none",
                "stroke-width":str(max(1,round(width/1000*item["width"]))),
                "stroke-linejoin":"round"})
    return ET.tostring(root, encoding="unicode")
