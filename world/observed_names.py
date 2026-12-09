"""Natural Earth and HydroLAKES names at their measured features."""

from functools import lru_cache
import json
import re
import unicodedata

import numpy as np

from .name_continuity import FEATURE_LISTS
from .observed_earth import _labels, open_bundle


def outlet_name(path, natural_ids, natural_names, surveyed_ids, surveyed_names):
    """The reach delivering water supplies the name below the last confluence."""
    if surveyed_ids is None:
        return ""
    last = np.asarray(path)[-6:]
    ids = surveyed_ids.ravel()[last]
    observed = ids[ids > 0]
    if not observed.size:
        return ""
    end = observed[-1]
    if np.count_nonzero(ids == end) < 2 or not (ids[-2:] == end).any():
        return ""
    label = surveyed_names[end]

    def words(s):
        letters = unicodedata.normalize("NFKD", s.casefold())
        text = "".join(ch for ch in letters if not unicodedata.combining(ch))
        return tuple(w for w in re.findall(r"[^\W_]+", text) if w not in ("riv", "river", "rio", "riviere"))

    # Where the two surveys use the same name, keep Natural Earth's spelling.
    for n in reversed(natural_ids.ravel()[np.asarray(path)]):
        if n and words(natural_names[n]) == words(label):
            return natural_names[n]
    return label


