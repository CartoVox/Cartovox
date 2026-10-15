"""The River line tool's words (web/sculpt-river-lines.js), run under node.

Which records are river lines, which valley keep goes with which line, and
what the tool says the last rebuild made of a line, from the build's own
hydrology report row (world/river_inclusion.report).
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / "web" / "sculpt-river-lines.js").as_posix()
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def run(script):
    source = textwrap.dedent(f"""
        const api = require({json.dumps(MODULE)});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True,
                          text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr.strip() or "node failed")
    return json.loads(done.stdout)


def say(row):
    return run(f"return api.outcomeText({json.dumps(row)});")


def test_a_line_is_the_model_record_and_its_keep_is_found_by_line():
    assert run("""return [
      api.isLine({domain: 'hydrology', action: 'draw', feature_type: 'river'}),
      api.isLine({domain: 'hydrology', action: 'remove', feature_type: 'river'}),
      api.isLine({domain: 'settlement', action: 'draw', feature_type: 'road'}),
      api.keepOf([{id: 'k1', source_line_id: 'edit_a'}, {id: 'k2'}], 'edit_a').id,
      api.keepOf([{id: 'k2'}], 'edit_a'),
      api.label('', 3), api.label(' Sallow Brook ', 3), api.MAX_POINTS];""") == [
        True, False, False, "k1", None, "River line 3", "Sallow Brook", 500]


def test_a_river_all_along_the_line_says_where_its_water_goes():
    assert say({"status": "applied", "affected_cells": 10, "river_cells": 10,
                "mouth": {"discharge_mean_m3s": 412.4, "ends_in": "the sea"}}) == (
        "Kept as a river all along it, carrying 412 m³/s at its mouth into the sea.")


def test_a_partly_dry_line_names_the_reasons_and_the_marked_cells():
    text = say({"status": "partial", "affected_cells": 26, "river_cells": 19,
                "dry_cells": 1, "blocked": {"climbs": 6, "flat": 0, "pit": 1},
                "mouth": {"discharge_mean_m3s": 10162, "ends_in": "the sea"}})
    assert text == (
        "Partly dry: 19 of 26 cells carry a river, 10162 m³/s at its mouth into the sea. "
        "The water leaves the line where the ground rises (6 cells); a closed hollow "
        "holds the water (1 cell); too little water to hold a river (1 cell); those "
        "cells are marked on the map.")
    # Water all along it by other routes is still a river, said as such.
    assert say({"status": "partial", "affected_cells": 7, "river_cells": 7,
                "blocked": {"climbs": 2}}).startswith(
        "A river runs all along it, but not all of its water follows the line.")


def test_a_dry_line_and_a_line_at_sea_say_so():
    assert say({"status": "partial", "affected_cells": 6, "river_cells": 0,
                "routed_cells": 2, "dry_cells": 2, "blocked": {"climbs": 4}}) == (
        "Dry: no river runs along it, because the ground rises (4 cells); "
        "too little water to hold a river (2 cells).")
    assert say({"status": "unmatched", "affected_cells": 0}) == (
        "No land under it, so no river can run there.")
    assert run("return api.outcomeText(null);") == "Waiting for the next rebuild."


def test_the_check_reads_as_the_divide_warning_or_the_basin():
    check = {"crosses_divide": True, "message": "This line crosses from the A basin into the B basin.",
             "basins": [{"name": "The A", "label": "the A basin"}, {"name": None}]}
    one = {"crosses_divide": False, "basins": [{"name": "The A", "label": "the A basin"}]}
    unnamed = {"crosses_divide": False, "basins": [{"name": None, "label": "an unnamed basin"}]}
    assert run(f"""return [api.divideText({json.dumps(check)}), api.basinText({json.dumps(check)}),
      api.divideText({json.dumps(one)}), api.basinText({json.dumps(one)}),
      api.basinText({json.dumps(unnamed)}), api.divideText(null)];""") == [
        check["message"], "", "", "Stays in the A basin.", "Stays in one river system.", ""]
