"""Large artwork libraries stay portable and stamps reuse their image payload."""
import base64
import io
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image
import pytest

from world import map_art, map_objects, map_documents as docs, scene_projects as scenes
from test_map_objects import item


def art_assets(count=96, side=128):
    rng = np.random.default_rng(117)
    rows = []
    for index in range(count):
        stream = io.BytesIO()
        Image.fromarray(rng.integers(0, 256, (side, side, 4), dtype=np.uint8)).save(stream, format='PNG')
        rows.append({'id': f'art-{index}', 'name': f'Stamp {index}',
                     'pack': 'Forest' if index < count//2 else 'Stone', 'tags': 'sample',
                     'data': map_art.PREFIX + base64.b64encode(stream.getvalue()).decode()})
    return rows


def test_large_art_library_survives_documents_and_scene_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    scene = scenes.create('Large library')
    assets = art_assets()
    assert len(json.dumps(assets)) > 4*1024*1024
    value = docs.read_document(scenes.resolve(scene['id']), 'composition')
    value['settings']['appearance']['assets'] = assets
    value['settings']['appearance']['objects'] = [item(kind='art', asset='art-0')]
    docs.save_document(scenes.resolve(scene['id']), value)
    restored = scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    copied = docs.read_document(scenes.resolve(restored['id']), 'composition')
    assert copied['settings']['appearance']['assets'] == assets
    assert len(list((scenes.resolve(restored['id'])/'map_documents').glob('art-*'))) == 96


def test_total_art_byte_limit_still_rejects_many_valid_individual_images():
    with pytest.raises(ValueError, match='8 MiB'):
        map_art.clean_assets(art_assets(side=192))


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
def test_browser_and_server_limits_and_asset_change_tracking_agree(tmp_path):
    data = tmp_path/'assets.json'; data.write_text(json.dumps(art_assets()))
    module = Path(__file__).resolve().parents[1]/'web/render-art.js'
    result = subprocess.run([shutil.which('node'), '-e', """
      const api=require(process.argv[1]), assets=JSON.parse(require('fs').readFileSync(process.argv[2]));
      const clean=api.validate(assets), first=JSON.stringify(api.fingerprint(clean[0]));
      if(first!==JSON.stringify(api.fingerprint(clean[0])))throw Error('stable image changed');
      clean[0].name='Renamed';
      if(first===JSON.stringify(api.fingerprint(clean[0])))throw Error('rename was missed');
      const renamed=JSON.stringify(api.fingerprint(clean[0]));clean[0].data=clean[1].data;
      if(renamed===JSON.stringify(api.fingerprint(clean[0])))throw Error('image replacement was missed');
      if(api.bytes(assets)>api.LIMITS.totalBytes)throw Error('fixture exceeds budget');
      const used=api.usedIds([{asset:'a',texture:'b',visible:false,locked:true}]);
      if(!used.has('a')||!used.has('b'))throw Error('hidden artwork must be kept');
      process.stdout.write(JSON.stringify(api.LIMITS));
    """, str(module), str(data)], text=True, capture_output=True, check=True)
    limits = json.loads(result.stdout)
    assert limits == dict(assets=map_art.MAX_ASSETS, assetBytes=map_art.MAX_ASSET_BYTES,
                         totalBytes=map_art.MAX_TOTAL_BYTES, side=map_art.MAX_SIDE, fileBytes=16*1024*1024,
                         originalSide=map_art.ORIGINAL_SIDE, originalFileBytes=map_art.ORIGINAL_FILE_BYTES)


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
def test_browser_accepts_the_same_original_references_as_the_server():
    asset = art_assets(1)[0]
    good = {**asset, 'original': {'file': 'original-' + 'a' * 64 + '.png', 'side': 2048}}
    bad = [{**asset, 'original': {'file': 'original-' + 'a' * 64 + '.png', 'side': side}} for side in (512, 4097)]
    bad.append({**asset, 'original': {'file': 'art-' + 'a' * 64 + '.png', 'side': 2048}})
    assert map_art.clean_assets([good])[0]['original'] == good['original']
    for row in bad:
        with pytest.raises(ValueError):
            map_art.clean_assets([row])
    module = Path(__file__).resolve().parents[1]/'web/render-art.js'
    result = subprocess.run([shutil.which('node'), '-e', """
      const api=require(process.argv[1]), rows=JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
      const verdict=rows.map(row=>{try{api.validate([row]);return true;}catch(_){return false;}});
      process.stdout.write(JSON.stringify(verdict));
    """, str(module)], input=json.dumps([good, *bad]), text=True, capture_output=True, check=True)
    assert json.loads(result.stdout) == [True, False, False, False]


def test_two_hundred_stamps_embed_one_png_and_keep_transforms(tmp_path):
    asset = art_assets(1)[0]
    appearance = {'assets': [asset], 'objects': [item(id=f'stamp-{i}', kind='art',
        asset=asset['id'], angle=i, x=i%100, y=i%80, size=3) for i in range(200)]}
    target = tmp_path/'objects.svg'
    target.write_text(map_objects.svg_document(appearance, 1024, 1024))
    root = ET.parse(target); ns={'s': 'http://www.w3.org/2000/svg'}
    assert len(root.findall('.//s:image', ns)) == 1
    uses = root.findall('.//s:use', ns)
    assert len(uses) == 200 and all(use.get('href') == '#asset-art-0' for use in uses)
    assert len({use.get('transform') for use in uses}) == 200
    assert target.stat().st_size < len(asset['data']) * 4
