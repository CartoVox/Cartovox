"""Height on a flat scene, expressed the only way a plan view can express it.

A local scene has no terrain under it. There is no simulation to ask how tall a
tavern wall is, and there never will be -- the author drew the wall. So the
question for an encounter map is not "what does the world know", which is the
question every other CartoVox depth tool answers. It is: *if you tell us how
tall each thing is, will the drawing believe you consistently?*

That is what this does. Every shape gets a height in the scene's own units, one
sun is chosen for the whole sheet, and the shadows follow from the two. Nothing
is estimated and nothing is stylised: a shape twice as tall throws a shadow
twice as long, in the same direction as every other shadow on the page.

Why one sun rather than a shadow per object
-------------------------------------------

`map_objects` already gives every shape a drop shadow with its own offset. That
is a graphic effect and it stays -- but it is not a height cue, because an
author setting twelve of them by hand sets twelve slightly different ones, and
a page whose shadows disagree about where the light is reads as flat no matter
how deep each individual shadow looks. Depth comes from agreement.

Why the same code as the world maps
-----------------------------------

The shadows are marched by `relief_depth`, the same ray-marcher that gives a
regional sheet its cast shadows, over a height field built from what the author
drew. A wall therefore shadows the rubble beside it and not merely the paper,
because the ray meets whatever is actually in the way. Sky openness comes along
with it, and it is the term that makes an alley sit back from a courtyard --
which is most of what "intact and collapsed structure are distinguishable
without a legend" asks for.

The difference is the exaggeration. A world map raises its relief five times
life size, because real relief is nearly flat at map scale. A scene raises
nothing: the author said three metres, so it is three metres, and the shadow is
the length three metres actually throws at that sun. There is no scale here
that needs help.

What it is not
--------------

Not a lighting simulation. `map_lighting` is the lamps in the room -- a hearth,
a lantern, a moon breach -- and those are mood, placed by hand and glowing
without regard to what stands between them and the floor. This is the light
everything stands in, and it is here to say how tall things are rather than how
the room feels. The two compose; they answer different questions.

Not a projection either. Nothing is tilted and nothing moves: a wall's footprint
is exactly where it was drawn, the grid still measures, and a token still stands
on the square it is on. That is the whole reason this exists beside
`world/oblique.py` rather than instead of it -- a battlemap has to stay
playable, and a panorama is not.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
from PIL import Image, ImageColor

from . import relief_depth

_HEX = re.compile(r"#[0-9a-fA-F]{6}")

#: One metre of scene, per unit an author can choose. A "square" is the
#: tabletop's own five feet, the same constant the virtual-tabletop export
#: measures in, so a scene and its exported map agree about how big a thing is.
UNIT_METRES = {"m": 1.0, "ft": 0.3048, "mi": 1609.344, "km": 1000.0, "squares": 1.524}

#: Tallest thing an author may declare, in scene units. Five hundred feet is a
#: cathedral spire seen from above; past that the number is a typo, and a typo
#: here throws a shadow across the whole sheet.
MAX_HEIGHT = 500.0

DEFAULT = {
    "enabled": False,
    # North-west, high. The cartographer's convention, and the same default the
    # world hillshade uses, so a scene and a map in one document agree.
    "azimuth": 315.0,
    "altitude": 40.0,
    "strength": 0.7,
    "quality": "full",
    "shade": "#1b1a17",
}

#: The working field is built at its own resolution rather than the sheet's. A
#: shadow is a soft gradient, so there is nothing for extra pixels to resolve,
#: and the ray-marcher's cost is the pixel count times the step budget. Sized
#: from the grid, because the grid square is the unit a reader measures in and
#: the thinnest thing anybody draws is a wall about a fifth of one.
PIXELS_PER_CELL = 16
MIN_FIELD_WIDTH = 320
MAX_FIELD_WIDTH = 1024

#: How far a shadow ray is followed, by quality. Not a distance: the distance
#: comes from the sheet, because a shadow cannot run off the paper and there is
#: nothing past the edge to be in shadow. This only bounds the work.
#:
#: There is no "off" here on purpose. `enabled` already says that, and a second
#: way to say the same thing is a control an author can set and then wonder
#: why nothing happened.
MAX_SHADOW_STEPS = {"subtle": 192, "full": 512}


def clean(value: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Validate a scene sun; missing fields take the default."""
    from .cartography import _number
    if value is None:
        value = {}
    if not isinstance(value, Mapping) or set(value) - set(DEFAULT):
        raise ValueError("invalid scene height settings")
    result = {**DEFAULT, **value}
    if not isinstance(result["enabled"], bool):
        raise ValueError("scene height enabled must be true or false")
    if result["quality"] not in MAX_SHADOW_STEPS:
        raise ValueError(
            "Choose a scene shadow quality of "
            + ", ".join(sorted(MAX_SHADOW_STEPS)))
    shade = result["shade"]
    if not isinstance(shade, str) or not _HEX.fullmatch(shade):
        raise ValueError("scene shadow shade must be a six-digit hex color")
    result["shade"] = shade.lower()
    for key, low, high in (("azimuth", 0.0, 360.0), ("altitude", 5.0, 89.0),
                           ("strength", 0.0, 1.0)):
        if isinstance(result[key], bool):
            raise ValueError("scene height settings must be numbers")
        result[key] = _number(result[key], low, high, "scene sun " + key)
    return result


