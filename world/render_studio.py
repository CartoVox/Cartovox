"""Render Studio: large, layered output from a world that is not any larger.

The distinction this module exists to keep
------------------------------------------

**Render resolution is not simulation resolution.** A 16K sheet of a 1440-cell
world is a 16K *drawing* of 26.6 km cells. The pixels are real pixels and the
coastline genuinely gains sub-cell shape — because land is `elevation > 0` and
the elevation between cell centres is a field the simulation solved, not a
guess — but nothing below one cell was ever computed.

Every product this module writes therefore carries the two numbers side by
side, in the manifest, in the PNG metadata and in the sentence the UI shows
before the render starts. An 8K export that is presented as 8K knowledge is a
lie told in a very large font, and it is the specific failure U1 and U4 already
corrected in the zoom and upscale paths.

What follows from that
----------------------

* **Continuous fields are resampled smoothly; categorical fields are not.**
  Elevation, drainage and canopy are interpolated. Biome, realm and bedrock are
  nearest-neighbour, because a value halfway between taiga (9) and cold steppe
  (10) is not a classification the simulation ever produced. This is the Part 2b
  rule, applied to an arbitrary render window rather than an integer multiple.
* **Decorative detail is labelled decorative.** The optional sub-cell texture is
  deterministic — one seeded noise field for the whole world, sampled per tile —
  so tiles agree along their edges and two runs agree with each other. It is
  reported by wavelength in kilometres, with the word "invented".
* **Tiles are windows on one continuous resampling, not separate renders.** A
  tile's source box is computed from its pixel range, so adjacent tiles sample
  the same function and the join is exact.

The bundle
----------

A folder of transparent PNG layers in a documented compositing order, a world
file per layer so GIS reads them georeferenced, and a manifest. That is what
Krita, Photoshop, Affinity and QGIS all accept without a proprietary writer.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import tempfile
import xml.etree.ElementTree as ET
from collections import OrderedDict
from collections.abc import Mapping
from types import SimpleNamespace
from typing import (Any, Callable, Dict, Iterable, Iterator, List, Optional,
                    Sequence, Tuple)

import numpy as np
from . import planet_palette
from PIL import Image, ImageDraw

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_bbox as fallback_text_bbox

from .paths import data_root
from .sea_basins import land_heights, land_signed_elevation
from .settlement_site import site_cell
from . import cartography, map_illustration, map_objects, map_scene, map_lettering, map_lighting
from . import map_furniture, map_painting, map_print_looks, map_reference, oblique, paper_texture, scene_height
from .windows_safe import replace_file


# ---------------------------------------------------------------------------
# Sizes
# ---------------------------------------------------------------------------

#: Named render widths. Height is always half the width: the sheets are
#: equirectangular, and a plate carrée that is not 2:1 is a stretched planet.
RESOLUTIONS: Tuple[Dict[str, Any], ...] = (
    {"id": "1k", "width": 1024, "label": "1K preview"},
    {"id": "2k", "width": 2048, "label": "2K"},
    {"id": "4k", "width": 4096, "label": "4K"},
    {"id": "8k", "width": 8192, "label": "8K"},
    {"id": "16k", "width": 16384, "label": "16K"},
    # Paper sizes: the sheet's width across the paper's long side at 300
    # dots an inch, which is the resolution sheet.pdf is laid out at, so the
    # print PDF of an A3 sheet comes out exactly A3 wide.
    {"id": "a4", "width": 3508, "label": "A4 print, 300 dpi", "print": True},
    {"id": "letter", "width": 3300, "label": "US Letter print, 300 dpi", "print": True},
    {"id": "a3", "width": 4960, "label": "A3 print, 300 dpi", "print": True},
    {"id": "tabloid", "width": 5100, "label": "Tabloid print, 300 dpi", "print": True},
    {"id": "a2", "width": 7016, "label": "A2 print, 300 dpi", "print": True},
)

RESOLUTION_IDS = tuple(entry["id"] for entry in RESOLUTIONS)

#: Above this, a single-image layer stops being something most editors will
#: open comfortably: 16384x8192 RGBA is 512 MB in memory before any editor
#: adds its own copy. Larger sheets are written as tiles only.
SINGLE_IMAGE_MAX_WIDTH = 8192

#: Tile edge in pixels. 2048 keeps one tile under 17 MB of float working set
#: per channel and matches what most texture pipelines expect.
TILE_SIZE = 2048

#: Advance when preview pixels change without a different plan or world.
PREVIEW_DRAW_VERSION = 2

#: Keep the small edit preview on its original sea rendering path.
OCEAN_DETAIL_MIN_WIDTH = 2048


def resolution_width(resolution: Any) -> int:
    """Accept either a named resolution or a raw pixel width."""
    for entry in RESOLUTIONS:
        if entry["id"] == resolution:
            return int(entry["width"])
    try:
        width = int(resolution)
    except (TypeError, ValueError):
        raise ValueError(f"unknown render resolution: {resolution!r}") from None
    if width < 256 or width > 32768:
        raise ValueError("render width must be between 256 and 32768 pixels")
    # Even widths only: an odd width cannot be exactly 2:1.
    return width - (width % 2)


# ---------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------

#: Compositing order is bottom-first, exactly as written here. An editor that
#: imports the bundle in this order and leaves every layer at Normal blending
#: reproduces the flattened sheet.
LAYERS: Tuple[Dict[str, Any], ...] = (
    {"id": "ocean", "label": "Ocean", "kind": "fill",
     "note": "Bathymetric tint. Opaque; the only layer that is."},
    {"id": "land", "label": "Land", "kind": "fill",
     "note": "Hypsometric tint, transparent over water."},
    {"id": "biomes", "label": "Biomes", "kind": "fill",
     "note": "Categorical land cover, transparent over water. "
             "Nearest-neighbour: a class index is never interpolated."},
    {"id": "paint", "label": "Painted land cover", "kind": "fill",
     "note": "Watercolour land cover from saved biomes, elevation, canopy and sea ice, "
             "with wet banks, a luminous shoreline, cracked ice, dune ripples, grass streaks, "
             "reef shallows and ash. Decoration; the grain is paint, not terrain."},
    {"id": "realms", "label": "Realm colors", "kind": "fill",
     "note": "Stable colors for saved realm IDs; unclaimed land remains transparent."},
    {"id": "relief", "label": "Relief shading", "kind": "shade",
     "blend": "multiply",
     "note": "Grey hillshade with alpha. Multiply it over the fills."},
    {"id": "lakes", "label": "Lakes and salt pans", "kind": "fill",
     "note": "Inland water, transparent elsewhere."},
    {"id": "rivers", "label": "Rivers", "kind": "ink",
     "note": "Traced from the saved hydrology graph, width by stream order."},
    {"id": "contours", "label": "Elevation contours", "kind": "ink",
     "note": "Measured land-elevation isolines at the chosen interval in metres."},
    {"id": "coastline", "label": "Coastline", "kind": "ink",
     "note": "The drawn coast, half way between land and sea cells, with a hand-drawn edge finer than a cell; never past a cell's centre."},
    {"id": "mountains", "label": "Mountains, hills and volcanoes", "kind": "symbol",
     "note": "Hand-drawn mountain, hill and volcano glyphs placed by saved relief and volcanic ground, "
             "with snow caps above each biome's snowline. Artwork; the terrain underneath is unchanged."},
    {"id": "forests", "label": "Forests", "kind": "symbol",
     "note": "Conifer, broadleaf and tropical tree stamps placed by saved canopy density and biome, "
             "with dead trees on ash, blight and the treeline and reed tufts in wetlands."},
    {"id": "clouds", "label": "Mountain mist", "kind": "shade",
     "note": "Soft mist gathered over the highest saved ground."},
    {"id": "borders", "label": "Realm borders", "kind": "ink",
     "note": "Contours between realm territories."},
    {"id": "divisions", "label": "Authored regions and divisions", "kind": "ink",
     "note": "Saved described-region outlines and province or deeper political division boundaries."},
    {"id": "roads", "label": "Roads", "kind": "ink",
     "note": "Saved roads and author-drawn roads; no invented connections."},
    {"id": "sea_lanes", "label": "Sea lanes", "kind": "ink",
     "note": "Saved sea routes from the world's feature catalogue."},
    {"id": "landmarks", "label": "Landmark symbols", "kind": "symbol",
     "note": "Saved wonders, mountain passes and author story pins."},
    {"id": "graticule", "label": "Graticule", "kind": "ink",
     "note": "Parallels and meridians."},
    {"id": "labels", "label": "Labels", "kind": "ink",
     "note": "Place names from the world's own registry."},
    {"id": "settlements", "label": "Settlement symbols", "kind": "symbol",
     "note": "Squares for hearths and circles for towns at their saved positions."},
    {"id": "border", "label": "Neatline and border", "kind": "furniture",
     "note": "A ruled, graduated, rope, Greek key or ornamented frame with a paper margin."},
    {"id": "scale_bar", "label": "Scale bar", "kind": "furniture",
     "note": "A distance reference using this world's radius, true at the sheet's centre latitude."},
    {"id": "compass", "label": "Compass rose", "kind": "furniture",
     "note": "North-up compass rose in a choice of designs."},
    {"id": "inset", "label": "Inset locator map", "kind": "furniture",
     "note": "A small globe or world map with this sheet's ground outlined."},
    {"id": "legend", "label": "Legend", "kind": "furniture",
     "note": "A key built from the layers this sheet shows."},
    {"id": "cartouche", "label": "Cartouche", "kind": "furniture",
     "note": "A framed title block with title, subtitle, author and date."},
    {"id": "captions", "label": "Titles and captions", "kind": "ink",
     "note": "Positioned text saved with this composition recipe."},
    {"id": "scene", "label": "Scene paper", "kind": "fill",
     "note": "Flat scene background; author scale, not world geography."},
    {"id": "objects", "label": "Stamps and shapes", "kind": "ink",
     "note": "Author-placed artwork and drawings; not terrain or settlement data."},
    {"id": "scene_relief", "label": "Height and shadow", "kind": "shade",
     "blend": "multiply",
     "note": "Cast shadow and sky openness over the heights the author gave "
             "each shape, from one sun. Heights are authored, not simulated, "
             "and are drawn at life size. Multiply it over the scene."},
    {"id": "lighting", "label": "Lighting and atmosphere", "kind": "shade",
     "note": "Author-placed darkness and light sources in sheet space; not simulated illumination."},
    {"id": "scene_grid", "label": "Encounter grid", "kind": "ink",
     "note": "Square or hex encounter grid and author scale, independently ordered above floors or artwork."},
    {"id": "paper", "label": "Paper texture", "kind": "shade",
     "blend": "multiply",
     "note": "Parchment, paper grain, grunge or linen drawn from noise in sheet space. "
             "Decoration; nothing in it is read from the world. Multiply it over the sheet."},
    {"id": "vignette", "label": "Vignette", "kind": "shade",
     "note": "Soft darkening at the sheet edge."},
)

LAYER_IDS = tuple(entry["id"] for entry in LAYERS)

#: What an author scene is allowed to be made of. Everything else needs saved
#: geography underneath it.
LOCAL_SCENE_LAYERS = frozenset(
    {"scene", "scene_grid", "objects", "scene_relief", "lighting", "captions", "paper",
     # Map furniture a flat scene can carry: its scale bar reads the scene's
     # own grid, its border counts cells instead of degrees.
     "compass", "scale_bar", "cartouche", "border"})

#: Layers whose colour a texture may replace.
TEXTURE_SLOTS = ("land", "ocean", "biomes")


# ---------------------------------------------------------------------------
# Bases
# ---------------------------------------------------------------------------

#: A base decides what the fill layers *mean*, not merely their palette. The
#: monochrome and coastline bases are the two artists ask for by name: one to
#: paint over, one to trace.
BASES: Tuple[Dict[str, Any], ...] = (
    {"id": "full", "label": "Full colour",
     "layers": ("ocean", "land", "relief", "lakes", "rivers", "coastline"),
     "note": "Hypsometric land over bathymetric sea, shaded."},
    {"id": "mono", "label": "High-contrast monochrome",
     "layers": ("ocean", "land", "coastline"),
     "note": "Land solid, sea solid, no shading. For tracing, masking and "
             "print separations."},
    {"id": "coastline", "label": "Coastline only",
     "layers": ("coastline",),
     "note": "A transparent sheet carrying the shoreline and nothing else."},
)

BASE_IDS = tuple(entry["id"] for entry in BASES)

MONO_LAND = (255, 255, 255)
MONO_SEA = (0, 0, 0)
INK = (14, 16, 20)


# ---------------------------------------------------------------------------
# Textures
# ---------------------------------------------------------------------------

TEXTURES_DIRNAME = "textures"

#: Textures are pictures, but a path from a browser is still a path. Only a
#: bare filename inside `<data root>/textures/` is accepted, so no request can
#: name a file elsewhere on the machine — the same discipline the extension
#: loader applies to code, for the same reason.
TEXTURE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")


def textures_root(root: Optional[str] = None) -> str:
    return os.path.join(str(root or data_root()), TEXTURES_DIRNAME)


def list_textures(root: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every usable texture in the library, or an empty list if there is none."""
    directory = textures_root(root)
    found: List[Dict[str, Any]] = []
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return found
    for name in names:
        if not name.lower().endswith(TEXTURE_SUFFIXES):
            continue
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        entry: Dict[str, Any] = {"name": name}
        try:
            with Image.open(path) as image:
                entry["width"], entry["height"] = image.size
        except Exception:
            continue
        found.append(entry)
    return found


