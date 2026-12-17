#!/usr/bin/env python3
"""Build Earth's seasonal zonal tables for the reality check (TP-6).

    python3 tools/build_earth_zonal_tables.py [--keep-raw] [--isccp-years 2007-2016]

Downloads public climatologies that need no account, key or login, reduces
them to 2.5° latitude bands x 12 months (wind speed: x 4 seasons and the
year) on three kinds of ground -- sea, coast (land within 250 km of the
sea) and inland -- using CartoVox's own land mask
(web/assets/reference/earth-etopo2022-025deg.npz) and the reader's own
classification and reduction (world/earth_seasons.py), and writes the small
table web/assets/reference/earth-zonal-seasons.json with every source's URL,
licence, citation and the downloaded file's SHA-256.

Raw downloads go to out/tp6-raw/ (out/ is gitignored) and are deleted once
the table is written unless --keep-raw is given.

Needs numpy, netCDF4 (the PSL and NCEI files are netCDF-4/HDF5) and
opencv-python-headless (connected water bodies). They are build tools, not
app dependencies: run it from a scratch venv with those three installed.

Every source is US-government work published with no restriction on use or
redistribution (NOAA PSL asks for an acknowledgement, which the table's
``credit`` carries; NCEI's ISCCP-H files say "No constraints on data access
or use."). Method and measurements: docs/design/tp6-reality-check.md.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world import earth_seasons as es  # noqa: E402

RAW = ROOT / "out" / "tp6-raw"
TABLE = ROOT / "web" / "assets" / "reference" / "earth-zonal-seasons.json"
MASK = ROOT / "web" / "assets" / "reference" / "earth-etopo2022-025deg.npz"

PSL = "https://psl.noaa.gov/thredds/fileServer/Datasets/"
ISCCP = ("https://www.ncei.noaa.gov/data/international-satellite-cloud-climate-project-"
         "isccp-h-series-data/access/isccp-basic/hgm/")
PSL_CREDIT = ("data provided by the NOAA PSL, Boulder, Colorado, USA, from their website at "
              "https://psl.noaa.gov")
PSL_TERMS = ("NOAA PSL: freely available, no use restriction stated; PSL asks users to "
             "acknowledge 'data provided by the NOAA PSL, Boulder, Colorado, USA, from their "
             "website at https://psl.noaa.gov' (https://psl.noaa.gov/data/gridded/). "
             "US Government work.")

SOURCES = [
    {"id": "ncep_air2m", "title": "NCEP/NCAR Reanalysis 1, 2 m air temperature, monthly long-term mean 1991-2020",
     "file": "air.2m.mon.ltm.1991-2020.nc", "variable": "air",
     "url": PSL + "ncep.reanalysis.derived/surface_gauss/air.2m.mon.ltm.1991-2020.nc",
     "page": "https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html",
     "license": "Public domain (US Government work); acknowledgement requested",
     "terms": PSL_TERMS,
     "citation": "Kalnay, E. et al. (1996), The NCEP/NCAR 40-Year Reanalysis Project, Bull. "
                 "Amer. Meteor. Soc. 77, 437-471. " + PSL_CREDIT + "."},
    {"id": "ncep_slp", "title": "NCEP/NCAR Reanalysis 1, sea-level pressure, monthly long-term mean 1991-2020",
     "file": "slp.mon.ltm.1991-2020.nc", "variable": "slp",
     "url": PSL + "ncep.reanalysis.derived/surface/slp.mon.ltm.1991-2020.nc",
     "page": "https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html",
     "license": "Public domain (US Government work); acknowledgement requested",
     "terms": PSL_TERMS,
     "citation": "Kalnay, E. et al. (1996), Bull. Amer. Meteor. Soc. 77, 437-471. " + PSL_CREDIT + "."},
    {"id": "ncep_uwnd", "title": "NCEP/NCAR Reanalysis 1, 0.995-sigma eastward wind, monthly long-term mean 1991-2020",
     "file": "uwnd.sig995.mon.ltm.1991-2020.nc", "variable": "uwnd",
     "url": PSL + "ncep.reanalysis.derived/surface/uwnd.sig995.mon.ltm.1991-2020.nc",
     "page": "https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html",
     "license": "Public domain (US Government work); acknowledgement requested",
     "terms": PSL_TERMS,
     "citation": "Kalnay, E. et al. (1996), Bull. Amer. Meteor. Soc. 77, 437-471. " + PSL_CREDIT + "."},
    {"id": "ncep_vwnd", "title": "NCEP/NCAR Reanalysis 1, 0.995-sigma northward wind, monthly long-term mean 1991-2020",
     "file": "vwnd.sig995.mon.ltm.1991-2020.nc", "variable": "vwnd",
     "url": PSL + "ncep.reanalysis.derived/surface/vwnd.sig995.mon.ltm.1991-2020.nc",
     "page": "https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html",
     "license": "Public domain (US Government work); acknowledgement requested",
     "terms": PSL_TERMS,
     "citation": "Kalnay, E. et al. (1996), Bull. Amer. Meteor. Soc. 77, 437-471. " + PSL_CREDIT + "."},
    {"id": "gpcp", "title": "GPCP v2.3 monthly precipitation, long-term mean 1991-2020",
     "file": "precip.mon.ltm.1991-2020.nc", "variable": "precip",
     "url": PSL + "gpcp/precip.mon.ltm.1991-2020.nc",
     "page": "https://psl.noaa.gov/data/gridded/data.gpcp.html",
     "license": "Public domain (US Government distribution); acknowledgement requested",
     "terms": PSL_TERMS,
     "citation": "Adler, R. F. et al. (2018), The Global Precipitation Climatology Project "
                 "(GPCP) Monthly Analysis (New Version 2.3) and a Review of 2017 Global "
                 "Precipitation, Atmosphere 9, 138. " + PSL_CREDIT + "."},
    {"id": "oisst", "title": "NOAA OI SST V2, monthly long-term mean 1991-2020 (1°)",
     "file": "sst.ltm.1991-2020.nc", "variable": "sst",
     "url": PSL + "noaa.oisst.v2/sst.ltm.1991-2020.nc",
     "page": "https://psl.noaa.gov/data/gridded/data.noaa.oisst.v2.html",
     "license": "Public domain (US Government work); acknowledgement requested",
     "terms": PSL_TERMS,
     "citation": "Reynolds, R. W. et al. (2002), An Improved In Situ and Satellite SST "
                 "Analysis for Climate, J. Climate 15, 1609-1625. " + PSL_CREDIT + "."},
]

ISCCP_SOURCE = {
    "id": "isccp_h", "title": "ISCCP-H Basic HGM monthly mean cloud amount (1°), mean of the years used",
    "variable": "cldamt", "url": ISCCP,
    "page": "https://www.ncei.noaa.gov/products/climate-data-records/international-satellite-cloud-climatology",
    "license": "No constraints on data access or use (NOAA NCEI Climate Data Record)",
    "terms": "The files' own 'license' attribute: 'No constraints on data access or use.' US Government work.",
    "citation": "Young, A. H., Knapp, K. R., Inamdar, A., Hankins, W. and Rossow, W. B. (2018), "
                "The International Satellite Cloud Climatology Project H-Series climate data "
                "record product, Earth Syst. Sci. Data 10, 583-593. Rossow, W. B. and Schiffer, "
                "R. A. (1999), Bull. Amer. Meteor. Soc. 80, 2261-2287. Data from NOAA NCEI.",
}


# ---------------------------------------------------------------------------
# Downloads
# ---------------------------------------------------------------------------

def _download(url: str, path: Path) -> str:
    if not path.is_file() or path.stat().st_size == 0:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(path.suffix + ".part")
        # curl, which reads the system's certificates; python.org's Python
        # on macOS has none until its Install Certificates step is run.
        subprocess.run(["curl", "-sS", "-f", "-L", "--retry", "3", "-m", "600",
                        "-A", "cartovox-table-builder", "-o", str(part), url], check=True)
        part.replace(path)
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _read(path: Path, variable: str):
    import netCDF4
    with netCDF4.Dataset(str(path)) as data:
        values = data.variables[variable][:]
        units = getattr(data.variables[variable], "units", "")
        lat = np.asarray(data.variables["lat"][:], dtype=float)
        lon = np.asarray(data.variables["lon"][:], dtype=float)
        licence = getattr(data, "license", "")
    values = np.ma.filled(np.ma.asarray(values, dtype=float), np.nan)
    return values, units, lat, lon, licence


# ---------------------------------------------------------------------------
# Our land mask
# ---------------------------------------------------------------------------

def fine_elevation() -> np.ndarray:
    return np.load(MASK)["elevation"].astype(float)


def fine_land() -> np.ndarray:
    """Land on the quarter-degree ETOPO 2022 grid (north to south, -180..180).

    Ground at or below sea level is sea only where it belongs to a water
    body of at least 300,000 km² (the world ocean and its seas); the
    Caspian, which CartoVox maps as a lake, and the dry depressions under
    sea level (Qattara, the Dead Sea, Turpan, Death Valley) are land, as a
    saved world's lakes are land.
    """
    import cv2
    elevation = fine_elevation()
    water = (elevation <= 0).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(water, connectivity=8)
    # Water across the dateline is one body.
    for a, b in zip(labels[:, 0], labels[:, -1]):
        if a and b and a != b:
            labels[labels == b] = a
    height, width = elevation.shape
    lat = es.row_latitudes(height)
    cell_km2 = (math.radians(360.0 / width) * es.EARTH_RADIUS_KM) * \
        (math.radians(180.0 / height) * es.EARTH_RADIUS_KM) * np.cos(np.deg2rad(lat))
    area = np.bincount(labels.ravel(), weights=np.broadcast_to(cell_km2[:, None], labels.shape).ravel(),
                       minlength=count)
    lon = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    caspian = np.unique(labels[(np.abs(lat - 42.0) < 0.2)[:, None] & (np.abs(lon - 50.5) < 0.2)[None, :]])
    sea = (labels > 0) & (area[labels] >= 300_000.0)
    for label in caspian:
        if label:
            sea &= labels != label
    return ~sea


def _sampler(lat_ds, lon_ds, height, width):
    """Nearest dataset cell for each fine cell: (row index, column index)."""
    lat_f = es.row_latitudes(height)
    lon_f = (-180.0 + (np.arange(width) + 0.5) * 360.0 / width) % 360.0
    rows = np.abs(lat_ds[None, :] - lat_f[:, None]).argmin(axis=1)
    gap = np.abs(((lon_ds % 360.0)[None, :] - lon_f[:, None] + 180.0) % 360.0 - 180.0)
    cols = gap.argmin(axis=1)
    return rows, cols


def _to_fine(values, sample):
    rows, cols = sample
    return values[..., rows[:, None], cols[None, :]]


# ---------------------------------------------------------------------------
# Reduction
# ---------------------------------------------------------------------------

def _round(value, digits):
    return None if not np.isfinite(value) else round(float(value), digits)


def monthly_table(months, classes, digits, surfaces=es.SURFACES):
    """``months`` (12, h, w) on the fine grid -> {surface: [band][month]}."""
    out = {surface: [[None] * 12 for _ in range(es.N_BANDS)] for surface in surfaces}
    for month in range(12):
        means, _ = es.band_reduce(months[month], classes)
        for surface in surfaces:
            column = es.SURFACES.index(surface)
            for band in range(es.N_BANDS):
                out[surface][band][month] = _round(means[band, column], digits)
    return out


def period_mean(months, period):
    weights = es.month_weights(period)
    return np.tensordot(weights, months, axes=(0, 0))


def seasonal_speed_table(u_months, v_months, classes, digits):
    out = {surface: [[None] * len(es.PERIODS) for _ in range(es.N_BANDS)] for surface in es.SURFACES}
    for index, period in enumerate(es.PERIODS):
        speed = np.hypot(period_mean(u_months, period), period_mean(v_months, period))
        means, _ = es.band_reduce(speed, classes)
        for column, surface in enumerate(es.SURFACES):
            for band in range(es.N_BANDS):
                out[surface][band][index] = _round(means[band, column], digits)
    return out


def coarse(field, factor):
    """Block mean of the fine grid, NaN-aware (a world's season frame)."""
    *lead, h, w = field.shape
    blocks = field.reshape(*lead, h // factor, factor, w // factor, factor)
    with np.errstate(invalid="ignore"), _quiet():
        return np.nanmean(blocks, axis=(-3, -1))


class _quiet:
    def __enter__(self):
        import warnings
        self._w = warnings.catch_warnings()
        self._w.__enter__()
        warnings.simplefilter("ignore", RuntimeWarning)

    def __exit__(self, *exc):
        return self._w.__exit__(*exc)


def self_check(fields, land, table, factor=4):
    """Earth against itself at a world's frame resolution (1°).

    The fine fields and mask are block-averaged to 1°, classified and
    reduced by the same code a saved world's frames are, and compared with
    the table: the residual is what the method itself reads as bias when
    the world *is* Earth. Returns, per variable and ground, the largest
    |zone bias| over the five periods and eight zones, and its area-weighted
    mean.
    """
    coarse_land = coarse(land.astype(float), factor) > 0.5
    classes = es.surface_classes(coarse_land)
    world = {period: {} for period in es.PERIODS}
    for name, months in fields.items():
        if name == "wind":
            u, v = coarse(months[0], factor), coarse(months[1], factor)
            for period in es.PERIODS:
                world[period]["wind_speed"] = np.hypot(period_mean(u, period), period_mean(v, period))
                world[period]["zonal_wind"] = period_mean(u, period)
            continue
        c = coarse(months, factor)
        if name == "pressure":
            # As a world's frames are: none where the frame's mean ground is high.
            high = coarse(np.maximum(fine_elevation(), 0.0), factor) > es.PRESSURE_MAX_GROUND_M
            c = np.where(high[None], np.nan, c)
        for period in es.PERIODS:
            world[period][name] = period_mean(c, period)
    result = es.compare_fields(world, coarse_land, table)
    out = {}
    for name, spec in es.VARIABLES.items():
        for surface in spec["surfaces"]:
            biases, weights = [], []
            for period in es.PERIODS:
                for row in result["results"][period].get(name, {}).get(surface, []):
                    if row["bias"] is not None and row["share"] > es.HEADLINE_MIN_SHARE:
                        biases.append(abs(row["bias"]))
                        weights.append(row["share"])
            if biases:
                out[f"{name}.{surface}"] = {
                    "max_abs_bias": round(max(biases), 3),
                    "mean_abs_bias": round(float(np.average(biases, weights=weights)), 3)}
    return out, result["ground_share"]


# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--keep-raw", action="store_true", help="keep out/tp6-raw/ afterwards")
    parser.add_argument("--isccp-years", default="2007-2016",
                        help="ISCCP-H years averaged for cloud cover (first-last, inclusive)")
    parser.add_argument("--out", type=Path, default=TABLE)
    args = parser.parse_args(argv)
    first, last = (int(part) for part in args.isccp_years.split("-"))
    today = _dt.date.today().isoformat()

    land = fine_land()
    height, width = land.shape
    classes = es.surface_classes(land)
    _, shares = es.band_reduce(np.zeros(land.shape), classes)
    print(f"mask: {land.mean():.3f} of cells land; ground share "
          + ", ".join(f"{s} {shares[:, i].sum():.3f}" for i, s in enumerate(es.SURFACES)), flush=True)

    sources, months = [], {}
    for source in SOURCES:
        path = RAW / source["file"]
        print(f"download {source['file']}", flush=True)
        sha = _download(source["url"], path)
        values, units, lat, lon, licence = _read(path, source["variable"])
        if values.shape[0] != 12:
            raise ValueError(f"{source['file']}: expected 12 months, got {values.shape}")
        fine = _to_fine(values, _sampler(lat, lon, height, width)).astype(np.float32)
        if units.strip().lower() in ("degk", "k", "kelvin"):
            fine = fine - np.float32(273.15)
        months[source["id"]] = fine
        sources.append({key: source[key] for key in
                        ("id", "title", "url", "page", "license", "terms", "citation")}
                       | {"units": units, "sha256": sha, "accessed": today,
                          "file_license_attribute": licence or None})

    cloud_sum = np.zeros((12, height, width))
    cloud_n = np.zeros((12, height, width))
    files = []
    sample = None
    for year in range(first, last + 1):
        for month in range(1, 13):
            name = f"ISCCP-Basic.HGM.v01r00.GLOBAL.{year}.{month:02d}.99.9999.GPC.10KM.CS00.EA1.00.nc"
            print(f"download {name}", flush=True)
            sha = _download(ISCCP + name, RAW / "isccp" / name)
            values, units, lat, lon, licence = _read(RAW / "isccp" / name, "cldamt")
            sample = sample or _sampler(lat, lon, height, width)
            fine = _to_fine(values[0], sample)
            ok = np.isfinite(fine)
            cloud_sum[month - 1][ok] += fine[ok]
            cloud_n[month - 1][ok] += 1
            files.append({"file": name, "sha256": sha})
    with np.errstate(invalid="ignore", divide="ignore"):
        cloud = np.where(cloud_n > 0, cloud_sum / np.maximum(cloud_n, 1), np.nan)
    sources.append({key: ISCCP_SOURCE[key] for key in
                    ("id", "title", "url", "page", "license", "terms", "citation")}
                   | {"units": "percent", "years": [first, last], "accessed": today,
                      "file_license_attribute": licence or None,
                      "files_sha256": hashlib.sha256(json.dumps(files).encode()).hexdigest(),
                      "file_count": len(files)})

    slp = months["ncep_slp"]
    global_slp = np.array([es.area_mean(slp[m]) for m in range(12)])
    # Departures from the global mean, which is taken over every cell;
    # then left out over high ground (es.PRESSURE_MAX_GROUND_M).
    pressure = slp - global_slp[:, None, None]
    pressure = np.where((fine_elevation() > es.PRESSURE_MAX_GROUND_M)[None], np.nan, pressure)
    sst = np.where(land[None], np.nan, np.maximum(months["oisst"], es.SEAWATER_FREEZING_C))

    variables = {
        "temperature": {"units": "°C", "source": "ncep_air2m",
                        "monthly": monthly_table(months["ncep_air2m"], classes, 2)},
        "sst": {"units": "°C", "source": "oisst",
                "monthly": monthly_table(sst, classes, 2, surfaces=("sea",))},
        "pressure": {"units": "hPa", "source": "ncep_slp",
                     "note": "departure from the month's global area-mean sea-level pressure; "
                             "none over ground above 1,000 m",
                     "global_mean_hpa": [round(float(v), 2) for v in global_slp],
                     "monthly": monthly_table(pressure, classes, 2)},
        "wind_speed": {"units": "m/s", "source": "ncep_uwnd+ncep_vwnd",
                       "note": "speed of the period-mean wind at the 0.995 sigma level",
                       "periods": list(es.PERIODS),
                       "seasonal": seasonal_speed_table(months["ncep_uwnd"], months["ncep_vwnd"],
                                                        classes, 2)},
        "zonal_wind": {"units": "m/s", "source": "ncep_uwnd",
                       "monthly": monthly_table(months["ncep_uwnd"], classes, 2)},
        "cloud": {"units": "%", "source": "isccp_h",
                  "monthly": monthly_table(cloud, classes, 1)},
        "precip": {"units": "mm/day", "source": "gpcp",
                   "monthly": monthly_table(months["gpcp"], classes, 3)},
    }
    for name, entry in variables.items():
        entry["surfaces"] = list(es.VARIABLES[name]["surfaces"])

    table = {
        "schema_version": 1,
        "name": "Earth's seasons by latitude and ground",
        "built_utc": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "builder": "tools/build_earth_zonal_tables.py",
        "bands": {"width_deg": es.BAND_DEG, "south_edge_deg": -90.0, "count": es.N_BANDS,
                  "order": "south to north"},
        "months": "January to December",
        "surfaces": list(es.SURFACES),
        "coast_km": es.COAST_KM,
        "mask": {"file": "web/assets/reference/earth-etopo2022-025deg.npz",
                 "grid": "0.25 degree, cell centres",
                 "rule": "sea = ground at or below 0 m in a water body of 300,000 km2 or more "
                         "(the Caspian and dry depressions are land); coast = land within "
                         "250 km of a sea cell centre; inland = other land",
                 "sampling": "each dataset's nearest cell to each quarter-degree cell; "
                             "means area-weighted by cos(latitude)"},
        "area_share": {surface: [round(float(v), 6) for v in shares[:, i]]
                       for i, surface in enumerate(es.SURFACES)},
        "variables": variables,
        "sources": sources,
        "credit": ("NCEP/NCAR Reanalysis 1 (Kalnay et al. 1996), GPCP v2.3 (Adler et al. 2018) "
                   "and NOAA OI SST V2 (Reynolds et al. 2002): " + PSL_CREDIT + ". ISCCP-H "
                   "cloud amount (Young et al. 2018) from NOAA NCEI. Land mask from NOAA ETOPO "
                   "2022 (CC0). Reduced to zonal tables by CartoVox."),
    }
    check, coarse_share = self_check(
        {"temperature": months["ncep_air2m"], "sst": sst, "pressure": pressure,
         "wind": (months["ncep_uwnd"], months["ncep_vwnd"]), "cloud": cloud,
         "precip": months["gpcp"]}, land, table)
    table["self_check"] = {
        "what": "Earth's own fields block-averaged to 1 degree (a world's season frames), "
                "classified and compared by world/earth_seasons.py against this table",
        "ground_share_at_1deg": coarse_share, "residual": check}
    args.out.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")) + "\n",
                        encoding="utf-8")
    print(f"wrote {args.out.relative_to(ROOT)} ({args.out.stat().st_size:,} bytes)")
    for key, value in check.items():
        print(f"  self-check {key}: max {value['max_abs_bias']}, mean {value['mean_abs_bias']}")
    if not args.keep_raw:
        shutil.rmtree(RAW, ignore_errors=True)
        print("removed out/tp6-raw/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
