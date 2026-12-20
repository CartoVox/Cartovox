"""The one picture a world is shown by: its Library card, the Continue
band and the world menus (web/library.js, web/atlas-command.js).

Every kind of world is drawn the same way, so an author learns one look
(owner, 27 Nov 2026: the cards changed with the map look last chosen, and
globes, discs, regions and flat worlds each wore a different style):

* natural colour (world/natural_colour.py) lit by the map's one light
  (world/relief_light.py), from the saved world alone. Nothing here reads
  the map look, the projection, the last view or any other presentation
  setting, so changing them never changes the picture;
* filled edge to edge at :data:`ASPECT` (owner: "Stretched rectangular
  looks best -- no black space"): a globe's whole equirectangular sheet,
  which is that shape already; a flat sheet or a region cropped centred to
  it (cover, never bars); a disc whole and round, the card's height,
  centred on a soft, darkened enlargement of its own middle, so it still
  reads as a disc;
* drawn at one of :data:`SIZES` across: a card, the Continue band, and the
  band on a 4K screen. The same picture, larger.

Kept in the world's display cache (world/render_cache.py) under the files
it is drawn from (:func:`sources`), so it is drawn again only when the
world itself changes -- a rebuild, a sculpt -- and a world saved before
this picture existed is drawn on its first view.
"""

from __future__ import annotations

import io
import math
import os
from typing import Tuple

import numpy as np

#: Pixels across: a small Library card on a 1x screen, a Library card,
#: the Continue band, the band at 4K.
SIZES = (360, 720, 1600, 2560)
#: The card's own size: the one the listing reports as drawn or not.
CARD_SIZE = 720
#: Sizes made by shrinking the card's picture rather than drawn afresh, so
#: they cost a resize, never a second drawing, and look the same.
SHRUNK_FROM_CARD = (360,)
#: Width over height, the card's own (web/styles.css ``.card-media``).
ASPECT = 2.0
#: Bumped when the drawing changes, so kept pictures are drawn again.
VERSION = 2
CONTENT_TYPE = "image/webp"
WEBP_QUALITY = 86
#: What stands behind any part of a picture the world does not cover (a
#: flat sheet's outside): the natural colour's deep sea, on every kind.
BACKING_RGB = (12, 35, 64)
#: A disc's backdrop is enlarged from a rectangle this far inside its rim,
#: clear of its Edge; blurred by the card's width over BACKDROP_BLUR and
#: darkened to BACKDROP_LIGHT of its brightness.
DISC_INSET = 0.96
BACKDROP_BLUR = 60.0
BACKDROP_LIGHT = 0.55
#: A river's width on a globe's or a flat world's picture, in pixels.
RIVER_PX = 1.2


class NotPictured(LookupError):
    """A region world whose region is not chosen yet."""


def kind(world_dir: str) -> str:
    """``globe``, ``flat``, ``region`` or ``disc``."""
    from .title_picture import NotPictured as NoTitle, shape
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    try:
        return shape(world_dir)
    except NoTitle:
        if isinstance((load_manifest(world_dir) or {}).get(MANIFEST_KEY), dict):
            raise NotPictured("This world's region is not chosen yet") from None
        return "globe"


def _region_home(world_dir: str) -> Tuple[str, str]:
    from .region_worlds import home
    record = home(world_dir)
    return str(record["region"]), str(record.get("level") or "standard")


def sources(world_dir: str, shape: str) -> Tuple[str, ...]:
    """The saved files the picture is drawn from, relative to the world:
    the world's own build, never its presentation."""
    if shape == "globe":
        return ("world_data.npz",)
    if shape == "flat":
        from .ring_system import SYSTEM_FILE, cross_ring_records, is_ring_system
        if is_ring_system(world_dir):
            # A system's picture shows every ring, so every ring's saved
            # ground is one of its sources.
            found = [SYSTEM_FILE]
            for _ring, folder in cross_ring_records(world_dir):
                names = (("world_data.npz", "home_fate.json") if _ring.get("role") == "planet"
                         else ("world_data.npz", "flat_world.json"))
                for name in names:
                    found.append(os.path.relpath(os.path.join(folder, name), world_dir))
            return tuple(found)
        return ("world_data.npz", "flat_world.json")
    from .region_generation import build_path
    from .region_worlds import card_paths
    rid, level = _region_home(world_dir)
    picture, _facts = card_paths(world_dir, rid)
    return (os.path.relpath(build_path(world_dir, rid, level), world_dir),
            os.path.relpath(picture, world_dir))