def resolve_texture(name: str, root: Optional[str] = None) -> str:
    """Return the path of a named texture, refusing anything that is not one."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("texture name is required")
    cleaned = name.strip()
    if os.path.basename(cleaned) != cleaned or cleaned in {".", ".."}:
        raise ValueError("a texture is named by filename, not by path")
    if not cleaned.lower().endswith(TEXTURE_SUFFIXES):
        raise ValueError(f"unsupported texture format: {cleaned}")
    directory = textures_root(root)
    path = os.path.join(directory, cleaned)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"no texture named {cleaned}")
    # Belt and braces: a symlink inside the library must not escape it.
    if os.path.commonpath([os.path.realpath(directory),
                           os.path.realpath(path)]) != os.path.realpath(directory):
        raise ValueError("texture resolved outside the texture library")
    return path


def _load_texture(path: str) -> np.ndarray:
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.float32)


def _tile_texture(texture: np.ndarray, origin: Tuple[int, int],
                  size: Tuple[int, int], scale: float) -> np.ndarray:
    """Sample a repeating texture in absolute output-pixel space.

    Indexing by absolute pixel means two adjacent tiles continue the same
    pattern rather than each restarting it, which is the whole reason tiles are
    allowed to be rendered independently.
    """
    height, width = texture.shape[:2]
    scale = max(float(scale), 0.05)
    x0, y0 = origin
    columns = (((np.arange(size[0]) + x0) / scale).astype(np.int64)) % width
    rows = (((np.arange(size[1]) + y0) / scale).astype(np.int64)) % height
    return texture[np.ix_(rows, columns)]


# ---------------------------------------------------------------------------
# Resampling
# ---------------------------------------------------------------------------

def sample_continuous(field: np.ndarray, box: Sequence[float],
                      size: Tuple[int, int]) -> np.ndarray:
    """Bicubic resample of `box` (in cell units) onto a `size` pixel window.

    Longitude wraps, latitude replicates its edge rows. The padding is sized
    from the resampling ratio so a downsampled preview cannot reach past it and
    pick up the seam.
    """
    source = np.asarray(field, dtype=np.float32)
    height, width = source.shape
    x0, y0, x1, y1 = (float(v) for v in box)
    ratio = max((x1 - x0) / max(size[0], 1), (y1 - y0) / max(size[1], 1), 1.0)
    # A tile is sampled with a halo, so the box can reach outside the field.
    # The padding has to cover that overhang as well as the kernel's reach,
    # or PIL clamps the box and the halo silently repeats the edge column.
    overhang = max(0.0, -x0, x1 - width, -y0, y1 - height)
    pad = max(3, int(math.ceil(ratio * 3)), int(math.ceil(overhang)) + 2)
    pad = min(pad, width, height)

    padded = np.concatenate([source[:, -pad:], source, source[:, :pad]], axis=1)
    padded = np.concatenate(
        [padded[:1].repeat(pad, axis=0), padded, padded[-1:].repeat(pad, axis=0)],
        axis=0)
    image = Image.fromarray(padded, mode="F")
    grown = image.resize((int(size[0]), int(size[1])), Image.Resampling.BICUBIC,
                         box=(x0 + pad, y0 + pad, x1 + pad, y1 + pad))
    return np.asarray(grown, dtype=np.float64)


def sample_categorical(field: np.ndarray, box: Sequence[float],
                       size: Tuple[int, int]) -> np.ndarray:
    """Nearest-neighbour resample, in the field's own dtype.

    Deliberately not PIL: this must work for int16 and int32 class maps, and it
    must be exact. Every output value is a value that was in the input.
    """
    source = np.asarray(field)
    height, width = source.shape
    x0, y0, x1, y1 = (float(v) for v in box)
    columns = np.floor(
        x0 + (np.arange(int(size[0])) + 0.5) * (x1 - x0) / max(size[0], 1)
    ).astype(np.int64) % width
    rows = np.clip(np.floor(
        y0 + (np.arange(int(size[1])) + 0.5) * (y1 - y0) / max(size[1], 1)
    ).astype(np.int64), 0, height - 1)
    return source[np.ix_(rows, columns)]


def sample_mask(field: np.ndarray, box: Sequence[float],
                size: Tuple[int, int], threshold: float = 0.5) -> np.ndarray:
    """Interpolate a two-class mask, then threshold it.

    Allowed where `sample_categorical` is not, and the difference is the number
    of classes: interpolating a many-class index invents classes, interpolating
    a two-class mask cannot. All that moves is where the boundary between two
    adjacent cells is drawn.
    """
    smooth = sample_continuous(np.asarray(field, dtype=bool).astype(np.float32),
                               box, size)
    return smooth >= threshold


#: What each field is allowed to do, stated once so the manifest and the code
#: cannot drift apart.
RESAMPLING_RULES: Dict[str, str] = {
    "elevation": "bicubic — continuous field, smooth between cell centres",
    "drainage_km2": "bicubic — continuous field",
    "canopy": "bicubic — continuous field",
    "biome_id": "nearest — categorical, an index must not be interpolated",
    "realm": "nearest — categorical",
    "lake": "interpolated then thresholded — two classes, so no class is invented",
    "salt_pan": "interpolated then thresholded — two classes",
    "land": "recomputed as elevation > 0, signed by the saved land mask so a "
            "lake's hollow below the datum stays land",
}


# ---------------------------------------------------------------------------
# Decorative detail
# ---------------------------------------------------------------------------

#: The decorative field is built once at this multiple of the simulation grid
#: and then sampled per tile. Building it once is what makes the tiles agree;
#: building it small is what keeps a 16K render from paying for a 16K noise
#: array it would only blur back down.
DETAIL_BASE_SCALE = 4

#: Coarsest octave of the decorative noise, in pixels of that array. Three
#: pixels is the practical floor for value noise; below it the field is
#: aliasing rather than texture.
DETAIL_COARSEST_PIXELS = 3.0

#: Octaves, each half the wavelength of the last.
DETAIL_OCTAVES = 2

#: Wavelength of the decorative noise's strongest component, in simulation
#: cells. **This must stay below one.** The grain exists to decorate what the
#: simulation could not resolve; put its dominant energy above a cell and it
#: is no longer decoration but a second, invented terrain arguing with the
#: real one at a scale where the model has something to say. The first version
#: of this had it at 1.6 cells — 43 km on a 26.6 km grid — while the manifest
#: described it as sub-cell.
DETAIL_WAVELENGTH_CELLS = DETAIL_COARSEST_PIXELS / DETAIL_BASE_SCALE


def detail_field(seed: int, shape: Tuple[int, int], stream: int = 0) -> np.ndarray:
    """A deterministic, seam-safe noise field in [-1, 1]."""
    from .subcell import detail_rng, value_noise

    rng = detail_rng(int(seed), int(stream))
    noise = value_noise(rng, shape, DETAIL_COARSEST_PIXELS, DETAIL_OCTAVES)
    return np.asarray(noise, dtype=np.float32)


# ---------------------------------------------------------------------------
# Honesty
# ---------------------------------------------------------------------------

def honesty(columns: int, rows: int, radius_km: float, width: int,
            *, detail: float = 0.0, sheet=None) -> Dict[str, Any]:
    """The two resolutions, side by side, with the sentence that says so.

    ``sheet`` (world/planar_grid.py ``Sheet``) is a flat world's: its km
    across stand in for the circumference, and its shape for the 2:1."""
    columns = max(int(columns), 1)
    rows = max(int(rows), 1)
    width = max(int(width), 1)
    height = width // 2
    circumference_km = 2.0 * math.pi * float(radius_km)
    if sheet is not None:
        circumference_km = sheet.width_km
        height = max(1, int(round(width * sheet.height_km / sheet.width_km)))
    km_per_cell = circumference_km / columns
    km_per_pixel = circumference_km / width
    pixels_per_cell = width / columns

    if pixels_per_cell >= 1.0:
        shape = (f"Each simulation cell covers about "
                 f"{pixels_per_cell:.1f} x {pixels_per_cell:.1f} pixels.")
    else:
        shape = (f"Each pixel averages about {1.0 / pixels_per_cell:.1f} "
                 f"simulation cells; this render is smaller than the model.")

    sentence = (
        f"Rendered at {width} x {height} pixels from a "
        f"{columns} x {rows} cell simulation. "
        f"One pixel is {km_per_pixel:.1f} km; one simulated cell is "
        f"{km_per_cell:.1f} km. {shape} "
        "Nothing below one cell was simulated.")

    invented = None
    if detail > 0.0:
        coarsest_km = DETAIL_WAVELENGTH_CELLS * km_per_cell
        finest_km = coarsest_km * (0.5 ** (DETAIL_OCTAVES - 1))
        invented = {
            "kind": "decorative sub-cell texture",
            "amount": round(float(detail), 3),
            "wavelength_km": round(coarsest_km, 1),
            "finest_wavelength_km": round(finest_km, 1),
            "note": (
                f"Deterministic noise between {finest_km:.0f} and "
                f"{coarsest_km:.0f} km — entirely below the "
                f"{km_per_cell:.0f} km cell — seeded from the world's own "
                "seed. It is invented, it carries no information about the "
                "planet, and it is reproducible."),
        }
        sentence += (
            f" Decorative detail is switched on at {detail:.2f}: the grain "
            "below one cell is invented, not measured.")

    return {
        "simulation": {
            "columns": columns, "rows": rows,
            "km_per_cell": round(km_per_cell, 2),
            "radius_km": round(float(radius_km), 1),
        },
        "render": {
            "width": width, "height": height,
            "km_per_pixel": round(km_per_pixel, 3),
            "pixels_per_cell": round(pixels_per_cell, 3),
        },
        "invented_detail": invented,
        "statement": sentence,
    }


# ---------------------------------------------------------------------------
# The world, loaded once
# ---------------------------------------------------------------------------

def _authored_platforms(world_dir: str, shape) -> Optional[np.ndarray]:
    """The cells of a saved world's grid its author's built islands cover,
    from its edit list (world/built_islands.py ``built_mask``)."""
    from types import SimpleNamespace
    from .built_islands import built_mask
    from .edit_schema import enabled_operations
    from .override import get_world_overrides
    try:
        operations = enabled_operations(get_world_overrides(world_dir).get("elevation_nudges") or [])
    except (OSError, ValueError):
        return None
    rows, columns = shape
    grid = SimpleNamespace(h=rows, w=columns,
                           lat_deg=90.0 - (np.arange(rows) + 0.5) * 180.0 / rows,
                           lon_deg=-180.0 + (np.arange(columns) + 0.5) * 360.0 / columns)
    return built_mask(grid, operations)


class Source:
    """The saved fields a render reads, loaded once and sampled per tile."""

    def __init__(self, world_dir: str):
        from .manifest import read_json, read_shared_json

        self.world_dir = str(world_dir)
        data_path = os.path.join(self.world_dir, "world_data.npz")
        if not os.path.isfile(data_path):
            raise FileNotFoundError(
                "world_data.npz is required to render this world")

        with np.load(data_path, allow_pickle=False) as data:
            def field(name, default=None):
                return np.asarray(data[name]) if name in data.files else default

            self.elevation = np.asarray(data["elevation"], dtype=np.float32)
            shape = self.elevation.shape
            # What a coast is drawn from: the heights, signed by the saved
            # land, so a lake's hollow below the datum is not drawn as sea.
            saved_land = field("land")
            self.land_elevation = land_signed_elevation(self.elevation, saved_land)
            fate_land = saved_land
            # The ground as it is seen: the ice sheets' surface over the bed
            # (world/ice_sheets). Tints, shading, contours and the tilted
            # camera read it; coasts and water read the bed. The same array
            # as `elevation` in a world without an ice sheet.
            from .ice_sheets import ice_surface
            self.ice_thickness = field("ice_thickness_m")
            self.surface = ice_surface(
                self.elevation,
                self.land_elevation > 0.0 if saved_land is None else saved_land,
                self.ice_thickness)
            if self.surface is not self.elevation:
                self.surface = self.surface.astype(np.float32)
            self.drainage = field("drainage_km2")
            self.is_river = field("is_river")
            self.flow_receiver = field("channel_receiver")
            self.channel_morphology = field("channel_morphology_id")
            self.canopy = field("canopy")
            self.biome_id = field("biome_id")
            self.realm = field("realm")
            self.lake = field("lake")
            self.salt_pan = field("salt_pan")
            self.ice = field("ice_fraction")
            self.boundary_type = field("boundary_type")
            self.igneous = field("igneous_province_intensity")
            self.fantasy_id = field("fantasy_id")
            # What a described region's ground is made of; None when no
            # region names one (see world.desert_ground).
            self.ground_surface = field("ground_surface")
            # The dune fields and their drift (world/dune_fields), which the
            # painted sheet's dunes follow; None in a world saved without.
            self.dune_type = field("dune_type_id")
            self.dune_drift = field("dune_drift_deg")

        self.rows, self.columns = shape
        if self.canopy is None:
            self.canopy = np.zeros(shape, dtype=np.float32)
        if self.drainage is None:
            self.drainage = np.zeros(shape, dtype=np.float32)
        if self.is_river is None:
            self.is_river = np.zeros(shape, dtype=bool)
        if self.channel_morphology is None:
            self.channel_morphology = np.zeros(shape, dtype=np.int8)
        if self.biome_id is None:
            self.biome_id = np.zeros(shape, dtype=np.int16)
        if self.realm is None:
            self.realm = np.full(shape, -1, dtype=np.int16)
        if self.lake is None:
            self.lake = np.zeros(shape, dtype=bool)
        if self.salt_pan is None:
            self.salt_pan = np.zeros(shape, dtype=bool)
        if self.ice is None:
            self.ice = np.zeros(shape, dtype=np.float32)
        if self.boundary_type is None:
            self.boundary_type = np.zeros(shape, dtype=np.int8)
        if self.igneous is None:
            self.igneous = np.zeros(shape, dtype=np.float32)
        if self.fantasy_id is None:
            self.fantasy_id = np.zeros(shape, dtype=np.int16)

        # Built islands (world/built_islands.py): a wall along their cells'
        # edges for the coast and its ink, the sea floor beside them for the
        # drawn sea, their own height for every drawn pixel of the paving.
        # None, and the same arrays, in a world without one.
        from .upsample import load_saved_config
        self.cfg, self.saved_config = load_saved_config(self.world_dir)
        from .built_islands import unpaved_cover, walled_coast, walls
        if getattr(self.cfg, "real_earth", "") == "observed":
            # Measured cities are not built islands (ZM1b).
            self.biome_id = unpaved_cover(self.biome_id, self.land_elevation > 0.0,
                                          _authored_platforms(self.world_dir, self.biome_id.shape))
        self.walls = walls(self.elevation, self.land_elevation > 0.0, self.biome_id)
        #: What the coast's ink is traced from at the grid's own cells.
        self.coast_ink = self.elevation
        if self.walls is not None:
            self.land_elevation = walled_coast(self.land_elevation, self.walls.built)
            self.coast_ink = walled_coast(self.elevation, self.walls.built)
        # A crisp island's edge, traced and filled as the author drew it
        # (world/crisp_coasts.py); the same arrays without one.
        from .crisp_coasts import world_coast_heights
        saved_land = self.land_elevation > 0.0
        self.land_elevation = world_coast_heights(self.world_dir, self.land_elevation, saved_land)
        self.coast_ink = world_coast_heights(self.world_dir, self.coast_ink, saved_land)
        # Coasts and walls already read the saved biomes. A ruined or
        # recovering home changes only the picture drawn after that.
        if fate_land is not None:
            from .home_fate import shown
            self.biome_id, self.canopy, _stage, _dead = shown(
                self.world_dir, self.biome_id, self.canopy, fate_land, self.elevation)

        self.radius_km = float(self.saved_config.get(
            "radius_km", getattr(self.cfg, "radius_km", 6100.0)))
        # A flat world's sheet (world/planar_grid.py): its frame degrees are
        # km on the sheet, and its radius the one whose pi * r / h is a cell.
        from .planar_grid import sheet_of
        self.sheet = sheet_of(self.saved_config)
        if self.sheet is not None:
            self.radius_km = self.sheet.radius_km
        self.seed = int(self.saved_config.get(
            "seed", getattr(self.cfg, "seed", 0)) or 0)
        self.summary = read_shared_json(
            os.path.join(self.world_dir, "world_summary.json"), {}) or {}

    # -- geometry ---------------------------------------------------------

    def latitudes(self, y0: float, y1: float, count: int) -> np.ndarray:
        """Latitudes, in degrees, of `count` pixel-centre rows spanning a box."""
        rows = y0 + (np.arange(int(count)) + 0.5) * (y1 - y0) / max(count, 1)
        return 90.0 - (rows + 0.5) * 180.0 / self.rows


# ---------------------------------------------------------------------------
# Tiles
# ---------------------------------------------------------------------------

def tile_grid(width: int, tile: int = TILE_SIZE, *, height: Optional[int] = None,
              geographic: bool = True) -> List[Dict[str, Any]]:
    """Sheet tiles with pixel bounds, plus degree bounds for geographic maps."""
    width = int(width)
    height = width // 2 if height is None else int(height)
    tile = max(int(tile), 64)
    tiles: List[Dict[str, Any]] = []
    for row, y0 in enumerate(range(0, height, tile)):
        for column, x0 in enumerate(range(0, width, tile)):
            x1, y1 = min(x0 + tile, width), min(y0 + tile, height)
            tiles.append({
                "row": row, "column": column,
                "x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0,
                "west_deg": round(x0 / width * 360.0 - 180.0, 6),
                "east_deg": round(x1 / width * 360.0 - 180.0, 6),
                "north_deg": round(90.0 - y0 / height * 180.0, 6),
                "south_deg": round(90.0 - y1 / height * 180.0, 6),
            })
            if not geographic:
                for key in ('west_deg', 'east_deg', 'north_deg', 'south_deg'):
                    tiles[-1].pop(key)
    return tiles


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------

def _clean_layers(requested: Optional[Iterable[str]], base_id: str) -> List[str]:
    base = next(entry for entry in BASES if entry["id"] == base_id)
    if requested is None:
        chosen = list(base["layers"])
    else:
        wanted = {str(item) for item in requested}
        unknown = wanted - set(LAYER_IDS)
        if unknown:
            raise ValueError(f"unknown layers: {', '.join(sorted(unknown))}")
        chosen = [layer for layer in LAYER_IDS if layer in wanted]
    if base_id == "coastline":
        # The point of a coastline base is that nothing else is on the sheet.
        # Silently rendering a hypsometric fill under it would make the option
        # a lie, so the fills are refused rather than quietly dropped.
        forbidden = [layer for layer in chosen
                     if layer in {"ocean", "land", "biomes", "realms", "relief", "lakes"}]
        if forbidden:
            raise ValueError(
                "the coastline base carries no fills; remove "
                + ", ".join(forbidden))
    if base_id == "mono" and "relief" in chosen:
        raise ValueError(
            "the monochrome base has no shading to draw; remove relief")
    if not chosen:
        raise ValueError("a render needs at least one layer")
    return chosen


def _clean_textures(textures: Optional[Dict[str, Any]],
                    root: Optional[str] = None, *,
                    world_dir: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    cleaned: Dict[str, Dict[str, Any]] = {}
    for slot, value in (textures or {}).items():
        slot = str(slot)
        stem = slot.split(":", 1)[0]
        if stem not in TEXTURE_SLOTS:
            raise ValueError(f"no texture slot named {slot}")
        if isinstance(value, dict):
            name = value.get("name")
            scale = float(value.get("scale", 1.0))
            strength = float(value.get("strength", 1.0))
        else:
            name, scale, strength = value, 1.0, 1.0
        if not name:
            continue
        if world_dir and str(name).startswith("document-"):
            from .map_documents import resolve_texture as document_texture
            path = document_texture(world_dir, str(name))
        else:
            path = resolve_texture(str(name), root)
        cleaned[slot] = {
            "name": str(name), "path": path,
            "scale": max(min(scale, 64.0), 0.05),
            "strength": max(min(strength, 1.0), 0.0),
        }
    return cleaned


def availability(source: Source, width: int = 4096, label_scale: float = 1, font_face: str = "serif",
                 lay_out_labels: bool = True) -> Dict[str, Dict[str, Any]]:
    """What each layer will actually find in this world.

    A bundle that promises a Rivers layer and delivers a blank transparent
    sheet has told the author nothing went wrong. This is checked before the
    render, not discovered after it.

    ``plan`` lays the labels out itself, with the composition's edits, and
    passes ``lay_out_labels=False`` so the sheet is not lettered twice.
    """
    from .manifest import read_json

    report: Dict[str, Dict[str, Any]] = {}
    for layer in LAYER_IDS:
        report[layer] = {"available": True, "reason": "", "source": ""}

    chains = trace_channels(source)
    if chains:
        kept, dropped = visible_channels(chains, int(width) / float(source.columns))
        # Said for a map-maker: rivers and streams, not channels and cells.
        report["rivers"]["source"] = (
            f"{len(kept):,} rivers drawn along their saved courses")
        if dropped:
            report["rivers"]["source"] += (
                f"; {dropped:,} small streams left off, as at this size they "
                "would be wider than the land between them")
    elif bool(np.any(source.is_river)) or float(np.max(source.drainage)) > 0.0:
        report["rivers"]["source"] = (
            "drawn from where the water gathers, as this world was made before "
            "river courses were saved, so they are not drawn one by one")
    else:
        report["rivers"].update(
            available=False, reason="this world has no saved hydrology")

    realms = np.unique(np.asarray(source.realm)[land_heights(source) > 0.0])
    realm_count = int((realms >= 0).sum())
    report["realms"].update(available=realm_count > 0,
        reason="" if realm_count else "no realm territories were saved",
        source=f"{realm_count} saved realms" if realm_count else "")
    if realm_count >= 2:
        report["borders"]["source"] = f"{realm_count} realms"
    else:
        report["borders"].update(
            available=False,
            reason=("this world has no realm territories to divide"
                    if realm_count == 0 else
                    "one realm covers all settled land, so there is no border"))

    labels, dropped = _label_records(source, label_town_limit(width))
    if labels and not lay_out_labels:
        report["labels"]["source"] = f"{len(labels)} named places"
    elif labels:
        placed, collided = place_labels(
            labels, {}, columns=source.columns, rows=source.rows,
            sheet_width=int(width), sheet_height=int(width) // 2, label_scale=label_scale, font_face=font_face)
        report["labels"]["source"] = f"{len(placed)} named places"
        left_off = dropped + collided
        if left_off:
            report["labels"]["source"] += (
                f"; {left_off} left off — {collided} could not be lettered "
                f"without overlapping a more important name"
                + (f" and {dropped} minor towns exceed what a sheet this size "
                   "can carry" if dropped else ""))
    else:
        report["labels"].update(
            available=False,
            reason="this world's summary records no named place with a position")

    if not bool(np.any(np.asarray(source.biome_id))):
        report["biomes"].update(
            available=False, reason="no biome classification was saved")
    if not bool(np.any(source.lake)) and not bool(np.any(source.salt_pan)):
        report["lakes"].update(
            available=False, reason="this world has no lakes or salt pans")
    settlements = [entry for entry in labels if not entry.get("water")]
    report["settlements"].update(available=bool(settlements),
        reason="" if settlements else "no named settlements with saved positions",
        source="saved settlement positions" if settlements else "")
    map_illustration.availability(source, report)
    return report


def plan(world_dir: str, *, resolution: Any = "4k", base: str = "full",
         layers: Optional[Iterable[str]] = None,
         textures: Optional[Dict[str, Any]] = None,
         detail: float = 0.0, tile: int = TILE_SIZE,
         texture_root: Optional[str] = None, appearance: Optional[dict] = None,
         layer_order: Optional[list] = None,
         window: Optional[Mapping[str, Any]] = None,
         language: Optional[str] = None) -> Dict[str, Any]:
    """Everything about a render except the pixels.

    Separated from `render` so the UI can show the honesty statement, the tile
    count and the size on disk *before* an author commits to a 16K sheet.
    """
    base = str(base)
    if base not in BASE_IDS:
        raise ValueError(f"unknown base: {base}")
    width = resolution_width(resolution)
    # A whole-world sheet is 2:1 because the world is. A window takes its own
    # shape, or a sixteen-degree square would be drawn as a letterbox.
    window_box = window_degrees(window)
    from .planar_grid import sheet_of
    sheet = sheet_of(world_dir) if world_dir else None
    if whole_world(window_box):
        height = width // 2
    else:
        span_x = window_box["east"] - window_box["west"]
        span_y = window_box["north"] - window_box["south"]
        height = max(1, int(round(width * span_y / max(span_x, 1e-9))))
    if sheet is not None:
        # A flat world's sheet has its own shape: a frame degree across is
        # its width over 360, a degree down its height over 180.
        span_x = (window_box["east"] - window_box["west"]) / 360.0 * sheet.width_km
        span_y = (window_box["north"] - window_box["south"]) / 180.0 * sheet.height_km
        height = max(1, int(round(width * span_y / max(span_x, 1e-9))))
    chosen = _clean_layers(layers, base)
    appearance = cartography.clean_appearance(appearance, LAYER_IDS)
    scene_canvas = appearance['scene']['space'] == 'local' or 'scene' in chosen or 'scene_grid' in chosen
    # Geographic layers use the catalog's conventional stack when the author
    # has not supplied one.  Local paper is opaque, so its natural stack must
    # keep captions above paper, artwork, atmosphere and the encounter grid.
    # Otherwise a valid new scene silently exports every caption underneath
    # the background.  An explicit authored order remains authoritative.
    default_order = (['scene', 'objects', 'scene_relief', 'lighting',
                      'scene_grid', 'captions']
                     if scene_canvas and layer_order is None else layer_order)
    chosen = cartography.ordered_layers(chosen, default_order, LAYER_IDS)
    if scene_canvas:
        width, height = map_scene.dimensions(appearance['scene'], width)
        if (appearance['scene']['space'] == 'local' or appearance['scene']['canvas'] != 'wide') and set(chosen) - LOCAL_SCENE_LAYERS:
            raise ValueError('Local scenes support scene paper, grid, objects, height shadows, lighting, captions, the compass, scale bar, cartouche and border. Remove geographic layers or apply a world-map recipe.')
    detail = max(min(float(detail or 0.0), 1.0), 0.0)
    resolved_textures = _clean_textures(textures, texture_root, world_dir=world_dir)

    local_only = scene_canvas and not set(chosen) - LOCAL_SCENE_LAYERS
    typography = None
    palette = planet_palette.EARTH
    tiles = tile_grid(width, tile, height=height, geographic=not scene_canvas)
    single = max(width, height) <= SINGLE_IMAGE_MAX_WIDTH
    if local_only:
        source = None
        map_style = appearance['map_style'] if appearance['map_style'] != 'world' else 'natural'
        have = {entry['id']: dict(available=entry['id'] in chosen, reason='', source='author scene') for entry in LAYERS}
        shown = [map_objects.effective(item, appearance) for item in appearance['objects']]
        have['objects']['available'] = any(item['visible'] for item in shown) or map_reference.exported(appearance) or map_painting.has_paint(appearance)
        have['objects']['reason'] = '' if have['objects']['available'] else 'no objects are shown on the sheet'
        standing = scene_height.raised(shown)
        sun = appearance['scene_sun']
        have['scene_relief']['available'] = bool(sun['enabled'] and standing)
        have['scene_relief']['reason'] = (
            '' if sun['enabled'] and standing else
            'turn on height and shadow' if standing else
            'give a shape a height first')
        have['scene_relief']['source'] = (
            f"{len(standing)} shapes with an authored height")
        have['lighting']['available'] = appearance['lighting']['enabled']
        have['lighting']['reason'] = '' if appearance['lighting']['enabled'] else 'lighting is off'
        have['lighting']['source'] = f"{len(appearance['lighting']['lights'])} authored light sources"
        have['captions']['available'] = bool(appearance['page_labels'])
        have['captions']['reason'] = '' if appearance['page_labels'] else 'no titles or captions are on the sheet yet'
        label_editor = dict(world='', places=[], placements=[], total=0, ignored=0, hidden=0, placed=0,
                            omitted_spacing=0, omitted_density=0, overlaps=0,
                            density='balanced', note='Local scenes have no geographic place labels.')
    else:
        source = Source(world_dir)
        from .presentation import load_presentation
        from .map_name_style import patch_label_style
        presentation = load_presentation(world_dir)
        map_style = presentation["map_style"]
        palette = presentation.get("planet_palette", planet_palette.EARTH)
        typography = presentation.get("map_names")
        label_style = dict(appearance["layer_styles"].get("labels", {}))
        if typography and "labels" in chosen:
            patch_label_style(label_style, typography)
        if appearance["map_style"] != "world":
            map_style = appearance["map_style"]
        have = availability(source, width, label_style.get("size", 1),
            label_style.get("font", "serif"), lay_out_labels=False)
        symbols, omitted = cartography.settlement_records(source, width,
            appearance["settlement_density"], appearance["layer_styles"].get("settlements", {}).get("size", 1),
            {"window": resolve_window(source, window_box), "resolution": {"width": width, "height": height}})
        if symbols:
            have["settlements"]["source"] = f"{len(symbols)} saved settlement positions; {omitted} omitted for spacing or density"
        have["contours"].update(
            available=float(np.max(source.surface)) >= appearance["contour_interval"],
            reason="no land reaches the selected contour interval",
            source=f"saved elevation, {appearance['contour_interval']:g} m interval")
        for layer in ("roads", "sea_lanes", "landmarks", "divisions"):
            if layer in chosen:
                records = cartography.lore_records(source, layer)
                have[layer].update(available=bool(records), reason="no matching saved features",
                                   source=f"{len(records)} saved features")
        have["captions"].update(available=bool(appearance["page_labels"]),
            reason="add a title or caption to this composition", source="composition recipe")
        if "legend" in chosen:
            keyed = map_furniture.legend_entries(
                {"layer_ids": chosen, "appearance": appearance, "map_style": map_style,
                 "base": base, "resolution": {"width": width, "height": height},
                 "window": resolve_window(source, window_box)}, source)
            have["legend"].update(available=bool(keyed),
                reason="show a layer the legend can explain, such as rivers, roads or biomes",
                source=f"{len(keyed)} rows from the layers shown")
        have["objects"].update(available=any(map_objects.effective(item, appearance)["visible"] for item in appearance["objects"]) or map_reference.exported(appearance) or map_painting.has_paint(appearance),
            reason="add a stamp or shape in the decoration editor", source="author composition artwork")
        have["lighting"].update(available=appearance["lighting"]["enabled"],
            reason="" if appearance["lighting"]["enabled"] else "lighting is off",
            source=f"{len(appearance['lighting']['lights'])} authored light sources")
        edited_records, label_dropped, label_editor = cartography.label_context(
            source, appearance, width, resolve_window(source, window_box)["cells"])
        placed, collisions = place_labels(edited_records, {}, columns=source.columns, rows=source.rows,
            window_cells=resolve_window(source, window_box)["cells"],
            sheet_width=width, sheet_height=height, label_scale=label_style.get("size", 1),
            font_face=label_style.get("font", "serif"),
            halo_width=label_style.get("halo_width", 1),
            density=appearance["label_layout"]["density"],
            marks=cartography.painted_label_marks(source, {
                "resolution": {"width": width, "height": height}, "appearance": appearance,
                "map_style": map_style, "layer_ids": chosen}, {}))
        placed_by_id = {record["id"]: record for record in placed}
        candidate_ids = {record["id"] for record in edited_records}
        placement_results = []
        for item in label_editor["places"]:
            result = placed_by_id.get(item["id"])
            if result:
                placement_results.append(dict(id=item["id"], status="placed", placement=result["placement"],
                    hierarchy=result["hierarchy"], final_x=round(result["text_x"] / width * 100, 3),
                    final_y=round(result["text_y"] / height * 100, 3), overlapping=bool(result["collision"])))
            elif item.get("hidden"):
                placement_results.append(dict(id=item["id"], status="hidden", placement="", overlapping=False))
            elif item["id"] in candidate_ids:
                placement_results.append(dict(id=item["id"], status="omitted", reason="spacing", placement="", overlapping=False))
            else:
                placement_results.append(dict(id=item["id"], status="omitted", reason="density", placement="", overlapping=False))
        label_editor["placements"] = placement_results
        label_editor.update(placed=len(placed), omitted_spacing=collisions, omitted_density=label_dropped,
                            overlaps=sum(bool(record["collision"]) for record in placed))
        have["labels"].update(available=bool(placed), reason="no visible place labels in this composition",
            source=(f"{len(placed)} names; {label_editor['hidden']} hidden; "
                    f"{collisions} omitted for spacing; {label_dropped} omitted by {appearance['label_layout']['density']} density"))
    empty = [entry["label"] for entry in LAYERS
             if entry["id"] in chosen and not have[entry["id"]]["available"]]

    # Uncompressed RGBA is the honest upper bound; PNG will beat it, often by
    # a great deal on the ink layers, and never by a predictable factor.
    layer_bytes = width * height * 4
    estimate = layer_bytes * len(chosen)
    report = (honesty(source.columns, source.rows, source.radius_km, width, detail=detail,
                      sheet=getattr(source, "sheet", None)) if source else None)
    if scene_canvas:
        spec = appearance["scene"]
        said = (f"Flat author scene at {width} x {height} pixels. "
                f"{spec['columns']:g} grid columns, {map_scene.scale_label(spec)}. "
                "Scene scale is chosen by the author; this sheet has no "
                "geographic coordinates.")
        if "scene_relief" in chosen:
            # The heights are the author's and the sheet has to say so, because
            # a shadow is the one thing on a scene that looks like evidence.
            sun = appearance["scene_sun"]
            said += " " + scene_height.statement(
                spec, sun, scene_height.plan_field(
                    spec, [map_objects.effective(item, appearance) for item in appearance["objects"]],
                    altitude_deg=sun["altitude"], quality=sun["quality"]))
        report = {"simulation": None, "render": {"width":width,"height":height,"coordinate_space":"author scene"},
                  "invented_detail": None, "statement": said}

    planned = {
        "world_dir": str(world_dir),
        "_local_scene": local_only,
        "base": base,
        "map_style": map_style,
        **({"planet_palette": palette} if palette != planet_palette.EARTH else {}),
        "appearance": appearance,
        **({"map_names": typography} if typography else {}),
        "label_editor": label_editor,
        "landmark_editor": [] if local_only else [{"id": str(r["id"]), "name": r.get("name", r["id"]), "category": r["category"]} for r in cartography.lore_records(source, "landmarks")],
        # The saved described regions and political divisions an author can
        # style one at a time, read from the divisions the renderer draws
        # (`cartography.division_entries`), each under the world's own word
        # for its level. Without a world there is nothing saved to choose, so
        # the picker is empty rather than wrong.
        "division_editor": [] if (local_only or source is None) else [
            {"id": region["id"], "name": region["name"], "level": region.get("level"),
             "group": region.get("group")}
            for region in cartography.described_region_entries(
                getattr(source, "world_dir", None) or "")
            + cartography.division_entries(getattr(source, "world_dir", None) or "")],
        "caption_notes": map_lettering.notes(appearance,width,height) if "captions" in chosen else [],
        "caption_extents": map_lettering.extents(appearance, width, height),
        "resolution": {"width": width, "height": height},
        # A flat world's sheet, for the readers of the plan that measure it
        # (world/map_furniture.py's scale bar).
        **({"sheet": [sheet.width_km, sheet.height_km, sheet.wraps]} if sheet is not None else {}),
        # What ground the sheet covers. The whole world unless an author asked
        # for less, and expressed the same way either way.
        "window": (resolve_window(source, window_box) if source is not None
                   else {"cells": None, "degrees": None, "whole_world": True}),
        "layers": [
            dict(entry, textured=any(
                key == entry["id"] or key.startswith(entry["id"] + ":")
                for key in resolved_textures), **have[entry["id"]])
            for layer_id in chosen for entry in LAYERS if entry["id"] == layer_id
        ],
        "empty_layers": empty,
        "layer_ids": chosen,
        "textures": {key: {"name": value["name"], "scale": value["scale"],
                           "strength": value["strength"]}
                     for key, value in resolved_textures.items()},
        "detail": detail,
        "tile_size": int(tile),
        "tiles": len(tiles),
        "tile_columns": max(t["column"] for t in tiles) + 1,
        "tile_rows": max(t["row"] for t in tiles) + 1,
        "writes_single_images": single,
        "single_image_note": (
            "" if single else
            f"Above {SINGLE_IMAGE_MAX_WIDTH} px wide, layers are written as "
            "tiles only. One 16K RGBA layer is 512 MB in memory, which is more "
            "than most editors will open in one piece."),
        "uncompressed_bytes": int(estimate),
        "resampling": {
            key: value for key, value in RESAMPLING_RULES.items()
        },
        "honesty": report,
        "coordinates": (map_scene.coordinates(appearance['scene'], width, height) if scene_canvas
                        else {"space": "geographic", "projection": "equirectangular", "unit": "degrees"}),
        "_resolved_textures": resolved_textures,
    }
    # Where each placed piece of furniture stands, so the preview can offer
    # it to be dragged and resized where it is drawn.
    # The sheet's own words -- the legend, the scale's note, the compass
    # points -- in this interface language; English when none is named.
    from .ui_text import language as interface_language
    planned["language"] = interface_language(language)
    # A local scene's furniture is placed with no world underneath it.
    planned["furniture_extents"] = map_furniture.extents(planned, source, chosen)
    return planned


#: The smallest window worth rendering, in degrees. Below this the sheet is
#: sampling a handful of simulation cells and every line on it is invention.
MIN_WINDOW_DEGREES = 1.0


def window_degrees(window) -> Dict[str, float]:
    """Validate an author's lat/lon box. No source needed, so a sheet can take
    its shape from the window before the saved world is opened."""
    if window is None:
        return {"north": 90.0, "south": -90.0, "west": -180.0, "east": 180.0}
    if not isinstance(window, Mapping):
        raise ValueError("A render window needs north, south, west and east")
    try:
        north = float(window["north"])
        south = float(window["south"])
        west = float(window["west"])
        east = float(window["east"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(
            "A render window needs north, south, west and east in degrees"
        ) from error
    for name, value, limit in (("north", north, 90.0), ("south", south, 90.0),
                               ("west", west, 180.0), ("east", east, 180.0)):
        if not math.isfinite(value) or abs(value) > limit:
            raise ValueError(f"Window {name} must be within +/-{limit:g} degrees")
    if north - south < MIN_WINDOW_DEGREES or east - west < MIN_WINDOW_DEGREES:
        raise ValueError(
            f"A render window must be at least {MIN_WINDOW_DEGREES:g} degrees "
            "across. Below that a sheet is drawing more than the simulation "
            "knows.")
    return {"north": north, "south": south, "west": west, "east": east}


def whole_world(degrees: Mapping[str, float]) -> bool:
    return (abs(degrees["west"] + 180.0) < 1e-9
            and abs(degrees["east"] - 180.0) < 1e-9
            and abs(degrees["north"] - 90.0) < 1e-9
            and abs(degrees["south"] + 90.0) < 1e-9)


def resolve_window(source, window) -> Dict[str, Any]:
    """Turn an author's lat/lon box into the source cells a sheet covers.

    ``None`` means the whole world, which is what every sheet was until now --
    and is expressed as the full cell box rather than as a special case, so the
    drawing code has one transform instead of two.
    """
    degrees = window if (isinstance(window, Mapping)
                         and set(window) == {"north", "south", "west", "east"}
                         ) else window_degrees(window)
    columns = float(source.columns)
    rows = float(source.rows)
    # Cells, not degrees, because every layer already speaks the source grid.
    return {
        "cells": [(degrees["west"] + 180.0) / 360.0 * columns,
                  (90.0 - degrees["north"]) / 180.0 * rows,
                  (degrees["east"] + 180.0) / 360.0 * columns,
                  (90.0 - degrees["south"]) / 180.0 * rows],
        "degrees": dict(degrees),
        "whole_world": whole_world(degrees),
    }


def sheet_factors(plan_data: Dict[str, Any]) -> Tuple[float, float, float, float]:
    """``(fx, fy, x0, y0)`` mapping a source cell to a sheet pixel.

    ``sheet_x = (cell_x - x0) * fx``. For a whole-world sheet x0 and y0 are
    zero and this is the scaling the renderer always used.
    """
    cells = plan_data.get("window", {}).get("cells")
    width = plan_data["resolution"]["width"]
    height = plan_data["resolution"]["height"]
    if not cells:
        return width, height, 0.0, 0.0
    x0, y0, x1, y1 = cells
    return (width / max(x1 - x0, 1e-9), height / max(y1 - y0, 1e-9),
            float(x0), float(y0))


# ---------------------------------------------------------------------------
# The drawn coast and the light
# ---------------------------------------------------------------------------
#
# A sheet's coast used to be where the bicubic of the land-signed heights
# crossed zero. Between a rim 1 m high and a sea 4 km deep that is a hair
# from the land cells' centres, so the fill hugged the cells' staircase and
# the coastline's ink, traced on the cells, ran a fraction of a cell beside
# it: at 4x a pale rim stood between the two. Every sheet now draws its coast
# as the World map does (world/coastline.py): where the land's smoothed sign
# crosses zero, read along the world's seeded fractal edge, finer as the
# sheet is drawn larger and never past a saved cell's centre. The fill's
# edge, the coastline's ink, its water lines and the vector coast are all
# that one line, anti-aliased from the sign's own distance in pixels.
#
# Each side is drawn from its own heights (the land's carried a few cells
# out to sea, the sea floor's carried inland), so the shading has no cliff
# at the coast, and the relief is lit by the map's one light
# (world/relief_light.py) with relief finer than a cell
# (world/relief_detail.py) once a cell spans a few pixels. Display only:
# no saved field is read differently by anything else.

#: Where a plain reading of the sign is this whole, the fractal edge cannot
#: reach the line (as world/map_tiles.py ``EDGE_BAND_SIGN``).
EDGE_BAND_SIGN = 0.98

#: The sea floor softened over this many cells before it is drawn, so a
#: shelf's edge is no staircase of pale squares (map_tiles' own softening).
SEA_SOFTENING_CELLS = 0.8

#: The most lattice points a sheet's vector coast is traced on, and the
#: finest lattice: a few pixels a step is as fine as a drawn line needs.
COAST_TRACE_SAMPLES = 8_000_000
COAST_TRACE_STEP_PX = 2.5


class _CoastParts:
    """What a sheet's coast and light are read from, made once per world:
    the land's and the lakes' sign fields, each side's own heights, the
    envelope the finer relief keeps within, and the light's ambient and
    valley terms on the cells."""

    def __init__(self, source: "Source"):
        from . import coastline, relief_detail, relief_light
        from .map_tiles import _extend
        cells = land_heights(source) > 0.0
        self.cells = cells
        self.sign = coastline.sign_field(cells)
        self.lake_sign = coastline.sign_field(np.asarray(source.lake, dtype=bool))
        sea_floor = source.elevation if source.walls is None else source.walls.sea_floor
        # Each side's own heights, carried a few cells past the coast, so a
        # sampler beside it reads one side only.
        self.land_bed = _extend(source.elevation, cells)
        self.land_surface = (self.land_bed if source.surface is source.elevation
                             else _extend(source.surface, cells))
        self.sea = coastline._smooth(_extend(sea_floor, ~cells), SEA_SOFTENING_CELLS)
        self.low, self.high = relief_detail.envelope(self.land_surface)
        self._sea_detail = None
        rows = source.rows
        sheet = getattr(source, "sheet", None)
        if sheet is not None:
            km_y = sheet.height_km / rows
            km_x = np.full(rows, sheet.width_km / source.columns)
        else:
            km_y = math.pi * source.radius_km / rows
            latitude = np.deg2rad(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)
            km_x = np.maximum(2.0 * km_y * np.cos(latitude), 1e-3)
        terms = relief_light.cell_terms(np.where(cells, self.land_surface, self.sea), cells,
                                        km_x, km_y)
        self.ambient, self.valley = terms["ambient"], terms["valley"]
        # An author's crisp edges (world/crisp_coasts.py), drawn exactly.
        from .crisp_coasts import world_edges
        self.edges, self.edges_radius_km = world_edges(source.world_dir)

    def sea_detail(self, source: "Source"):
        """Shared detail bounded by the saved (unsoftened) sea floor."""
        if self._sea_detail is None:
            from .map_tiles import _extend
            from .seafloor_detail import Floor
            from .tectonics import RIDGE
            sheet = getattr(source, "sheet", None)
            wrap = sheet is None or sheet.wraps
            depth = source.elevation if source.walls is None else source.walls.sea_floor
            sea = ~self.cells & ~np.asarray(source.lake, dtype=bool)
            self._sea_detail = Floor(_extend(depth, sea, wrap=wrap), sea, wrap=wrap,
                                     drainage=source.drainage, ridge=source.boundary_type == RIDGE,
                                     igneous=source.igneous)
        return self._sea_detail


def coast_parts(source: "Source") -> _CoastParts:
    """The world's coast and light parts, made on first use and kept on it."""
    parts = getattr(source, "_coast_parts", None)
    if parts is None:
        parts = _CoastParts(source)
        source._coast_parts = parts
    return parts


