"""Frames of a world while it is still being built.

A finished world is worth the wait; a blank progress bar for a minute and a
half is not, and it is the same wait either way. Nothing about the pipeline
changes here -- the simulation runs exactly as it did, in the same order, to
the same numbers. What changes is that some of its intermediate results are
also drawn, cheaply, and handed to whoever is watching.

The frames are deliberately few and deliberately early:

* **relief**, as soon as tectonics has settled the seam -- measured at about
  six seconds into a Quick build, which is the first moment there is a world
  to look at at all.
* **climate**, once the first climate solve has decided where it rains and
  where it freezes, drawn over the same relief.
* **biomes**, once the climate and the rivers have decided what grows where,
  with the rivers and lakes on it. It is the stage where a world stops
  looking like terrain and starts looking like somewhere.
* **map**, the world's own landmarks-and-routes map, the moment the data
  maps are drawn. Nothing is drawn for it; the frame only points at the file.
  A build with atlas plates spends most of its time after this one.

Every frame is provisional and says so: nothing is saved until the build
ends, and later stages still move what an earlier frame showed (ice cuts
fjords, rivers carve valleys and build deltas).

The first three are drawn by `world.preview`'s fast ramp and hillshade, the
renderer the seed previews already use, at the grid's own size, so each adds
a few hundredths of a second rather than a stage. A frame that cannot be
drawn is skipped in silence: a decorative picture must never be able to fail
a build.

A rebuild shows the same pictures (``emitter(..., fields=False)``) but writes
no packed fields: there is no build workbench for a world that already
exists, which has the Sculptor.

**The ground to work on while it builds.** Beside each picture the emitter
also writes the numbers it was drawn from, packed (:func:`pack_fields`), so the
browser can let an author start work on what already exists: stage terrain
edits over the relief (the very field the rebuild applies sculpt edits to --
the relief frame is emitted at exactly that point in the pipeline), and read
heights, climate and biomes cell by cell. The fields are copies taken from
arrays the pipeline already holds; nothing is computed for them and nothing is
read back, so the build cannot tell whether anyone is working on them. They
are scaffolding for the length of one build: the job runner removes them when
the build ends (:func:`discard_fields`), whatever way it ends.
"""

from __future__ import annotations

import json
import os
import struct
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np
from .windows_safe import atomic_write_bytes, replacing


#: Where frames are written inside the world folder. The directory is already
#: used for seed thumbnails, and is not part of the saved scientific record.
PREVIEW_DIRNAME = "previews"

#: Stage -> the file it writes and what to call it while it is on screen,
#: in the order a build reaches them. The map stage writes nothing: its file
#: is the world's own map, named by the pipeline when it emits it.
FRAMES: Dict[str, Dict[str, Optional[str]]] = {
    "relief": {
        "file": "live-relief.png",
        "label": "Land and relief",
        "note": "The plates have settled. Climate, rivers and life come next.",
    },
    "climate": {
        "file": "live-climate.png",
        "label": "Rain and warmth",
        "note": "The first climate on the raw land. Ice and rivers will still reshape it.",
    },
    "biomes": {
        "file": "live-biomes.png",
        "label": "Biomes and rivers",
        "note": "What grows where, and where the water runs. Towns, realms and names come next.",
    },
    "map": {
        "file": None,
        "label": "Towns, roads and names",
        # Said of what it shows: the Landmarks & routes sheet, drawn as a map
        # (world/render.py), not yet the styled map the world opens on.
        "note": "Where the towns, roads and landmarks fell. The other maps and the story are still being written.",
    },
}


#: Stage -> the packed field written beside its frame (see the module notes).
FIELD_FILES: Dict[str, str] = {
    "relief": "live-relief.cvlf",
    "biomes": "live-biomes.cvlf",
}

#: Magic for a packed live field. Distinct from the Sculptor's ``CVSF`` (one
#: saved elevation) because a stage carries several arrays.
FIELD_MAGIC = b"CVLF"
FIELD_SCHEMA_VERSION = 1


