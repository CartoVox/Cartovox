"""Mountain guide: the author says where the mountains go; the generator builds them.

"Here are my mountains, can you base YOUR mountains on my placement." Every
other way of asking for a range stamps one. The Sculptor's Mountains and
Ridge brushes add a Gaussian of metres along a stroke; a colour map's
mountain class is raised to a dome toward the middle of the painted patch
(world/map_intent.py ``apply_relief``); a coastline import borrows whatever
relief the seed's plates happened to raise, wherever they raised it. None of
those is a mountain belt: they have no strike, no parallel ranges, no
foothills and no valleys the way the generator's own orogens do.

A guide is a map of where, not of how high. Each cell carries a strength --
hills, mountains or high peaks -- and nothing else. The tectonics then build
the belt with the machinery they build their own collision belts with
(world/tectonics.py ``build_relief``):

* **Strike.** An elongated belt's axis is the crest line of its own distance
  from its edge; the distance from that axis is the across-strike coordinate,
  exactly as distance from a plate boundary is for a collision belt. A round
  patch has no strike of its own, so its ranges run parallel to the nearest
  plate boundary, the way the Tian Shan parallels the Himalaya a thousand
  kilometres from it: far-field compression sets the grain of an intraplate
  range.
* **Ranges.** The generator's range comb (``_range_comb``) is laid across that
  coordinate, with its en-echelon wander, stretch and along-strike rise and
  fall carried from the axis, so a belt is a system of parallel ranges with
  intermontane basins rather than one hump.
* **Foothills.** Uplift is full in the belt's core, falls to about half at the
  painted edge and runs out as foothills beyond it.
* **Valleys.** The uplift joins the orogen sum the upland dissection pass
  reads, so the belt is cut into ridges and valleys like any orogen; the
  glaciers, rivers and drainage repair downstream then wear it, and the
  climate raises its rain shadows.

Where the guide marks nothing the generator is still free to make ground, but
its own major ranges -- collision belts, Andean cordilleras and old fold belts
-- stand at ``OWN_RANGES_SHARE`` of their height away from the author's belts,
so they do not compete with them. A generated belt that runs along an author's
(within ``NEAR_KM``) is kept whole: that is the plates agreeing with the
author. ``own_ranges`` asks for the generator's ranges everywhere as well.

On an imported map the coastline and the ground are the author's, so the belt
is built as its own field in metres and laid on the imported land after the
import's height calibration (world/terrain_import.py); the calibrated ground
under it is first quieted, so the rank calibration cannot raise ranges the
guide did not ask for.

Four doors lead here. On an import's guide page a picture -- a transparent
PNG, marks on paper, or the page's own painted layer -- is read into strengths and
kept beside the foundation (``<foundation>.mountains.npz``). On a built world
the Sculptor's Mountain guide tool paints strokes; the whole layer is one
``elevation_nudges`` record, ``{"mode": "mountain_guide", "strokes": [...],
"own_ranges": bool}``, listed, switched off and undone like any edit. A
described region that asks for mountains or hills writes the same record for
its shape (world/region_briefs.py). In Create, before the world exists, the
World Brief carries marks painted on a blank sheet (``mountain_guide``):
every candidate card's tectonics build them, the search ranks cards by how
much of them their land covers (:func:`card_coverage`), and the new world
holds them as the Sculptor's record (:func:`materialise`). Every way the rebuild reads it before a
single boundary is classified, and the review measures the finished world
against it (:func:`review`). The import's guide travels with its foundation
through upgrades and rebuild snapshots (:func:`carry_sidecar`,
:func:`snapshot_arrays`).
"""
from __future__ import annotations

import io
import json
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

MODE = "mountain_guide"
SCHEMA_VERSION = 1
STRENGTHS = ("hills", "mountains", "high")
LEVELS = {"hills": 1, "mountains": 2, "high": 3}
STRENGTH_LABELS = {"hills": "Hills", "mountains": "Mountains", "high": "High peaks"}
#: How a picture's marks say their strength: one strength for every mark, or
#: darker (more inked) marks standing higher.
PICTURE_STRENGTHS = STRENGTHS + ("by-tone",)
#: Mean uplift of a marked belt's core, metres, by level (0 is unmarked).
#: Mountains sit near the mean of the generator's own collision belts below
#: their hold (``OROGEN_MEAN_KNEE_M``); high peaks near the hold's limit.
UPLIFT_M = (0.0, 800.0, 2600.0, 4100.0)
#: How far foothills run beyond the painted edge, km, by level.
FOOTHILL_KM = (0.0, 55.0, 90.0, 125.0)
#: Share of the core uplift standing at the painted edge.
EDGE_SHARE = 0.45
#: How high a marked cell must stand for the review to call it honoured, by
#: level: hills are honoured as hill country, the others as mountains.
HONOURED_M = (0.0, 400.0, 1500.0, 1500.0)
#: The generator's own major ranges keep this share of their height away from
#: the author's belts unless the guide asks for its ranges too.
OWN_RANGES_SHARE = 0.3
#: A generated belt this close (km) to a marked cell is kept whole; past the
#: far end it is quieted fully.
NEAR_KM = (100.0, 220.0)
#: Area over the area of a disc of the patch's own half-width: past this a
#: patch is a belt with a strike of its own.
BELT_ELONGATION = 2.0
#: Imported ground: calibrated land above this keeps this share of its height
#: above it, so the rank calibration raises no range of its own.
QUIET_KNEE_M = 900.0
QUIET_SHARE = 0.3
#: Limits on a painted layer, so a record stays replayable and small.
MAX_STROKES = 240
MAX_POINTS = 600
WIDTH_KM = (20.0, 1500.0)
DEFAULT_WIDTH_KM = 160.0
SIDECAR_SUFFIX = ".mountains.npz"
#: Picture reading: a mark is at least this inked (0 paper, 1 full ink).
INK_THRESHOLD = 0.3
#: Tone bands for "by-tone": up to the first is hills, the second mountains.
TONE_BANDS = (0.45, 0.78)
#: The tones the import page paints each strength in (grey, 0-255).
PAINT_GREY = {"hills": 175, "mountains": 95, "high": 15}
#: A marked belt is listed by itself in the review when it covers at least
#: this many cells; smaller specks only count toward the totals.
LISTED_CELLS = 4
LISTED_BELTS = 24
#: Why a marked belt was not honoured, by the review's code; the editor says
#: these in the reader's language.
REVIEW_REASONS = {
    "sea": ("most of it lies over the sea: a mountain guide raises ranges on land "
            "and does not move the coast"),
    "worn": "the hills were worn below 400 m by erosion and ice",
    "narrow": ("too narrow to stand at height here: widen the stroke, or build the "
               "world at a finer grid"),
}