def read_sign(field: np.ndarray, box: Sequence[float], size: Tuple[int, int],
              columns: int, cell_px: float, *, salt: int = 0) -> np.ndarray:
    """A sign field (world/coastline.py ``sign_field``) at a window's
    pixels, along the world's seeded fractal edge where one shows: read
    plainly, then read again through ``fractal_warp`` in the band along the
    line. ``box`` is in cell units as ``sample_continuous`` takes it; the
    edge is laid on the world's own cells, so neighbouring tiles, a preview
    and a regional sheet of the same ground draw the same coast."""
    from . import coastline
    sign = sample_continuous(field, box, size).astype(np.float32)
    if not coastline.fractal_shows(cell_px):
        return sign
    near = np.abs(sign) < EDGE_BAND_SIGN
    if not near.any():
        return sign
    ys, xs = np.nonzero(near)
    # Each pixel's centre in cells, a cell's centre at a whole number.
    gx = box[0] - 0.5 + (xs + 0.5) * (box[2] - box[0]) / size[0]
    gy = box[1] - 0.5 + (ys + 0.5) * (box[3] - box[1]) / size[1]
    warp = coastline.fractal_warp(gx, gy, columns, cell_px,
                                  salt=coastline.FRACTAL_SALT + salt)
    sign[ys, xs] = coastline.sample_cubic(field, *warp)
    return sign


def edge_distance(sign: np.ndarray) -> np.ndarray:
    """A sign field's signed distance from its zero line, in pixels,
    positive inside: the sign over its own slope, which is exact beside the
    line and only has to be large far from it."""
    rows_slope, columns_slope = np.gradient(np.asarray(sign, dtype=np.float32))
    slope = np.hypot(rows_slope, columns_slope)
    return (sign / np.maximum(slope, 1e-3)).astype(np.float32)


def edge_cover(sign: np.ndarray) -> np.ndarray:
    """How much of each pixel lies inside a sign field's line, 0 to 1: an
    anti-aliased fill edge."""
    return np.clip(0.5 + edge_distance(sign), 0.0, 1.0)


def _crisp_sign(source: "Source", parts: _CoastParts, sign: np.ndarray,
                box: Sequence[float], size: Tuple[int, int]) -> np.ndarray:
    """``sign`` with an author's crisp edges drawn exactly where the saved
    cells agree with them (world/crisp_coasts.py ``drawn_coast``)."""
    if not parts.edges:
        return sign
    from .crisp_coasts import RAMP_M_PER_CELL, drawn_coast
    gx = box[0] - 0.5 + (np.arange(size[0]) + 0.5) * (box[2] - box[0]) / size[0]
    gy = box[1] - 0.5 + (np.arange(size[1]) + 0.5) * (box[3] - box[1]) / size[1]
    columns, rows = source.columns, source.rows
    lon = -180.0 + (gx + 0.5) * 360.0 / columns
    lat = 90.0 - (gy + 0.5) * 180.0 / rows
    cx = np.rint(gx).astype(np.int64) % columns
    cy = np.clip(np.rint(gy).astype(np.int64), 0, rows - 1)
    cell_lon = -180.0 + (cx + 0.5) * 360.0 / columns
    cell_lat = 90.0 - (cy + 0.5) * 180.0 / rows
    cell_km = math.pi * float(parts.edges_radius_km) / rows
    lat2, lon2 = np.broadcast_arrays(lat[:, None], lon[None, :])
    clat2, clon2 = np.broadcast_arrays(cell_lat[:, None], cell_lon[None, :])
    drawn = drawn_coast(sign * RAMP_M_PER_CELL, lat2, lon2, clat2, clon2,
                        parts.cells[np.ix_(cy, cx)], parts.edges,
                        parts.edges_radius_km, cell_km)
    return np.clip(drawn / RAMP_M_PER_CELL, -1.0, 1.0).astype(np.float32)


#: Ground readings kept per world for the last few windows: a sheet is drawn
#: layer by layer, so a sheet of one or two tiles reads its ground once.
GROUND_MEMO = 2


def ground_reading(source: "Source", box: Sequence[float], size: Tuple[int, int],
                   cell_px: float, cells_x: np.ndarray, cells_y: np.ndarray, *,
                   keep_sea: bool = False) -> SimpleNamespace:
    """The drawn coast, each side's heights, the lakes and salt pans at a
    window's pixels (``box`` in cells, ``size`` in pixels, ``cell_px``
    pixels a cell; ``cells_x``, ``cells_y`` each pixel's centre in cells),
    kept for the last GROUND_MEMO windows of the world."""
    key = (tuple(round(float(v), 6) for v in box), tuple(int(v) for v in size),
           round(float(cell_px), 6), keep_sea)
    memo = getattr(source, "_ground_memo", None)
    if memo is None:
        memo = source._ground_memo = OrderedDict()
    if key in memo:
        memo.move_to_end(key)
        return memo[key]
    from .map_tiles import _within_cells
    parts = coast_parts(source)
    # The coast: the land's smoothed sign along the world's fractal edge
    # (world/coastline.py), and an author's crisp edges as drawn.
    coast = _crisp_sign(source, parts, read_sign(parts.sign, box, size, source.columns, cell_px),
                        box, size)
    land = coast > 0.0

    # Each side from its own heights, held within the four cells round each
    # pixel (a bicubic rings past a step), the sea floor softened.
    def side(field):
        return _within_cells(sample_continuous(field, box, size), field, cells_x, cells_y)
    sea = sample_continuous(parts.sea, box, size)
    elevation = np.where(land, side(parts.land_bed), sea).astype(np.float32)
    surface = (elevation if parts.land_surface is parts.land_bed else
               np.where(land, side(parts.land_surface), sea).astype(np.float32))
    built = None
    walls = getattr(source, "walls", None)
    if walls is not None:
        flat = surface is elevation
        elevation, built = walls.stand(elevation, land,
                                       lambda field: sample_categorical(field, box, size))
        surface = elevation if flat else np.where(built, elevation, surface)
    # Lakes as the coast is: a smoothed sign with its own fractal edge.
    lake_sign = read_sign(parts.lake_sign, box, size, source.columns, cell_px, salt=1)
    reading = SimpleNamespace(coast=coast, land=land, elevation=elevation, surface=surface,
                              built=built, lake_sign=lake_sign, lake=lake_sign > 0.0,
                              salt_pan=sample_mask(source.salt_pan, box, size))
    if keep_sea:
        reading.sea = sea.astype(np.float32)
    memo[key] = reading
    while len(memo) > GROUND_MEMO:
        memo.popitem(last=False)
    return reading


# ---------------------------------------------------------------------------
# Layer drawing
# ---------------------------------------------------------------------------

class _Window:
    """One tile's worth of resampled fields."""

    def __init__(self, source: Source, plan_data: Dict[str, Any],
                 tile: Dict[str, Any], noise: Optional[np.ndarray],
                 halo: int = 0):
        self.source = source
        self.plan = plan_data
        self.tile = tile
        width = plan_data["resolution"]["width"]
        height = plan_data["resolution"]["height"]

        # Every layer is drawn onto a slightly larger canvas and cropped back.
        # Without it a tile's hillshade reads its own opposite edge where it
        # should read its neighbour's, and a river stroke that crosses the
        # boundary is clipped on one tile and not on the other — a visible
        # join that no amount of care in the sampling would remove.
        self.halo = max(int(halo), 0)
        self.size = (int(tile["width"]) + 2 * self.halo,
                     int(tile["height"]) + 2 * self.halo)
        self.origin = (int(tile["x"]) - self.halo, int(tile["y"]) - self.halo)

        if source is None:
            self.noise = None
            return

        # Sheet pixels to source cells. A whole-world sheet has fx = width /
        # columns and no offset, which is what this always was; a regional one
        # scales to its own window instead.
        fx, fy, wx0, wy0 = sheet_factors(plan_data)
        sx, sy = 1.0 / fx, 1.0 / fy
        self.box = (wx0 + self.origin[0] * sx, wy0 + self.origin[1] * sy,
                    wx0 + (self.origin[0] + self.size[0]) * sx,
                    wy0 + (self.origin[1] + self.size[1]) * sy)

        #: Sheet pixels a source cell spans: how fine the coast's edge and
        #: the relief's detail are drawn.
        self.cell_px = float(min(fx, fy))
        self.draw_ocean_detail = width >= OCEAN_DETAIL_MIN_WIDTH
        # Each pixel's centre in cells, a cell's centre at a whole number.
        self.cells_x = (self.box[0] - 0.5 + (np.arange(self.size[0]) + 0.5)
                        * (self.box[2] - self.box[0]) / self.size[0])[None, :]
        self.cells_y = (self.box[1] - 0.5 + (np.arange(self.size[1]) + 0.5)
                        * (self.box[3] - self.box[1]) / self.size[1])[:, None]
        self._ground = None
        self._biome = None
        self._canopy = None
        self._realm = None
        self._land_cover = None
        self._fine_surface = None

        # Ground per pixel follows the window: a regional sheet covers less
        # world in the same pixels, and every scale bar, shadow and stroke
        # width downstream reads this rather than assuming a whole planet.
        cells = (plan_data.get("window") or {}).get("cells")
        share_y = ((cells[3] - cells[1]) / float(source.rows)) if cells else 1.0
        share_x = ((cells[2] - cells[0]) / float(source.columns)) if cells else 1.0
        self.km_per_pixel_y = (
            math.pi * source.radius_km * share_y / max(height, 1))
        latitudes = np.deg2rad(source.latitudes(self.box[1], self.box[3],
                                                self.size[1]))
        self.km_per_pixel_x = np.maximum(
            2.0 * math.pi * source.radius_km * share_x / max(width, 1)
            * np.cos(latitudes)[:, None], 1e-6)
        sheet = getattr(source, "sheet", None)
        if sheet is not None:
            # A flat world's sheet: the same ground per pixel at every row.
            self.km_per_pixel_y = sheet.height_km * share_y / max(height, 1)
            self.km_per_pixel_x = np.full((self.size[1], 1),
                                          sheet.width_km * share_x / max(width, 1))

        self.noise = None
        if noise is not None:
            detail_columns = source.columns * DETAIL_BASE_SCALE
            detail_rows = source.rows * DETAIL_BASE_SCALE
            scale = DETAIL_BASE_SCALE
            self.noise = sample_continuous(
                noise,
                (self.box[0] * scale, self.box[1] * scale,
                 self.box[2] * scale, self.box[3] * scale),
                self.size)

    def _read_ground(self) -> SimpleNamespace:
        """The drawn coast, each side's heights and the lakes at this
        window's pixels (``ground_reading``), read on first use: a layer of
        names or furniture never pays for them."""
        if self._ground is None:
            self._ground = ground_reading(self.source, self.box, self.size, self.cell_px,
                                          self.cells_x, self.cells_y,
                                          keep_sea=self.draw_ocean_detail)
        return self._ground

    @property
    def parts(self) -> "_CoastParts":
        return coast_parts(self.source)

    @property
    def coast(self) -> np.ndarray:
        """The land's sign at each pixel, positive on land (``read_sign``)."""
        return self._read_ground().coast

    @property
    def land(self) -> np.ndarray:
        return self._read_ground().land

    @property
    def elevation(self) -> np.ndarray:
        """The bed's heights, each side's own: the land's on land, the sea
        floor's (softened) at sea."""
        return self._read_ground().elevation

    @property
    def surface(self) -> np.ndarray:
        """The ground as it is seen: the ice sheets' surface over the bed;
        the very array ``elevation`` is in a world without ice."""
        return self._read_ground().surface

    @property
    def built(self) -> Optional[np.ndarray]:
        """The drawn pixels of a built island's paving (world/built_islands.py)."""
        return self._read_ground().built

    @property
    def lake_sign(self) -> np.ndarray:
        return self._read_ground().lake_sign

    @property
    def lake(self) -> np.ndarray:
        return self._read_ground().lake

    @property
    def salt_pan(self) -> np.ndarray:
        return self._read_ground().salt_pan

    @property
    def biome(self) -> np.ndarray:
        if self._biome is None:
            self._biome = sample_categorical(
                np.asarray(self.source.biome_id, dtype=np.int64),
                self.box, self.size)
            if self.built is not None:
                self._biome = self.source.walls.classes(
                    self._biome, self.land, self.built,
                    lambda field: sample_categorical(np.asarray(field, dtype=np.int64),
                                                     self.box, self.size))
        return self._biome

    @property
    def canopy(self) -> np.ndarray:
        if self._canopy is None:
            self._canopy = np.clip(
                sample_continuous(self.source.canopy, self.box, self.size),
                0.0, 1.0)
        return self._canopy

    @property
    def realm(self) -> np.ndarray:
        if self._realm is None:
            self._realm = sample_categorical(
                np.asarray(self.source.realm, dtype=np.int64),
                self.box, self.size)
        return self._realm

    @property
    def land_cover(self) -> np.ndarray:
        """How much of each pixel is land, 0 to 1: the fills' anti-aliased
        edge along the drawn coast."""
        if self._land_cover is None:
            self._land_cover = edge_cover(self.coast)
            if self.built is not None:
                self._land_cover = np.where(self.built, 1.0, self._land_cover)
        return self._land_cover

    @property
    def fine_surface(self) -> np.ndarray:
        """The ground as it is seen, with relief finer than a cell on the
        land once a cell spans a few pixels (world/relief_detail.py): a
        share of the local relief, held within the saved heights round each
        point. What the land is tinted and lit by; contours, the tilted
        camera and every reading keep the saved heights."""
        if self._fine_surface is None:
            from . import relief_detail
            from .map_tiles import _fine_relief, sample_linear
            surface = self.surface
            fine = _fine_relief(self.cells_x, self.cells_y, self.source.columns, self.cell_px)
            if fine is not None:
                low = sample_linear(self.parts.low, self.box, self.size)
                high = sample_linear(self.parts.high, self.box, self.size)
                detailed = relief_detail.add(surface, fine, low, high, relief_detail.LAND_SHARE)
                # Detail never takes ground above the datum below it: a
                # tint's step at zero would be drawn as speckle.
                detailed = np.where(surface > 0.0, np.maximum(detailed, 1.0), detailed)
                ground = self.land if self.built is None else self.land & ~self.built
                surface = np.where(ground, detailed, surface)
            self._fine_surface = surface
        return self._fine_surface

    def ocean_detail(self) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]]:
        """The depth and light corrections on the fully open ocean pixels.

        Leave the coast's antialiasing, the land and inland water to their
        own layers. Both sea layers reuse this reading where they share a tile.
        """
        from . import seafloor_detail
        if not seafloor_detail.shows(self.cell_px):
            return None
        ground = self._read_ground()
        if not hasattr(ground, "ocean_detail"):
            ocean = (self.land_cover == 0.0) & ~ground.lake
            ground.ocean_detail = None
            if ocean.any():
                floor = self.parts.sea_detail(self.source)
                # At sheet density the directional texture can interpolate
                # between alternate pixels. The depth envelope and authored
                # coastline keep their own sampling.
                streak_step = 2 if self.cell_px >= 4.5 else 1
                drawn, lit = seafloor_detail.draw(
                    ground.sea, self.cells_x, self.cells_y, self.cell_px, floor, ocean,
                    streak_step=streak_step)
                # The detail field normalises its first visible octave.
                # Bring that octave in gradually so the shelf does not grow
                # dark bristles as soon as it crosses the screen threshold.
                first_octave = min(seafloor_detail.STREAK_OCTAVES)
                scale = np.clip((self.cell_px / first_octave - seafloor_detail.MIN_PX)
                                / seafloor_detail.FADE_PX, 0.0, 1.0)
                scale = scale * scale * (3.0 - 2.0 * scale)
                # The pale shelf tint is steepest in the shallows. Keep it
                # smooth there and let the relief emerge down the slope.
                depth = np.clip((-ground.sea - 260.0) / 1000.0, 0.0, 1.0)
                weight = np.where(ocean, scale * depth * depth * (3.0 - 2.0 * depth), 0.0)
                # Keep the largest cuts readable as relief rather than
                # forcing the steepest shelves through the whole colour ramp.
                def moderated(delta, limit):
                    return weight * delta / (1.0 + np.abs(delta) / limit)

                ground.ocean_detail = (ocean, moderated(drawn - ground.sea, 160.0),
                                       moderated(lit - ground.sea, 360.0))
        return ground.ocean_detail

    def light(self) -> np.ndarray:
        """The map's one light (world/relief_light.py) at this window's
        pixels, 0 to 1, flat open ground at ``flat_light``: four suns on the
        seen ground's own slopes at each pixel's real size, the sky's
        openness and the valley floors from the world's cells."""
        from . import relief_light
        km_x = self.km_per_pixel_x[:, 0]
        km_y = float(self.km_per_pixel_y)
        east, south = relief_light.slopes(self.fine_surface, km_x, km_y, wrap=False)
        detail = self.ocean_detail() if self.draw_ocean_detail else None
        if detail is not None:
            ocean, _, lit = detail
            east_detail, south_detail = relief_light.slopes(lit, km_x, km_y, wrap=False)
            east += np.where(ocean, east_detail, 0.0)
            south += np.where(ocean, south_detail, 0.0)
        ambient = sample_continuous(self.parts.ambient, self.box, self.size)
        valley = np.where(self.land, sample_continuous(self.parts.valley, self.box, self.size), 0.0)
        return relief_light.shaded(relief_light.hillshade(east, south), ambient, valley)

    def hillshade(self, exaggeration: float = 5.0, azimuth_deg: float = 315.0,
                  altitude_deg: float = 42.0) -> np.ndarray:
        """Hillshade at render resolution, in real metres per real kilometre.

        Computed from the resampled elevation and the *pixel's* ground size, so
        a larger render does not silently steepen every slope — which is what
        happens if a grid-resolution shader is applied to a finer raster. It
        shades the ground as it is seen: an ice sheet's surface, not its bed.
        """
        elevation = self.surface
        dzdx = (np.roll(elevation, -1, 1) - np.roll(elevation, 1, 1)) / (
            2.0 * self.km_per_pixel_x * 1000.0)
        dzdy = (np.roll(elevation, -1, 0) - np.roll(elevation, 1, 0)) / (
            2.0 * self.km_per_pixel_y * 1000.0)
        dzdx = dzdx * exaggeration
        dzdy = dzdy * exaggeration
        slope = np.arctan(np.hypot(dzdx, dzdy))
        aspect = np.arctan2(dzdy, -dzdx)
        azimuth = np.deg2rad(360.0 - azimuth_deg + 90.0)
        altitude = np.deg2rad(altitude_deg)
        shade = (np.sin(altitude) * np.cos(slope)
                 + np.cos(altitude) * np.sin(slope)
                 * np.cos(azimuth - aspect))
        return np.clip(shade, 0.0, 1.0)

    def texture(self, slot: str) -> Optional[Dict[str, Any]]:
        return self.plan["_resolved_textures"].get(slot)

    def paint_texture(self, rgb: np.ndarray, slot: str,
                      mask: Optional[np.ndarray] = None) -> np.ndarray:
        """Blend a library texture into a fill, honouring absolute position."""
        entry = self.texture(slot)
        if not entry:
            return rgb
        texture = _load_texture(entry["path"])
        pixels = _tile_texture(
            texture, self.origin, self.size,
            entry["scale"] * max(self.plan["resolution"]["width"] / 2048.0, 0.05))
        strength = entry["strength"]
        blended = rgb * (1.0 - strength) + pixels.astype(np.float64) * strength
        if mask is not None:
            blended = np.where(mask[..., None], blended, rgb)
        return blended


