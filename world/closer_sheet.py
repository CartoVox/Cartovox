"""Render Studio on a continent, region or disc map: the sheet's own art.

The World map's Render Studio composes a sheet from the World map's cells.
A closer map's sheet is the large map of that map (world/large_maps.py),
drawn on its own ground at its own detail; this module gives that sheet the
three things a composition adds to it and the camera that tilts it:

* an art direction (``world/cartography.py ART_DIRECTIONS``): the World
  direction's map look and its inks for the coast, rivers, borders, roads
  and names, so a continent drawn "Engraved" is engraved as the World map is;
* painting, stamps and artwork (``world/map_painting.py``): the same stroke
  records the World map's sheet keeps, in percentages of this sheet, drawn by
  the same functions the browser draws them with
  (``web/closer-sheet.js``), so the export lays the painting the editor shows,
  at any size;
* the tilted camera (``world/oblique.py``) over the finished sheet, standing
  on this map's own ground sampled at the sheet's pixels.

The painting a sheet keeps is the author's and lives in ``render_sheets/``,
one file a map: a region's levels share it, since a stroke is a place on the
region, not a cell of one level. A stroke's points are kept as places on the
ground: the file records the plane its percentages were drawn on (``ground``:
the frame's centre, sphere and corners), and reading it lays every point
through latitude and longitude onto the map's frame as it is now, so a
rebuild that reframes a continent, or a region's other level, carries the
painting with the ground under it.
"""
from __future__ import annotations

import math
import os
import re
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
from PIL import Image

from .cartography import ART_DIRECTIONS, ART_DIRECTION_IDS

FOLDER = "render_sheets"
#: The one drawing layer a closer sheet paints on.
LAYER = "base"
#: The tilted view's picture, at most this many pixels: the World map's own
#: cap (``render_studio.MAX_OBLIQUE_WIDTH`` across a 2:1 sheet), so a square
#: disc is tilted with the same memory as a whole world.
OBLIQUE_PIXELS = 4096 * 2048
OBLIQUE_FILENAME = "oblique.png"
#: Layers drawn flat on the paper, left out of the tilt as the World map's
#: camera leaves its scale bar, compass and graticule.
FLAT_LAYERS = ("furniture", "graticule")


# ---------------------------------------------------------------------------
# What a sheet keeps
# ---------------------------------------------------------------------------

def _direction(identifier: Optional[str]) -> Optional[Dict[str, Any]]:
    return next((item for item in ART_DIRECTIONS if item["id"] == identifier), None)


def clean(value: Any) -> Dict[str, Any]:
    """A sheet's art direction, painting and artwork, checked."""
    from . import map_art, map_painting
    value = value if isinstance(value, Mapping) else {}
    direction = str(value.get("art_direction") or "")
    if direction and direction not in ART_DIRECTION_IDS:
        raise ValueError("Choose one of the art directions")
    assets = map_art.clean_assets(value.get("assets") or [])
    painting = map_painting.clean(value.get("painting") or [], (LAYER,),
                                  [asset["id"] for asset in assets])
    return {"art_direction": direction, "painting": painting, "assets": assets}


def key(subject: Mapping[str, Any]) -> str:
    """The file a map's sheet is kept in: a region's levels share one."""
    if subject.get("kind") == "continent":
        return f"continent-{int(subject['number'])}"
    if subject.get("kind") == "region" and re.fullmatch(r"r[0-9a-f]{10,40}", str(subject.get("id"))):
        return f"region-{subject['id']}"
    raise ValueError("A sheet belongs to a continent or a region map")


def _path(world_dir: str, subject: Mapping[str, Any]) -> str:
    return os.path.join(world_dir, FOLDER, key(subject) + ".json")


def frame_of(world_dir: str, subject: Mapping[str, Any]):
    """The map's frame as it is now, which a sheet's percentages are of; None
    where the map cannot be framed (no world, an unbuilt region)."""
    from .continents import ContinentsUnavailable
    try:
        if subject.get("kind") == "continent":
            from .continent_views import _frame
            return _frame(world_dir, int(subject["number"]))
        from . import region_maps as rm
        plan = rm.plan_level(world_dir, rm.read_spec(world_dir, str(subject["id"])),
                             str(subject.get("level") or "standard"))
        return plan["steps"][-1].frame
    except (ContinentsUnavailable, OSError, KeyError, LookupError, TypeError, ValueError):
        return None


def plane(frame) -> Dict[str, float]:
    """The ground a sheet's percentages are of: the frame's projection and
    corners (km on its plane)."""
    return {"lat0": float(frame.lat0), "lon0": float(frame.lon0), "radius_km": float(frame.radius_km),
            "x_min_km": float(frame.x_min_km), "y_max_km": float(frame.y_max_km),
            "width_km": float(frame.w * frame.cell_km), "height_km": float(frame.h * frame.cell_km)}


