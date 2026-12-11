"""The offline Earth foundation for the two choices on Create."""
import io

from .planet_comparison import EARTH

BUNDLE = "earth-etopo2022-025deg.npz"
PLANET = {
    "radius_km": EARTH["radius_km"], "gravity": EARTH["gravity_ms2"],
    "axial_tilt_deg": EARTH["axial_tilt_deg"], "day_length_hours": EARTH["day_hours"],
    "year_length_days": EARTH["year_local_days"], "orbital_eccentricity": EARTH["eccentricity"],
    "longitude_of_periapsis_deg": 102.9, "stellar_irradiance_wm2": EARTH["starlight_wm2"],
    "surface_pressure_bar": EARTH["surface_pressure_bar"], "star_luminosity_solar": 1.0,
    "star_mass_solar": 1.0, "orbital_distance_au": 1.0, "glacial_history_strength": 1.0,
}


def planet_settings(mode):
    """Measured geography has no generated skylands or magical anomalies."""
    return {**PLANET, "fantasy_enabled": False, "lake_display_profile": "scientific"} if mode == "observed" else dict(PLANET)


def _asset(filename):
    from .web_assets import WebAssets
    found = WebAssets.default().read("assets/reference/" + filename)
    if found is None:
        raise FileNotFoundError(filename)
    return found[0]


def foundation(physical_names, earth_mode="simulated"):
    """The same portable numeric foundation at both tiers, read in metres."""
    return {
        "bytes": _asset(BUNDLE), "filename": "source_heightfield.npz",
        "source_bytes": None, "source_filename": "",
        "preparation": {"terrain_image_mode": "auto", "terrain_sea_level_fraction": 0.5,
                        "report": {"source_filename": BUNDLE, "world_completion": {"enabled": False},
                                   "outcome": {"ground": "as_supplied"},
                                   "real_earth": ("observed" if earth_mode == "observed" else
                                                  "named" if physical_names else "generated")}},
    }


DOSSIER = ("Ground elevations come from NOAA ETOPO 2022 v1 (CC0). "
           "Climate is simulated rather than observed.")
NAME_CREDIT = "Matched physical features use names from Natural Earth (public domain)."

#: What a real name's simulated feature must share with the real one.
RANGE_SHARE = 0.10
WATER_SHARE = 0.05
LAKE_SHARE = 0.50
DESERT_SHARE = 0.35
CONTINENT_SHARE = 0.35
RIVER_SHARE = 0.45
#: With the generation's joined courses and basins (_name_rivers_by_basin):
#: the share of a real river's line on land that must drain to the course's
#: end, the share of the whole course on that river's system, and the
#: fewest cells of course on the real line itself. A real line shorter than
#: RIVER_MIN_LINE_KM (the Shatt al-Arab, a delta branch) names no basin: it
#: names a river only by the valley test.
RIVER_BASIN_SHARE = 0.5
RIVER_COURSE_SHARE = 0.3
RIVER_MIN_LINE_CELLS = 3
RIVER_MIN_LINE_KM = 500.0
#: How far a course's end, or the lake it ends in, may lie from the real
#: mouth: a simulated coast puts a delta a few cells along the shore.
MOUTH_REACH_KM = 300.0
MOUTH_REACH_CELLS = 5.5
#: How far a cell may lie from the real feature, in cells of the build grid.
TOLERANCE_CELLS = 2.5
#: A summit can stand farther from the named peak on the same range; the
#: simulated high ground of a coarse grid is broader than the real summit.
PEAK_TOLERANCE_KM = 700.0
#: A natural region can sit this far from the centre of a real physiographic
#: region and still be the same ground: these are broad areas, not points.
REGION_TOLERANCE_KM = 300.0
#: A river's outlet must be this close to the real river's mouth.
MOUTH_CELLS = 3.0

#: The app's four shapes of enclosed water are coarse: a sea can be a
#: channel, a strait can be a gulf. Every marine class may name any of them.
WATER_CLASSES = {
    "sea": frozenset(("sea", "gulf", "channel", "sound", "strait", "bay")),
    "strait": frozenset(("strait", "sound", "channel", "sea", "gulf")),
    "gulf": frozenset(("gulf", "bay", "sea", "channel", "sound")),
    "bay": frozenset(("bay", "gulf", "inlet", "lagoon", "fjord", "sea", "sound", "channel")),
}
LAKE_CLASSES = frozenset(("lake", "alkaline lake"))
REGION_CLASSES = {
    "plateau": frozenset(("plateau",)),
    "basin": frozenset(("basin", "depression")),
    "plain": frozenset(("plain", "lowland", "coast", "valley", "foothills", "geoarea",
                        "tundra", "wetlands", "isthmus", "peninsula", "delta")),
    "coastal_plain": frozenset(("coast", "plain", "lowland", "peninsula", "isthmus",
                                "delta", "geoarea", "island", "island group")),
    "hills": frozenset(("foothills", "plain", "lowland", "plateau", "geoarea",
                        "island", "island group")),
}