def _rgba(rgb: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    out = np.zeros(rgb.shape[:2] + (4,), dtype=np.uint8)
    out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(np.asarray(alpha, dtype=np.float64) * 255.0,
                          0, 255).astype(np.uint8)
    return out


def _tint_stops(window: _Window, which: int):
    """A layer-tint look's band stops (0 land, 1 sea); None for a smooth ramp."""
    from .map_appearance import band_ramp_stops, tint_steps
    if window.plan.get("appearance", {}).get("custom_ramp") or not tint_steps(window.plan.get("map_style")):
        return None
    return band_ramp_stops(window.plan.get("map_style"))[which]


def _layer_ocean(window: _Window) -> np.ndarray:
    base = window.plan["base"]
    if base == "mono":
        rgb = np.broadcast_to(np.asarray(MONO_SEA, dtype=np.float64),
                              window.size[::-1] + (3,)).copy()
    else:
        from .map_appearance import ramp, ramp_stops
        stops = ramp_stops(window.plan.get("map_style"),
                           window.plan.get("appearance", {}).get("custom_ramp"))[1]
        depths = np.minimum(window.elevation, 0.0)
        bands = window.plan.get("appearance", {}).get("ocean_bands", 0)
        if bands:
            # Fixed physical breakpoints keep adjacent tiles identical.
            depths = np.floor(np.clip(depths, -11000, 0) / (11000 / bands)) * (11000 / bands)
        tinted = _tint_stops(window, 1)
        if tinted is not None:
            # A layer-tint look: flat depth bands, no shelf glow.
            from .map_appearance import band_fill
            rgb = band_fill(np.minimum(depths, -1e-6), tinted)
        else:
            # Keep depth contours and the shelf's tint on the base floor:
            # fine detail through a hard break would make a fringe.
            detail = window.ocean_detail() if window.draw_ocean_detail and not bands else None
            if detail is not None:
                _, drawn, _ = detail
                depths = np.minimum(depths + drawn, 0.0)
            rgb = ramp(depths, stops)
            shelf = window.elevation > -260.0
            rgb = np.where(shelf[..., None],
                           rgb * 0.85 + np.array([110, 168, 190]) * 0.15, rgb)
        if window.noise is not None:
            rgb = rgb * (1.0 + 0.05 * window.plan["detail"] * window.noise[..., None])
        rgb = planet_palette.tint(rgb, window.plan.get("planet_palette", planet_palette.EARTH),
                                  "ocean")
        rgb = _print_sea(window, rgb)
        rgb = window.paint_texture(rgb, "ocean")
    # Opaque everywhere: this is the sheet's backing, and a hole in it would
    # show whatever the editor happens to have underneath.
    pixels = _rgba(rgb, np.ones(window.size[::-1]))
    if base != "mono" and map_print_looks.look_of(window.plan) == "admiralty":
        # A chart prints its soundings over the sea.
        image = Image.fromarray(pixels)
        map_print_looks.soundings(window, image, _PRINT_FONTS)
        pixels = np.asarray(image)
    return pixels


#: Fonts the print looks letter their soundings in, shared across tiles.
_PRINT_FONTS: Dict[str, Any] = {}


def _print_sea(window: _Window, rgb: np.ndarray) -> np.ndarray:
    """The sea in a print look's own tradition (world/map_print_looks.py);
    every other look's sea is returned as it came."""
    look = map_print_looks.look_of(window.plan)
    if look == "woodcut":
        return map_print_looks.engraved_sea(window, rgb, (42, 36, 32))
    if look == "admiralty":
        return map_print_looks.chart_isobaths(window, rgb)
    if look == "portolan":
        return map_print_looks.rhumb_web(window, rgb)
    if look == "watercolour":
        return map_print_looks.watercolour_sea(window, rgb, (52, 86, 124))
    return rgb


def _layer_land(window: _Window) -> np.ndarray:
    base = window.plan["base"]
    if base == "mono":
        rgb = np.broadcast_to(np.asarray(MONO_LAND, dtype=np.float64),
                              window.size[::-1] + (3,)).copy()
    else:
        from .map_appearance import land_ramp, ramp_stops
        stops = ramp_stops(window.plan.get("map_style"),
                           window.plan.get("appearance", {}).get("custom_ramp"))[0]
        tinted = _tint_stops(window, 0)
        if tinted is not None:
            from .map_appearance import land_band_fill
            rgb = land_band_fill(window.fine_surface, tinted)
        else:
            rgb = land_ramp(window.fine_surface, stops)
        palette = window.plan.get("planet_palette", planet_palette.EARTH)
        planet_palette.paint_ground(rgb, palette, window.fine_surface, window.land,
                                    biome_id=window.biome if palette != planet_palette.EARTH else None)
        if window.surface is not window.elevation:
            from .ice_sheets import wash_ice_sheets
            rgb = wash_ice_sheets(rgb, window.land,
                                  np.maximum(window.surface - window.elevation, 0.0))
        if _has_built_ground(window.source):
            # A built island's paved ground in its own colour over the
            # height tint (world/built_islands.py), as the relief sheet has.
            from .biomes import BIOME_COLORS, BIOME_INDEX
            from .map_appearance import grade_colors
            built = (window.biome == BIOME_INDEX["built_ground"]) & window.land
            colour = grade_colors(BIOME_COLORS, window.plan.get("map_style"))[
                BIOME_INDEX["built_ground"]]
            rgb = np.where(built[..., None], colour, rgb)
        if window.noise is not None:
            grain = 1.0 + 0.16 * window.plan["detail"] * window.noise[..., None]
            rgb = rgb * grain
        if map_print_looks.look_of(window.plan) == "portolan":
            rgb = map_print_looks.red_shore(window, rgb)
        rgb = window.paint_texture(rgb, "land")
    return _rgba(rgb, window.land_cover)


def _has_built_ground(source) -> bool:
    """Whether the saved world has a built island's ground, read once."""
    known = getattr(source, "_has_built_ground", None)
    if known is None:
        from .biomes import BIOME_INDEX
        known = bool(np.any(np.asarray(source.biome_id) == BIOME_INDEX["built_ground"]))
        source._has_built_ground = known
    return known


def _layer_biomes(window: _Window) -> np.ndarray:
    from .biomes import BIOME_COLORS

    from .map_appearance import grade_colors
    palette = grade_colors(BIOME_COLORS, window.plan.get("map_style"))
    if map_print_looks.look_of(window.plan) == "watercolour":
        # Washes, not cells: bled across their edges and dried darker there.
        rgb = map_print_looks.watercolour_biomes(window, palette)
    else:
        rgb = palette[np.clip(window.biome, 0, len(palette) - 1)]
        rgb = np.asarray(rgb, dtype=np.float64)
    canopy = window.canopy[..., None]
    rgb = rgb * (1.0 - 0.35 * canopy) + rgb * 0.72 * (0.35 * canopy)
    # Sand an author described: white gypsum, black volcanic, red...
    sand = getattr(window.source, "ground_surface", None)
    if sand is not None:
        from .desert_ground import tint_pixels
        rgb = tint_pixels(rgb, sample_categorical(np.asarray(sand, dtype=np.int64),
                                                  window.box, window.size),
                          window.land, 0.85)

    planet_palette.paint_ground(rgb, window.plan.get("planet_palette", planet_palette.EARTH),
                                window.elevation, window.land, biome_id=window.biome)
    # A per-biome texture is keyed "biomes:<id>"; a bare "biomes" covers all.
    rgb = window.paint_texture(rgb, "biomes")
    for slot in window.plan["_resolved_textures"]:
        if not slot.startswith("biomes:"):
            continue
        try:
            wanted = int(slot.split(":", 1)[1])
        except ValueError:
            continue
        rgb = window.paint_texture(rgb, slot, mask=(window.biome == wanted))
    return _rgba(rgb, window.land_cover)


def _layer_relief(window: _Window) -> np.ndarray:
    cfg = window.source.cfg
    exaggeration = float(getattr(cfg, "hillshade_exaggeration", 5.0))
    azimuth = float(getattr(cfg, "hillshade_azimuth_deg", 315.0))
    # A woodcut engraves its relief and a chart hachures it, in place of
    # the shading (world/map_print_looks.py).
    look = map_print_looks.look_of(window.plan)
    if look == "woodcut":
        return map_print_looks.engraved_relief(window, window.hillshade(exaggeration, azimuth))
    if look == "admiralty":
        return map_print_looks.hachured_relief(window)
    # The map's one light (world/relief_light.py): four suns on the seen
    # ground's slopes, finer than a cell where a cell spans a few pixels,
    # with the sky's openness and the valley floors. Each side is lit on its
    # own heights, so no coast is shaded as a cliff into the sea floor.
    shade = window.light()
    # Grey with alpha, meant to be multiplied: 0.5 grey is neutral, so the
    # layer darkens slopes facing away and lightens those facing the light
    # without carrying any colour of its own.
    value = np.clip(0.5 + 0.5 * (shade - 0.5) * 1.6, 0.0, 1.0)

    # The hillshade knows the angle of each slope and nothing about what stands
    # in front of it. These two terms are what make a ridge throw a shadow
    # across the land east of it, and a valley floor sit back from its walls.
    appearance = window.plan.get("appearance", {})
    quality = appearance.get("relief_depth", "off")
    if quality != "off":
        from .relief_depth import depth_shade
        value = value * depth_shade(
            window.fine_surface,
            metres_per_pixel_x=window.km_per_pixel_x * 1000.0,
            metres_per_pixel_y=window.km_per_pixel_y * 1000.0,
            azimuth_deg=azimuth,
            altitude_deg=float(getattr(cfg, "hillshade_altitude_deg", 42.0)),
            exaggeration=exaggeration, quality=quality,
            strength=float(appearance.get("relief_depth_strength", 1.0)))

    rgb = np.repeat(np.clip(value, 0.0, 1.0)[..., None] * 255.0, 3, axis=-1)
    # The land's share and the sea's, met along the drawn coast.
    alpha = 0.35 + 0.5 * window.land_cover
    return _rgba(rgb, alpha)


def water_inks(map_style: Any, plan: Optional[Mapping[str, Any]] = None) -> Dict[str, Tuple[int, int, int]]:
    """Lake fill, river stroke and river casing for a palette.

    Most palettes keep the classic blues; a palette may name its own so that
    an illustrated sheet's rivers glow the same cyan as its shallows. Given
    the ``plan``, an illustrated sheet under another look keeps that glow,
    carried to the look (map_illustration.look_water).
    """
    moved = map_illustration.look_water(plan) if plan is not None else None
    from .map_appearance import MAP_STYLES, normalise_map_style
    from PIL import ImageColor
    spec = MAP_STYLES[normalise_map_style(map_style)]
    defaults = {"lake": (64, 118, 176), "river": (70, 143, 204), "river_casing": (20, 49, 78)}
    inks = moved if moved is not None else {
        key: (ImageColor.getrgb(spec[key]) if key in spec else value)
        for key, value in defaults.items()}
    palette = (plan or {}).get("planet_palette", planet_palette.EARTH)
    if palette == planet_palette.EARTH:
        return inks
    return {key: planet_palette.water_ink(value, palette) for key, value in inks.items()}


def _layer_lakes(window: _Window) -> np.ndarray:
    rgb = np.zeros(window.size[::-1] + (3,), dtype=np.float64)
    rgb[...] = np.array(water_inks(window.plan.get("map_style"), window.plan)["lake"], dtype=np.float64)
    rgb = np.where(window.salt_pan[..., None],
                   np.array([226, 222, 208], dtype=np.float64), rgb)
    # The lakes' edge anti-aliased from their own sign, as the coast's is.
    alpha = np.maximum(edge_cover(window.lake_sign), window.salt_pan)
    return _rgba(rgb, alpha)


def _layer_graticule(window: _Window) -> np.ndarray:
    step = window.plan.get("appearance", {}).get("graticule_step", 30)
    width = window.plan["resolution"]["width"]
    height = window.plan["resolution"]["height"]
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image, "RGBA")
    ox, oy = window.origin
    weight = max(1, int(round(stroke_weight(width) * cartography.style(window.plan, "graticule").get("width", 1))))
    # Degrees to source cells to sheet pixels, so a regional sheet's meridians
    # land where its own window puts them.
    fx, fy, wx0, wy0 = sheet_factors(window.plan)
    columns = float(window.source.columns)
    rows = float(window.source.rows)
    sheet = getattr(window.source, "sheet", None)
    if sheet is not None:
        # A flat world has no meridians: a grid of round km from the
        # sheet's middle (its frame degrees are km on the sheet).
        step_km = map_furniture._nice(sheet.width_km / 8.0)
        for index in range(-int(sheet.width_km / step_km), int(sheet.width_km / step_km) + 1):
            x = ((index * step_km + sheet.width_km / 2.0) / sheet.width_km * columns - wx0) * fx - ox
            if -weight <= x <= window.size[0] + weight:
                draw.line([(x, 0), (x, window.size[1])], fill=INK + (70,), width=weight)
        for index in range(-int(sheet.height_km / step_km), int(sheet.height_km / step_km) + 1):
            y = ((sheet.height_km / 2.0 - index * step_km) / sheet.height_km * rows - wy0) * fy - oy
            if -weight <= y <= window.size[1] + weight:
                draw.line([(0, y), (window.size[0], y)], fill=INK + (130 if index == 0 else 70,),
                          width=weight * (2 if index == 0 else 1))
        return np.asarray(image)
    longitude = -180.0
    while longitude <= 180.0 + 1e-6:
        x = ((longitude + 180.0) / 360.0 * columns - wx0) * fx - ox
        if -weight <= x <= window.size[0] + weight:
            draw.line([(x, 0), (x, window.size[1])],
                      fill=INK + (70,), width=weight)
        longitude += step
    latitude = -90.0
    while latitude <= 90.0 + 1e-6:
        y = ((90.0 - latitude) / 180.0 * rows - wy0) * fy - oy
        if -weight <= y <= window.size[1] + weight:
            emphasis = 130 if abs(latitude) < 1e-6 else 70
            draw.line([(0, y), (window.size[0], y)],
                      fill=INK + (emphasis,),
                      width=weight * (2 if abs(latitude) < 1e-6 else 1))
        latitude += step
    return np.asarray(image)


# -- ink layers traced from vectors ----------------------------------------

#: Where a cell's centre sits in the sheet's cell units (cartography).
CELL_CENTRE = cartography.CELL_CENTRE


def stroke_weight(width: int) -> float:
    """Ink weight for a sheet of this width, in pixels.

    Deliberately sub-linear. A river's real bankfull width is tens of metres
    against a 4.7 km pixel at 8K, so every drawn line is a cartographic symbol
    rather than a measurement — and a symbol that doubles with the sheet turns
    a headwater rill into a 37 km ribbon. Weights grow enough to stay visible
    and not enough to swamp the ground.
    """
    return max(1.0, (float(width) / 2048.0) ** 0.7)


def contour_polylines(field: np.ndarray, level: float) -> List[np.ndarray]:
    """Marching-squares contours of `field`, in (column, row) cell units.

    The line lands where the field genuinely crosses the level rather than on
    a cell edge, which is why a coastline traced this way curves through cells
    instead of stepping around them.
    """
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    figure = plt.figure()
    try:
        axes = figure.add_subplot()
        contours = axes.contour(np.asarray(field, dtype=float), levels=[level])
        return [np.asarray(segment) for segment in contours.allsegs[0]
                if len(segment) >= 3]
    finally:
        plt.close(figure)


def _draw_polylines(window: _Window, polylines: Iterable[np.ndarray],
                    colour: Tuple[int, int, int, int], width_px: float,
                    *, cell_units: bool = True,
                    centres: bool = True) -> Image.Image:
    """Ink polylines onto a tile, splitting anything that crosses the seam.

    ``centres``: the points sit on the grid's own lattice, a cell's centre at
    whole numbers, which is what marching squares and the channel traces
    give. Every fill samples cell ``i`` across ``[i, i + 1)``, so those
    points move half a cell to meet it; drawn where they are, a coast lies
    half a cell west and north of its land. Lines converted from degrees
    (``cartography._cell_lines``) are on the fills' lattice already.
    """
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image, "RGBA")
    sheet_width = window.plan["resolution"]["width"]
    sheet_height = window.plan["resolution"]["height"]
    ox, oy = window.origin
    wx0 = wy0 = 0.0
    if cell_units:
        fx, fy, wx0, wy0 = sheet_factors(window.plan)
        if centres:
            wx0 -= CELL_CENTRE
            wy0 -= CELL_CENTRE
    else:
        fx = fy = 1.0
    stroke = max(1, int(round(width_px)))
    # A polyline is drawn if any part of it could touch this tile; the margin
    # covers the stroke's own half-width plus a pixel of antialias.
    margin = stroke + 2

    for points in polylines:
        points = np.asarray(points, dtype=np.float64)
        if len(points) < 2:
            continue
        # Quantize in sheet coordinates: truncating negative tile-local floats
        # otherwise shifts strokes at tile boundaries. PIL inks pixel k for a
        # point at k, and pixel k spans [k, k + 1) of the sheet, hence the
        # half pixel.
        xs = np.rint((points[:, 0] - wx0) * fx - 0.5)
        ys = np.rint((points[:, 1] - wy0) * fy - 0.5)
        # Split where the path jumps more than half the sheet: that is the
        # antimeridian, not a real segment.
        # A regional sheet can magnify an ordinary segment past half its
        # width. Seam detection belongs to source longitudes, before scaling.
        jumps = np.diff(points[:, 0]) if cell_units else np.diff(xs)
        seam_span = window.source.columns if cell_units else sheet_width
        breaks = np.nonzero(np.abs(jumps) > seam_span * 0.5)[0]
        pieces = np.split(np.column_stack([xs, ys]), breaks + 1)
        for piece in pieces:
            if len(piece) < 2:
                continue
            # Three copies so a stroke that runs off one edge arrives on the
            # other; only the copy that overlaps this tile costs anything. A
            # regional window has no far edge to arrive at, so it gets one.
            wraps = ((-sheet_width, 0.0, sheet_width)
                     if (window.plan.get("window") or {}).get("whole_world", True)
                     else (0.0,))
            for shift in wraps:
                local = piece.copy()
                local[:, 0] += shift - ox
                local[:, 1] -= oy
                if (local[:, 0].max() < -margin
                        or local[:, 0].min() > window.size[0] + margin
                        or local[:, 1].max() < -margin
                        or local[:, 1].min() > window.size[1] + margin):
                    continue
                draw.line([tuple(p) for p in local], fill=colour,
                          width=stroke, joint="curve")
    return image


def coast_polylines(source: "Source", cache: Dict[str, Any],
                    plan_data: Optional[Mapping[str, Any]] = None) -> List[np.ndarray]:
    """The drawn coast in (column, row) cell units, a cell's centre at a
    whole number, traced once per sheet: where the land's smoothed sign
    crosses zero (world/coastline.py). Without ``plan_data`` it is traced on
    the world's own cells; with it, at the sheet's precision -- a lattice
    a few pixels a step over the sheet's window, read along the same
    fractal edge the sheet's fill is drawn with -- so the vector coast of a
    16K sheet is the line its pixels show."""
    parts = coast_parts(source)
    columns, rows = source.columns, source.rows
    step, c0, r0, c1, r1, cell_px = 1, 0.0, 0.0, float(columns), float(rows), 1.0
    if plan_data is not None:
        fx, fy, x0, y0 = sheet_factors(dict(plan_data))
        cell_px = float(min(fx, fy))
        width = plan_data["resolution"]["width"]
        height = plan_data["resolution"]["height"]
        if not (plan_data.get("window") or {}).get("whole_world", True):
            # A window's own cells and two round it, so a line leaving the
            # sheet runs on to its edge.
            c0, r0 = math.floor(x0) - 2.0, max(0.0, math.floor(y0) - 2.0)
            c1, r1 = math.ceil(x0 + width / fx) + 2.0, min(float(rows), math.ceil(y0 + height / fy) + 2.0)
        step = max(1, int(math.ceil(cell_px / COAST_TRACE_STEP_PX)))
        budget = COAST_TRACE_SAMPLES / max((c1 - c0) * (r1 - r0), 1.0)
        step = int(max(1, min(step, 16, math.floor(math.sqrt(budget)))))
    key = ("coast", step, c0, r0, c1, r1, round(cell_px, 3))
    if cache.get(key) is None:
        nx, ny = int(round((c1 - c0) * step)), int(round((r1 - r0) * step))
        # Lattice point i at cell c0 + i / step, as sample_continuous reads
        # pixel i of this box.
        half = 0.5 - 0.5 / step
        box = (c0 + half, r0 + half, c0 + half + nx / step, r0 + half + ny / step)
        sign = read_sign(parts.sign, box, (nx, ny), columns, cell_px) if step > 1 \
            else sample_continuous(parts.sign, box, (nx, ny)).astype(np.float32)
        sign = _crisp_sign(source, parts, sign, box, (nx, ny))
        cache[key] = [np.column_stack([c0 + line[:, 0] / step, r0 + line[:, 1] / step])
                      for line in contour_polylines(sign, 0.0)]
    return cache[key]


def _layer_coastline(window: _Window, cache: Dict[str, Any]) -> np.ndarray:
    weight = stroke_weight(window.plan["resolution"]["width"])
    colour = INK + (255,) if window.plan["base"] != "mono" else (0, 0, 0, 255)
    stroke = weight * 1.4 * cartography.style(window.plan, "coastline").get("width", 1)
    # The coast's own line, inked along the drawn coast from its distance
    # in pixels: the edge the land's fill stops at, anti-aliased, crisp at
    # any size of sheet.
    reach = np.abs(edge_distance(window.coast))
    pixels = np.zeros(window.size[::-1] + (4,), dtype=np.uint8)
    pixels[..., :3] = colour[:3]
    pixels[..., 3] = np.clip((stroke * 0.5 + 0.5 - reach) * colour[3], 0, 255).astype(np.uint8)
    image = Image.fromarray(pixels, "RGBA")
    look = cartography.line_style(window.plan, "coastline", "coast_style")
    if look == "water_lines":
        for opacity, lines in water_lines(window.source, window.plan, cache):
            image = Image.alpha_composite(image, _draw_polylines(
                window, lines, colour[:3] + (int(round(colour[3] * opacity)),),
                max(1.0, stroke * 0.7), centres=False))
    elif look == "hatched":
        image = Image.alpha_composite(image, _draw_polylines(
            window, shore_hatching(window.source, window.plan, cache),
            colour[:3] + (int(round(colour[3] * HATCH_OPACITY)),),
            max(1.0, stroke * 0.5), centres=False))
    return np.asarray(image)


#: Sheet pixels between water lines at spacing 1, per unit of stroke weight.
WATER_LINE_SPACING = 7.0
#: The first water line's strength against the coast's own ink.
WATER_LINE_OPACITY = 0.6
#: A hatched shore's ink against the coast's own.
HATCH_OPACITY = 0.6
#: The most samples a sheet's distance-from-coast field is measured on.
COAST_FIELD_SAMPLES = 6_000_000


def _coast_distance(source: "Source", plan_data: Dict[str, Any], cache: Dict[str, Any],
                    reach_px: float) -> Dict[str, Any]:
    """Each sea point's distance from the drawn coast in sheet pixels.

    Measured once per sheet on a grid at most one sample a pixel, over the
    sheet's own window and ``reach_px`` round it, so the lines a tile draws
    are the lines its neighbours draw. A whole-world sheet wraps across the
    date line; ``core`` marks the samples inside the sheet.
    """
    key = ("coast_distance", round(float(reach_px), 3))
    if key in cache:
        return cache[key]
    import cv2
    width = plan_data["resolution"]["width"]
    height = plan_data["resolution"]["height"]
    fx, fy, x0, y0 = sheet_factors(plan_data)
    step = max(1.0, math.sqrt(width * height / COAST_FIELD_SAMPLES))
    columns, rows = int(math.ceil(width / step)), int(math.ceil(height / step))
    pad = int(math.ceil(reach_px / step)) + 4
    px, py = width / columns / fx, height / rows / fy
    box = (x0 - pad * px, y0 - pad * py, x0 + (columns + pad) * px, y0 + (rows + pad) * py)
    # The drawn coast (``read_sign``), at this field's own samples: an edge
    # finer than a sample would be noise here.
    shore = read_sign(coast_parts(source).sign, box, (columns + 2 * pad, rows + 2 * pad),
                      source.columns, min(fx, fy) / step)
    land = shore > 0.0
    if land.all() or not land.any():
        distance = None
    else:
        distance = cv2.distanceTransform((~land).astype(np.uint8), cv2.DIST_L2,
                                         cv2.DIST_MASK_PRECISE).astype(np.float32)
        # Smoothed, so the lines curve instead of stepping with the samples.
        distance = cv2.GaussianBlur(distance, (0, 0), 1.0) * step
        distance = np.where(land, -1.0, distance)
    core = np.zeros(land.shape, dtype=bool)
    core[pad:pad + rows, pad:pad + columns] = True
    cache[key] = {"distance": distance, "box": box, "px": px, "py": py, "core": core,
                  "step": step, "pad": pad}
    return cache[key]


def _field_to_cells(points: np.ndarray, field: Dict[str, Any]) -> np.ndarray:
    """Distance-field sample indices (column, row) as fill-lattice cell units."""
    return np.column_stack([field["box"][0] + (points[:, 0] + 0.5) * field["px"],
                            field["box"][1] + (points[:, 1] + 0.5) * field["py"]])


def _inside_core(points: np.ndarray, core: np.ndarray) -> List[np.ndarray]:
    """The runs of a polyline (in sample indices) inside the sheet, each with
    one point either side so a run meets the next across the date line."""
    rows = np.clip(np.rint(points[:, 1]).astype(np.int64), 0, core.shape[0] - 1)
    columns = np.clip(np.rint(points[:, 0]).astype(np.int64), 0, core.shape[1] - 1)
    inside = core[rows, columns]
    pieces: List[np.ndarray] = []
    start = None
    for index, ok in enumerate(list(inside) + [False]):
        if ok and start is None:
            start = index
        elif not ok and start is not None:
            piece = points[max(start - 1, 0):min(index + 1, len(points))]
            if len(piece) >= 2:
                pieces.append(piece)
            start = None
    return pieces


def water_lines(source: "Source", plan_data: Dict[str, Any],
                cache: Dict[str, Any]) -> List[Tuple[float, List[np.ndarray]]]:
    """``(opacity, polylines)`` for each water line out from the coast, in
    fill-lattice cell units: the echoed shore of a hand-drawn chart, each line
    the same distance from the last and fainter."""
    count = int(cartography.line_style(plan_data, "coastline", "lines"))
    spacing = float(cartography.line_style(plan_data, "coastline", "spacing"))
    fade = float(cartography.line_style(plan_data, "coastline", "fade"))
    gap = stroke_weight(plan_data["resolution"]["width"]) * WATER_LINE_SPACING * spacing
    key = ("water_lines", count, round(gap, 3), fade)
    if key in cache:
        return cache[key]
    field = _coast_distance(source, plan_data, cache, gap * (count + 1))
    out: List[Tuple[float, List[np.ndarray]]] = []
    distance = field["distance"]
    if distance is not None:
        for k in range(1, count + 1):
            lines = []
            for points in contour_polylines(distance, gap * k):
                for piece in _inside_core(points, field["core"]):
                    lines.append(_field_to_cells(piece, field))
            out.append((WATER_LINE_OPACITY * fade ** (k - 1), lines))
    cache[key] = out
    return out


def shore_hatching(source: "Source", plan_data: Dict[str, Any],
                   cache: Dict[str, Any]) -> List[np.ndarray]:
    """Short level strokes ruled across the sea along every coast, in
    fill-lattice cell units: the engraver's hatched shore. Each stroke ends at
    its own distance out, so the band's outer edge is ragged like a hand's."""
    count = int(cartography.line_style(plan_data, "coastline", "lines"))
    spacing = float(cartography.line_style(plan_data, "coastline", "spacing"))
    weight = stroke_weight(plan_data["resolution"]["width"])
    depth = weight * WATER_LINE_SPACING * spacing * count * 0.5
    ruling = max(2.5, weight * 3.0 * spacing)
    key = ("hatching", round(depth, 3), round(ruling, 3))
    if key in cache:
        return cache[key]
    field = _coast_distance(source, plan_data, cache, depth)
    distance = field["distance"]
    out: List[np.ndarray] = []
    if distance is not None:
        pad, step = field["pad"], field["step"]
        height = plan_data["resolution"]["height"]
        y = ruling * 0.5
        while y < height:
            row = int(pad + y / step)
            # A fixed hash of the ruling's own place, so a re-render draws
            # the same edge.
            jitter = 0.55 + 0.45 * ((math.sin(y * 12.9898 + 4.1414) * 43758.5453) % 1.0)
            band = (distance[row] > 0.0) & (distance[row] < depth * jitter)
            band &= field["core"][row]
            edges = np.flatnonzero(np.diff(np.concatenate([[0], band.astype(np.int8), [0]])))
            for start, stop in zip(edges[0::2], edges[1::2]):
                if stop - start < 2:
                    continue
                points = np.array([[start, row], [stop - 1, row]], dtype=np.float64)
                out.append(_field_to_cells(points, field))
            y += ruling
    cache[key] = out
    return out


def _split_on_mask(points: np.ndarray, keep: np.ndarray) -> List[np.ndarray]:
    """Break a contour wherever it leaves the region it is allowed to be in."""
    rows = np.clip(np.rint(points[:, 1]).astype(np.int64), 0, keep.shape[0] - 1)
    columns = np.rint(points[:, 0]).astype(np.int64) % keep.shape[1]
    allowed = keep[rows, columns]
    pieces: List[np.ndarray] = []
    start = None
    for index, ok in enumerate(allowed):
        if ok and start is None:
            start = index
        elif not ok and start is not None:
            if index - start >= 2:
                pieces.append(points[start:index])
            start = None
    if start is not None and len(allowed) - start >= 2:
        pieces.append(points[start:])
    return pieces