def _plane_of(value: Any) -> Optional[Dict[str, float]]:
    if not isinstance(value, Mapping):
        return None
    try:
        out = {name: float(value[name]) for name in
               ("lat0", "lon0", "radius_km", "x_min_km", "y_max_km", "width_km", "height_km")}
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in out.values()) or min(
            out["radius_km"], out["width_km"], out["height_km"]) <= 0 or abs(out["lat0"]) > 90:
        return None
    return out


def reproject(painting: List[Dict[str, Any]], old: Mapping[str, float],
              new: Mapping[str, float]) -> List[Dict[str, Any]]:
    """Strokes drawn in percentages of the ``old`` plane's sheet, as
    percentages of the ``new`` one's: each point through its latitude and
    longitude, each size as the same ground width. Points that land off the
    new sheet are left out, and strokes left with none."""
    from .frames import LAEAFrame
    if all(abs(float(old[name]) - float(new[name])) < 1e-9 for name in old):
        return painting
    before = LAEAFrame(old["lat0"], old["lon0"], 1.0, 1, 1, old["radius_km"],
                       x_min_km=old["x_min_km"], y_max_km=old["y_max_km"])
    after = LAEAFrame(new["lat0"], new["lon0"], 1.0, 1, 1, new["radius_km"],
                      x_min_km=new["x_min_km"], y_max_km=new["y_max_km"])
    same_plane = all(abs(float(old[name]) - float(new[name])) < 1e-9
                     for name in ("lat0", "lon0", "radius_km"))
    out = []
    for stroke in painting:
        points = np.asarray(stroke["points"], dtype=float).reshape(-1, 3)
        x = old["x_min_km"] + points[:, 0] / 100.0 * old["width_km"]
        y = old["y_max_km"] - points[:, 1] / 100.0 * old["height_km"]
        if not same_plane:
            lat, lon = before.inverse_km(x, y)
            x, y = after.forward_km(lat, lon)
        px = (np.asarray(x, dtype=float) - new["x_min_km"]) / new["width_km"] * 100.0
        py = (new["y_max_km"] - np.asarray(y, dtype=float)) / new["height_km"] * 100.0
        on = np.isfinite(px) & np.isfinite(py) & (px >= 0) & (px <= 100) & (py >= 0) & (py <= 100)
        if not on.any():
            continue
        size = float(stroke["size"]) * old["width_km"] / new["width_km"]
        out.append({**stroke, "size": min(max(size, .05), 25.0),
                    "points": [[float(a), float(b), float(p)]
                               for a, b, p in zip(px[on], py[on], points[on, 2])]})
    return out


def load(world_dir: str, subject: Mapping[str, Any]) -> Dict[str, Any]:
    """The sheet kept for a map, its painting on the map's frame as it is
    now; an empty one when none is."""
    from .manifest import read_json
    kept = read_json(_path(world_dir, subject), None)
    try:
        sheet = clean(kept)
    except ValueError:
        # A file edited by hand into something unreadable starts again
        # rather than closing the map's Render Studio.
        return clean(None)
    drawn_on = _plane_of(kept.get("ground")) if sheet["painting"] else None
    frame = frame_of(world_dir, subject) if drawn_on else None
    if frame is not None:
        sheet["painting"] = reproject(sheet["painting"], drawn_on, plane(frame))
    return sheet


def save(world_dir: str, subject: Mapping[str, Any], value: Any) -> Dict[str, Any]:
    """Keep a map's sheet, with the ground its painting was drawn on."""
    from .manifest import atomic_write_json
    sheet = clean(value)
    path = _path(world_dir, subject)
    folder = os.path.dirname(path)
    if os.path.islink(folder):
        raise ValueError("Render sheets must be stored inside their world")
    os.makedirs(folder, exist_ok=True)
    frame = frame_of(world_dir, subject)
    atomic_write_json(path, {**sheet, "ground": plane(frame)} if frame is not None else sheet)
    return sheet


# ---------------------------------------------------------------------------
# The art direction
# ---------------------------------------------------------------------------

def direction_look(identifier: Optional[str]) -> Optional[str]:
    """The map look an art direction draws the ground in, or None."""
    direction = _direction(identifier)
    return direction["world"]["appearance"]["map_style"] if direction else None


