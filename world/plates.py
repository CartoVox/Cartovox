"""
Choosing what to draw.

An atlas is a set of decisions about framing, and up to now those decisions were
made by hand on the command line — which meant iterating on how the maps *look*
required first guessing a `--atlas-region` and usually landing on an empty
quarter of ocean.

This picks the sheets automatically:

    * one world plate, the whole globe from pole to pole
    * one continent plate per major landmass
    * one regional plate per hearth, framed on the thing that makes a region
      worth drawing — a city, the coast it trades through, the range that waters
      it, and any place of power close enough to matter

Each plate is written into `world_summary.json`, so the framing is inspectable
and reproducible rather than a number somebody typed once.
"""

import os
import shutil

import numpy as np

from .analysis import CONTINENT_MIN_AREA_KM2, label_components
from .sheet_files import find_sheet, sheet_name
from .ui_text import Text
from .windows_safe import replace_file


# Plates are stored as lossless WebP (world/sheet_files.py); readers accept
# PNG too.
WORLD_PLATE_FILENAME = sheet_name("00-world")
WORLD_UNLABELLED_FILENAME = sheet_name("00-world-unlabelled")
LABEL_OUTPUTS = ("named", "unlabelled", "both")
WORLD_FORMATS = ("projected", "rectangular", "both")
#: How a regional plate is framed: on the whole of the realm it is named for,
#: or close up on the realm's founding city, its coast and its range.
WHOLE_REGIONS = "whole"
CLOSE_REGIONS = "close"
# Paired sheets must carry the same artwork as well as the same framing.
ATLAS_ARTWORK_VERSION = 5  # 5: large stamps from finer artwork (world/brushes.py FINE_RES)


def normalise_world_format(value):
    candidate = str(value or "projected").strip().lower()
    return candidate if candidate in WORLD_FORMATS else "projected"


def select_plate_formats(plates, selection):
    """Choose sheet scales and independent world formats without changing geography."""
    include = {"world": selection.get("include_world", True),
               "continent": selection.get("include_continents", True),
               "region": selection.get("include_regions", True)}
    world_format = normalise_world_format(selection.get("world_format"))
    selected = []
    for source in plates:
        if not include.get(source["kind"], True):
            continue
        plate = dict(source)
        if plate["kind"] == "world" and selection.get("projection"):
            plate["projection"] = selection["projection"]
        if plate["kind"] != "world" or world_format in ("projected", "both"):
            selected.append(plate)
        if plate["kind"] == "world" and world_format in ("rectangular", "both"):
            selected.append(dict(plate, file="00-world-rectangular",
                                 projection="equirectangular", world_format="rectangular",
                                 region=(-90.0, 90.0, -180.0, 180.0),
                                 why="the complete world in a stretched rectangular frame"))
    return selected


def region_framing(selection):
    """``{"region_frame": ..., "outline": ...}`` from an atlas selection.

    Whole regions and drawn outlines are the default; a selection records
    only the choice that turns either off (:func:`region_framing_choice`).
    """
    selection = selection or {}
    frame = str(selection.get("region_frame") or "").strip().lower()
    return {"region_frame": CLOSE_REGIONS if frame == CLOSE_REGIONS else WHOLE_REGIONS,
            "outline": selection.get("region_outline") is not False}


def region_framing_choice(options):
    """The framing keys worth recording: only the ones that differ from the default."""
    framing = region_framing(options)
    return {**({"region_frame": CLOSE_REGIONS}
               if framing["region_frame"] == CLOSE_REGIONS else {}),
            **({} if framing["outline"] else {"region_outline": False})}


def subject_mask(plate, grid, land, settle=None, world_dir=None):
    """The land a regional plate is about, as a grid mask, or None.

    A plate framed on a realm the settlement model grew names it by its
    realm number; a plate framed on a border the author drew names the
    border, which is read back from the world folder. A plate with no
    subject -- the world and continent sheets, a child map, or a plate whose
    outline was turned off -- has none, and is drawn exactly as before.
    """
    subject = (plate or {}).get("subject")
    if not isinstance(subject, dict):
        return None
    land = np.asarray(land, dtype=bool)
    mask = None
    if "realm" in subject:
        realm = getattr(settle, "realm", None) if settle is not None else None
        if realm is not None and np.shape(realm) == land.shape:
            mask = np.asarray(realm) == int(subject["realm"])
    elif "own_region" in subject and world_dir:
        from .own_regions import subject_mask as own_subject
        mask = own_subject(world_dir, str(subject["own_region"]), land.shape)
    elif "border" in subject and world_dir:
        from .author_plates import author_regions
        from .drawn_rivers import polygon_mask
        for region in author_regions(world_dir):
            if region["kind"] == "realm" and region["title"] == subject["border"]:
                mask = polygon_mask(region["points"], grid.w, grid.h)
                break
    if mask is None:
        return None
    mask = mask & land
    return mask if mask.any() else None