def pack_fields(header: Mapping[str, Any],
                arrays: Sequence[Tuple[str, np.ndarray]]) -> bytes:
    """``CVLF`` + little-endian uint32 header length + UTF-8 JSON header +
    the arrays back to back, row-major, in the order the header lists them.

    The header names each array's dtype and byte offset (from the start of
    the body), so the reader never guesses; it is padded with spaces to a
    four-byte boundary so a typed-array view of the body can start on it.
    """
    listing = []
    bodies = []
    offset = 0
    for name, array in arrays:
        data = np.ascontiguousarray(array)
        listing.append({"name": name, "dtype": data.dtype.str,
                        "offset": offset, "bytes": int(data.nbytes)})
        bodies.append(data.tobytes())
        offset += int(data.nbytes)
        # Each array starts on a four-byte boundary too.
        pad = (-offset) % 4
        if pad:
            bodies.append(b"\0" * pad)
            offset += pad
    text = json.dumps({**dict(header), "arrays": listing},
                      separators=(",", ":")).encode("utf-8")
    text += b" " * ((-(len(FIELD_MAGIC) + 4 + len(text))) % 4)
    return FIELD_MAGIC + struct.pack("<I", len(text)) + text + b"".join(bodies)


def unpack_fields(data: bytes) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """The inverse of :func:`pack_fields` (the browser has its own reader)."""
    if data[:4] != FIELD_MAGIC:
        raise ValueError("not a packed live field")
    (length,) = struct.unpack("<I", data[4:8])
    header = json.loads(data[8:8 + length].decode("utf-8"))
    body = data[8 + length:]
    shape = (int(header["height"]), int(header["width"]))
    arrays = {}
    for row in header["arrays"]:
        start = int(row["offset"])
        chunk = body[start:start + int(row["bytes"])]
        arrays[row["name"]] = np.frombuffer(chunk, dtype=row["dtype"]).reshape(shape)
    return header, arrays


def _write_bytes(world_dir: str, name: str, payload: bytes) -> str:
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, name)
    # The same temporary-name rule as the pictures: a browser that asks
    # mid-write must get the last whole field or none.
    atomic_write_bytes(path, payload)
    return f"{PREVIEW_DIRNAME}/{name}"


def _field_header(stage: str, grid) -> Dict[str, Any]:
    return {"schema_version": FIELD_SCHEMA_VERSION, "stage": stage,
            "width": int(grid.w), "height": int(grid.h),
            "radius_km": float(grid.radius_km)}


def relief_field(world_dir: str, grid, elevation) -> str:
    """The relief as tectonics left it: the ground staged sculpt edits land on."""
    payload = pack_fields(
        {**_field_header("relief", grid),
         "note": "Height as the plates left it, before sculpt edits, erosion and ice."},
        [("elevation", np.asarray(elevation, dtype="<f4"))])
    return _write_bytes(world_dir, FIELD_FILES["relief"], payload)


def biome_field(world_dir: str, grid, biome_id, temperature, precipitation) -> str:
    """Biomes and the climate that chose them, compact enough to be cheap.

    Tenths of a degree and whole millimetres are finer than anything the
    inspector shows, and halve what float32 would cost at Full.
    """
    from .biomes import BIOME_COLORS, BIOME_NAMES, BIOMES

    temp = np.clip(np.rint(np.asarray(temperature, dtype=float) * 10.0),
                   -32768, 32767).astype("<i2")
    rain = np.clip(np.rint(np.asarray(precipitation, dtype=float)),
                   0, 65535).astype("<u2")
    ids = np.clip(np.asarray(biome_id), 0, 255).astype("u1")
    payload = pack_fields(
        {**_field_header("biomes", grid),
         "biome_names": list(BIOME_NAMES),
         "biome_keys": [row[0] for row in BIOMES],
         "biome_colors": np.asarray(BIOME_COLORS).astype(int).tolist(),
         "scales": {"temperature_c": 0.1, "precipitation_mm": 1.0}},
        [("temperature_c", temp), ("precipitation_mm", rain), ("biome_id", ids)])
    return _write_bytes(world_dir, FIELD_FILES["biomes"], payload)


def picture_name(stage: str, prefix: str = "live") -> Optional[str]:
    """The file a stage's picture is drawn to under ``prefix``."""
    name = FRAMES[stage]["file"]
    if not name:
        return None
    return f"{prefix}-{name.split('-', 1)[1]}"


def discard_pictures(world_dir: str, prefix: str = "rebuild") -> None:
    """Remove the pictures drawn under ``prefix`` (a rebuild's, by default)."""
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    try:
        present = os.listdir(directory)
    except OSError:
        return
    names = {picture_name(stage, prefix) for stage in FRAMES} - {None}
    for name in names:
        # A write cut short leaves its temporary file (temporary_beside).
        for entry in present:
            if entry == name or entry.startswith(f".tmp-{name[:40]}-"):
                try:
                    os.remove(os.path.join(directory, entry))
                except OSError:
                    pass
    try:
        # A world that had no pictures before the rebuild had no folder for them.
        os.rmdir(directory)
    except OSError:
        pass


