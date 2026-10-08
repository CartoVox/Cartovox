"""Combined filters exclude unknowns and include real zero values and false ports."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required')


def test_combined_filters_unknowns_and_evidence():
    module = Path(__file__).resolve().parents[1] / 'web/place-finder-model.js'
    script = '''
      const assert = require('assert/strict');
      const model = require(MODULE);
      const base={name:'Low Harbour',kind:'cities',search:'low harbour ancient',sources:{population:'Saved summary'},
        facts:{elevation:0,temperature:-2,rainfall:800,population:0,port:false,coast:0,realm:{id:'C1',name:'Home'},biome:'Forest'}};
      const entries=[{...base,id:'yes'}, {...base,id:'unknown',facts:{...base.facts,population:null}},
        {...base,id:'high',facts:{...base.facts,elevation:100}}, {...base,id:'range',kind:'ranges'}];
      const criteria={q:'ancient',kind:'cities',realm:'C1',biome:'Forest',port:'no',elevation_min:0,
        elevation_max:50,temperature_max:0,rainfall_min:800,population_max:0,coast_max:0};
      const result=model.match(entries,criteria);
      assert.deepEqual(result.rows.map(row=>row.id),['yes']); assert.equal(result.unknown,1);
      assert.equal(model.match(entries,{realm:'gone'}).rows.length,0);
      assert.equal(model.match(entries,{port:'yes'}).rows.length,0);
      assert.equal(model.match(entries,{}).rows.length,4);
      assert.ok(model.evidence(entries[0]).some(row=>row[0]==='Saved population' && row[1]==='0 people'));
      assert.ok(!model.evidence(entries[1]).some(row=>row[0]==='Saved population'));
      assert.equal(entries[1].facts.population,null);
    '''.replace('MODULE', json.dumps(str(module)))
    result = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