def normalise_label_output(value, default="both"):
    """One public spelling for the three atlas lettering products."""
    candidate = str(value or "").strip().lower()
    return candidate if candidate in LABEL_OUTPUTS else default


def plate_label_output(plate):
    """Requested product, preserving the pre-option plate contract.

    Older plans have no ``label_output`` field.  They produced a pair for the
    world sheet and a named product for closer sheets, so keep that behavior
    when resuming or inspecting one of those plans.
    """
    if str(plate.get("label_output") or "").lower() in LABEL_OUTPUTS:
        return str(plate["label_output"]).lower()
    return "both" if plate.get("kind") == "world" else "named"


def unlabelled_plate_filename(plate_file):
    return sheet_name(f"{str(plate_file)}-unlabelled")


def plate_output_paths(plate, plates_dir):
    """Paths emitted for one authored plate under its lettering choice."""
    output = plate_label_output(plate)
    stem = str(plate.get("file") or "plate")
    return {
        "named": (os.path.join(plates_dir, sheet_name(stem))
                  if output in ("named", "both") else None),
        "unlabelled": (os.path.join(
            plates_dir, unlabelled_plate_filename(stem))
            if output in ("unlabelled", "both") else None),
    }


def plate_progress_label(plate):
    """The plate as the author knows it, for progress lines: its title
    ("Aopara"), not its file stem ("04-aopara") nor which lettered copies
    it writes -- the audit found "aopara (named + no labels)" in the dock."""
    title = str(plate.get("title") or "").strip()
    if title:
        return title
    stem = str(plate.get("file") or "plate")
    stem = stem[3:] if stem[:2].isdigit() and stem[2:3] in "-_" else stem
    return stem.replace("-", " ").replace("_", " ").strip().title() or "Plate"


def plate_variant_records(plate, world_dir, named_path=None, audits=None,
                          unlabelled_path=None):
    """Summary records for the files emitted by one simulated atlas plate.

    The stamps a plate drew (world/atlas_plate_edits.py) are kept in a
    sidecar beside its sheet, not in its record: they are thousands of rows
    the Atlas screen reads only while editing that plate.
    """
    audits = audits or {}
    records = []
    stamps_written = False

    def drawn_in(record, audit):
        # A world plate opened about the world's central meridian names the
        # meridian it was drawn at, so the viewer lays its overlays there
        # even after the World map has been turned to another.
        frame = audit.get("frame") if isinstance(audit, dict) else None
        drawn = str((frame or {}).get("projection") or "")
        if record.get("kind") == "world" and "-meridian-" in drawn:
            record["projection"] = drawn

    def audit_of(path):
        nonlocal stamps_written
        audit = audits.get(str(path))
        if not isinstance(audit, dict):
            return None
        audit = dict(audit)
        stamps = audit.pop("stamps", None)
        if isinstance(stamps, dict) and not stamps_written:
            from .atlas_plate_edits import write_stamps
            write_stamps(path, stamps)
            stamps_written = True
        return audit

    if named_path and os.path.isfile(named_path):
        named = dict(plate)
        named.update({
            "artwork_version": ATLAS_ARTWORK_VERSION,
            "variant": "named",
            "label_mode": "full",
            "path": os.path.relpath(named_path, world_dir),
        })
        audit = audit_of(named_path)
        drawn_in(named, audit)
        if isinstance(audit, dict):
            named["label_audit"] = audit
            if isinstance(audit.get("render_plan"), dict):
                named["render_plan"] = dict(audit["render_plan"])
                named["width_px"] = int(audit["render_plan"]["width_px"])
                named["requested_width_px"] = int(audit["render_plan"]["requested_width_px"])
        records.append(named)

    if (unlabelled_path is None and named_path
            and plate_label_output(plate) != "named"):
        unlabelled_path = os.path.join(
            os.path.dirname(named_path),
            unlabelled_plate_filename(plate.get("file") or "plate"))
        unlabelled_path = find_sheet(unlabelled_path) or unlabelled_path
    if unlabelled_path and os.path.isfile(unlabelled_path):
        companion = dict(plate)
        companion.update({
            "artwork_version": ATLAS_ARTWORK_VERSION,
            "file": os.path.splitext(os.path.basename(unlabelled_path))[0],
            "source_file": plate.get("file"),
            "variant": "unlabelled",
            "label_mode": "none",
            "path": os.path.relpath(unlabelled_path, world_dir),
        })
        audit = audit_of(unlabelled_path)
        drawn_in(companion, audit)
        if isinstance(audit, dict):
            companion["label_audit"] = audit
            if isinstance(audit.get("render_plan"), dict):
                companion["render_plan"] = dict(audit["render_plan"])
                companion["width_px"] = int(audit["render_plan"]["width_px"])
                companion["requested_width_px"] = int(audit["render_plan"]["requested_width_px"])
        records.append(companion)
    return records


