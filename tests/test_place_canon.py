"""Writing about a place from the map (F-7 place-to-canon drawer): the same boxes and edits as Describe everything."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "web" / "place-canon.js"


def run(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    source = f"const p=require({json.dumps(str(MODULE))});" + script
    return json.loads(subprocess.run([node, "-e", source], capture_output=True, text=True, check=True).stdout)


def test_a_town_or_a_place_of_power_finds_its_bucket_and_nothing_else_does():
    out = run("""const lore={places_of_power:[{id:'power_1',name:'Salt Door',origin_legend:{value:'Old.'}}]};
process.stdout.write(JSON.stringify([p.target({id:'C1'},lore),p.target({id:'t42'},lore),
  p.target({id:'P1',name:'Salt Door',category:'wonders'},lore)?.key,p.target({id:'road_1',category:'roads'},lore),
  p.current({},lore,p.target({id:'P1',name:'Salt Door',category:'wonders'},lore),'origin_legend')]));""")
    assert out[0] == {"bucket": "settlements", "key": "C1", "kind": "settlements"}
    assert out[1]["key"] == "t42" and out[2] == "power_1" and out[3] is None and out[4] == "Old."


def test_only_what_the_author_changed_is_kept():
    out = run("""const lore={places_of_power:[{id:'power_1',name:'Salt Door',origin_legend:'Old.'}]};
const town=p.target({id:'C1'},lore),door=p.target({id:'P1',name:'Salt Door',category:'wonders'},lore);
const a=p.nextBucket({t9:{summary:'x'}},town,{summary:' A harbour town. ',history:''},lore);
const b=p.nextBucket(a,town,{summary:'',history:''},lore);
const c=p.nextBucket({},door,{origin_legend:'Old.',supernatural_phenomenon:'The door hums.'},lore);
process.stdout.write(JSON.stringify([a,b,c]));""")
    assert out[0] == {"t9": {"summary": "x"}, "C1": {"summary": "A harbour town."}}
    assert out[1] == {"t9": {"summary": "x"}}                      # emptying every box takes it back
    assert out[2] == {"power_1": {"supernatural_phenomenon": "The door hums."}}   # the world's own line is not an edit
