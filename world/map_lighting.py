"""Authored sheet-space lighting for local scenes and illustrated maps."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import numpy as np
from PIL import ImageColor


MAX_LIGHTS = 32
DEFAULT = {
    "enabled": False,
    "darkness": .45,
    "shade": "#172033",
    "lights": [],
}
LIGHT_DEFAULT = {
    "id": "",
    "name": "Light",
    "x": 50,
    "y": 50,
    "radius": 14,
    "intensity": .8,
    "softness": .7,
    "color": "#ffd58a",
}
IDENTIFIER = re.compile(r"[a-zA-Z0-9_-]{1,80}")


def _color(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError(f"{label} must be a six-digit hex color")
    return value.lower()


def clean(value):
    """Validate a portable lighting rig; missing fields migrate to defaults."""
    from .cartography import _number
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - set(DEFAULT):
        raise ValueError("invalid lighting settings")
    result = {**DEFAULT, **value}
    if not isinstance(result["enabled"], bool):
        raise ValueError("lighting enabled must be true or false")
    result["darkness"] = _number(result["darkness"], 0, .95, "lighting darkness")
    result["shade"] = _color(result["shade"], "lighting shade")
    if not isinstance(result["lights"], list) or len(result["lights"]) > MAX_LIGHTS:
        raise ValueError("use at most 32 light sources")
    seen, lights = set(), []
    for raw in result["lights"]:
        if not isinstance(raw, dict) or set(raw) - set(LIGHT_DEFAULT) or "id" not in raw:
            raise ValueError("invalid light source")
        item = {**LIGHT_DEFAULT, **raw}
        if not isinstance(item["id"], str) or not IDENTIFIER.fullmatch(item["id"]) or item["id"] in seen:
            raise ValueError("invalid or duplicate light source ID")
        if (not isinstance(item["name"], str) or not item["name"].strip()
                or len(item["name"]) > 80 or any(ord(char) < 32 for char in item["name"])):
            raise ValueError("light sources need a printable name of 1–80 characters")
        for key, low, high in (("x", 0, 100), ("y", 0, 100), ("radius", .5, 100),
                               ("intensity", 0, 1), ("softness", 0, 1)):
            if isinstance(item[key], bool):
                raise ValueError("light source values must be numbers")
            item[key] = _number(item[key], low, high, f"light source {key}")
        item["color"] = _color(item["color"], "light source color")
        item["name"] = item["name"].strip()
        seen.add(item["id"])
        lights.append(item)
    result["lights"] = lights
    return result


def _influence(item, xs, ys, width, height):
    cx, cy = item["x"] * width / 100, item["y"] * height / 100
    radius = max(.5, item["radius"] * width / 100)
    distance = np.hypot(xs - cx, ys - cy)
    inner = radius * (1 - item["softness"])
    if item["softness"]:
        t = np.clip((distance - inner) / max(radius - inner, 1e-9), 0, 1)
        falloff = 1 - t * t * (3 - 2 * t)
    else:
        falloff = (distance <= radius).astype(np.float32)
    return falloff.astype(np.float32) * item["intensity"]


def sight_segments(appearance, width, height):
    """The segments that block sight and light on a width x height sheet.

    As web/render-sight.js blockers and world/vtt_export.py scene_features
    read a scene: a door that is not open blocks, a shape at least eye height
    blocks along its own lines, anything lower or flat does not. Only the
    floor the scene shows counts, and only its visible layers.
    """
    from .map_objects import DOOR_SPAN, effective, geometry, transform_points
    from .scene_height import UNIT_METRES
    from .vtt_export import EYE_LEVEL_M

    unit_m = UNIT_METRES.get((appearance.get("scene") or {}).get("unit", "ft"), UNIT_METRES["ft"])
    shown = {layer["id"]: layer.get("visible", True) for layer in appearance.get("object_layers") or []}
    segments = []

    def add(points):
        points = np.asarray(points, dtype=np.float64)
        if len(points) >= 2:
            segments.extend(np.stack((points[:-1], points[1:]), axis=1))

    for raw in appearance.get("objects") or []:
        item = effective(raw, appearance)
        if not item["visible"] or not shown.get(item.get("layer", "base"), True):
            continue
        if item["kind"] == "door":
            if item.get("door_state", "closed") != "open":
                add(transform_points(item, DOOR_SPAN, width, height))
            continue
        if float(item.get("height") or 0.0) * unit_m < EYE_LEVEL_M:
            continue
        if item["kind"] == "art":
            corners = [[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]]
            add(transform_points(item, corners, width, height))
            continue
        for points, spec in geometry(item, width, height):
            points = np.asarray(points, dtype=np.float64)
            if spec.get("closed") and len(points):
                points = np.vstack((points, points[:1]))
            add(points)
    return np.asarray(segments, dtype=np.float64).reshape(-1, 2, 2)


def _visible(x, y, segments, width, height):
    """web/render-sight.js visible: a ray to either side of every corner,
    each stopped at the nearest segment or the box's edge, in angle order."""
    edges = np.array([[[0, 0], [width, 0]], [[width, 0], [width, height]],
                      [[width, height], [0, height]], [[0, height], [0, 0]]], dtype=np.float64)
    every = np.concatenate((segments, edges))
    corners = every.reshape(-1, 2)
    base = np.arctan2(corners[:, 1] - y, corners[:, 0] - x)
    angles = np.sort(np.concatenate((base - 1e-5, base, base + 1e-5)))
    dx, dy = np.cos(angles)[:, None], np.sin(angles)[:, None]
    x1, y1 = every[None, :, 0, 0], every[None, :, 0, 1]
    ex, ey = every[None, :, 1, 0] - x1, every[None, :, 1, 1] - y1
    den = dx * ey - dy * ex
    with np.errstate(divide="ignore", invalid="ignore"):
        t = ((x1 - x) * ey - (y1 - y) * ex) / den
        u = ((x1 - x) * dy - (y1 - y) * dx) / den
    # A point on a wall's own line sees past it (a torch hung on a wall).
    ok = (np.abs(den) >= 1e-12) & (t > 1e-6) & (u >= -1e-9) & (u <= 1 + 1e-9)
    best = np.where(ok, t, np.inf).min(axis=1)
    keep = np.isfinite(best)
    return np.stack((x + dx[keep, 0] * best[keep], y + dy[keep, 0] * best[keep]), axis=1)


