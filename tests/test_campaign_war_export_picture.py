"""A war export draws its map at the density its frame needs."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
MODULE = (Path(__file__).resolve().parents[1] / "web" / "campaign-war.js").as_posix()


def _scale(**args):
    source = (f"const war = require({json.dumps(MODULE)});"
              f"process.stdout.write(JSON.stringify(war.exportScale({json.dumps(args)})));")
    return json.loads(subprocess.run([NODE, "-e", source], capture_output=True, text=True,
                                     check=True).stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_sketch_worlds_small_campaign_picture_is_redrawn_denser_for_1080p():
    # A Sketch world's campaign picture is 360 px across: a 1080p frame of
    # the whole map asks for four times that, the densest redraw there is.
    assert _scale(have=360, width=1920, plateShare=1, scales=[1, 2, 3, 4]) == 4
    # A frame on a fifth of the map is satisfied by a smaller step.
    assert _scale(have=1440, width=1280, plateShare=0.5, scales=[1, 2, 3, 4]) == 2
    # A picture already sharp enough is kept as drawn.
    assert _scale(have=4096, width=1920, plateShare=1, scales=[1, 2, 3, 4]) == 1
    # A picture already redrawn at 2x counts its own density.
    assert _scale(have=720, current=2, width=1440, plateShare=1, scales=[1, 2, 3, 4]) == 4