def stamp(world_dir: str) -> Tuple[str, str]:
    """The world's kind and a short digest of what its picture is drawn
    from: the version the Library asks for it under."""
    from .freshness import digest, stat_stamp
    shape = kind(world_dir)
    rows = [(name, stat_stamp(os.path.join(world_dir, name))) for name in sources(world_dir, shape)]
    if shape in ("region", "disc"):
        rows.append(_region_home(world_dir))
    from .home_fate import stamp as fate_stamp
    from .ring_system import primary_ring_dir
    fate = fate_stamp(primary_ring_dir(world_dir) if shape == "flat" else world_dir)
    if fate is not None:
        rows.append(("home_fate.json", fate))
    return shape, digest([VERSION, shape, rows], default=str)[:16]


def _key(world_dir: str, size: int) -> Tuple[str, str, str]:
    from . import render_cache
    shape, version = stamp(world_dir)
    return shape, version, render_cache.key("card-picture", VERSION, shape, int(size), version)


def listing(world_dir: str) -> dict | None:
    """What the Library's listing says of the picture: the version to ask
    for, and whether the card's size is drawn already (else the card shows
    its old picture while this one is drawn). None when there is none."""
    from . import render_cache
    try:
        shape, version, cache_key = _key(world_dir, CARD_SIZE)
        ready = render_cache.kept(world_dir, cache_key)
        if not ready and shape in ("region", "disc"):
            from .region_generation import shown_record
            from .region_worlds import card_paths
            rid, level = _region_home(world_dir)
            saved, _facts = card_paths(world_dir, rid)
            if not os.path.isfile(saved) and shown_record(world_dir, rid, level) is None:
                return None
    except (NotPictured, FileNotFoundError, KeyError, OSError, ValueError):
        return None
    return {"v": version, "ready": ready}


def picture(world_dir: str, size: int) -> bytes:
    """The world's picture ``size`` pixels across, WebP, from the display
    cache or drawn now. ``ValueError`` for a size not in :data:`SIZES`;
    :class:`NotPictured` for a region world with no region yet."""
    from . import render_cache
    size = int(size)
    if size not in SIZES:
        raise ValueError(f"A card picture is {', '.join(str(s) for s in SIZES)} pixels")
    shape, version, cache_key = _key(world_dir, size)

    def unchanged() -> bool:
        try:
            return stamp(world_dir)[1] == version
        except (NotPictured, FileNotFoundError, KeyError, OSError, ValueError):
            return False

    if size in SHRUNK_FROM_CARD:
        return render_cache.cached(world_dir, cache_key,
                                   lambda: shrink(picture(world_dir, CARD_SIZE), size),
                                   keep=unchanged)
    return render_cache.cached(world_dir, cache_key, lambda: draw(world_dir, shape, size),
                               keep=unchanged)


def shrink(body: bytes, size: int) -> bytes:
    """The card's picture ``size`` pixels across, resampled from its WebP."""
    from PIL import Image
    with Image.open(io.BytesIO(body)) as image:
        image.load()
        width, height = int(size), max(1, round(int(size) * image.height / image.width))
        small = image.resize((width, height), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    small.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=4)
    return buffer.getvalue()


def draw(world_dir: str, shape: str, size: int) -> bytes:
    """The picture, drawn now (:func:`picture` keeps it)."""
    width, height = int(size), max(1, round(int(size) / ASPECT))
    if shape in ("globe", "flat"):
        source_dir = world_dir
        if shape == "flat":
            from .ring_system import is_ring_system
            if is_ring_system(world_dir):
                image = _system_picture(world_dir, width, height)
            else:
                image = _fields_picture(source_dir, width, height, flat=True)
        else:
            image = _fields_picture(source_dir, width, height, flat=False)
    else:
        image = _region_picture(world_dir, width, height, disc=shape == "disc")
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=4)
    return buffer.getvalue()