def _reference():
    """The packaged Natural Earth label images, names and classes."""
    import json
    import numpy as np
    with np.load(io.BytesIO(_asset("earth-physical-names.npz")), allow_pickle=False) as archive:
        names = json.loads(str(archive["names"]))
        kinds = json.loads(str(archive["kinds"]))
        ranks = (json.loads(str(archive["ranks"])) if "ranks" in archive.files else {})
        weights = (json.loads(str(archive["weights"])) if "weights" in archive.files else {})
        masks = {bucket: np.asarray(archive[bucket]) for bucket in names if bucket in archive.files}
        out = {"names": names, "kinds": kinds, "masks": masks,
               "ranks": ranks, "weights": weights,
               "river_mouths": (np.asarray(archive["river_mouths"])
                                if "river_mouths" in archive.files else None),
               "peak_elevations": (json.loads(str(archive["peak_elevations"]))
                                   if "peak_elevations" in archive.files else []),
               "peak_ranges": (json.loads(str(archive["peak_ranges"]))
                               if "peak_ranges" in archive.files else [])}
    return out


def _cell_size_km(grid):
    return max(float(getattr(grid, "dlat_km", 0.0) or 0.0),
               float(getattr(grid, "radius_km", 6371.0)) * 3.141592653589793 / max(int(grid.h), 1))


def _tolerance_km(grid, cells=TOLERANCE_CELLS):
    return max(90.0, cells * _cell_size_km(grid))


def _sample(mask, grid):
    """The reference image on the build grid's cells, nearest source cell."""
    import numpy as np
    mask = np.asarray(mask)
    h, w = mask.shape
    rows = np.minimum(((np.arange(grid.h) + .5) * h / grid.h).astype(int), h - 1)
    cols = np.minimum(((np.arange(grid.w) + .5) * w / grid.w).astype(int), w - 1)
    return mask[np.ix_(rows, cols)]


def _nearest(grid, mask):
    """Distance (km) and label of the nearest cell of each mask label."""
    import numpy as np
    sampled = _sample(mask, grid)
    if not (sampled > 0).any():
        return None
    from .sphere import jump_flood_distance
    return jump_flood_distance(grid, sampled > 0, labels=sampled.astype(np.int64))


def _disk(grid, row, col, radius):
    import numpy as np
    radius = max(0, int(radius))
    rows = np.arange(max(0, row - radius), min(int(grid.h), row + radius + 1))
    cols = np.arange(max(0, col - radius), min(int(grid.w), col + radius + 1))
    rr, cc = np.meshgrid(rows, cols, indexing="ij")
    keep = (rr - row) ** 2 + (cc - col) ** 2 <= radius * radius
    return np.stack([rr[keep], cc[keep]], axis=1)


def _cells(feature, grid):
    """The simulated cells a measured feature holds, or a disk round its anchor."""
    import numpy as np
    cells = feature.get("cells")
    if cells is not None and len(cells):
        return np.asarray(cells, dtype=np.int64).reshape(-1, 2)
    row, col = feature.get("row"), feature.get("col")
    if row is None or col is None:
        row = int(np.clip((90.0 - float(feature.get("centroid_lat") or 0.0))
                          / 180.0 * grid.h, 0, grid.h - 1))
        col = int(np.clip((float(feature.get("centroid_lon") or 0.0) + 180.0)
                          / 360.0 * grid.w, 0, grid.w - 1))
    area = max(float(feature.get("area_km2") or 0.0), 1.0)
    radius = max(1, int(round((area ** .5) / max(_cell_size_km(grid), 1.0) / 3.0)))
    return _disk(grid, int(row), int(col), min(radius, 12))


def _votes(cells, nearest, tolerance_km):
    """How many cells of a simulated feature lie nearest each real label."""
    import numpy as np
    if nearest is None or len(cells) == 0:
        return {}
    distance, labels = nearest
    d = distance[cells[:, 0], cells[:, 1]]
    ids = labels[cells[:, 0], cells[:, 1]]
    ids = ids[(d <= tolerance_km) & (ids > 0)]
    if ids.size == 0:
        return {}
    counts = np.bincount(ids)
    return {int(index): int(counts[index]) for index in np.flatnonzero(counts)}


