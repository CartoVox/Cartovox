"""An oblique camera: the map tilted until its terrain has a far side.

Every sheet CartoVox draws is a plan view -- straight down, no horizon, nothing
in front of anything else. Relief shading can say a mountain is there; only a
tilted camera can show you its face.

Why this warps the finished sheet rather than the layers
--------------------------------------------------------

The obvious implementation projects each layer as it is drawn. It is also the
wrong one: rivers, roads, borders, coastlines and settlements are separate
passes over separate geometry, and projecting each independently means eleven
chances for a river to leave its valley. Warping the *composited* sheet gives
registration for free -- whatever was on top of a piece of ground stays on top
of it, because it is the same pixel.

The cost is that lettering is carried with the ground it names, which is what a
hand-drawn panorama does and what a reader of one expects. A sheet that needs
upright names is rendered without the labels layer and lettered in the oblique
frame afterwards; `project_points` exists so that placement can use the same
transform rather than an approximation of it.

The projection
--------------

A tilt about the horizontal axis, north staying up:

    screen_x = column
    screen_y = row * cos(pitch) - elevation_in_pixels

Rows compress toward the horizon as the pitch rises, and terrain lifts out of
the sheet. Nothing converges: this is an oblique projection rather than a
perspective one, so a kilometre east is the same number of pixels wherever it
is on the sheet. That is the property worth keeping -- east-west distances stay
the map's own.

Painting front to back and keeping, per column, the highest pixel written so
far gives true occlusion: far ground is drawn only where it rises above
everything nearer, which is exactly what a ridge hiding a valley behind it
looks like.

The faces are marked as faces
-----------------------------

Between the ridge a column shows and the ground it hides there is a run of
pixels the plan sheet never contained. They are not map: they are the side of
the terrain, a surface no top-down drawing has a colour for. Filling them with
the ridge's own colour is the standard trick and it is already an invention, so
they are shaded -- which both reads as a cliff face and tells a reader which
pixels are ground and which are the camera's extrapolation. `face_shade=1.0`
turns that off and gets the bare smear.

This is a camera, not a model. It shows the terrain the simulation solved from
a different angle; it invents no geometry, and the horizon it produces is the
saved elevation and nothing else.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

#: Straight down to a low, panoramic angle. Beyond about 75 degrees the far
#: half of a map is a few pixels tall and the sheet stops being a map.
MAX_PITCH_DEGREES = 75.0

DEFAULT_PITCH_DEGREES = 58.0

#: How much taller than life the terrain stands, when nobody says. Real relief
#: is nearly flat at map scale -- a faithful camera on a whole world shows a
#: billiard ball -- so an oblique sheet is always exaggerated, and the only
#: question is whether the number is chosen or stumbled into. `exaggeration_for`
#: chooses it from the terrain; this is the fallback when there is no terrain to
#: ask.
DEFAULT_EXAGGERATION = 8.0

#: The share of the frame the highest point should stand in, when the
#: exaggeration is worked out from the terrain rather than given. A fifth is
#: about where a range reads as mountains and not yet as a cardboard cut-out.
DEFAULT_RELIEF_SHARE = 0.22

#: How dark the sides of the terrain go. Not a lighting model: a signal that
#: these pixels are the camera's, not the map's.
DEFAULT_FACE_SHADE = 0.62

#: Rows are painted onto whole pixels, so on a shallow slope several of them
#: land on the same one and the hillside comes out in horizontal terraces --
#: the scan lines of the camera, printed on the mountain. Projecting into a
#: frame this many times taller and averaging back removes them. Three is where
#: the terraces stop being visible; more only costs memory.
DEFAULT_SUPERSAMPLE = 3
MAX_SUPERSAMPLE = 4

#: A band of sky above the highest point, as a share of the finished frame. A
#: panorama whose tallest peak touches the top edge reads as a crop.
DEFAULT_SKY_SHARE = 0.07

#: Sky behind the horizon. Transparent, so a sheet can be composited onto
#: whatever paper or gradient the author is using.
SKY = (0, 0, 0, 0)


def _pitch(pitch_deg: float) -> float:
    return math.radians(min(max(float(pitch_deg), 0.0), MAX_PITCH_DEGREES))


def plan_projection(height: int, pitch_deg: float) -> Dict[str, float]:
    """The constants of the tilt, without needing any terrain."""
    pitch = _pitch(pitch_deg)
    return {"pitch_deg": float(pitch_deg), "cos_pitch": math.cos(pitch),
            "rows": int(height),
            "frame_rows": int(max(1, round(int(height) * math.cos(pitch))))}


def _lift_pixels(elevation: np.ndarray, metres_per_pixel: float,
                 exaggeration: float) -> np.ndarray:
    """Elevation as sheet pixels, at the sheet's own ground scale."""
    metres = max(float(metres_per_pixel), 1e-6)
    return np.asarray(elevation, dtype=np.float64) * float(exaggeration) / metres


