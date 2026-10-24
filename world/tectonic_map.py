"""The map browser's plate picture, with independently adjustable land contrast."""
import numpy as np
from matplotlib.colors import to_rgb

from .frames import shift_x
from .render import BOUNDARY_STYLES

#: Plate edges, and the motion marks drawn over the selected plates.
EDGE_RGB = (62, 65, 72)
ARROW_COLOUR = "#161616"


def paint(geography, data, categories, selected, land, fill, frame=None):
    """Selected plates tinted over ``geography``; ``fill`` (0 to 1) is how much
    of the geography shows through on their land. Plate edges wrap east-west
    where the map's ``frame`` does (the world's own grid when None)."""
    ids = np.asarray(data["plate_id"])
    rgb = np.full_like(geography, 235.)
    for category in categories:
        if category["key"] not in selected:
            continue
        mask = ids == category["value"]
        colour = np.asarray(to_rgb(category["color"])) * 255
        rgb[mask] = colour * .7 + 255 * .3
        rgb[mask & land] = rgb[mask & land] * (1 - fill) + geography[mask & land] * fill
    edge = ids != shift_x(ids, 1, frame)
    edge[1:] |= ids[1:] != ids[:-1]
    rgb[edge] = EDGE_RGB
    if "boundary_type" in data.files:
        boundary = np.asarray(data["boundary_type"])
        for kind, (colour, _weight, _label) in BOUNDARY_STYLES.items():
            rgb[boundary == kind] = np.asarray(to_rgb(colour)) * 255
    if all(name in data.files for name in ("plate_velocity_east", "plate_velocity_north")):
        rgb = _motion_marks(rgb, ids, selected, np.asarray(data["plate_velocity_east"]),
                            np.asarray(data["plate_velocity_north"]))
    return rgb


def _motion_marks(rgb, ids, selected, east, north):
    """Small direction arrows on a lattice over the selected plates.

    They read the saved tangent field's direction, independently of its
    units; the hover gives the speed in physical units at the world's radius.
    """
    from PIL import Image, ImageDraw
    image = Image.fromarray(np.clip(rgb, 0, 255).astype("uint8"))
    draw = ImageDraw.Draw(image)
    step = max(12, ids.shape[1] // 26)
    for y in range(step // 2, ids.shape[0], step):
        for x in range(step // 2, ids.shape[1], step):
            if str(int(ids[y, x])) not in selected:
                continue
            norm = float(np.hypot(east[y, x], north[y, x]))
            if not np.isfinite(norm) or norm <= 0:
                continue
            u, v = float(east[y, x]) / norm, -float(north[y, x]) / norm
            end = (x + u * step * .3, y + v * step * .3)
            draw.line(((x, y), end), fill=ARROW_COLOUR, width=1)
            draw.line(((end[0] - u * 3 - v * 2, end[1] - v * 3 + u * 2), end,
                       (end[0] - u * 3 + v * 2, end[1] - v * 3 - u * 2)), fill=ARROW_COLOUR, width=1)
    return np.asarray(image, dtype=float)
