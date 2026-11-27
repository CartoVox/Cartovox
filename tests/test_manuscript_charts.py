"""Insights charts (web/manuscript-charts.js) read as their numbers do."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_chart_of_counts_steps_its_gridlines_in_whole_numbers():
    script = """
      const charts = require(%s);
      const ticks = rows => [...charts.columns({ rows }).matchAll(/ms-chart-tick[^>]*>([^<]*)</g)].map(m => m[1]);
      console.log(JSON.stringify({
        five: ticks([1, 3, 2, 1].map((value, i) => ({ label: String(i), value }))),
        ten: ticks([{ label: 'a', value: 10 }, { label: 'b', value: 4 }]),
        shares: ticks([{ label: 'a', value: 2.5 }, { label: 'b', value: 1 }]),
      }));
    """ % json.dumps(str(ROOT / "web" / "manuscript-charts.js"))
    result = json.loads(subprocess.run([NODE, "-e", script], check=True, capture_output=True,
                                       text=True).stdout)
    # Three sentences cannot be 3.75: a top of five is drawn 0 to 5 by ones.
    assert result["five"] == ["0", "1", "2", "3", "4", "5"]
    assert result["ten"] == ["0", "2", "4", "6", "8", "10"]
    # Values that are not counts keep the quarter steps.
    assert any(not re.fullmatch(r"\d+", tick) for tick in result["shares"])