def realm_border_polylines(source: "Source", cache: Dict[str, Any]) -> List[Tuple[int, np.ndarray]]:
    """``(realm, polyline)`` for every stretch of each realm's frontier over
    land, in (column, row) cell units, traced once per sheet. A frontier
    between two realms comes once from each side."""
    pieces = cache.get("realm_borders")
    if pieces is None:
        from .render import _chaikin

        realm = np.asarray(source.realm, dtype=np.int64)
        land = land_heights(source) > 0.0
        # A realm's outline runs partly along its coast, and a coast is not a
        # border — drawing it there claims a frontier between a country and
        # the sea. Only the stretches with land and a different realm on the
        # far side survive.
        interior = land.copy()
        for shift, axis in ((1, 0), (-1, 0), (1, 1), (-1, 1)):
            interior &= np.roll(land, shift, axis=axis)
        pieces = []
        for identifier in np.unique(realm[land]):
            if identifier < 0:
                continue
            mask = (realm == identifier) & land
            if mask.sum() < 4:
                continue
            for segment in contour_polylines(mask.astype(float), 0.5):
                for piece in _split_on_mask(segment, interior):
                    if len(piece) < 4:
                        continue
                    # Marching squares on a two-class field steps between cell
                    # centres. Chaikin rounds the staircase without moving the
                    # line more than half a cell, which is the same tolerance
                    # the boundary itself carries.
                    pieces.append((int(identifier), _chaikin(piece, rounds=2)))
        cache["realm_borders"] = pieces
    return pieces


def border_polylines(source: "Source", cache: Dict[str, Any]) -> List[np.ndarray]:
    """Realm frontiers over land in (column, row) cell units, traced once per sheet."""
    polylines = cache.get("borders")
    if polylines is None:
        polylines = [line for _, line in realm_border_polylines(source, cache)]
        cache["borders"] = polylines
    return polylines


def frontier_polylines(source: "Source", cache: Dict[str, Any]) -> List[np.ndarray]:
    """Each frontier once, from the side of the realm with the lower ID.

    A solid line drawn twice over itself is the same line; a dashed one is
    not, because the two sides start their dashes in different places and
    together read as solid. A frontier with unclaimed land keeps its one side.
    """
    polylines = cache.get("frontiers")
    if polylines is None:
        realm = np.asarray(source.realm, dtype=np.int64)
        rows, columns = realm.shape
        polylines = []
        for identifier, line in realm_border_polylines(source, cache):
            # The realm across the line: the nearest of the four cells round
            # each point that is not this realm.
            base_x, base_y = np.floor(line[:, 0]), np.floor(line[:, 1])
            best = np.full(len(line), np.inf)
            other = np.full(len(line), -1, dtype=np.int64)
            for dx in (0, 1):
                for dy in (0, 1):
                    cx, cy = base_x + dx, base_y + dy
                    found = realm[np.clip(cy, 0, rows - 1).astype(np.int64),
                                  cx.astype(np.int64) % columns]
                    near = np.hypot(line[:, 0] - cx, line[:, 1] - cy)
                    take = (found != identifier) & (near < best)
                    best = np.where(take, near, best)
                    other = np.where(take, found, other)
            keep = (other > identifier) | (other < 0)
            polylines.extend(_split_runs(line, keep))
        cache["frontiers"] = polylines
    return polylines


def _split_runs(points: np.ndarray, keep: np.ndarray) -> List[np.ndarray]:
    """The runs of ``points`` where ``keep`` holds, two points or longer."""
    pieces: List[np.ndarray] = []
    start = None
    for index, ok in enumerate(list(keep) + [False]):
        if ok and start is None:
            start = index
        elif not ok and start is not None:
            if index - start >= 2:
                pieces.append(points[start:index])
            start = None
    return pieces


#: Dash patterns in units of the border's stroke: on, off, on, off...
BORDER_DASHES = {
    "dashed": (5.0, 3.0),
    "dash_dot": (5.0, 2.2, 0.9, 2.2),
}
#: Dots a dotted border spaces apart, centre to centre, in strokes.
BORDER_DOT_GAP = 2.6


def _sheet_lengths(points: np.ndarray, fx: float, fy: float, columns: int) -> np.ndarray:
    """Each segment's length in sheet pixels; a date-line jump counts as none."""
    dx = np.diff(points[:, 0])
    dy = np.diff(points[:, 1])
    lengths = np.hypot(dx * fx, dy * fy)
    lengths[np.abs(dx) > columns * 0.5] = 0.0
    return lengths


def dash_polylines(polylines: Iterable[np.ndarray], pattern: Sequence[float], fx: float,
                   fy: float, columns: int) -> List[np.ndarray]:
    """Cut each polyline into the "on" stretches of ``pattern`` (sheet pixels).

    Cut once per sheet in cell units, so every tile draws the same dashes."""
    period = float(sum(pattern))
    out: List[np.ndarray] = []
    for points in polylines:
        points = np.asarray(points, dtype=np.float64)
        if len(points) < 2:
            continue
        along = np.concatenate([[0.0], np.cumsum(_sheet_lengths(points, fx, fy, columns))])
        total = along[-1]
        start = 0.0
        while start < total:
            offset = start
            for index, length in enumerate(pattern):
                low, high = offset, min(offset + length, total)
                offset += length
                if index % 2 or high <= low:
                    continue
                inner = (along > low) & (along < high)
                xs = np.concatenate([[np.interp(low, along, points[:, 0])], points[inner, 0],
                                     [np.interp(high, along, points[:, 0])]])
                ys = np.concatenate([[np.interp(low, along, points[:, 1])], points[inner, 1],
                                     [np.interp(high, along, points[:, 1])]])
                out.append(np.column_stack([xs, ys]))
            start += period
    return out


def dot_points(polylines: Iterable[np.ndarray], gap: float, fx: float, fy: float,
               columns: int) -> np.ndarray:
    """Points every ``gap`` sheet pixels along each polyline, in cell units."""
    out = []
    for points in polylines:
        points = np.asarray(points, dtype=np.float64)
        if len(points) < 2:
            continue
        along = np.concatenate([[0.0], np.cumsum(_sheet_lengths(points, fx, fy, columns))])
        marks = np.arange(gap * 0.5, along[-1], gap)
        if len(marks):
            out.append(np.column_stack([np.interp(marks, along, points[:, 0]),
                                        np.interp(marks, along, points[:, 1])]))
    return np.concatenate(out) if out else np.zeros((0, 2))


def offset_polylines(polylines: Iterable[np.ndarray], distance: float, fx: float,
                     fy: float) -> List[np.ndarray]:
    """Each polyline moved ``distance`` sheet pixels to its left (negative:
    right), along its own smoothed normals, for a double line."""
    out = []
    for points in polylines:
        points = np.asarray(points, dtype=np.float64)
        if len(points) < 2:
            continue
        sheet = points * (fx, fy)
        tangent = np.gradient(sheet, axis=0)
        norm = np.maximum(np.hypot(tangent[:, 0], tangent[:, 1]), 1e-9)
        normal = np.column_stack([-tangent[:, 1], tangent[:, 0]]) / norm[:, None]
        out.append((sheet + normal * distance) / (fx, fy))
    return out


def _draw_dots(window: _Window, points: np.ndarray, colour: Tuple[int, int, int, int],
               radius: float) -> Image.Image:
    """Round dots at points in cell units on the grid's own lattice."""
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    if not len(points):
        return image
    draw = ImageDraw.Draw(image, "RGBA")
    fx, fy, wx0, wy0 = sheet_factors(window.plan)
    xs = (points[:, 0] - wx0 + CELL_CENTRE) * fx - 0.5 - window.origin[0]
    ys = (points[:, 1] - wy0 + CELL_CENTRE) * fy - 0.5 - window.origin[1]
    sheet_width = window.plan["resolution"]["width"]
    wraps = ((-sheet_width, 0.0, sheet_width)
             if (window.plan.get("window") or {}).get("whole_world", True) else (0.0,))
    for shift in wraps:
        x = xs + shift
        seen = ((x > -radius - 2) & (x < window.size[0] + radius + 2)
                & (ys > -radius - 2) & (ys < window.size[1] + radius + 2))
        for cx, cy in zip(x[seen], ys[seen]):
            draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=colour)
    return image


def _realm_tint(identifier: int, author=None, palette=None) -> Tuple[int, int, int]:
    """A realm's edge colour: the author's per-nation colour if set, else the
    chosen realm palette, else a deeper wash hue."""
    from .styles import parse_colour
    chosen = parse_colour((author or {}).get(int(identifier))) if author else None
    if chosen is not None:
        return chosen
    if palette:
        return tuple(palette[int(identifier) % len(palette)])
    import colorsys
    tint = colorsys.hsv_to_rgb((int(identifier) * .61803398875) % 1, .62, .78)
    return tuple(int(round(value * 255)) for value in tint)


def _tint_bands(window: _Window, cache: Dict[str, Any], band_px: float,
                opacity: float) -> Image.Image:
    """A band of each realm's own colour along the inside of its border,
    strongest at the line: three nested strokes over the frontier, kept to the
    realm's own ground."""
    from .colour_ramps import realm_palette_colours
    from .nations import author_colours
    world_dir = getattr(window.source, "world_dir", None)
    author = author_colours(world_dir) if world_dir else {}
    pal_id = (window.plan.get("appearance") or {}).get("realm_palette")
    palette = realm_palette_colours(world_dir, pal_id) if world_dir else None
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    realm = window.realm
    land = window.land
    present = set(np.unique(realm[land]).tolist())
    lines_of: Dict[int, List[np.ndarray]] = {}
    for identifier, line in realm_border_polylines(window.source, cache):
        if identifier in present:
            lines_of.setdefault(identifier, []).append(line)
    for identifier, lines in lines_of.items():
        strength = np.zeros(window.size[::-1], dtype=np.float32)
        for share in (1.0, 0.62, 0.3):
            stroke = _draw_polylines(window, lines, (255, 255, 255, 255), band_px * 2 * share)
            strength += np.asarray(stroke)[..., 3].astype(np.float32) / 255.0
        alpha = np.clip(strength / 3.0 * opacity, 0.0, 1.0) * ((realm == identifier) & land)
        if not alpha.any():
            continue
        layer = np.zeros(window.size[::-1] + (4,), dtype=np.uint8)
        layer[..., :3] = _realm_tint(identifier, author, palette)
        layer[..., 3] = np.rint(alpha * 255).astype(np.uint8)
        image = Image.alpha_composite(image, Image.fromarray(layer, "RGBA"))
    return image


def _layer_borders(window: _Window, cache: Dict[str, Any]) -> np.ndarray:
    weight = stroke_weight(window.plan["resolution"]["width"])
    stroke = weight * 1.2 * cartography.style(window.plan, "borders").get("width", 1)
    dash = cartography.line_style(window.plan, "borders", "dash")
    tint = float(cartography.line_style(window.plan, "borders", "tint"))
    if dash == "solid" and not tint:
        # Today's line, drawn exactly as it always was.
        image = _draw_polylines(window, border_polylines(window.source, cache),
                                (168, 74, 62, 220), stroke)
        return np.asarray(image)
    # The chosen colour goes on the line here when a tint band is drawn, which
    # finish_layer then leaves in its realms' own colours.
    colour = cartography.color(window.plan, "borders", (168, 74, 62, 220))
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    if tint:
        image = _tint_bands(window, cache, weight * 10.0 * tint,
                            float(cartography.line_style(window.plan, "borders", "tint_opacity")))
    fx, fy, _, _ = sheet_factors(window.plan)
    columns = window.source.columns
    if dash == "solid":
        lines = border_polylines(window.source, cache)
        image = Image.alpha_composite(image, _draw_polylines(window, lines, colour, stroke))
    elif dash == "dotted":
        key = ("border_dots", round(stroke, 3))
        if key not in cache:
            cache[key] = dot_points(frontier_polylines(window.source, cache),
                                    max(3.0, stroke * BORDER_DOT_GAP), fx, fy, columns)
        image = Image.alpha_composite(image, _draw_dots(window, cache[key], colour,
                                                        max(0.9, stroke * 0.6)))
    elif dash == "double":
        key = ("border_double", round(stroke, 3))
        if key not in cache:
            frontiers = frontier_polylines(window.source, cache)
            gap = max(1.5, stroke * 1.1)
            cache[key] = (offset_polylines(frontiers, gap, fx, fy)
                          + offset_polylines(frontiers, -gap, fx, fy))
        image = Image.alpha_composite(image, _draw_polylines(window, cache[key], colour,
                                                             max(1.0, stroke * 0.6)))
    else:
        key = ("border_dashes", dash, round(stroke, 3))
        if key not in cache:
            pattern = [max(1.0, stroke * part) for part in BORDER_DASHES[dash]]
            cache[key] = dash_polylines(frontier_polylines(window.source, cache), pattern,
                                        fx, fy, columns)
        image = Image.alpha_composite(image, _draw_polylines(window, cache[key], colour, stroke))
    return np.asarray(image)


def _river_raster(window: _Window) -> np.ndarray:
    """Rivers drawn from the saved drainage field, for worlds with no graph.

    Drainage area is a continuous field, so interpolating it is legitimate and
    the channel it traces curves through cells rather than stepping around
    them. The threshold is the same one the simulation used to call a cell a
    river, so the network drawn here is the network the model found — only its
    edges are finer than the cells it was found on.
    """
    cfg = window.source.cfg
    threshold = float(getattr(cfg, "river_threshold_km2", 20000.0) or 20000.0)
    drainage = np.maximum(
        sample_continuous(window.source.drainage, window.box, window.size), 1.0)
    reach = np.log10(drainage) - math.log10(max(threshold, 1.0))
    # A cell the simulation itself marked as river keeps the network connected
    # where interpolation alone would pinch it off at a headwater.
    marked = sample_mask(window.source.is_river, window.box, window.size)
    wet = (reach >= 0.0) | marked
    wet &= window.land
    strength = np.clip(reach / 2.2, 0.0, 1.0)
    rgb = np.zeros(window.size[::-1] + (3,), dtype=np.float64)
    rgb[...] = np.array(water_inks(window.plan.get("map_style"), window.plan)["river"], dtype=np.float64)
    alpha = np.where(wet, np.clip(0.55 + 0.45 * strength, 0.0, 1.0), 0.0)
    factor = cartography.style(window.plan, "rivers").get("width", 1)
    radius = int(round(abs(factor - 1) * stroke_weight(window.plan["resolution"]["width"])))
    if radius:
        from PIL import ImageFilter
        mask = Image.fromarray(np.rint(alpha * 255).astype(np.uint8))
        operation = ImageFilter.MaxFilter if factor > 1 else ImageFilter.MinFilter
        alpha = np.asarray(mask.filter(operation(radius * 2 + 1)), dtype=float) / 255
        alpha *= window.land
    return _rgba(rgb, alpha)


