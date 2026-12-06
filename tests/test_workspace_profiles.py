"""Portable workspace preferences include only the settings the app owns."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest


NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not NODE, reason="needs Node.js")


def run(script):
    result = subprocess.run(
        [NODE, "-e", "const p=require('./web/workspace-profiles.js');"
         "const s=require('./web/app-settings.js');" + script],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout)


def test_profiles_round_trip_and_normalise_the_imported_fields():
    result = run("""
      const values = s.defaults();
      values.appearance.theme = 'atlas-light';
      values.workspace.customise = {visibility: {'tool:btn-climate-lab': false},
        pins: ['tool:btn-map-measure'], firstViews: {world: 'atlas'}};
      const profile = p.create('Map desk', values, {build_cores: 3, build_priority: 'background',
        memory_allowance_gb: 8});
      const restored = p.parse(JSON.parse(JSON.stringify(profile)));
      process.stdout.write(JSON.stringify({profile, restored}));
    """)
    assert result["restored"] == result["profile"]
    assert result["profile"]["preferences"]["workspace"]["customise"]["pins"] == ["tool:btn-map-measure"]
    assert result["profile"]["performance"]["build_cores"] == 3


def test_profiles_drop_unknown_values_and_never_retain_paths_or_identity():
    result = run("""
      const file = {kind: p.KIND, schema_version: p.VERSION, name: 'Desk',
        preferences: {appearance: {theme: 'atlas-light', owner: 'Ada'},
          workspace: {surface: 'bad', recentProfiles: [{name: '/Users/private'}],
            customise: {visibility: {'tool:btn-climate-lab': false, 'map:/secret': true},
                        pins: ['/Users/private'], firstViews: {world: 'atlas'}}},
          defaults: {folder: '/Users/private'}, licence: {name: 'Ada'}, worlds: ['secret']},
        performance: {gpu_backend: 'metal', build_cores: -10, build_priority: 'background'}};
      process.stdout.write(JSON.stringify(p.parse(file)));
    """)
    assert result["preferences"]["appearance"] == {"theme": "atlas-light"}
    assert result["preferences"]["workspace"] == {
        "surface": "everything",
        "customise": {"visibility": {"tool:btn-climate-lab": False},
                      "pins": [], "firstViews": {"world": "atlas"}},
    }
    assert result["performance"] == {"build_priority": "background"}
    assert result["preferences"]["defaults"] == {}
    assert "private" not in json.dumps(result) and "Ada" not in json.dumps(result)


def test_every_starter_is_valid_and_lightweight_uses_quiet_builds():
    starters = run("""
      const ids=['lightweight','novelist','gm','cartographer','everything'];
      process.stdout.write(JSON.stringify(ids.map(id=>p.parse(p.starter(id,{processors:8})))));
    """)
    light, novelist, gm, cartographer, everything = starters
    assert light["performance"] == {
        "build_cores": 4, "build_priority": "background", "memory_allowance_gb": None,
    }
    workspace = light["preferences"]["workspace"]
    assert (workspace["surface"], workspace["undoDepth"], workspace["mapDetail"]) == (
        "essentials", "light", "original")
    for profile, focus in zip((novelist, gm, cartographer, everything),
                              ("novelist", "gm", "cartographer", "everything")):
        assert profile["preferences"]["workspace"]["focus"] == focus


def test_profiles_use_the_preference_stores_defaults_schema_and_normaliser():
    result = run("""
      const defaults = {vectorMap:{style:'sea-chart', seaChartProjection:'waterman', size:'poster-24x36'},
        mapLook:{map_style:'portolan'}};
      const profile = p.create('Saved defaults', {...s.defaults(), defaults});
      const restored = p.parse(JSON.parse(JSON.stringify(profile)));
      const crafted = p.parse({...profile, preferences:{defaults:{
        ...defaults, evil:{path:'/private/world.png'}, mapLook:{...defaults.mapLook, path:'/private/world.png'}
      }}});
      const starter = p.parse(p.starter('cartographer'));
      const afterStarter = s.normalize({...s.defaults(), defaults, ...starter.preferences});
      process.stdout.write(JSON.stringify({restored, crafted, starter, afterStarter}));
    """)
    expected = {"vectorMap": {"style": "sea-chart", "seaChartProjection": "waterman",
                              "size": "poster-24x36"}, "mapLook": {"map_style": "portolan"}}
    assert result["restored"]["preferences"]["defaults"] == expected
    assert result["crafted"]["preferences"]["defaults"] == expected
    assert "defaults" not in result["starter"]["preferences"]
    assert result["afterStarter"]["defaults"] == expected
