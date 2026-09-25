"""Line of sight in a scene: walls and closed doors block it, as a tabletop reads them."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.map_objects import DEFAULT

SIGHT = Path(__file__).resolve().parents[1] / "web" / "render-sight.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def _item(**values):
    return {**DEFAULT, **values}


def _visible(items, origin, targets, unit="ft", height=500):
    script = """
      const sight=require(process.argv[1]),data=JSON.parse(process.argv[2]);
      const blockers=sight.blockers(data.items,{height:data.height,unit:data.unit});
      const polygon=sight.visible(data.origin[0],data.origin[1],blockers,1000,data.height);
      const inside=([x,y])=>{let hit=false;for(let i=0,j=polygon.length-1;i<polygon.length;j=i++){
        const [xi,yi]=polygon[i],[xj,yj]=polygon[j];
        if(((yi>y)!==(yj>y))&&(x<(xj-xi)*(y-yi)/(yj-yi)+xi))hit=!hit;}return hit;};
      process.stdout.write(JSON.stringify({blockers:blockers.length,seen:data.targets.map(inside)}));
    """
    payload = json.dumps({"items": items, "origin": origin, "targets": targets,
                          "unit": unit, "height": height})
    result = subprocess.run([NODE, "-e", script, str(SIGHT), payload],
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


# A wall across the middle of a 1000 x 500 canvas, with a gap at x 450-550.
LEFT = _item(kind="path", points=[[-1, 0], [1, 0]], x=22.5, y=50, size=45, height=10)
RIGHT = _item(kind="path", points=[[-1, 0], [1, 0]], x=77.5, y=50, size=45, height=10)


def _door(state):
    # The leaf's opening line sits at .89 of the symbol's half-height below its centre.
    return _item(kind="door", x=50, y=50 - .89 * 5 * 10 / 5, size=10, door_state=state)


def test_a_wall_hides_what_is_behind_it_and_a_low_one_does_not():
    behind, beside = [200, 400], [200, 100]
    tall = _visible([LEFT, RIGHT], [200, 100], [behind, beside])
    assert tall["seen"] == [False, True]
    low = [dict(LEFT, height=3), dict(RIGHT, height=3)]            # 3 ft, under eye level
    assert _visible(low, [200, 100], [behind])["seen"] == [True]
    # The same 3 on a metre scene is tall enough to block.
    assert _visible(low, [200, 100], [behind], unit="m")["seen"] == [False]


def test_a_door_blocks_sight_unless_it_is_open():
    through_gap = [500, 450]
    assert _visible([LEFT, RIGHT], [500, 50], [through_gap])["seen"] == [True]
    for state, seen in (("closed", False), ("locked", False), ("secret", False), ("open", True)):
        assert _visible([LEFT, RIGHT, _door(state)], [500, 50], [through_gap])["seen"] == [seen], state