def simulated_plate_count(records):
    """Count authored sheets, not their named/no-label file variants."""
    authored = set()
    for row in records:
        source = row.get("source_file")
        if not source and str(row.get("variant") or "named") == "unlabelled":
            source = str(row.get("file") or "").removesuffix("-unlabelled")
        source = source or row.get("file") or row.get("path")
        if source:
            authored.add((str(row.get("kind") or "plate"), str(source)))
    return len(authored)


def reset_plate_dir(pdir):
    """
    Wipe previous plates so a new run cannot leave Liannrio next to Ilati.
    """
    if os.path.isdir(pdir):
        for fn in os.listdir(pdir):
            fp = os.path.join(pdir, fn)
            if os.path.isfile(fp):
                os.remove(fp)
    else:
        os.makedirs(pdir, exist_ok=True)
    return pdir


def staging_plate_dir(pdir):
    """Where a rebuild draws new plates while the finished ones stay live."""
    return str(pdir).rstrip("/\\") + ".staging"


def discard_plate_dir(pdir):
    """Remove a staging or retired plate folder; a missing one is fine."""
    if os.path.isdir(pdir):
        shutil.rmtree(pdir, ignore_errors=True)


def commit_plate_dir(staging, final):
    """Make the staged plates the live ones with two renames, not a wipe.

    The previous folder is renamed aside first and removed last, so at no
    point between "a finished atlas exists" and "the new atlas exists" is
    there a moment with neither.  A crash in between leaves ``plates.old``
    beside the new folder rather than an empty one.
    """
    retired = str(final).rstrip("/\\") + ".old"
    discard_plate_dir(retired)
    if os.path.isdir(final):
        replace_file(final, retired)
    replace_file(staging, final)
    discard_plate_dir(retired)
    return final


def relocate_plate_records(records, staging, final):
    """Rewrite the relative ``path`` of records drawn into the staging folder."""
    staging_name = os.path.basename(str(staging).rstrip("/\\"))
    final_name = os.path.basename(str(final).rstrip("/\\"))
    for record in records:
        path = str(record.get("path") or "")
        head, _sep, tail = path.replace("\\", "/").partition("/")
        if head == staging_name and tail:
            record["path"] = os.path.join(final_name, tail)
    return records


def _km_per_deg_lat(grid):
    return np.pi * grid.radius_km / 180.0


def _window_from_km(grid, lat_c, lon_c, height_km, aspect=1.35, wrap=False):
    """A window of a given physical size, centred on a point.

    A window that would run over the date line is slid back inside the map,
    which keeps its centre on the sheet. With ``wrap`` -- a subject that
    itself lies across the line -- it is left where it is instead, its
    eastern edge past 180 degrees, and the renderer carries the sheet on
    over the line (``world.atlas.plate_window``).
    """
    if getattr(grid, "plane", False):
        from .flat_atlas import window_km
        return window_km(grid, lat_c, lon_c, height_km, aspect, wrap=wrap)
    kpd = _km_per_deg_lat(grid)
    lat_span = height_km / kpd
    coslat = max(0.22, np.cos(np.deg2rad(lat_c)))
    lon_span = (height_km * aspect) / (kpd * coslat)

    lat0 = lat_c - lat_span / 2
    lat1 = lat_c + lat_span / 2
    # Keep the frame off the poles, where an equirectangular sheet smears.
    if lat1 > 86.0:
        lat0, lat1 = 86.0 - lat_span, 86.0
    if lat0 < -86.0:
        lat0, lat1 = -86.0, -86.0 + lat_span
    lon0 = lon_c - lon_span / 2
    lon1 = lon_c + lon_span / 2
    if wrap:
        return (lat0, lat1) + _across_the_line(lon0, lon1)
    # A window whose subject does not cross the seam is kept off it, which is
    # the sheet it has always been; center_continents usually put the seam in
    # open water anyway.
    if lon0 < -180.0:
        lon0, lon1 = -180.0, -180.0 + lon_span
    if lon1 > 180.0:
        lon0, lon1 = 180.0 - lon_span, 180.0
    return (lat0, lat1, lon0, lon1)


