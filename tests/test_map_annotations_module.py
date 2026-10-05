"""One renderer for every author's mark on a map."""
from __future__ import annotations

from app_composition_probe import run_app_sections


import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    source = textwrap.dedent(f"""
        const a = require({json.dumps((WEB / 'map-annotations.js').as_posix())});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_projection_seam_and_window_rules_match_every_surface():
    result = _run("""
      const world = a.segments([[170, 10], [-170, 12], [-160, 14], [-150, 16]]);
      const window_ = a.windowProjector([0, 20, 100, 140]);
      const regional = a.segments([[110, 5], [120, 6], [150, 7], [130, 8], [135, 9]], window_);
      return {
        origin: a.projectWorld(0, 0), corner: a.projectWorld(-180, 90),
        world: world.map(s => s.map(p => p.index)),
        regional: regional.map(s => s.map(p => p.index)),
        outside: window_(150, 7), wrapped: window_(-230, 10),
        handles: a.handleIndexes(25), few: a.handleIndexes(3), none: a.handleIndexes(0),
      };
    """)
    assert result["origin"] == {"x": 500, "y": 250} and result["corner"] == {"x": 0, "y": 0}
    # The seam splits a run; the lone point before it is not drawable.
    assert result["world"] == [[1, 2, 3]]
    # A point off the window ends a run; a wrapped longitude projects inside it.
    assert result["regional"] == [[0, 1], [3, 4]]
    assert result["outside"] is None and result["wrapped"] == {"x": 750, "y": 250}
    assert result["handles"] == [0, 3, 6, 9, 12, 15, 18, 21, 24]
    assert result["few"] == [0, 1, 2] and result["none"] == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_markup_keeps_each_surfaces_classes_attributes_and_colour_variables():
    result = _run("""
      const track = [[0, 0], [10, 5], [20, 10]];
      return {
        path: a.pathMarkup(track, {line: 'campaign-track-line', shadow: 'campaign-track-shadow',
          colourVar: '--track-colour', colour: '#123456'}),
        area: a.pathMarkup([[0, 0], [10, 0], [10, 10]], {line: 'chronicle-event chronicle-war',
          colourVar: '--event-colour', colour: '#dc6c63', title: 'The <War>', closed: true}),
        handles: a.handleMarkup(track, {className: 'campaign-track-handle', target: 10,
          attributes: {'data-campaign-track': 'trk_1'}, indexAttribute: 'data-track-index',
          title: 'Drag to adjust Road'}),
        pin: a.pointMarkup(-10, 20, {className: 'regional-author-pin', colourVar: '--pin-colour',
          colour: '#e4b85f', radius: 6, labelOffset: 9, label: 'Camp "A"', title: 'Note',
          attributes: {'data-regional-pin': 'pin_1'}}),
        disc: a.shapeMarkup({kind: 'circle', points: [[0, 0]], radius_km: 1000},
          {className: 'campaign-region', colourVar: '--region-colour', colour: '#abcdef'}),
        off: a.pointMarkup(50, 50, {className: 'x'}, a.windowProjector([0, 10, 0, 10])),
      };
    """)
    assert result["path"] == (
        '<polyline class="campaign-track-shadow" points="500.00,250.00 527.78,236.11 555.56,222.22"></polyline>'
        '<polyline class="campaign-track-line" style="--track-colour:#123456" points="500.00,250.00 527.78,236.11 555.56,222.22"></polyline>')
    assert result["area"].startswith('<polygon class="chronicle-event chronicle-war" style="--event-colour:#dc6c63" points="')
    assert result["area"].endswith('<title>The &lt;War&gt;</title></polygon>')
    assert result["handles"].count("<circle") == 3
    assert 'data-campaign-track="trk_1" data-track-index="1" cx="527.78" cy="236.11" r="5.5"' in result["handles"]
    assert "<title>Drag to adjust Road</title>" in result["handles"]
    assert result["pin"] == (
        '<g class="regional-author-pin" data-regional-pin="pin_1" style="--pin-colour:#e4b85f" '
        'transform="translate(472.22 194.44)"><circle r="6"></circle><text x="9" y="4">Camp &quot;A&quot;</text><title>Note</title></g>')
    assert result["disc"].startswith('<circle class="campaign-region" style="--region-colour:#abcdef" cx="500.00" cy="250.00" r="')
    assert result["off"] == ""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_measurements_agree_with_the_sphere():
    result = _run("""
      return {
        degree: a.lengthKm([[0, 0], [1, 0]]),
        box: a.measure({kind: 'area', points: [[0, 0], [10, 0], [10, 10], [0, 10]]}),
        disc: a.measure({kind: 'circle', points: [[0, 0]], radius_km: 10}),
        seam: a.lengthKm([[179, 0], [-179, 0]]),
        point: a.measure({kind: 'point', points: [[0, 0]]}),
      };
    """)
    assert abs(result["degree"] - 111.19) < 0.1
    assert abs(result["box"]["area_km2"] - 1_230_163) < 2_000
    assert abs(result["box"]["perimeter_km"] - 4431) < 12
    assert abs(result["disc"]["area_km2"] - 314.159) < 0.01
    assert abs(result["seam"] - 222.39) < 0.2
    assert result["point"] == {}


def test_every_overlay_draws_through_the_shared_renderer():
    index = (WEB / 'index.html').read_text(encoding='utf-8')
    assert index.index('src="map-annotations.js"') < index.index('src="travel.js"')
    result = run_app_sections({'campaign': 'campaign', 'history': 'history'}, """
      const configs=[];global.localStorage={};window.AtlasMapAnnotations={pathMarkup(){},pointMarkup(){}};
      for(const name of ['AtlasCampaign','AtlasCampaignTable','AtlasRegionalProjects','AtlasChronicle']){
        window[name]={create:options=>{configs.push(options);return {};}};
      }
      services.workspaceAssets={defer:(_group,factory)=>factory()};
      campaign.composeCampaignDomain();campaign.composeCampaignTableDomain();
      campaign.composeRegionalProjectsDomain();history.composeChronicleDomain();
      return configs.map(options=>options.annotations===window.AtlasMapAnnotations);
    """)
    assert result == [True, True, True, True]
    for name in ('campaign.js', 'campaign-table.js', 'chronicle.js', 'regional-projects.js'):
        source = (WEB / name).read_text(encoding='utf-8')
        assert 'annotations.pathMarkup(' in source or 'annotations.pointMarkup(' in source, name
        assert '(90 - Number(' not in source.replace('regionalProjectPoint', ''), name