def exaggeration_for(elevation, *, rows: int, pitch_deg: float,
                     metres_per_pixel: float,
                     share: float = DEFAULT_RELIEF_SHARE) -> float:
    """The multiplier that makes the highest point stand `share` of the frame.

    Asked for in the units an author actually has an opinion about. "Eight
    times life size" means nothing without knowing the scale of the sheet: at
    nineteen kilometres a pixel it is invisible, and at four hundred metres a
    pixel it is a wall. "A fifth of the picture" means the same thing on every
    sheet, and this returns the number that achieves it so the statement can
    still report what was done.
    """
    field = np.asarray(elevation, dtype=np.float64)
    if float(share) == 0:
        return 0.0
    relief = float(np.nanmax(field) - np.nanmin(field)) if field.size else 0.0
    if not math.isfinite(relief) or relief <= 0.0:
        return DEFAULT_EXAGGERATION
    frame = max(int(rows), 1) * math.cos(_pitch(pitch_deg))
    wanted = max(frame * float(share), 0.0)
    return max(wanted * max(float(metres_per_pixel), 1e-6) / relief, 0.0)


def project_points(points: Sequence[Sequence[float]], *, rows: int,
                   pitch_deg: float, elevations,
                   metres_per_pixel: float,
                   exaggeration: float = DEFAULT_EXAGGERATION,
                   top: float = 0.0) -> List[Tuple[float, float]]:
    """Project (column, row) sheet positions into the oblique frame.

    Given so that anything placed on the plan sheet -- a label anchor, a
    symbol, a legend leader -- can be put where the camera actually moved it,
    rather than somewhere that looks close.
    """
    columns = np.asarray([p[0] for p in points], dtype=np.float64)
    sheet_rows = np.asarray([p[1] for p in points], dtype=np.float64)
    lift = _lift_pixels(elevations, metres_per_pixel, exaggeration)
    cos_pitch = plan_projection(rows, pitch_deg)["cos_pitch"]
    return list(zip(columns, sheet_rows * cos_pitch - lift - top))


