"""Authored sheet-space lighting for local scenes and illustrated maps."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

import numpy as np
from PIL import ImageColor


MAX_LIGHTS = 256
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
        raise ValueError(f"use at most {MAX_LIGHTS} light sources")
    seen, lights = set(), []
    for raw in result["lights"]:
        if not isinstance(raw, dict) or set(raw) - set(LIGHT_DEFAULT) - {"kelvin", "flicker"} or "id" not in raw:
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
        for key, low, high in (("kelvin", 1000, 40000), ("flicker", 0, 1)):
            if key in item:
                if isinstance(item[key], bool):
                    raise ValueError("light source values must be numbers")
                item[key] = _number(item[key], low, high, f"light source {key}")
        item["name"] = item["name"].strip()
        seen.add(item["id"])
        lights.append(item)
    result["lights"] = lights
    return result


# Warm fire through daylight to blue sky. Use the same piecewise sRGB
# interpolation in the editor, so exports never depend on a display profile.
_TINTS = ((1000, 255, 68, 0), (1800, 255, 127, 26), (2700, 255, 169, 87),
          (4000, 255, 206, 157), (6500, 255, 255, 255), (10000, 202, 218, 255),
          (40000, 151, 184, 255))


def light_color(item):
    if "kelvin" not in item:
        return item["color"]
    k = item["kelvin"]
    for a, b in zip(_TINTS, _TINTS[1:]):
        if k <= b[0]:
            t = (k - a[0]) / (b[0] - a[0])
            return "#" + "".join(f"{int(v+(w-v)*t+.5):02x}" for v, w in zip(a[1:], b[1:]))
    return item["color"]


def emitters(spec, appearance):
    """The shown floor's kit lights, subordinate to the author's placed lamps."""
    if not appearance or not appearance.get("objects") or not spec["enabled"]:
        return spec
    from .map_objects import effective
    from .scene_height import UNIT_METRES
    from .scene_kit import aliases, load
    scene = appearance.get("scene") or {}
    columns = scene.get("columns", 40)
    feet = columns * scene.get("cell_size", 5) * UNIT_METRES[scene.get("unit", "ft")] / .3048
    hidden = {o["id"] for o in appearance.get("object_layers", []) if not o.get("visible", True)}
    lights = list(spec["lights"])
    catalogue, legacy = load(), aliases()
    for obj in appearance["objects"]:
        if len(lights) >= MAX_LIGHTS:
            break
        kind = obj["kind"]
        source = catalogue.get(legacy.get(kind, kind), {}).get("light")
        if not source or obj.get("layer") in hidden or not effective(obj, appearance)["visible"]:
            continue
        x, y = obj["x"], obj["y"]
        if any(abs(l["x"]-x) < 100/columns and abs(l["y"]-y) < 100/columns for l in spec["lights"]):
            continue
        radius = source["dim_ft"]
        if radius > 0:
            lights.append(dict(LIGHT_DEFAULT, id=obj["id"], x=x, y=y, radius=min(100, 100*radius/feet),
                               softness=1-source["bright_ft"]/radius, color=source["color"],
                               kelvin=source["kelvin"], flicker=source["flicker"]))
    return {**spec, "lights": lights}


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
    if segments is None or not len(segments):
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


def _reach_mask(polygon, window, rows, cols):
    from PIL import Image, ImageDraw
    # Keep the original raster origin. Translating the vertices before
    # drawing changes ImageDraw's scan-line rounding on diagonal edges.
    image = Image.new("L", window.size, 0)
    ox, oy = window.origin
    ImageDraw.Draw(image).polygon([(float(px) - ox, float(py) - oy) for px, py in polygon], fill=255)
    crop = image.crop((cols.start, rows.start, cols.stop, rows.stop))
    return np.asarray(crop, dtype=np.float32) / 255


def _coverage(item, segments, width, height):
    x, y = item["x"]*width/100, item["y"]*height/100
    radius = max(.5, item["radius"]*width/100)
    centre = reach(x, y, radius, segments, width, height)
    if centre is None or len(centre) < 3:
        return None, []
    # A small area source. Intersect the samples with the central reach
    # so a penumbra never shines through a closed door or a thin wall.
    spread = radius * .045 * item["softness"]
    samples = []
    if spread:
        for dx, dy in ((-.93, -.31), (.28, -.87), (.85, .39), (-.34, .98)):
            samples.append(reach(x+spread*dx, y+spread*dy, radius+spread*1.1, segments, width, height))
    return centre, samples


def _footprint(item, window, width, height):
    # Outside the falloff circle both source-over operations are the
    # identity. Leave one pixel for float32 rounding at the rim.
    x = item["x"] * width / 100 - window.origin[0]
    y = item["y"] * height / 100 - window.origin[1]
    radius = max(.5, item["radius"] * width / 100) + 1
    cols = slice(max(0, math.floor(x - radius)), min(window.size[0], math.ceil(x + radius)))
    rows = slice(max(0, math.floor(y - radius)), min(window.size[1], math.ceil(y + radius)))
    return rows, cols


def render(window):
    """Render darkness and warm light as one source-over RGBA layer."""
    spec = emitters(window.plan["appearance"]["lighting"], window.plan["appearance"])
    if not spec["enabled"]:
        return np.zeros(window.size[::-1] + (4,), dtype=np.uint8)
    width, height = (window.plan["resolution"][key] for key in ("width", "height"))
    ox, oy = window.origin
    xs = np.arange(window.size[0], dtype=np.float32)[None, :] + ox + .5
    ys = np.arange(window.size[1], dtype=np.float32)[:, None] + oy + .5
    remaining = np.ones(window.size[::-1], dtype=np.float32)
    glow_alpha = np.zeros_like(remaining)
    glow_rgb = np.zeros(window.size[::-1] + (3,), dtype=np.float32)
    segments = sight_segments(window.plan["appearance"], width, height) if spec["lights"] else None
    for item in spec["lights"]:
        rows, cols = _footprint(item, window, width, height)
        if cols.stop <= cols.start or rows.stop <= rows.start:
            continue
        influence = _influence(item, xs[:, cols], ys[rows], width, height)
        polygon, samples = _coverage(item, segments, width, height)
        if polygon is not None:
            influence *= _reach_mask(polygon, window, rows, cols)
            if samples:
                weight = np.ones_like(influence)
                for sample in samples:
                    weight += _reach_mask(sample, window, rows, cols) if sample is not None and len(sample) >= 3 else 1
                influence *= weight / (len(samples)+1)
        remaining[rows, cols] *= 1 - influence
        # The SVG stacks translucent lamps in drawing order. Match
        # source-over at overlaps, including pools of different colours.
        amount = influence * .24
        alpha = glow_alpha[rows, cols]
        rgb = glow_rgb[rows, cols]
        alpha *= 1 - amount
        alpha += amount
        rgb *= 1 - amount[..., None]
        rgb += amount[..., None] * np.asarray(ImageColor.getrgb(light_color(item)), dtype=np.float32)
    shade_alpha = spec["darkness"] * remaining
    total_alpha = glow_alpha + shade_alpha * (1 - glow_alpha)
    shade_rgb = np.asarray(ImageColor.getrgb(spec["shade"]), dtype=np.float32)
    premultiplied = glow_rgb + shade_rgb * shade_alpha[..., None] * (1 - glow_alpha[..., None])
    rgb = np.divide(premultiplied, total_alpha[..., None], out=np.zeros_like(premultiplied),
                    where=total_alpha[..., None] > 0)
    return np.concatenate((np.rint(np.clip(rgb, 0, 255)).astype(np.uint8),
                           np.rint(total_alpha[..., None] * 255).astype(np.uint8)), axis=2)


def _svg_contents(root, spec, width, height, appearance=None):
    defs = ET.SubElement(root, "defs")
    # Each light is clipped to where it falls, its walls' shadows cut away.
    segments = sight_segments(appearance, width, height) if appearance and spec["lights"] else None
    clips = []
    sheet = {"width": str(width), "height": str(height)}
    for index, item in enumerate(spec["lights"]):
        clip_attrs = {}
        clips.append(clip_attrs)
        polygon, samples = _coverage(item, segments, width, height)
        if polygon is None:
            continue
        clip = ET.SubElement(defs, "clipPath", {"id": f"lighting-reach-{index}",
                                               "clipPathUnits": "userSpaceOnUse"})
        def points(ring):
            return " ".join(f"{px:.2f},{py:.2f}" for px, py in ring)
        ET.SubElement(clip, "polygon", {"points": points(polygon)})
        clip_attrs["clip-path"] = f"url(#lighting-reach-{index})"
        if samples:
            soft = ET.SubElement(defs, "mask", {"id": f"lighting-penumbra-{index}", "maskUnits": "userSpaceOnUse"})
            ET.SubElement(soft, "rect", {**sheet, "fill": "white"})
            for count, sample in enumerate(samples, 2):
                group = ET.SubElement(soft, "g", {"opacity": str(1/count)})
                if sample is None or len(sample) < 3:
                    ET.SubElement(group, "rect", {**sheet, "fill": "white"})
                else:
                    ET.SubElement(group, "rect", {**sheet, "fill": "black"})
                    ET.SubElement(group, "polygon", {"points": points(sample), "fill": "white"})
            clip_attrs["mask"] = f"url(#lighting-penumbra-{index})"

    def falloff(gradient, item, color, peak):
        for step in range(9):
            t = step/8
            ET.SubElement(gradient, "stop", {"offset": str(1-item["softness"]*(1-t)),
                                             "stop-color": color, "stop-opacity": str(peak*(1-t*t*(3-2*t)))})

    mask = ET.SubElement(defs, "mask", {"id": "lighting-darkness-mask", "maskUnits": "userSpaceOnUse"})
    ET.SubElement(mask, "rect", {"width": str(width), "height": str(height), "fill": "white"})
    for index, item in enumerate(spec["lights"]):
        radius = item["radius"] * width / 100
        hole_id = f"lighting-hole-{index}"
        gradient = ET.SubElement(defs, "radialGradient", {"id": hole_id})
        falloff(gradient, item, "black", 1)
        attrs = {"cx": str(item["x"] * width / 100), "cy": str(item["y"] * height / 100),
                 "r": str(radius), "fill": f"url(#{hole_id})", "opacity": str(item["intensity"])}
        attrs.update(clips[index])
        ET.SubElement(mask, "circle", attrs)
    ET.SubElement(root, "rect", {"width": str(width), "height": str(height), "fill": spec["shade"],
                                  "opacity": str(spec["darkness"]), "mask": "url(#lighting-darkness-mask)"})
    for index, item in enumerate(spec["lights"]):
        glow_id = f"lighting-glow-{index}"
        gradient = ET.SubElement(defs, "radialGradient", {"id": glow_id})
        falloff(gradient, item, light_color(item), item["intensity"]*.24)
        attrs = {"cx": str(item["x"] * width / 100), "cy": str(item["y"] * height / 100),
                 "r": str(item["radius"] * width / 100), "fill": f"url(#{glow_id})"}
        attrs.update(clips[index])
        ET.SubElement(root, "circle", attrs)


def svg_document(spec, width, height, appearance=None):
    """The lighting overlay as editable SVG; given the scene's ``appearance``
    each light stops at its walls and closed doors."""
    spec = emitters(spec, appearance)
    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(width),
                              "height": str(height), "viewBox": f"0 0 {width} {height}",
                              "data-light-count": str(len(spec["lights"]))})
    ET.SubElement(root, "desc").text = "Atlas authored lighting overlay; sheet-space artwork, not simulated illumination."
    if spec["enabled"]:
        _svg_contents(root, spec, width, height, appearance)
    return ET.tostring(root, encoding="unicode")