def smoothstep(edge0, edge1, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

def is_guide(operation: Any) -> bool:
    return isinstance(operation, Mapping) and operation.get("mode") == MODE


def _point(raw: Any, index: int, stroke: int) -> Tuple[float, float]:
    try:
        lat = float(raw["lat"])
        lon = float(raw["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Mountain guide stroke {stroke + 1}, point {index + 1} "
                         "needs a latitude and longitude") from exc
    if not (math.isfinite(lat) and -90.0 <= lat <= 90.0
            and math.isfinite(lon) and -180.0 <= lon <= 180.0):
        raise ValueError(f"Mountain guide stroke {stroke + 1}, point {index + 1} "
                         "is not a point on the planet")
    return lat, lon


def validate(operation: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The record's strokes, checked; refuses one no rebuild could replay."""
    strokes = operation.get("strokes")
    if not isinstance(strokes, Sequence) or isinstance(strokes, (str, bytes)):
        raise ValueError("A mountain guide needs a list of painted strokes")
    if len(strokes) > MAX_STROKES:
        raise ValueError(f"A mountain guide holds at most {MAX_STROKES} strokes")
    out = []
    for number, stroke in enumerate(strokes):
        if not isinstance(stroke, Mapping):
            raise ValueError(f"Mountain guide stroke {number + 1} must be an object")
        points = stroke.get("points")
        if not isinstance(points, Sequence) or isinstance(points, (str, bytes)) or not points:
            raise ValueError(f"Mountain guide stroke {number + 1} needs at least one point")
        if len(points) > MAX_POINTS:
            raise ValueError(f"Mountain guide stroke {number + 1} has more than "
                             f"{MAX_POINTS} points")
        strength = str(stroke.get("strength") or "mountains")
        if strength not in STRENGTHS:
            raise ValueError(f"Mountain guide stroke {number + 1}: strength must be "
                             "hills, mountains or high")
        try:
            width = float(stroke.get("width_km", DEFAULT_WIDTH_KM))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Mountain guide stroke {number + 1} has an unusable width") from exc
        if not (math.isfinite(width) and WIDTH_KM[0] <= width <= WIDTH_KM[1]):
            raise ValueError(f"Mountain guide stroke {number + 1} needs a width of "
                             f"{WIDTH_KM[0]:g}-{WIDTH_KM[1]:g} km")
        row = {"points": [_point(raw, index, number) for index, raw in enumerate(points)],
               "width_km": width, "strength": strength}
        if stroke.get("fill") == "polygon":
            # A drawn shape, marked exactly (a described region's polygon).
            if len(points) < 3:
                raise ValueError(f"Mountain guide stroke {number + 1}: a filled shape "
                                 "needs at least three corners")
            row["fill"] = "polygon"
        out.append(row)
    return out


def from_edits(nudges: Sequence[Any]) -> List[Mapping[str, Any]]:
    """The enabled mountain guide records among a world's sculpt edits."""
    from .edit_schema import enabled_operations
    return [op for op in enabled_operations(list(nudges or [])) if is_guide(op)]


def _unit(lat: float, lon: float) -> np.ndarray:
    la, lo = math.radians(lat), math.radians(lon)
    return np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo),
                     math.sin(la)], dtype=np.float64)