def direction_inks(identifier: Optional[str]) -> Dict[str, Any]:
    """The direction's inks for the sheet's lines and names, as the large
    map draws them (``rgba`` strings and a lettering look); empty for none."""
    direction = _direction(identifier)
    if direction is None:
        return {}
    styles = direction["world"]["appearance"]["layer_styles"]

    def ink(layer: str, alpha: float) -> str:
        colour = styles[layer]["color"].lstrip("#")
        r, g, b = (int(colour[i:i + 2], 16) for i in (0, 2, 4))
        return f"rgba({r}, {g}, {b}, {alpha})"

    labels = styles["labels"]
    return {
        "river": ink("rivers", 0.9),
        "coast": ink("coastline", round(0.4 + 0.5 * float(styles["coastline"].get("opacity", 1.0)), 3)),
        "border": ink("borders", 0.85),
        "road": ink("roads", 0.85),
        "lettering": {"ink": labels["color"], "water": labels["water_color"],
                      "halo": labels["halo_color"]},
    }


# ---------------------------------------------------------------------------
# The painting
# ---------------------------------------------------------------------------

def sheet_ratio(frame) -> float:
    """Height over width of a closer map's sheet, from its frame rather than
    its pixels, so a stroke's spacing is the same at every size."""
    return float(frame.h) / float(frame.w)


class Painter:
    """A sheet's painting laid over blocks of its pixels, each exactly as
    the whole sheet would have it there (``map_painting.draw_layer``)."""

    def __init__(self, sheet: Mapping[str, Any], width: int, height: int, ratio: float, style: str):
        self.strokes = list(sheet.get("painting") or [])
        self.plan = {"appearance": {"painting": self.strokes, "assets": list(sheet.get("assets") or []),
                                    "map_style": style},
                     "resolution": {"width": int(width), "height": int(height)},
                     "layer_ids": [], "map_style": style, "sheet_ratio": float(ratio)}
        self.cache: Dict[str, Any] = {}
        if self.plan["appearance"]["assets"]:
            from .map_art import ArtReader
            self.cache["map_art_reader"] = ArtReader(self.plan["appearance"]["assets"], None)

    def __bool__(self) -> bool:
        return bool(self.strokes)

    def layer(self, x0: int, y0: int, width: int, height: int) -> Image.Image:
        """The painting over one block, on a transparent picture."""
        from .map_painting import draw_layer
        window = SimpleNamespace(plan=self.plan, size=(width, height), origin=(int(x0), int(y0)))
        return draw_layer(Image.new("RGBA", (int(width), int(height))), window, LAYER, self.cache)

    def paint(self, rgb: np.ndarray, x0: int, y0: int) -> np.ndarray:
        """``rgb`` (a block whose first pixel is ``x0``, ``y0`` of the sheet)
        with the painting laid over it."""
        if not self.strokes:
            return rgb
        layer = self.layer(x0, y0, rgb.shape[1], rgb.shape[0])
        if layer.getbbox() is None:
            return rgb
        base = Image.fromarray(np.ascontiguousarray(rgb), "RGB").convert("RGBA")
        base.alpha_composite(layer)
        return np.asarray(base.convert("RGB"))


# ---------------------------------------------------------------------------
# The tilted camera
# ---------------------------------------------------------------------------

def oblique_long_px(width: int, height: int, long_px: int) -> int:
    """The long side a tilted view of a ``width`` by ``height`` sheet is
    drawn at: no larger than the sheet, nor than :data:`OBLIQUE_PIXELS`."""
    shrink = min(1.0, math.sqrt(OBLIQUE_PIXELS / float(max(width * height, 1))))
    return max(256, int(math.floor(long_px * shrink)))


def sheet_ground(subject, layout) -> np.ndarray:
    """The map's signed height (metres, sea below zero) at every pixel of
    ``layout``: its finest built ground where there is some, else its cells,
    sampled where the raster samples them."""
    from . import continent_views as cv
    from .large_maps import CHUNK_PX, _pixel_cells, _window
    out = np.zeros((layout.height, layout.width), dtype=np.float32)
    for y0, rows_px in layout.bands():
        rows = _pixel_cells(y0, rows_px, layout.scale)
        for x0 in range(0, layout.width, CHUNK_PX):
            cols = _pixel_cells(x0, min(CHUNK_PX, layout.width - x0), layout.scale)
            finer = subject.finer_signed(rows, cols, layout.scale) if len(rows) > 1 and len(cols) > 1 else None
            if finer is None:
                window = _window(rows, cols, layout.frame)
                field = subject.cells(["_signed"], window)["_signed"]
                finer = cv.sample(field, rows - window[0], cols - window[2])
            out[y0:y0 + rows_px, x0:x0 + len(cols)] = finer
    return out


def past_edge(subject, layout) -> Optional[np.ndarray]:
    """A disc's pixels past its Edge, which a round sheet draws as paper and
    a tilted one keeps flat; None for any other map."""
    disc = getattr(subject, "disc", None)
    if disc is None:
        return None
    from .disc_worlds import EDGE_BAND_MIN_PX, EDGE_BAND_SHARE
    from .large_maps import _pixel_cells
    f = layout.frame
    x = f.x_min_km + (_pixel_cells(0, layout.width, layout.scale) + 0.5) * f.cell_km
    y = f.y_max_km - (_pixel_cells(0, layout.height, layout.scale) + 0.5) * f.cell_km
    rim = float(disc["rim_km"])
    band = max(rim * EDGE_BAND_SHARE, EDGE_BAND_MIN_PX * layout.km_per_px())
    return np.hypot(x[None, :], y[:, None]) > rim + 2.0 * band


