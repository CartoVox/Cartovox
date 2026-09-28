"""Behavior-preserving Regional Projects frontend extraction."""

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
        getElementById: control,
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
    # cleared, and three for sculpting the refined ground (undo, clear, brush).
    assert len(result["added"]) == 26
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


def test_regional_module_loads_before_app_and_keeps_entrypoint_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert index.index('src="regional-projects.js"') < index.index('src="app.js"')
    assert "const regionalProjectsDomain = window.AtlasRegionalProjects.create({" in app
    for name, owner in (("activeRegionalProject", "active"),
                        ("loadRegionalProjects", "load"),
                        ("createRegionalProjectFromLens", "createFromLens"),
                        ("setupRegionalProjects", "init")):
        assert f"function {name}" in app
        assert f"regionalProjectsDomain.{owner}" in app


def test_regional_module_owns_routes_drafts_and_authoring_actions():
    source = (WEB / "regional-projects.js").read_text(encoding="utf-8")
    assert "cartovox.regionalProjectDraft." in source
    assert "cartovox.regionalRouteDraft." in source
    assert "/regional-projects" in source
    for action in ("create", "update", "delete", "save_pin", "delete_pin",
                   "save_route", "delete_route", "refresh_inherited_features"):
        assert f"action: '{action}'" in source