def reach(x, y, radius, segments, width, height):
    """web/render-sight.js lit: where a light falls, its walls' shadows cut
    away, or None when no blocker is within its reach (its whole circle)."""
    if not len(segments):
        return None
    start, end = segments[:, 0], segments[:, 1]
    along = end - start
    length = (along ** 2).sum(axis=1)
    t = np.clip(np.divide(((np.array([x, y]) - start) * along).sum(axis=1), length,
                          out=np.zeros_like(length), where=length > 0), 0, 1)
    nearest = start + along * t[:, None]
    close = segments[((nearest - [x, y]) ** 2).sum(axis=1) <= radius * radius]
    if not len(close):
        return None
    left, top = max(0.0, x - radius), max(0.0, y - radius)
    right, bottom = min(float(width), x + radius), min(float(height), y + radius)
    if right <= left or bottom <= top:
        return None
    polygon = _visible(x - left, y - top, close - [left, top], right - left, bottom - top)
    return polygon + [left, top]


def _reach_mask(polygon, window):
    from PIL import Image, ImageDraw
    image = Image.new("L", window.size, 0)
    ox, oy = window.origin
    ImageDraw.Draw(image).polygon([(float(px) - ox, float(py) - oy) for px, py in polygon], fill=255)
    return np.asarray(image, dtype=np.float32) / 255


def render(window):
    """Render darkness and warm light as one source-over RGBA layer."""
    spec = window.plan["appearance"]["lighting"]
    if not spec["enabled"]:
        return np.zeros(window.size[::-1] + (4,), dtype=np.uint8)
    width, height = (window.plan["resolution"][key] for key in ("width", "height"))
    ox, oy = window.origin
    xs = np.arange(window.size[0], dtype=np.float32)[None, :] + ox + .5
    ys = np.arange(window.size[1], dtype=np.float32)[:, None] + oy + .5
    remaining = np.ones(window.size[::-1], dtype=np.float32)
    glow_weight = np.zeros_like(remaining)
    glow_rgb = np.zeros(window.size[::-1] + (3,), dtype=np.float32)
    segments = sight_segments(window.plan["appearance"], width, height) if spec["lights"] else None
    for item in spec["lights"]:
        influence = _influence(item, xs, ys, width, height)
        polygon = reach(item["x"] * width / 100, item["y"] * height / 100,
                        max(.5, item["radius"] * width / 100), segments, width, height)
        if polygon is not None and len(polygon) >= 3:
            influence *= _reach_mask(polygon, window)
        remaining *= 1 - influence
        glow_weight += influence
        glow_rgb += influence[..., None] * np.asarray(ImageColor.getrgb(item["color"]), dtype=np.float32)
    shade_alpha = spec["darkness"] * remaining
    glow_alpha = np.minimum(.32, glow_weight * .24)
    if spec["lights"]:
        glow_rgb = np.divide(glow_rgb, glow_weight[..., None], out=np.zeros_like(glow_rgb),
                             where=glow_weight[..., None] > 0)
    total_alpha = glow_alpha + shade_alpha * (1 - glow_alpha)
    shade_rgb = np.asarray(ImageColor.getrgb(spec["shade"]), dtype=np.float32)
    premultiplied = glow_rgb * glow_alpha[..., None] + shade_rgb * shade_alpha[..., None] * (1 - glow_alpha[..., None])
    rgb = np.divide(premultiplied, total_alpha[..., None], out=np.zeros_like(premultiplied),
                    where=total_alpha[..., None] > 0)
    return np.concatenate((np.rint(np.clip(rgb, 0, 255)).astype(np.uint8),
                           np.rint(total_alpha[..., None] * 255).astype(np.uint8)), axis=2)


