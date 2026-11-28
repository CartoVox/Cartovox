"""Map clustering is bounded, wrap-aware and preserves every visible choice."""
import json
from pathlib import Path
import subprocess
import pytest


def bins(entries, view=(-180, -90, 360, 180)):
    script = """
        const map = require('./web/rebuild-map-browser.js');
        const [entries, view] = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
        console.log(JSON.stringify(map.cluster(entries, view)));
    """
    output = subprocess.check_output(['node', '-e', script], input=json.dumps([entries, view]),
                                     text=True, cwd=Path(__file__).resolve().parents[1])
    return json.loads(output)


def test_dense_map_keeps_all_five_thousand_choices_in_bounded_clusters():
    entries=[{'key':str(i),'point':[i%180-90,(i*13)%360-180]} for i in range(5000)]
    result=bins(entries)
    assert len(result)<=72
    assert {entry['key'] for group in result for entry in group['entries']}=={str(i) for i in range(5000)}


def test_coincident_records_are_not_silently_overwritten():
    result=bins([{'key':str(i),'point':[10,20]} for i in range(35)])
    assert len(result)==1 and len(result[0]['entries'])==35


def test_dateline_zoom_keeps_both_sides_and_excludes_distant_records():
    result=bins([{'key':'east','point':[0,179.9]},{'key':'west','point':[0,-179.9]},{'key':'far','point':[0,0]}],(179,-.5,2,1))
    assert {e['key'] for group in result for e in group['entries']}=={'east','west'}


@pytest.mark.parametrize('point',[[90,180],[-90,-180],[0,0]])
def test_world_edges_and_equator_are_pickable(point):
    result=bins([{'key':'edge','point':point}]);assert len(result)==1
    assert 0<=result[0]['x']<=600 and 0<=result[0]['y']<=300
