#!/usr/bin/env python3
"""Cut the measured-landform library from NOAA ETOPO 2022 and Natural Earth.

Downloads only the 15-arc-second windows the stamps need (CC0) and the
Natural Earth 10m land polygons (public domain), writes the small compressed
library the app ships, and deletes the raw downloads. Never called by the
application. No GPL or share-alike data.

    python tools/cut_landform_stamps.py
    python tools/cut_landform_stamps.py --only ries
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import math
import ssl
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "assets" / "landforms" / "library.json"
RAW = Path("/tmp/cvx-k8b-landform-raw")
CELL = 15.0 / 3600.0
KM_PER_DEG = math.pi * 6371.0 / 180.0
ETOPO = ("https://www.ngdc.noaa.gov/thredds/dodsC/global/ETOPO2022/15s/"
         "15s_surface_elev_netcdf/ETOPO_2022_v1_15s_{tile}_surface.nc")
LAND_ZIP = "https://naciscdn.org/naturalearth/10m/physical/ne_10m_land.zip"
SOURCE_ETOPO = {
    "name": "NOAA ETOPO 2022 v1 15 arc-second surface elevation",
    "version": "ETOPO 2022 v1",
    "licence": "CC0-1.0",
    "doi": "10.25921/fd45-gt74",
    "vertical": "metres above the EGM2008 geoid, positive up, ice surface",
}
SOURCE_LAND = {
    "name": "Natural Earth 1:10m land",
    "version": "10m physical",
    "licence": "public domain",
    "url": "https://www.naturalearthdata.com/",
}


def _box(lat, lon, height_km, width_km=None):
    """A window around a place, taller than the feature so the border is
    the ground around it and the relief sits on that ground."""
    width_km = height_km if width_km is None else width_km
    dlat = (height_km / 2.0) / KM_PER_DEG
    dlon = (width_km / 2.0) / (KM_PER_DEG * max(0.2, math.cos(math.radians(lat))))
    return {"west": lon - dlon, "south": lat - dlat, "east": lon + dlon, "north": lat + dlat}


def _window(lat, lon, height_km, width_km, pad=1.45):
    box = _box(lat, lon, height_km * pad, width_km * pad)
    box.update(span_km=max(height_km, width_km))
    return box


# Measured places. The window is a little larger than the feature so the
# stamp's edge is the surrounding ground. width_km is east-west.
LANDFORMS = [
    {"id": "serra-da-cangalha", "name": "Serra da Cangalha", "place": "Brazil",
     "kind": "crater", **_window(-8.083, -46.858, 12, 12)},
    {"id": "gweni-fada", "name": "Gweni-Fada", "place": "Chad",
     "kind": "crater", **_window(17.42, 21.75, 22, 22)},
    {"id": "gosses-bluff", "name": "Gosses Bluff", "place": "Australia",
     "kind": "crater", **_window(-23.817, 132.308, 32, 32)},
    {"id": "ries", "name": "Nördlinger Ries", "place": "Germany",
     "kind": "crater", **_window(48.883, 10.617, 36, 36)},
    {"id": "haughton", "name": "Haughton", "place": "Canada",
     "kind": "crater", **_window(75.383, -89.667, 34, 34)},
    {"id": "clearwater", "name": "Clearwater Lakes", "place": "Canada",
     "kind": "crater", **_window(56.13, -74.30, 70, 80)},
    {"id": "manicouagan", "name": "Manicouagan", "place": "Canada",
     "kind": "crater", **_window(51.38, -68.70, 140, 140)},
    {"id": "popigai", "name": "Popigai", "place": "Russia",
     "kind": "crater", **_window(71.65, 111.18, 140, 140)},
    {"id": "vredefort", "name": "Vredefort", "place": "South Africa",
     "kind": "crater", **_window(-27.0, 27.5, 220, 220)},
    {"id": "ngorongoro", "name": "Ngorongoro", "place": "Tanzania",
     "kind": "caldera", **_window(-3.17, 35.58, 32, 32)},
    {"id": "aso", "name": "Aso", "place": "Japan",
     "kind": "caldera", **_window(32.88, 131.10, 36, 36)},
    {"id": "santorini", "name": "Santorini", "place": "Greece",
     "kind": "caldera", **_window(36.40, 25.40, 22, 26)},
    {"id": "yellowstone", "name": "Yellowstone", "place": "United States",
     "kind": "caldera", **_window(44.43, -110.67, 90, 120)},
    {"id": "toba", "name": "Toba", "place": "Indonesia",
     "kind": "caldera", **_window(2.60, 98.80, 50, 130)},
    {"id": "milford", "name": "Milford Sound", "place": "New Zealand",
     "kind": "fjord", **_window(-44.64, 167.90, 28, 36)},
    {"id": "sognefjord", "name": "Sognefjord", "place": "Norway",
     "kind": "fjord", **_window(61.15, 6.4, 70, 220)},
    {"id": "scoresby", "name": "Scoresby Sund", "place": "Greenland",
     "kind": "fjord", **_window(70.7, -25.0, 220, 380)},
    {"id": "nile", "name": "Nile delta", "place": "Egypt",
     "kind": "delta", **_window(31.05, 31.1, 130, 260)},
    {"id": "mississippi", "name": "Mississippi delta", "place": "United States",
     "kind": "delta", **_window(29.4, -89.6, 140, 220)},
    {"id": "lena", "name": "Lena delta", "place": "Russia",
     "kind": "delta", **_window(72.8, 126.8, 280, 420)},
    {"id": "aldabra", "name": "Aldabra", "place": "Seychelles",
     "kind": "atoll", **_window(-9.42, 46.35, 28, 40)},
    {"id": "rangiroa", "name": "Rangiroa", "place": "French Polynesia",
     "kind": "atoll", **_window(-15.12, -147.65, 40, 90)},
    {"id": "kwajalein", "name": "Kwajalein", "place": "Marshall Islands",
     "kind": "atoll", **_window(9.15, 167.4, 80, 130)},
    {"id": "roraima", "name": "Mount Roraima", "place": "Guiana Highlands",
     "kind": "mesa", **_window(5.14, -60.76, 24, 28)},
    {"id": "monument-valley", "name": "Monument Valley", "place": "United States",
     "kind": "mesa", **_window(36.98, -110.10, 28, 36)},
    {"id": "grand-mesa", "name": "Grand Mesa", "place": "United States",
     "kind": "mesa", **_window(39.04, -108.08, 40, 70)},
    {"id": "grand-canyon", "name": "Grand Canyon", "place": "United States",
     "kind": "canyon", **_window(36.15, -112.15, 50, 90)},
    {"id": "etna", "name": "Etna", "place": "Italy",
     "kind": "volcano", **_window(37.75, 15.00, 42, 42)},
    {"id": "hawaii", "name": "Hawai'i", "place": "United States",
     "kind": "volcano", **_window(19.55, -155.55, 160, 150)},
    {"id": "khumbu", "name": "Khumbu", "place": "Nepal",
     "kind": "range", **_window(27.98, 86.88, 55, 60)},
    {"id": "dead-sea", "name": "Dead Sea rift", "place": "Jordan rift",
     "kind": "rift", **_window(31.5, 35.45, 480, 140)},
    {"id": "tibet", "name": "Tibetan plateau", "place": "Tibet",
     "kind": "plateau", "west": 84.0, "south": 30.5, "east": 90.5, "north": 34.5,
     "span_km": 700},
    {"id": "greenland-ice", "name": "Greenland ice sheet", "place": "Greenland",
     "kind": "ice", "west": -62.0, "south": 60.0, "east": -22.0, "north": 83.5,
     "span_km": 2600},
    {"id": "andes", "name": "Andes", "place": "South America",
     "kind": "range", "west": -78.0, "south": -50.0, "east": -63.0, "north": 8.5,
     "span_km": 6500},
]

# (id, name, place, lat, lon, area_km2). The ring is the land polygon whose
# centroid is nearest and whose area is the same order.
ISLANDS = [
    ("iceland", "Iceland", "North Atlantic", 64.8, -18.6, 103000),
    ("ireland", "Ireland", "North Atlantic", 53.2, -8.2, 84000),
    ("great-britain", "Great Britain", "North Atlantic", 54.0, -2.5, 209000),
    ("sicily", "Sicily", "Mediterranean", 37.5, 14.2, 25700),
    ("crete", "Crete", "Mediterranean", 35.2, 24.9, 8300),
    ("cyprus", "Cyprus", "Mediterranean", 35.1, 33.2, 9200),
    ("sri-lanka", "Sri Lanka", "Indian Ocean", 7.6, 80.7, 65600),
    ("taiwan", "Taiwan", "Western Pacific", 23.7, 121.0, 36000),
    ("tasmania", "Tasmania", "Southern Ocean", -42.0, 146.6, 68400),
    ("madagascar", "Madagascar", "Indian Ocean", -19.4, 46.7, 587000),
    ("cuba", "Cuba", "Caribbean", 21.7, -79.0, 110000),
    ("jamaica", "Jamaica", "Caribbean", 18.15, -77.3, 10900),
    ("hispaniola", "Hispaniola", "Caribbean", 19.0, -70.7, 76000),
    ("newfoundland", "Newfoundland", "North Atlantic", 48.6, -55.8, 111000),
    ("hokkaido", "Hokkaido", "North Pacific", 43.4, 142.8, 83000),
    ("north-island", "North Island", "New Zealand", -38.7, 176.0, 114000),
    ("vancouver", "Vancouver Island", "North Pacific", 49.6, -125.6, 32000),
    ("west-falkland", "West Falkland", "South Atlantic", -51.7, -60.1, 4500),
    ("honshu", "Honshu", "North Pacific", 36.4, 138.3, 228000),
]


def _context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _get(url, timeout=180):
    request = urllib.request.Request(url, headers={"User-Agent": "CartoVox-landform-stamps/1.0"})
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, context=_context(), timeout=timeout) as response:
                return response.read()
        except Exception as exc:  # noqa: BLE001 - retry the transfer, then raise
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"could not fetch {url}: {last}")


def _tile_token(north, west):
    ns = f"N{north:02d}" if north >= 0 else f"S{abs(north):02d}"
    ew = f"E{west:03d}" if west >= 0 else f"W{abs(west):03d}"
    return ns + ew


def _tile_of(lat, lon):
    north = int(math.floor(lat / 15.0) * 15 + 15)
    west = int(math.floor(lon / 15.0) * 15)
    if north > 90:
        north = 90
    if west < -180:
        west = -180
    if west >= 180:
        west = 165
    return north, west


def _centers(lo, hi, stride, origin):
    first = math.ceil((lo - origin) / CELL - 0.5 - 1e-9)
    last = math.floor((hi - origin) / CELL - 0.5 + 1e-9)
    if first % stride:
        first += stride - (first % stride)
    if last < first:
        return []
    return list(range(first, last + 1, stride))


def _target(span_km):
    if span_km < 80:
        return 96
    if span_km < 400:
        return 80
    if span_km < 1500:
        return 64
    return 56


def _parse_grid(raw):
    text = raw.decode("ascii", errors="replace")
    marker = text.find("z.z[")
    if marker < 0:
        raise ValueError(text[:500])
    body = text[marker:].split("\n", 1)[1]
    stop = body.find("\nz.")
    if stop >= 0:
        body = body[:stop]
    rows = []
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("["):
            continue
        rows.append([float(part) for part in line.split(",")[1:]])
    if not rows or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("elevation grid did not parse")
    return np.asarray(rows, dtype=np.float64)


def _fetch_slice(north, west, i0, i1, j0, j1, stride, cache):
    tile = _tile_token(north, west)
    url = ETOPO.format(tile=tile) + f".ascii?z[{i0}:{stride}:{i1}][{j0}:{stride}:{j1}]"
    if url not in cache:
        cache[url] = _parse_grid(_get(url))
    return cache[url]


def cut_window(spec, cache):
    west, south, east, north = (spec["west"], spec["south"], spec["east"], spec["north"])
    span = max(north - south, east - west)
    cells = span / CELL
    stride = 1 if cells <= _target(spec["span_km"]) else max(1, int(round(cells / _target(spec["span_km"]))))
    grows = _centers(south, north, stride, -90.0)
    gcols = _centers(west, east, stride, -180.0)
    if len(grows) < 8 or len(gcols) < 8:
        raise ValueError(f"{spec['id']} is only {len(grows)} by {len(gcols)} cells")
    lats = -90.0 + (np.asarray(grows) + 0.5) * CELL
    lons = -180.0 + (np.asarray(gcols) + 0.5) * CELL
    grid = np.full((len(grows), len(gcols)), np.nan)
    # North at row 0. grows runs south to north.
    row_of = {g: len(grows) - 1 - index for index, g in enumerate(grows)}
    groups = {}
    for g in grows:
        lat = -90.0 + (g + 0.5) * CELL
        tn, _tw = _tile_of(lat, lons[0])
        south_edge = tn - 15
        local = int(round((lat - south_edge) / CELL - 0.5))
        for c in gcols:
            lon = -180.0 + (c + 0.5) * CELL
            _tn, tw = _tile_of(lat, lon)
            west_edge = tw
            j = int(round((lon - west_edge) / CELL - 0.5))
            groups.setdefault((tn, tw), {"rows": set(), "cols": set()})
            groups[(tn, tw)]["rows"].add(local)
            groups[(tn, tw)]["cols"].add(j)
            groups[(tn, tw)].setdefault("pairs", []).append((g, c, local, j))
    for (tn, tw), group in groups.items():
        rows = sorted(group["rows"])
        cols = sorted(group["cols"])
        block = _fetch_slice(tn, tw, rows[0], rows[-1], cols[0], cols[-1], stride, cache)
        lookup = {(rows[0] + r * stride, cols[0] + c * stride): block[r, c]
                  for r in range(block.shape[0]) for c in range(block.shape[1])}
        for g, c, local, j in group["pairs"]:
            grid[row_of[g], gcols.index(c)] = lookup[(local, j)]
    bad = ~np.isfinite(grid) | (grid < -12000) | (grid > 9000)
    if bad.mean() > 0.25:
        raise ValueError(f"{spec['id']} is mostly empty ({bad.mean():.0%})")
    border = np.concatenate([
        grid[0, :], grid[-1, :], grid[1:-1, 0], grid[1:-1, -1]])
    finite = border[np.isfinite(border) & (border > -12000) & (border < 9000)]
    level = float(np.median(finite)) if finite.size else 0.0
    relief = np.where(bad, 0.0, grid - level)
    mid = float((lats[0] + lats[-1]) / 2.0)
    width_km = abs(float(lons[-1] - lons[0])) * KM_PER_DEG * math.cos(math.radians(mid))
    height_km = abs(float(lats[0] - lats[-1])) * KM_PER_DEG
    stored = np.clip(np.rint(relief), -32767, 32767).astype("<i2")
    blob = base64.b64encode(zlib_compress(np.ascontiguousarray(stored).tobytes())).decode("ascii")
    print(f"{spec['id']}: {stored.shape[0]}x{stored.shape[1]}  "
          f"{width_km:.0f} x {height_km:.0f} km  "
          f"relief {float(stored.min())} to {float(stored.max())} m  stride {stride}")
    return {
        "id": spec["id"], "name": spec["name"], "place": spec["place"], "kind": spec["kind"],
        "west": round(float(lons[0]), 5), "south": round(float(lats[-1]), 5),
        "east": round(float(lons[-1]), 5), "north": round(float(lats[0]), 5),
        "width_km": round(width_km, 1), "height_km": round(height_km, 1),
        "rows": int(stored.shape[0]), "cols": int(stored.shape[1]), "stride": int(stride),
        "relief_m": [int(stored.min()), int(stored.max())],
        "relief": blob,
        "source": SOURCE_ETOPO["name"], "version": SOURCE_ETOPO["version"],
        "licence": SOURCE_ETOPO["licence"],
    }


def zlib_compress(raw):
    import zlib
    return zlib.compress(raw, 9)


def _rings(shp_bytes):
    data = shp_bytes
    offset = 100
    rings = []
    while offset + 8 <= len(data):
        length = int.from_bytes(data[offset + 4:offset + 8], "big") * 2
        content = data[offset + 8:offset + 8 + length]
        offset += 8 + length
        if len(content) < 44:
            continue
        kind = int.from_bytes(content[0:4], "little")
        if kind != 5:
            continue
        parts = int.from_bytes(content[36:40], "little")
        count = int.from_bytes(content[40:44], "little")
        starts = [int.from_bytes(content[44 + 4 * i:48 + 4 * i], "little") for i in range(parts)]
        points = np.frombuffer(content, dtype="<f8", count=count * 2, offset=44 + 4 * parts)
        if points.size != count * 2:
            continue
        points = points.reshape(count, 2)
        for index, start in enumerate(starts):
            end = starts[index + 1] if index + 1 < parts else count
            ring = points[start:end]
            if len(ring) >= 4 and np.allclose(ring[0], ring[-1]):
                ring = ring[:-1]
            if len(ring) >= 4:
                rings.append(ring)
    return rings


def _km_ring(lon, lat):
    clon, clat = float(np.mean(lon)), float(np.mean(lat))
    east = (lon - clon) * KM_PER_DEG * math.cos(math.radians(clat))
    north = (lat - clat) * KM_PER_DEG
    return east - float(np.mean(east)), north - float(np.mean(north)), clat, clon


def _area(east, north):
    return abs(float(np.dot(east, np.roll(north, -1)) - np.dot(north, np.roll(east, -1)))) * 0.5


def _simplify(east, north, limit=110):
    points = np.column_stack([east, north])
    low, high = 0.05, max(20.0, float(np.ptp(east) + np.ptp(north)) / 20.0)
    best = points
    for _step in range(18):
        mid = (low + high) / 2.0
        kept = _douglas(points, mid)
        best = kept
        if len(kept) > limit:
            low = mid
        else:
            high = mid
    if len(best) > limit:
        best = best[::max(1, int(math.ceil(len(best) / limit)))]
    return best


def _douglas(points, epsilon):
    if len(points) < 3:
        return points
    start, end = points[0], points[-1]
    edge = end - start
    length = float(np.hypot(*edge))
    if length < 1e-9:
        dist = np.hypot(points[:, 0] - start[0], points[:, 1] - start[1])
    else:
        dist = np.abs(edge[0] * (start[1] - points[:, 1]) - edge[1] * (start[0] - points[:, 0])) / length
    index = int(np.argmax(dist))
    if dist[index] <= epsilon:
        return np.vstack([start, end])
    left = _douglas(points[:index + 1], epsilon)
    right = _douglas(points[index:], epsilon)
    return np.vstack([left[:-1], right])


def cut_islands(raw_zip):
    archive = zipfile.ZipFile(io.BytesIO(raw_zip))
    name = next(item for item in archive.namelist() if item.endswith(".shp"))
    candidates = []
    for ring in _rings(archive.read(name)):
        east, north, clat, clon = _km_ring(ring[:, 0], ring[:, 1])
        area = _area(east, north)
        if area < 1500:
            continue
        candidates.append((clat, clon, area, east, north))
    islands = []
    for ident, title, place, lat, lon, expect in ISLANDS:
        best = None
        for clat, clon, area, east, north in candidates:
            if not (0.2 * expect <= area <= 5.0 * expect):
                continue
            de = (clon - lon) * KM_PER_DEG * math.cos(math.radians(lat))
            dn = (clat - lat) * KM_PER_DEG
            distance = math.hypot(de, dn)
            if distance > 350:
                continue
            if best is None or distance < best[0]:
                best = (distance, area, east, north, clat, clon)
        if best is None:
            raise ValueError(f"no Natural Earth ring for {ident}")
        _distance, area, east, north, clat, clon = best
        simple = _simplify(east, north)
        width = float(simple[:, 0].max() - simple[:, 0].min())
        height = float(simple[:, 1].max() - simple[:, 1].min())
        ring = [[round(float(x), 2), round(float(y), 2)] for x, y in simple]
        print(f"{ident}: {len(ring)} points  {width:.0f} x {height:.0f} km  "
              f"area {area:.0f} km²  centroid {clat:.2f}, {clon:.2f}")
        islands.append({
            "id": ident, "name": title, "place": place, "kind": "island",
            "width_km": round(width, 1), "height_km": round(height, 1),
            "area_km2": int(round(area)),
            "centroid_lat": round(clat, 3), "centroid_lon": round(clon, 3),
            "ring": ring,
            "source": SOURCE_LAND["name"], "version": SOURCE_LAND["version"],
            "licence": SOURCE_LAND["licence"],
        })
    return islands


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", default="", help="cut just this landform id")
    args = parser.parse_args(argv)
    RAW.mkdir(parents=True, exist_ok=True)
    chosen = [item for item in LANDFORMS if not args.only or item["id"] == args.only]
    if not chosen:
        raise SystemExit(f"unknown landform {args.only}")
    cache = {}
    landforms = []
    for spec in chosen:
        record = cut_window(spec, cache)
        span = record["relief_m"][1] - record["relief_m"][0]
        if span < 8 and spec["kind"] != "atoll":
            print(f"drop {spec['id']}: relief only {span} m")
            continue
        if span < 2:
            print(f"drop {spec['id']}: flat")
            continue
        landforms.append(record)
    islands = []
    if not args.only:
        print("Natural Earth land…")
        islands = cut_islands(_get(LAND_ZIP, timeout=180))
    else:
        existing = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
        islands = existing.get("islands") or []
        if args.only and existing.get("landforms"):
            by_id = {item["id"]: item for item in existing["landforms"]}
            for record in landforms:
                by_id[record["id"]] = record
            landforms = list(by_id.values())
    document = {
        "version": 1,
        "landforms_source": SOURCE_ETOPO,
        "islands_source": SOURCE_LAND,
        "landforms": landforms,
        "islands": islands,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(document, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}  {OUT.stat().st_size / 1e6:.2f} MB  "
          f"{len(landforms)} landforms, {len(islands)} islands")
    # The raw responses and the zip live only in this process and in RAW.
    for child in RAW.iterdir():
        child.unlink()
    RAW.rmdir()


if __name__ == "__main__":
    main(sys.argv[1:])
