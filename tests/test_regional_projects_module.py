"""Behavior-preserving Regional Projects frontend extraction."""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "regional-projects.js").as_posix()
    source = textwrap.dedent(f"""
        const regional = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_regional_lifecycle_is_idempotent_and_disposes_all_owned_listeners():
    result = _run("""
      const changes = [], controls = new Map();
      const control = id => {
        if (!controls.has(id)) controls.set(id, {
          dataset: {regionProjectTool: id},
          addEventListener(type, handler) { changes.push(['add', id, type]); },
          removeEventListener(type, handler) { changes.push(['remove', id, type]); },
        });
        return controls.get(id);
      };
      const document = {
        getElementById: control, defaultView: control('window'),
        querySelectorAll: () => [control('tool-inspect'), control('tool-route')],
      };
      const state = {regionalRouteDrag: {pointerId: 4}};
      const controller = regional.create({document, state});
      const first = controller.init(), second = controller.init();
      const added = changes.slice();
      controller.dispose(); controller.dispose();
      return {same: first === controller && second === controller,
        lifecycle: ['init','render','dispose'].every(
          name => typeof controller[name] === 'function'),
        added, removed: changes.slice(added.length),
        drag: state.regionalRouteDrag};
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    # 21, two more since a child map can be refined and the refinement
    # cleared, three for sculpting the refined ground (undo, clear, brush),
    # one for a pin's Players checkbox, the height mode and two view listeners.
    assert ["add", "region-sculpt-height-mode", "change"] in result["added"]
    assert ["add", "window", "atlas:preferences-changed"] in result["added"]
    assert ["add", "window", "atlas:interface-language-changed"] in result["added"]
    assert ["add", "region-project-overlay", "click"] in result["added"]
    assert ["add", "region-project-overlay", "dblclick"] in result["added"]
    assert ["add", "region-project-overlay", "keydown"] in result["added"]
    # click selects a hotspot; double-click or Enter opens it.
    assert len(result["added"]) == 33
    assert result["removed"] == [
        ["remove", row[1], row[2]] for row in reversed(result["added"])
    ]
    assert result["drag"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_regional_route_validation_and_projection_remain_deterministic():
    result = _run("""
      const controller = regional.create({document: {}, state: {}});
      const project = {bounds: [0, 20, 160, 200]};
      return {
        valid: controller.validRouteDraft([[179, 10], [-179, 11]]),
        invalid: controller.validRouteDraft([[179], ['bad', 11]]),
        centre: controller.point(project, 180, 10),
        seam: controller.point(project, -179, 10),
      };
    """)
    assert result["valid"] is True
    assert result["invalid"] is False
    assert result["centre"] == {"x": 500, "y": 250}
    assert result["seam"] is not None
    assert 0 <= result["seam"]["x"] <= 1000


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('campaign', 'regionalProjectsDomain', [
        ('activeRegionalProject', 'active', []),
        ('loadRegionalProjects', 'load', [{'force': True, 'persist': False}]),
        ('createRegionalProjectFromLens', 'createFromLens', []),
        ('setupRegionalProjects', 'init', []),
    ])


def test_regional_module_owns_routes_drafts_and_authoring_actions():
    source = (WEB / "regional-projects.js").read_text(encoding="utf-8")
    assert "cartovox.regionalProjectDraft." in source
    assert "cartovox.regionalRouteDraft." in source
    assert "/regional-projects" in source
    for action in ("create", "update", "delete", "save_pin", "delete_pin",
                   "save_route", "delete_route", "refresh_inherited_features"):
        assert f"action: '{action}'" in source


def test_saved_map_tree_keeps_nested_orphaned_and_cyclic_maps_reachable():
    result = _run("""
      return regional.projectTree([
        {id:'town', parent_project_id:'country'}, {id:'country'},
        {id:'orphan',parent_project_id:'gone'},
        {id:'a',parent_project_id:'b'}, {id:'b',parent_project_id:'a'}
      ]).map(row => [row.project.id,row.depth,row.orphan]);
    """)
    assert result == [['country',0,False],['town',1,False],['orphan',0,True],['a',0,False],['b',1,False]]


def test_late_child_map_commands_do_not_install_data_in_another_world():
    result = _run("""
      let resolve;
      const state = {activeWorldId:'first',regionalProjectData:{worldId:'second',projects:[]}};
      const controller = regional.create({state, fetch: () => new Promise(done => {resolve=done;})});
      const pending = controller.command({action:'activate',project_id:'old'}, {render:false});
      state.activeWorldId='second';
      resolve({ok:true,json:async()=>({projects:[{id:'old'}],active_id:'old'})});
      return pending.then(() => state.regionalProjectData);
    """)
    assert result == {'worldId':'second','projects':[]}


def test_late_child_map_reads_do_not_clear_or_replace_another_world():
    result = _run("""
      let resolve;
      const state = {activeWorldId:'first'};
      const document = {getElementById:()=>({classList:{toggle(){}}})};
      const controller = regional.create({document,state, fetch:()=>new Promise(done=>{resolve=done;})});
      const pending = controller.load();
      state.activeWorldId='second';
      state.regionalProjectData={worldId:'second',projects:[]};
      resolve({ok:false,json:async()=>({error:'First world read failed'})});
      return pending.then(()=>state.regionalProjectData);
    """)
    assert result == {'worldId':'second','projects':[]}


def test_busy_notices_are_titled_records_not_bare_strings():
    # The work tracker (interaction-state.js track) reads notice.title and
    # notice.detail; a bare string there showed the generic "Still working".
    offenders = [f"{path.name}:{source[:match.start()].count(chr(10)) + 1}"
                 for path in sorted(WEB.glob("*.js"))
                 for source in [path.read_text(encoding="utf-8")]
                 for match in re.finditer(r"\bnotice:\s*[`'\"]", source)]
    assert offenders == []