def discard_fields(world_dir: str) -> None:
    """Remove the packed fields once the build is over; the pictures stay.

    They exist so an author can work while a world builds. A saved world
    has its real archive, and a cancelled one is moved to the trash anyway.
    """
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    try:
        present = os.listdir(directory)
    except OSError:
        return
    for name in FIELD_FILES.values():
        # A write cut short leaves its temporary file (temporary_beside).
        for entry in present:
            if entry == name or entry.startswith(f".tmp-{name[:40]}-"):
                try:
                    os.remove(os.path.join(directory, entry))
                except OSError:
                    pass


def _write(world_dir: str, name: str, image) -> Optional[str]:
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, name)
    # Written through a temporary name so a poller that arrives mid-write
    # never reads a half-drawn PNG and decides the build produced a broken
    # image.
    with replacing(path) as temporary:
        image.save(temporary, format="PNG", optimize=False)
    return f"{PREVIEW_DIRNAME}/{name}"


def relief_frame(world_dir: str, grid, elevation, land,
                 name: Optional[str] = None) -> Optional[str]:
    """Draw the world as tectonics left it."""
    from .preview import render_fast_relief
    return _write(world_dir, name or FRAMES["relief"]["file"],
                  render_fast_relief(grid, elevation, land))


#: The flat ocean of the climate and biome frames, and their fresh water.
SEA_RGB = (24, 44, 66)
WATER_RGB = (46, 96, 158)

#: The width the climate and biome frames are drawn up to: a Sketch grid
#: (360 cells) shown full-screen read as a pixel mosaic with stepped
#: coasts. Never more than eight times the grid, and a grid this wide or
#: wider is drawn as it is.
FRAME_WIDTH = 1440