def apply(grid, measured, hydro, named):
    """Replace physical names before publishing a registry, dossier or map.

    An unlabeled survey cell has no known name. Remove its forged name and
    etymology. A people's language, a polity and an author's edits are separate.
    """
    with open_bundle() as bundle:
        names = json.loads(str(bundle["feature_names"]))
        masks = {
            key: _labels(bundle[key], (grid.h, grid.w))
            for key in names
            if key in bundle and key not in ("lakes", "rivers")
        }
        sword = (
            bundle.get(("quick_" if grid.h == 360 else "") + "sword_labels")
            if grid.h in (360, 720)
            else None
        )
        sword_names = json.loads(str(bundle["sword_names"])) if sword is not None else None
        summits = json.loads(str(bundle["summits"])) if "summits" in bundle else []
    masks["lakes"] = hydro.observed_shore_id
    masks["rivers"] = hydro.observed_named_rivers
    paths = {}
    for river in hydro.rivers:
        path = river.get("path")
        if path is not None and len(path):
            paths[int(path[len(path) // 2])] = np.asarray(path)
    sites = {"lakes": "lake_sites", "waters": "water_sites", "oceans": "ocean_sites"}
    for bucket, records, prefix in FEATURE_LISTS:
        if bucket not in masks:
            continue
        named[bucket] = {}
        named.get("etymology", {}).pop(bucket, None)
        for i, feature in enumerate(measured.get(records, []), 1):
            row, col = feature["row"], feature["col"]
            index = int(masks[bucket][row, col])
            labels = names[bucket]
            if bucket == "continents" and "islands" in masks and masks["islands"][row, col]:
                labels, index = names["islands"], int(masks["islands"][row, col])
            label = feature.get("source_name", "")
            if bucket == "lakes" and "source_name" in feature:
                index = 0  # a different lake can occupy a larger fraction of a shore cell
            cells = feature.pop("_earth_cells", None)
            if cells is not None:
                if bucket == "continents" and "islands" in masks and feature["area_km2"] < 8e6:
                    label = polygon_names(masks["islands"], names["islands"], cells, grid.cell_area_km2)
                if not label:
                    label = polygon_names(
                        masks[bucket], names[bucket], cells, grid.cell_area_km2, bucket == "continents"
                    )
            if bucket == "rivers":
                record = feature.get("_earth_river_index")
                path = hydro.rivers[record]["path"] if record is not None else paths.get(row * grid.w + col)
                if path is not None:
                    # The lower reach identifies a river after a confluence.
                    # Multiple hits avoid borrowing the name of a crossing.
                    lower = path[-max(4, len(path) // 3) :]
                    index = 0
                    label = outlet_name(path, masks[bucket], labels, sword, sword_names)
                    for course, minimum in ((lower, min(2, len(lower))), (path, 0.3 * len(path))):
                        if label:
                            break
                        for field, text in ((masks[bucket], labels), (sword, sword_names)):
                            if field is not None:
                                votes = np.bincount(field.ravel()[course])
                                if len(votes) > 1 and votes[1:].max() >= minimum:
                                    label = text[1 + votes[1:].argmax()]
                                    break
                        if label:
                            break
            if bucket == "ranges" and not index and feature.get("summit"):
                summit = feature["summit"]
                index = masks[bucket][summit["row"], summit["col"]]
            label = label or (labels[index] if index else "")
            if label:
                named[bucket][prefix + str(i)] = label
            if bucket in sites and i <= len(named.get(sites[bucket], ())):
                named[sites[bucket]][i - 1]["name"] = label
    named["rivers_far"] = {}
    named.get("etymology", {}).pop("rivers_far", None)
    named.get("etymology", {}).pop("peaks", None)
    named["peaks"] = {}
    # Keep a summit only when a named mountain lies in its measured cell.
    locations = {}
    for lon, lat, label, *metadata in summits:
        point = (min(grid.h - 1, int((90 - lat) * grid.h / 180)), int((180 + lon) * grid.w / 360) % grid.w)
        locations.setdefault(point, []).append(label)
    peaks = []
    for site in named.get("peak_sites", ()):
        labels = locations.get((site["row"], site["col"]), ())
        if len(labels) == 1:
            named["peaks"][site["id"]] = labels[0]
            peaks.append(dict(site, name=labels[0]))
    # Surveyed summits retain their geographic site and measured height
    # even where a coarse model cell does not form a local maximum.
    used = {(p["row"], p["col"], p["name"]) for p in peaks}
    for k, (lon, lat, label, *meta) in enumerate(summits):
        r, c = min(grid.h - 1, int((90 - lat) * grid.h / 180)), int((lon + 180) * grid.w / 360) % grid.w
        if (r, c, label) in used or not meta or meta[0] is None or meta[0] <= 0:
            continue
        key = f"SurveyPeak{k + 1}"
        named["peaks"][key] = label
        peaks.append(dict(id=key, row=r, col=c, name=label, height_m=meta[0], latitude=lat, longitude=lon))
    named["peak_sites"] = peaks


def regional_names(physiography, grid):
    """A model district can cite the real geography it occupies.

    A model district need not coincide with a named polygon. Keep its
    landform description when the survey supplies no matching geography.
    """
    with open_bundle() as bundle:
        names = json.loads(str(bundle["feature_names"]))
        fields = [
            (_labels(bundle[k], (grid.h, grid.w)).ravel(), names[k])
            for k in ("geography", "islands", "continents")
            if k in bundle
        ]
    labels = physiography["region_map"].ravel()
    order = np.argsort(labels, kind="stable")
    starts = np.searchsorted(labels[order], np.arange(len(physiography["regions"]) + 1))
    area = np.broadcast_to(grid.cell_area_km2, (grid.h, grid.w)).ravel()
    for i, region in enumerate(physiography["regions"]):
        cells = order[starts[i] : starts[i + 1]]
        label = None
        for field, text in fields:
            hist = np.bincount(field[cells], weights=area[cells])
            if len(hist) > 1 and hist[1:].max() > 0.25 * hist.sum():
                label = text[1 + hist[1:].argmax()]
                break
        region["name"] = label


def polygon_names(survey, labels, cells, area, multiple=False):
    """Name only geography intersecting the component, weighting spherical area."""
    r, c = cells.T
    weights = np.bincount(survey[r, c], weights=np.broadcast_to(area, survey.shape)[r, c])
    if weights.size <= 1 or weights[1:].max() <= 0:
        return ""
    ranked = 1 + np.argsort(weights[1:])[::-1]
    if multiple:
        major = [labels[n] for n in ranked if weights[n] > 0.10 * weights.sum()]
        if major:
            return " / ".join(major)
    return labels[ranked[0]]


@lru_cache(maxsize=2)
def _cell_catalogue(shape):
    """Only the two installed naming grids are retained between inspector clicks."""
    with open_bundle() as bundle:
        names = json.loads(str(bundle["feature_names"]))
        layers = {
            k: _labels(bundle[k], shape)
            for k in ("oceans", "waters", "continents", "ranges", "deserts", "islands", "geography")
            if k in bundle
        }
        prefix = "quick_" if shape == (360, 720) else ""
        sword = bundle.get(prefix + "sword_labels") if shape in ((720, 1440), (360, 720)) else None
        reaches = json.loads(str(bundle["sword_names"])) if sword is not None else []
        peaks = {}
        for lon, lat, name, *_ in json.loads(str(bundle["summits"])):
            cell = (
                min(shape[0] - 1, int((90 - lat) * shape[0] / 180)),
                int((180 + lon) * shape[1] / 360) % shape[1],
            )
            peaks.setdefault(cell, []).append(name)
    return names, layers, sword, reaches, peaks


def cell_names(shape, row, col, river, lake, land):
    names, layers, sword, reaches, peaks = _cell_catalogue(tuple(shape))
    labels = list(peaks.get((row, col), ()))
    if lake and lake < len(names["lakes"]):
        labels.append(names["lakes"][lake])
    if river and river < len(names["rivers"]):
        labels.append(names["rivers"][river])
    elif sword is not None and sword[row, col]:
        labels.append(reaches[sword[row, col]])
    for key in (
        ("deserts", "ranges", "geography", "islands", "continents") if land else ("waters", "oceans")
    ):
        if key in layers and layers[key][row, col]:
            labels.append(names[key][layers[key][row, col]])
    return list(dict.fromkeys(label for label in labels if label))


def marine_sites(grid, land):
    """Place a marine name on water inside its Natural Earth polygon."""
    from .analysis import label_by_id, span_km

    names, layers, *_ = _cell_catalogue((grid.h, grid.w))
    ids = layers["waters"]
    components = label_by_id(grid, np.where(~land & (ids > 0), ids.astype(int), -1))
    sites = []
    for component in components:
        cells = component["cells"]
        rows, cols = cells.T
        vectors = grid.xyz[rows, cols]
        areas = np.broadcast_to(grid.cell_area_km2, land.shape)[rows, cols]
        centre = np.average(vectors, axis=0, weights=areas)
        row, col = map(int, cells[np.argmax(vectors @ centre)])
        name = names["waters"][component["id"]]
        if not name:
            continue
        kind = next((word for word in ("strait", "gulf", "bay", "sound", "sea", "channel",
                                       "lagoon", "fjord", "inlet")
                     if word in re.findall(r"[^\W_]+", name.casefold())), "water")
        sites.append(dict(row=row, col=col, source_name=name, kind=kind,
                          area_km2=float(component["area_km2"]), length_km=span_km(grid, cells),
                          lat=float(grid.lat2d_deg[row, col]), lon=float(grid.lon2d_deg[row, col])))
    return sites


@lru_cache(maxsize=1)
def lake_labels():
    with open_bundle() as bundle:
        return json.loads(str(bundle["feature_names"]))["lakes"]


def reach_labeler(natural_ids):
    """Return the mapped local name at a reach, including named tributaries."""
    names, _, sword, reaches, _ = _cell_catalogue(natural_ids.shape)

    def name(path):
        path = np.asarray(path, dtype=np.intp)
        if not path.size:
            return ""
        label = outlet_name(path, natural_ids, names["rivers"], sword, reaches)
        if label:
            return label
        for ids, words in ((natural_ids, names["rivers"]), (sword, reaches)):
            if ids is None:
                continue
            votes = np.bincount(ids.ravel()[path])
            if len(votes) > 1 and votes[1:].max() > len(path) / 2:
                return words[1 + votes[1:].argmax()]
        return ""

    return name
