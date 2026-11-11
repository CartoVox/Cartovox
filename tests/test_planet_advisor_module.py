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


def test_every_finding_is_titled_in_plain_words_from_the_catalog():
    # A tester read "repeated raster hairpins" and "isolated-cell noise" and
    # could not tell what was wrong with their world: the report's own
    # titles say it in an author's words, and the Advisor shows them as sent.
    import csv
    from world.health import _ISSUE_TITLES
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        catalog = {row[0] for row in csv.reader(source, delimiter="\t")}
    assert _ISSUE_TITLES["hydrology.hairpin_turns"] == "Some rivers zigzag back and forth"
    assert _ISSUE_TITLES["ecology.biome_speckle"] == "Some biomes are scattered as single specks"
    jargon = re.compile(r"raster|noise|dendritic|canonical|topology|signal|normali[sz]ed|"
                        r"delivered terrain|compact-model|configured|realized|fields", re.I)
    for check_id, title in _ISSUE_TITLES.items():
        assert title.key in catalog, check_id
        assert not jargon.search(title), (check_id, title)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_verdict_follows_the_health_report_status():
    result = _run("""
      const v=advisor.verdictFor;
      process.stdout.write(JSON.stringify({
        none:v(null), healthy:v({status:'healthy',counts:{}}),
        review:v({status:'review',counts:{warnings:2}}),
        attention:v({status:'attention',counts:{errors:1}})}));
    """)
    assert result["none"]["tone"] == "pending"
    assert result["healthy"]["title"] == "No flagged issues."
    assert "Physical accuracy requires independent calibration" in result["healthy"]["text"]
    assert result["review"]["title"] == "Inspect flagged patterns." and "2 unusual patterns" in result["review"]["text"]
    assert result["attention"]["title"] == "Checks need attention." and "1 integrity issue " in result["attention"]["text"]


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


def test_the_advisor_is_placed_in_the_world_surface_and_managed_as_a_panel():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-planet-advisor"' in index and 'aria-controls="planet-advisor-panel"' in index
    assert 'id="planet-advisor-panel"' in index and 'id="btn-close-planet-advisor"' in index
    # Loaded with the World workspace, not by the Library.
    assert ('<script src="planet-advisor.js" defer type="application/x-cartovox-workspace" '
            'data-workspace-asset="world"></script>') in index
    focus = re.search(r'id="btn-focus-map"[^>]*aria-controls="([^"]+)"', index, re.S)
    assert focus and "planet-advisor-panel" in focus.group(1).split()
    manager = (WEB / "world-panel-manager.js").read_text(encoding="utf-8")
    assert "'planet-advisor-panel'" in manager
    assert "'planet-advisor-panel': 'btn-planet-advisor'" in manager
    shell = (WEB / "dashboard-shell.js").read_text(encoding="utf-8")
    assert "'btn-planet-advisor': 'planet-advisor-panel'" in shell
    palette = (WEB / "atlas-command.js").read_text(encoding="utf-8")
    assert "['btn-planet-advisor', 'Planet Advisor', 'a']" in palette
    assert "['btn-map-hd', 'Detail preview', 'd'," in palette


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