def _across_the_line(lon0, lon1):
    """A window's longitudes with its western edge inside the map.

    The eastern edge is then past 180 degrees exactly when the window crosses
    the date line, and the window is never more than once round.
    """
    lon1 = min(lon1, lon0 + 360.0)
    shift = 360.0 * np.floor((lon0 + 180.0) / 360.0)
    return (float(lon0 - shift), float(lon1 - shift))


def _smallest_arc(lon):
    """The narrowest run of longitude holding every value, as ``(west, east)``.

    Longitude is a circle, so a set of cells either side of the date line is
    held by a short arc over the line rather than by the whole map between
    its westmost and eastmost cells. ``east`` is past 180 exactly when that
    arc crosses the line; otherwise this is ``(min, max)``.
    """
    ordered = np.unique(np.asarray(lon, dtype=float))
    if len(ordered) < 2:
        return float(ordered[0]), float(ordered[0])
    gaps = np.diff(ordered)
    seam_gap = ordered[0] + 360.0 - ordered[-1]
    widest = int(np.argmax(gaps))
    # A tie (a world-girdling landmass, every gap one cell) stays unturned.
    if seam_gap >= gaps[widest] - 1e-6:
        return float(ordered[0]), float(ordered[-1])
    return float(ordered[widest + 1]), float(ordered[widest] + 360.0)


def _beside(lon, lon_c):
    """Longitudes taken round the date line to the side ``lon_c`` is on.

    A hearth at -177 degrees with coast at +178 is five degrees from it, not
    355; averaged as written, the two came out near 0 and a regional sheet was
    framed on open ocean. Values already within 180 degrees are returned as
    they are, so a mean away from the line is the one it always was.
    """
    lon = np.asarray(lon, dtype=float)
    return np.where(lon - lon_c > 180.0, lon - 360.0,
                    np.where(lon - lon_c < -180.0, lon + 360.0, lon))


def _bbox_window(grid, cells, margin=0.10, min_height_km=1500.0, aspect=1.35,
                 max_expand=0.20):
    """A window around a set of cells, padded and forced to a sane aspect.

    Cells either side of the date line are framed across it (the eastern
    edge past 180 degrees), not from the westmost to the eastmost cell --
    which was the whole width of the world.
    """
    if getattr(grid, "plane", False):
        from .flat_atlas import bbox_window
        return bbox_window(grid, cells, margin, min_height_km, aspect, max_expand)
    lat = grid.lat2d_deg[cells[:, 0], cells[:, 1]]
    lon = grid.lon2d_deg[cells[:, 0], cells[:, 1]]
    lat0, lat1 = float(lat.min()), float(lat.max())
    lon0, lon1 = _smallest_arc(lon)
    across = lon1 > 180.0

    dh = (lat1 - lat0) * margin
    dw = (lon1 - lon0) * margin
    lat0, lat1 = lat0 - dh, lat1 + dh
    lon0, lon1 = lon0 - dw, lon1 + dw

    kpd = _km_per_deg_lat(grid)
    lat_c = (lat0 + lat1) / 2
    coslat = max(0.22, np.cos(np.deg2rad(lat_c)))
    h_km = (lat1 - lat0) * kpd
    w_km = (lon1 - lon0) * kpd * coslat
    if h_km < min_height_km:
        return _window_from_km(grid, lat_c, (lon0 + lon1) / 2, min_height_km, aspect,
                               wrap=across)

    # Widen or heighten so the sheet is never a sliver — but not so far that
    # the next continent walks onto the plate.
    want_w = h_km * aspect
    if w_km < want_w:
        extra = (want_w - w_km) / (kpd * coslat) / 2
        cap = (lon1 - lon0) * max_expand / 2
        extra = min(extra, cap)
        lon0, lon1 = lon0 - extra, lon1 + extra
    else:
        extra = (w_km / aspect - h_km) / kpd / 2
        cap = (lat1 - lat0) * max_expand / 2
        extra = min(extra, cap)
        lat0, lat1 = lat0 - extra, lat1 + extra

    lat0, lat1 = max(-86.0, lat0), min(86.0, lat1)
    if across:
        return (lat0, lat1) + _across_the_line(lon0, lon1)
    if lon0 < -180.0:
        lon1 += (-180.0 - lon0)
        lon0 = -180.0
    if lon1 > 180.0:
        lon0 -= (lon1 - 180.0)
        lon1 = 180.0
    return (lat0, lat1, max(-180.0, lon0), min(180.0, lon1))


