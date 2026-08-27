"""Phase 5 committed-world versus publication-batch product contract."""

from __future__ import annotations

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
STUDIO = (ROOT / "studio.py").read_text(encoding="utf-8")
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
          quick: workflow.actionModel({atlas: false, quick: true}),
          full: workflow.actionModel({atlas: false, quick: false}),
          atlas: workflow.actionModel({atlas: true, quick: false}),
        }));
    """)
    assert result["quick"]["label"] == "Create Quick world"
    assert "63 seconds" in result["quick"]["note"]
    assert "later" in result["quick"]["note"]
    assert result["full"]["label"] == "Create full-resolution world"
    assert result["atlas"]["label"] == "Generate publication atlas"
    assert "Batch operation" in result["atlas"]["note"]


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_non_atlas_purpose_defaults_to_quick_and_atlas_purpose_does_not():
    result = _run_workflow("""
        process.stdout.write(JSON.stringify({
          writing: workflow.defaultsForPurpose({atlas: false}),
          atlas: workflow.defaultsForPurpose({atlas: true}),
        }));
    """)
    assert result == {
        "writing": {"atlas": False, "quick": True},
        "atlas": {"atlas": True, "quick": False},
    }


def test_create_surface_and_candidate_commits_share_the_action_policy():
    assert 'id="create-primary-note"' in INDEX
    assert INDEX.index('src="create-workflow.js"') < INDEX.index('src="app.js"')
    assert "function syncGenerationAction" in APP
    assert ".candidate-generate, #candidate-preview-generate" in APP
    assert "currentGenerationActionModel().label" in APP


def test_quick_world_surfaces_a_saved_world_atlas_action():
    assert 'data-ui-action="create-publication-atlas"' in APP
    assert "does not re-run terrain, climate, rivers, settlements" in APP
    assert "case 'create-publication-atlas'" in APP
    assert "switchTab('atlas')" in APP


def test_studio_prepares_later_atlas_source_without_a_second_simulation():
    assert "prepare_deferred_atlas=not atlas" in STUDIO
    deferred_route = STUDIO.split(
        'path.endswith("/atlas/render-deferred")', 1)[1].split(
            'if path == "/api/scan"', 1)[0]
    assert "render_deferred_atlas" in deferred_route
    assert "build_world(" not in deferred_route
    assert "write_atlas_source(out_dir, hyd, civ, settle, fant)" in OVERRIDE
    assert "available_later" in OVERRIDE

