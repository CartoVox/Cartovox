"""Geography checks for a drawn world (tester round 2026-09-23).

"Flagging common geography mistakes ... like a river splitting or crossing
an entire landmass without clear reason." Each case below is one a reader
would call a mistake, drawn on a small canvas, and one that is fine.
"""
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def _notes(script):
    module = (ROOT / "web" / "geography-checks.js").as_posix()
    source = textwrap.dedent(f"""
      const checks = require({json.dumps(module)});
      const W = 200, H = 100;
      // An island: sea all round, land in the middle, a ridge down x=100.
      function world(ridge = 0) {{
        const g = new Float32Array(W * H).fill(0.4);
        for (let y = 10; y < 90; y += 1) for (let x = 20; x < 180; x += 1) {{
          const bump = ((x * 7 + y * 13) % 17) / 400;   // not a perfect box
          const edge = Math.min(x - 20, 179 - x, y - 10, 89 - y);
          g[y * W + x] = 0.55 + Math.min(edge, 20) * 0.004 + bump
            + (ridge ? ridge * Math.max(0, 1 - Math.abs(x - 100) / 6) : 0);
        }}
        return g;
      }}
      const run = (input) => checks.check({{ width: W, height: H, ...input }});
      {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, check=True)
    return json.loads(result.stdout)


def test_a_river_from_sea_to_sea_is_a_mistake():
    result = _notes("""
      console.log(JSON.stringify(run({ ground: world(),
        rivers: [{ points: [[15, 50], [100, 55], [185, 50]] }] })));
    """)
    note = next(n for n in result["notes"] if n["id"].startswith("river-sea-to-sea"))
    assert note["kind"] == "mistake" and 90 < note["x"] < 110


def test_a_river_that_rises_inland_and_reaches_the_sea_is_fine():
    result = _notes("""
      console.log(JSON.stringify(run({ ground: world(),
        rivers: [{ points: [[60, 50], [30, 52], [15, 52]] }] })));
    """)
    assert not [n for n in result["notes"] if n["kind"] == "mistake"]


def test_a_river_over_a_range_runs_uphill():
    result = _notes("""
      console.log(JSON.stringify(run({ ground: world(0.25),
        rivers: [{ points: [[80, 40], [120, 40], [185, 42]] }] })));
    """)
    note = next(n for n in result["notes"] if n["id"].startswith("river-climbs"))
    assert abs(note["x"] - 100) < 4


def test_a_river_that_leaves_another_inland_splits():
    result = _notes("""
      const g = world();
      // A slope down to the east coast, so every river knows which way runs.
      for (let y = 10; y < 90; y += 1) for (let x = 20; x < 180; x += 1)
        g[y * W + x] = 0.95 - (x - 20) * 0.0025;
      console.log(JSON.stringify(run({ ground: g, rivers: [
        { points: [[40, 50], [100, 50], [185, 50]] },   // the trunk
        { points: [[100, 50], [140, 80], [185, 85]] },  // leaves it mid-way
      ] })));
    """)
    assert any(n["id"].startswith("river-splits") for n in result["notes"])


def test_a_tributary_joining_a_trunk_is_fine():
    result = _notes("""
      const g = world();
      for (let y = 10; y < 90; y += 1) for (let x = 20; x < 180; x += 1)
        g[y * W + x] = 0.95 - (x - 20) * 0.0025;
      console.log(JSON.stringify(run({ ground: g, rivers: [
        { points: [[40, 50], [100, 50], [185, 50]] },
        { points: [[60, 85], [100, 51]] },             // flows into it
      ] })));
    """)
    assert not any(n["id"].startswith("river-splits") for n in result["notes"])


def test_crossing_rivers_and_straight_ranges_and_round_coasts_are_named():
    result = _notes("""
      const g = new Float32Array(W * H).fill(0.4);
      for (let y = 0; y < H; y += 1) for (let x = 0; x < W; x += 1)
        if ((x - 100) ** 2 + (y - 50) ** 2 < 35 ** 2) g[y * W + x] = 0.6;
      console.log(JSON.stringify(run({ ground: g, base: g,
        rivers: [{ points: [[80, 30], [120, 70]] }, { points: [[80, 70], [120, 30]] }],
        ranges: [{ points: [[10, 5], [190, 8]] }] })));
    """)
    found = {n["id"].split("-")[0] + "-" + n["id"].split("-")[1] for n in result["notes"]}
    assert "rivers-cross" in found
    assert "range-straight" in found
    assert "range-at" in found
    assert "coast-smooth" in found
    assert result["mistakes"] >= 1 and result["tips"] >= 3