def stroke_levels(grid, strokes: Sequence[Mapping[str, Any]]) -> np.ndarray:
    """Strengths painted by strokes, on the grid (0 unmarked, 1-3).

    A stroke marks every cell within half its width of the polyline through
    its points (one point marks a round patch). Each segment is measured only
    over the rows its corridor can reach, and where strokes cross the
    stronger one stands.
    """
    level = np.zeros((grid.h, grid.w), dtype=np.int8)
    lat_rows = np.asarray(grid.lat2d_deg[:, 0], dtype=np.float64)
    # A stroke narrower than a cell still marks the cells it passes over.
    cell_km = np.pi * float(grid.radius_km) / max(grid.h, 1)
    for stroke in strokes:
        value = LEVELS[stroke["strength"]]
        if stroke.get("fill") == "polygon":
            from .terrain_protection import polygon_mask, protection_polygon
            corners = protection_polygon(
                {"polygon": [{"lat": lat, "lon": lon} for lat, lon in stroke["points"]]},
                "A mountain guide shape")
            np.maximum(level, np.where(polygon_mask(grid, corners), value, 0).astype(np.int8),
                       out=level)
            continue
        half_km = max(float(stroke["width_km"]) * 0.5, 0.75 * cell_km)
        points = [_unit(lat, lon) for lat, lon in stroke["points"]]
        pairs = list(zip(points, points[1:])) or [(points[0], points[0])]
        lats = [lat for lat, _ in stroke["points"]]
        pad = math.degrees(half_km / float(grid.radius_km)) + 180.0 / grid.h
        rows = np.flatnonzero((lat_rows >= min(lats) - pad) & (lat_rows <= max(lats) + pad))
        if not rows.size:
            continue
        xyz = grid.xyz[rows[0]:rows[-1] + 1]
        best = np.full(xyz.shape[:2], np.inf)
        for start, end in pairs:
            chord = end - start
            chord_sq = float(np.dot(chord, chord))
            to_start = np.einsum("ijk,k->ij", xyz, start)
            if chord_sq <= 1e-18:
                cosine = np.clip(to_start, -1.0, 1.0)
            else:
                # The chord's nearest point, put back on the sphere: the
                # nearest point of the great-circle segment (world/range_brush.py).
                start_dot = float(np.dot(start, chord))
                to_chord = np.einsum("ijk,k->ij", xyz, chord)
                along = np.clip((to_chord - start_dot) / chord_sq, 0.0, 1.0)
                length = np.sqrt(np.maximum(
                    1e-18, 1.0 + 2.0 * along * start_dot + along * along * chord_sq))
                cosine = np.clip((to_start + along * to_chord) / length, -1.0, 1.0)
            np.minimum(best, np.arccos(cosine) * float(grid.radius_km), out=best)
        window = level[rows[0]:rows[-1] + 1]
        np.maximum(window, np.where(best <= half_km, value, 0).astype(np.int8), out=window)
    return level


# ---------------------------------------------------------------------------
# The import's picture
# ---------------------------------------------------------------------------