def _whole_window(grid, cells, min_height_km, aspect=(0.9, 1.6), margin=0.08):
    """A window that holds every one of ``cells``, however far they reach.

    ``_bbox_window`` caps how far it widens a sheet and, below its minimum
    height, centres a fixed window on the cells -- so a wide, low realm lost
    its two ends. Here the sheet takes the subject's own proportions within
    ``aspect`` (width over height, in kilometres at the subject's middle
    latitude) and is then made large enough to hold all of it.
    """
    if getattr(grid, "plane", False):
        from .flat_atlas import whole_window
        return whole_window(grid, cells, min_height_km, aspect, margin)
    lat = grid.lat2d_deg[cells[:, 0], cells[:, 1]]
    lon = grid.lon2d_deg[cells[:, 0], cells[:, 1]]
    # Cell centres to cell edges, so the subject's outermost cells are whole.
    half_lat, half_lon = 90.0 / grid.h, 180.0 / grid.w
    lat0, lat1 = float(lat.min()) - half_lat, float(lat.max()) + half_lat
    lon0, lon1 = _smallest_arc(lon)
    # Decided on the cells themselves: a subject against the seam that does
    # not cross it is slid back inside the map, whole, by _window_from_km.
    across = lon1 > 180.0
    lon0, lon1 = lon0 - half_lon, lon1 + half_lon
    kpd = _km_per_deg_lat(grid)
    lat_c, lon_c = (lat0 + lat1) / 2, (lon0 + lon1) / 2
    # The same width-per-degree _window_from_km uses, so the window it returns
    # holds the subject's longitudes exactly as this measures them.
    coslat = max(0.22, np.cos(np.deg2rad(lat_c)))
    h_km = (lat1 - lat0) * kpd * (1 + 2 * margin)
    w_km = (lon1 - lon0) * kpd * coslat * (1 + 2 * margin)
    shape = float(np.clip(w_km / max(h_km, 1e-6), aspect[0], aspect[1]))
    height = max(h_km, w_km / shape, float(min_height_km))
    return _window_from_km(grid, lat_c, lon_c, height, shape, wrap=across)


def _slugify(s, fallback):
    if not s:
        return fallback
    out = "".join(ch.lower() if ch.isalnum() else "-" for ch in s)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-") or fallback


#: A Real Earth continent is framed on its own ground and the parts of it at
#: least this share of its largest part (Greenland with North America), not
#: on every island the reference gives it (Hawaii would frame the Pacific).
EARTH_CONTINENT_PART_SHARE = 0.08


def _earth_continents(grid, cfg, land):
    """Real Earth's continents, largest first, as ``(name, cells, area_km2)``
    of the world's land under the packaged Natural Earth continents
    (world/real_earth.py); None for any other world."""
    if not getattr(cfg, "real_earth", "") or getattr(grid, "plane", False):
        return None
    from .real_earth import _reference, _sample
    try:
        reference = _reference()
    except (OSError, KeyError, ValueError):
        return None
    labels = reference["names"].get("continents") or []
    mask = reference["masks"].get("continents")
    if mask is None or len(labels) < 2:
        return None
    sampled = _sample(mask, grid)
    out = []
    for index, name in enumerate(labels):
        if not index or not name:
            continue
        _, parts = label_components(grid, np.asarray(land, bool) & (sampled == index),
                                    min_area_km2=CONTINENT_MIN_AREA_KM2, describe=False)
        if not parts:
            continue
        largest = max(part["area_km2"] for part in parts)
        kept = [part for part in parts
                if part["area_km2"] >= largest * EARTH_CONTINENT_PART_SHARE]
        out.append((str(name), np.concatenate([part["cells"] for part in kept]),
                    float(sum(part["area_km2"] for part in parts))))
    out.sort(key=lambda row: -row[2])
    return out or None


