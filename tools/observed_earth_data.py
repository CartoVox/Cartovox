#!/usr/bin/env python3
"""Cut observed-Earth sources into the compact quarter-degree installer bundle.

The observed Earth is the real ground with the real observed climate, land
cover and river network on it. This development tool downloads the source data
(on a development machine only, never in the app), cuts them onto the same
1440x720 quarter-degree grid as the bundled ETOPO foundation, and writes one
small .npz bundle with a manifest that records every source, its licence,
version, URL, size and SHA-256.

    python3 tools/observed_earth_data.py              # download and cut
    python3 tools/observed_earth_data.py --skip-download
    python3 tools/observed_earth_data.py --check

Each source is streamed one variable and one month (or one tile) at a time,
reduced to the quarter-degree output as it is read, and let go before the
next. The tool prints the process's peak resident memory after every step.

Nothing here is imported by the application: the app only reads the bundle
and its manifest.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import gzip
import hashlib
import io
import json
import os
import struct
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RAW_DEFAULT = Path('~/.cache/cartovox/observed-earth/raw').expanduser()
OUT_DEFAULT = Path('~/.cache/cartovox/observed-earth/build').expanduser()
BUNDLE = 'observed-earth-025deg.npz'
WIDTH, HEIGHT = 1440, 720
CELL_DEG = 360.0 / WIDTH

# Annual TerraClimate files cover the nonpolar land band. NOAA supplies missing land normals.
TERRACLIMATE_ANNUAL = ('http://thredds.northwestknowledge.net:8080/thredds/dodsC/'
                       'TERRACLIMATE_ALL/data/TerraClimate_{variable}_{year}.nc.dods?'
                       '{variable}.{variable}[0:1:11][0:6:4142][0:6:10799]')
TERRACLIMATE_ROWS, TERRACLIMATE_COLS = 691, 1800
NOAA_NORMALS = 'https://downloads.psl.noaa.gov/Datasets/ncep.reanalysis.derived/surface_gauss/'
NOAA_VARIABLES = {'tmin': 'tmin.2m', 'tmax': 'tmax.2m', 'ppt': 'prate.sfc'}
KOPPEN_URL = 'https://ndownloader.figshare.com/files/61012822'
MODIS_TILE = ('https://gibs.earthdata.nasa.gov/wmts/epsg4326/best/'
              'MODIS_Combined_L3_IGBP_Land_Cover_Type_Annual/default/2020-01-01/'
              '500m/3/{row}/{col}.png')
MODIS_ROWS, MODIS_COLS = 5, 10
NATURAL_EARTH = ('https://services.arcgis.com/0xnwbwUttaTjns4i/ArcGIS/rest/services/'
                 'Natural_Earth_quick_start/FeatureServer/%d/query?where=1%%3D1'
                 '&outFields=*&outSR=4326&f=geojson&maxAllowableOffset=0.02'
                 '&geometryPrecision=3&orderByFields=scalerank+DESC,FID'
                 '&resultOffset=0&resultRecordCount=4000')
ELEVATION_POINTS = 'ne_10m_geography_regions_elevation_points'
NE_LAYERS = {
    11: 'ne_10m_rivers_lake_centerlines',
    73: 'ne_10m_geography_regions_polys',
    75: 'ne_10m_geography_marine_polys',
    85: 'ne_10m_lakes',
}

# The GIBS colour map for MODIS IGBP land cover, in source-value order.
MODIS_COLOURS = [
    (0, (134, 202, 227)), (1, (33, 138, 33)), (2, (49, 204, 49)),
    (3, (152, 204, 49)), (4, (150, 250, 150)), (5, (141, 186, 141)),
    (6, (186, 141, 141)), (7, (245, 222, 179)), (8, (218, 235, 157)),
    (9, (255, 213, 0)), (10, (240, 185, 103)), (11, (71, 131, 181)),
    (12, (250, 239, 115)), (13, (255, 0, 0)), (14, (153, 147, 86)),
    (15, (255, 255, 255)), (16, (191, 191, 189)), (17, (134, 202, 227)),
]

SOURCES = {
    'terraclimate': {
        'title': 'TerraClimate monthly climatology 1991-2020',
        'url': 'https://www.climatologylab.org/terraclimate.html',
        'version': 'v1.1, 1991-2020 climatology, 1/30 degree, monthly',
        'license': 'CC-BY-4.0',
        'license_text': ('Creative Commons Attribution 4.0 International; use, '
                         'adapt and share with attribution to TerraClimate.'),
        'credit': ('TerraClimate v1.1, J. T. Abatzoglou, S. Z. Dobrowski, S. A. Parks and K. C. Hegewisch '
                   '(2018), Scientific Data 5, 170191. https://doi.org/10.1038/sdata.2017.191. '
                   'Monthly fields averaged over 1991–2020 and resampled. CC BY 4.0, '
                   'https://creativecommons.org/licenses/by/4.0/'),
    },
    'noaa_normals': {
        'title': 'NCEP/NCAR Reanalysis 1 monthly long-term means',
        'url': 'https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html',
        'version': '1991–2020 normals, T62 Gaussian surface grid',
        'license': 'Public domain (United States Government)',
        'credit': ('NCEP/NCAR Reanalysis 1 data provided by NOAA PSL, Boulder, Colorado, USA, '
                   'https://psl.noaa.gov. Monthly 1991–2020 normals resampled for land '
                   'outside the complete TerraClimate record.'),
    },
    'koppen': {
        'title': 'Koppen-Geiger climate classification 1991-2020',
        'url': 'https://www.gloh2o.org/koppen/',
        'version': 'Maps V3 (January 2026), Beck et al. 2023, 1991–2020 at 0.1 degree',
        'dataset_doi': 'https://doi.org/10.6084/m9.figshare.21789074.v2',
        'license': 'CC-BY-4.0',
        'license_text': ('Creative Commons Attribution 4.0 International, with '
                         'attribution to Beck et al. (2023).'),
        'credit': ('Köppen-Geiger maps V3, Beck et al. (2023), Scientific Data 10, 724, '
                   'https://doi.org/10.1038/s41597-023-02549-6. The 1991–2020 map was '
                   'resampled and its classes translated to CartoVox indices. '
                   'https://creativecommons.org/licenses/by/4.0/'),
    },
    'modis': {
        'title': 'MODIS MCD12Q1 IGBP land cover, 2020',
        'url': 'https://gibs.earthdata.nasa.gov/',
        'version': 'MCD12Q1 Collection 6.1, 2020, via NASA GIBS',
        'license': 'Public domain (NASA)',
        'license_text': ('NASA data are not copyrighted in the United States and '
                         'may be used, reproduced and distributed without restriction.'),
        'colour_key': 'https://gibs.earthdata.nasa.gov/colormaps/v1.3/MODIS_IGBP_Land_Cover_Type.xml',
        'credit': ('MODIS Land Cover Type MCD12Q1 Collection 6.1, M. Friedl and D. Sulla-Menashe, '
                   'NASA LP DAAC and GIBS. https://doi.org/10.5067/MODIS/MCD12Q1.061. '
                   '2020 IGBP classes aggregated to the Earth grid. Public domain.'),
    },
    'hydrolakes': {
        'title': 'HydroLAKES v1.0 lakes and reservoirs',
        'url': 'https://www.hydrosheds.org/products/hydrolakes',
        'version': 'v1.0, global polygon shorelines and lake surface elevations',
        'license': 'CC-BY-4.0',
        'license_text': 'Creative Commons Attribution 4.0 International. https://creativecommons.org/licenses/by/4.0/',
        'credit': ('Lake shorelines and surface elevations adapted from HydroLAKES v1.0, '
                   'Messager, M.L., Lehner, B., Grill, G., Nedeva, I. and Schmitt, O. (2016). '
                   'Nature Communications 7, 13603. https://doi.org/10.1038/ncomms13603. CC-BY-4.0.'),
    },
    'swbd': {
        'title': 'Shuttle Radar Topography Mission Water Body Data',
        'url': 'https://data.nasa.gov/dataset/srtm-water-body-data',
        'version': 'SRTM version 2.1 vector shorelines', 'license': 'Public domain (United States Government)',
        'credit': 'SRTM Water Body Data from NASA and NGA, distributed by USGS EROS. Marine shorelines sampled at surveyed river mouths.',
    },
    'sword': {
        'title': 'SWOT River Database (SWORD)',
        'url': 'https://doi.org/10.5281/zenodo.15299138',
        'version': 'v17b', 'license': 'CC-BY-4.0',
        'credit': ('SWOT River Database v17b, Elizabeth H. Altenau, Tamlin M. Pavelsky, Michael T. Durand, '
                   'Xiao Yang, Renato P. d. M. Frasson and Liam Bendezu (2025). '
                   'https://doi.org/10.5281/zenodo.15299138. Reach geometry and downstream links '
                   'converted to grid receivers. https://creativecommons.org/licenses/by/4.0/'),
    },
    'natural_earth': {
        'title': 'Natural Earth 1:10m physical vectors',
        'url': 'https://www.naturalearthdata.com/downloads/10m-physical-vectors/',
        'version': '5.1.2',
        'license': 'Public domain',
        'license_text': ('Natural Earth data are in the public domain and may be '
                         'used for any purpose without permission.'),
        'credit': ('Natural Earth 1:10m physical vectors (rivers, lakes, seas, '
                   'ranges and deserts); public domain.'),
    },
}

OFFLINE = False


# ---------------------------------------------------------------------------
# Small helpers: download, hashing, memory
# ---------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _download(url: str, path: Path, *, label: str = '') -> Path:
    """Download once, atomically, and never keep a half file."""
    if path.exists() and path.stat().st_size:
        return path
    if OFFLINE:
        raise FileNotFoundError(f'{path} is not cached and --skip-download was given')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.part')
    print(f'downloading {label or path.name}...', flush=True)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"curl/8.0 (CartoVox reference data cutter)"}), timeout=300) as response, temporary.open('wb') as out:
        while True:
            block = response.read(1 << 20)
            if not block:
                break
            out.write(block)
    temporary.replace(path)
    return path


def _peak_mb() -> float:
    """This process's peak resident memory, MiB (Linux VmHWM)."""
    try:
        with open('/proc/self/status', encoding='ascii') as status:
            for line in status:
                if line.startswith('VmHWM:'):
                    return int(line.split()[1]) / 1024.0
    except OSError:
        pass
    return 0.0


