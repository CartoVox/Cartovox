"""Rebuild the small offline NOAA example; never called by the application."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import ssl
import urllib.request

import numpy as np

BASE = 'https://www.ngdc.noaa.gov/thredds/dodsC/global/ETOPO2022/60s/60s_surface_elev_netcdf/ETOPO_2022_v1_60s_N90W180_surface.nc'
ROWS = 10800
COLS = 21600


def parse_response(raw: bytes, height: int, width: int):
    section = raw.decode().split(f'z.z[{height}][{width}]\n', 1)[1].split('\nz.lat', 1)[0]
    rows = [[float(x.strip()) for x in line.split(',', 1)[1].split(',')]
            for line in section.splitlines() if line.startswith('[')]
    values = np.array(rows, dtype=np.float32)[::-1].copy()
    if (values.shape != (height, width) or not np.isfinite(values).all()
            or values.min() < -12000 or values.max() > 10000):
        raise ValueError('NOAA response is not the expected global elevation sample')
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resolution', choices=('1deg', '025deg'), default='1deg')
    resolution = parser.parse_args().resolution
    stride = 15 if resolution == '025deg' else 60
    height, width = ROWS // stride, COLS // stride
    start = stride // 2
    request = (f'{BASE}.ascii?z[{start}:{stride}:{ROWS-stride+start}]'
               f'[{start}:{stride}:{COLS-stride+start}]')
    # Use a trusted CA bundle when the local Python installation has no
    # configured system store. TLS certificate verification remains enabled.
    try:
        import certifi
        context = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        context = ssl.create_default_context()
    # Smaller latitude strips keep the public THREDDS server's response bounded.
    strip = 60 if resolution == '025deg' else height
    digest = hashlib.sha256()
    fields = []
    for row in range(0, height, strip):
        part = (f'{BASE}.ascii?z[{start+row*stride}:{stride}:{start+(row+strip-1)*stride}]'
                f'[{start}:{stride}:{COLS-stride+start}]')
        with urllib.request.urlopen(part, context=context, timeout=180) as response:
            raw = response.read()
        digest.update(raw)
        fields.append(parse_response(raw, strip, width))
    values = np.concatenate(fields[::-1])
    folder = Path(__file__).resolve().parents[1] / 'web' / 'assets' / 'reference'
    metadata_path = folder / 'earth-etopo2022-1deg.json'
    metadata = json.loads(metadata_path.read_text())
    path = folder / f'earth-etopo2022-{resolution}.npz'
    metadata_path = path.with_suffix('.json')
    if resolution == '025deg':
        from datetime import date
        metadata.update(name='Real Earth', width=width, height=height, request=request,
                        accessed=date.today().isoformat(),
                        sampling='At each quarter-degree cell centre, sampled from the '
                                 '60 arc-second ice-surface grid and rounded to the nearest metre.')
        values = np.rint(values).astype('<i2')
        np.savez_compressed(path, elevation=values, source=BASE,
                            dataset=metadata['dataset'], license=metadata['license'])
    else:
        np.savez_compressed(path, elevation=values)
    metadata.update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    source_response_sha256=digest.hexdigest())
    metadata_path.write_text(json.dumps(metadata, indent=2) + '\n')
    print(f'{path.name}: {path.stat().st_size} bytes; {metadata["sha256"]}')


if __name__ == '__main__':
    main()
