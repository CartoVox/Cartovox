"""Behavior-preserving frontend Library domain extraction."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run_library(script):
    module = (WEB / "library.js").as_posix()
    source = textwrap.dedent(f"""
        const library = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_library_lifecycle_is_idempotent_and_disposable():
    result = _run_library("""
        const changes = [];
        function control(id) {
          return {
            id,
            addEventListener(type, handler) { changes.push(['add', id, type]); },
            removeEventListener(type, handler) { changes.push(['remove', id, type]); },
          };
        }
        const controls = {
          'trash-list': control('list'),
          'btn-trash-empty': control('empty'),
          'btn-trash-refresh': control('refresh'),
        };
        const controller = library.create({
          document: {getElementById: id => controls[id] || null},
          state: {}, elements: {}, fetch: () => {},
        });
        const first = controller.init();
        const second = controller.init();
        controller.dispose();
        controller.dispose();
        return {
          sameController: first === controller && second === controller,
          methods: ['init', 'render', 'dispose'].every(
            name => typeof controller[name] === 'function'),
          changes,
        };
    """)
    assert result == {
        "sameController": True,
        "methods": True,
        "changes": [
            ["add", "refresh", "click"],
            ["add", "empty", "click"],
            ["add", "list", "click"],
            ["remove", "refresh", "click"],
            ["remove", "empty", "click"],
            ["remove", "list", "click"],
        ],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_library_render_keeps_identity_status_and_unknown_seed_contracts():
    result = _run_library("""
        const archiveGrid = {
          innerHTML: '', querySelectorAll() { return []; },
        };
        const count = {textContent: ''};
        const quickstart = {hidden: false};
        const controller = library.create({
          document: {getElementById: id => id === 'quickstart-card'
            ? quickstart : null},
          state: {}, elements: {archiveGrid, archiveCount: count},
          figure: (label, value) => `<i>${label}:${value}</i>`,
          value: value => value == null ? '—' : String(value),
          displayUnit: (_kind, value) => `${value} M km²`,
        });
        controller.render([{
          id: 'world_safe', name: '<Safe & Sound>', seed: null,
          project_status: 'committed', active_revision: 'r0001',
          revision_count: 1, stats: {continent_count: 2, total_land_mkm2: 12},
        }]);
        return {
          count: count.textContent,
          quickstartHidden: quickstart.hidden,
          html: archiveGrid.innerHTML,
        };
    """)
    assert result["count"] == 1
    assert result["quickstartHidden"] is True
    assert "&lt;Safe &amp; Sound&gt;" in result["html"]
    assert "Status:Saved" in result["html"]
    assert "Revision:" not in result["html"]
    assert "r0001" not in result["html"]
    assert 'card-sub' not in result["html"]


def test_library_loads_before_app_and_app_keeps_private_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert index.index('src="library.js"') < index.index('src="app.js"')
    assert "const libraryDomain = window.AtlasLibrary.create({" in app
    for name in (
        "loadArchive", "loadTrash", "renderArchiveGrid",
        "migrateLegacyWorld", "toggleFavorite", "deleteArchivedWorld",
    ):
        assert f"function {name}" in app
        assert f"libraryDomain.{name}" in app


def test_library_module_owns_routes_rendering_and_listener_cleanup():
    source = (WEB / "library.js").read_text(encoding="utf-8")
    for route in (
        "'/api/worlds'", "'/api/trash'", "`/api/trash/${action}`",
        "`/api/worlds/${worldId}`",
    ):
        assert route in source
    for promise in (
        "function init()", "function render(worlds)", "function dispose()",
        "removeEventListener('click', handlers.refresh)",
        "removeEventListener('click', handlers.empty)",
        "removeEventListener('click', handlers.list)",
    ):
        assert promise in source