def _available_mb() -> int:
    try:
        with open('/proc/meminfo', encoding='ascii') as meminfo:
            for line in meminfo:
                if line.startswith('MemAvailable:'):
                    return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 1 << 20


def _room(step: str, minimum_mb: int = 4096) -> None:
    """Wait for the machine to have room before a heavy step."""
    while _available_mb() < minimum_mb:
        print(f'waiting for room before {step}: {_available_mb()} MB available',
              flush=True)
        time.sleep(30)
    print(f'{step}: {_available_mb()} MB available; peak so far {_peak_mb():.0f} MB',
          flush=True)


def _step(name: str) -> None:
    print(f'{name}: peak {_peak_mb():.0f} MB', flush=True)


def _load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


# ---------------------------------------------------------------------------
# Reading the raw sources one window at a time
# ---------------------------------------------------------------------------

def _natural_earth(raw: Path, layer_id: int, name: str) -> dict:
    path = raw / f'{name}.geojson'
    _download(NATURAL_EARTH % layer_id, path, label=name)
    return _load_json(path)


def annual_samples(raw: Path, variable: str, year: int) -> np.ndarray:
    """One packed DAP2 array, without its redundant latitude and longitude maps."""
    url = TERRACLIMATE_ANNUAL.format(variable=variable, year=year)
    path = raw / 'annual' / f'{variable}-{year}.dods.gz'
    if not path.exists():
        if OFFLINE:
            raise FileNotFoundError(path)
        path.parent.mkdir(exist_ok=True)
        import shutil
        from tempfile import NamedTemporaryFile
        request = urllib.request.Request(url, headers={'Accept-Encoding': 'gzip'})
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            partial = Path(tmp.name)
            try:
                with urllib.request.urlopen(request, timeout=180) as response:
                    if response.headers.get('Content-Encoding') == 'gzip':
                        shutil.copyfileobj(response, tmp)
                    else:
                        with gzip.GzipFile(fileobj=tmp, mode='wb', mtime=0) as packed:
                            shutil.copyfileobj(response, packed)
                tmp.close()
                values = _read_annual(partial)
                partial.replace(path)
                return values
            finally:
                partial.unlink(missing_ok=True)
    return _read_annual(path)


