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


#: A picture over the whole-decode size (world/import_picture.py) is read in
#: bands and reduced to this long side before anything else touches it: the
#: widest sheet. The banded resize then holds at most a few sheets' worth of
#: rows (about 50 MB for a 537 MP map), however big the picture.
READ_SIDE = MAX_WIDTH


def _read(path: str) -> tuple[Image.Image, float, float]:
    """The picture upright and in RGB, and the x and y scale it was read at.

    Up to the whole-decode size it is decoded whole, exactly as before. A
    bigger one (up to the import's 537 MP cap) was once decoded whole here
    after the world had finished: over a gigabyte for a 134 MP map, and
    Pillow's decompression-bomb error past 179 MP, which failed the build.
    """
    from .import_picture import WHOLE_DECODE_PIXELS, PictureTooLarge, open_picture
    source = open_picture(path)
    if source.width * source.height <= WHOLE_DECODE_PIXELS:
        with Image.open(path) as handle:
            return ImageOps.exif_transpose(handle).convert("RGB"), 1.0, 1.0
    try:
        reduced = source.thumbnail((READ_SIDE, READ_SIDE), Image.Resampling.LANCZOS)
    except PictureTooLarge:
        # A JPEG scales by 1/2, 1/4 or 1/8 as it decodes and keeps twice the
        # request; at half the sheet's width its draft fits the whole-decode cap.
        reduced = source.thumbnail((READ_SIDE // 2, READ_SIDE // 2), Image.Resampling.LANCZOS)
    picture = source.upright(reduced).convert("RGB")
    width, height = source.size
    if source.orientation in (5, 6, 7, 8):
        width, height = height, width
    return picture, picture.width / width, picture.height / height


class _Bands:
    """A crop of a band-readable picture that is only ever read a band at a
    time. ``crop`` and ``resize`` answer as ``Image.crop`` and
    ``Image.resize`` would on the whole picture converted to RGB, byte for
    byte (``world.import_picture.resize_bands``), without decoding it whole:
    a 75 MP map no longer costs a whole decoded copy after its world is built."""

    def __init__(self, source, box: tuple[int, int, int, int]):
        self.source, self.box = source, box

    @property
    def width(self) -> int:
        return self.box[2] - self.box[0]

    @property
    def height(self) -> int:
        return self.box[3] - self.box[1]

    def crop(self, box) -> "_Bands":
        left, top, right, bottom = (int(value) for value in box)
        x, y = self.box[0], self.box[1]
        if not (0 <= left < right <= self.width and 0 <= top < bottom <= self.height):
            # Pillow pads a crop outside the picture; read whole for that.
            return self.image().crop((left, top, right, bottom))
        return _Bands(self.source, (x + left, y + top, x + right, y + bottom))

    def _rows(self, rows: int):
        left, top, right, bottom = self.box
        for band_top, band in self.source.bands(rows):
            low, high = max(top, band_top), min(bottom, band_top + band.height)
            if low < high:
                yield low - top, band.crop((left, low - band_top, right, high - band_top)).convert("RGB")
            if band_top + band.height >= bottom:
                break

    def resize(self, size, resample) -> Image.Image:
        from .import_picture import resize_bands
        return resize_bands(self._rows, (self.width, self.height), "RGB", tuple(size), resample,
                            band_rows=lambda multiple=1, **_: self.source.band_rows(multiple))

    def image(self) -> Image.Image:
        return self.resize((self.width, self.height), Image.Resampling.NEAREST)


def _region(path: str):
    """The picture for a flat sheet: band-read when it can be (an upright PNG
    or TIFF up to the whole-decode size), else as ``_read`` reads it."""
    from .import_picture import WHOLE_DECODE_PIXELS, open_picture
    source = open_picture(path)
    if (source.streamed and source.orientation == 1
            and source.width * source.height <= WHOLE_DECODE_PIXELS):
        return _Bands(source, (0, 0, source.width, source.height)), 1.0, 1.0
    return _read(path)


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
    shape = (recipe.get("shape_placement") or {}).get("shape")
    picture, scale_x, scale_y = _read(path) if shape else _region(path)
    frame = recipe.get("source_frame") or {}
    bounds = frame.get("bounds")
    if frame.get("applied") and isinstance(bounds, list) and len(bounds) == 4:
        if scale_x == scale_y == 1.0:
            picture = picture.crop(tuple(int(value) for value in bounds))
        else:
            left, top, right, bottom = (float(value) for value in bounds)
            picture = picture.crop((int(left * scale_x), int(top * scale_y),
                                    max(int(left * scale_x) + 1, round(right * scale_x)),
                                    max(int(top * scale_y) + 1, round(bottom * scale_y))))
    # The picture's own size, as the import measured it, whatever it was read at.
    full_width = picture.width / scale_x
    if shape:
        from .shape_import import placed_picture, plan
        size = recipe.get("working_shape") or (round(picture.height / scale_y), round(full_width))
        return placed_picture(picture, plan(shape, *size, sheet=recipe.get("sheet")))
    completion = recipe.get("world_completion") or {}
    if not completion.get("enabled"):
        width = max(MIN_WIDTH, min(MAX_WIDTH, round(full_width)))
        return picture.resize((width, width // 2), Image.Resampling.LANCZOS)
    picture = _crop_fraction(picture, completion.get("source_trim_box"))
    canvas_height, canvas_width = completion["canvas_shape"]
    top, left, bottom, right = completion["placed_bounds_pixels"]
    # Wide enough to keep the picture's own detail, within reason.
    wanted = picture.width / scale_x * canvas_width / max(1, right - left)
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
