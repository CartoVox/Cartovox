"""Behavior-preserving Lands frontend extraction."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "lands-browser.js").as_posix()
    source = textwrap.dedent(f"""
        const lands = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lands_lifecycle_owns_its_delegated_listener_once():
    result = _run("""
      const changes = [];
      const content = {
        addEventListener(type, handler) {
          changes.push(['add', type]); this.handler = handler;
        },
        removeEventListener(type, handler) {
          changes.push(['remove', type, handler === this.handler]);
        },
      };
      const controller = lands.create({
        document: {}, state: {}, elements: {dossierContent: content},
      });
      const first = controller.init(), second = controller.init();
      controller.dispose(); controller.dispose();
      return {
        same: first === controller && second === controller,
        lifecycle: ['init', 'render', 'dispose'].every(
          name => typeof controller[name] === 'function'),
        changes,
      };
    """)
    assert result == {
        "same": True,
        "lifecycle": True,
        "changes": [["add", "click"], ["remove", "click", True]],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_retry_discards_only_the_failed_collection_cache():
    result = _run("""
      const state = {
        activeWorldId: null,
        landGazetteer: {worldId:'old', available:false},
        activeLandRegionId: 'phys_4',
        landRegionDetails: new Map([['old:phys_4', {detail:{id:'phys_4'}}]]),
        landRegionLoading: new Set(),
      };
      const controller = lands.create({document:{}, state, elements:{}});
      controller.retry();
      return {
        gazetteer: state.landGazetteer,
        activeRegion: state.activeLandRegionId,
        detailCount: state.landRegionDetails.size,
      };
    """)
    assert result == {
        "gazetteer": None,
        "activeRegion": "phys_4",
        "detailCount": 1,
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('compendium-content', 'landsBrowserDomain', [
        ('setupLandsBrowser', 'init', []),
        ('retryLandGazetteer', 'retry', []),
        ('loadLandGazetteer', 'load', ['sample-force']),
        ('loadLandRegionDetail', 'loadRegion', ['sample-regionId']),
        ('openLandRegion', 'openRegion', ['sample-regionId']),
        ('showLandRegionPage', 'showRegionPage', ['sample-regionId']),
        ('renderLandsView', 'render', []),
    ])


def test_lands_module_owns_routes_safe_text_rendering_and_world_guards():
    source = (WEB / "lands-browser.js").read_text(encoding="utf-8")
    assert "/physiography`" in source
    assert "/physiography/${encodeURIComponent(regionId)}`" in source
    assert "state.activeWorldId !== worldId" in source
    assert "node.textContent = String(text)" in source
    assert "elements.dossierContent.replaceChildren(root)" in source
    assert "innerHTML" not in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lands_renames_travel_through_the_lore_editor_path():
    result = _run("""
      const calls = [];
      const controller = lands.create({document: {}, state: {}, elements: {},
        renameRegion: (id, name) => { calls.push([id, name]); return true; }});
      return {hills: controller.landformLabel('hills'),
        other: controller.landformLabel('salt_flat'), calls};
    """)
    assert result == {"hills": "Hills", "other": "Salt flat", "calls": []}
    source = (WEB / "lands-browser.js").read_text(encoding="utf-8")
    assert "createRenameButton(region, t('Rename'))" in source
    assert "createRenameButton(detail, t('Rename this region'))" in source
    assert "await renameRegion(regionId, name)" in source
    assert "innerHTML" not in source

