"""Rebuild the small offline NOAA example; never called by the application."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import ssl
import urllib.request

import numpy as np

BASE = 'https://www.ngdc.noaa.gov/thredds/dodsC/global/ETOPO2022/60s/60s_surface_elev_netcdf/ETOPO_2022_v1_60s_N90W180_surface.nc'
REQUEST = BASE + '.ascii?z[30:60:10770][30:60:21570]'


def parse_response(raw: bytes):
    section = raw.decode().split('z.z[180][360]\n', 1)[1].split('\nz.lat', 1)[0]
    rows = [[float(x.strip()) for x in line.split(',', 1)[1].split(',')]
            for line in section.splitlines() if line.startswith('[')]
    values = np.array(rows, dtype=np.float32)[::-1].copy()
    if (values.shape != (180, 360) or not np.isfinite(values).all()
            or values.min() < -12000 or values.max() > 10000):
        raise ValueError('NOAA response is not the expected global elevation sample')
    return values


def main():
    # Use a trusted CA bundle when the local Python installation has no
    # configured system store. TLS certificate verification remains enabled.
    try:
        import certifi
        context = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        context = ssl.create_default_context()
    with urllib.request.urlopen(REQUEST, context=context, timeout=60) as response:
        raw = response.read(1800000)
    values = parse_response(raw)
    folder = Path(__file__).resolve().parents[1] / 'web' / 'assets' / 'reference'
    metadata_path = folder / 'earth-etopo2022-1deg.json'
    metadata = json.loads(metadata_path.read_text())
    path = folder / 'earth-etopo2022-1deg.npz'
    np.savez_compressed(path, elevation=values)
    metadata.update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    source_response_sha256=hashlib.sha256(raw).hexdigest())
    metadata_path.write_text(json.dumps(metadata, indent=2) + '\n')
    print(f'{path.name}: {path.stat().st_size} bytes; {metadata["sha256"]}')


if __name__ == '__main__':
    main()