def _frame_scale(width: int) -> int:
    return int(max(1, min(8, -(-FRAME_WIDTH // max(1, int(width))))))


def _up(field, scale: int, smooth: bool):
    """One 2-D field drawn ``scale`` times larger: bilinear, or by cell."""
    from PIL import Image
    height, width = field.shape
    image = Image.fromarray(np.ascontiguousarray(field, dtype=np.float32), mode="F")
    return np.asarray(image.resize((width * scale, height * scale),
                                   Image.BILINEAR if smooth else Image.NEAREST),
                      dtype=np.float32)


def _with_coast(land_rgb, sea_rgb, land, *, smooth_land: bool):
    """Land over sea at :data:`FRAME_WIDTH`, the coast where the land's
    interpolated share crosses one half (as the candidate cards draw it), so
    it never moves more than half a cell from the simulation's own coast."""
    from PIL import Image
    land = np.asarray(land, dtype=bool)
    scale = _frame_scale(land.shape[1])
    if scale == 1:
        rgb = np.where(land[..., None], land_rgb, sea_rgb)
    else:
        ground = np.stack([_up(land_rgb[..., c], scale, smooth_land) for c in range(3)], axis=-1)
        water = np.stack([_up(sea_rgb[..., c], scale, True) for c in range(3)], axis=-1)
        alpha = np.clip((_up(land.astype(np.float32), scale, True) - 0.38) / 0.24, 0.0, 1.0)[..., None]
        rgb = ground * alpha + water * (1.0 - alpha)
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")


def climate_frame(world_dir: str, grid, elevation, land, temperature,
                  precipitation, name: Optional[str] = None) -> Optional[str]:
    """Draw where it rains and where it freezes, shaded by the relief.

    Dry ground is tan and wet ground green, on a log scale so a desert and
    a rainforest both read; ground below freezing on average whitens toward
    ice. The sea is one flat colour to the poles, as the finished map fills
    it: a cold sea used to fade into grey haze across every polar band. A
    look at the climate, not a legend.
    """
    from .preview import _fast_hillshade

    land = np.asarray(land, dtype=bool)
    # Desert (150 mm a year) to wet forest (1,500 mm), on a log scale.
    wetness = np.log(np.maximum(np.asarray(precipitation, dtype=np.float32), 1.0) / 150.0)
    rain = np.clip(wetness / np.log(10.0), 0.0, 1.0)[..., None]
    dry = np.array((204, 178, 128), dtype=np.float32)
    wet = np.array((46, 118, 64), dtype=np.float32)
    rgb = dry + (wet - dry) * rain
    cold = np.clip(-np.asarray(temperature, dtype=np.float32) / 12.0, 0.0, 1.0)[..., None]
    ice = np.array((236, 240, 244), dtype=np.float32)
    rgb = rgb + (ice - rgb) * cold
    shade = np.clip((_fast_hillshade(grid, np.asarray(elevation, dtype=np.float32)) - 0.5)
                    * 0.75 + 1.0, 0.4, 1.4)[..., None]
    rgb = rgb * shade
    sea = np.broadcast_to(np.array(SEA_RGB, dtype=np.float32), rgb.shape)
    image = _with_coast(rgb, sea, land, smooth_land=True)
    return _write(world_dir, name or FRAMES["climate"]["file"], image)


def biome_frame(world_dir: str, biome_id, land, rivers=None,
                lakes=None, name: Optional[str] = None) -> Optional[str]:
    """Draw the classified world, sea kept flat so the land reads, with the
    rivers and lakes the hydrology found on it."""
    from .biomes import BIOME_COLORS

    ids = np.asarray(biome_id)
    rgb = BIOME_COLORS[np.clip(ids, 0, len(BIOME_COLORS) - 1)]
    rgb = np.asarray(rgb, dtype=np.float32).copy()
    # One flat ocean rather than whatever the classifier assigned to water:
    # this frame exists to show the land's answer, not to be scientific.
    land = np.asarray(land, dtype=bool)
    for water in (rivers, lakes):
        if water is not None:
            rgb[np.asarray(water, dtype=bool) & land] = WATER_RGB
    sea = np.broadcast_to(np.array(SEA_RGB, dtype=np.float32), rgb.shape)
    # The classes keep their own edges (drawn by cell); only the coast is
    # smoothed.
    image = _with_coast(rgb, sea, land, smooth_land=False)
    return _write(world_dir, name or FRAMES["biomes"]["file"], image)


def map_frame(world_dir: str, name: str) -> Optional[str]:
    """The world's own map, already drawn by the build: only its path."""
    if not os.path.isfile(os.path.join(world_dir, name)):
        return None
    return name


def emitter(world_dir: str,
            callback: Optional[Callable[[Dict[str, Any]], None]],
            fields: bool = True,
            prefix: str = "live",
            ) -> Callable[..., None]:
    """Return ``emit(stage, **values)``, or a no-op when nobody is watching.

    The command line passes no callback, so a scripted build pays nothing at
    all. Every failure here is swallowed on purpose: a world must not be lost
    because a preview could not be drawn.

    Each report carries ``fields``: every packed field written so far in this
    build, by stage. The job keeps only the latest frame, and a browser that
    arrives late (a reload mid-build) must still find the relief under the
    biomes. ``fields=False`` (a rebuild) writes the pictures alone.

    ``prefix`` names the pictures: a rebuild draws ``rebuild-*.png`` so the
    pictures its world was created with stay as they were, and removes its
    own when it ends (:func:`discard_pictures`), however it ends -- a
    rebuild that stops leaves the world exactly as it found it.

    Each report also says it is ``provisional`` and where it falls in the
    run (``index`` of ``count``), so the page can say how far the picture
    has come without knowing the pipeline.
    """
    if callback is None:
        return lambda *_args, **_kwargs: None

    written: Dict[str, str] = {}
    order = list(FRAMES)

    def draw(stage: str, values: Mapping[str, Any]) -> Optional[str]:
        name = picture_name(stage, prefix)
        if stage == "relief":
            return relief_frame(world_dir, values["grid"],
                                values["elevation"], values["land"], name=name)
        if stage == "climate":
            return climate_frame(world_dir, values["grid"], values["elevation"],
                                 values["land"], values["temperature"],
                                 values["precipitation"], name=name)
        if stage == "biomes":
            return biome_frame(world_dir, values["biome_id"], values["land"],
                               rivers=values.get("rivers"), lakes=values.get("lakes"),
                               name=name)
        return map_frame(world_dir, values["file"])

    def emit(stage: str, **values: Any) -> None:
        frame = FRAMES.get(stage)
        if frame is None:
            return
        try:
            path = draw(stage, values)
            if not path:
                return
        except Exception:
            # Including MemoryError: a machine too tight to draw a thumbnail
            # still has a world to finish.
            return
        try:
            if not fields:
                pass
            elif stage == "relief":
                written[stage] = relief_field(
                    world_dir, values["grid"], values["elevation"])
            elif (stage == "biomes" and values.get("grid") is not None
                  and values.get("temperature") is not None):
                written[stage] = biome_field(
                    world_dir, values["grid"], values["biome_id"],
                    values["temperature"], values["precipitation"])
        except Exception:
            # The picture still goes out; the stage is simply not workable.
            pass
        try:
            callback({"stage": stage, "file": path,
                      "label": frame["label"], "note": frame["note"],
                      "provisional": True,
                      "index": order.index(stage) + 1, "count": len(order),
                      "field": written.get(stage), "fields": dict(written)})
        except Exception:
            return

    return emit