def _svg_contents(root, spec, width, height, appearance=None):
    defs = ET.SubElement(root, "defs")
    # Each light is clipped to where it falls, its walls' shadows cut away.
    segments = sight_segments(appearance, width, height) if appearance and spec["lights"] else None
    clips = []
    for index, item in enumerate(spec["lights"]):
        polygon = reach(item["x"] * width / 100, item["y"] * height / 100,
                        item["radius"] * width / 100, segments, width, height)
        if polygon is None or len(polygon) < 3:
            clips.append(None)
            continue
        clip = ET.SubElement(defs, "clipPath", {"id": f"lighting-reach-{index}",
                                                "clipPathUnits": "userSpaceOnUse"})
        ET.SubElement(clip, "polygon", {"points": " ".join(f"{px:.2f},{py:.2f}" for px, py in polygon)})
        clips.append(f"url(#lighting-reach-{index})")
    mask = ET.SubElement(defs, "mask", {"id": "lighting-darkness-mask", "maskUnits": "userSpaceOnUse"})
    ET.SubElement(mask, "rect", {"width": str(width), "height": str(height), "fill": "white"})
    for index, item in enumerate(spec["lights"]):
        radius = item["radius"] * width / 100
        inner = max(0, 1 - item["softness"])
        hole_id = f"lighting-hole-{index}"
        gradient = ET.SubElement(defs, "radialGradient", {"id": hole_id})
        ET.SubElement(gradient, "stop", {"offset": "0", "stop-color": "black", "stop-opacity": "1"})
        if inner:
            ET.SubElement(gradient, "stop", {"offset": str(inner), "stop-color": "black", "stop-opacity": "1"})
        ET.SubElement(gradient, "stop", {"offset": "1", "stop-color": "black", "stop-opacity": "0"})
        attrs = {"cx": str(item["x"] * width / 100), "cy": str(item["y"] * height / 100),
                 "r": str(radius), "fill": f"url(#{hole_id})", "opacity": str(item["intensity"])}
        if clips[index]:
            attrs["clip-path"] = clips[index]
        ET.SubElement(mask, "circle", attrs)
    ET.SubElement(root, "rect", {"width": str(width), "height": str(height), "fill": spec["shade"],
                                  "opacity": str(spec["darkness"]), "mask": "url(#lighting-darkness-mask)"})
    for index, item in enumerate(spec["lights"]):
        glow_id = f"lighting-glow-{index}"
        gradient = ET.SubElement(defs, "radialGradient", {"id": glow_id})
        ET.SubElement(gradient, "stop", {"offset": "0", "stop-color": item["color"],
                                          "stop-opacity": str(min(.32, item["intensity"] * .24))})
        if item["softness"] < 1:
            ET.SubElement(gradient, "stop", {"offset": str(1 - item["softness"]),
                                              "stop-color": item["color"],
                                              "stop-opacity": str(min(.32, item["intensity"] * .24))})
        ET.SubElement(gradient, "stop", {"offset": "1", "stop-color": item["color"], "stop-opacity": "0"})
        attrs = {"cx": str(item["x"] * width / 100), "cy": str(item["y"] * height / 100),
                 "r": str(item["radius"] * width / 100), "fill": f"url(#{glow_id})"}
        if clips[index]:
            attrs["clip-path"] = clips[index]
        ET.SubElement(root, "circle", attrs)


def svg_document(spec, width, height, appearance=None):
    """The lighting overlay as editable SVG; given the scene's ``appearance``
    each light stops at its walls and closed doors."""
    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(width),
                              "height": str(height), "viewBox": f"0 0 {width} {height}",
                              "data-light-count": str(len(spec["lights"]))})
    ET.SubElement(root, "desc").text = "Atlas authored lighting overlay; sheet-space artwork, not simulated illumination."
    if spec["enabled"]:
        _svg_contents(root, spec, width, height, appearance)
    return ET.tostring(root, encoding="unicode")
