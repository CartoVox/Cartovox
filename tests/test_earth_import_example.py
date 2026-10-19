"""A real, attributed Earth grid enters the ordinary metre import path."""
import hashlib
import json
from pathlib import Path

import numpy as np

from desktop.build.web_pack import packed_names, build_pack
from world.web_assets import WebAssets
from world.import_workshop import read_source

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'web' / 'assets' / 'reference'


def test_earth_sample_orientation_scale_and_provenance():
    raw = (ASSETS / 'earth-etopo2022-1deg.npz').read_bytes()
    metadata = json.loads((ASSETS / 'earth-etopo2022-1deg.json').read_text())
    assert hashlib.sha256(raw).hexdigest() == metadata['sha256']
    assert metadata['license'] == 'CC0-1.0'
    assert metadata['source'].startswith('https://www.ngdc.noaa.gov/')
    assert metadata['sea_level_m'] == 0
    source = read_source(raw, 'Earth-NOAA-ETOPO-2022-1deg.npz')
    assert source['kind'] == 'elevation-metres'
    field = source['field']
    assert field.shape == (180, 360)
    def cell(lat, lon):
        return field[int(90-lat), int(180+lon)]
    assert cell(0, -140) < -1000
    assert cell(28, 86) > 2000
    assert cell(40, -100) > 0
    assert cell(0, 20) > 0
    assert cell(-80, 0) > 0
    weights = np.cos(np.deg2rad(np.arange(89.5, -90, -1)))[:, None] * np.ones((1, 360))
    assert .28 < np.sum((field > 0) * weights) / weights.sum() < .31
    assert field.min() < -8000 and field.max() > 6000


def test_offline_example_survives_the_installed_web_pack(tmp_path):
    # Build only the example files, using the actual installed-asset reader.
    web = tmp_path / 'web'
    destination = web / 'assets' / 'reference'
    destination.mkdir(parents=True)
    for path in ASSETS.iterdir():
        (destination / path.name).write_bytes(path.read_bytes())
    pack = tmp_path / 'web.pack'
    build_pack(web, pack)
    names = packed_names(ROOT / 'web')
    reader = WebAssets(str(tmp_path / 'missing-loose-web'), str(pack))
    for name in ('earth-etopo2022-1deg.npz', 'earth-etopo2022-1deg.json'):
        relative = 'assets/reference/' + name
        assert relative in names
        assert reader.read(relative)[0] == (ASSETS / name).read_bytes()
