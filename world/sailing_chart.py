"""An author-facing sailing sheet, composed only from saved evidence.

Seasonal winds retain their own saved sampling grid. Currents are annual
relative vectors, and lanes are mapped connections, never a safety forecast.
"""
from __future__ import annotations

import os
import zipfile
from functools import lru_cache

import numpy as np

SEASONS = ("midwinter", "spring", "midsummer", "autumn")
WIND_FIELDS = tuple(f"season_{s}_wind_{a}" for s in SEASONS for a in "uv")
REQUIRED_FIELDS = ("elevation", "land", "lake", "current_u", "current_v", *WIND_FIELDS)
DEPENDENCIES = ("world_summary.json", "transport_source.json", "atlas_source.json")
WIDTH, HEIGHT = 1760, 1320


def validate_fields(data):
    from .seasonal_inputs import validate_seasonal_fields, frame_version
    missing = set(REQUIRED_FIELDS) - set(data)
    if missing:
        raise ValueError("Sailing chart needs saved fields: " + ", ".join(sorted(missing)))
    shape = np.asarray(data["land"]).shape
    if len(shape) != 2 or min(shape) < 2:
        raise ValueError("Sailing chart needs a nonempty world grid")
    for name in ("elevation", "land", "lake", "current_u", "current_v"):
        field = np.asarray(data[name])
        if field.shape != shape or field.dtype.kind not in "biuf" or not np.isfinite(field).all():
            raise ValueError(f"Sailing chart field {name} does not match the finite world grid")
    validate_seasonal_fields(data, WIND_FIELDS)
    frame_version(data)
    return shape


def source_issue(world_dir):
    from .freshness import stat_stamp
    world_dir = os.path.realpath(world_dir)
    return _source_issue(world_dir, tuple(stat_stamp(os.path.join(world_dir, name))
                                        for name in ("world_data.npz", *DEPENDENCIES)))


NO_SEA = ("This world has no open sea, so there is nothing to sail: sailing directions "
          "need an ocean or sea. Lakes are inland water and are not charted for sailing.")


