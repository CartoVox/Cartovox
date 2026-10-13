"""New Shift endpoints have a geographic bearing, independent of the lens."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_shift_endpoint_bearing_distance_seams_poles_and_caps():
    node = shutil.which('node')
    if not node:
        pytest.skip('node required')
    script = r'''
      const fs=require('fs'), vm=require('vm');
      const projection=require('./web/map-projection.js');
      const geometry=require('./web/map-geometry.js');
      const sandbox={window:{AtlasMapGeometry:geometry}, document:{}, console};
      vm.createContext(sandbox);
      const Editor=vm.runInContext(fs.readFileSync('./web/editor.js','utf8')+';MapEditor',sandbox);
      const editor=Object.create(Editor.prototype);
      editor.sheetRect=()=>({left:0,top:0,width:1000,height:500});
      const rows=[];
      for(const id of projection.ids()) {
        projection.setActive(id);
        for(const [anchor,bearing,distance] of [
          [{lat:52,lon:20},68,8], [{lat:5,lon:179},83,7],
          [{lat:89,lon:-40},118,0.5], [{lat:-72,lon:40},188,2]]) {
          const point=geometry.destinationPoint(anchor,bearing,distance);
          const snapped=editor.snapAngle(anchor,point);
          rows.push({id, anchor, snapped, input_bearing:bearing, bearing:geometry.initialBearingDegrees(anchor,snapped),
            distance:geometry.centralAngleRadians(anchor,snapped)*180/Math.PI, expected:distance});
        }
      }
      projection.setActive('mercator');
      const anchor={lat:75,lon:20};
      const capped=editor.snapAngle(anchor,geometry.destinationPoint(anchor,22,3));
      const unchanged={lat:0,lon:0};
      process.stdout.write(JSON.stringify({rows,capped,
        coincident:editor.snapAngle(unchanged,unchanged),
        antipodal:editor.snapAngle(unchanged,{lat:0,lon:180}),
        pole:editor.snapAngle({lat:90,lon:0},{lat:80,lon:30})}));
    '''
    script = script.replace('projection.ids()', 'Object.keys(projection.PROJECTIONS)')
    result = subprocess.run([node, '-e', script], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert len(out['rows']) >= 20
    for row in out['rows']:
        if row['id'] in ('mercator', 'web-mercator') and abs(row['anchor']['lat']) > 85:
            continue  # Input cannot be authored on the capped sheet.
        phi1 = math.radians(row['anchor']['lat'])
        phi2 = math.radians(row['snapped']['lat'])
        delta = math.radians(row['snapped']['lon'] - row['anchor']['lon'])
        ground = math.degrees(math.atan2(math.sin(delta) * math.cos(phi2),
            math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(delta))) % 360
        expected = (math.floor(row['input_bearing'] / 15 + .5) * 15) % 360
        difference = ((ground - expected + 180) % 360) - 180
        assert difference == pytest.approx(0, abs=1e-6), row
        assert ground == pytest.approx(round(ground / 15) * 15, abs=1e-6), row
        assert row['bearing'] / 15 == pytest.approx(round(row['bearing'] / 15), abs=1e-6), row
        assert row['distance'] == pytest.approx(row['expected'], abs=1e-6), row
    assert 75 < out['capped']['lat'] < 77
    cap_phi = math.radians(out['capped']['lat'])
    cap_delta = math.radians(out['capped']['lon'] - 20)
    phi0 = math.radians(75)
    cap_bearing = math.degrees(math.atan2(math.sin(cap_delta) * math.cos(cap_phi),
        math.cos(phi0) * math.sin(cap_phi) - math.sin(phi0) * math.cos(cap_phi) * math.cos(cap_delta))) % 360
    assert cap_bearing == pytest.approx(15, abs=1e-6)
    assert out['coincident'] == {'lat': 0, 'lon': 0}
    assert out['antipodal'] == {'lat': 0, 'lon': 180}
    assert out['pole'] == {'lat': 80, 'lon': 30}
