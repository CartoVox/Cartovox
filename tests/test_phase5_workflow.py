"""Phase 5 committed-world versus publication-batch product contract."""

from __future__ import annotations

from app_composition_probe import run_app_section


import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CREATE_ROUTING = (ROOT / "web" / "create-routing.js").read_text(
    encoding="utf-8")
CANDIDATE_PREVIEW = (ROOT / "web" / "candidate-preview.js").read_text(
    encoding="utf-8")
CREATE_CONTROLS = (
    ROOT / "web" / "create-generation-controls.js").read_text(encoding="utf-8")
WORLD_DASHBOARD = (ROOT / "web" / "world-dashboard.js").read_text(
    encoding="utf-8")
ATLAS_BROWSER = (ROOT / "web" / "atlas-browser.js").read_text(
    encoding="utf-8")
STUDIO = (ROOT / "studio.py").read_text(encoding="utf-8")
JOB_ROUTES = (ROOT / "studio_routes" / "jobs.py").read_text(encoding="utf-8")
JOB_RUNNERS = "\n".join((ROOT / "world" / name).read_text(encoding="utf-8")
                         for name in ("job_runners.py", "atlas_job_runners.py"))
OVERRIDE = (ROOT / "world" / "override.py").read_text(encoding="utf-8")


def _run_workflow(source: str):
    module = (ROOT / "web" / "create-workflow.js").as_posix()
    result = subprocess.run(
        [NODE, "-e", textwrap.dedent(f"""
            const workflow = require({json.dumps(module)});
            {source}
        """)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_action_copy_names_the_three_honest_run_shapes():
    result = _run_workflow("""
        process.stdout.write(JSON.stringify({
          sketch: workflow.actionModel({atlas: false, tier: 'sketch'}),
          quick: workflow.actionModel({atlas: false, tier: 'quick'}),
          full: workflow.actionModel({atlas: false, tier: 'full'}),
          atlas: workflow.actionModel({atlas: true, tier: 'full'}),
        }));
    """)
    assert result["sketch"]["label"] == "Create Sketch world"
    assert result["sketch"]["consequence"].startswith("Saved quarter-resolution")
    assert "15 seconds" in result["sketch"]["note"]
    assert result["quick"]["label"] == "Create Quick world"
    assert result["quick"]["consequence"].startswith("Saved half-resolution")
    assert "30 seconds" in result["quick"]["note"]
    assert "later" in result["quick"]["note"]
    assert result["full"]["label"] == "Create full-resolution world"
    assert result["full"]["consequence"].startswith("Saved full-resolution")
    assert "80 seconds" in result["full"]["note"]
    assert result["atlas"]["label"] == "Generate publication atlas"
    assert "selected illustrated plates" in result["atlas"]["consequence"]
    assert "draws the plates you picked" in result["atlas"]["note"]
    assert "complete set took about 14 min" in result["atlas"]["note"]


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_generation_seed_contract_preserves_zero_and_rejects_ambiguous_input():
    result = _run_workflow("""
        const values = ['0', '0007', '2147483647', '', '-1', '+1', '1.0',
                        '2147483648', 'not-a-seed'];
        process.stdout.write(JSON.stringify(
          Object.fromEntries(values.map(value => [value, workflow.seedValue(value)]))));
    """)
    assert result == {
        "0": 0,
        "0007": 7,
        "2147483647": 2147483647,
        "": None,
        "-1": None,
        "+1": None,
        "1.0": None,
        "2147483648": None,
        "not-a-seed": None,
    }


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_non_atlas_purpose_defaults_to_quick_and_atlas_purpose_does_not():
    result = _run_workflow("""
        process.stdout.write(JSON.stringify({
          writing: workflow.defaultsForPurpose({atlas: false}),
          atlas: workflow.defaultsForPurpose({atlas: true}),
        }));
    """)
    assert result == {
        "writing": {"atlas": False, "tier": "quick"},
        "atlas": {"atlas": True, "tier": "full"},
    }


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_first_run_route_is_a_two_step_state_machine_with_an_honest_skip():
    result = _run_workflow("""
        const initial = workflow.initialRouteState();
        const path = workflow.chooseRoute(initial, 'import');
        const purpose = workflow.chooseRoute(path.state, 'writing');
        const skipped = workflow.skipRoute();
        process.stdout.write(JSON.stringify({
          initial, path, purpose, skipped,
          restoredSkip: workflow.restoreRoute(skipped),
          restoredAnswer: workflow.restoreRoute({path: 'history', purpose: 'climate'}),
          fresh: workflow.restoreRoute(null),
        }));
    """)
    assert result["initial"]["surfaceMode"] == "loading"
    assert result["path"] == {
        "state": {"path": "import", "purpose": None, "stage": "purpose"},
        "resolve": False,
    }
    assert result["purpose"]["state"]["purpose"] == "writing"
    assert result["purpose"]["resolve"] is True
    assert result["skipped"] == {
        "path": "generate", "purpose": "skipped", "stage": "path",
    }
    assert result["restoredSkip"]["action"] == "skip"
    assert result["restoredAnswer"]["action"] == "resolve"
    assert result["fresh"]["action"] == "ask"


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_a_region_or_a_disc_is_not_asked_a_purpose_it_ignores():
    result = _run_workflow("""
        const initial = workflow.initialRouteState();
        process.stdout.write(JSON.stringify({
          region: workflow.chooseRoute(initial, 'region'),
          disc: workflow.chooseRoute(initial, 'disc', {purpose: 'atlas'}),
          skipped: workflow.chooseRoute(initial, 'disc', {purpose: 'skipped'}),
          generate: workflow.chooseRoute(initial, 'generate', {purpose: 'atlas'}),
        }));
    """)
    assert result["region"] == {
        "state": {"path": "region", "purpose": "campaign", "stage": "purpose"},
        "resolve": True,
    }
    # A purpose the author already gave is kept for the routes that use it.
    assert result["disc"]["state"]["purpose"] == "atlas"
    assert result["skipped"]["state"]["purpose"] == "campaign"
    assert result["generate"]["resolve"] is False


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_question_and_surface_models_keep_dense_controls_out_of_first_run():
    result = _run_workflow("""
        const catalog = {
          paths: [{id: 'generate'}], purposes: [{id: 'writing'}],
          note: 'Every value stays editable.',
        };
        const resolved = {
          path: {id: 'generate'}, purpose: {id: 'writing'},
          create_surface: {
            show_generation_toolbar: true,
            show_candidate_search: true,
            show_checklist: true,
            show_nation_brief: true,
            show_domestication_intent: true,
          },
        };
        process.stdout.write(JSON.stringify({
          pathQuestion: workflow.questionModel({stage: 'path'}, catalog),
          purposeQuestion: workflow.questionModel({stage: 'purpose'}, catalog),
          loading: workflow.surfaceModel('loading'),
          asking: workflow.surfaceModel('asking'),
          manual: workflow.surfaceModel('manual'),
          resolved: workflow.surfaceModel('resolved', resolved),
        }));
    """)
    assert result["pathQuestion"]["question"] == "How do you want to begin?"
    assert result["pathQuestion"]["backVisible"] is False
    assert result["purposeQuestion"]["question"] == "What is this world for?"
    assert result["purposeQuestion"]["backVisible"] is True
    # Named apart from Tools shown and Panel arrangement (design audit
    # 2026-10-01): the purpose question is "Build output" wherever it shows.
    assert result["purposeQuestion"]["eyebrow"] == "Build output"
    assert "Tools shown" in result["purposeQuestion"]["note"]
    assert result["pathQuestion"]["eyebrow"] == "Start a world"
    assert result["loading"]["unavailable"] == {
        "start": True, "route": True, "checklist": True,
        "workspace": True, "foundry": True,
    }
    assert result["asking"]["unavailable"]["start"] is False
    assert result["manual"]["flags"]["show_generation_toolbar"] is True
    assert result["manual"]["nationBrief"]["visible"] is True
    assert result["manual"]["domestication"]["clear"] is True
    assert result["resolved"]["nationBrief"]["surfaced"] is True
    assert result["resolved"]["domestication"] == {
        "visible": True, "clear": False,
    }


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_resolved_controls_do_not_overwrite_a_saved_quick_choice_on_restore():
    result = _run_workflow("""
        process.stdout.write(JSON.stringify({
          fresh: workflow.resolvedControls({atlas: false}),
          explicit: workflow.resolvedControls({atlas: true, tier: 'sketch'}),
          restored: workflow.resolvedControls({atlas: false}, {silent: true}),
        }));
    """)
    assert result == {
        "fresh": {"atlas": False, "tier": "quick"},
        "explicit": {"atlas": True, "tier": "sketch"},
        "restored": {"atlas": False, "tier": None},
    }


def test_create_surface_and_candidate_commits_share_the_action_policy():
    assert 'id="create-primary-note"' in INDEX
    assert INDEX.index('src="create-workflow.js"') < INDEX.index('src="app.js"')
    assert INDEX.index('src="create-workflow.js"') < INDEX.index('src="create-generation-controls.js"')
    result = run_app_section('create-generation', """
      const calls=[];services.createGenerationControlsDomain={syncAction:()=>{calls.push('sync');return {label:'Build chosen world'};}};
      return {result:section.syncGenerationAction(),calls};
    """)
    assert result == {'calls': ['sync'], 'result': {'label': 'Build chosen world'}}
    assert '#candidate-preview-generate' in CREATE_CONTROLS
    assert 'generationAction().label' in CANDIDATE_PREVIEW


def test_app_delegates_first_run_decisions_to_the_workflow_module():
    for call in ('workflow.initialRouteState', 'workflow.surfaceModel', 'workflow.restoreRoute',
                 'workflow.questionModel', 'workflow.resolvedControls', 'workflow.chooseRoute',
                 'workflow.backRoute', 'workflow.changeRoute', 'workflow.skipRoute'):
        assert call in CREATE_ROUTING
    result = run_app_section('create-routing', """
      let config;const calls=[];global.localStorage={};window.AtlasCreateWorkflow={initialRouteState(){}};
      window.AtlasCreateRouting={create:options=>{config=options;return {};}};
      window.AtlasCreateWorkspaceController={claimNextAction:(...args)=>{calls.push(args);return true;}};
      section.composeCreateRoutingDomain();
      return {workflow:config.workflow===window.AtlasCreateWorkflow,state:config.state===state,
        claimed:config.claimCreateNextAction('build',{seed:7}),calls};
    """)
    assert result == {'workflow': True, 'state': True, 'claimed': True, 'calls': [['build', {'seed': 7}]]}


def test_quick_world_surfaces_a_saved_world_atlas_action():
    assert 'data-ui-action="create-publication-atlas"' in WORLD_DASHBOARD
    assert 'Making it later does not rebuild terrain, climate, rivers, towns, names or lore' in WORLD_DASHBOARD
    calls = run_app_section('shell', """
      let click;const calls=[];document.addEventListener=(name,callback)=>{if(name==='click')click=callback;};
      services.workspaceNavigationDomain={switchTab:tab=>calls.push(['tab',tab])};
      actions.loadAtlasPlates=()=>calls.push(['plates']);section.setupDelegatedActions();
      const control={tagName:'BUTTON',dataset:{uiAction:'create-publication-atlas'},hasAttribute:()=>false};
      click({target:{closest:()=>control},preventDefault(){}});return calls;
    """)
    assert calls == [['tab', 'atlas'], ['plates']]
    assert 'id="deferred-atlas-label-output"' in ATLAS_BROWSER
    assert 'label_output: labelOutput' in ATLAS_BROWSER


def test_studio_prepares_later_atlas_source_without_a_second_simulation():
    assert "prepare_deferred_atlas=not atlas" in JOB_RUNNERS
    deferred_route = JOB_ROUTES.split(
        "def post_atlas_render_deferred(", 1)[1].split(
            "def post_render_studio_render(", 1)[0]
    assert "atlas_job_runners.run_deferred_atlas" in deferred_route
    assert "label_output" in deferred_route
    assert "build_world(" not in deferred_route
    deferred_runner = JOB_RUNNERS.split(
        "def run_deferred_atlas(", 1)[1].split("class GenerationSpec", 1)[0]
    assert "render_deferred_atlas" in deferred_runner
    assert "label_output=spec.label_output" in deferred_runner
    assert "build_world(" not in deferred_runner
    assert "write_atlas_source(out_dir, hyd, civ, settle, fant)" in OVERRIDE
    assert "available_later" in OVERRIDE