@lru_cache(maxsize=16)
def _source_issue(world_dir, stamps):
    del stamps
    try:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            shape = validate_fields(data)
            # An all-land world drew four blank panels.
            sea = (~np.asarray(data["land"]).astype(bool) & ~np.asarray(data["lake"]).astype(bool)).any()
        saved_context(world_dir, shape)
    except (OSError, EOFError, KeyError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        return str(exc)
    return None if sea else NO_SEA


def saved_context(world_dir, shape):
    """Read modern recorded routes first; older atlas records remain usable."""
    from .manifest import read_json
    from .transport_facts import read_transport_source
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    if not isinstance(summary, dict):
        raise ValueError("Saved sailing names must be an object")
    source = read_transport_source(world_dir)
    if source is None:
        source = read_json(os.path.join(world_dir, "atlas_source.json"), {}) or {}
    if not isinstance(source, dict):
        raise ValueError("Saved sea-lane source must be an object")
    grid = source.get("grid", {})
    if not isinstance(grid, dict):
        raise ValueError("Saved sea-lane grid must be an object")
    if grid and (grid.get("height"), grid.get("width")) != shape:
        raise ValueError("Saved sea lanes use a different world grid")
    settlement = source.get("settlement", {})
    if not isinstance(settlement, dict):
        raise ValueError("Saved sea-lane settlement must be an object")
    paths = settlement.get("sea_lanes", [])
    if not isinstance(paths, list):
        raise ValueError("Saved sea lanes must be a list")
    lanes = []
    for raw in paths:
        path = np.asarray(raw)
        if not path.size:
            continue
        if (path.ndim != 2 or path.shape[1] != 2 or path.dtype.kind not in "iu"
                or np.any(path < 0) or np.any(path[:, 0] >= shape[0])
                or np.any(path[:, 1] >= shape[1])):
            raise ValueError("Saved sea lane has invalid world cells")
        if len(path) >= 2:
            lanes.append(path)
    names = summary.get("names", {})
    if not isinstance(names, dict):
        raise ValueError("Saved sailing names must be an object")
    waters = names.get("waters", {})
    sites = names.get("water_sites", [])
    if not isinstance(waters, dict) or not isinstance(sites, list):
        raise ValueError("Saved water names need an object and water sites need a list")
    straits = []
    for i, site in enumerate(sites, 1):
        if not isinstance(site, dict):
            raise ValueError("Named water records must be objects")
        if site.get("kind") != "strait":
            continue
        name = waters.get(f"W{i}") or site.get("name")
        if not name:
            continue
        lat, lon = site.get("lat"), site.get("lon")
        if lat is None or lon is None:
            lat = 90 - (float(site["row"]) + .5) * 180 / shape[0]
            lon = -180 + (float(site["col"]) + .5) * 360 / shape[1]
        if not np.isfinite([lat, lon]).all() or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError("Named strait has invalid coordinates")
        straits.append((str(name), float(lon), float(lat)))
    return lanes, straits, bool(source), bool(names.get("water_sites"))


def wind_coordinates(data, shape):
    """Keep old cropped half-grid samples at their original cell centres."""
    from .grid_sampling import compact_shape
    from .seasonal_inputs import frame_version
    h, w = np.asarray(data[WIND_FIELDS[0]]).shape
    legacy = (frame_version(data) == 1 and (h, w) != shape
              and (h, w) == compact_shape(shape) and any(n % 2 for n in shape))
    if legacy:
        return (-180 + (np.arange(w) * 2 + 1) * 360 / shape[1],
                90 - (np.arange(h) * 2 + 1) * 180 / shape[0])
    return (-180 + (np.arange(w) + .5) * 360 / w,
            90 - (np.arange(h) + .5) * 180 / h)


def vector_samples(u, v, lon, lat, ocean):
    """Thin arrows for the page; omit land and lakes using native cell masks."""
    step = max(1, int(np.ceil(len(lon) / 24)))
    rr, cc = np.meshgrid(np.arange(0, len(lat), step), np.arange(0, len(lon), step), indexing="ij")
    x, y = lon[cc], lat[rr]
    native_r = np.clip(((90 - y) * ocean.shape[0] / 180).astype(int), 0, ocean.shape[0] - 1)
    native_c = ((x + 180) * ocean.shape[1] / 360).astype(int) % ocean.shape[1]
    good = ocean[native_r, native_c] & (np.hypot(u[rr, cc], v[rr, cc]) > 1e-9)
    return x[good], y[good], u[rr, cc][good], v[rr, cc][good]


def draw(world_dir, scale, path):
    from . import render
    from types import SimpleNamespace
    from matplotlib.lines import Line2D
    from matplotlib import patheffects
    from matplotlib import pyplot as plt
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        shape = validate_fields(data)
        fields = {key: np.asarray(data[key]) for key in REQUIRED_FIELDS}
        wx, wy = wind_coordinates(data, shape)
    lanes, straits, routes_saved, straits_saved = saved_context(world_dir, shape)
    # Drawing uses only coordinates, never a simulation Grid's metric/xyz
    # rasters. Broadcast coordinates and one byte of backdrop per native
    # cell keep the fixed-size page from allocating four dense QuadMeshes.
    lon = -180 + (np.arange(shape[1]) + .5) * 360 / shape[1]
    lat = 90 - (np.arange(shape[0]) + .5) * 180 / shape[0]
    grid = SimpleNamespace(w=shape[1], h=shape[0], lon_deg=lon, lat_deg=lat,
                           lon2d_deg=np.broadcast_to(lon[None, :], shape),
                           lat2d_deg=np.broadcast_to(lat[:, None], shape))
    ocean = ~fields["land"].astype(bool) & ~fields["lake"].astype(bool)
    backdrop = (~ocean).astype(np.uint8)
    currents = vector_samples(fields["current_u"], fields["current_v"], grid.lon_deg, grid.lat_deg, ocean)
    winds = [vector_samples(fields[f"season_{s}_wind_u"], fields[f"season_{s}_wind_v"], wx, wy, ocean) for s in SEASONS]
    wind_speed = np.concatenate([np.hypot(row[2], row[3]) for row in winds])
    wind_ref = max(float(np.percentile(wind_speed, 85)) if wind_speed.size else 0., 1e-9)
    current_speed = np.hypot(currents[2], currents[3])
    current_ref = max(float(np.percentile(current_speed, 85)) if current_speed.size else 0., 1e-9)
    fig, axes = plt.subplots(2, 2, figsize=(16, 12), dpi=110 * scale)
    try:
        fig.set_facecolor("#f8f4e9")
        fig.suptitle("Sailing directions · winds, currents & sea lanes", fontsize=18, color="#223d48", y=.975)
        for ax, season, wind in zip(axes.flat, SEASONS, winds):
            ax.set_facecolor("#dcecf0")
            ax.imshow(backdrop, extent=(-180, 180, -90, 90), origin="upper", aspect="auto",
                      cmap=render.ListedColormap(["#dcecf0", "#d6d1be"]), vmin=0, vmax=1,
                      interpolation="nearest")
            for route in lanes:
                for segment in render._civilization_route_segments(grid, route):
                    ax.plot(*zip(*segment), color="#a15b35", linewidth=1.2, linestyle=(0, (4, 3)), alpha=.9)
            for vectors, reference, color in ((currents, current_ref, "#137a91"), (wind, wind_ref, "#243d49")):
                x, y, u, v = vectors
                magnitude = np.hypot(u, v)
                shown = np.sqrt(np.clip(magnitude / reference, 0, 3)) / np.maximum(magnitude, 1e-9)
                # Arrows show local compass bearings in the chart plane. Length
                # is comparative within each layer, never a sailing distance.
                ax.quiver(x, y, u * shown, v * shown, color=color,
                          scale=35, width=.0024, alpha=.85, zorder=4)
            for name, lon, lat in straits:
                label = ax.annotate(name, (lon, lat), fontsize=6.5, color="#75432d", xytext=(3, 3), textcoords="offset points", zorder=5)
                label.set_path_effects([patheffects.withStroke(linewidth=2.1, foreground="#f8f4e9")])
            ax.set(title=season.capitalize(), xlim=(-180, 180), ylim=(-90, 90))
            ax.set_xticks(range(-180, 181, 60)); ax.set_yticks(range(-60, 61, 30))
            ax.tick_params(labelsize=7, colors="#51626a")
            ax.grid(alpha=.16, linewidth=.5)
        fig.legend(handles=[Line2D([], [], color="#243d49", marker=">", label="Seasonal wind · arrow points downwind"),
                            Line2D([], [], color="#137a91", marker=">", label="Annual current · arrow points downstream"),
                            Line2D([], [], color="#a15b35", linestyle="--", label="Saved sea lane")],
                   loc="lower center", bbox_to_anchor=(.5, .116), ncol=3, frameon=False, fontsize=9)
        status = (f"{len(lanes)} saved sea lanes" if routes_saved else "Sea-lane records not saved") + " · " + (f"{len(straits)} named straits" if straits_saved else "Named-strait records not saved")
        fig.text(.5, .105, status, ha="center", fontsize=8, color="#75432d")
        fig.text(.5, .078, "Read a lane in your direction of travel: arrows along it help; arrows against it hinder.\nCompare the four seasons. Wind lengths share one scale; current lengths use a separate relative scale.", ha="center", fontsize=9, linespacing=1.5, color="#223d48")
        fig.text(.5, .033, "Seasonal winds keep their saved, possibly coarser grid. Currents are annual, not knots; lanes are not verified safe passages.\nLocal shoals, tides, storms and seasonal ice need other evidence. Nothing below one saved cell is resolved.", ha="center", fontsize=8, linespacing=1.4, color="#51626a")
        fig.subplots_adjust(left=.055, right=.978, top=.923, bottom=.18, hspace=.22, wspace=.13)
        fig.savefig(path, dpi=110 * scale)
    finally:
        plt.close(fig)
