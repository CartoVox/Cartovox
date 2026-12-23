"""A disc world's whole face as one square picture.

The Chronicle's map, the weather year's recording and season map, and the
exported animations draw a whole world at a time. For a globe that is its
flat map; a disc's globe is hidden (world/disc_worlds.py), so they draw one
face of the disc instead: a square with the hub in the middle, the rim
:data:`~world.disc_worlds.FRAME_PAST_RIM` of the way out, its Edge, and the
dark past it. The browser places its marks on the same square
(web/continent-maps.js ``discSheet``).

The ground is the disc's own map's; what is only saved on the hidden globe's
grid (borders of a year, a spread, an ash fall) is read at each pixel's own
place and kept to that ground's land or sea.
"""

from __future__ import annotations

import io
from functools import cached_property
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np
from PIL import Image

from .disc_worlds import (FRAME_PAST_RIM, disc_of, edge_paint, face_region, plane_km, saved_level,
                          two_sided)
from .ui_text import Text

FACES = ("front", "back")
#: The grounds a whole-disc picture is drawn in: the map's own views, and
#: ``realms``, the map's provinces in the colour of the realm that holds them.
VIEWS = ("natural_colour", "relief", "biomes", "realms")
SIZES = (512, 1024, 2048)
#: Ground under a replay's colours: the sea, and the land from low to high.
QUIET_SEA = (24, 32, 44)
QUIET_LAND = ((55, 55, 55), (125, 120, 110))


def half_km(disc: Mapping[str, Any]) -> float:
    """Half the square's side, km: the rim and the dark a little past it."""
    return float(disc["rim_km"]) * FRAME_PAST_RIM


def clean_face(disc: Mapping[str, Any], face: Any) -> str:
    """The face asked for; a disc with one face has only its front."""
    face = str(face or "front")
    if face not in FACES:
        raise ValueError(Text("Choose the disc's front or its back."))
    if face_region(disc, face) is None:
        raise ValueError(Text("This disc has only one face."))
    return face