def metres_per_unit(scene: Mapping[str, Any]) -> float:
    return UNIT_METRES[scene["unit"]]


def scene_metres(scene: Mapping[str, Any]) -> float:
    """How much ground the sheet's width covers, in metres."""
    return (float(scene["columns"]) * float(scene["cell_size"])
            * metres_per_unit(scene))


def raised(objects) -> List[Mapping[str, Any]]:
    """The shapes that claim a height. Everything else lies on the floor."""
    return [item for item in objects
            if item.get("visible", True) and float(item.get("height", 0) or 0) > 0]


def plan_field(scene: Mapping[str, Any], objects, *,
               altitude_deg: float, quality: str) -> Dict[str, Any]:
    """Resolution and ray budget, both derived rather than picked.

    The pixel size comes from the grid. The number of steps comes from how far
    the longest shadow in the scene actually has to travel -- bounded by the
    sheet, because a shadow cannot run off the paper and there is nothing past
    the edge to be in shadow. A ray that runs out of budget stops dead in the
    middle of the floor, which is the one artefact a reader would notice
    instantly, so when the cap does bind the plan says so rather than leaving
    it to be found.
    """
    standing = raised(objects)
    tallest_m = max((float(item["height"]) for item in standing),
                    default=0.0) * metres_per_unit(scene)
    extent = scene_metres(scene)
    aspect = _aspect(scene)

    width = max(MIN_FIELD_WIDTH,
                min(MAX_FIELD_WIDTH,
                    int(round(float(scene["columns"]) * PIXELS_PER_CELL))))
    metres = extent / max(width, 1)

    reach = tallest_m / max(math.tan(math.radians(max(altitude_deg, 5.0))), 1e-6)
    across = extent * math.hypot(1.0, aspect)
    wanted = int(math.ceil(min(reach, across) / max(metres, 1e-9)))
    budget = int(MAX_SHADOW_STEPS[quality])
    steps = min(wanted, budget)
    return {
        "width": width,
        "height": max(1, round(width * aspect)),
        "metres_per_pixel": metres,
        "steps": steps,
        "shadow_reach_m": reach,
        "across_m": across,
        "followed_m": steps * metres,
        # True when every shadow on the sheet is drawn to its end.
        "complete": steps >= wanted,
        "tallest_m": tallest_m,
        "raised": len(standing),
        "scene_metres": extent,
    }


def _footprint(item: Mapping[str, Any], size: Tuple[int, int],
               art) -> Image.Image:
    """One shape's own outline, as it will actually be drawn.

    Taken from the drawing rather than from a bounding box, so a tree stamp
    shadows like a tree and an L-shaped wall shadows like an L. It is the same
    geometry `map_objects` strokes and fills; only the ink is different.
    """
    from . import map_objects

    width, height = size
    sprite = Image.new("RGBA", size)
    if item["kind"] == "art" and item.get("asset"):
        picture = art(item["asset"])
        if picture is None:
            return sprite
        return map_objects.art_transform(item, picture, size, (0, 0),
                                         width, height)
    weight = max(1, round(width / 1000 * item["width"]))
    paths = map_objects.geometry(item, width, height)
    # What stands is what was drawn, fill and all. An unfilled rectangle is a
    # room's walls and casts a wall's shadow; a filled one is a solid building
    # and casts a building's. Reading the enclosed area of every outline as
    # solid would put the whole courtyard on top of its own wall.
    #
    # The one override is the dash: a dashed line is a drawing convention for
    # what kind of wall it is, and a shadow arriving in dashes is not.
    map_objects._draw_vectors(sprite, {**item, "dash": "solid"}, paths,
                              [0, 0], weight)
    return sprite


def height_field(scene: Mapping[str, Any], objects, width: int,
                 art=None) -> np.ndarray:
    """Every shape's declared height, in metres, on one raster.

    Where shapes overlap the taller one wins -- a tower standing on a wall is
    as tall as the tower, which is what a reader expects and what a shadow ray
    has to meet.
    """
    height = max(1, round(width * _aspect(scene)))
    field = np.zeros((height, width), dtype=np.float32)
    per_unit = metres_per_unit(scene)
    art = art or (lambda _identifier: None)
    for item in raised(objects):
        mask = np.asarray(_footprint(item, (width, height), art)
                          .getchannel("A"), dtype=np.float32) / 255.0
        np.maximum(field, mask * (float(item["height"]) * per_unit), out=field)
    return field