#: The sea-coloured line between a ring system card's rings, pixels.
SYSTEM_GAP_PX = 2


def _system_picture(world_dir: str, width: int, height: int):
    """One shallow strip of every ring, stacked: the system's whole shape.

    Each ring keeps its own map's natural colour and light, enlarged to the
    strip's own aspect, with a thin sea-coloured gap between neighbours.
    """
    from PIL import Image
    from .ring_system import cross_ring_records
    folders = [folder for _ring, folder in cross_ring_records(world_dir)]
    if not folders:
        return Image.new("RGB", (width, height), BACKING_RGB)
    available = height - SYSTEM_GAP_PX * (len(folders) - 1)
    picture = Image.new("RGB", (width, height), BACKING_RGB)
    for index, folder in enumerate(folders):
        y = index * available // len(folders) + index * SYSTEM_GAP_PX
        strip_height = (index + 1) * available // len(folders) - index * available // len(folders)
        strip = _fields_picture(folder, width, strip_height,
                                flat=os.path.isfile(os.path.join(folder, "flat_world.json")),
                                aspect=width / max(strip_height, 1))
        picture.paste(strip.convert("RGB"), (0, y))
    return picture


def cover_box(columns: float, rows: float, aspect: float = ASPECT) -> Tuple[float, float, float, float]:
    """The centred part of a ``columns`` x ``rows`` sheet of ``aspect``:
    the whole width of a sheet wider than that, else its whole height."""
    if columns / max(rows, 1e-9) >= aspect:
        wide = rows * aspect
        return ((columns - wide) / 2.0, 0.0, (columns + wide) / 2.0, float(rows))
    high = columns / aspect
    return (0.0, (rows - high) / 2.0, float(columns), (rows + high) / 2.0)


def _spread(rgb: np.ndarray, keep: np.ndarray, passes: int = 3) -> np.ndarray:
    """``rgb`` with the cells outside ``keep`` given their kept neighbours'
    mean, ``passes`` cells deep: the land's colour reaches a little under
    the sea and the sea's under the land, so an enlarged coast is one
    colour or the other, never a blend of both."""
    rgb = rgb.copy()
    keep = keep.copy()
    for _ in range(passes):
        total = np.zeros_like(rgb)
        count = np.zeros(keep.shape, dtype=np.float32)
        for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
            total += np.roll(rgb * keep[..., None], step, axis)
            count += np.roll(keep, step, axis)
        grow = ~keep & (count > 0)
        rgb[grow] = total[grow] / count[grow][:, None]
        keep = keep | grow
    return rgb