def _choose(votes, total, reference, bucket, used, share, allowed=None):
    names = reference["names"][bucket]
    kinds = reference["kinds"].get(bucket) or []
    ranks = reference.get("ranks", {}).get(bucket) or []
    weights = reference.get("weights", {}).get(bucket) or []
    candidates = []
    for index, count in votes.items():
        if count < max(1, share * total):
            continue
        if allowed and index < len(kinds) and kinds[index] not in allowed:
            continue
        name = names[index] if index < len(names) else ""
        if not name or name in used:
            continue
        candidates.append((index, count))
    if not candidates:
        return None
    top = max(count for _, count in candidates)
    # A real feature within a tenth of the winner's overlap and more prominent
    # in Natural Earth takes the name: the simulated Himalaya spans the
    # Kunlun mask too, but Everest's range is the Himalaya. A main river stem
    # outranks the delta branch that happens to lie closer to the outlet.
    close = [row for row in candidates if row[1] >= top * 0.93]
    if len(close) > 1 and ranks:
        index, _ = min(close, key=lambda row: (
            ranks[row[0]] if row[0] < len(ranks) else 99,
            -(weights[row[0]] if row[0] < len(weights) else 0),
            -row[1], row[0]))
        return index, names[index]
    index, _ = max(candidates, key=lambda row: (row[1], -row[0]))
    return index, names[index]


def _name_sites(named, bucket, index, name):
    listing = {"oceans": "ocean_sites", "waters": "water_sites", "lakes": "lake_sites"}.get(bucket)
    if listing is not None:
        rows = named.get(listing) or []
        if 0 <= index < len(rows):
            rows[index]["name"] = name


OBSERVED_DOSSIER = "Terrain, climate, rivers, lakes and land cover come from Earth data. Peoples, settlements and history are generated."


def observed_sources():
    """Preserve providers' credit lines from the release that supplied the fields."""
    import json
    from .observed_earth import MANIFEST
    etopo = json.loads(_asset(BUNDLE.replace(".npz", ".json")))
    records = json.loads(_asset(MANIFEST))["sources"]
    return [etopo["citation"] + " (CC0).", *(record["credit"] for record in records)]


def ocean_sites(distance, sea):
    """Label each observed ocean in its deepest interior on the simulated coastline."""
    import numpy as np

    height, width = sea.shape
    with np.load(io.BytesIO(_asset("earth-physical-names.npz")), allow_pickle=False) as archive:
        source = archive["oceans"]
    rows = ((np.arange(height) + .5) * source.shape[0] / height).astype(int)
    cols = ((np.arange(width) + .5) * source.shape[1] / width).astype(int)
    oceans = source[np.ix_(rows, cols)]
    sites = []
    for index in range(1, int(source.max()) + 1):
        inside = sea & (oceans == index)
        if inside.any():
            row, col = np.unravel_index(np.where(inside, distance, -1).argmax(), sea.shape)
            sites.append({"row": int(row), "col": int(col), "shore_distance_km": float(distance[row, col])})
    return sites


def name_features(grid, measured, hydrology, named, reference=None):
    """Give every simulated feature that truly coincides with Earth its real name.

    Terrain features -- continents, ranges, seas, oceans -- are named from the
    ground they sit on, matched generously by overlap. Rivers, lakes and
    deserts take a real name only when the simulation put them where the real
    one is: a river needs the real river in its basin, the real mouth and its
    whole course, lakes included, on the real river's system
    (:func:`_name_rivers_by_basin`); a lake or desert needs most of its own
    area over the real one. One real name goes to one simulated feature, the
    largest overlap.
    """
    import numpy as np
    from .name_continuity import FEATURE_LISTS

    reference = reference or _reference()
    names = reference["names"]
    masks = reference["masks"]
    used = set()
    claimed = set()
    real = named.setdefault("real_earth_names", {})
    known = set()
    for bucket in names:
        known.update(names[bucket][1:])
    # A rebuild carried these names from the world before: keep them, and do
    # not let another feature take one.
    for bucket, rows in names.items():
        for key, value in list((named.get(bucket) or {}).items()):
            if isinstance(value, str) and value in known:
                used.add(value)
                claimed.add(f"{bucket}:{key}")
    tolerance = _tolerance_km(grid)
    nearest = {bucket: _nearest(grid, masks[bucket]) for bucket in
               ("continents", "ranges", "waters", "lakes", "deserts", "oceans", "rivers",
                "islands")
               if bucket in masks}

    def assign(bucket, index, key, votes, total, share, allowed=None, source=None):
        chosen = _choose(votes, total, reference, source or bucket, used, share, allowed)
        if chosen is None:
            return False
        _, name = chosen
        named[bucket][key] = name
        named.get("etymology", {}).get(bucket, {}).pop(key, None)
        if bucket == "rivers":
            named.get("rivers_far", {}).pop(key, None)
            named.get("etymology", {}).get("rivers_far", {}).pop(key, None)
        used.add(name)
        claimed.add(f"{bucket}:{key}")
        _name_sites(named, bucket, int(key[1:]) - 1, name)
        real[bucket] = real.get(bucket, 0) + 1
        return True

    for bucket, records, prefix in FEATURE_LISTS:
        if bucket not in names or bucket not in masks:
            continue
        for index, feature in enumerate(measured.get(records) or [], 1):
            key = f"{prefix}{index}"
            if key not in (named.get(bucket) or {}) or f"{bucket}:{key}" in claimed:
                continue
            if bucket == "rivers":
                continue
            cells = _cells(feature, grid)
            total = len(cells)
            votes = _votes(cells, nearest.get(bucket), tolerance)
            if bucket == "continents":
                if not assign(bucket, None, key, votes, total, CONTINENT_SHARE) and "islands" in masks:
                    islands = nearest.get("islands") or _nearest(grid, masks["islands"])
                    nearest["islands"] = islands
                    assign(bucket, None, key, _votes(cells, islands, tolerance), total,
                            CONTINENT_SHARE, source="islands")
            elif bucket == "ranges":
                assign(bucket, None, key, votes, total, RANGE_SHARE)
            elif bucket == "waters":
                allowed = WATER_CLASSES.get(str(feature.get("kind") or "bay"))
                assign(bucket, None, key, votes, total, WATER_SHARE, allowed)
            elif bucket == "lakes":
                assign(bucket, None, key, votes, total, LAKE_SHARE, LAKE_CLASSES)
            elif bucket == "deserts":
                assign(bucket, None, key, votes, total, DESERT_SHARE)
            elif bucket == "oceans":
                row, col = int(feature["row"]), int(feature["col"])
                votes = _votes(np.array([[row, col]]), nearest.get(bucket), tolerance)
                assign(bucket, None, key, votes, 1, 1.0)

    if "rivers" in names and "rivers" in masks:
        # The generation's joined courses and basins first; then the valley
        # test, for a stand-in hydrology and for a river left unnamed.
        judged = _name_rivers_by_basin(grid, measured, hydrology, named, reference, used,
                                       claimed, tolerance)
        _name_rivers_by_valley(grid, measured, hydrology, named, reference, used, claimed,
                               nearest.get("rivers"), tolerance, skip=judged)


