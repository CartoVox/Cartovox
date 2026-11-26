"""The vendored three.js bundle carries what the 3D views read, and they read current APIs."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NODE = shutil.which('node')
ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'web' / 'vendor' / 'three.min.js'
RECIPE = ROOT / 'tools' / 'three-bundle'
#: Every file that reads the global THREE, and the name it reads it by.
READERS = {'web/globe.js': 'THREE', 'web/voxels.js': 'T', 'web/terrain-materials.js': 'T',
           'web/flythrough.js': 'T'}


def exported_names():
    script = ("const T=require('./web/vendor/three.min.js');"
              "const d=Object.getOwnPropertyDescriptor(T,'WebGLRenderer');"
              "console.log(JSON.stringify({names:Object.keys(T),revision:T.REVISION,"
              "writable:d.writable,global:globalThis.THREE===T}));")
    result = subprocess.run([NODE, '-e', script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason='Node is required to load the bundle')
def test_bundle_exports_every_name_the_3d_views_read():
    loaded = exported_names()
    # A plain object, as r128's global was: browser tests wrap WebGLRenderer.
    assert loaded['writable'] and loaded['global']
    missing = {}
    for path, name in READERS.items():
        used = set(re.findall(rf'\b{name}\.([A-Za-z_][A-Za-z0-9_]*)', (ROOT / path).read_text(encoding='utf-8')))
        absent = sorted(used - set(loaded['names']))
        if absent:
            missing[path] = absent
    assert not missing, f'add these to tools/three-bundle/entry.js and rebuild: {missing}'


@pytest.mark.skipif(not NODE, reason='Node is required to load the bundle')
def test_bundle_is_the_pinned_release_named_in_its_banner_and_notices():
    pinned = json.loads((RECIPE / 'package.json').read_text(encoding='utf-8'))['dependencies']['three']
    lock = json.loads((RECIPE / 'package-lock.json').read_text(encoding='utf-8'))
    assert lock['packages']['node_modules/three']['version'] == pinned
    revision = pinned.split('.')[1]
    assert exported_names()['revision'] == revision
    banner = BUNDLE.read_text(encoding='utf-8').splitlines()[0]
    assert f'three@{pinned}' in banner and 'MIT' in banner
    assert f'| three.js | r{revision} ' in (ROOT / 'THIRD-PARTY-NOTICES.md').read_text(encoding='utf-8')


def test_3d_views_use_no_api_removed_since_r128():
    removed = ('sRGBEncoding', 'LinearEncoding', 'outputEncoding', '.encoding', 'mapTexelToLinear',
               'isWebGL2', 'OES_standard_derivatives', 'OES_element_index_uint', 'shaderTextureLOD',
               'PCFSoftShadowMap', 'texture2DGradEXT')
    for path in READERS:
        text = (ROOT / path).read_text(encoding='utf-8')
        assert not [word for word in removed if word in text], path