def _soft(mask: np.ndarray, wrap: bool) -> np.ndarray:
    """``mask`` as a share, each cell the mean of the nine round it: read
    enlarged at a half, a coast is a curve, not a staircase of cells."""
    share = mask.astype(np.float32)
    padded = np.pad(share, 1, mode="edge")
    if wrap:
        padded[:, 0], padded[:, -1] = padded[:, -2], padded[:, 1]
    rows, columns = share.shape
    return sum(padded[1 + dy:1 + dy + rows, 1 + dx:1 + dx + columns]
               for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9.0


def _fields_picture(world_dir: str, width: int, height: int, *, flat: bool,
                    aspect: float = ASPECT):
    """A globe's or a flat world's saved fields in natural colour, enlarged
    to the picture before they are lit, so the coasts, lakes and the light
    are drawn at its pixels rather than each cell made a block."""
    from PIL import Image
    from . import relief_light
    from .natural_colour import WATER_RGB, native_rgb, source_spec
    from .species_ranges import saved_radius_km
    from .sphere import Grid
    radius_km = saved_radius_km(world_dir)
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        spec = source_spec(data)
        # Cards show the sea as open water: a cold world's saved ice cover
        # turned whole oceans white (an older world drew a frozen sea with a
        # warm rectangle in it), where its biome sheet showed blue sea.
        rgb = native_rgb(data, radius_km=radius_km, spec=spec, sea_ice=False,
                         world_dir=world_dir).astype(np.float32)
        elevation = np.asarray(data["elevation"], dtype=np.float32)
        land = np.asarray(data["land"], dtype=bool)
        names = set(data.files)
        lake = np.asarray(data["lake"], dtype=bool) if "lake" in names else np.zeros(land.shape, bool)
        river = (np.asarray(data["is_river"], dtype=bool) & land if "is_river" in names
                 else np.zeros(land.shape, bool))
        inside = (np.asarray(data["flat_inside"], dtype=bool)
                  if flat and "flat_inside" in names else None)
    rows, columns = land.shape
    if flat:
        from .flat_library import saved_grid
        grid = saved_grid(world_dir, {"flat_inside": inside} if inside is not None else None)
        cell_x = np.asarray(getattr(grid, "dlon_km", grid.cell_km), dtype=np.float64)
        cell_y = float(grid.dlat_km)
    else:
        grid = Grid(columns, rows, radius_km)
        cell_x, cell_y = grid.dlon_km, float(grid.dlat_km)
    wrap = not flat
    box = cover_box(columns, rows, aspect)

    def up(values, resample=Image.Resampling.BICUBIC):
        return np.asarray(Image.fromarray(np.asarray(values, dtype=np.float32), "F")
                          .resize((width, height), resample, box=box))

    def up_rgb(values):
        return np.dstack([up(values[..., channel]) for channel in range(3)])

    # The ground's light terms read across cells, at the grid's own size,
    # as the World map's tiles read them (world/map_tiles.py).
    ground = np.maximum(elevation, 0.0)
    terms = relief_light.cell_terms(ground, land, cell_x, cell_y, wrap=wrap)
    dry = land & ~lake & ~river
    on_land = up(_soft(land, wrap)) >= 0.5
    picture = np.where(on_land[..., None], up_rgb(_spread(rgb, dry)), up_rgb(_spread(rgb, ~land)))
    # Lakes in the natural colour's own water; rivers in it too, drawn as a
    # thin smooth line however far the sheet is enlarged (RIVER_PX across)
    # rather than each river cell made a block.
    from .home_fate import DEAD_WATER_RGB, dead_water
    water_colour = DEAD_WATER_RGB if dead_water(world_dir) else WATER_RGB
    picture[(up(_soft(lake, wrap)) >= 0.5) & on_land] = water_colour
    scale = max(width / max(box[2] - box[0], 1e-9), 1.0)
    # Pixels from a river's middle: the enlarged share falls off a cell's
    # width either side of it.
    away = (1.0 - np.clip(up(river, Image.Resampling.BILINEAR), 0.0, 1.0)) * scale
    ink = np.clip(RIVER_PX / 2.0 + 0.5 - away, 0.0, 1.0) * on_land
    picture += (np.asarray(water_colour, dtype=np.float32) - picture) * ink[..., None]
    # Slopes at the picture's own pixels, from the enlarged ground.
    z = np.maximum(up(elevation), 0.0)
    pixel_y = cell_y * (box[3] - box[1]) / height
    if flat:
        pixel_x = float(np.mean(cell_x)) * (box[2] - box[0]) / width
    else:
        latitude = np.deg2rad(90.0 - (np.arange(height) + 0.5) * 180.0 / height)
        pixel_x = np.maximum(2.0 * math.pi * radius_km * np.cos(latitude) / width, 1e-3)
    east, south = relief_light.slopes(z, pixel_x, pixel_y, wrap=wrap)
    value = relief_light.relief(relief_light.hillshade(east, south),
                                up(terms["ambient"], Image.Resampling.BILINEAR),
                                up(terms["valley"], Image.Resampling.BILINEAR))
    lit = relief_light.apply(picture.astype(np.float32), value, on_land, sea=0.0)
    if inside is not None:
        lit[up(inside, Image.Resampling.BILINEAR) < 0.5] = BACKING_RGB
    return Image.fromarray(np.clip(lit, 0, 255).astype(np.uint8), "RGB")


def _region_picture(world_dir: str, width: int, height: int, *, disc: bool):
    """A region world's own map in natural colour (world/region_views.py
    ``render_picture``, the view its card was always drawn in), the region
    covering the picture; a disc whole (:func:`_disc_card`)."""
    from PIL import Image
    from . import region_maps as rm
    from .region_generation import shown_record
    from .region_views import render_picture
    from .region_worlds import CARD_VIEW, card_paths, home
    from .title_picture import rim_share
    record = home(world_dir)
    rid, level = str(record["region"]), str(record.get("level") or "standard")
    saved_card, _facts = card_paths(world_dir, rid)
    if os.path.isfile(saved_card) and shown_record(world_dir, rid, level) is None:
        # Backups carry this map with them while their region tiles rebuild.
        with Image.open(saved_card) as saved:
            whole = saved.convert("RGBA")
        frame_w, frame_h = whole.size
    else:
        frame = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)["steps"][-1].frame
        frame_w, frame_h = frame.w, frame.h
        whole = None
    if disc:
        # The whole disc, its rim the picture's height.
        side = max(height, int(math.ceil(height / rim_share(record["disc"]))))
        dimensions = (side, max(1, round(side * frame_h / max(frame_w, 1))))
    else:
        scale = max(width / max(frame_w, 1), height / max(frame_h, 1))
        dimensions = (max(width, int(math.ceil(frame_w * scale))),
                      max(height, int(math.ceil(frame_h * scale))))
    if whole is None:
        body = render_picture(world_dir, rid, level, *dimensions, view=CARD_VIEW)
        with Image.open(io.BytesIO(body)) as rendered:
            whole = rendered.convert("RGBA")
    elif whole.size != dimensions:
        whole = whole.resize(dimensions, Image.Resampling.LANCZOS)
    if disc:
        return _disc_card(whole, width, height, rim_share(record["disc"]))
    backed = Image.new("RGBA", whole.size, (*BACKING_RGB, 255))
    backed.alpha_composite(whole)
    return backed.convert("RGB").resize((width, height), Image.Resampling.LANCZOS,
                                        box=cover_box(*dimensions))


