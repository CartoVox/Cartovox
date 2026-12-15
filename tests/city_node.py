"""Run a city-engine snippet in Node, the way tests/test_settlement_generator.py runs the worker."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')

PRELUDE = """
import assert from 'node:assert/strict';
const doc=await import('./web/cartovox-city-doc.js');
const city=await import('./web/cartovox-city.js');
const plan=await import('./web/cartovox-city-plan.js');
const fill=await import('./web/cartovox-city-fill.js');
const terrain=await import('./web/cartovox-city-terrain.js');
const commands=await import('./web/cartovox-city-commands.js');
const recipeFor=(population,extra={})=>({version:1,engine:'auto',seed:42,settlement:{name:'Testford',population,temple:true,plaza:true},...extra});
const inputFor=(population,extra={})=>({version:1,recipe:recipeFor(population,extra)});
// The undivided settlement fill. Tests of a complete street graph and old
// single-chunk saves need the planner output before it is cut into wards.
const wholeTown=async input=>{
 const p=plan.planCity(input);
 assert.ok(!p.layout);
 return city.assembleCity(p,[await fill.fillDistrictBytes(p.districts[0])]);
};
const out=value=>console.log(JSON.stringify(value));
"""


def run(code, timeout=180):
    """Run `code` after the prelude; returns its last printed JSON line, or None."""
    if not NODE:
        pytest.skip('Node is required for the city engine tests')
    proc = subprocess.run([NODE, '--input-type=module', '-e', PRELUDE + code], cwd=ROOT,
                          text=True, capture_output=True, timeout=timeout)
    assert proc.returncode == 0, proc.stderr
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1]) if lines else None