def _read_annual(path: Path) -> np.ndarray:
    shape = (12, TERRACLIMATE_ROWS, TERRACLIMATE_COLS)
    size = int(np.prod(shape))
    with gzip.open(path, 'rb') as response:
        header = response.readline()
        while header and header != b'Data:\n':
            header = response.readline()
        if not header or response.read(8) != struct.pack('>II', size, size):
            raise ValueError(f'Missing or incomplete TerraClimate array in {path.name}')
        body = response.read()
    if len(body) != size * 4:
        raise ValueError(f'Truncated TerraClimate array in {path.name}')
    return np.frombuffer(body, dtype='>i4').reshape(shape)


def fetch_terraclimate(raw: Path, variable: str) -> np.ndarray:
    """Average each calendar month across the thirty annual v1.1 files.

    The upstream precomputed 1991–2020 file contains fill values in eleven of
    its twelve time slices. Annual files carry those months and use different
    temperature packing. A partial record is left for the NOAA fallback.
    """
    shape = (12, TERRACLIMATE_ROWS, TERRACLIMATE_COLS)
    totals = np.zeros(shape, dtype=np.int32)
    counts = np.zeros(shape, dtype=np.uint8)
    temperature = variable != 'ppt'
    missing = -32768 if temperature else -2147483648
    for year in range(1991, 2021):
        packed = annual_samples(raw, variable, year)
        valid = packed != missing
        if not valid.any(axis=(1, 2)).all():
            raise ValueError(f'Empty TerraClimate {variable} month in {year}')
        np.add(totals, packed, out=totals, where=valid)
        counts += valid
    means = totals.astype(np.float32) / 30
    means *= .01 if temperature else .1
    if temperature:
        means -= 99.
    means[counts != 30] = np.nan
    return means