def _paint(sheet: np.ndarray, screen: np.ndarray, *, over: int, out_rows: int,
           top: float, face_shade: float, sky) -> np.ndarray:
    """Front to back, keeping the highest pixel written in each column.

    Far ground is drawn only where it rises above everything nearer, which is a
    ridge hiding the valley behind it.

    ``screen`` has `over` rows for every row of ``sheet``; the colours are read
    back through that rather than the sheet being stretched to match, because a
    supersampled 4K panorama is a hundred megabytes of repeated pixels for no
    information at all.
    """
    rows, columns = screen.shape

    out = np.empty((out_rows, columns, 4), dtype=sheet.dtype)
    out[...] = np.asarray(sky, dtype=sheet.dtype)

    index = np.arange(columns)
    ceiling = np.full(columns, out_rows, dtype=np.int32)
    for row in range(rows - 1, -1, -1):
        # A row at a time: the whole projection as integers would be another
        # copy of the largest array here.
        y = np.clip(np.rint(screen[row] - top), 0, out_rows - 1).astype(np.int32)
        visible = y < ceiling
        if not visible.any():
            continue
        colour = sheet[row // over]
        # The ground itself, exactly where the camera puts it.
        out[y[visible], index[visible]] = colour[visible]

        # Then the side of the terrain, down to whatever this column last
        # showed. These pixels are not on the map; they are the face the tilt
        # exposed, and they are shaded so that they read as one. This still
        # reads the old ceiling: it is the run being filled in.
        active = visible & (y + 1 < ceiling)
        if active.any():
            if face_shade < 1.0:
                face = colour.astype(np.float32)
                face[..., :3] *= face_shade
                face = face.astype(sheet.dtype)
            else:
                face = colour
            depth = 1
            while active.any():
                out[y[active] + depth, index[active]] = face[active]
                depth += 1
                active &= (y + depth) < ceiling
        ceiling = np.minimum(ceiling, np.where(visible, y, ceiling))
    return out


def _stretch(field: np.ndarray, rows: int) -> np.ndarray:
    """Resample a float field to `rows` rows, keeping every column.

    Smoothly, unlike the sheet beside it: repeating a colour row is invisible
    but repeating an elevation row puts the terraces straight back.
    """
    image = Image.fromarray(np.asarray(field, dtype=np.float32), mode="F")
    # `array` rather than `asarray`: a view of a PIL buffer is read-only, and
    # the caller builds the projection in place on top of this.
    return np.array(
        image.resize((field.shape[1], int(rows)), Image.Resampling.BICUBIC),
        dtype=np.float32)


def project_sheet(sheet: np.ndarray, elevation: np.ndarray, *,
                  pitch_deg: float = DEFAULT_PITCH_DEGREES,
                  metres_per_pixel: float = 1000.0,
                  exaggeration: Optional[float] = None,
                  relief_share: float = DEFAULT_RELIEF_SHARE,
                  sea_level: Optional[float] = None,
                  face_shade: float = DEFAULT_FACE_SHADE,
                  supersample: int = DEFAULT_SUPERSAMPLE,
                  sky_share: float = DEFAULT_SKY_SHARE,
                  sky=SKY) -> Dict[str, Any]:
    """Tilt a finished RGBA sheet, returning the image and its transform.

    ``sheet`` and ``elevation`` must describe the same ground at the same
    resolution: this is a camera moved over one picture, not a resampling of
    two.

    ``exaggeration`` of ``None`` asks `exaggeration_for` to pick one from the
    terrain. ``sea_level`` flattens everything at or below it, because an ocean
    floor lifted into a tilted view is a sea with hills in it.
    """
    sheet = np.asarray(sheet)
    if sheet.ndim != 3 or sheet.shape[2] != 4 or sheet.dtype != np.uint8:
        raise ValueError("An oblique view needs an 8-bit RGBA sheet")
    elevation = np.asarray(elevation, dtype=np.float64)
    if elevation.shape != sheet.shape[:2]:
        raise ValueError(
            "The elevation must cover the same ground as the sheet, at the "
            f"same size: {elevation.shape} against {sheet.shape[:2]}")
    if not 0.0 <= float(pitch_deg) <= MAX_PITCH_DEGREES:
        raise ValueError(
            f"Pitch must be between 0 and {MAX_PITCH_DEGREES:g} degrees")
    if not 0.0 <= float(face_shade) <= 1.0:
        raise ValueError("Face shade runs from 0 (black) to 1 (unshaded)")
    if not 0.0 <= float(relief_share) <= 1.0:
        raise ValueError("Relief must be a finite share between 0 and 1")
    if exaggeration is not None and (
            not math.isfinite(float(exaggeration)) or float(exaggeration) < 0):
        raise ValueError("Exaggeration must be a finite non-negative number")
    if not 0.0 <= float(sky_share) < 1.0:
        raise ValueError("The sky is a share of the frame, below 1")

    rows, columns = elevation.shape
    if sea_level is not None:
        elevation = np.maximum(elevation, float(sea_level))
    if exaggeration is None:
        exaggeration = exaggeration_for(
            elevation, rows=rows, pitch_deg=pitch_deg,
            metres_per_pixel=metres_per_pixel, share=relief_share)
    exaggeration = float(exaggeration)
    over = min(max(int(supersample), 1), MAX_SUPERSAMPLE)

    cos_pitch = plan_projection(rows, pitch_deg)["cos_pitch"]
    # Every quantity below is in the tall frame, which is the finished one
    # scaled by `over`: row indices, lift, sky band and the returned origin all
    # come back down by the same factor at the end.
    tall_rows = rows * over
    # Built in place and in float32 throughout. A supersampled 4K panorama is
    # a hundred million of these, and a spare copy is a hundred megabytes.
    screen = (_stretch(elevation, tall_rows) if over > 1
              else elevation.astype(np.float32))
    screen *= np.float32(-exaggeration * over
                         / max(float(metres_per_pixel), 1e-6))
    screen += (np.arange(tall_rows, dtype=np.float32)[:, None]
               * np.float32(cos_pitch))

    floor = float(np.floor(screen.min()))
    ground = float(np.ceil(screen.max())) - floor + 1.0
    air = round(ground * float(sky_share) / max(1.0 - float(sky_share), 1e-9))
    top = floor - air
    out_rows = int(max(1, ground + air))

    painted = _paint(sheet, screen, over=over, out_rows=out_rows, top=top,
                     face_shade=float(face_shade), sky=sky)
    del screen
    if over > 1:
        # Averaged rather than dropped: the terraces are an averaging problem.
        image = Image.fromarray(painted, "RGBA")
        image = image.resize((columns, max(1, round(out_rows / over))),
                             Image.Resampling.LANCZOS)
        # `array` rather than `asarray`, so the caller gets the same writable
        # image whichever path produced it.
        painted = np.array(image)
        out_rows = painted.shape[0]
        top /= over

    metres = float(metres_per_pixel)
    raised = (f"{exaggeration:,.0f}" if exaggeration >= 10.0
              else f"{exaggeration:.1f}")
    return {
        "image": painted,
        "top": top,
        "size": (columns, out_rows),
        "pitch_deg": float(pitch_deg),
        "cos_pitch": cos_pitch,
        "exaggeration": exaggeration,
        "metres_per_pixel": metres,
        "face_shade": float(face_shade),
        "supersample": over,
        # Said plainly because an oblique sheet is the one CartoVox output
        # whose vertical scale is not the horizontal one.
        "statement": (
            f"Oblique view, tilted {float(pitch_deg):g} degrees from vertical. "
            f"Terrain is raised {raised} times life size against a "
            f"ground scale of {metres:,.0f} m per pixel. East-west distances "
            "are the map's own; north-south ones are foreshortened and "
            "vertical ones are not to any scale. The shaded sides of the "
            "terrain are the camera's, not the map's: no top-down sheet has a "
            "colour for them. Nothing on this sheet is measurable off the "
            "page."),
    }