def choose_plates(grid, cfg, land, elev, hydro, civ, fantasy, settle, names,
                  max_continents=5, max_regions=6, region_frame=WHOLE_REGIONS,
                  outline=True):
    """
    Returns a list of plate descriptions, world first, then continents, then
    regions. Each is a dict the renderer and the JSON summary both understand.

    A regional plate is named for the realm its hearth founded. With
    ``region_frame="whole"`` it is framed on all of that realm's ground; with
    ``"close"`` on the hearth, its coast and its range, at one fixed scale,
    which cut off any realm larger than the window. With ``outline`` the plate
    records the realm as its ``subject``, and the renderer draws the realm's
    border and quiets the land outside it (:func:`subject_mask`).
    """
    plates = []
    world_name = (names or {}).get("world") or "the world"

    # ---- world plate --------------------------------------------------
    rows = np.nonzero(land.any(axis=1))[0]
    wregion = None
    plane = getattr(grid, "plane", False)
    if plane:
        # A flat world's sheet is the world: drawn whole, nothing cropped.
        from .flat_atlas import world_window
        wregion = world_window(grid)
    elif len(rows):
        # The whole globe, pole to pole. Cropping to the band that holds land
        # cut the top and bottom off the projection's oval (Equal Earth is
        # the default), so the sheet read as a map with its edges sliced.
        wregion = (-90.0, 90.0, -180.0, 180.0)
    plates.append({
        "kind": "world",
        "file": "00-world",
        "title": world_name,
        "title_ref": "world",
        "mode": "world",
        "region": wregion,
        "width_px": int(cfg.plate_width_world),
        "why": ("the whole sheet, drawn flat" if plane
                else "the whole world, pole to pole"),
    })

    # ---- one plate per continent ---------------------------------------
    cont_names = (names or {}).get("continents", {})
    earth = _earth_continents(grid, cfg, land)
    if earth is not None:
        # Real Earth's continents are the ones a reader knows, not its
        # landmasses: Africa, Europe and Asia are one landmass, which drew
        # one plate titled "Asia" from the Atlantic to the Pacific.
        refs = {name: key for key, name in cont_names.items() if isinstance(name, str)}
        # A sheet's number is its identity (its file, its label edits), so
        # a continent the landmass plan already drew keeps that number, and
        # the continents it did not draw take the numbers after them.
        slots = {}
        for i in range(1, max_continents + 1):
            nm = cont_names.get(f"L{i}")
            if any(row[0] == nm for row in earth) and nm not in slots.values():
                slots[i] = nm
        free = (i for i in range(1, 11) if i not in slots)
        for nm, _cells, _area in earth:
            if nm not in slots.values():
                slots[next(free)] = nm
        rows = {row[0]: row for row in earth}
        for i, name in sorted(slots.items()):
            nm, cells, area = rows[name]
            plates.append({
                "kind": "continent",
                "file": f"{i:02d}-{_slugify(nm, f'continent-{i}')}",
                "title": nm,
                "title_ref": f"continents:{refs[nm]}" if nm in refs else None,
                "mode": "continent",
                "region": _bbox_window(grid, cells, margin=0.04,
                                       min_height_km=1800.0, aspect=1.22,
                                       max_expand=0.12),
                "width_px": int(cfg.plate_width_continent),
                "area_km2": area,
                "why": f"Earth's continent {nm}, {area / 1e6:.1f} M km2",
            })
    _, comps = (label_components(grid, land, min_area_km2=CONTINENT_MIN_AREA_KM2)
                if earth is None else (None, []))
    for i, c in enumerate(comps[:max_continents], 1):
        nm = cont_names.get(f"L{i}") or f"Continent {i}"
        plates.append({
            "kind": "continent",
            "file": f"{i:02d}-{_slugify(nm, f'continent-{i}')}",
            "title": nm,
            "title_ref": f"continents:L{i}",
            "mode": "continent",
            "region": _bbox_window(grid, c["cells"], margin=0.04,
                                   min_height_km=1800.0, aspect=1.22,
                                   max_expand=0.12),
            "width_px": int(cfg.plate_width_continent),
            "area_km2": c["area_km2"],
            "why": f"landmass L{i}, {c['area_km2'] / 1e6:.1f} M km2",
        })

    # ---- one regional plate per hearth ---------------------------------
    # Framed on what makes a region worth drawing rather than on the hearth
    # alone: the city, the coast it trades through, the range that waters it.
    if civ is not None and civ.cradles:
        from .sphere import jump_flood_distance
        coast = land & (np.minimum.reduce([
            np.roll(land, 1, 0), np.roll(land, -1, 0),
            np.roll(land, 1, 1), np.roll(land, -1, 1)]) == 0)
        relief = land & (elev > 1400.0)
        big_river = hydro.is_major_river if hasattr(hydro, "is_major_river") else None

        realm_names = (names or {}).get("realms", {})
        city_names = (names or {}).get("cities", {})
        seen = []
        for i, cr in enumerate(civ.cradles[:max_regions], 1):
            lat_c = float(grid.lat2d_deg[cr["row"], cr["col"]])
            lon_c = float(grid.lon2d_deg[cr["row"], cr["col"]])

            # Pull the frame toward nearby coast and relief, so the sheet shows
            # a coastline and a range instead of a thousand km of interior.
            if plane:
                # Straight across the sheet (the nearest way round a torus).
                east, north = grid.offsets_km(float(grid.x_km[cr["col"]]),
                                              float(grid.y_km[cr["row"]]))
                d = np.hypot(east, north)
            else:
                p = grid.xyz[cr["row"], cr["col"]]
                d = np.arccos(np.clip(np.einsum("ijk,k->ij", grid.xyz, p), -1, 1)) \
                    * grid.radius_km
            reach = cfg.plate_region_km * 0.75
            pull_lat, pull_lon, wt = 0.0, 0.0, 0.0
            for field, weight in ((coast, 1.0), (relief, 0.8)):
                near = field & (d < reach)
                if near.any():
                    ys, xs = np.nonzero(near)
                    pull_lat += weight * float(np.mean(grid.lat2d_deg[ys, xs]))
                    pull_lon += weight * float(np.mean(
                        _beside(grid.lon2d_deg[ys, xs], lon_c)))
                    wt += weight
            if wt > 0:
                # Only a third of the way, so the hearth stays on the sheet.
                lat_c = lat_c * 0.66 + (pull_lat / wt) * 0.34
                lon_c = lon_c * 0.66 + (pull_lon / wt) * 0.34

            nm = realm_names.get(f"C{i}") or city_names.get(f"C{i}") or f"Region {i}"
            has_power = False
            if fantasy is not None:
                for r in getattr(fantasy, "regions", []):
                    dy = abs(r["lat"] - lat_c)
                    dx = abs(r["lon"] - lon_c) % 360.0
                    if dy < 14 and min(dx, 360.0 - dx) < 20:
                        has_power = True
                        break
            window = _window_from_km(grid, lat_c, lon_c, cfg.plate_region_km)
            why = ("hearth " + (city_names.get(f"C{i}") or f"Hearth {i}")
                   + ", its coast and its range"
                   + (", with a place of power in reach" if has_power else ""))
            # The realm hearth i founded is realm i - 1: the realm builder
            # seats the hearths first, in order, and never renumbers them.
            held = _realm_ground(settle, land, i - 1)
            if held is not None and region_frame != CLOSE_REGIONS:
                # Framed on all of it, never closer than the old window would
                # have been to a realm smaller than it.
                window = _whole_window(grid, np.argwhere(held), cfg.plate_region_km * 0.6)
                why = f"realm {nm}, framed whole"
            plate = {
                "kind": "region",
                "file": f"{10 + i:02d}-{_slugify(nm, f'region-{i}')}",
                "title": nm,
                "title_ref": f"realms:C{i}" if realm_names.get(f"C{i}") else f"cities:C{i}",
                "mode": "region",
                "region": window,
                "width_px": int(cfg.plate_width_region),
                "why": why,
            }
            if held is not None and outline:
                plate["subject"] = {"realm": i - 1}
            plates.append(plate)
    return plates


def _realm_ground(settle, land, realm_id):
    """The land realm ``realm_id`` holds, or None when it holds none."""
    realm = getattr(settle, "realm", None) if settle is not None else None
    if realm is None or np.shape(realm) != np.shape(land):
        return None
    held = (np.asarray(realm) == realm_id) & np.asarray(land, dtype=bool)
    return held if held.any() else None
