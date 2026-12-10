"""New Shift endpoints hold a geographic compass bearing, independent of the lens."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _rhumb(anchor, point):
    """Constant bearing (degrees) and angular length (degrees) between two places."""
    phi1, phi2 = math.radians(anchor['lat']), math.radians(point['lat'])
    d_lambda = math.radians(((point['lon'] - anchor['lon'] + 180) % 360) - 180)
    d_psi = math.log(math.tan(math.pi / 4 + phi2 / 2) / math.tan(math.pi / 4 + phi1 / 2))
    q = (phi2 - phi1) / d_psi if abs(d_psi) > 1e-12 else math.cos(phi1)
    return (math.degrees(math.atan2(d_lambda, d_psi)) % 360,
            math.degrees(math.hypot(phi2 - phi1, q * d_lambda)))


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
          const point=geometry.rhumbDestination(anchor,bearing,distance*Math.PI/180);
          const rect=editor.sheetRect(), seen=geometry.latLonToPoint(rect,anchor.lat,anchor.lon);
          const back=seen && geometry.pointToLatLon(rect,seen.x,seen.y);
          const shown=!!back && geometry.centralAngleRadians(anchor,back)<1e-7;
          rows.push({id, anchor, shown, snapped:editor.snapAngle(anchor,point), input_bearing:bearing, expected:distance});
        }
      }
      // Drags along a parallel and along a meridian, on the flat sheet.
      projection.setActive('equirectangular');
      const level=[[{lat:45,lon:0},{lat:45,lon:30}],[{lat:60,lon:0},{lat:60,lon:20}],
        [{lat:-30,lon:170},{lat:-30.4,lon:-175}],[{lat:10,lon:10},{lat:40,lon:10.6}]]
        .map(([anchor,point])=>({anchor,point,snapped:editor.snapAngle(anchor,point)}));
      projection.setActive('mercator');
      const anchor={lat:75,lon:20};
      const capped=editor.snapAngle(anchor,geometry.rhumbDestination(anchor,22,3*Math.PI/180));
      const unchanged={lat:0,lon:0};
      process.stdout.write(JSON.stringify({rows,capped,level,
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
        if not row['shown']:
            continue  # Nor on a globe's far side (orthographic).
        bearing, distance = _rhumb(row['anchor'], row['snapped'])
        expected = (math.floor(row['input_bearing'] / 15 + .5) * 15) % 360
        assert ((bearing - expected + 180) % 360) - 180 == pytest.approx(0, abs=1e-6), row
        assert distance == pytest.approx(row['expected'], abs=1e-6), row
    # East-west keeps its latitude and ends under the pointer; north-south its meridian.
    for row in out['level'][:3]:
        assert row['snapped']['lat'] == pytest.approx(row['anchor']['lat'], abs=1e-9), row
        assert row['snapped']['lon'] == pytest.approx(row['point']['lon'], abs=.05), row
    meridian = out['level'][3]
    assert meridian['snapped']['lon'] == pytest.approx(10, abs=1e-9)
    assert 39.9 < meridian['snapped']['lat'] < 40.1
    assert 75 < out['capped']['lat'] < 77
    assert _rhumb({'lat': 75, 'lon': 20}, out['capped'])[0] == pytest.approx(15, abs=1e-6)
    assert out['coincident'] == {'lat': 0, 'lon': 0}
    assert out['antipodal'] == {'lat': 0, 'lon': 180}
    assert out['pole'] == {'lat': 80, 'lon': 30}