def noaa_months(raw, variable):
    """Decode monthly Gaussian-grid climatology. h5py is a cutter-only dependency."""
    import h5py
    name = NOAA_VARIABLES[variable]
    filename = name + '.mon.ltm.1991-2020.nc'
    path = _download(NOAA_NORMALS + filename, raw / filename)
    with h5py.File(path) as dataset:
        field = dataset[name.split('.')[0]]
        precip = variable == 'ppt'
        if (field.attrs['units'] != (b'Kg/m^2/s' if precip else b'degK')
                or dataset['time'].attrs['climo_period'] != b'1991/01/01 - 2020/12/31'):
            raise ValueError(f'Unexpected NOAA units or period in {filename}')
        values = field[:]
        if np.any(values == field.attrs['missing_value']) or not np.isfinite(values).all():
            raise ValueError(f'Incomplete NOAA normals in {filename}')
        values = values * field.attrs.get('scale_factor', 1.) + field.attrs.get('add_offset', 0.)
        if precip:
            days = np.array([31, 28 + 8/30, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
            values = values * (86400 * days[:, None, None])
        else:
            values = values - 273.15
        return dataset['lat'][:], dataset['lon'][:], values


def noaa_grid(source, latitudes, longitudes, shape):
    """Interpolate the nonuniform latitude axis and wrap the 0–360 longitude seam."""
    h, w = shape
    y = np.interp(90 - (np.arange(h) + .5)*180/h, latitudes[::-1], np.arange(len(latitudes))[::-1])
    lon = ((np.arange(w) + .5)*360/w - 180) % 360
    x = np.interp(lon, np.r_[longitudes, longitudes[0] + 360], np.arange(len(longitudes) + 1))
    iy, ix = y.astype(int), x.astype(int)
    south = np.minimum(iy + 1, len(latitudes)-1)
    west, east = ix % len(longitudes), (ix + 1) % len(longitudes)
    dx, dy = x - ix, (y - iy)[:, None]
    north_row = source[np.ix_(iy, west)]*(1-dx) + source[np.ix_(iy, east)]*dx
    south_row = source[np.ix_(south, west)]*(1-dx) + source[np.ix_(south, east)]*dx
    return (1-dy)*north_row + dy*south_row


def fetch_koppen(raw: Path) -> Path:
    folder = raw / '1991_2020'
    path = folder / 'koppen_geiger_0p1.tif'
    if not path.exists():
        archive = raw / 'koppen_geiger_tif.zip'
        _download(KOPPEN_URL, archive, label='Koppen-Geiger maps')
        with zipfile.ZipFile(archive) as zipped:
            zipped.extract('1991_2020/koppen_geiger_0p1.tif', raw)
    return path


def _resample_continuous(values: np.ndarray, shape=(HEIGHT, WIDTH)) -> np.ndarray:
    """Area-weighted resize of one continuous field with NaN over no data."""
    values = np.asarray(values, dtype=np.float32)
    valid = np.isfinite(values)
    filled = np.where(valid, values, 0.0)
    weight = np.asarray(Image.fromarray(valid.astype(np.float32)).resize(
        (shape[1], shape[0]), Image.Resampling.BILINEAR), dtype=np.float64)
    total = np.asarray(Image.fromarray(filled).resize(
        (shape[1], shape[0]), Image.Resampling.BILINEAR), dtype=np.float64)
    out = np.divide(total, weight, out=np.full(shape, np.nan, dtype=np.float64),
                    where=weight > 0.2)
    return out


def _resample_categorical(values: np.ndarray, classes: int,
                          shape=(HEIGHT, WIDTH)) -> np.ndarray:
    """Majority class in each target cell (source is a regular lat/lon grid)."""
    values = np.asarray(values)
    best = np.zeros(shape, dtype=np.float32)
    out = np.full(shape, 255, dtype=np.uint8)
    for index in range(classes):
        vote = Image.fromarray((values == index).astype(np.float32))
        share = np.asarray(vote.resize((shape[1], shape[0]), Image.Resampling.BOX))
        wins = share > best
        out[wins] = index
        np.maximum(best, share, out=best)
    return out


def _terraclimate_grid(source):
    """Sample the THREDDS coordinate axes (stride six) at ETOPO cell centres."""
    import cv2
    # First sample coordinates in the OPeNDAP response, at 0.2-degree spacing.
    lon = -180 + (np.arange(WIDTH) + .5) * CELL_DEG
    lat = 90 - (np.arange(HEIGHT) + .5) * CELL_DEG
    x, y = np.meshgrid((lon + 179.9834722222) / .2, (81.5165277777 - lat) / .2)
    valid = np.isfinite(source)
    # Longitude wraps at the antimeridian. The latitude endpoints border
    # missing polar data, not each other.
    xmap = x.astype(np.float32)
    ymap = np.clip(y, 0, source.shape[0] - 1).astype(np.float32)
    def sample(plane):
        return cv2.remap(plane.astype(np.float32), xmap, ymap,
                         cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
    weights = sample(valid)
    covers = (y >= -.5) & (y <= source.shape[0] - .5) & (weights > .2)
    return np.divide(sample(np.where(valid, source, 0)), weights,
                     out=np.full(x.shape, np.nan, dtype=np.float32), where=covers)


def cut_climate(raw: Path) -> dict:
    """Monthly tmin, tmax and precipitation, packed, one month at a time."""
    with np.load(ROOT / 'web/assets/reference/earth-etopo2022-025deg.npz') as heights:
        land = heights['elevation'] >= 0
    packed = {}
    for variable in ('tmin', 'tmax', 'ppt'):
        _room(f'climate {variable}')
        source = fetch_terraclimate(raw, variable)
        lat, lon, normals = noaa_months(raw, variable)
        dtype = np.int16 if variable != 'ppt' else np.uint16
        out = np.empty((12, HEIGHT, WIDTH), dtype=dtype)
        for month in range(12):
            terra = _terraclimate_grid(source[month])
            missing_land = land & ~np.isfinite(terra)
            fallback = noaa_grid(normals[month], lat, lon, land.shape)
            terra[missing_land] = fallback[missing_land]
            if variable == 'ppt':
                raw_values = np.rint(np.maximum(terra, 0.0) / 0.1)
                out[month] = np.where(np.isfinite(terra),
                                      np.clip(raw_values, 0, 65534), 65535)
            else:
                raw_values = np.rint((terra + 73.0) / 0.1)
                out[month] = np.where(np.isfinite(terra),
                                      np.clip(raw_values, -32767, 32767), -32768)
            del terra, fallback
        del source
        packed[variable] = out
        _step(f'climate {variable} packed')
    return {
        'temp_min_monthly': packed['tmin'],
        'temp_max_monthly': packed['tmax'],
        'precip_monthly': packed['ppt'],
    }


def modis_codes(colours):
    """GIBS gives unclassified pixels (grey) and water no terrestrial cover."""
    lookup = {colour: code for code, colour in MODIS_COLOURS if code != 17}
    return np.array([lookup.get(tuple(rgb), 0) for rgb in colours], dtype=np.uint8)


def cut_modis(raw: Path) -> np.ndarray:
    """IGBP majority per quarter-degree cell, tile by tile (no global raster)."""
    _room('MODIS land cover')
    folder = raw / 'modis3'
    folder.mkdir(exist_ok=True)
    counts = np.zeros((18, HEIGHT, WIDTH), dtype=np.int32)
    source_rows = MODIS_ROWS * 512
    source_cols = MODIS_COLS * 512
    for row in range(MODIS_ROWS):
        for col in range(MODIS_COLS):
            tile = folder / f'{row}_{col}.png'
            if not tile.exists():
                _download(MODIS_TILE.format(row=row, col=col), tile,
                          label=f'MODIS tile {row},{col}')
            image = np.asarray(Image.open(tile).convert('RGBA'))
            rgb = image[:, :, :3].astype(np.int32)
            # Tile-specific palette indices carry the published RGB codes.
            flat = rgb.reshape(-1, 3)
            colours, inverse = np.unique(flat, axis=0, return_inverse=True)
            lookup = modis_codes(colours)
            classes = lookup[inverse].reshape(image.shape[:2])
            # Transparent pixels are water; class 0 is ordinary water too and
            # is dropped from the biome override later.
            classes[image[:, :, 3] == 0] = 0
            rows = row * 512 + np.arange(512, dtype=np.int64)
            cols = col * 512 + np.arange(512, dtype=np.int64)
            target_rows = (rows * HEIGHT) // source_rows
            target_cols = (cols * WIDTH) // source_cols
            np.add.at(counts, (classes.astype(np.int16),
                               target_rows[:, None], target_cols[None, :]), 1)
            del image, rgb, flat, colours, inverse, lookup, classes
        _step(f'MODIS tile row {row + 1}/{MODIS_ROWS}')
    totals = counts.sum(axis=0)
    cover = np.argmax(counts, axis=0).astype(np.uint8)
    cover[totals == 0] = 255
    del counts, totals
    cover[np.isin(cover, (0, 17))] = 255
    return cover


def cut_koppen(raw: Path) -> np.ndarray:
    _room('Koppen zones')
    path = fetch_koppen(raw)
    koppen = np.asarray(Image.open(path), dtype=np.uint8)
    small = _resample_categorical(koppen, 31)
    del koppen
    small[small == 255] = 0
    _step('Koppen packed')
    return small


# ---------------------------------------------------------------------------
# Names, rivers and lakes
# ---------------------------------------------------------------------------

def directed_lines(features, names):
    """Keep the order of the 1:10m vector vertices, lost in a labelled raster."""
    by_name = {name: i for i, name in enumerate(names)}
    size = {}
    lines = []
    for feature in features:
        props = {k.lower(): v for k, v in feature['properties'].items()}
        name = (props.get('name_en') or props.get('name') or '').strip()
        if not name:
            continue
        number = props['rivernum']
        parts = feature['geometry']['coordinates']
        if feature['geometry']['type'] == 'LineString':
            parts = [parts]
        for part in parts:
            coords = np.asarray(part)[:, :2]
            length = np.linalg.norm(np.diff(coords, axis=0), axis=1).sum()
            size[number] = size.get(number, 0.) + length
            lines.append((number, by_name[name], np.rint(coords * 1000).astype(np.int32)))
    # Where two rivers share a cell at Quick scale the longer trunk keeps
    # its downstream direction. Later lines have priority in the reader.
    lines.sort(key=lambda line: size[line[0]])
    return {'river_vertices_millideg': np.concatenate([line[2] for line in lines]),
            'river_offsets': np.cumsum([0] + [len(line[2]) for line in lines], dtype=np.int32),
            'river_line_ids': np.array([line[1] for line in lines], dtype=np.uint16)}


def _raster_lines(features, width=WIDTH, height=HEIGHT, cell=CELL_DEG):
    """Rasterise NE lines as one-cell centerlines; return ids and names."""
    mask = Image.new('I', (width, height), 0)
    draw = ImageDraw.Draw(mask)
    names = ['']
    for feature in features:
        properties = {key.lower(): value for key, value in feature['properties'].items()}
        name = (properties.get('name_en') or properties.get('name') or '').strip()
        if not name:
            continue
        if name not in names:
            names.append(name)
        index = names.index(name)
        geometry = feature['geometry']
        parts = geometry['coordinates'] if geometry['type'].startswith('Multi') else [geometry['coordinates']]
        for part in parts:
            points = [((lon + 180.0) / cell, (90.0 - lat) / cell) for lon, lat, *_ in part]
            if len(points) > 1:
                draw.line(points, fill=index, width=1)
    return np.asarray(mask, dtype=np.uint16), names


def _raster_polygons(features, width=WIDTH, height=HEIGHT, cell=CELL_DEG):
    mask = Image.new('I', (width, height), 0)
    draw = ImageDraw.Draw(mask)
    names = ['']
    for feature in features:
        properties = {key.lower(): value for key, value in feature['properties'].items()}
        name = (properties.get('name_en') or properties.get('name') or '').strip()
        if not name:
            continue
        if name not in names:
            names.append(name)
        index = names.index(name)
        geometry = feature['geometry']
        parts = geometry['coordinates'] if geometry['type'].startswith('Multi') else [geometry['coordinates']]
        for part in parts:
            if not part:
                continue
            ring = [((lon + 180.0) / cell, (90.0 - lat) / cell) for lon, lat, *_ in part[0]]
            if len(ring) > 2:
                draw.polygon(ring, fill=index)
            for hole in part[1:]:
                ring = [((lon + 180.0) / cell, (90.0 - lat) / cell) for lon, lat, *_ in hole]
                if len(ring) > 2:
                    draw.polygon(ring, fill=0)
    return np.asarray(mask, dtype=np.uint16), names


def _polygon_features(features, kinds):
    chosen = []
    for feature in features:
        properties = {key.lower(): value for key, value in feature['properties'].items()}
        if (properties.get('featurecla') or '').lower() in kinds:
            chosen.append(feature)
    return chosen


def cut_names(rivers: dict, lakes: dict, regions: dict, marine: dict) -> dict:
    river_mask, river_names = _raster_lines(rivers['features'])
    lake_mask, lake_names = _raster_polygons(lakes['features'])
    ocean_features = _polygon_features(marine['features'], {'ocean'})
    water_features = _polygon_features(
        marine['features'],
        {'sea', 'gulf', 'bay', 'strait', 'sound', 'channel', 'lagoon', 'fjord', 'inlet'})
    ocean_mask, ocean_names = _raster_polygons(ocean_features)
    water_mask, water_names = _raster_polygons(water_features)
    range_mask, range_names = _raster_polygons(
        _polygon_features(regions['features'], {'range/mtn'}))
    desert_mask, desert_names = _raster_polygons(
        _polygon_features(regions['features'], {'desert'}))
    continent_mask, continent_names = _raster_polygons(
        _polygon_features(regions['features'], {'continent'}))
    masks = {
        'rivers': river_mask, 'lakes': lake_mask, 'oceans': ocean_mask,
        'waters': water_mask, 'ranges': range_mask, 'deserts': desert_mask,
        'continents': continent_mask,
    }
    labels = {
        'rivers': river_names, 'lakes': lake_names, 'oceans': ocean_names,
        'waters': water_names, 'ranges': range_names, 'deserts': desert_names,
        'continents': continent_names,
    }
    return {'masks': masks, 'names': labels}


def lake_footprint(fraction, row_weights):
    """Whole cells best representing a lake, with subcell water retained separately.

    Adding cells in descending covered fraction finds the maximum area-weighted
    intersection/union. A small lake filling less than a quarter of any cell is
    represented only by its measured shoreline fraction.
    """
    eligible = np.flatnonzero(fraction >= .25)
    if not eligible.size:
        return np.zeros_like(fraction, bool)
    ranked = eligible[np.argsort(-fraction.ravel()[eligible],kind='stable')]
    area = np.broadcast_to(row_weights,fraction.shape)
    wetted = fraction*area
    common = np.cumsum(wetted.ravel()[ranked],dtype=float)
    union = wetted.sum() + np.cumsum(area.ravel()[ranked],dtype=float) - common
    best = np.argmax(common/union)
    return fraction >= fraction.flat[ranked[best]]


def observed_lakes(raw, names):
    """Rasterise surveyed shorelines and sample water levels supplied with those polygons."""
    import cv2
    from tools.hydrolakes_shapes import lake_shapes, FILENAME, URL
    source = _download(URL, raw / FILENAME)
    masks = {h: np.zeros((h, 2*h), np.uint16) for h in (HEIGHT, HEIGHT//2)}
    shares = {h: np.zeros_like(mask, dtype=np.float32) for h, mask in masks.items()}
    shore_ids = {h: mask.copy() for h, mask in masks.items()}
    subcells = {h:np.zeros((4,*mask.shape),dtype='<u8') for h,mask in masks.items()}
    navigation_share = {h:np.zeros_like(mask,dtype=np.float32) for h,mask in masks.items()}
    ne_names = names['names']['lakes']
    ne_mask = names['masks']['lakes']
    labels, levels = [''], {}
    for _, _, name, level, rings in lake_shapes(source):
        if level == -9999:
            continue
        index = len(labels)
        placed = False
        for h, mask in masks.items():
            scale=32
            xy = [np.column_stack(((r[:, 0] + 180)*h/180, (90 - r[:, 1])*h/180)) for r in rings]
            points = np.concatenate(xy)
            x, y = np.maximum(0, np.floor(points.min(axis=0)).astype(int))
            xmax, ymax = np.minimum((2*h, h), np.ceil(points.max(axis=0)).astype(int))
            if x >= xmax or y >= ymax:
                continue
            patch = np.zeros(((ymax-y)*scale, (xmax-x)*scale), np.uint8)
            paths = [np.rint(((r - [x, y])*scale - .5)*256).astype(np.int32) for r in xy]
            cv2.fillPoly(patch, paths, 1, shift=8)
            fraction = patch.reshape(ymax-y, scale, xmax-x, scale).mean(axis=(1, 3))
            # The routing grid includes shoreline channels a boat can pass.
            # Its conservative four-fold raster and the precise shoreline drawing
            # are separate so a thin passage can carry water across a coarse cell.
            navigation = np.zeros(((ymax-y)*4,(xmax-x)*4),np.uint8)
            cv2.fillPoly(navigation,[np.rint(((r-[x,y])*4-.5)*256).astype(np.int32) for r in xy],1,shift=8)
            samples=navigation.reshape(ymax-y,4,xmax-x,4).mean(axis=(1,3))
            nav=navigation_share[h][y:ymax,x:xmax]
            rows=np.cos(np.deg2rad(90-(np.arange(y,ymax)+.5)*180/h))[:,None]
            keep_routing=lake_footprint(samples,rows)&(samples>nav)
            mask[y:ymax,x:xmax][keep_routing]=index
            nav[keep_routing]=samples[keep_routing]
            previous = shares[h][y:ymax, x:xmax]
            keep = (fraction > 0) & (fraction > previous)
            if not keep.any():
                placed |= bool(keep_routing.any())
                continue
            if not name and h == HEIGHT:
                overlaps = np.bincount(ne_mask[y:ymax, x:xmax][keep], weights=fraction[keep])
                if overlaps.size > 1 and overlaps[1:].max() > .5 * overlaps.sum():
                    name = ne_names[1 + overlaps[1:].argmax()]
            previous[keep] = fraction[keep]
            shore_ids[h][y:ymax, x:xmax][keep] = index
            # Four little-endian words store a north-to-south 16 × 16
            # water mask for the lake occupying the largest share of this cell.
            pixels=patch.reshape(ymax-y,16,2,xmax-x,16,2).sum(axis=(2,5))>=2
            packed=np.packbits(pixels.transpose(0,2,1,3).reshape(ymax-y,xmax-x,256),
                               axis=-1,bitorder='little').view('<u8')
            for k in range(4):
                subcells[h][k,y:ymax,x:xmax][keep]=packed[:,:,k][keep]
            placed = True
        if placed:
            labels.append(name)
            levels[index] = float(level)
    for h, prefix in ((HEIGHT, ''), (HEIGHT//2, 'quick_')):
        names['masks'][prefix+'lake_subcells'] = subcells[h]
        names['masks'][prefix+'lake_shore_id'] = shore_ids[h]
        names['masks'][prefix+'lake_sixteenths'] = np.rint(shares[h]*16).astype(np.uint8)
    names['masks']['lakes'] = masks[HEIGHT]
    names['names']['lakes'] = labels
    return levels, masks[HEIGHT//2]


# ---------------------------------------------------------------------------
# The bundle and its manifest
# ---------------------------------------------------------------------------

def _source_records(raw: Path) -> list:
    raw_files = {
        'terraclimate': sorted((raw / 'annual').glob('*.dods.gz')),
        'hydrolakes': [raw / 'HydroLAKES_polys_v10_shp.zip'],
        'noaa_normals': [raw / (name + '.mon.ltm.1991-2020.nc') for name in NOAA_VARIABLES.values()],
        'koppen': [raw / 'koppen_geiger_tif.zip'],
        'modis': sorted((raw / 'modis3').glob('*.png')),
        'swbd': sorted((raw/'swbd').glob('*.zip')),
        'sword': [raw / 'SWORD_v17b_gpkg.zip'],
        'natural_earth': [raw / (name + '.geojson') for name in (*NE_LAYERS.values(), ELEVATION_POINTS, "ne_10m_land")],
    }
    records = []
    for key, record in SOURCES.items():
        files = [item for item in raw_files.get(key, []) if item.exists()]
        record = dict(record)
        record['sha256'] = {item.name: _sha256(item) for item in files}
        record['size_bytes'] = {item.name: item.stat().st_size for item in files}
        records.append({'id': key, **record})
    return records


def _asset_sizes(arrays: dict) -> dict:
    """The compressed bytes each array adds when written on its own."""
    sizes = {}
    for name, value in arrays.items():
        buffer = io.BytesIO()
        np.savez_compressed(buffer, **{name: value})
        sizes[name] = len(buffer.getvalue())
    return sizes


def write_bundle(out: Path, assets: dict, sources: list) -> dict:
    """Write the bundle and its manifest; return the manifest.

    Kept separate from :func:`build` so a tiny synthetic set can prove the
    formats, sizes and SHA-256 in the unit tests without the network.
    """
    arrays = {
        'temp_scale': np.array([0.1], dtype=np.float32),
        'temp_offset': np.array([-73.0], dtype=np.float32),
        'precip_scale': np.array([0.1], dtype=np.float32),
        'nodata_temperature': np.array([-32768], dtype=np.int16),
        'nodata_precipitation': np.array([65535], dtype=np.uint16),
        'width': np.array([WIDTH], dtype=np.int16),
        'height': np.array([HEIGHT], dtype=np.int16),
        'schema_version': np.array([1], dtype=np.int16),
        **assets,
    }
    out.mkdir(parents=True, exist_ok=True)
    path = out / BUNDLE
    np.savez_compressed(path, **dict(sorted(arrays.items())))
    bundle_sha = _sha256(path)
    bundle_bytes = path.stat().st_size
    sizes = _asset_sizes(assets)
    manifest = {
        'schema_version': 1,
        'built_utc': _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'bundle': {'name': BUNDLE, 'bytes': bundle_bytes, 'sha256': bundle_sha},
        'grid': {'width': WIDTH, 'height': HEIGHT, 'projection': 'equirectangular',
                 'cell_degrees': CELL_DEG, 'row_order': 'north to south',
                 'column_order': 'west to east'},
        'assets': {
            'temp_min_monthly': {'dtype': 'int16', 'scale': 0.1, 'offset': -73.0,
                                 'units': 'degC', 'months': 12, 'nodata': -32768,
                                 'compressed_bytes': sizes['temp_min_monthly']},
            'temp_max_monthly': {'dtype': 'int16', 'scale': 0.1, 'offset': -73.0,
                                 'units': 'degC', 'months': 12, 'nodata': -32768,
                                 'compressed_bytes': sizes['temp_max_monthly']},
            'precip_monthly': {'dtype': 'uint16', 'scale': 0.1, 'units': 'mm/month',
                               'months': 12, 'nodata': 65535,
                               'compressed_bytes': sizes['precip_monthly']},
            'koppen': {'dtype': 'uint8', 'classes': 30, 'shape': list(assets['koppen'].shape),
                       'meaning': 'Beck et al. 2023 codes 1..30 (Af, Am, Aw, BWh through EF); 0 is sea or no data',
                       'compressed_bytes': sizes['koppen']},
            'land_cover': {'dtype': 'uint8', 'shape': list(assets['land_cover'].shape),
                           'meaning': 'MODIS IGBP source value; 255 is water or no data',
                           'compressed_bytes': sizes['land_cover']},
            'river_rank': {'dtype': 'uint8', 'shape': list(assets['river_rank'].shape),
                           'meaning': 'Natural Earth scalerank of the finest river in the cell; 0 none',
                           'compressed_bytes': sizes['river_rank']},
        },
        'sources': sources,
        'credit': ' '.join(record['credit'] for record in sources),
    }
    for name, value in assets.items():
        if name in manifest['assets']:
            continue
        manifest['assets'][name] = (
            {'dtype': str(value.dtype), 'shape': list(value.shape),
             'compressed_bytes': sizes[name]}
            if hasattr(value, 'dtype') else
            {'kind': 'json string', 'compressed_bytes': sizes[name]})
    (out / 'observed-earth-025deg.json').write_text(
        json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(f'{path}: {bundle_bytes / 1e6:.2f} MB; sha256 {bundle_sha}', flush=True)
    return manifest


def _check(manifest_path: Path) -> int:
    manifest = _load_json(manifest_path)
    bundle = manifest_path.with_name(manifest['bundle']['name'])
    if not bundle.exists():
        print(f'missing {bundle}')
        return 1
    size = bundle.stat().st_size
    digest = _sha256(bundle)
    if size != manifest['bundle']['bytes'] or digest != manifest['bundle']['sha256']:
        print(f'{bundle.name}: size {size} sha {digest}; expected '
              f"{manifest['bundle']['bytes']} sha {manifest['bundle']['sha256']}")
        return 1
    print(f'{bundle.name}: {size} bytes, sha256 {digest}')
    return 0


def build(raw: Path, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    climate = cut_climate(raw)
    _wait_for_bundle('land cover')
    land_cover = cut_modis(raw)
    koppen = cut_koppen(raw)
    _wait_for_bundle('rivers, lakes and names')
    rivers = _natural_earth(raw, 11, 'ne_10m_rivers_lake_centerlines')
    lakes = _natural_earth(raw, 85, 'ne_10m_lakes')
    regions = _natural_earth(raw, 73, 'ne_10m_geography_regions_polys')
    marine = _natural_earth(raw, 75, 'ne_10m_geography_marine_polys')
    names = cut_names(rivers, lakes, regions, marine)
    points = _load_json(_download('https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/'
                                 + ELEVATION_POINTS + '.geojson', raw / (ELEVATION_POINTS + '.geojson')))
    peaks = []
    for feature in points['features']:
        props = feature['properties']
        if props['featurecla'] == 'mountain' and props.get('name'):
            peaks.append([*feature['geometry']['coordinates'][:2], props.get('name_en') or props['name'],
                          props.get('elevation'),props.get('scalerank')])
    island_mask, islands = _raster_polygons(_polygon_features(regions['features'], {'island'}))
    names['names']['islands'], names['masks']['islands'] = islands, island_mask
    regions_mask,regions_names = _raster_polygons(_polygon_features(regions['features'],
        {'range/mtn','plateau','plain','valley','wetlands','delta','basin','lowland','gorge','tundra',
         'foothills','depression','desert','peninsula','pen/cape','coast','isthmus','geoarea'}))
    names['names']['geography'],names['masks']['geography'] = regions_names,regions_mask
    levels, quick_lakes = observed_lakes(raw, names)
    from tools.sword_channels import cut, URL, ARCHIVE
    from tools.earth_estuaries import Coast
    sword = cut(_download(URL, raw / ARCHIVE), HEIGHT, Coast(raw, _download, HEIGHT))

    river_rank = np.full((HEIGHT, WIDTH), 255, dtype=np.uint8)
    for feature in rivers['features']:
        properties = {key.lower(): value for key, value in feature['properties'].items()}
        rank = properties.get('scalerank')
        if rank is None or rank > 10:
            continue
        geometry = feature['geometry']
        parts = geometry['coordinates'] if geometry['type'].startswith('Multi') else [geometry['coordinates']]
        image = Image.new('L', (WIDTH, HEIGHT), 0)
        draw = ImageDraw.Draw(image)
        for part in parts:
            points = [((lon + 180.0) / CELL_DEG, (90.0 - lat) / CELL_DEG)
                      for lon, lat, *_ in part]
            if len(points) > 1:
                draw.line(points, fill=1, width=1)
        touched = np.asarray(image, dtype=bool)
        if touched.any():
            river_rank[touched] = np.minimum(river_rank[touched], np.uint8(rank))
    river_rank[river_rank == 255] = 0
    _step('rivers, lakes and names packed')

    assets = {
        **climate, **sword,
        "summits": json.dumps(peaks, ensure_ascii=False),
        'koppen': koppen,
        'land_cover': land_cover,
        'river_rank': river_rank,
        **directed_lines(rivers['features'], names['names']['rivers']),
        'river_names': json.dumps(names['names']['rivers'], ensure_ascii=False),
        'lake_names': json.dumps(names['names']['lakes'], ensure_ascii=False),
        'lake_levels': json.dumps(levels, sort_keys=True),
        'quick_lakes': quick_lakes,
        'feature_names': json.dumps(names['names'], ensure_ascii=False),
        **{key: value for key, value in names['masks'].items()},
    }
    _wait_for_bundle('writing the bundle')
    manifest = write_bundle(out, assets, _source_records(raw))
    _step('bundle written')
    return manifest


def _wait_for_bundle(step: str) -> None:
    _room(step)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, default=RAW_DEFAULT)
    parser.add_argument('--out', type=Path, default=OUT_DEFAULT)
    parser.add_argument('--skip-download', action='store_true',
                        help='use the cached raw files, never the network')
    parser.add_argument('--check', action='store_true',
                        help='verify a built bundle against its manifest')
    parser.add_argument('--manifest', type=Path, default=None)
    arguments = parser.parse_args()
    global OFFLINE
    OFFLINE = bool(arguments.skip_download)
    if arguments.check:
        path = arguments.manifest or arguments.out / 'observed-earth-025deg.json'
        raise SystemExit(_check(path))
    arguments.out.mkdir(parents=True, exist_ok=True)
    build(arguments.raw, arguments.out)


if __name__ == '__main__':
    main()
