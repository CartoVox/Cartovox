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
           "Climate is simulated rather than observed. Peoples, nations and settlements are generated.")
NAME_CREDIT = "Matched physical features use names from Natural Earth (public domain)."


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


def name_features(grid, measured, hydrology, named):
    """Match only like features at the same location, before maps and lore read them."""
    import json
    import numpy as np
    from .name_continuity import FEATURE_LISTS

    paths = {}
    for river in hydrology.rivers:
        path = river.get("path")
        if path is not None and len(path):
            paths[int(path[len(path) // 2])] = np.asarray(path)

    site_lists = {"oceans": "ocean_sites", "waters": "water_sites", "lakes": "lake_sites"}
    with np.load(io.BytesIO(_asset("earth-physical-names.npz")), allow_pickle=False) as archive:
        labels = json.loads(str(archive["names"]))
        for bucket, records, prefix in FEATURE_LISTS:
            if bucket not in labels:
                continue
            mask = archive[bucket]
            h, w = mask.shape
            used = set()
            for i, feature in enumerate(measured[records]):
                key = f"{prefix}{i + 1}"
                if key not in named[bucket]:
                    continue
                row, col = feature["row"], feature["col"]
                if bucket == "rivers":
                    # A single crossing or a nearby tributary is insufficient.
                    path = paths.get(row * grid.w + col)
                    if path is None or len(path) < 3:
                        continue
                    rows, cols = np.divmod(path, grid.w)
                    ids = mask[((rows + .5) * h / grid.h).astype(int),
                               ((cols + .5) * w / grid.w).astype(int)]
                    counts = np.bincount(ids)
                    if len(counts) < 2:
                        continue
                    index = 1 + int(counts[1:].argmax())
                    if counts[index] < max(3, len(path) * .45):
                        continue
                else:
                    index = mask[int((row + .5) * h / grid.h), int((col + .5) * w / grid.w)]
                    if not index and bucket == "ranges" and feature.get("summit"):
                        summit = feature["summit"]
                        index = mask[int((summit["row"] + .5) * h / grid.h),
                                     int((summit["col"] + .5) * w / grid.w)]
                name = labels[bucket][index]
                if not name or name in used:
                    continue
                used.add(name)
                named[bucket][key] = name
                named["etymology"].get(bucket, {}).pop(key, None)
                if bucket == "rivers":
                    named["rivers_far"].pop(key, None)
                    named["etymology"].get("rivers_far", {}).pop(key, None)
                if bucket in site_lists:
                    named[site_lists[bucket]][i]["name"] = name


def _peak_bytes(tier, profile):
    from .generation_preflight import tier_estimate_bytes
    # End-to-end peaks on the Linux reference laptop, counting Studio and its workers together:
    # 3.19 GiB (Quick) and 8.03 GiB (Full), rounded up with headroom.
    floor = {'quick': 4, 'full': 10}[tier] * 1024**3
    return max(floor, tier_estimate_bytes(tier, profile))


def build_cost(tier, profile, room=None):
    from .build_estimate import REFERENCE_SECONDS, reference_seconds
    from .build_history import load, timing_machine
    from .build_stamp import current_stamp
    from .job_costs import cost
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
    if room is None:
        from .job_costs import machine_room
        room = machine_room()
    return cost(_peak_bytes(tier, profile), seconds, room=room,
                smaller=smaller, fallback=Text("Free some memory before building Earth."))
