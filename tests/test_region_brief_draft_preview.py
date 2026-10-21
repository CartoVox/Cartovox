"""Restored polygon drafts retain their exact terrain in the editor preview."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np
import pytest

from world.override import apply_elevation_nudges
from world.region_briefs import region_mask, terrain_operations
from world.sphere import Grid


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


@pytest.mark.skipif(not NODE, reason='node is required to exercise the editor')
@pytest.mark.parametrize('tuned',[False,True])
def test_restored_concave_polygon_hydrates_the_same_terrain_as_rebuild(tuned):
    draft = {
        'id': 'saved-basin', 'shape': 'polygon', 'lat': 0., 'lon': 180.,
        'text': 'a deep lake',
        'points': [{'lat': 8., 'lon': 170.}, {'lat': 8., 'lon': -170.},
                   {'lat': 0., 'lon': -170.}, {'lat': 0., 'lon': 180.},
                   {'lat': -8., 'lon': 180.}, {'lat': -8., 'lon': 170.}],
    }
    if tuned:
        draft.update(terrain_strength=.45,terrain_amount_m=600,terrain_hardness=.2,
                     terrain_bearing_deg=90,protection_blend_km=70,
                     effects={'climate':'wet','surface':'quartz'})
    # Run the real editor methods; only the browser request transport is
    # bridged to the actual Python reading endpoint instead of a web server.
    endpoint = (
        'import json,sys; '
        'from studio_routes.create import post_described_region_reading; '
        'response=post_described_region_reading(json.load(sys.stdin)); '
        'print(json.dumps({"status":response.status,"body":response.body}))'
    )
    source = f'''
      const fs = require('fs'), vm = require('vm');
      const {{spawnSync}} = require('child_process');
      global.window = {{}};
      vm.runInThisContext(fs.readFileSync({json.dumps(str(ROOT / 'web/editor.js'))}, 'utf8')
        + '\\nglobalThis.TestMapEditor = MapEditor;');
      const editor = Object.create(TestMapEditor.prototype);
      editor._lifecycleEpoch = 1;
      editor._disposed = false;
      editor.pendingEdits = {{region_briefs: [{json.dumps(draft)}]}};
      editor.regionTerrain = new Map();
      const requests = [];
      let previews = 0, summaries = 0;
      editor.syncLive = () => previews++;
      editor.renderPreviewSummary = () => summaries++;
      editor.flashProblem = message => {{throw new Error(message);}};
      editor.request = async (url, options) => {{
        requests.push({{url, body: JSON.parse(options.body)}});
        const result = spawnSync({json.dumps(sys.executable)},
          ['-c', {json.dumps(endpoint)}],
          {{cwd: {json.dumps(str(ROOT))}, input: options.body, encoding: 'utf8'}});
        if (result.status !== 0) throw new Error(result.stderr);
        const response = JSON.parse(result.stdout);
        return {{ok: response.status === 200, json: async () => response.body}};
      }};
      (async () => {{
        await editor.hydrateRegionTerrain();
        await editor.hydrateRegionTerrain();
        process.stdout.write(JSON.stringify({{requests, previews, summaries,
          operations: editor.regionTerrain.get('saved-basin')}}));
      }})().catch(error => {{console.error(error); process.exitCode = 1;}});
    '''
    result = subprocess.run([NODE, '-e', source], cwd=ROOT, capture_output=True,
                            text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    hydrated = json.loads(result.stdout)
    assert len(hydrated['requests']) == 1
    assert hydrated['requests'][0]['url'] == '/api/region-brief/reading'
    requested = hydrated['requests'][0]['body']['region']
    assert requested['id'] == draft['id'] and requested['points'] == draft['points']
    for key in draft:
        assert requested[key]==draft[key]
    assert hydrated['operations'] == terrain_operations([draft])
    assert hydrated['previews'] == hydrated['summaries'] == 1
    grid = Grid(360, 180, 6371.)
    before = np.full((grid.h, grid.w), 2000.)
    after = apply_elevation_nudges(grid, before, hydrated['operations'])
    inside = region_mask(grid, draft)
    assert (after[inside] < before[inside]).all()
    np.testing.assert_array_equal(after[~inside], before[~inside])
