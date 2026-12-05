"""The Planet Advisor answers from the health report and points at maps.

It computes nothing new: the verdict is the report's status, every rung of
the civilization chain is a catalogue view that exists, and every control is
placed in the World surface.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    source = (
        f"const advisor=require({json.dumps((WEB / 'planet-advisor.js').as_posix())});\n"
        + script)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_checks_are_grouped_by_system_in_reading_order_and_nothing_is_dropped():
    result = _run("""
      const report={checks:[
        {system:'Hydrology',status:'pass',id:'a'},{system:'Tectonics',status:'warning',id:'b'},
        {system:'Tectonics',status:'info',id:'c'},{system:'Climate',status:'error',id:'d'},
        {system:'Unknown',status:'pass',id:'e'}]};
      const groups=advisor.groupChecks(report).map(g=>[g.label,g.findings.length,g.passed.length,g.limits.length]);
      process.stdout.write(JSON.stringify({groups,chain:advisor.CHAIN.map(r=>[r.key,r.views])}));
    """)
    assert result["groups"] == [["Plates", 1, 0, 1], ["Water", 0, 1, 0], ["Climate", 1, 0, 0]]
    catalog = (ROOT / "world" / "map_catalog.py").read_text(encoding="utf-8")
    for key, views in result["chain"]:
        assert views, key
        for view in views:
            assert f'"{view}"' in catalog, f"rung {key} points at an unknown map {view}"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_finding_shows_its_place_its_ground_and_its_repair_as_the_overview_does():
    # Warnings as a repair workflow (author-experience audit): the advisor's
    # finding frames the saved place's centre, says whose ground it is on,
    # says when it is about the whole world, and previews a setting repair.
    result = _run("""
      const host={innerHTML:''};
      const doc={getElementById:id=>(id==='planet-advisor-body'?host:null)};
      const api=advisor.create(doc,{});
      api.render({status:'review',score:90,counts:{warnings:3},checks:[
        {system:'Hydrology',status:'warning',id:'hydrology.hairpin_turns',title:'Hairpins',message:'m',
         location:{latitude:1,longitude:2,layer:'rivers'},
         place:{kind:'cells',cells:[3],center:{latitude:5,longitude:6}},
         repair:{kind:'prepared_sculpt'},
         ground:{source:'simulated',message:'This is in ground CartoVox simulated, outside the relief you imported.'}},
        {system:'Ecology',status:'warning',id:'ecology.biome_speckle',title:'Speckle',message:'m',
         place:{kind:'world'},repair:{kind:'generation_setting'}},
      ]});
      process.stdout.write(JSON.stringify(host.innerHTML));
    """)
    assert 'data-latitude="5" data-longitude="6" data-layer="rivers"' in result
    assert "This is in ground CartoVox simulated, outside the relief you imported." in result
    assert "This is about the whole world, so there is no one place to show." in result
    # A setting repair is offered without a cell to stand on, as a preview.
    assert result.count('data-advisor="repair"') == 2
    assert result.count(">Preview repair<") == 2
