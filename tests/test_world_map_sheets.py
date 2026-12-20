"""World strip shortcuts choose an openable detail level and leave the dock clear."""
import json
from pathlib import Path
import subprocess


def _run(expression):
    js = f"""const sheets = require('./web/world-map-sheets.js');
      const regions = require('./web/region-maps.js');
      console.log(JSON.stringify({expression}));"""
    return json.loads(subprocess.check_output(
        ["node", "-e", js], cwd=Path(__file__).resolve().parents[1], text=True))


def test_region_prefers_complete_fine_detail_and_never_opens_a_partial_build():
    assert _run("""[
      ['generated', 'generated', 'partial'],
      ['generated', 'out_of_date', 'not_generated'],
      ['not_generated', 'out_of_date', 'partial'],
      ['not_generated', 'partial', 'not_generated'],
      []
    ].map(statuses => {
      const levels = Object.fromEntries(statuses.map((status, i) =>
        [['standard','high','ultra'][i], {status, steps:[{cell_km:0.25}]}]));
      const level = sheets.regionLevel(regions.cardModel({levels}, 0).levels);
      return [level.level, level.open];
    })""") == [["high", True], ["standard", True], ["high", True], ["high", False], ["standard", False]]


def test_strip_and_moved_toolbar_bound_the_largest_uncovered_band():
    assert _run("""sheets.freeBand(80, 640, [
        {top:580, bottom:640}, {top:120, bottom:155},
        {top:90, bottom:135}, {top:245, bottom:290}
    ])""") == {"top": 290, "height": 290}
    assert _run("sheets.freeBand(80, 640, [])") == {"top": 80, "height": 560}