def trace_channels(source: Source) -> List[Dict[str, Any]]:
    """Channel paths traced cell by cell down the saved channel receivers.

    The hydrology graph records only each reach's two endpoints, so a reach
    that wandered through ten cells comes back as one straight line. At a
    preview size that hardly shows; at 8K it turns a river system into a
    starburst of needles, which is both ugly and wrong about where the water
    went.

    ``channel_receiver`` is the one course each cell's river takes, the one
    the rivers are drawn, measured and named on, so walking it recovers the
    real path at cell resolution (the split flow's first receiver is beside
    the channel on almost half of river cells). Each chain runs from
    a headwater to wherever it meets water already drawn, so every channel is
    inked exactly once and confluences join rather than overlap.
    """
    receiver = source.flow_receiver
    if receiver is None:
        return []
    rows, columns = source.elevation.shape
    land = land_heights(source) > 0.0
    # A river cell inside a lake is the lake's own routing, not a channel. The
    # relief renderer excludes them for the same reason: inking a stream across
    # open water draws a river on top of the body it flows into.
    standing = (np.asarray(source.lake, dtype=bool)
                | np.asarray(source.salt_pan, dtype=bool))
    river = np.asarray(source.is_river, dtype=bool) & land & ~standing
    if not river.any():
        return []

    flat_receiver = np.asarray(receiver, dtype=np.int64).reshape(-1)
    flat_river = river.reshape(-1)
    flat_drainage = np.asarray(source.drainage, dtype=np.float64).reshape(-1)
    # A braided reach (world/hydrology.py) is drawn as threads between bars
    # on an illustrated sheet; its cells are flagged along the chain.
    from .hydrology import CHANNEL_MORPHOLOGY_IDS
    flat_braided = flat_river & (np.asarray(
        getattr(source, "channel_morphology", np.zeros(river.shape)),
        dtype=np.int64).reshape(-1) == CHANNEL_MORPHOLOGY_IDS["braided"])
    total = flat_river.size

    indegree = np.zeros(total, dtype=np.int32)
    sources = np.nonzero(flat_river)[0]
    targets = flat_receiver[sources]
    valid = (targets >= 0) & (targets < total)
    np.add.at(indegree, targets[valid], 1)

    visited = np.zeros(total, dtype=bool)
    chains: List[Dict[str, Any]] = []

    def walk(start: int) -> None:
        cell = start
        path: List[Tuple[float, float]] = []
        flows: List[float] = []
        braided: List[bool] = []
        while True:
            path.append((float(cell % columns), float(cell // columns)))
            flows.append(flat_drainage[cell])
            braided.append(bool(flat_braided[cell]))
            visited[cell] = True
            nxt = int(flat_receiver[cell])
            if nxt < 0 or nxt >= total:
                break
            if not flat_river[nxt]:
                # One step past the last river cell so the channel reaches the
                # water it drains into rather than stopping a cell short.
                path.append((float(nxt % columns), float(nxt // columns)))
                flows.append(flat_drainage[nxt])
                braided.append(False)
                break
            if visited[nxt]:
                path.append((float(nxt % columns), float(nxt // columns)))
                flows.append(flat_drainage[nxt])
                braided.append(bool(flat_braided[nxt]))
                break
            cell = nxt
        if len(path) >= 2:
            chains.append({"points": np.asarray(path, dtype=np.float64),
                           "drainage": np.asarray(flows, dtype=np.float64),
                           "braided": np.asarray(braided, dtype=bool)})

    headwaters = np.nonzero(flat_river & (indegree == 0))[0]
    for cell in headwaters:
        walk(int(cell))
    # Anything left is inside a routing loop; it is still real water, so it is
    # drawn rather than dropped.
    for cell in np.nonzero(flat_river & ~visited)[0]:
        walk(int(cell))
    return chains


def visible_channels(chains: Sequence[Dict[str, Any]], pixels_per_cell: float
                     ) -> Tuple[List[Dict[str, Any]], int]:
    """Thin the network to what a sheet of this density can show.

    Every headwater rill inked onto a 2K sheet is not a river network, it is a
    blue wash: the strokes are wider than the land between them. The cut moves
    with resolution, so a 16K sheet keeps everything and a preview keeps the
    trunks. The number dropped is returned, because a map that quietly omits
    nine tenths of its rivers is making a claim about the planet.
    """
    chains = list(chains or [])
    if len(chains) < 24:
        return chains, 0
    percentile = float(np.clip(
        76.0 - 24.0 * math.log2(max(pixels_per_cell, 0.05)), 0.0, 90.0))
    if percentile <= 0.0:
        return chains, 0
    peak = np.asarray([float(chain["drainage"].max()) for chain in chains])
    cutoff = float(np.percentile(peak, percentile))
    kept = [chain for chain, flow in zip(chains, peak) if flow >= cutoff]
    return kept, len(chains) - len(kept)


def _channel_runs(chain: Dict[str, Any], threshold_km2: float, weight: float
                  ) -> List[Tuple[int, np.ndarray]]:
    """Split a chain where its drawn width changes, so rivers taper."""
    from .render import _chaikin

    strength = np.clip(
        (np.log10(np.maximum(chain["drainage"], 1.0))
         - math.log10(max(threshold_km2, 1.0))) / 2.2, 0.06, 1.0)
    widths = np.maximum(1, np.rint(weight * (0.55 + 3.0 * strength)).astype(int))
    points = chain["points"]
    runs: List[Tuple[int, np.ndarray]] = []
    start = 0
    for index in range(1, len(widths) + 1):
        if index == len(widths) or widths[index] != widths[start]:
            # Overlap by one vertex so consecutive runs meet without a gap.
            piece = points[start:min(index + 1, len(points))]
            if len(piece) >= 2:
                runs.append((int(widths[start]),
                             _chaikin(piece, rounds=2) if len(piece) >= 3 else piece))
            start = index
    return runs


def _drawn_channels(source: "Source", plan_data: Dict[str, Any],
                    cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The channels a sheet of this density draws, traced once per sheet."""
    chains = cache.get("drawn_channels")
    if chains is None:
        # Pixels per source cell, which on a regional sheet is far more than
        # the whole-world figure -- and is why a window used to arrive with
        # every river thinned away as too small to draw.
        chains, _dropped = visible_channels(
            trace_channels(source), sheet_factors(plan_data)[0])
        cache["drawn_channels"] = chains
    return chains


def river_buckets(source: "Source", plan_data: Dict[str, Any],
                  cache: Dict[str, Any]) -> Dict[float, List[np.ndarray]]:
    """River runs in cell units, grouped by their stroke width in sheet pixels."""
    buckets = cache.get("river_buckets")
    if buckets is None:
        chains = _drawn_channels(source, plan_data, cache)
        weight = (stroke_weight(plan_data["resolution"]["width"])
                  * cartography.style(plan_data, "rivers").get("width", 1)
                  * map_print_looks.river_profile(plan_data)[0])
        threshold = float(getattr(
            source.cfg, "river_threshold_km2", 20000.0) or 20000.0)
        buckets = {}
        for chain in chains:
            for width_px, piece in _channel_runs(chain, threshold, weight):
                buckets.setdefault(width_px, []).append(piece)
        cache["river_buckets"] = buckets
    return buckets


def braid_runs(source: "Source", plan_data: Dict[str, Any],
               cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The braided stretches of the drawn rivers (world/hydrology.py), in cell
    units: ``{"width", "corridor", "threads", "thread_width"}`` per stretch,
    widths in sheet pixels."""
    runs = cache.get("braid_runs")
    if runs is not None:
        return runs
    from .render import _chaikin

    runs = []
    weight = stroke_weight(plan_data["resolution"]["width"]) * cartography.style(plan_data, "rivers").get("width", 1)
    threshold = float(getattr(source.cfg, "river_threshold_km2", 20000.0) or 20000.0)
    fx, fy, x0, y0 = sheet_factors(plan_data)
    for chain in _drawn_channels(source, plan_data, cache):
        flags = chain.get("braided")
        if flags is None or not flags.any():
            continue
        strength = np.clip(
            (np.log10(np.maximum(chain["drainage"], 1.0))
             - math.log10(max(threshold, 1.0))) / 2.2, 0.06, 1.0)
        widths = weight * (0.55 + 3.0 * strength)
        edges = np.diff(np.concatenate([[0], flags.astype(np.int8), [0]]))
        for start, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
            # One cell either side, so the stretch meets the single channel.
            a, b = max(start - 1, 0), min(stop + 1, len(flags))
            points = chain["points"][a:b]
            if len(points) < 2 or np.any(np.abs(np.diff(points[:, 0])) > source.columns * 0.5):
                continue
            corridor = _chaikin(points, rounds=2) if len(points) >= 3 else points
            width = float(widths[a:b].max())
            px = np.column_stack([(corridor[:, 0] - x0) * fx, (corridor[:, 1] - y0) * fy])
            seed = (int(source.seed) * 1_000_003 + int(points[0, 1]) * source.columns
                    + int(points[0, 0])) & 0x7FFFFFFF
            threads = [np.column_stack([t[:, 0] / fx + x0, t[:, 1] / fy + y0])
                       for t in map_illustration.braid_threads(px, width, seed)]
            runs.append({"width": width * map_illustration.BRAID_CORRIDOR, "corridor": corridor,
                         "threads": threads, "thread_width": max(1.0, width * map_illustration.BRAID_THREAD_SHARE)})
    cache["braid_runs"] = runs
    return runs


def _layer_rivers(window: _Window, cache: Dict[str, Any]) -> np.ndarray:
    buckets = river_buckets(window.source, window.plan, cache)
    if not buckets:
        return _river_raster(window)

    weight = stroke_weight(window.plan["resolution"]["width"])
    # Two passes over the whole network, not two images per channel: a world
    # carries thousands of them, and allocating a tile-sized RGBA buffer for
    # each turns a one-second layer into a several-minute one. Casings first
    # so a tributary's bank does not cut across the trunk it joins.
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    casing = max(1, int(round(weight)))
    inks = water_inks(window.plan.get("map_style"), window.plan)
    # A print look may draw its rivers uncased (world/map_print_looks.py).
    cased = map_print_looks.river_profile(window.plan)[1]
    for stroke in (sorted(buckets) if cased else ()):
        image = Image.alpha_composite(image, _draw_polylines(
            window, buckets[stroke], inks["river_casing"] + (190,), stroke + casing))
    for stroke in sorted(buckets):
        image = Image.alpha_composite(image, _draw_polylines(
            window, buckets[stroke], inks["river"] + (255,), stroke))
    if map_illustration.illustrated_sheet(window.plan):
        # A braided reach: bare gravel between its banks, and the river in
        # threads that part and rejoin across it round the bars.
        gravel = tuple(int(v) for v in map_illustration.look_colours(window.plan)["gravel_bar"])
        for run in braid_runs(window.source, window.plan, cache):
            image = Image.alpha_composite(image, _draw_polylines(
                window, [run["corridor"]], inks["river_casing"] + (190,), run["width"] + casing))
            image = Image.alpha_composite(image, _draw_polylines(
                window, [run["corridor"]], gravel + (255,), run["width"]))
            image = Image.alpha_composite(image, _draw_polylines(
                window, run["threads"], inks["river"] + (255,), run["thread_width"]))
    return np.asarray(image)


#: Settlement groups, their name-registry prefix and their label rank. The
#: prefix and the 1-based position in the summary's own list are how a name is
#: joined to a place everywhere in CartoVox; a cell index will not find one.
#: A town this many people strong is lettered a size up from the rest.
LARGE_TOWN_PEOPLE = 15000

SETTLEMENT_GROUPS = (
    ("cradles", "C", 0),
    ("secondary_centres", "s", 1),
    ("towns", "t", 2),
)


def _label_records(source: Source, town_limit: Optional[int] = None,
                   inside: Optional[Callable[[float, float], bool]] = None
                   ) -> Tuple[List[Dict[str, Any]], int]:
    """Named places with a position, and how many towns were left off.

    Only places whose row and column the summary actually records are drawn: a
    label at a guessed position is worse than an absent one. A world can carry
    four hundred towns, which is more than any sheet can letter legibly, so the
    minor ones are ranked by suitability and the number dropped is returned
    rather than quietly swallowed.
    """
    records: List[Dict[str, Any]] = []
    summary = source.summary
    names = summary.get("names") or {}
    cities = names.get("cities") if isinstance(names.get("cities"), dict) else {}
    dropped = 0

    from .nations import settlement_roles
    roles = settlement_roles(names)
    for group, prefix, default_rank in SETTLEMENT_GROUPS:
        rows = list(summary.get(group) or [])
        # Number first, then trim: a town's identity is its position in the
        # full list, so ranking before numbering would rename every town.
        numbered = [(f"{prefix}{index}", entry)
                    for index, entry in enumerate(rows, start=1)]
        if group == "towns" and inside is not None:
            # A regional sheet's room goes to the towns it shows.
            numbered = [(feature_id, entry) for feature_id, entry in numbered
                        if "row" in entry and "col" in entry and inside(*site_cell(entry))]
        if group == "towns" and town_limit is not None and len(numbered) > town_limit:
            # The larger towns first, by their people where the world has
            # sized them (world/settlement_population.py).
            numbered.sort(key=lambda item: (float(item[1].get("population") or 0.0), float(
                item[1].get("suitability") or 0.0)), reverse=True)
            keep = numbered[:town_limit] + [item for item in numbered[town_limit:]
                                             if roles.get(item[0], "Town") != "Town"]
            dropped = len(numbered) - len(keep)
            numbered = keep
        for feature_id, entry in numbered:
            if "row" not in entry or "col" not in entry:
                continue
            name = cities.get(feature_id) or entry.get("name")
            if not name:
                continue
            # Where the place stands in its cell: on its river's bank or its shore.
            row, column = site_cell(entry)
            tier = roles.get(feature_id, ("Capital", "City", "Town")[default_rank])
            rank = {"Capital": 0, "City": 1, "Town": 2}[tier]
            records.append({
                "id": feature_id, "name": str(name), "row": row,
                "column": column, "rank": rank,
                "port": bool(entry.get("port")),
                "suitability": float(entry.get("suitability") or 0),
                "population": int(entry.get("population") or 0),
            })

    for key, rank in (("ocean_sites", 1), ("water_sites", 1), ("lake_sites", 2)):
        for index, entry in enumerate(names.get(key) or [], start=1):
            if "row" not in entry or "col" not in entry:
                continue
            name = entry.get("name")
            if not name:
                continue
            records.append({
                "id": f"{key}:{index}", "name": str(name), "row": float(entry["row"]),
                "column": float(entry["col"]), "rank": rank, "water": True,
            })
    return records, dropped


def label_town_limit(width: int, density: str = "balanced") -> int:
    """How many minor towns a sheet of this width can letter legibly."""
    divisor = {"spacious": 58, "balanced": 40, "detailed": 28}.get(density)
    if divisor is None:
        raise ValueError("invalid label density")
    return max(16 if density == "spacious" else 24, int(width) // divisor)


def _font_for(cache: Dict[str, Any], size: int, face: str = "serif"):
    from .atlas import _font
    from . import author_fonts
    fonts = cache.setdefault("fonts", {})
    key = (max(int(size), 8), face)
    if key not in fonts:
        if author_fonts.is_author_font(face):
            path = author_fonts.font_path(face)
            if path:
                try:
                    from PIL import ImageFont
                    fonts[key] = ImageFont.truetype(path, key[0])
                    return fonts[key]
                except Exception:
                    pass
            fonts[key] = _font(key[0], "body")
            return fonts[key]
        # A face may carry a weight, ``display@800`` (world/atlas.py ``_font``).
        base, _, weight = str(face).partition("@")
        from .map_name_style import FACES
        style = FACES.get(base, "body")
        fonts[key] = _font(key[0], f"{style}@{weight}" if weight else style)
    return fonts[key]


def place_labels(records: Sequence[Dict[str, Any]], cache: Dict[str, Any],
                 *, columns: int, rows: int, sheet_width: int, sheet_height: int, label_scale: float = 1,
                 font_face: str = "serif", halo_width: float = 1, density: str = "balanced",
                 window_cells: Optional[Sequence[float]] = None,
                 marks: Optional[Mapping[str, Tuple[float, float, float, float, float]]] = None,
                 turns: Optional[Mapping[str, Tuple[float, float]]] = None
                 ) -> Tuple[List[Dict[str, Any]], int]:
    """Lay labels out once with hierarchy-aware, multi-position collision solving.

    Placement must happen for the whole sheet rather than per tile: two tiles
    solving the problem independently would each keep a different label from a
    colliding pair, and the join would show one name twice and another not at
    all. Important places are placed first, so what falls out is always the
    least important of a clash.

    ``marks`` gives, by place id, a drawn place's picture: its column and
    row, and how far it reaches from that point (half its width, above,
    below; ``cartography.painted_label_marks``). A name is set beside its own
    picture rather than over it, and over no other.

    ``turns`` gives, by place id, the way inland from a coastal place as a
    unit vector on the sheet: the name is written along it, starting at the
    place, as a portolan letters its coast (world/map_print_looks.py
    ``coast_turns``). A name an author turned (``label_edit["angle"]``,
    degrees anticlockwise) is set at that angle. A turned name's ``angle`` is
    recorded and its box is the box round the turned lettering.
    """
    # A regional sheet places its labels against its own window; without the
    # offset every name would be laid out for a world that is not on the page.
    wx0, wy0, wx1, wy1 = (window_cells if window_cells
                          else (0.0, 0.0, float(columns), float(rows)))
    # Only a sheet as wide as the world meets itself at its edges. A regional
    # one letters the places inside it, never a copy of one from beyond its
    # west edge shifted by the sheet's width into its middle.
    wraps = float(wx1 - wx0) >= columns - 1e-6
    shifts = (-sheet_width, 0.0, sheet_width) if wraps else (0.0,)
    centre_column = (wx0 + wx1) / 2
    fx = sheet_width / max(float(wx1 - wx0), 1e-9)
    fy = sheet_height / max(float(wy1 - wy0), 1e-9)
    base_size = max(9.0, sheet_width / 150.0) * label_scale
    measure = ImageDraw.Draw(Image.new("RGBA", (8, 8)))

    if density not in {"spacious", "balanced", "detailed"}:
        raise ValueError("invalid label density")
    rank_for = {"primary": 0, "secondary": 1, "supporting": 2}
    def hierarchy(item):
        edit = item.get("label_edit", {})
        return edit.get("priority") or ("primary" if int(item.get("rank", 2)) == 0
                                        else "secondary" if int(item.get("rank", 2)) == 1 else "supporting")
    # Within a rank the larger places claim their room first, so a crowded
    # sheet drops its hamlets rather than whichever towns sort last by name.
    ordered = sorted(records, key=lambda item: (
        rank_for[hierarchy(item)], 0 if item.get("label_edit") else 1,
        0 if item.get("water") else 1, -int(item.get("population") or 0),
        str(item.get("name", ""))))

    placed: List[Dict[str, Any]] = []
    boxes: List[Tuple[float, float, float, float]] = []
    dropped = 0
    padding_scale = {"spacious": 1.45, "balanced": 1.0, "detailed": .7}[density]
    directions = ("ne", "se", "nw", "sw", "e", "w", "n", "s")

    # A place's row and column name its cell; it stands at the cell's centre,
    # where the fills under it put that cell.
    wx0, wy0 = wx0 - CELL_CENTRE, wy0 - CELL_CENTRE
    for column, row, half, above, below in (marks or {}).values():
        x, y = (column - wx0) * fx, (row - wy0) * fy
        boxes.append((x - half, y - above, x + half, y + below))

    def overlaps(box):
        for other in boxes:
            # Compare across the seam too: a label near 180 degrees overlaps
            # things at -180 degrees, which are the same point on the globe.
            for shift in shifts:
                if (box[0] + shift < other[2] and box[2] + shift > other[0]
                        and box[1] < other[3] and box[3] > other[1]):
                    return True
        return False

    for record in ordered:
        edit = record.get("label_edit", {})
        role = hierarchy(record)
        rank = rank_for[role]
        # `_font_for` has an eight-pixel readability floor; retain that exact
        # size in placement diagnostics and SVG instead of recording the
        # smaller pre-clamp request while rendering a larger font.
        size = max(8, int(base_size * (1.0 if rank == 0 else 0.78 if rank == 1
                                       else 0.7 if int(record.get("population") or 0) >= LARGE_TOWN_PEOPLE
                                       else 0.62)
                          * edit.get("size", 1)))
        face = edit.get("font", font_face)
        font = _font_for(cache, size, face)
        column = record["column"]
        if not wraps:
            column += round((centre_column - column) / columns) * columns
        x = (column - wx0) * fx
        y = (record["row"] - wy0) * fy
        manual = "x" in edit
        if not wraps and not manual and not (0 <= x <= sheet_width and 0 <= y <= sheet_height):
            continue
        bounds = fallback_text_bbox(measure, (0, 0), str(record["name"]), font, anchor="mm")
        text_width, text_height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        turn = (turns or {}).get(record.get("id")) if "x" not in edit and "angle" not in edit else None
        angle = float(edit.get("angle", 0.0))
        preferred = edit.get("placement")
        options = list(directions)
        if record.get("water") and not preferred:
            options.insert(0, "c")
        if preferred:
            options.remove(preferred)
            options.insert(0, preferred)
        if "x" in edit:
            candidates = [(edit["x"] / 100 * sheet_width, edit["y"] / 100 * sheet_height, "manual")]
        else:
            gap = max(3.0, size * .34)
            # Beside a picture, clear of it across; above or below it, clear
            # of its top or its foot.
            half, above, below = (marks or {}).get(record.get("id"), (0.0,) * 5)[2:]
            candidates = []
            for side in options:
                dx = 0 if side in {"n", "s", "c"} else gap + text_width / 2 + half
                dy = 0 if side in {"e", "w", "c"} else gap + text_height / 2 + (
                    0.0 if len(side) > 1 else above if side == "n" else below)
                if "w" in side: dx *= -1
                if "n" in side: dy *= -1
                candidates.append((x + dx, y + dy, side))
            if turn is not None:
                # Along the way inland, starting just clear of the place:
                # tried first, the usual sides kept in case it will not fit.
                nx, ny = turn
                reach = text_width / 2 + gap + (marks or {}).get(record.get("id"), (0.0,) * 5)[2]
                candidates.insert(0, (x + nx * reach, y + ny * reach, "across"))
        chosen = None
        first = None
        for tx, ty, side in candidates:
            spin = angle
            if side == "across":
                spin = math.degrees(math.atan2(-turn[1], turn[0]))
                # Never upside down: past the vertical, read it from the other end.
                spin = spin - 180.0 if spin > 90.0 else spin + 180.0 if spin < -90.0 else spin
            if spin:
                c, s_ = abs(math.cos(math.radians(spin))), abs(math.sin(math.radians(spin)))
                half_w = (c * text_width + s_ * text_height) / 2
                half_h = (s_ * text_width + c * text_height) / 2
                left, top, right, bottom = tx - half_w, ty - half_h, tx + half_w, ty + half_h
            else:
                left, top, right, bottom = fallback_text_bbox(measure, (tx, ty),
                                                               str(record["name"]), font,
                                                               anchor="mm")
            pad = max(size * .18, round(max(1, size / 9) * halo_width) + 1) * padding_scale
            box = (left - pad, top - pad, right + pad, bottom + pad)
            clash = overlaps(box)
            candidate = (tx, ty, side, box, clash, spin)
            if first is None:
                first = candidate
            # A regional sheet's edges cut a name as its top and bottom do.
            inside_x = wraps or (box[0] >= 0 and box[2] <= sheet_width)
            if manual or (not clash and inside_x and box[1] >= 0 and box[3] <= sheet_height):
                chosen = candidate
                break
        if chosen is None and edit.get("force"):
            chosen = first
        if chosen is None:
            dropped += 1
            continue
        tx, ty, side, box, clash, spin = chosen
        boxes.append(box)
        entry = {**record, "x": x, "y": y, "text_x": tx, "text_y": ty, "anchor": "mm",
                 "font": face, "size": size, "box": box, "hierarchy": role,
                 "placement": side, "collision": clash, "leader": bool(edit.get("leader"))}
        if spin:
            entry["angle"] = round(float(spin), 3)
        placed.append(entry)
    return placed, dropped


#: The ink of a sea's, lake's or gulf's name until the author picks one.
WATER_INK = (36, 62, 96, 255)


def label_ink(plan_data: Mapping[str, Any], record: Mapping[str, Any]) -> Tuple[int, int, int, int]:
    """A name's ink: water names in their own colour, as hydrography is
    lettered on a printed map, the rest in the layer's."""
    if record.get("water"):
        own = cartography.style(plan_data, "labels").get("water_color")
        if own:
            from PIL import ImageColor
            return ImageColor.getrgb(own) + (255,)
        return cartography.color(plan_data, "labels", WATER_INK)
    return cartography.color(plan_data, "labels", INK + (255,))


def placed_labels(source: "Source", plan_data: Dict[str, Any],
                  cache: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The sheet's names where the labels layer sets them, placed once."""
    placed = cache.get("placed_labels")
    if placed is None:
        sheet_width = plan_data["resolution"]["width"]
        records, _dropped, _editor = cartography.label_context(
            source, plan_data["appearance"], sheet_width,
            (plan_data.get("window") or {}).get("cells"))
        placed, _collided = place_labels(
            records, cache, columns=source.columns,
            rows=source.rows,
            window_cells=(plan_data.get("window") or {}).get("cells"),
            sheet_width=sheet_width,
            sheet_height=plan_data["resolution"]["height"],
            label_scale=cartography.style(plan_data, "labels").get("size", 1),
            font_face=map_print_looks.letter_face(
                plan_data, cartography.style(plan_data, "labels").get("font", "serif")),
            halo_width=cartography.style(plan_data, "labels").get("halo_width", 1),
            density=plan_data["appearance"]["label_layout"]["density"],
            marks=cartography.painted_label_marks(source, plan_data, cache),
            turns=map_print_looks.coast_turns(source, plan_data, records))
        cache["placed_labels"] = placed
    return placed


def _layer_labels(window: _Window, cache: Dict[str, Any]) -> np.ndarray:
    placed = placed_labels(window.source, window.plan, cache)
    sheet_width = window.plan["resolution"]["width"]

    ox, oy = window.origin
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image, "RGBA")
    spec = cartography.style(window.plan, "labels")
    base_size = max(9.0, sheet_width / 150.0) * spec.get("size", 1)
    halo = cartography.halo_color(window.plan, "labels")
    background = spec.get("background_opacity", 0)

    for record in placed:
        left, top, right, bottom = record["box"]
        has_leader = (record["leader"]
                      and math.hypot(record["text_x"] - record["x"],
                                     record["text_y"] - record["y"]) > record["size"])
        # A moved label's line may cross tiles which contain neither its text
        # nor its place marker. Include the complete line in the visibility
        # bounds so the same sheet pixels are drawn in whole and tiled output.
        visual_left = min(left, record["x"]) if has_leader else left
        visual_top = min(top, record["y"]) if has_leader else top
        visual_right = max(right, record["x"]) if has_leader else right
        visual_bottom = max(bottom, record["y"]) if has_leader else bottom
        for shift in (-sheet_width, 0.0, sheet_width):
            if (visual_right + shift < ox or visual_left + shift > ox + window.size[0]
                    or visual_bottom < oy or visual_top > oy + window.size[1]):
                continue
            px = record["x"] + shift - ox
            py = record["y"] - oy
            font = _font_for(cache, record["size"], record["font"])
            colour = label_ink(window.plan, record)
            if has_leader:
                # Quantize in sheet coordinates before translating into this
                # tile. Pillow clips a fractional line endpoint differently
                # when that endpoint lies outside a small tile, which moves a
                # one-pixel leader at the join.
                line_start_x = round(record["x"] + shift) - ox
                line_start_y = round(record["y"]) - oy
                line_end_x = round(record["text_x"] + shift) - ox
                line_end_y = round(record["text_y"]) - oy
                draw.line((line_start_x, line_start_y, line_end_x, line_end_y), fill=colour[:-1] + (155,),
                          width=max(1, round(record["size"] / 12)))
            if background:
                draw.rectangle((round(left + shift) - ox, round(top) - oy,
                                round(right + shift) - ox, round(bottom) - oy),
                               fill=halo[:3] + (round(background * 255),))
            stroke = round(max(1, record["size"] / 9) * spec.get("halo_width", 1))
            if record.get("angle"):
                # A turned name is lettered upright on its own small sheet,
                # turned, and laid down at a whole sheet pixel, so every tile
                # lays down the same pixels.
                turned = _turned_text(record["name"], font, colour, stroke, halo, record["angle"])
                text_left = int(round(record["text_x"] + shift - turned.width / 2)) - ox
                text_top = int(round(record["text_y"] - turned.height / 2)) - oy
                _composite_clipped(image, turned, text_left, text_top)
                continue
            draw_fallback_text(draw,
                               (record["text_x"] + shift - ox, record["text_y"] - oy),
                               record["name"], font, colour, anchor=record["anchor"],
                               stroke_width=stroke, stroke_fill=halo)
        if not record.get("water") and "settlements" not in window.plan["layer_ids"]:
            radius = max(1.5, base_size * .14)
            for shift in (-sheet_width, 0, sheet_width):
                px, py = record["x"] + shift - ox, record["y"] - oy
                draw.ellipse([px-radius, py-radius, px+radius, py+radius], fill=INK+(255,),
                             outline=(255, 255, 255, 210), width=1)
    return np.asarray(image)


def _turned_text(text: str, font: Any, colour: Tuple[int, ...], stroke: int,
                 halo: Tuple[int, ...], angle: float) -> Image.Image:
    """A name lettered upright with its halo, turned ``angle`` degrees
    anticlockwise about its middle."""
    measure = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    left, top, right, bottom = measure.textbbox((0, 0), str(text), font=font, anchor="mm",
                                                stroke_width=stroke)
    pad = 2
    width, height = int(math.ceil(right - left)) + 2 * pad, int(math.ceil(bottom - top)) + 2 * pad
    sheet = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw_fallback_text(ImageDraw.Draw(sheet, "RGBA"), (width / 2, height / 2),
                       str(text), font, colour,
                                       anchor="mm", stroke_width=stroke, stroke_fill=halo)
    return sheet.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)


def _composite_clipped(image: Image.Image, layer: Image.Image, left: int, top: int) -> None:
    """``alpha_composite`` of ``layer`` at a position that may lie partly
    or wholly off ``image``."""
    x0, y0 = max(0, left), max(0, top)
    x1, y1 = min(image.width, left + layer.width), min(image.height, top + layer.height)
    if x0 >= x1 or y0 >= y1:
        return
    image.alpha_composite(layer.crop((x0 - left, y0 - top, x1 - left, y1 - top)), dest=(x0, y0))


def place_labels_svg(plan_data: Dict[str, Any], placed: Sequence[Dict[str, Any]],
                     cache: Optional[Dict[str, Any]] = None) -> str:
    """Editable geographic lettering using the resolved raster positions."""
    width = plan_data["resolution"]["width"]
    height = plan_data["resolution"]["height"]
    cache = cache if cache is not None else {}
    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(width),
                              "height": str(height), "viewBox": f"0 0 {width} {height}"})
    ET.SubElement(root, "desc").text = (
        "Atlas geographic place labels after hierarchy and collision layout. Fonts must be "
        "available in the receiving editor; the PNG layer preserves exact rendered lettering.")
    spec = cartography.style(plan_data, "labels")
    parent = ET.SubElement(root, "g", {"id": "geographic-place-labels",
                                       "opacity": str(spec.get("opacity", 1))})
    base_size = max(9.0, width / 150.0) * spec.get("size", 1)

    def svg_colour(colour):
        return "#" + "".join(f"{channel:02x}" for channel in colour[:3])

    from . import author_fonts
    used_author_fonts: Dict[str, List[str]] = {}
    for index, record in enumerate(placed, start=1):
        group = ET.SubElement(parent, "g", {
            "id": f"place-label-{index}", "data-place-id": str(record["id"]),
            "data-hierarchy": record["hierarchy"], "data-placement": record["placement"],
        })
        ET.SubElement(group, "title").text = str(record["name"])
        font = _font_for(cache, record["size"], record["font"])
        author_css = author_fonts.css_family_name(record["font"]) if author_fonts.is_author_font(record["font"]) else None
        if author_css:
            used_author_fonts.setdefault(record["font"], []).append(str(record["name"]))
            svg_family = f'"{author_css}", serif'
        else:
            fallback = "sans-serif" if record["font"] == "sans" else "serif"
            svg_family = f"{font.getname()[0]}, {fallback}"
        ink = label_ink(plan_data, record)
        halo = cartography.halo_color(plan_data, "labels")
        halo_width = round(max(1, record["size"] / 9) * spec.get("halo_width", 1))
        has_leader = (record["leader"]
                      and math.hypot(record["text_x"] - record["x"],
                                     record["text_y"] - record["y"]) > record["size"])
        left, top, right, bottom = record["box"]
        for copy_index, shift in enumerate((-width, 0, width)):
            visual_left = min(left, record["x"]) if has_leader else left
            visual_right = max(right, record["x"]) if has_leader else right
            visual_top = min(top, record["y"]) if has_leader else top
            visual_bottom = max(bottom, record["y"]) if has_leader else bottom
            if visual_right + shift < 0 or visual_left + shift > width or visual_bottom < 0 or visual_top > height:
                continue
            copy = ET.SubElement(group, "g", {"data-wrap-copy": str(copy_index)})
            if has_leader:
                ET.SubElement(copy, "line", {
                    "x1": str(round(record["x"] + shift)), "y1": str(round(record["y"])),
                    "x2": str(round(record["text_x"] + shift)), "y2": str(round(record["text_y"])),
                    "stroke": svg_colour(ink), "stroke-opacity": str(155 / 255),
                    "stroke-width": str(max(1, round(record["size"] / 12))),
                })
            if spec.get("background_opacity"):
                ET.SubElement(copy, "rect", {"x": f"{left + shift:.6f}", "y": f"{top:.6f}",
                    "width": f"{right - left:.6f}", "height": f"{bottom - top:.6f}",
                    "fill": svg_colour(halo), "fill-opacity": str(spec["background_opacity"])})
            attrs = {
                "x": f"{record['text_x'] + shift:.6f}", "y": f"{record['text_y']:.6f}",
                "font-family": svg_family, "font-size": str(record["size"]),
                "font-style": "italic" if record["font"] == "italic" else "normal",
                "text-anchor": "middle", "dominant-baseline": "central",
            }
            weight = str(record["font"]).partition("@")[2]
            if weight:
                attrs["font-weight"] = weight
            if record.get("angle"):
                # SVG turns clockwise; the sheet's angle is anticlockwise.
                attrs["transform"] = (f"rotate({-float(record['angle']):.3f} "
                                      f"{record['text_x'] + shift:.6f} {record['text_y']:.6f})")
            if halo_width:
                halo_text = ET.SubElement(copy, "text", {**attrs, "fill": svg_colour(halo),
                                          "stroke": svg_colour(halo), "stroke-width": str(halo_width * 2),
                                          "stroke-linejoin": "round", "opacity": str(halo[3] / 255)})
                halo_text.text = str(record["name"])
            ink_text = ET.SubElement(copy, "text", {**attrs, "fill": svg_colour(ink)})
            ink_text.text = str(record["name"])
        if not record.get("water") and "settlements" not in plan_data["layer_ids"]:
            radius = max(1.5, base_size * .14)
            for shift in (-width, 0, width):
                cx = record["x"] + shift
                if -radius <= cx <= width + radius:
                    ET.SubElement(group, "circle", {"cx": f"{cx:.6f}", "cy": f"{record['y']:.6f}",
                                  "r": f"{radius:.6f}", "fill": svg_colour(INK),
                                  "stroke": "#ffffff", "stroke-opacity": str(210 / 255),
                                  "stroke-width": "1"})
    if used_author_fonts:
        css = author_fonts.svg_font_face_css({k: "".join(v) for k, v in used_author_fonts.items()})
        if css:
            defs = ET.Element("defs")
            style_el = ET.SubElement(defs, "style", {"type": "text/css"})
            style_el.text = css
            root.insert(1, defs)
    return ET.tostring(root, encoding="unicode")


#: The placed names of a bundle, as data. Written beside labels.svg so that
#: anything lettering the sheet again -- the oblique camera standing names
#: upright -- uses the placement this render chose rather than solving it
#: again against a world that may have moved on since.
LABEL_RECORDS_FILENAME = "labels.json"


def label_records_document(plan_data: Dict[str, Any],
                           placed: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The placed labels with the ink, halo and marker `_layer_labels` drew."""
    width = plan_data["resolution"]["width"]
    spec = cartography.style(plan_data, "labels")
    base_size = max(9.0, width / 150.0) * spec.get("size", 1)
    halo = cartography.halo_color(plan_data, "labels")
    marked = "settlements" not in plan_data["layer_ids"]
    labels = []
    for record in placed:
        ink = label_ink(plan_data, record)
        labels.append({
            "id": str(record["id"]), "name": str(record["name"]),
            "x": float(record["x"]), "y": float(record["y"]),
            "text_x": float(record["text_x"]), "text_y": float(record["text_y"]),
            "size": int(record["size"]), "font": record["font"],
            "hierarchy": record["hierarchy"], "water": bool(record.get("water")),
            "ink": list(ink), "halo": list(halo),
            "halo_width": round(max(1, record["size"] / 9) * spec.get("halo_width", 1)),
            # The dot `_layer_labels` puts on a place when no settlement
            # symbol marks it; None where the sheet drew none.
            "marker_radius": (max(1.5, base_size * .14)
                              if marked and not record.get("water") else None),
        })
    return {"format": "atlas-render-labels", "version": 1,
            "resolution": {"width": width,
                           "height": plan_data["resolution"]["height"]},
            "opacity": float(spec.get("opacity", 1)), "labels": labels}


_SIMPLE_LAYERS: Dict[str, Callable[[_Window], np.ndarray]] = {
    "scene": map_scene.render,
    "scene_grid": map_scene.render_grid,
    "ocean": _layer_ocean,
    "land": _layer_land,
    "biomes": _layer_biomes,
    "relief": _layer_relief,
    "lakes": _layer_lakes,
    "graticule": _layer_graticule,
    "realms": cartography.realm_pixels,
    "vignette": cartography.vignette,
    "paper": paper_texture.render,
}

_SIMPLE_LAYERS["lighting"] = map_lighting.render

_CACHED_LAYERS: Dict[str, Callable[[_Window, Dict[str, Any]], np.ndarray]] = {
    "coastline": _layer_coastline,
    "borders": _layer_borders,
    "rivers": _layer_rivers,
    "labels": _layer_labels,
    "contours": cartography.contours,
    "settlements": cartography.settlements,
    "captions": cartography.captions,
    "objects": map_objects.render_objects,
    "scene_relief": scene_height.render,
    "paint": map_illustration.render_paint,
    "mountains": map_illustration.render_mountains,
    "forests": map_illustration.render_forests,
    "clouds": map_illustration.render_clouds,
    "landmarks": cartography.landmarks,
    **{layer: (lambda window, cache, layer=layer: cartography.furniture(window, layer, cache))
       for layer in ("border", "scale_bar", "compass", "inset", "legend", "cartouche")},
    "divisions": lambda window, cache: cartography.routes(window, cache, "divisions"),
    "roads": lambda window, cache: cartography.routes(window, cache, "roads"),
    "sea_lanes": lambda window, cache: cartography.routes(window, cache, "sea_lanes"),
}


def tile_halo(width: int) -> int:
    """Overdraw margin in pixels, sized for the widest stroke the sheet uses."""
    return max(8, int(round(width / 2048.0 * 24)))


def render_tile(source: Source, plan_data: Dict[str, Any], layer_id: str,
                tile: Dict[str, Any], *, noise: Optional[np.ndarray] = None,
                cache: Optional[Dict[str, Any]] = None,
                finish: Callable = cartography.finish_layer) -> np.ndarray:
    """One layer of one tile, as an RGBA array of exactly the tile's size.

    `finish` lays the author's colour and opacity on the drawn pixels; the
    live preview passes its own, which leaves them to the browser."""
    halo = tile_halo(plan_data["resolution"]["width"])
    window = _Window(source, plan_data, tile, noise, halo=halo)
    if layer_id in _SIMPLE_LAYERS:
        pixels = _SIMPLE_LAYERS[layer_id](window)
    elif layer_id in _CACHED_LAYERS:
        pixels = _CACHED_LAYERS[layer_id](
            window, cache if cache is not None else {})
    else:
        raise ValueError(f"unknown layer: {layer_id}")
    if halo:
        pixels = pixels[halo:halo + int(tile["height"]),
                        halo:halo + int(tile["width"])]
    if (layer_id in map_print_looks.SHEET_STAMP_TINTS
            and map_print_looks.look_of(plan_data) == "watercolour"):
        # Watercolour paints its stamps as pale washes (world/map_print_looks.py).
        pixels = map_print_looks.watercolour_stamps(pixels, layer_id)
    return np.ascontiguousarray(finish(pixels, plan_data, layer_id))


# ---------------------------------------------------------------------------
# Writing the bundle
# ---------------------------------------------------------------------------

def world_file_text(width: int, height: int,
                    degrees: Optional[Mapping[str, float]] = None) -> str:
    """An ESRI world file for an equirectangular sheet, in degrees.

    Six lines: x pixel size, rotation, rotation, y pixel size, and the centre
    of the top-left pixel. Written beside each PNG so QGIS opens the layer in
    the right place instead of at the origin -- which for a regional sheet
    means its own window, not the whole planet it was cut from.
    """
    west = float(degrees["west"]) if degrees else -180.0
    east = float(degrees["east"]) if degrees else 180.0
    north = float(degrees["north"]) if degrees else 90.0
    south = float(degrees["south"]) if degrees else -90.0
    x_size = (east - west) / float(width)
    y_size = -(north - south) / float(height)
    return "\n".join([
        f"{x_size:.12f}", "0.0", "0.0", f"{y_size:.12f}",
        f"{west + x_size / 2.0:.12f}", f"{north + y_size / 2.0:.12f}", "",
    ])


def honesty_png_metadata(report: Dict[str, Any], title: str, *,
                         software: str = "CartoVox Render Studio",
                         extra: Optional[Dict[str, Any]] = None):
    """Embed one authoritative drawing/simulation statement in a PNG."""
    from PIL import PngImagePlugin

    info = PngImagePlugin.PngInfo()
    statement = report["statement"]
    payload = {
        "simulation": report["simulation"],
        "render": report["render"],
        "invented_detail": report.get("invented_detail"),
    }
    if extra:
        payload.update(extra)
    info.add_text("Software", software)
    info.add_text("Title", title)
    info.add_text("Description", statement)
    info.add_text("Comment", json.dumps(payload))
    return info


def _png_metadata(plan_data: Dict[str, Any], layer_id: str):
    return honesty_png_metadata(
        plan_data["honesty"], f"{layer_id} layer",
        extra={"layer": layer_id, "map_style": plan_data.get("map_style", "natural")})


def _drawing_setup(plan_data: Dict[str, Any]):
    """The world, the tiles and the invented-detail noise a sheet is drawn from."""
    source = None if plan_data.get("_local_scene") else Source(plan_data["world_dir"])
    tiles = tile_grid(plan_data["resolution"]["width"], plan_data["tile_size"],
                      height=plan_data["resolution"]["height"],
                      geographic=plan_data['coordinates']['space'] == 'geographic')
    noise = None
    if source is not None and plan_data["detail"] > 0.0:
        noise = detail_field(
            source.seed,
            (source.rows * DETAIL_BASE_SCALE, source.columns * DETAIL_BASE_SCALE))
    return source, tiles, noise


def render(world_dir: str, out_dir: str, *, progress: Optional[Callable] = None,
           **options) -> Dict[str, Any]:
    """Render the bundle and return its manifest.

    `progress(done, total, message)` is called between tiles so a long render
    can be watched rather than waited on.
    """
    plan_data = options.pop("plan", None)
    if plan_data is None:
        plan_data = plan(world_dir, **options)
    source, tiles, noise = _drawing_setup(plan_data)

    width = plan_data["resolution"]["width"]
    height = plan_data["resolution"]["height"]
    layer_ids = plan_data["layer_ids"]
    single = plan_data["writes_single_images"]

    os.makedirs(out_dir, exist_ok=True)
    layers_dir = os.path.join(out_dir, "layers")
    tiles_dir = os.path.join(out_dir, "tiles")
    os.makedirs(layers_dir, exist_ok=True)
    if not single:
        os.makedirs(tiles_dir, exist_ok=True)

    cache: Dict[str, Any] = {}
    total = len(layer_ids) * len(tiles)
    done = 0
    written: List[Dict[str, Any]] = []

    for index, layer_id in enumerate(layer_ids):
        sheet = None
        if single:
            sheet = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        tile_files: List[str] = []
        layer_tiles_dir = os.path.join(tiles_dir, layer_id)
        if not single:
            os.makedirs(layer_tiles_dir, exist_ok=True)

        for tile in tiles:
            pixels = render_tile(source, plan_data, layer_id, tile,
                                 noise=noise, cache=cache)
            image = Image.fromarray(pixels, mode="RGBA")
            if single:
                sheet.paste(image, (tile["x"], tile["y"]))
            else:
                name = f"r{tile['row']:02d}c{tile['column']:02d}.png"
                image.save(os.path.join(layer_tiles_dir, name),
                           pnginfo=_png_metadata(plan_data, layer_id))
                tile_files.append(f"tiles/{layer_id}/{name}")
            done += 1
            if progress is not None:
                progress(done, total, f"{layer_id} tile {done}/{total}")

        entry: Dict[str, Any] = {"id": layer_id, "order": index}
        if single:
            filename = f"{index:02d}_{layer_id}.png"
            sheet.save(os.path.join(layers_dir, filename),
                       pnginfo=_png_metadata(plan_data, layer_id))
            entry["file"] = f"layers/{filename}"
            if plan_data['coordinates']['space'] == 'geographic':
                with open(os.path.join(layers_dir, filename[:-4] + ".pgw"),
                          "w", encoding="utf-8") as handle:
                    handle.write(world_file_text(
                        width, height,
                        (plan_data.get("window") or {}).get("degrees")))
                entry["world_file"] = f"layers/{filename[:-4]}.pgw"
        else:
            entry["tiles"] = tile_files
        written.append(entry)

    manifest = {
        "format": "atlas-render-bundle",
        "version": 1,
        "base": plan_data["base"],
        "map_style": plan_data.get("map_style", "natural"),
        **({"planet_palette": plan_data["planet_palette"]} if "planet_palette" in plan_data else {}),
        "appearance": {**plan_data.get("appearance", {}),
                       "map_style": plan_data.get("map_style", "natural")},
        "resolution": plan_data["resolution"],
        "tile_size": plan_data["tile_size"],
        "tiled": not single,
        "composite_order": layer_ids,
        "layers": [
            dict(spec, **next(item for item in written if item["id"] == spec["id"]),
                 **layer_blend(plan_data, spec))
            for spec in plan_data["layers"]
        ],
        "textures": plan_data["textures"],
        "detail": plan_data["detail"],
        "resampling": plan_data["resampling"],
        "honesty": plan_data["honesty"],
        "coordinates": plan_data["coordinates"],
        "window": plan_data.get("window"),
        "tiles": tiles if not single else [],
        "georeferencing": {
            "projection": "equirectangular (plate carree), WGS84 degrees",
            **{f"{name}_deg": float(
                ((plan_data.get("window") or {}).get("degrees")
                 or {"west": -180.0, "east": 180.0,
                     "north": 90.0, "south": -90.0})[name])
               for name in ("west", "east", "north", "south")},
            "note": "Each single-image layer has an ESRI world file beside it.",
        },
    }

    if plan_data['coordinates']['space'] == 'local':
        manifest["georeferencing"] = {"projection":"flat author scene; no geographic projection", "note":"No geographic world files. Grid spacing and author units are stored in appearance.scene."}
    elif plan_data.get("sheet"):
        sheet_w, sheet_h, _wraps = plan_data["sheet"]
        manifest["georeferencing"] = {
            "projection": "flat world sheet; no geographic projection",
            "sheet_km": [sheet_w, sheet_h],
            "note": ("Frame degrees on this sheet are a position, not a latitude: a degree "
                     f"across is {sheet_w / 360.0:.3f} km and a degree down {sheet_h / 180.0:.3f} km.")}
    if "objects" in layer_ids:
        with open(os.path.join(out_dir, "objects.svg"), "w", encoding="utf-8") as handle:
            handle.write(map_objects.svg_document(
                manifest["appearance"], width, height,
                os.path.join(plan_data["world_dir"], "map_documents") if plan_data.get("world_dir") else None,
                layer_ids))
        manifest["object_svg"] = "objects.svg"
    if "captions" in layer_ids:
        with open(os.path.join(out_dir, "captions.svg"), "w", encoding="utf-8") as handle:
            handle.write(map_lettering.svg_document(manifest["appearance"], width, height))
        manifest["caption_svg"] = "captions.svg"
    if "labels" in layer_ids and source is not None:
        placed = cache.get("placed_labels", [])
        with open(os.path.join(out_dir, "labels.svg"), "w", encoding="utf-8") as handle:
            handle.write(place_labels_svg(plan_data, placed, cache))
        manifest["label_svg"] = "labels.svg"
        from .manifest import atomic_write_json
        atomic_write_json(os.path.join(out_dir, LABEL_RECORDS_FILENAME),
                          label_records_document(plan_data, placed))
        manifest["label_records"] = LABEL_RECORDS_FILENAME
    if "lighting" in layer_ids:
        with open(os.path.join(out_dir, "lighting.svg"), "w", encoding="utf-8") as handle:
            handle.write(map_lighting.svg_document(manifest["appearance"]["lighting"], width, height,
                                                  manifest["appearance"]))
        manifest["lighting_svg"] = "lighting.svg"
    if any(layer in map_furniture.DESIGNS for layer in layer_ids):
        drawn = map_furniture.svg_document(plan_data, source, layer_ids, cache)
        if drawn is not None:
            with open(os.path.join(out_dir, "furniture.svg"), "w", encoding="utf-8") as handle:
                handle.write(drawn)
            manifest["furniture_svg"] = "furniture.svg"
        if single and map_furniture.sheet_pdf(
                plan_data, source, manifest, out_dir, cache,
                os.path.join(out_dir, map_furniture.SHEET_PDF_FILENAME)):
            manifest["sheet_pdf"] = map_furniture.SHEET_PDF_FILENAME
    if source is not None:
        from . import render_vectors
        drawn = render_vectors.geography_svg(source, plan_data, layer_ids, cache)
        if drawn is not None:
            with open(os.path.join(out_dir, "geography.svg"), "w", encoding="utf-8") as handle:
                handle.write(drawn)
            manifest["geography_svg"] = "geography.svg"
    from .manifest import atomic_write_json
    atomic_write_json(os.path.join(out_dir, "render_manifest.json"), manifest)
    with open(os.path.join(out_dir, "README.txt"), "w", encoding="utf-8") as handle:
        handle.write(readme(manifest))
    return manifest


def layer_blend(plan_data: Mapping[str, Any], spec: Mapping[str, Any]) -> Dict[str, str]:
    """A layer's blend mode on this sheet, as its manifest entry carries it:
    the author's choice in the layer's style, else the layer's own (Relief
    shading multiplies). Normal is written out by leaving the key away, as
    it always has been."""
    chosen = (((plan_data.get("appearance") or {}).get("layer_styles") or {})
              .get(spec["id"]) or {}).get("blend") or spec.get("blend") or "normal"
    return {"blend": chosen} if chosen != "normal" or "blend" in spec else {}


def blend_colours(backdrop: np.ndarray, source: np.ndarray, mode: str) -> np.ndarray:
    """W3C Compositing's separable blend B(Cb, Cs), colours in 0..1."""
    if mode == "multiply":
        return backdrop * source
    if mode == "screen":
        return backdrop + source - backdrop * source
    if mode == "overlay":
        return np.where(backdrop <= .5, 2 * backdrop * source,
                        1 - 2 * (1 - backdrop) * (1 - source))
    if mode == "soft-light":
        lifted = np.where(backdrop <= .25, ((16 * backdrop - 12) * backdrop + 4) * backdrop,
                          np.sqrt(backdrop))
        return np.where(source <= .5,
                        backdrop - (1 - 2 * source) * backdrop * (1 - backdrop),
                        backdrop + (2 * source - 1) * (lifted - backdrop))
    if mode == "darken":
        return np.minimum(backdrop, source)
    if mode == "lighten":
        return np.maximum(backdrop, source)
    if mode == "color-burn":
        burnt = 1 - np.minimum(1, np.divide(1 - backdrop, source,
                                            out=np.full_like(source, np.inf), where=source > 0))
        return np.where(backdrop >= 1, 1.0, burnt)
    return source


def readme(manifest: Dict[str, Any]) -> str:
    """The sheet of paper that goes in the box."""
    lines = [
        "CartoVox render bundle",
        "=" * 26,
        "",
        manifest["honesty"]["statement"],
        "",
        "Compositing order, bottom first. Import in this order and give each",
        "layer the blend mode written after its file (Normal where none is). Layer",
        "opacity and ink colors are already baked into each PNG. Do not apply them twice.",
        "Apply the global filter after compositing: " + manifest.get("appearance", {}).get("filter", "none"),
        "",
    ]
    for index, layer in enumerate(manifest["layers"], start=1):
        target = layer.get("file") or f"{len(layer.get('tiles', []))} tiles"
        mode = layer.get("blend", "normal")
        blend = "" if mode == "normal" else f"  ({mode.replace('-', ' ').title()})"
        lines.append(f"{index:>2}. {layer['label']:<22} {target}{blend}")
        lines.append(f"    {layer['note']}")
    lines += [
        "",
        "The manifest stores the complete appearance recipe and layer order.",
        "When included, objects.svg is the editable Stamps and shapes layer only.",
        "When included, lighting.svg is the editable lighting overlay only.",
        "When included, labels.svg contains editable geographic place names at their resolved positions,",
        "and labels.json the same names as data: anchor, text position, size, ink and halo.",
        "When included, geography.svg holds the coastline, lakes, rivers, realm borders, contours and graticule",
        "the sheet shows as editable vector lines in its pixel space, one group per layer, to lay over the PNGs.",
        "When included, furniture.svg holds the compass, scale bar, cartouche, legend, border and inset",
        "as editable vector shapes and text, one group per layer, drawn from the same shapes as their PNGs.",
        "When included, sheet.pdf is the whole sheet for print: the map layers as one 300 dpi image",
        "and the furniture above them as vectors with selectable text.",
        "captions.svg contains editable caption text. Install the referenced fonts to preserve lettering; the PNG captures its exact rendered appearance.",
        "",
        "How each field was resampled",
        "-" * 28,
    ]
    review = (manifest.get("appearance") or {}).get("showcase_review")
    if review:
        brief = next((item for item in cartography.SHOWCASE_BRIEFS
                      if item["id"] == review["brief"]), None)
        correction = next((item for item in cartography.SHOWCASE_CORRECTION_AREAS
                           if item["id"] == review.get("correction_area")), None)
        ratings = review["ratings"]
        heading_index = lines.index("How each field was resampled")
        lines[heading_index:heading_index] = [
            "Showcase quality review",
            "-" * 23,
            f"  Brief: {(brief or {}).get('label', review['brief'])}",
            f"  Direction: {review['direction']}",
            f"  Verdict: {review['verdict']}",
            ("  Scores: readability {readability}/5; coherence {coherence}/5; "
             "usefulness {usefulness}/5").format(**ratings),
            *([f"  Main correction area: {correction['label']}"]
              if correction else []),
            f"  Correction note: {review['notes']}",
            "",
        ]
    for key, rule in sorted(manifest["resampling"].items()):
        lines.append(f"  {key:<16} {rule}")
    if manifest["honesty"]["invented_detail"]:
        lines += ["", "Invented detail", "-" * 15,
                  "  " + manifest["honesty"]["invented_detail"]["note"]]
    lines += [
        "",
        "Georeferencing",
        "-" * 14,
        "  " + manifest["georeferencing"]["projection"],
        "  " + manifest["georeferencing"]["note"],
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Flattening, previewing and packing
# ---------------------------------------------------------------------------

#: Sheet rows converted to float at once while a layer is composited. The
#: blend is per-pixel, so a band produces exactly the numbers the whole sheet
#: produces; it just holds 16 MB of RGBA float at 8K instead of 537 MB, and
#: the half-dozen working arrays the blend needs shrink with it. Measured on
#: an 8K five-layer bundle: 128 rows is within 5% of the floor that smaller
#: bands reach, at half their per-band overhead.
BLEND_BAND_ROWS = 128


def _bands(height: int) -> Iterator[Tuple[int, int]]:
    """The sheet's row ranges, in the order they are composited."""
    for top in range(0, height, BLEND_BAND_ROWS):
        yield top, min(top + BLEND_BAND_ROWS, height)


@contextlib.contextmanager
def _as_rgba(handle: Image.Image) -> Iterator[Image.Image]:
    """A layer as RGBA, without copying a sheet that is already RGBA.

    Converting RGBA to RGBA duplicates the whole sheet to change nothing, and
    a sheet the caller is finished with should not still be resident while the
    next one decodes.
    """
    if handle.mode == "RGBA":
        yield handle
        return
    frame = handle.convert("RGBA")
    try:
        yield frame
    finally:
        frame.close()


def flatten(manifest: Dict[str, Any], bundle_dir: str) -> Image.Image:
    """Composite a bundle's single-image layers into one sheet.

    This is the reference implementation of the README's instructions, so if
    an editor follows them it gets exactly this. It is also what the preview
    shows, which means the preview cannot drift from the bundle.

    The arithmetic below is the whole of it, and no pixel in it has ever
    depended on another one — so it runs over a band of rows at a time, and
    each layer is read a band at a time rather than held whole in float. An 8K
    sheet flattens in under a gigabyte instead of five.
    """
    if manifest.get("tiled"):
        raise ValueError("a tiled bundle has no single-image layers to flatten")
    composite: Optional[np.ndarray] = None
    for layer in manifest["layers"]:
        with Image.open(os.path.join(bundle_dir, layer["file"])) as handle, \
                _as_rgba(handle) as frame:
            width, height = frame.size
            if composite is None:
                # The first layer is the backdrop the rest are blended onto.
                composite = np.empty((height, width, 4), dtype=np.float32)
                for top, bottom in _bands(height):
                    composite[top:bottom] = np.asarray(
                        frame.crop((0, top, width, bottom)))
                continue
            if (width, height) != (composite.shape[1], composite.shape[0]):
                # Cropping a band would pad a short layer out in silence.
                raise ValueError("this bundle's layers are not all one size")
            for top, bottom in _bands(height):
                band = composite[top:bottom]
                pixels = np.asarray(
                    frame.crop((0, top, width, bottom))).astype(np.float32)
                alpha = pixels[..., 3:4] / 255.0
                backdrop_alpha = band[..., 3:4] / 255.0
                mode = layer.get("blend") or "normal"
                if mode != "normal":
                    # W3C: the blended colour stands in for the layer's own
                    # where there is backdrop under it, then source-over.
                    blend = blend_colours(band[..., :3] / 255.0, pixels[..., :3] / 255.0, mode) * 255.0
                    tinted = pixels[..., :3] * (1 - backdrop_alpha) + blend * backdrop_alpha
                else:
                    tinted = pixels[..., :3]
                out_alpha = alpha + backdrop_alpha * (1 - alpha)
                numerator = band[..., :3] * backdrop_alpha * (1 - alpha) + tinted * alpha
                band[..., :3] = np.divide(numerator, out_alpha, out=np.zeros_like(numerator), where=out_alpha > 0)
                band[..., 3:4] = out_alpha * 255
    if composite is None:
        raise ValueError("this bundle has no layers")
    finished = np.empty(composite.shape, dtype=np.uint8)
    for top, bottom in _bands(composite.shape[0]):
        finished[top:bottom] = np.clip(composite[top:bottom], 0, 255).astype(np.uint8)
    del composite  # before the filter, which wants whole sheets of its own
    return cartography.filter_image(Image.fromarray(finished, "RGBA"),
                                    manifest.get("appearance", {}).get("filter", "none"))


COMPOSITE_FILENAME = "composite.png"


def ensure_composite(bundle_dir: str) -> str:
    """Return a finished bundle's viewable flattened sheet, creating it once.

    The editable layers remain the authored product. This PNG is a derived
    convenience for CartoVox's own map stage and for applications that want one
    ready-to-use image. Tiled 16K bundles deliberately stay tile-only: joining
    them into one image would defeat the memory boundary that made them tiled.
    """
    root = os.path.realpath(bundle_dir)
    manifest_path = os.path.join(root, "render_manifest.json")
    try:
        with open(manifest_path, encoding="utf-8") as handle:
            manifest = json.load(handle)
    except FileNotFoundError:
        raise FileNotFoundError("this render has no manifest") from None
    except (OSError, ValueError) as exc:
        raise ValueError("this render has an unreadable manifest") from exc
    if manifest.get("tiled"):
        raise ValueError(
            "This tiled render has no single flattened sheet; download its bundle."
        )

    target = os.path.join(root, COMPOSITE_FILENAME)
    dependencies = [manifest_path]
    dependencies.extend(
        os.path.join(root, layer["file"])
        for layer in manifest.get("layers", []) if layer.get("file"))
    try:
        newest_source = max(os.path.getmtime(path) for path in dependencies)
        if os.path.isfile(target) and os.path.getmtime(target) >= newest_source:
            return target
    except OSError:
        # `flatten` gives the useful missing-layer error below.
        pass

    sheet = flatten(manifest, root)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
                prefix=".composite-", suffix=".png", dir=root,
                delete=False) as handle:
            temporary = handle.name
        metadata = honesty_png_metadata(
            manifest.get("honesty") or {}, "Render Studio composite",
            extra={"render_bundle": os.path.basename(root)})
        sheet.save(temporary, pnginfo=metadata)
        replace_file(temporary, target)
    finally:
        if temporary and os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return target


def sheet_elevation(source: Source,
                    plan_data: Mapping[str, Any]) -> Tuple[np.ndarray, float]:
    """The saved ground as it is seen (an ice sheet's surface, not its bed)
    on exactly the pixels a sheet was drawn on.

    Returned with the sheet's north-south ground scale in metres a pixel,
    because anything reading the two together -- an oblique camera, a slope
    measurement, a profile along a road -- needs them to be the same sheet. It
    is the sampling `_Window` does for every tile, over the whole sheet at once;
    `test_oblique` pins the two to each other.
    """
    width = int(plan_data["resolution"]["width"])
    height = int(plan_data["resolution"]["height"])
    cells = (plan_data.get("window") or {}).get("cells") or [
        0.0, 0.0, float(source.columns), float(source.rows)]
    # The drawn coast's sides (``ground_reading``), as every tile reads them.
    fx, fy, _x0, _y0 = sheet_factors(dict(plan_data))
    cells_x = (cells[0] - 0.5 + (np.arange(width) + 0.5) * (cells[2] - cells[0]) / width)[None, :]
    cells_y = (cells[1] - 0.5 + (np.arange(height) + 0.5) * (cells[3] - cells[1]) / height)[:, None]
    elevation = ground_reading(source, cells, (width, height), float(min(fx, fy)),
                               cells_x, cells_y).surface
    share_y = (cells[3] - cells[1]) / float(source.rows)
    metres = math.pi * source.radius_km * 1000.0 * share_y / max(height, 1)
    if getattr(source, "sheet", None) is not None:
        metres = source.sheet.height_km * 1000.0 * share_y / max(height, 1)
    return elevation, metres


#: An oblique panorama above this is printing fiction at high resolution: its
#: vertical scale is invented, so there is nothing to resolve by going wider,
#: and the projection buffers grow with the square.
MAX_OBLIQUE_WIDTH = 4096

OBLIQUE_FILENAME = "oblique.png"
OBLIQUE_NOTES_FILENAME = "oblique.txt"

#: Layers drawn flat on the paper rather than onto the ground: a scale bar, a
#: compass rose, a graticule, a title, a vignette. The camera leaves them out
#: rather than bending them over a hill. A warped scale bar is worse than an
#: absent one -- the sheet's own statement says nothing on it is measurable,
#: and a scale bar in the corner says otherwise.
FLAT_FURNITURE = frozenset(
    {"graticule", "scale_bar", "compass", "captions", "vignette",
     "border", "inset", "legend", "cartouche", "paper"})


#: Skies a tilted view can stand under: the colour overhead and at the
#: horizon. "clear" leaves the sky transparent, as it always was.
OBLIQUE_SKIES: Dict[str, Optional[Tuple[Tuple[int, int, int], Tuple[int, int, int]]]] = {
    "clear": None,
    "day": ((112, 158, 210), (222, 233, 238)),
    "dusk": ((48, 54, 98), (238, 172, 128)),
    "paper": ((222, 208, 176), (241, 232, 210)),
}
#: Under a sky, the share of the frame left as air above the highest point:
#: a sky the 3D view would show, not the thin strip a transparent sheet keeps
#: so it crops cleanly.
OBLIQUE_SKY_SHARE = .24
#: The sky reaches its horizon colour this far down from the top, and holds
#: it to the horizon: the pale band the 3D view's sky has.
OBLIQUE_SKY_GRADE = .7
#: Haze as the 3D view's fog lays it: none over the nearer ground, then rising
#: evenly with distance to this much of the horizon's colour at the far edge.
OBLIQUE_HAZE_NEAR = .4
OBLIQUE_HAZE = .9


def dress_sky(image: np.ndarray, sky: str, palette=planet_palette.EARTH) -> np.ndarray:
    """A tilted view under a sky: a gradient behind the horizon and the far
    ground fading into the horizon's colour, as distance does outdoors.
    Decoration of the camera's, like its side shading; the ground's own
    colours are untouched in the near field."""
    colours = OBLIQUE_SKIES[sky]
    if colours is None:
        return image
    overhead, horizon = (np.array(colour, dtype=np.float64) for colour in colours)
    overhead = planet_palette.tint(overhead, palette, "sky")
    horizon = planet_palette.tint(horizon, palette, "sky")
    height = image.shape[0]
    alpha = image[..., 3:4].astype(np.float64) / 255.0
    # The horizon is where most columns meet the ground, not the top of the
    # one tallest peak standing above it.
    solid = image[..., 3] > 0
    meets = solid.any(axis=0)
    first = (int(np.median(np.argmax(solid[:, meets], axis=0))) if meets.any()
             else height)
    rows = np.arange(height, dtype=np.float64)[:, None, None]
    lift = np.clip(rows / max(first * OBLIQUE_SKY_GRADE, 1.0), 0.0, 1.0) ** 1.4
    backdrop = overhead * (1 - lift) + horizon * lift
    # 0 at the bottom edge (the nearest ground), 1 at the horizon.
    far = np.clip(1 - (rows - first) / max(height - first, 1.0), 0.0, 1.0)
    depth = np.clip((far - OBLIQUE_HAZE_NEAR) / (1 - OBLIQUE_HAZE_NEAR), 0.0, 1.0) * OBLIQUE_HAZE
    ground = image[..., :3].astype(np.float64) * (1 - depth) + horizon * depth
    out = np.empty_like(image)
    out[..., :3] = np.clip(np.rint(ground * alpha + backdrop * (1 - alpha)), 0, 255).astype(np.uint8)
    out[..., 3] = 255
    return out


def oblique_view(world_dir: str, bundle_dir: str, *,
                 pitch_deg: float = oblique.DEFAULT_PITCH_DEGREES,
                 exaggeration: Optional[float] = None,
                 relief_share: float = oblique.DEFAULT_RELIEF_SHARE,
                 face_shade: float = oblique.DEFAULT_FACE_SHADE,
                 supersample: int = oblique.DEFAULT_SUPERSAMPLE,
                 max_width: int = MAX_OBLIQUE_WIDTH,
                 upright_labels: bool = False,
                 sky: str = "clear") -> Dict[str, Any]:
    """Tilt a finished bundle's composited sheet and write it beside it.

    A derived picture, like `ensure_composite` and for the same reason: the
    editable layers stay the authored product. This one is further from the map
    than the composite is -- its vertical scale is invented and its terrain has
    sides no plan view drew -- so it is written to its own file, carries its own
    statement, and never touches the manifest.

    ``upright_labels`` leaves the names out of the tilt and letters them in the
    oblique frame instead, standing on the ground they name
    (`_stand_labels_upright`). Off, the names lie on the ground like
    everything else and the picture is the one this always drew.
    """
    if sky not in OBLIQUE_SKIES:
        raise ValueError("sky must be one of " + ", ".join(OBLIQUE_SKIES))
    root = os.path.realpath(bundle_dir)
    with open(os.path.join(root, "render_manifest.json"), encoding="utf-8") as h:
        manifest = json.load(h)
    if manifest.get("tiled"):
        raise ValueError(
            "This tiled render has no single flattened sheet to tilt; render "
            "it at 8K or below, or download its bundle.")
    # Asked as "is this an author scene", not "does it declare itself
    # geographic": a bundle drawn before the coordinate space was recorded is a
    # world map, because local scenes are the newer of the two.
    if (manifest.get("coordinates") or {}).get("space") == "local":
        raise ValueError(
            "An oblique view needs saved terrain under the sheet. Author "
            "scenes have no elevation to stand up.")

    notes: List[str] = []
    drawn = manifest.get("layers", [])
    carried = [layer for layer in drawn if layer["id"] not in FLAT_FURNITURE]
    if not carried:
        raise ValueError(
            "This render is all paper furniture -- a scale bar, a compass, a "
            "title -- and none of it stands on the ground.")
    labels_document = None
    if upright_labels:
        labels_document = _bundle_label_records(root, manifest)
        if labels_document is not None:
            carried = [layer for layer in carried if layer["id"] != "labels"]
            if not carried:
                raise ValueError(
                    "This render draws only names, and upright names need "
                    "ground to stand on. Add a ground layer and draw it again.")
    dropped = [entry["label"] for entry in LAYERS
               if entry["id"] in {layer["id"] for layer in drawn}
               and entry["id"] in FLAT_FURNITURE]
    if dropped:
        notes.append(
            f"Left out of the tilt: {', '.join(dropped).lower()}. These are "
            "drawn flat on the paper, not onto the ground, and bending them "
            "over a hill would make them say something untrue. They are still "
            "on the plan sheet.")
    width = int(manifest["resolution"]["width"])
    height = int(manifest["resolution"]["height"])
    if width > int(max_width):
        scale = int(max_width) / float(width)
        wanted = (int(max_width), max(1, round(height * scale)))
        notes.append(
            f"Reduced from {width:,} to {wanted[0]:,} pixels wide. An oblique "
            "sheet has no vertical scale to resolve, so the extra pixels would "
            "only be a larger copy of the same picture.")
    else:
        wanted = (width, height)
        if width < height:
            notes.append(
                "A window taller than it is wide is mostly hidden behind "
                "itself once tilted. A wider, shallower one shows more of its "
                "ground.")

    # Sampled at the size the camera will actually use rather than at the
    # sheet's and reduced afterwards: one resampling instead of two, and a full
    # 8K elevation field is a quarter of a gigabyte nobody needed.
    source = Source(world_dir)
    elevation, metres = sheet_elevation(
        source, {**manifest,
                 "resolution": {"width": wanted[0], "height": wanted[1]}})

    sheet = flatten({**manifest, "layers": carried}, root)
    if sheet.size != wanted:
        sheet = sheet.resize(wanted, Image.Resampling.LANCZOS)

    if ((manifest.get("window") or {}).get("whole_world", True)
            and getattr(source, "sheet", None) is None):
        # A flat world's whole sheet has no poles to stretch.
        notes.append(
            "An equirectangular sheet stretches each pole across its whole "
            "width, so a whole-world panorama ends in a wall of polar ice "
            "rather than a horizon. A window away from the poles reads as "
            "terrain.")

    view = oblique.project_sheet(
        np.asarray(sheet), elevation, pitch_deg=pitch_deg,
        metres_per_pixel=metres, exaggeration=exaggeration,
        relief_share=relief_share, face_shade=face_shade,
        supersample=supersample,
        # The sea is flat. An ocean floor lifted with everything else is a
        # seascape with hills in it, and the saved bathymetry is real enough
        # that it would be a convincing one.
        sea_level=0.0,
        sky_share=(oblique.DEFAULT_SKY_SHARE if sky == "clear"
                   else OBLIQUE_SKY_SHARE))
    if sky != "clear":
        # Under the names, which stay crisp and unhazed above it.
        view["image"] = dress_sky(view["image"], sky, planet_palette.normalise(manifest.get("planet_palette")))
        notes.append(
            "The sky and the haze over the far ground are the camera's, like its "
            "side shading: decoration, not weather.")
    standing = None
    if upright_labels:
        if labels_document is None:
            notes.append(
                "This render has no place names to stand upright; draw it "
                "with the Labels layer to letter the tilted view.")
        else:
            standing = _stand_labels_upright(
                view, labels_document, np.maximum(elevation, 0.0),
                scale=wanted[0] / float(width), metres_per_pixel=metres)
            notes.append(standing["note"])

    target = os.path.join(root, OBLIQUE_FILENAME)
    # Both statements, in one Description. Someone who opens this file away
    # from CartoVox has to learn from the file itself that its vertical scale
    # is invented; the render's own statement does not say so, because for the
    # sheet it describes it is not true.
    honesty = dict(manifest.get("honesty") or {})
    honesty.setdefault("simulation", None)
    honesty.setdefault("render", None)
    honesty["statement"] = " ".join(
        part for part in (honesty.get("statement"), view["statement"]) if part)
    camera = {key: view[key] for key in (
        "pitch_deg", "exaggeration", "metres_per_pixel",
        "face_shade", "supersample")} | {"relief_share": relief_share}
    if standing is not None:
        # Only when asked, so a sheet with its names on the ground carries
        # exactly the description it always did.
        camera["upright_labels"] = True
    if sky != "clear":
        camera["sky"] = sky
    metadata = honesty_png_metadata(
        honesty, "Render Studio oblique view",
        extra={"render_bundle": os.path.basename(root), "oblique": camera})
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".oblique-", suffix=".png",
                                         dir=root, delete=False) as handle:
            temporary = handle.name
        Image.fromarray(view["image"], "RGBA").save(temporary, pnginfo=metadata)
        replace_file(temporary, target)
    finally:
        if temporary and os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass

    # And again in plain text beside it. A PNG text chunk is invisible to
    # almost everybody, and this is the one sheet in the bundle whose caveat
    # someone downstream has to read.
    with open(os.path.join(root, OBLIQUE_NOTES_FILENAME), "w",
              encoding="utf-8") as handle:
        handle.write("\n\n".join(
            ["CartoVox oblique view", "=" * 21, view["statement"], *notes]) + "\n")

    report = {
        "file": target,
        "size": {"width": view["size"][0], "height": view["size"][1]},
        "pitch_deg": view["pitch_deg"],
        "relief_share": relief_share,
        "face_shade": view["face_shade"],
        "exaggeration": view["exaggeration"],
        "metres_per_pixel": view["metres_per_pixel"],
        "supersample": view["supersample"],
        "relief_metres": float(np.max(np.maximum(elevation, 0.0))),
        "statement": view["statement"],
        "notes": notes,
    }
    if standing is not None:
        report["upright_labels"] = {key: standing[key] for key in (
            "standing", "hidden", "crowded", "off_frame")}
    return report


def _bundle_label_records(root: str, manifest: Mapping[str, Any]
                          ) -> Optional[Dict[str, Any]]:
    """A bundle's placed names, or None when its sheet letters none."""
    if not any(layer["id"] == "labels" for layer in manifest.get("layers", [])):
        return None
    path = os.path.join(root, manifest.get("label_records") or LABEL_RECORDS_FILENAME)
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise ValueError(
            "This render was drawn before names could stand upright. Draw it "
            "again in Render Studio to stand its names up.") from None
    except (OSError, ValueError) as exc:
        raise ValueError("This render's place names are unreadable") from exc


def _stand_labels_upright(view: Dict[str, Any], document: Mapping[str, Any],
                          ground: np.ndarray, *, scale: float,
                          metres_per_pixel: float) -> Dict[str, Any]:
    """Letter a tilted sheet with its names standing upright, in place.

    Each name keeps the place the plan sheet chose for it -- its anchor, the
    point it names -- and that point goes through `oblique.project_points`
    with the very frame `project_sheet` reported, so a name stands where the
    camera put its ground rather than somewhere near it. The name stands on a
    short tick rising from that point; a water name is centred on it, as on
    the plan sheet.

    Three kinds of name are left off, each counted: one whose point is hidden
    behind nearer terrain (a name standing on a mountainside would name the
    mountain), one whose point or lettering falls outside the frame, and one
    that would overprint a more important name -- the tilt squeezes rows
    together, so names the plan sheet set clear of each other can now meet.
    ``ground`` is the elevation the camera lifted, sea held flat, at the size
    of the tilted sheet; ``scale`` takes plan-sheet pixels to its pixels.
    """
    image = view["image"]
    out_rows, columns = image.shape[:2]
    rows = ground.shape[0]
    records = list(document.get("labels") or [])
    anchors = [(float(record["x"]) * scale, float(record["y"]) * scale)
               for record in records]

    def cell(column: float, row: float) -> Tuple[int, int]:
        return (int(min(max(math.floor(row), 0), rows - 1)),
                int(min(max(math.floor(column), 0), columns - 1)))

    heights = [float(ground[cell(column, row)]) for column, row in anchors]
    projected = (oblique.project_points(
        anchors, rows=rows, pitch_deg=view["pitch_deg"], elevations=heights,
        metres_per_pixel=metres_per_pixel, exaggeration=view["exaggeration"],
        top=view["top"]) if anchors else [])
    lift = ground * (view["exaggeration"] / max(float(metres_per_pixel), 1e-6))

    layer = Image.new("RGBA", (columns, out_rows), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    cache: Dict[str, Any] = {}
    boxes: List[Tuple[float, float, float, float]] = []
    counts = {"standing": 0, "hidden": 0, "crowded": 0, "off_frame": 0}
    chosen = []
    # The plan sheet placed these most important first; keep that order, so a
    # clash costs the lesser name.
    for record, (column, row), (px, py) in zip(records, anchors, projected):
        if not (0.0 <= column < columns and 0.0 <= py < out_rows):
            counts["off_frame"] += 1
            continue
        index_row, index_column = cell(column, row)
        nearer = np.arange(index_row + 1, rows)
        if nearer.size:
            # Nearer ground in this column standing above the point hides it:
            # the ridge in front of the valley.
            screen = (nearer * view["cos_pitch"] - lift[nearer, index_column]
                      - view["top"])
            if float(screen.min()) < py - 2.0:
                counts["hidden"] += 1
                continue
        size = max(8, round(int(record["size"]) * scale))
        font = _font_for(cache, size, record.get("font", "serif"))
        halo_width = max(1, round(int(record.get("halo_width", 1)) * scale))
        water = bool(record.get("water"))
        tick = 0.0 if water else max(2.0, size * 0.35)
        anchor = "mm" if water else "md"
        text_at = (px, py - tick)
        left, top, right, bottom = fallback_text_bbox(
            draw, text_at, str(record["name"]), font, anchor=anchor,
            stroke_width=halo_width)
        if left < 0 or right > columns or top < 0 or bottom > out_rows:
            counts["off_frame"] += 1
            continue
        pad = max(1.0, size * 0.12)
        box = (left - pad, top - pad, right + pad, bottom + pad)
        if any(box[0] < other[2] and box[2] > other[0]
               and box[1] < other[3] and box[3] > other[1] for other in boxes):
            counts["crowded"] += 1
            continue
        boxes.append(box)
        counts["standing"] += 1
        chosen.append((record, px, py, text_at, anchor, font, halo_width,
                       tick, size))

    # Far names first, so a nearer name is drawn over a farther one, as the
    # nearer ground is.
    for record, px, py, text_at, anchor, font, halo_width, tick, size in sorted(
            chosen, key=lambda item: item[2]):
        ink = tuple(int(value) for value in record["ink"])
        halo = tuple(int(value) for value in record["halo"])
        if tick:
            stroke = max(1, round(size / 12))
            draw.line((px, py, px, py - tick), fill=halo, width=stroke + 2)
            draw.line((px, py, px, py - tick), fill=ink[:3] + (200,),
                      width=stroke)
        if record.get("marker_radius"):
            radius = max(1.5, float(record["marker_radius"]) * scale)
            draw.ellipse([px - radius, py - radius, px + radius, py + radius],
                         fill=INK + (255,), outline=(255, 255, 255, 210),
                         width=1)
        draw_fallback_text(draw, text_at, str(record["name"]), font, ink,
                           anchor=anchor, stroke_width=halo_width, stroke_fill=halo)

    lettering = np.array(layer)
    opacity = float(document.get("opacity", 1))
    if opacity < 1.0:
        lettering[..., 3] = np.rint(lettering[..., 3] * opacity).astype(np.uint8)
    view["image"] = np.array(Image.alpha_composite(
        Image.fromarray(image, "RGBA"), Image.fromarray(lettering, "RGBA")))

    left_off = [f"{counts[key]:,} {words}" for key, words in (
        ("hidden", "hidden behind nearer ground"),
        ("crowded", "crowded out by more important names"),
        ("off_frame", "outside the picture")) if counts[key]]
    note = (f"Names stand upright on the ground they name: "
            f"{counts['standing']:,} drawn where the camera moved their "
            "places to.")
    if left_off:
        note += " Left off: " + ", ".join(left_off) + "."
    return {**counts, "note": note}


def world_stamp(world_dir: str) -> List[Tuple[str, int, int]]:
    """Every file a sheet could be drawn from, by size and modification
    time: the world's own files and folders, leaving out hidden caches and
    finished renders. Any edit rewrites one of them."""
    rows: List[Tuple[str, int, int]] = []
    root = os.path.abspath(world_dir)
    for folder, names, files in os.walk(root):
        names[:] = sorted(name for name in names if not name.startswith(".")
                          and not (folder == root and name == RENDERS_DIRNAME))
        for name in sorted(files):
            if name.startswith("."):
                continue
            path = os.path.join(folder, name)
            try:
                stat = os.stat(path)
            except OSError:
                continue
            rows.append((os.path.relpath(path, root), int(stat.st_size), int(stat.st_mtime_ns)))
    return rows


def preview_key(world_dir: str, plan_data: Mapping[str, Any]) -> str:
    """What names one preview picture: the plan (every choice the sheet is
    drawn with, its textures' files included) and the world's files."""
    from . import render_cache
    textures = []
    for slot, entry in sorted((plan_data.get("_resolved_textures") or {}).items()):
        path = (entry or {}).get("path")
        try:
            stat = os.stat(path) if path else None
        except OSError:
            stat = None
        textures.append((slot, path, None if stat is None else (stat.st_size, stat.st_mtime_ns)))
    choices = {key: value for key, value in plan_data.items()
               if not str(key).startswith("_") and key != "world_dir"}
    return render_cache.key("render-studio-preview", PREVIEW_DRAW_VERSION,
                            json.dumps(choices, sort_keys=True, default=str),
                            textures, world_stamp(world_dir))


def preview(world_dir: str, out_path: str, *, width: int = 1024,
            **options) -> Dict[str, Any]:
    """A small flattened sheet of exactly the render that was asked for.

    Rendered through the same code at a smaller size rather than by shrinking
    a finished sheet, so what an author approves is the composition they will
    get — a downscaled 16K sheet would show line weights and label density that
    the real output does not have.
    """
    import io
    import tempfile
    from . import render_cache

    # A sheet asked for narrower than the preview (a style swatch) is drawn
    # at its own width; every named size is wider and keeps the preview's.
    asked = options.pop("resolution", None)
    if asked is not None:
        try:
            width = min(int(width), resolution_width(asked))
        except (TypeError, ValueError):
            pass
    options.pop("plan", None)
    preview_plan = plan(world_dir, resolution=int(width), **options)

    def draw() -> bytes:
        with tempfile.TemporaryDirectory() as scratch:
            manifest = render(world_dir, scratch, plan=preview_plan)
            sheet = flatten(manifest, scratch)
        buffer = io.BytesIO()
        sheet.save(buffer, format="PNG")
        return buffer.getvalue()
    # Kept per world (world/render_cache.py): a second look at a style, or
    # the swatches of every art direction, costs nothing until the world or
    # the composition changes.
    key = preview_key(world_dir, preview_plan)
    body = render_cache.cached(
        world_dir, key, draw, keep=lambda: preview_key(world_dir, preview_plan) == key)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "wb") as handle:
        handle.write(body)
    return {"path": out_path, "width": preview_plan["resolution"]["width"],
            "height": preview_plan["resolution"]["height"],
            "honesty": preview_plan["honesty"],
            "layers": preview_plan["layers"],
            "empty_layers": preview_plan["empty_layers"]}


#: Layers whose presence on the sheet changes how other layers are drawn:
#: settlements move the labels, the neatline moves the furniture inward, a
#: scene changes the canvas, and an artwork layer turns the Illustrated inks.
PRESENCE_READ_LAYERS = frozenset({"settlements", "border", "scene", "scene_grid"}) \
    | map_illustration.ARTWORK_LAYERS

#: Layers drawn from another layer's style as well as their own, so a live
#: preview draws them again with it (web/render-live-preview.js); "*" is
#: every layer. The furniture letters itself like the names and captions
#: and keeps inside the neatline (map_furniture.Look), the legend draws
#: every layer's swatch, and the names stand clear of the settlements'
#: symbols (cartography.painted_label_marks). Every other layer reads only
#: its own style and the composition's settings.
STYLE_READS: Dict[str, Tuple[str, ...]] = {
    **{layer: ("labels", "captions", "border") for layer in map_furniture.LAYERS},
    "legend": ("*",),
    "labels": ("settlements",),
}


def live_colour(plan_data: Mapping[str, Any], layer_id: str) -> Optional[str]:
    """How the browser may lay this layer's chosen colour itself ("tint" or
    "flat", as `cartography.finish_layer` does), or None where the colour is
    part of the drawing. An Illustrated sheet under another look moves the
    coastline's ink (`map_illustration.look_ink`), so that colour stays here."""
    kind = cartography.colour_finish(plan_data, layer_id)
    if layer_id == "coastline" and map_illustration._sheet_ink(plan_data) is not None:
        return None
    return kind


def _drawn_layer(pixels: np.ndarray, plan_data: Dict[str, Any], layer_id: str) -> np.ndarray:
    """`finish_layer` without the parts the browser lays on: opacity always,
    and the colour where `live_colour` lets the browser choose it."""
    if live_colour(plan_data, layer_id):
        return np.array(pixels, copy=True)
    appearance = plan_data["appearance"]
    styles = appearance.get("layer_styles") or {}
    spec = {key: value for key, value in (styles.get(layer_id) or {}).items() if key != "opacity"}
    opaque = {**plan_data, "appearance": {**appearance, "layer_styles": {**styles, layer_id: spec}}}
    return cartography.finish_layer(pixels, opaque, layer_id)


def preview_layers(world_dir: str, *, width: int = 1024, only: Optional[Iterable[str]] = None,
                   **options) -> Tuple[Dict[str, Any], List[np.ndarray]]:
    """The preview's layers as drawn, for the browser to finish and flatten.

    The same sheet `preview` draws, stopped short of each layer's colour,
    opacity and blend and of the sheet's filter: those are what an author
    tweaks most, and none of them moves a pixel of the drawing, so the
    browser lays them on (web/render-live-preview.js) and a tweak is
    painted at once. Anything else asks for new layers. `only` draws just
    those of the sheet's layers, for one the browser has not seen yet.
    """
    options.pop("resolution", None)
    options.pop("plan", None)
    plan_data = plan(world_dir, resolution=int(width), **options)
    source, tiles, noise = _drawing_setup(plan_data)
    width = plan_data["resolution"]["width"]
    height = plan_data["resolution"]["height"]
    wanted = set(only) if only is not None else None
    cache: Dict[str, Any] = {}
    sheets: List[np.ndarray] = []
    entries: List[Dict[str, Any]] = []
    for spec in plan_data["layers"]:
        layer_id = spec["id"]
        if wanted is not None and layer_id not in wanted:
            continue
        sheet = np.zeros((height, width, 4), dtype=np.uint8)
        for tile in tiles:
            pixels = render_tile(source, plan_data, layer_id, tile, noise=noise,
                                 cache=cache, finish=_drawn_layer)
            sheet[tile["y"]:tile["y"] + tile["height"],
                  tile["x"]:tile["x"] + tile["width"]] = pixels
        sheets.append(sheet)
        entries.append({"id": layer_id, "blend": spec.get("blend") or "normal",
                        "colour": live_colour(plan_data, layer_id)})
    chosen = plan_data["layer_ids"]
    shared = LAYER_IDS if "legend" in chosen else sorted(PRESENCE_READ_LAYERS)
    header = {"width": width, "height": height, "layer_ids": chosen,
              "catalog_order": list(LAYER_IDS), "layers": entries,
              "shared": list(shared),
              # The legend's swatches are drawn in the layers' own colours.
              "colour_read": "legend" in chosen,
              # What else to draw again when a layer's style changes.
              "style_reads": {layer: list(STYLE_READS[layer]) for layer in chosen if layer in STYLE_READS},
              "honesty": plan_data["honesty"], "empty_layers": plan_data["empty_layers"]}
    return header, sheets


def archive(bundle_dir: str, zip_path: str) -> str:
    """Pack a bundle for handing to somebody else, manifest and all."""
    import zipfile

    root = os.path.abspath(bundle_dir)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as bundle:
        for base, _dirs, files in os.walk(root):
            for name in sorted(files):
                full = os.path.join(base, name)
                bundle.write(full, os.path.relpath(full, root))
    return zip_path


RENDERS_DIRNAME = "renders"
_NAME_SAFE = "abcdefghijklmnopqrstuvwxyz0123456789-_"


def render_dirname(base: str, width: int, suffix: str = "") -> str:
    """A predictable, filesystem-safe folder name for one render."""
    stem = f"{base}-{int(width)}px"
    if suffix:
        stem += "-" + suffix
    return "".join(
        character if character in _NAME_SAFE else "-"
        for character in stem.lower().strip())[:64] or "render"


def renders_dir(world_dir: str) -> str:
    return os.path.join(world_dir, RENDERS_DIRNAME)


def resolve_render(world_dir: str, name: str) -> str:
    """Resolve a render folder without letting a name walk out of the world."""
    root = os.path.realpath(renders_dir(world_dir))
    candidate = os.path.realpath(os.path.join(root, str(name)))
    if os.path.dirname(candidate) != root:
        raise ValueError("invalid render name")
    return candidate


def list_renders(world_dir: str) -> List[Dict[str, Any]]:
    """Every finished render beside this world, newest first."""
    root = renders_dir(world_dir)
    found: List[Dict[str, Any]] = []
    try:
        names = os.listdir(root)
    except OSError:
        return found
    for name in names:
        manifest_path = os.path.join(root, name, "render_manifest.json")
        if not os.path.isfile(manifest_path):
            continue
        try:
            with open(manifest_path, encoding="utf-8") as handle:
                manifest = json.load(handle)
        except (OSError, ValueError):
            continue
        total = 0
        for base, _dirs, files in os.walk(os.path.join(root, name)):
            for filename in files:
                try:
                    total += os.path.getsize(os.path.join(base, filename))
                except OSError:
                    pass
        found.append({
            "name": name,
            "base": manifest.get("base"),
            "resolution": manifest.get("resolution"),
            "tiled": bool(manifest.get("tiled")),
            "layers": [entry["id"] for entry in manifest.get("layers", [])],
            "statement": (manifest.get("honesty") or {}).get("statement", ""),
            "simulation": (manifest.get("honesty") or {}).get("simulation", {}),
            "coordinates": manifest.get("coordinates"),
            "window": manifest.get("window"),
            "showcase_review": (manifest.get("appearance") or {}).get(
                "showcase_review"),
            "viewable": not bool(manifest.get("tiled")),
            # The oblique camera needs one flattened sheet and saved terrain
            # beneath it; an author scene has neither.
            "tiltable": (not bool(manifest.get("tiled"))
                         and (manifest.get("coordinates") or {}).get("space")
                         != "local"),
            "bytes": total,
            "modified": os.path.getmtime(manifest_path),
        })
    found.sort(key=lambda entry: entry["modified"], reverse=True)
    return found


def catalog(texture_root: Optional[str] = None) -> Dict[str, Any]:
    """Everything the UI needs to offer a render, with nothing world-specific."""
    from .map_appearance import style_options
    return {
        "resolutions": [dict(entry) for entry in RESOLUTIONS],
        "bases": [dict(entry) for entry in BASES],
        "layers": [dict(entry) for entry in LAYERS],
        "texture_slots": list(TEXTURE_SLOTS),
        "textures": list_textures(texture_root),
        "textures_dir": textures_root(texture_root),
        "tile_size": TILE_SIZE,
        "single_image_max_width": SINGLE_IMAGE_MAX_WIDTH,
        "recipes": list(cartography.RECIPES),
        "appearance_defaults": cartography.DEFAULTS,
        "object_symbols": map_objects.SYMBOLS,
        "object_defaults": map_objects.DEFAULT,
        "scene_defaults": map_scene.DEFAULT,
        "lighting_defaults": map_lighting.DEFAULT,
        "scene_sun_defaults": scene_height.DEFAULT,
        "scene_sun_qualities": sorted(scene_height.MAX_SHADOW_STEPS),
        "painting": map_painting.stamp_catalog(),
        "art_directions": list(cartography.ART_DIRECTIONS),
        "showcase_briefs": list(cartography.SHOWCASE_BRIEFS),
        "showcase_correction_areas": list(cartography.SHOWCASE_CORRECTION_AREAS),
        "map_styles": style_options(),
        "filters": list(cartography.FILTERS),
        "blends": list(cartography.SHEET_BLENDS),
        "line_styles": cartography.line_style_catalog(),
        "furniture": map_furniture.catalog(),
        "paper": paper_texture.catalog(),
    }