def _give_river(named, key, name, used, claimed):
    named["rivers"][key] = name
    named.get("etymology", {}).get("rivers", {}).pop(key, None)
    named.get("rivers_far", {}).pop(key, None)
    named.get("etymology", {}).get("rivers_far", {}).pop(key, None)
    used.add(name)
    claimed.add(f"rivers:{key}")
    real = named.setdefault("real_earth_names", {})
    real["rivers"] = real.get("rivers", 0) + 1


def _measured_rivers(grid, measured, hydrology, named, claimed):
    """``(key, traced river index, traced river)`` for each named river still
    open to a real name: the measured record's anchor is the middle of its
    traced river's path."""
    import numpy as np
    paths = {}
    for index, river in enumerate(getattr(hydrology, "rivers", []) or []):
        path = river.get("path")
        if path is not None and len(path):
            paths[int(path[len(path) // 2])] = (index, river)
    for number, feature in enumerate(measured.get("rivers") or [], 1):
        key = f"R{number}"
        if key not in (named.get("rivers") or {}) or f"rivers:{key}" in claimed:
            continue
        found = paths.get(int(feature["row"]) * grid.w + int(feature["col"]))
        if found is None:
            continue
        index, river = found
        path = river.get("path")
        if path is None or len(np.asarray(path).reshape(-1)) < 3:
            continue
        yield key, index, river


def _name_rivers_by_valley(grid, measured, hydrology, named, reference, used, claimed,
                           path_nearest, tolerance, skip=None):
    """The mouth at the real mouth, and most of the traced path in the real
    river's valley. A crossing or a nearby tributary is not the same river.

    The test for a stand-in hydrology with no joined courses or basins, and
    for the short real lines the basin test does not judge. ``skip`` holds
    the real rivers the basin test judged: a small coastal river by the
    Amazon's mouth is all "in the valley" of the Amazon's last cells."""
    import numpy as np
    names = reference["names"]
    mouth_nearest = (_nearest(grid, reference["river_mouths"])
                     if reference.get("river_mouths") is not None else None)
    mouth_tolerance = max(120.0, MOUTH_CELLS * _cell_size_km(grid))
    for key, _, river in _measured_rivers(grid, measured, hydrology, named, claimed):
        path = np.asarray(river["path"], dtype=np.int64).reshape(-1)
        rows, cols = np.divmod(path, grid.w)
        cells = np.stack([rows, cols], axis=1)
        total = len(cells)
        votes = _votes(cells, path_nearest, tolerance)
        mouth = int(river.get("mouth", path[-1]))
        mouth_cell = np.array([[mouth // grid.w, mouth % grid.w]])
        mouths = _votes(mouth_cell, mouth_nearest, mouth_tolerance) if mouth_nearest else {}
        for label, count in sorted(votes.items(), key=lambda pair: (-pair[1], pair[0])):
            if count < max(3, RIVER_SHARE * total) or label not in mouths:
                continue
            if skip and label in skip:
                continue
            name = names["rivers"][label] if label < len(names["rivers"]) else ""
            if not name or name in used:
                continue
            _give_river(named, key, name, used, claimed)
            break


def _sample_lines(mask, grid):
    """A thin line image on the build grid: a cell holds a line if any source
    pixel inside it does. Nearest-pixel sampling (:func:`_sample`) drops
    every other pixel of a one-pixel river when the grid is coarser than the
    image, and whole short rivers with them."""
    import numpy as np
    mask = np.asarray(mask)
    h, w = mask.shape
    if grid.h >= h and grid.w >= w:
        return _sample(mask, grid)
    rows = np.minimum((np.arange(h) * grid.h) // h, grid.h - 1)
    cols = np.minimum((np.arange(w) * grid.w) // w, grid.w - 1)
    out = np.zeros((int(grid.h), int(grid.w)), dtype=mask.dtype)
    hit_r, hit_c = np.nonzero(mask)
    np.maximum.at(out, (rows[hit_r], cols[hit_c]), mask[hit_r, hit_c])
    return out


def _gap_km(grid, cells, targets):
    """Great-circle distance (km) between the nearest of two sets of flat cells."""
    import numpy as np
    if not len(cells) or not len(targets):
        return float("inf")
    a_r, a_c = np.divmod(np.asarray(cells, dtype=np.int64), grid.w)
    b_r, b_c = np.divmod(np.asarray(targets, dtype=np.int64), grid.w)
    lat = np.deg2rad(90.0 - (np.arange(int(grid.h)) + 0.5) * 180.0 / grid.h)
    lon = np.deg2rad(-180.0 + (np.arange(int(grid.w)) + 0.5) * 360.0 / grid.w)
    p1, l1 = lat[a_r][:, None], lon[a_c][:, None]
    p2, l2 = lat[b_r][None, :], lon[b_c][None, :]
    cos = np.sin(p1) * np.sin(p2) + np.cos(p1) * np.cos(p2) * np.cos(l1 - l2)
    return float(np.arccos(np.clip(cos, -1.0, 1.0)).min() * float(grid.radius_km))


def _river_families(mask, count):
    """Each real river line's system: lines that touch in the reference
    image (a tributary, an upper course under its own name, a delta branch)
    share a number. The Missouri is the Mississippi's, the Darling the
    Murray's, the Jinsha the Yangtze's."""
    import numpy as np
    mask = np.asarray(mask).astype(np.int64)
    parent = np.arange(max(int(count), int(mask.max()) + 1))

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    h, w = mask.shape
    padded = np.pad(mask, 1)
    for dr, dc in ((0, 1), (1, -1), (1, 0), (1, 1)):
        other = padded[1 + dr:1 + dr + h, 1 + dc:1 + dc + w]
        touch = (mask > 0) & (other > 0) & (mask != other)
        for x, y in set(zip(mask[touch].tolist(), other[touch].tolist())):
            parent[root(x)] = root(y)
    return np.array([root(x) for x in range(len(parent))])


def _name_rivers_by_basin(grid, measured, hydrology, named, reference, used, claimed, tolerance):
    """Name each river whose basin holds a real river, from the generation's
    joined courses. Returns the real rivers it judged (every line of at
    least :data:`RIVER_MIN_LINE_KM`), or None when the hydrology has no
    courses or basins.

    A course is a river joined through its lakes, source to end
    (world/river_courses.py). It takes a real river's name when

    * most of the real river's line on land (:data:`RIVER_BASIN_SHARE`) drains
      to the course's own end: the real river lies in its basin;
    * the course ends at the real mouth (:data:`MOUTH_REACH_KM`, measured from
      its end or the lake it ends in), or, reaching the sea, on the real line;
      a real line the reference gives no mouth (a tributary) names nothing;
    * its whole course, the lakes it runs through counted, keeps to the real
      river's system, the lines that touch it in the reference
      (:data:`RIVER_COURSE_SHARE`: the Missouri is the Mississippi's), and
      runs on the real river's own line somewhere.

    The lowest stretch alone is not the test: a simulated lake on the real
    river splits the course there, and the stretch below it often leaves the
    real valley for a few cells. A tributary that ends in another course's
    lake cannot take a name, and one real name goes to one river: the pairs
    are given out best first, by the share of the real river in the basin
    times the share of the course on its line, then the larger basin.
    """
    import numpy as np
    courses = getattr(hydrology, "river_courses", None)
    basins = getattr(hydrology, "drainage_basin_id", None)
    if not courses or basins is None:
        return None
    basins = np.asarray(basins).reshape(-1)
    if basins.size != int(grid.h) * int(grid.w):
        return None
    names = reference["names"]["rivers"]
    lines = _sample_lines(reference["masks"]["rivers"], grid).reshape(-1)
    land = getattr(hydrology, "land", None)
    land = (np.ones(lines.size, dtype=bool) if land is None
            else np.asarray(land, dtype=bool).reshape(-1))
    on_land = np.flatnonzero((lines > 0) & land)
    line_label = lines[on_land].astype(np.int64)
    line_basin = basins[on_land]
    labels = len(names)
    line_total = np.bincount(line_label, minlength=labels)
    mouth_cells = {}
    if reference.get("river_mouths") is not None:
        sampled = _sample_lines(reference["river_mouths"], grid).reshape(-1)
        for cell in np.flatnonzero(sampled):
            mouth_cells.setdefault(int(sampled[cell]), []).append(int(cell))
    line_cells = {}
    for cell in np.flatnonzero(lines):
        line_cells.setdefault(int(lines[cell]), []).append(int(cell))
    from .sphere import jump_flood_distance
    line_distance, line_nearest = jump_flood_distance(
        grid, (lines > 0).reshape(int(grid.h), int(grid.w)),
        labels=lines.reshape(int(grid.h), int(grid.w)).astype(np.int64))
    line_distance, line_nearest = line_distance.reshape(-1), line_nearest.reshape(-1)
    traced = list(getattr(hydrology, "rivers", []) or [])
    lake_id = getattr(hydrology, "lake_id", None)
    lake_id = None if lake_id is None else np.asarray(lake_id).reshape(-1)
    lowest = {int(course["members"][-1]): course for course in courses if course.get("members")}
    reach = max(MOUTH_REACH_KM, MOUTH_REACH_CELLS * _cell_size_km(grid))
    shortest = max(RIVER_MIN_LINE_CELLS, int(np.ceil(RIVER_MIN_LINE_KM / _cell_size_km(grid))))
    family = _river_families(reference["masks"]["rivers"], len(names))
    pairs = []
    for key, index, _ in _measured_rivers(grid, measured, hydrology, named, claimed):
        course = lowest.get(index)
        if course is None or int(course.get("flows_into", -1)) != -1:
            continue
        # The whole joined course, and the lakes it runs through: a lake on
        # the real river is on the river.
        cells = [np.asarray(traced[m]["path"], dtype=np.int64).reshape(-1)
                 for m in course["members"] if 0 <= m < len(traced)]
        through = [int(lake) for lake in course.get("through_lakes") or []]
        if through and lake_id is not None:
            cells.append(np.flatnonzero(np.isin(lake_id, through)))
        cells = np.concatenate(cells)
        if not cells.size:
            continue
        basin = basins[int(course["key"])]
        inside = np.bincount(line_label[line_basin == basin], minlength=labels)
        share = np.divide(inside, np.maximum(line_total, 1))
        held = [int(label) for label in np.flatnonzero(
            (share >= RIVER_BASIN_SHARE) & (line_total >= shortest)) if label > 0]
        if not held:
            continue
        near = line_distance[cells] <= tolerance
        beside = line_nearest[cells]
        end = [int(course.get("mouth", cells[0]))]
        lake = int(course.get("terminal_lake_id", -1))
        if lake >= 0 and lake_id is not None:
            end.extend(int(cell) for cell in np.flatnonzero(lake_id == lake))
        at_sea = str(course.get("terminal_kind")) == "ocean"
        for label in held:
            name = names[label] if label < len(names) else ""
            if not name or name in used:
                continue
            own = int(((beside == label) & near).sum())
            kin = family == family[label]
            system = float((kin[beside] & near).sum()) / cells.size
            if own < RIVER_MIN_LINE_CELLS or system < RIVER_COURSE_SHARE:
                continue
            if label not in mouth_cells:
                # The reference gives this line no mouth: a tributary or an
                # upper course under its own name (the Darling, the
                # Missouri) never names the river that reaches the sea.
                continue
            at_mouth = _gap_km(grid, end, mouth_cells[label]) <= reach
            if not at_mouth and at_sea:
                # The reference's mouth for a river that rises by a lake can
                # sit at its source (the Lena's, by Baikal): reaching the sea
                # at the real river's own line will do.
                at_mouth = _gap_km(grid, end[:1], line_cells.get(label, ())) <= reach
            if not at_mouth:
                continue
            pairs.append((float(share[label]) * own / cells.size,
                          float(course.get("drainage_km2", 0.0)), key, label))
    for _, _, key, label in sorted(pairs, key=lambda row: (-row[0], -row[1], row[2], row[3])):
        name = names[label]
        if name in used or f"rivers:{key}" in claimed:
            continue
        _give_river(named, key, name, used, claimed)
    return {int(label) for label in np.flatnonzero(line_total >= shortest) if label > 0}


def name_peaks(grid, measured, named, reference=None):
    """Name each simulated summit from the real peak of the range it stands in.

    The summit's range keeps the real range name it was given; the highest
    named Natural Earth peak inside that range is the range's principal
    summit (Everest in the Himalaya, K2 in the Karakoram). A summit off every
    real range takes the nearest named peak within a generous reach.
    """
    import numpy as np

    reference = reference or _reference()
    peaks = named.get("peaks")
    names = reference["names"]
    if not isinstance(peaks, dict) or not peaks or "peaks" not in names:
        return
    peak_names = names["peaks"]
    by_range = {}
    elevations = reference.get("peak_elevations") or []
    peak_ranges = reference.get("peak_ranges") or []
    for index in range(1, len(peak_names)):
        label = peak_ranges[index] if index < len(peak_ranges) else 0
        if label:
            by_range.setdefault(label, []).append(index)
    used = set()
    known = set(peak_names[1:])
    for key, value in list(peaks.items()):
        if isinstance(value, str) and value in known:
            used.add(value)
    tolerance = max(PEAK_TOLERANCE_KM, _tolerance_km(grid))
    nearest = _nearest(grid, reference["masks"]["peaks"])
    range_names = names.get("ranges") or []
    real_ranges = {name: index for index, name in enumerate(range_names) if name}
    for index, record in enumerate(measured.get("mountain_ranges") or [], 1):
        key = f"S{index}"
        if key not in peaks:
            continue
        current = peaks.get(key)
        if isinstance(current, str) and current in known:
            used.add(current)
            continue
        chosen = None
        range_name = (named.get("ranges") or {}).get(f"M{index}")
        label = real_ranges.get(range_name)
        if label is not None and by_range.get(label):
            candidates = sorted(by_range[label],
                                key=lambda item: -float(elevations[item] if item < len(elevations) else 0.0))
            for item in candidates:
                name = peak_names[item]
                if name and name not in used:
                    chosen = item
                    break
        summit = record.get("summit") or {}
        if chosen is None and nearest is not None and summit:
            row, col = int(summit.get("row", record.get("row", 0))), int(summit.get("col", record.get("col", 0)))
            distance, labels = nearest
            d, label = distance[row, col], labels[row, col]
            if d <= tolerance and label > 0 and label < len(peak_names):
                name = peak_names[label]
                if name and name not in used:
                    chosen = label
        if chosen is None:
            continue
        name = peak_names[chosen]
        peaks[key] = name
        named.get("etymology", {}).get("peaks", {}).pop(key, None)
        used.add(name)
        for site in named.get("peak_sites") or []:
            if site.get("id") == key:
                site["name"] = name
    named["real_earth_names"] = {**named.get("real_earth_names", {}),
                                 "peaks": sum(1 for k, v in peaks.items() if v in known)}


def name_regions(grid, regions, anchors, named, reference=None):
    """Give a natural region its real name where it sits on a real one.

    Only the kinds that are not already named as a range or desert are
    considered: plateaus, basins, plains, lowlands, coasts and hills. The
    region's own anchor must fall on (or within a cell or two of) a Natural
    Earth region of a matching class. An author's rename always stands.
    """
    reference = reference or _reference()
    masks = reference["masks"]
    names = reference["names"]
    kinds = reference["kinds"]
    if "regions" not in names or "regions" not in masks:
        return
    used = set()
    known = set()
    for bucket in ("regions", "ranges", "deserts", "islands", "capes"):
        known |= set(names.get(bucket, [""])[1:])
    for bucket in names:
        for value in (named.get(bucket) or {}).values():
            if isinstance(value, str) and value in known:
                used.add(value)
    for row in regions or []:
        value = row.get("name")
        if isinstance(value, str) and value in known:
            used.add(value)
    tolerance = max(REGION_TOLERANCE_KM, _tolerance_km(grid))
    transforms = {}

    def nearest(bucket):
        if bucket not in transforms:
            transforms[bucket] = _nearest(grid, masks[bucket]) if bucket in masks else None
        return transforms[bucket]

    def at(row, col, bucket, allowed):
        found = nearest(bucket)
        if found is None:
            return None
        distance, labels = found
        d, label = distance[row, col], labels[row, col]
        if d > tolerance or label <= 0:
            return None
        name = names[bucket][label] if label < len(names[bucket]) else ""
        if not name or name in used:
            return None
        classes = kinds.get(bucket) or []
        if allowed and label < len(classes) and classes[label] not in allowed:
            return None
        return name

    sources = {
        "plateau": (("regions", frozenset(("plateau",))),),
        "basin": (("regions", frozenset(("basin", "depression"))),),
        "plain": (("regions", REGION_CLASSES["plain"]), ("deserts", frozenset(("desert",))),
                  ("ranges", frozenset(("range/mtn",)))),
        "coastal_plain": (("regions", REGION_CLASSES["coastal_plain"]),
                          ("ranges", frozenset(("range/mtn",))),
                          ("islands", frozenset(("island", "island group"))),
                          ("capes", frozenset(("cape",)))),
        "hills": (("regions", REGION_CLASSES["hills"]),
                  ("ranges", frozenset(("range/mtn",))),
                  ("islands", frozenset(("island", "island group")))),
        "mountains": (("ranges", frozenset(("range/mtn",))),),
    }
    matched = 0
    for region in regions or []:
        if region.get("generated_name") is not None:
            continue
        order = sources.get(str(region.get("landform") or ""))
        if not order:
            continue
        anchor = (anchors or {}).get(str(region.get("id")))
        if anchor is None:
            continue
        row, col = int(anchor[0]), int(anchor[1])
        for bucket, allowed in order:
            name = at(row, col, bucket, allowed)
            if name:
                region["name"] = name
                region.pop("generated_name", None)
                matched += 1
                used.add(name)
                break
    named.setdefault("real_earth_names", {})["regions"] = matched


def real_name_counts(named, regions=None, reference=None):
    """How many of each named bucket really carry a Natural Earth name."""
    reference = reference or _reference()
    counts = {}
    islands = set(reference["names"].get("islands", [""])[1:])
    for bucket in ("continents", "oceans", "waters", "ranges", "peaks", "rivers", "lakes",
                   "deserts"):
        known = set(reference["names"].get(bucket, [""])[1:])
        if bucket == "continents":
            known |= islands
        counts[bucket] = sum(1 for value in (named.get(bucket) or {}).values()
                             if isinstance(value, str) and value in known)
    if regions is not None:
        known = islands
        for bucket in ("regions", "ranges", "deserts", "capes"):
            known |= set(reference["names"].get(bucket, [""])[1:])
        counts["regions"] = sum(1 for row in regions
                                if isinstance(row, dict) and row.get("name") in known)
    return counts


def credit(names):
    """The dossier's sentence: what carries a real name, and what is invented."""
    counts = (names or {}).get("real_earth_names") or {}
    if not counts:
        return NAME_CREDIT
    parts = []
    for bucket, one, many in (
            ("continents", "continent", "continents"), ("oceans", "ocean", "oceans"),
            ("waters", "sea, gulf or strait", "seas, gulfs and straits"),
            ("ranges", "mountain range", "mountain ranges"), ("peaks", "peak", "peaks"),
            ("rivers", "river", "rivers"), ("lakes", "lake", "lakes"),
            ("deserts", "desert", "deserts"), ("regions", "natural region", "natural regions")):
        count = int(counts.get(bucket) or 0)
        if count:
            parts.append(f"{count} {one if count == 1 else many}")
    if not parts:
        return NAME_CREDIT
    return (f"Real names: {', '.join(parts)}; nations and cities are invented. "
            "Names come from Natural Earth (public domain).")


def _peak_bytes(tier, profile):
    from .generation_preflight import tier_estimate_bytes
    # End-to-end peaks on the Linux reference laptop, counting Studio and its workers together:
    # 3.19 GiB (Quick) and 8.03 GiB (Full), rounded up with headroom.
    floor = {'quick': 4, 'full': 10}[tier] * 1024**3
    return max(floor, tier_estimate_bytes(tier, profile))


def build_cost(tier, profile, earth_mode="simulated"):
    from .build_estimate import REFERENCE_SECONDS, reference_seconds
    from .build_history import load, timing_machine
    from .build_stamp import current_stamp
    from .job_costs import cost, machine_room
    from .ui_text import Text

    # Include the slower NumPy climate path in checkouts without the native kernel.
    kernel_factor = sum(reference_seconds('generation', tier).values()) / REFERENCE_SECONDS['generation'][tier]
    # Native, end-to-end on the Linux reference laptop under varying load: Quick 95–112 s,
    # Full 425–506 s. Leave headroom before applying the solver adjustment.
    seconds = {'quick': 135, 'full': 600}[tier] * kernel_factor
    observed = earth_mode == "observed"
    if observed:
        seconds = {"quick": 260, "full": 1100}[tier] * kernel_factor
    kind = "observed_earth" if observed else "real_earth"
    machine, stamp = timing_machine(), current_stamp()
    for run in reversed(load()):
        work = run.get('workload') or {}
        if (isinstance(work, dict) and run.get('tier') == tier and work.get('source_kind') == kind
                and work.get('machine') == machine and work.get('generator') == stamp
                and work.get('memory_profile') == profile and work.get('build_kind') == 'generation'):
            seconds = max(seconds, run['seconds'] * 1.2)
            break
    smaller = [(Text("Choose Quick Earth."), _peak_bytes('quick', profile))] if tier == 'full' else []
    return cost(_peak_bytes(tier, profile), seconds, room=machine_room(),
                smaller=smaller, fallback=Text("Free some memory before building Earth."))