def options(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """How an import's mountain picture is read: its strength and whether the
    generator may raise its own ranges too."""
    strength = str(entry.get("strength") or "mountains")
    if strength not in PICTURE_STRENGTHS:
        raise ValueError("The mountain guide's strength must be hills, mountains, "
                         "high or by-tone")
    return {"strength": strength, "own_ranges": bool(entry.get("own_ranges")),
            **({"on_sheet": True} if entry.get("on_sheet") else {})}


def picture_levels(guide: Mapping[str, Any], strength: str) -> Tuple[np.ndarray, str]:
    """Strengths read from a fitted guide picture (world/import_guides.py
    ``read_guide``), and how its marks were found.

    A transparent picture's marks are its opaque pixels. Otherwise marks are
    ink: dark on a light picture, light on a dark one. ``by-tone`` reads more
    ink as higher ground -- the import page paints hills light grey,
    mountains mid grey and high peaks black.
    """
    field = np.clip(np.asarray(guide["field"], dtype=np.float64), 0.0, 1.0)
    alpha = guide.get("alpha")
    alpha = None if alpha is None else np.asarray(alpha, dtype=np.float64)
    if alpha is not None and float(np.mean(alpha < 0.5)) > 0.02:
        marked = alpha >= 0.5
        ink = 1.0 - field
        how = "the picture's opaque marks"
    elif float(np.median(field)) >= 0.5:
        ink = 1.0 - field
        marked = ink >= INK_THRESHOLD
        how = "dark marks on a light picture"
    else:
        ink = field
        marked = ink >= INK_THRESHOLD
        how = "light marks on a dark picture"
    if strength == "by-tone":
        level = np.where(ink < TONE_BANDS[0], 1, np.where(ink < TONE_BANDS[1], 2, 3))
    else:
        level = np.full(field.shape, LEVELS[strength])
    return np.where(marked, level, 0).astype(np.int8), how


def read_picture(data: bytes, filename: str, main_source: Mapping[str, Any],
                 operations: Sequence[Mapping[str, Any]], land: np.ndarray,
                 entry: Mapping[str, Any], *, crop_frame: bool = True,
                 max_source_bytes: Optional[int] = None) -> Dict[str, Any]:
    """An import's mountain guide, read on the main map's cleaned sheet.

    A guide painted on the import page (``on_sheet``) was painted over the
    cleaned sheet itself, so the main map's crop and turns are not applied to
    it a second time; either way it comes back at ``land``'s shape.
    """
    from PIL import Image
    from .import_guides import read_guide
    settings = options(entry)
    guide = read_guide(data, filename, main_source,
                       () if settings.get("on_sheet") else operations, kind="mountains",
                       crop_frame=crop_frame and not settings.get("on_sheet"),
                       max_source_bytes=max_source_bytes)
    level, how = picture_levels(guide, settings["strength"])
    land = np.asarray(land, dtype=bool)
    if land.shape != level.shape:
        level = np.asarray(Image.fromarray(level.astype(np.uint8), mode="L").resize(
            (land.shape[1], land.shape[0]), Image.Resampling.NEAREST)).astype(np.int8)
    marked = level > 0
    if not marked.any():
        raise ValueError("No marks were found on the mountain guide: paint the "
                         "mountains on a transparent picture, or in dark ink on a "
                         "light one, over the same area as your main map.")
    on_land = marked & land
    if not on_land.any():
        raise ValueError("Every mark on the mountain guide lies over the sea of your "
                         "main map. A mountain guide raises ranges on land; check it "
                         "shows the same area as the main map.")
    shares = {name: round(float(np.mean(level[land] == value)), 4)
              for name, value in LEVELS.items()}
    sea_share = float(marked[~land].sum()) / max(float(marked.sum()), 1.0)
    notes = list(guide["report"].get("notes") or [])
    if sea_share > 0.05:
        notes.append(f"{sea_share:.0%} of the marks lie over the sea; they raise "
                     "nothing, because the coastline is your main map's.")
    report = {**guide["report"], "read_as": how, "strength": settings["strength"],
              "own_ranges": settings["own_ranges"],
              "marked_land_share": round(float(on_land.sum()) / max(float(land.sum()), 1.0), 4),
              "strength_shares": shares, "notes": notes,
              "summary": summary_line(shares, settings["own_ranges"])}
    return {"level": np.where(land, level, 0).astype(np.int8), "report": report,
            "preview": picture(level, land)}


def summary_line(shares: Mapping[str, float], own_ranges: bool) -> str:
    parts = [f"{STRENGTH_LABELS[name].lower()} on {share:.0%} of the land"
             for name, share in shares.items() if share > 0]
    text = "Marked: " + (", ".join(parts) if parts else "nothing on land") + ". "
    text += ("CartoVox also raises its own ranges elsewhere." if own_ranges else
             "CartoVox builds its ranges there and keeps its own elsewhere low.")
    return text


def picture(level: np.ndarray, land: np.ndarray, width: int = 480) -> str:
    """The guide as read: strengths in warm browns on grey land, blue sea."""
    from .koppen_guide import png_data_url
    level = np.asarray(level)
    land = np.asarray(land, dtype=bool)
    rgba = np.zeros((*level.shape, 4), dtype=np.uint8)
    rgba[...] = (24, 36, 56, 255)
    rgba[land] = (96, 102, 90, 255)
    for value, colour in ((1, (196, 170, 112)), (2, (150, 96, 54)), (3, (244, 240, 232))):
        rgba[(level == value) & land] = (*colour, 255)
        rgba[(level == value) & ~land] = (*(c // 2 for c in colour), 255)
    return png_data_url(rgba, width)


def sidecar_path(source: str) -> str:
    return str(source) + SIDECAR_SUFFIX


def write_sidecar(path: str, level: np.ndarray, report: Mapping[str, Any]) -> None:
    from .windows_safe import replacing
    meta = {"schema_version": SCHEMA_VERSION,
            "own_ranges": bool(report.get("own_ranges")),
            "filename": str(report.get("filename") or ""),
            "strength": str(report.get("strength") or "")}
    with replacing(path) as temporary, open(temporary, "wb") as stream:
        np.savez_compressed(stream, level=np.asarray(level, dtype=np.int8),
                            metadata=np.array(json.dumps(meta, sort_keys=True)))


def foundation_sidecar(world_dir: str, config: Optional[Mapping[str, Any]] = None) -> str:
    """Where the guide of the foundation a saved world builds on lives, or ""
    for a world with no foundation file."""
    if config is None:
        from .manifest import read_json
        config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    named = str((config or {}).get("terrain_heightmap_path") or "").strip()
    if not named:
        return ""
    path = named if os.path.isabs(named) else os.path.join(world_dir, named)
    return sidecar_path(os.path.realpath(path))


def carry_sidecar(source: str, target: str) -> bool:
    """Put the guide beside ``source`` (a foundation) beside ``target``, the
    foundation a copied or rebuilt world builds on; a guide already beside
    ``target`` that ``source`` lacks is removed. True when one was carried."""
    import shutil
    if os.path.isfile(sidecar_path(source)):
        shutil.copy2(sidecar_path(source), sidecar_path(target))
        return True
    try:
        os.unlink(sidecar_path(target))
    except FileNotFoundError:
        pass
    return False


def snapshot_arrays(world_dir: str) -> Dict[str, np.ndarray]:
    """The world's import guide as arrays a rebuild snapshot carries
    (world/terrain_snapshot.py), or nothing when it has none."""
    path = foundation_sidecar(world_dir)
    if not path or not os.path.isfile(path):
        return {}
    with np.load(path, allow_pickle=False) as archive:
        return {"mountain_level": np.asarray(archive["level"], dtype=np.int8),
                "mountain_meta": np.asarray(archive["metadata"])}


def write_snapshot_sidecar(path: str, arrays: Mapping[str, Any]) -> bool:
    """Write the guide a rebuild snapshot carries (:func:`snapshot_arrays`)
    beside its foundation; False when it has none. Refuses one no build
    could read."""
    if "mountain_level" not in arrays:
        return False
    level = np.asarray(arrays["mountain_level"])
    meta = json.loads(str(np.asarray(arrays["mountain_meta"]).item())) \
        if "mountain_meta" in arrays else {}
    if (level.ndim != 2 or level.dtype.kind not in "iu" or not 0 < level.size <= 16_777_216
            or not isinstance(meta, dict) or int(level.min()) < 0 or int(level.max()) > 3):
        raise ValueError("Invalid mountain guide in the rebuild map")
    write_sidecar(path, level, meta)
    return True


def load_sidecar(source: str, width: int, height: int) -> Optional[Dict[str, Any]]:
    """An import's mountain guide on the simulation grid, or None."""
    path = sidecar_path(source)
    if not os.path.exists(path):
        return None
    with np.load(path, allow_pickle=False) as archive:
        level = np.asarray(archive["level"])
        meta = json.loads(str(archive["metadata"]))
    if (level.ndim != 2 or level.dtype.kind not in "iu" or not isinstance(meta, dict)
            or meta.get("schema_version") != SCHEMA_VERSION
            or int(level.min()) < 0 or int(level.max()) > 3):
        raise ValueError("Invalid mountain guide archive")
    from PIL import Image
    if level.shape != (height, width):
        level = np.asarray(Image.fromarray(level.astype(np.uint8), mode="L").resize(
            (int(width), int(height)), Image.Resampling.NEAREST))
    return {"level": level.astype(np.int8), "own_ranges": bool(meta.get("own_ranges")),
            "filename": str(meta.get("filename") or "")}


# ---------------------------------------------------------------------------
# The guide a build reads
# ---------------------------------------------------------------------------

class MountainGuide:
    """Strengths on the tectonic frame's grid, and what the author asked."""

    def __init__(self, level: np.ndarray, own_ranges: bool, sources: Sequence[str]):
        self.level = np.asarray(level, dtype=np.int8)
        self.own_ranges = bool(own_ranges)
        self.sources = list(sources)


def build_guide(grid, nudges: Sequence[Any], *, source: Optional[str] = None,
                seam_shift: int = 0) -> Optional[MountainGuide]:
    """The guide a build reads: an import's picture and the editor's painted
    layer, the stronger mark standing where they overlap. None when nothing
    is marked, which is the ordinary build bit for bit.

    The editor paints on the published frame; the tectonics run before the
    seam is moved, so its strokes are rolled back by ``seam_shift``.

    A described region's mountains (world/region_briefs.py) are marks like
    any other, but a sentence about one region says nothing about the rest
    of the world's ranges: only the import's guide and the painted layer say
    whether the generator's own ranges stand, and with neither they do.
    """
    level = np.zeros((grid.h, grid.w), dtype=np.int8)
    own = False
    asked = False
    sources: List[str] = []
    if source:
        loaded = load_sidecar(source, grid.w, grid.h)
        if loaded is not None:
            np.maximum(level, loaded["level"], out=level)
            own = own or loaded["own_ranges"]
            asked = True
            sources.append("import")
    painted = np.zeros_like(level)
    marked_by = []
    for record in from_edits(nudges):
        strokes = stroke_levels(grid, validate(record))
        np.maximum(painted, strokes, out=painted)
        if record.get("from_region_brief"):
            marked_by.append("described")
            continue
        own = own or bool(record.get("own_ranges"))
        asked = True
        marked_by.append("painted")
    if painted.any():
        if seam_shift:
            painted = np.roll(painted, -int(seam_shift), axis=1)
        np.maximum(level, painted, out=level)
        sources.extend(name for name in ("painted", "described") if name in marked_by)
    if not level.any():
        return None
    return MountainGuide(level, own if asked else True, sources)


# ---------------------------------------------------------------------------
# Marked in Create, before the world exists
# ---------------------------------------------------------------------------

#: The id the World Brief's marks take among a new world's sculpt edits.
BRIEF_RECORD_ID = "edit_create_mountain_guide"
#: What a card loses in the search's ranking when none of the marked ground
#: lies on its land, in proportion to the share over the sea: more than one
#: preference (25 points), so a card that buries the belts at sea falls
#: behind one that carries them, but never past a failed check.
UNCOVERED_POINTS = 30.0


def brief_guide(value: Any) -> Dict[str, Any]:
    """The World Brief's marked mountains, read: ``{}`` when nothing is
    marked, else ``{"strokes": [...], "own_ranges": bool}`` with every stroke
    in the Sculptor record's own shape. Refuses marks no build could replay."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError("Marked mountains should be a group of painted strokes")
    if not value.get("strokes"):
        return {}
    rows = validate({"strokes": value.get("strokes")})
    return {"strokes": [{"points": [{"lat": lat, "lon": lon} for lat, lon in row["points"]],
                         "width_km": row["width_km"], "strength": row["strength"],
                         **({"fill": row["fill"]} if row.get("fill") else {})}
                        for row in rows],
            "own_ranges": bool(value.get("own_ranges"))}


def brief_level(grid, guide: Optional[Mapping[str, Any]]) -> Optional[np.ndarray]:
    """The brief's marks on ``grid`` (0 unmarked, 1-3), or None for none."""
    if not guide or not guide.get("strokes"):
        return None
    level = stroke_levels(grid, validate(guide))
    return level if level.any() else None


def card_guide(level: Optional[np.ndarray],
               guide: Mapping[str, Any]) -> Optional["MountainGuide"]:
    """The guide a candidate card's tectonics build, as the build's will:
    the author's painted marks, the generator's own ranges standing only if
    the author asked."""
    if level is None:
        return None
    return MountainGuide(level, bool(guide.get("own_ranges")), ["painted"])


def card_coverage(grid, level: np.ndarray, land: np.ndarray,
                  elevation: np.ndarray) -> Dict[str, Any]:
    """How much of the marked ground a card's land covers, by area. Over the
    sea a guide raises nothing (the coast never moves), so the search ranks
    such a card lower (:data:`UNCOVERED_POINTS`)."""
    level = np.asarray(level)
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=np.float64), level.shape)
    marked = level > 0
    on_land = marked & np.asarray(land, dtype=bool)
    total = float(area[marked].sum())
    covered = float(area[on_land].sum())
    high = on_land & (level >= 2)
    return {"land_share": round(covered / total, 4) if total > 0 else 0.0,
            "marked_km2": round(total), "land_km2": round(covered),
            # The card's own relief: tectonics only, before erosion and ice.
            "above_1500m_share": round(
                float(area[high & (np.asarray(elevation) >= 1500.0)].sum())
                / float(area[high].sum()), 4) if high.any() else None}


def uncovered_penalty(coverage: Optional[Mapping[str, Any]]) -> float:
    """Ranking points a card loses for marked ground its land leaves at sea."""
    if not coverage:
        return 0.0
    share = float(coverage.get("land_share") or 0.0)
    return UNCOVERED_POINTS * (1.0 - min(max(share, 0.0), 1.0))


def holds_frame(guide: Optional[Mapping[str, Any]], region_briefs: Any = None) -> bool:
    """Whether marks drawn before the world exists hold its frame.

    A guide is read in the plates' own frame, before the seam is moved into
    open ocean, and a world built for the first time has no frame to roll
    the marks back by (:func:`published_shift`). So a card, or a first
    build, with marks keeps its seam where the sheet had it, and the belts
    stand where they were drawn, over the land the card showed. Described
    regions that ask for mountains are marks too (world/region_briefs.py).
    """
    if guide and guide.get("strokes"):
        return True
    if not region_briefs:
        return False
    from .region_briefs import terrain_operations
    return any(is_guide(op) for op in terrain_operations(list(region_briefs)))


def brief_record(guide: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The new world's sculpt record for the brief's marks: the record the
    Sculptor's Mountain guide tool writes, so the author lists, switches off
    and repaints it there like any edit."""
    strokes = list((guide or {}).get("strokes") or [])
    if not strokes:
        return None
    count = len(strokes)
    return {"id": BRIEF_RECORD_ID, "mode": MODE, "tool": "mountain-guide",
            "strokes": strokes, "own_ranges": bool(guide.get("own_ranges")),
            "from_brief": True,
            "feature_action_label": f"Mountain guide · {count} stroke{'' if count == 1 else 's'}"}


def materialise(world_dir: str, brief: Optional[Mapping[str, Any]]) -> bool:
    """Install the brief's marks among a new world's edits before its first
    build. Called only when a world is created; afterwards the saved edit is
    the author's, and reading the brief again never adds a second copy."""
    record = brief_record(brief_guide((brief or {}).get("mountain_guide")))
    if record is None:
        return False
    from .edit_schema import normalise_operation
    from .override import get_world_overrides, save_world_overrides
    saved = get_world_overrides(world_dir)
    nudges = list(saved.get("elevation_nudges") or [])
    if any(row.get("id") == BRIEF_RECORD_ID for row in nudges):
        return False
    saved["elevation_nudges"] = nudges + [
        normalise_operation("elevation_nudges", record, len(nudges))]
    save_world_overrides(world_dir, saved)
    return True


# ---------------------------------------------------------------------------
# Building the belts (called from Tectonics.build_relief)
# ---------------------------------------------------------------------------

def _ridge(distance: np.ndarray, inside: np.ndarray) -> np.ndarray:
    """Cells on the crest line of the distance from a patch's edge: at least
    as far from the edge as one neighbour across and further than the other,
    in any of the four directions. Cells along an edge have equal neighbours
    along it, so they never qualify."""
    d = np.where(inside, distance, -1.0)
    north = np.vstack([d[:1] * 0 - 1.0, d[:-1]])
    south = np.vstack([d[1:], d[-1:] * 0 - 1.0])
    east, west = np.roll(d, -1, axis=1), np.roll(d, 1, axis=1)
    ne, sw = np.roll(north, -1, axis=1), np.roll(south, 1, axis=1)
    nw, se = np.roll(north, 1, axis=1), np.roll(south, -1, axis=1)
    ridge = np.zeros(d.shape, dtype=bool)
    for a, b in ((east, west), (north, south), (ne, sw), (nw, se)):
        ridge |= ((d >= a) & (d > b)) | ((d > a) & (d >= b))
    return ridge & inside


def belt_relief(tec, signed: np.ndarray) -> Dict[str, np.ndarray]:
    """The author's belts as the tectonics build an orogen.

    Returns ``mean`` and ``ranges`` (metres; their sum is the belt), ``near``
    (1 at and near a marked cell, 0 beyond ``NEAR_KM``), ``inside`` (a soft
    0..1 mask of the marked ground) and the level carried to every cell.
    ``signed`` is the craton distance (km), read only for the massifs' strike.
    """
    from .analysis import label_components
    from .sphere import jump_flood_distance
    g, cfg, n = tec.grid, tec.cfg, tec.noise
    guide = tec.mountain_guide
    level = np.asarray(guide.level, dtype=np.int8)
    marked = level > 0
    cell_km = np.pi * g.radius_km / max(g.h, 1)

    # Outside: how far to the nearest mark and which mark it is.
    d_out, seed_out = jump_flood_distance(g, marked)
    carried_level = level.reshape(-1)[np.maximum(seed_out, 0)].reshape(level.shape)
    # Inside: how far to the painted edge.
    if (~marked).any():
        d_in, _ = jump_flood_distance(g, ~marked)
    else:
        d_in = np.full(level.shape, g.radius_km * np.pi)
    d_in = np.where(marked, d_in, 0.0)

    # Belts have a strike of their own; round patches take the plates'.
    labels, components = label_components(g, marked)
    belt_component = np.zeros(len(components) + 1, dtype=bool)
    half_width = np.zeros(len(components) + 1)
    for row in components:
        cells = np.asarray(row["cells"])
        r_km = max(float(d_in[cells[:, 0], cells[:, 1]].max()), cell_km)
        half_width[row["id"] + 1] = r_km
        belt_component[row["id"] + 1] = float(row["area_km2"]) / (np.pi * r_km * r_km) \
            >= BELT_ELONGATION
    nearest_component = labels.reshape(-1)[np.maximum(seed_out, 0)].reshape(level.shape) + 1
    is_belt = belt_component[nearest_component]
    comp_half = half_width[nearest_component]

    share = float(np.clip(cfg.range_relief_share, 0.0, 0.9))
    spacing = float(cfg.range_spacing_km)
    axis = _ridge(d_in, marked) & belt_component[labels + 1]
    comb = np.ones(level.shape)
    if axis.any():
        d_axis, tec._boundary_seed["guide_axis"] = jump_flood_distance(g, axis)
        d_axis = g.smooth(d_axis, passes=2, weight=0.5)
        comb = tec._range_comb("guide_axis", d_axis, spacing, 503.0, share)
    if (~is_belt).any():
        edges = np.asarray(tec.btype) != 0
        if edges.any():
            d_edge, tec._boundary_seed["guide_strike"] = jump_flood_distance(g, edges)
        else:
            # No plate boundary to borrow a grain from: the continent's own
            # margin sets one instead.
            d_edge, tec._boundary_seed["guide_strike"] = jump_flood_distance(g, signed > 0.0)
        d_edge = g.smooth(d_edge, passes=2, weight=0.5)
        strike_comb = tec._range_comb("guide_strike", d_edge, spacing, 547.0, share)
        comb = np.where(is_belt, comb, strike_comb)

    # Across the belt: full uplift in the core, about half at the painted
    # edge, foothills beyond it.
    ramp = np.clip(0.6 * comp_half, 2.0 * cell_km, 160.0)
    foothill = np.asarray(FOOTHILL_KM)[carried_level]
    profile = np.where(
        marked, EDGE_SHARE + (1.0 - EDGE_SHARE) * smoothstep(0.0, 1.0, d_in / ramp),
        EDGE_SHARE * np.exp(-(d_out / np.maximum(foothill, 1.0)) ** 2))
    profile = g.smooth(profile, passes=2, weight=0.5)
    uplift = g.smooth(np.asarray(UPLIFT_M)[carried_level], passes=2, weight=0.5)
    # Which stretch of a belt stands highest, at the thousand-kilometre
    # scale, as `fabric` does for a collision belt.
    fabric = 0.80 + 0.30 * smoothstep(
        0.2, 0.8, 0.5 + 0.5 * n.fbm(g.xyz, 3, 7.0, 2.0, 0.5, offset=571.3))
    mean = uplift * profile * fabric * cfg.relief_scale
    ranges = mean * (comb - 1.0)
    # Floors between the ranges are held up with the belt; crests keep their
    # whole rise, as `standing` holds a collision belt's.
    ranges = np.where(ranges > 0.0, ranges, ranges * 0.6)
    near = 1.0 - smoothstep(NEAR_KM[0], NEAR_KM[1], d_out)
    inside = g.smooth(marked.astype(np.float64), passes=3, weight=0.5)
    return {"mean": mean, "ranges": ranges, "near": near, "inside": inside,
            "level": carried_level, "is_belt": is_belt & marked}


def own_ranges_kept(guide: Optional[MountainGuide], near: Optional[np.ndarray]):
    """The share of its own major ranges the generator keeps, per cell."""
    if guide is None or guide.own_ranges or near is None:
        return 1.0
    return OWN_RANGES_SHARE + (1.0 - OWN_RANGES_SHARE) * near


# ---------------------------------------------------------------------------
# Imported ground
# ---------------------------------------------------------------------------

def quiet_ground(elevation: np.ndarray, land: np.ndarray) -> np.ndarray:
    """Calibrated imported land with its own high ground eased down.

    A rank calibration places a tenth of any land above two kilometres, so a
    coastline import always grows ranges wherever the borrowed relief ranked
    highest. With a guide those would compete with the author's; above
    ``QUIET_KNEE_M`` they keep ``QUIET_SHARE`` of their height.
    """
    elevation = np.asarray(elevation, dtype=np.float64)
    above = np.maximum(elevation - QUIET_KNEE_M, 0.0)
    quiet = np.where(elevation > QUIET_KNEE_M, QUIET_KNEE_M + above * QUIET_SHARE, elevation)
    return np.where(land, quiet, elevation)


def lay_on_import(grid, elevation: np.ndarray, land: np.ndarray, relief_m: np.ndarray,
                  guide: MountainGuide, *, within: Optional[np.ndarray] = None
                  ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """The guide's belts laid on an import's calibrated land.

    The coastline cannot move: the belts are added on land only, and fade to
    nothing within a couple of cells of the shore, so the coast is a slope
    rather than a cliff unless the author painted the belt to the sea.
    """
    from .terrain_import import coast_distance_cells
    land = np.asarray(land, dtype=bool)
    base = (np.asarray(elevation, dtype=np.float64) if guide.own_ranges
            else quiet_ground(elevation, land))
    shore = max(2, int(round(grid.w / 360)))
    inland = np.clip(coast_distance_cells(land, shore) / shore, 0.0, 1.0)
    added = np.maximum(np.asarray(relief_m, dtype=np.float64), 0.0) * (0.35 + 0.65 * inland)
    if within is not None:
        added = np.where(np.asarray(within, dtype=bool), added, 0.0)
    out = np.where(land, np.maximum(base + added, 1.0), elevation)
    report = {"applied": True, "own_ranges": guide.own_ranges,
              "quiet_knee_m": None if guide.own_ranges else QUIET_KNEE_M,
              "quiet_share": None if guide.own_ranges else QUIET_SHARE,
              "added_max_m": round(float(added[land].max()) if land.any() else 0.0, 1)}
    return out.astype(np.float32), report


# ---------------------------------------------------------------------------
# The honest review
# ---------------------------------------------------------------------------

def review(grid, level: np.ndarray, elevation: np.ndarray, land: np.ndarray,
           *, own_ranges: bool = False, sources: Sequence[str] = ()) -> Dict[str, Any]:
    """How the finished world answered the guide, measured, not restated.

    For every marked belt: its strength, its area, the share of it standing
    at or above the strength's height (``HONOURED_M``), and -- when that is
    under half -- why. Outside the guide: the share of land above 1,500 m, so
    an author can see the generator kept its own ranges down.
    """
    from .analysis import label_components
    level = np.asarray(level)
    elev = np.asarray(elevation, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=np.float64), level.shape)
    marked = level > 0
    threshold = np.asarray(HONOURED_M)[np.clip(level, 0, 3)]
    on_land = marked & land
    honoured = on_land & (elev >= threshold)
    mountain = marked & (level >= 2)
    belts = []
    unhonoured = []
    _labels, components = label_components(grid, marked)
    for row in sorted(components, key=lambda r: -float(r["area_km2"])):
        cells = np.asarray(row["cells"])
        if len(cells) < LISTED_CELLS:
            continue
        rr, cc = cells[:, 0], cells[:, 1]
        cell_area = area[rr, cc]
        cell_land = land[rr, cc]
        strongest = int(level[rr, cc].max())
        name = next(key for key, value in LEVELS.items() if value == strongest)
        land_share = float(cell_area[cell_land].sum() / max(cell_area.sum(), 1e-9))
        met = float(cell_area[honoured[rr, cc]].sum() / max(cell_area.sum(), 1e-9))
        lat = float(np.mean(grid.lat2d_deg[rr, cc]))
        lon = float(np.degrees(np.arctan2(np.mean(np.sin(np.radians(grid.lon2d_deg[rr, cc]))),
                                          np.mean(np.cos(np.radians(grid.lon2d_deg[rr, cc]))))))
        entry = {"strength": name, "area_km2": round(float(cell_area.sum())),
                 "lat": round(lat, 2), "lon": round(lon, 2),
                 "honoured_share": round(met, 3),
                 "height_needed_m": HONOURED_M[strongest],
                 "median_m": round(float(np.median(elev[rr, cc][cell_land])), 0)
                 if cell_land.any() else None}
        if met < 0.5:
            code = "sea" if land_share < 0.5 else "worn" if strongest == 1 else "narrow"
            entry["reason_code"] = code
            entry["reason"] = REVIEW_REASONS[code]
            unhonoured.append(entry)
        belts.append(entry)
    marked_area = float(area[on_land].sum())
    unmarked_land = land & ~marked
    mountain_land = on_land & (level >= 2)
    return {
        "schema_version": SCHEMA_VERSION,
        "sources": list(sources),
        "own_ranges": bool(own_ranges),
        "marked_land_km2": round(marked_area),
        "honoured_share": round(float(area[honoured].sum()) / max(marked_area, 1e-9), 4),
        "mountain_share_above_1500m": round(
            float(area[mountain_land & (elev >= 1500.0)].sum())
            / max(float(area[mountain_land].sum()), 1e-9), 4) if mountain_land.any() else None,
        "outside_share_above_1500m": round(
            float(area[unmarked_land & (elev >= 1500.0)].sum())
            / max(float(area[unmarked_land].sum()), 1e-9), 4) if unmarked_land.any() else None,
        "marked_over_sea_km2": round(float(area[marked & ~land].sum())),
        "belts": belts[:LISTED_BELTS],
        "unhonoured": unhonoured[:LISTED_BELTS],
        "mountain_cells": int(mountain.sum()),
    }


def published_shift(grid, cfg, previous_frame: Optional[Mapping[str, Any]]) -> int:
    """Columns the published frame is rolled from the tectonic one: the seam
    shift a rebuild reuses (world/frame.py). An imported map keeps its frame,
    and a world built for the first time has no published frame yet."""
    if getattr(cfg, "terrain_heightmap_path", "") or not previous_frame:
        return 0
    try:
        shift = int(previous_frame.get("seam_shift_cells") or 0)
        counted = int(previous_frame.get("grid_width") or grid.w)
    except (TypeError, ValueError):
        return 0
    if counted > 0 and counted != grid.w:
        shift = int(round(shift * grid.w / counted))
    return shift % int(grid.w)


def world_review(world_dir: str) -> Dict[str, Any]:
    """What the editor shows beside the Mountain guide tool: the review the
    last build wrote, if it had a guide, and the import's guide, if any."""
    from .manifest import read_json
    provenance = read_json(os.path.join(world_dir, "tectonic_provenance.json"), {}) or {}
    review_row = provenance.get("mountain_guide") if isinstance(provenance, Mapping) else None
    import_row = None
    recipe = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), None)
    if isinstance(recipe, Mapping):
        layers = (recipe.get("guides") or {}).get("layers") or {}
        if isinstance(layers.get("mountains"), Mapping):
            row = layers["mountains"]
            import_row = {"filename": str(row.get("filename") or ""),
                          "strength": row.get("strength"),
                          "own_ranges": bool(row.get("own_ranges"))}
    return {"schema_version": SCHEMA_VERSION,
            "review": review_row if isinstance(review_row, Mapping) else None,
            "imported": import_row,
            "strengths": [{"id": key, "label": STRENGTH_LABELS[key],
                           "uplift_m": UPLIFT_M[LEVELS[key]],
                           "honoured_m": HONOURED_M[LEVELS[key]]} for key in STRENGTHS],
            "width_km": {"min": WIDTH_KM[0], "max": WIDTH_KM[1],
                         "default": DEFAULT_WIDTH_KM}}