def fractions(disc: Mapping[str, Any], lat, lon, face: str = "front"
              ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Where places of the hidden globe lie on the square (0 to 1 from its
    left and top), and which of them are on this face, inside the rim."""
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    x, y = plane_km(disc, lat, lon)
    side = 2.0 * half_km(disc)
    shown = np.hypot(x, y) <= float(disc["rim_km"])
    if two_sided(disc):
        shown = shown & ((lat < 0.0) == (face == "back"))
    return 0.5 + x / side, 0.5 - y / side, shown


class DiscSheet:
    """One face of a built disc world, read at the pixels of its square."""

    def __init__(self, world_dir: str, disc: Mapping[str, Any], face: str = "front",
                 size: int = 1024):
        from .frame_weather import FrameMap
        self.world_dir = str(world_dir)
        self.face = clean_face(disc, face)
        self.disc: Dict[str, Any] = dict(disc)
        self.size = int(size)
        self.region = str(face_region(disc, self.face))
        self.level = saved_level(self.world_dir)
        self.map = FrameMap(self.world_dir, region=self.region, level=self.level)

    @cached_property
    def _plane(self) -> Tuple[np.ndarray, np.ndarray]:
        """The plane's km at each column's and each row's centre."""
        half = half_km(self.disc)
        at = (np.arange(self.size) + 0.5) / self.size * 2.0 * half - half
        return at, -at

    @cached_property
    def past(self) -> np.ndarray:
        """The pixels past the rim."""
        x, y = self._plane
        return np.hypot(x[None, :], y[:, None]) > float(self.disc["rim_km"])

    @cached_property
    def degrees(self) -> Tuple[np.ndarray, np.ndarray]:
        """The hidden globe's latitude and longitude under each pixel."""
        lat, lon = self.map.frame.inverse_km(*np.meshgrid(*self._plane))
        return np.nan_to_num(lat), np.nan_to_num(lon)

    @cached_property
    def _ground(self) -> Tuple[np.ndarray, np.ndarray]:
        f = self.map.frame
        x, y = self._plane
        rows = (f.y_max_km - y) / f.cell_km - 0.5
        cols = (x - f.x_min_km) / f.cell_km - 0.5
        scale = self.size / (2.0 * half_km(self.disc)) * f.cell_km
        land, height = np.zeros((self.size,) * 2, bool), np.zeros((self.size,) * 2, np.float32)
        for top in range(0, self.size, 128):
            band = slice(top, top + 128)
            ground = self.map.target.ground(np.clip(rows[band], 0, f.h - 1), np.clip(cols, 0, f.w - 1), scale)
            land[band] = ground["land"] & ~np.asarray(ground.get("lake", False), dtype=bool)
            height[band] = ground["elevation"]
        return land, height

    @property
    def land(self) -> np.ndarray:
        """The disc's own dry land under each pixel."""
        return self._ground[0]

    def at(self, values: np.ndarray) -> np.ndarray:
        """A grid of the hidden globe (its classes or its masks) at each
        pixel: the cell it lies in."""
        from .frame_weather import world_cells
        values = np.asarray(values)
        return values.reshape(-1, *values.shape[2:])[world_cells(*self.degrees, values.shape[:2])]

    def quiet_ground(self) -> np.ndarray:
        """The disc's own land and sea in the dark tones a replay is drawn
        on, as RGB."""
        land, height = self._ground
        top = max(float(height[land & ~self.past].max()) if (land & ~self.past).any() else 1.0, 1.0)
        shade = np.clip(height / top, 0.0, 1.0)[..., None]
        low, high = (np.array(tone, dtype=np.float32) for tone in QUIET_LAND)
        return np.where(land[..., None], low + (high - low) * shade, np.array(QUIET_SEA)).astype(np.uint8)

    def lay(self, picture: Image.Image) -> np.ndarray:
        """A flat picture of the whole hidden globe laid on this face, RGB."""
        from .frame_weather import bilinear
        rgb = np.asarray(picture.convert("RGB"))
        return np.stack([bilinear(rgb[..., k], *self.degrees) for k in range(3)], axis=-1)

    def point(self, lon, lat) -> Optional[Tuple[float, float]]:
        """The pixel a place lies on; None on the other face or past the rim."""
        fx, fy, shown = fractions(self.disc, lat, lon, self.face)
        return (float(fx) * self.size, float(fy) * self.size) if bool(shown) else None

    def finish(self, rgb: np.ndarray) -> Image.Image:
        """The square with its Edge and the dark past it."""
        x, y = self._plane
        out = edge_paint(rgb, x[None, :], y[:, None], self.disc, 2.0 * half_km(self.disc) / self.size)
        return Image.fromarray(np.clip(np.rint(out), 0, 255).astype(np.uint8), "RGB")

    def cut(self, picture: Image.Image) -> Image.Image:
        """A picture of the map's whole frame cut to the square."""
        f, half = self.map.frame, half_km(self.disc)
        wide, high = f.w * f.cell_km, f.h * f.cell_km
        w, h = picture.size
        box = ((-half - f.x_min_km) / wide * w, (f.y_max_km - half) / high * h,
               (half - f.x_min_km) / wide * w, (f.y_max_km + half) / high * h)
        # A frame's last cells may end a hair inside the square: the dark
        # there is painted by :meth:`finish`.
        grown = Image.new("RGB", (w + 2 * w // 16, h + 2 * h // 16))
        grown.paste(picture.convert("RGB"), (w // 16, h // 16))
        box = (box[0] + w // 16, box[1] + h // 16, box[2] + w // 16, box[3] + h // 16)
        return grown.resize((self.size, self.size), Image.Resampling.BICUBIC, box=box)


def _realm_colours(sheet: DiscSheet) -> Optional[Image.Image]:
    """The map's provinces, each in the colour of the realm holding it, and
    the borders between realms; None where no peoples are settled yet."""
    from PIL import ImageColor, ImageDraw

    from .nations import author_colours
    from .region_peoples import PeoplesNotBuilt, read
    from .styles import realm_colour_hex
    try:
        divisions = read(sheet.world_dir, sheet.region, sheet.level,
                         build_missing=False).get("divisions") or []
    except (OSError, ValueError, KeyError, PeoplesNotBuilt):
        return None
    f, half = sheet.map.frame, half_km(sheet.disc)
    size = sheet.size * 2

    def ring_px(ring):
        return [(((f.x_min_km + at[0] * f.w * f.cell_km) + half) / (2 * half) * size,
                 (half - (f.y_max_km - at[1] * f.h * f.cell_km)) / (2 * half) * size) for at in ring]

    owner = Image.new("I", (size, size), 0)
    colours = {0: (0, 0, 0)}
    author = author_colours(sheet.world_dir)
    for division in divisions:
        index = (division.get("realm") or {}).get("index")
        if index is None:
            continue
        colours[int(index) + 1] = ImageColor.getrgb(realm_colour_hex(int(index), author))
        # A ring inside another is a hole (an even count of rings round it).
        shape = np.zeros((size, size), bool)
        for ring in division.get("outline") or []:
            if len(ring) >= 3:
                inside = Image.new("1", (size, size), 0)
                ImageDraw.Draw(inside).polygon(ring_px(ring), fill=1)
                shape ^= np.asarray(inside)
        owner.paste(int(index) + 1, mask=Image.fromarray(shape))
    held = np.asarray(owner)
    if not held.any():
        return None
    table = np.zeros((max(colours) + 1, 3), np.uint8)
    for index, rgb in colours.items():
        table[index] = rgb
    edge = np.zeros(held.shape, bool)
    edge[1:] |= held[1:] != held[:-1]
    edge[:, 1:] |= held[:, 1:] != held[:, :-1]
    alpha = np.where(held > 0, np.where(edge, 235, 150), 0).astype(np.uint8)
    rgba = np.dstack([np.where(edge[..., None], (52, 40, 34), table[held]).astype(np.uint8), alpha])
    return Image.fromarray(rgba, "RGBA").resize((sheet.size,) * 2, Image.Resampling.BOX)


_KEPT: Dict[tuple, bytes] = {}
_KEPT_MOST = 12
_LAST: Optional["DiscSheet"] = None


def picture(world_dir: str, face: Any = "front", view: str = "relief", size: int = 1024) -> bytes:
    """One face's ground in ``view`` as PNG bytes, ``size`` pixels square."""
    from .region_views import render_picture
    disc = disc_of(str(world_dir))
    if disc is None:
        raise FileNotFoundError(Text("This world is not a disc."))
    if view not in VIEWS:
        raise ValueError(Text("Choose natural colour, relief, biomes or realms for the disc's map."))
    if size not in SIZES:
        raise ValueError(Text("A disc's map is 512, 1,024 or 2,048 pixels across."))
    sheet = DiscSheet(str(world_dir), disc, clean_face(disc, face), size)
    stamp: Tuple = ()
    if view == "realms":
        from .freshness import stat_stamp
        from .region_peoples import peoples_path
        stamp = (stat_stamp(peoples_path(sheet.world_dir, sheet.region, sheet.level)),)
    key = (sheet.map.key, view, size, stamp)
    if key in _KEPT:
        return _KEPT[key]
    ground = "relief" if view == "realms" else view
    with Image.open(io.BytesIO(render_picture(sheet.world_dir, sheet.region, sheet.level, size, size,
                                              view=ground))) as drawn:
        image = sheet.cut(drawn)
    if view == "realms":
        colours = _realm_colours(sheet)
        if colours is not None:
            # The realms' own colours over the ground's shape, not its hues.
            rgb = np.asarray(image, dtype=np.float32)
            grey = 150.0 + 0.45 * (rgb.mean(axis=-1, keepdims=True) - 128.0)
            image = Image.fromarray(np.where(sheet.land[..., None], grey + (rgb - rgb.mean(axis=-1, keepdims=True)) * 0.12,
                                             rgb).clip(0, 255).astype(np.uint8), "RGB")
            image = Image.alpha_composite(image.convert("RGBA"), colours).convert("RGB")
    buffer = io.BytesIO()
    sheet.finish(np.asarray(image)).save(buffer, format="PNG", compress_level=4)
    while len(_KEPT) >= _KEPT_MOST:
        _KEPT.pop(next(iter(_KEPT)), None)
    _KEPT[key] = buffer.getvalue()
    return _KEPT[key]


def date_words(date: Mapping[str, Any], face: str) -> str:
    """A step's date (world/weather_year.py ``step_date``) with the season
    this face is in: a two-sided disc's back has the other one."""
    if face != "back" or date.get("seasons_at") != "front" or not date.get("southern_season"):
        return str(date["label"])
    from .weather_year import date_label
    return str(date_label(float(date["day_of_year"]), {
        **({"month_index": date["month_index"], "day_of_month": date["day_of_month"]}
           if date.get("month_index") is not None else {}),
        "season": date["southern_season"], "at": "back", "by_light": date.get("by_light")}))


def weather_image(sheet: DiscSheet, layer: str, step: Any, steps: Any, *, ice: bool = True,
                  revision: Optional[str] = None) -> Image.Image:
    """A step of the weather year over one face, as the disc's own map plays
    it (world/frame_weather.py ``radar_png``)."""
    from .frame_weather import radar_png
    with Image.open(io.BytesIO(radar_png(sheet.world_dir, sheet.map, layer, step, steps, ice,
                                         revision=revision))) as drawn:
        return sheet.finish(np.asarray(sheet.cut(drawn)))


def _steady_sheet(world_dir: str, disc: Mapping[str, Any], face: str) -> DiscSheet:
    """The face last asked for, kept with its ground: a year is asked for
    step after step, and its ground is read once."""
    global _LAST
    sheet = DiscSheet(world_dir, disc, face)
    if _LAST is None or _LAST.map.key != sheet.map.key or _LAST.disc != sheet.disc:
        _LAST = sheet
    return _LAST


def weather_png(world_dir: str, disc: Mapping[str, Any], face: Any, *args, **kwargs) -> bytes:
    """:func:`weather_image` as PNG bytes."""
    buffer = io.BytesIO()
    weather_image(_steady_sheet(str(world_dir), disc, clean_face(disc, face)), *args,
                  **kwargs).save(buffer, format="PNG", compress_level=3)
    return buffer.getvalue()