def _aspect(scene: Mapping[str, Any]) -> float:
    from . import map_scene
    x, y = map_scene.ratio(scene["canvas"])
    return y / x


def shade_field(scene: Mapping[str, Any], objects, *,
                sun: Mapping[str, Any], art=None) -> Dict[str, Any]:
    """The multiplier this scene's own heights cast, plus what it cost."""
    plan = plan_field(scene, objects, altitude_deg=sun["altitude"],
                      quality=sun["quality"])
    field = height_field(scene, objects, plan["width"], art)
    metres = plan["metres_per_pixel"]
    shade = relief_depth.depth_shade(
        field, metres_per_pixel_x=metres, metres_per_pixel_y=metres,
        azimuth_deg=sun["azimuth"], altitude_deg=sun["altitude"],
        # One, and the docstring says why: the author's number is the height.
        exaggeration=1.0, quality=sun["quality"], strength=sun["strength"],
        steps=plan["steps"],
        # A fifth of a grid square of soft edge, on every shadow whatever cast
        # it. The world map's band is sixty metres, which would turn a whole
        # tavern into a smudge; and a band sized from the tallest thing on the
        # sheet would do the same to the rubble beside it. A real sun's
        # penumbra here is a few centimetres, so this is already generous --
        # it is a drawing convention, and a legible one, rather than physics.
        penumbra=max(float(scene["cell_size"]) * metres_per_unit(scene) * 0.15,
                     1e-3))
    return {**plan, "shade": shade, "field": field}


def statement(scene: Mapping[str, Any], sun: Mapping[str, Any],
              plan: Mapping[str, Any]) -> str:
    """What the sheet says about its own depth, in one sentence."""
    if not plan["raised"]:
        return ("No shape on this scene has been given a height, so nothing "
                "casts a shadow.")
    unit = scene["unit"]
    per_unit = metres_per_unit(scene)
    tallest = plan["tallest_m"] / per_unit
    said = (
        f"Shadows from {plan['raised']} shape"
        f"{'' if plan['raised'] == 1 else 's'} the author gave a height, the "
        f"tallest {tallest:g} {unit}, lit from {sun['azimuth']:g} degrees at "
        f"{sun['altitude']:g} above the horizon. Heights are the author's, not "
        "measured or simulated, and they are drawn at life size: a shape twice "
        "as tall throws a shadow twice as long. Nothing is tilted -- every "
        "footprint is still where it was drawn, on the square it is on.")
    if not plan["complete"]:
        said += (
            f" The tallest shape here throws a shadow longer than the sheet: "
            f"it is followed {plan['followed_m'] / per_unit:.0f} {unit} of the "
            f"{plan['across_m'] / per_unit:.0f} across the page, and then "
            "stops. Raise the sun or lower the shape to see the whole of it.")
    return said


def render(window, cache: Dict[str, Any]) -> np.ndarray:
    """One tile of the shade, sampled from the sheet-wide field.

    Built once for the whole sheet and cached, never per tile: a wall at a tile
    boundary has to throw its shadow into the tile next door, and a ray that
    stopped at the seam would draw the seam.
    """
    from .render_studio import sample_continuous

    appearance = window.plan["appearance"]
    sun = appearance.get("scene_sun") or DEFAULT
    if not sun["enabled"]:
        return np.zeros(window.size[::-1] + (4,), dtype=np.uint8)

    if "scene_height_shade" not in cache:
        from .map_objects import effective
        cache["scene_height_shade"] = shade_field(
            appearance["scene"], [effective(item, appearance) for item in appearance["objects"]], sun=sun,
            art=_asset_reader(appearance))
    shade = cache["scene_height_shade"]["shade"]

    width, height = (window.plan["resolution"][k] for k in ("width", "height"))
    rows, columns = shade.shape
    ox, oy = window.origin
    box = (ox / width * columns, oy / height * rows,
           (ox + window.size[0]) / width * columns,
           (oy + window.size[1]) / height * rows)
    tile = np.clip(sample_continuous(shade, box, window.size), 0.0, 1.0)

    # A multiply layer, like the world map's relief: the colour is the author's
    # shade and the alpha is how much of it this pixel gets.
    rgb = np.asarray(ImageColor.getrgb(sun["shade"]), dtype=np.uint8)
    out = np.empty(tile.shape + (4,), dtype=np.uint8)
    out[..., :3] = rgb
    out[..., 3] = np.rint((1.0 - tile) * 255.0).astype(np.uint8)
    return out


def _asset_reader(appearance: Mapping[str, Any]):
    """Decode custom artwork on demand, and only once per sheet."""
    decoded: Dict[str, Any] = {}

    def art(identifier):
        if identifier not in decoded:
            from .map_art import decode
            asset = next((item for item in appearance.get("assets", [])
                          if item["id"] == identifier), None)
            decoded[identifier] = decode(asset["data"])[0] if asset else None
        return decoded[identifier]

    return art
