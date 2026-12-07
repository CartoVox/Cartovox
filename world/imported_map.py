"""The author's own picture, kept as one of the world's maps.

Someone who brings a finished map wants to keep looking at *their* map, not
only at the world CartoVox reconstructed from it. The import has always
archived the uploaded file beside the world; this places it on a whole-world
sheet exactly where the import put it -- the detected frame cropped, the
ocean margin trimmed, the sheet sized and centred as the author chose -- so
pins, journeys and the gazetteer line up over it. Around a regional map the
simulated world is shown lightly washed, so the picture stays the subject.

Imported worlds keep their own frame (``world.frame``: the seam is never
moved for an import), which is what makes the placement recorded at import
time the placement on the finished world.
"""

from __future__ import annotations

import glob
import json
import os
from typing import Any, Dict, Optional

from PIL import Image, ImageOps
from .windows_safe import replacing

FILENAME = "imported_map.png"
SOURCE_PREFIX = "source_map_original"
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif")
MAX_WIDTH = 4096
MIN_WIDTH = 1024
#: How much the simulated surroundings are washed toward paper.
WASH = 0.4
PAPER = (238, 233, 220)


def _source(world_dir: str) -> Optional[str]:
    for path in sorted(glob.glob(os.path.join(world_dir, SOURCE_PREFIX + ".*"))):
        if path.lower().endswith(IMAGE_EXTENSIONS):
            return path
    return None


def _recipe(world_dir: str) -> Dict[str, Any]:
    try:
        with open(os.path.join(world_dir, "terrain_import_recipe.json"), encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _crop_fraction(image: Image.Image, box) -> Image.Image:
    """Crop by a (top, left, bottom, right) box in fractions, as the import did."""
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return image
    top, left, bottom, right = (float(value) for value in box)
    return image.crop((int(left * image.width), int(top * image.height),
                       max(int(left * image.width) + 1, int(round(right * image.width))),
                       max(int(top * image.height) + 1, int(round(bottom * image.height)))))


def compose(world_dir: str) -> Optional[Image.Image]:
    """The sheet, or None for a world that was not imported from a picture."""
    recipe = _recipe(world_dir)
    path = _source(world_dir)
    if not recipe or path is None:
        return None
    with Image.open(path) as handle:
        picture = ImageOps.exif_transpose(handle).convert("RGB")
    frame = recipe.get("source_frame") or {}
    bounds = frame.get("bounds")
    if frame.get("applied") and isinstance(bounds, list) and len(bounds) == 4:
        picture = picture.crop(tuple(int(value) for value in bounds))
    shape = (recipe.get("shape_placement") or {}).get("shape")
    if shape:
        from .shape_import import placed_picture, plan
        size = recipe.get("working_shape") or (picture.height, picture.width)
        return placed_picture(picture, plan(shape, *size))
    completion = recipe.get("world_completion") or {}
    if not completion.get("enabled"):
        width = max(MIN_WIDTH, min(MAX_WIDTH, picture.width))
        return picture.resize((width, width // 2), Image.Resampling.LANCZOS)
    picture = _crop_fraction(picture, completion.get("source_trim_box"))
    canvas_height, canvas_width = completion["canvas_shape"]
    top, left, bottom, right = completion["placed_bounds_pixels"]
    # Wide enough to keep the picture's own detail, within reason.
    wanted = picture.width * canvas_width / max(1, right - left)
    width = int(max(MIN_WIDTH, min(MAX_WIDTH, wanted)))
    height = width // 2
    relief = next((candidate for candidate in (
        os.path.join(world_dir, "projection_sources", "01_relief.png"),
        os.path.join(world_dir, "01_relief.png")) if os.path.isfile(candidate)), None)
    if relief:
        with Image.open(relief) as handle:
            base = handle.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        base = Image.blend(base, Image.new("RGB", base.size, PAPER), WASH)
    else:
        base = Image.new("RGB", (width, height), PAPER)
    scale_x, scale_y = width / canvas_width, height / canvas_height
    box = (int(round(left * scale_x)), int(round(top * scale_y)),
           int(round(right * scale_x)), int(round(bottom * scale_y)))
    base.paste(picture.resize((max(1, box[2] - box[0]), max(1, box[3] - box[1])),
                              Image.Resampling.LANCZOS), box[:2])
    return base


def write(world_dir: str) -> Optional[str]:
    """Write the sheet beside the world, or remove a stale one; the path or None."""
    target = os.path.join(world_dir, FILENAME)
    sheet = compose(world_dir)
    if sheet is None:
        if os.path.isfile(target):
            os.remove(target)
        return None
    with replacing(target) as temporary:
        sheet.save(temporary, format="PNG", optimize=True)
    return target