def oblique(world_dir: str, export_id: str, *, pitch_deg: float, relief_share: float,
            face_shade: float, sky: str = "clear") -> Dict[str, Any]:
    """Tilt a finished closer-map sheet and write the picture beside it.

    The sheet is drawn again for the camera, at most :data:`OBLIQUE_PIXELS`
    and without its paper furniture (title, scale bar, north arrow and
    graticule), which bending over a hill would make untrue; its ground,
    lines, names and painting are the export's own.
    """
    import tempfile
    from . import oblique as camera
    from .large_maps import Layout, export, export_dir, subject_for
    from .manifest import read_json
    from .render_studio import OBLIQUE_SKIES, OBLIQUE_SKY_SHARE, dress_sky
    from .windows_safe import replace_file
    if sky not in OBLIQUE_SKIES:
        raise ValueError("sky must be one of " + ", ".join(OBLIQUE_SKIES))
    folder = export_dir(world_dir, export_id)
    meta = read_json(os.path.join(folder, "export.json"), None)
    if not meta:
        raise FileNotFoundError("This large map is not available. Export it again.")
    request = dict(meta["request"])
    subject = subject_for(world_dir, request["subject"])
    full = Layout(subject.frame, request["long_px"], request["text_scale"])
    long_px = oblique_long_px(full.width, full.height, request["long_px"])
    shrink = long_px / float(request["long_px"])
    notes: List[str] = []
    dropped = [name for name in FLAT_LAYERS if name in request["layers"]]
    if dropped:
        notes.append("Left out of the tilt: the title, scale bar, north arrow and graticule. "
                     "They are drawn flat on the paper, not onto the ground; they are still on "
                     "the plan sheet.")
    if shrink < 1:
        notes.append(f"Drawn {long_px:,} pixels on its long side for the camera. A tilted sheet "
                     "has no vertical scale to resolve, so the extra pixels would only be a "
                     "larger copy of the same picture.")
    small = {**request, "long_px": long_px, "format": "png",
             "text_scale": request["text_scale"] * shrink,
             "layers": [name for name in request["layers"] if name not in FLAT_LAYERS]}
    layout = Layout(subject.frame, long_px, small["text_scale"])
    with tempfile.TemporaryDirectory(prefix="cartovox-sheet-tilt-") as scratch:
        drawn = os.path.join(scratch, "sheet.png")
        export(world_dir, small, drawn, subject=subject)
        with Image.open(drawn) as handle:
            sheet = np.asarray(handle.convert("RGBA")).copy()
    ground = sheet_ground(subject, layout)
    past = past_edge(subject, layout)
    if past is not None:
        # Past a disc's Edge is paper on a round sheet and falling water on
        # a square one: flat either way, not the hidden globe's ground.
        ground[past] = 0.0
    view = camera.project_sheet(sheet, ground, pitch_deg=pitch_deg,
                                metres_per_pixel=layout.km_per_px() * 1000.0,
                                relief_share=relief_share, face_shade=face_shade,
                                sea_level=0.0,
                                sky_share=(camera.DEFAULT_SKY_SHARE if sky == "clear"
                                           else OBLIQUE_SKY_SHARE))
    if sky != "clear":
        view["image"] = dress_sky(view["image"], sky)
        notes.append("The sky and the haze over the far ground are the camera's, like its side "
                     "shading: decoration, not weather.")
    target = os.path.join(folder, OBLIQUE_FILENAME)
    with tempfile.NamedTemporaryFile(prefix=".oblique-", suffix=".png", dir=folder,
                                     delete=False) as handle:
        temporary = handle.name
    try:
        Image.fromarray(view["image"], "RGBA").save(temporary)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"size": {"width": view["size"][0], "height": view["size"][1]},
            "pitch_deg": view["pitch_deg"], "relief_share": relief_share,
            "exaggeration": view["exaggeration"], "metres_per_pixel": view["metres_per_pixel"],
            "relief_metres": float(np.max(np.maximum(ground, 0.0))),
            "statement": view["statement"], "notes": notes}


def oblique_file(world_dir: str, export_id: str) -> str:
    """The tilted picture an export has, or FileNotFoundError."""
    from .large_maps import export_dir
    target = os.path.join(export_dir(world_dir, export_id), OBLIQUE_FILENAME)
    if not os.path.isfile(target):
        raise FileNotFoundError("This sheet has no tilted view yet")
    return target
