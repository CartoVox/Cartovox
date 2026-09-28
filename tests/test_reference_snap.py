"""Snapping to the reference map: points settle on the lines of the traced image."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(not NODE, reason="node is required")

SCRIPT = r"""
const snap=require(process.argv[1]+'/render-reference-snap.js'),ref=require(process.argv[1]+'/render-reference.js');
const input=JSON.parse(process.argv[2]),W=200,H=100,pixels=new Uint8ClampedArray(W*H*4).fill(255);
// A two-pixel black line down column 120, and a faint grey smudge (grain) around column 40.
for(let y=0;y<H;y++){for(const x of [120,121]){pixels[(y*W+x)*4]=pixels[(y*W+x)*4+1]=pixels[(y*W+x)*4+2]=0;}
  pixels[(y*W+40)*4]=pixels[(y*W+40)*4+1]=pixels[(y*W+40)*4+2]=245;}
const field=snap.lines(pixels,W,H),out={};
for(const rotation of [0,30,-75]){
  const spec={width:W,height:H,x:50,y:50,width_percent:80,rotation};
  const on=snap.sheetPoint(spec,500,{x:120.5/W,y:.5}),near={x:on.x+4,y:on.y-3};
  const hit=snap.snap(field,spec,500,near,12),far=snap.snap(field,spec,500,snap.sheetPoint(spec,500,{x:135.5/W,y:.5}),12);
  const grain=snap.snap(field,spec,500,snap.sheetPoint(spec,500,{x:40.5/W,y:.5}),12);
  out[rotation]={column:hit&&ref.imagePoint(spec,500,hit.point).x*W,distance:hit&&Math.hypot(hit.point.x-near.x,hit.point.y-near.y),
    far,grain,guide:hit&&hit.guides[0].kind};
  // Round trip between the image and the sheet.
  const back=ref.imagePoint(spec,500,snap.sheetPoint(spec,500,{x:.3,y:.7}));
  out[rotation].round=[back.x,back.y];
}
out.size=[snap.workingSize(4000,1000),snap.workingSize(300,200)];
process.stdout.write(JSON.stringify(out));
"""


def test_points_settle_on_the_nearest_drawn_line_through_the_reference_placement():
    result = json.loads(subprocess.run([NODE, "-e", SCRIPT, str(WEB), "{}"], capture_output=True, text=True,
                                       check=True).stdout)
    for rotation in ("0", "30", "-75"):
        row = result[rotation]
        # Onto the line's own edge, within a pixel of it, from 5 units away.
        assert 118.5 <= row["column"] <= 122.5, row
        assert row["distance"] <= 12 and row["guide"] == "point"
        assert row["far"] is None
        # Paper grain is not a line.
        assert row["grain"] is None
        assert abs(row["round"][0] - .3) < 1e-9 and abs(row["round"][1] - .7) < 1e-9
    assert result["size"] == [{"width": 1024, "height": 256}, {"width": 300, "height": 200}]
