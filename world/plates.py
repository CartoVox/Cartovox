"""
Choosing what to draw.

An atlas is a set of decisions about framing, and up to now those decisions were
made by hand on the command line — which meant iterating on how the maps *look*
required first guessing a `--atlas-region` and usually landing on an empty
quarter of ocean.

This picks the sheets automatically:

    * one world plate, cropped to the band that actually has land in it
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

from .analysis import label_components


WORLD_PLATE_FILENAME = "00-world.png"
WORLD_UNLABELLED_FILENAME = "00-world-unlabelled.png"
LABEL_OUTPUTS = ("named", "unlabelled", "both")
WORLD_FORMATS = ("projected", "rectangular", "both")
# Paired sheets must carry the same artwork as well as the same framing.
ATLAS_ARTWORK_VERSION = 2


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
    return f"{str(plate_file)}-unlabelled.png"


def plate_output_paths(plate, plates_dir):
    """Paths emitted for one authored plate under its lettering choice."""
    output = plate_label_output(plate)
    stem = str(plate.get("file") or "plate")
    return {
        "named": (os.path.join(plates_dir, stem + ".png")
                  if output in ("named", "both") else None),
        "unlabelled": (os.path.join(
            plates_dir, unlabelled_plate_filename(stem))
            if output in ("unlabelled", "both") else None),
    }


def plate_progress_label(plate):
    """Human-readable plate product without changing the plate count."""
    label = str(plate.get("file") or "plate")[3:]
    output = plate_label_output(plate)
    if output == "both":
        return f"{label} (named + no labels)"
    if output == "unlabelled":
        return f"{label} (no labels)"
    return label


def plate_variant_records(plate, world_dir, named_path=None, audits=None,
                          unlabelled_path=None):
    """Summary records for the files emitted by one simulated atlas plate."""
    audits = audits or {}
    records = []
    if named_path and os.path.isfile(named_path):
        named = dict(plate)
        named.update({
            "artwork_version": ATLAS_ARTWORK_VERSION,
            "variant": "named",
            "label_mode": "full",
            "path": os.path.relpath(named_path, world_dir),
        })
        audit = audits.get(str(named_path))
        if isinstance(audit, dict):
            named["label_audit"] = audit
        records.append(named)

    if (unlabelled_path is None and named_path
            and plate_label_output(plate) != "named"):
        unlabelled_path = os.path.join(
            os.path.dirname(named_path),
            unlabelled_plate_filename(plate.get("file") or "plate"))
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
        audit = audits.get(str(unlabelled_path))
        if isinstance(audit, dict):
            companion["label_audit"] = audit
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
        os.replace(final, retired)
    os.replace(staging, final)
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


def _slugify(s, fallback):
    if not s:
        return fallback
    out = "".join(ch.lower() if ch.isalnum() else "-" for ch in s)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-") or fallback


def choose_plates(grid, cfg, land, elev, hydro, civ, fantasy, settle, names,
                  max_continents=5, max_regions=6):
    """
    Returns a list of plate descriptions, world first, then continents, then
    regions. Each is a dict the renderer and the JSON summary both understand.
    """
    plates = []
    world_name = (names or {}).get("world") or "the world"

    # ---- world plate --------------------------------------------------
    rows = np.nonzero(land.any(axis=1))[0]
    wregion = None
    if len(rows):
        pad_deg = 6.0
        lat_hi = 90 - rows.min() * 180.0 / grid.h + pad_deg
        lat_lo = 90 - rows.max() * 180.0 / grid.h - pad_deg
        wregion = (max(-90.0, lat_lo), min(90.0, lat_hi), -180.0, 180.0)
    plates.append({
        "kind": "world",
        "file": "00-world",
        "title": world_name,
        "mode": "world",
        "region": wregion,
        "width_px": int(cfg.plate_width_world),
        "why": "the whole known world, cropped to the band that holds land",
    })

    # ---- one plate per continent ---------------------------------------
    _, comps = label_components(grid, land, min_area_km2=2.0e6)
    cont_names = (names or {}).get("continents", {})
    for i, c in enumerate(comps[:max_continents], 1):
        nm = cont_names.get(f"L{i}") or f"Continent {i}"
        plates.append({
            "kind": "continent",
            "file": f"{i:02d}-{_slugify(nm, f'continent-{i}')}",
            "title": nm,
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
            plates.append({
                "kind": "region",
                "file": f"{10 + i:02d}-{_slugify(nm, f'region-{i}')}",
                "title": nm,
                "mode": "region",
                "region": _window_from_km(grid, lat_c, lon_c, cfg.plate_region_km),
                "width_px": int(cfg.plate_width_region),
                "why": "hearth " + (city_names.get(f"C{i}") or f"Hearth {i}")
                       + ", its coast and its range"
                       + (", with a place of power in reach" if has_power else ""),
            })
    return plates