def _disc_card(whole, width: int, height: int, rim: float):
    """The round disc whole, its rim the picture's height, centred on a
    soft, darkened enlargement of its own middle (owner, 27 Nov 2026: a
    disc must read as a disc, with no empty space round it)."""
    from PIL import Image, ImageEnhance, ImageFilter
    side_w, side_h = whole.size
    # The backdrop: the widest card-shaped rectangle inside the rim,
    # enlarged to the card, blurred and darkened.
    across = rim * side_w * DISC_INSET * ASPECT / math.hypot(ASPECT, 1.0)
    inner = (side_w / 2.0 - across / 2.0, side_h / 2.0 - across / ASPECT / 2.0,
             side_w / 2.0 + across / 2.0, side_h / 2.0 + across / ASPECT / 2.0)
    flat = Image.new("RGBA", whole.size, (*BACKING_RGB, 255))
    flat.alpha_composite(whole)
    backdrop = flat.convert("RGB").resize((width, height), Image.Resampling.BILINEAR, box=inner)
    backdrop = backdrop.filter(ImageFilter.GaussianBlur(radius=max(2.0, width / BACKDROP_BLUR)))
    backdrop = ImageEnhance.Brightness(backdrop).enhance(BACKDROP_LIGHT).convert("RGBA")
    # The disc itself: its frame cut to the square round its rim.
    left, top = (side_w - height) / 2.0, (side_h - height) / 2.0
    disc = whole.resize((height, height), Image.Resampling.LANCZOS,
                        box=(left, top, left + height, top + height))
    backdrop.alpha_composite(disc, ((width - height) // 2, 0))
    return backdrop.convert("RGB")
