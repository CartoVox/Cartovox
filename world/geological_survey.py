"""Survey-style cartography of saved parent-material provinces.

Contacts follow the categorical grid. Plate boundaries are modelled tectonic
settings, not surveyed faults; no formation ages or stratigraphy are invented.
"""

import numpy as np
from PIL import ImageDraw

from .surface import BEDROCKS
from .tectonics import ARC, COLLIDE, RIDGE, RIFT, SUBDUCT, TRANSFORM


# Stable cartographic symbols, not Earth chronostratigraphic abbreviations.
# Units and boundary traces stay apart for red-green colour-blind readers
# (tests/test_map_colour_vision.py).
UNIT_STYLES = {
    "ancient_shield": ("Sh", "#ba8392"),
    "sedimentary_basin": ("Sb", "#accfda"),
    "continental": ("Cr", "#dfc3c3"),
    "young_orogen": ("Or", "#89b1af"),
    "volcanic_arc": ("Va", "#d48976"),
    "rift_basalt": ("Rb", "#a294bb"),
    "carbonate_platform": ("Cp", "#ded19a"),
    "flood_basalt": ("Fb", "#927790"),
}
STRUCTURES = (
    (COLLIDE, "Collision boundary", "#78473d"),
    (SUBDUCT, "Subduction boundary", "#af5651"),
    (ARC, "Arc boundary", "#a05e39"),
    (RIFT, "Continental rift", "#825393"),
    (RIDGE, "Spreading ridge", "#ae7d56"),
    (TRANSFORM, "Transform boundary", "#55535d"),
)
READING_NOTE = (
    "Colors and letter codes identify broad bedrock provinces. Thin dark lines "
    "mark contacts between units; colored structural traces, when available, "
    "show modelled tectonic boundaries. These are not surveyed faults or "
    "dated stratigraphic formations. Detail is limited by the saved grid."
)


def categories(has_boundaries):
    rows = []
    for value, (key, label, _color, description) in enumerate(BEDROCKS):
        if key not in UNIT_STYLES:
            continue
        code, color = UNIT_STYLES[key]
        rows.append(dict(key=key, label=f"{code} · {label}", color=color,
                         value=value, code=code, description=description,
                         default=True))
    if has_boundaries:
        rows.extend(dict(key=f"boundary_{value}", label=label, color=color,
                         value=value, default=True)
                    for value, label, color in STRUCTURES)
    return rows


def contact_mask(values, visible, frame=None):
    """One-cell contacts, wrapping longitude where the map's frame does
    (the world's own grid when None) but never north to south."""
    from .frames import shift_x
    contact = np.zeros(values.shape, dtype=bool)
    contact |= (visible & shift_x(visible, 1, frame)
                & (values != shift_x(values, 1, frame)))
    contact[1:] |= (visible[1:] & visible[:-1]
                    & (values[1:] != values[:-1]))
    return contact


def paint(shade, data, rows, selected, land, frame=None):
    values = np.asarray(data["bedrock_id"])
    if values.shape != land.shape:
        raise ValueError("saved bedrock field does not match the world grid")
    # Light seas preserve the legibility of the colored geological provinces.
    rgb = np.where(land[..., None], [229., 224., 211.], [228., 235., 233.])
    rgb = rgb * (0.94 + 0.08 * shade[..., None])
    visible = np.zeros(land.shape, dtype=bool)
    for row in rows:
        if row["key"] not in selected or row["key"].startswith("boundary_"):
            continue
        mask = land & (values == row["value"])
        color = tuple(int(row["color"][i:i + 2], 16) for i in (1, 3, 5))
        rgb[mask] = np.asarray(color) * (0.94 + 0.08 * shade[mask, None])
        visible |= mask
    rgb[contact_mask(values, visible, frame)] *= 0.68
    if "boundary_type" in data.files:
        boundary = np.asarray(data["boundary_type"])
        if boundary.shape != land.shape:
            raise ValueError("saved tectonic field does not match the world grid")
        for row in rows:
            if row["key"] in selected and row["key"].startswith("boundary_"):
                color = tuple(int(row["color"][i:i + 2], 16) for i in (1, 3, 5))
                rgb[boundary == row["value"]] = color
    return rgb


def draw_unit_labels(image, values, land, rows, selected, scale, font):
    """Place sparse codes inside sizable exposed units, clear of their edges."""
    # Tiny legacy grids can be enlarged to fill the viewer. A code sized for
    # that density must not occupy a substantial fraction of the planet.
    if image.width < 12 * getattr(font, "size", 10):
        return
    import cv2
    draw = ImageDraw.Draw(image)
    occupied = []
    # Bound the label count even on very large worlds.
    minimum = max(80 * scale * scale, values.size // 700)
    for row in rows:
        if row["key"] not in selected or not row.get("code"):
            continue
        mask = land & (values == row["value"])
        _, components, stats, _ = cv2.connectedComponentsWithStats(
            mask.astype(np.uint8), connectivity=4)
        sizes = stats[:, cv2.CC_STAT_AREA]
        candidates = np.flatnonzero(sizes >= minimum)
        candidates = candidates[candidates != 0]
        candidates = sorted(candidates, key=lambda index: -sizes[index])[:16]
        if not candidates:
            continue
        distance = cv2.distanceTransform(
            np.pad(mask.astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
        for component in candidates:
            x0, y0, width, height, _ = stats[component]
            ys, xs = slice(y0, y0 + height), slice(x0, x0 + width)
            local = np.where(components[ys, xs] == component, distance[ys, xs], -1)
            y, x = np.unravel_index(np.argmax(local), local.shape)
            y, x = y + ys.start, x + xs.start
            box = draw.textbbox((x, y), row["code"], font=font, anchor="mm")
            left, top, right, bottom = box
            if (left < 1 or top < 1 or right >= image.width - 1
                    or bottom >= image.height - 1
                    or not mask[top:bottom + 1, left:right + 1].all()):
                continue
            if any(left < r + 12 * scale and right > l - 12 * scale
                   and top < b + 8 * scale and bottom > t - 8 * scale
                   for l, t, r, b in occupied):
                continue
            draw.text((x, y), row["code"], font=font, anchor="mm",
                      fill="#343536", stroke_width=max(1, scale // 2),
                      stroke_fill="#f3eee2")
            occupied.append(box)
