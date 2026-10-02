"""Behavior-preserving frontend Chronicle domain extraction."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run_chronicle(script):
    module = (WEB / "chronicle.js").as_posix()
    source = textwrap.dedent(f"""
        const chronicle = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_chronicle_lifecycle_registers_once_disposes_and_stops_playback():
    result = _run_chronicle("""
        const changes = [];
        const controls = new Map();
        const control = id => {
          if (!controls.has(id)) controls.set(id, {
            addEventListener(type, handler) {
              changes.push(['add', id, type]);
            },
            removeEventListener(type, handler) {
              changes.push(['remove', id, type]);
            },
            setAttribute() {},
          });
          return controls.get(id);
        };
        const state = {chroniclePlaybackTimer: 47};
        const controller = chronicle.create({
          document: {getElementById: control}, state,
          clearInterval: timer => changes.push(['clear', timer]),
        });
        const first = controller.init();
        const second = controller.init();
        const added = changes.slice();
        controller.dispose();
        controller.dispose();
        return {
          same: first === controller && second === controller,
          lifecycle: ['init', 'render', 'dispose'].every(
            name => typeof controller[name] === 'function'),
          added,
          removed: changes.slice(added.length),
          timer: state.chroniclePlaybackTimer,
        };
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    # 18, plus the reading scale and the compared year (read by year), and
    # the history, its three actions and the history compared with (branches),
    # and the realms' growth: its switch and its two years; and Living
    # History: the empty map's Run button, then the run panel's run, another,
    # stop, pin kind, add pin, pin list and the tracer's close (eight).
    assert len(result["added"]) == 36
    assert result["removed"][0] == ["clear", 47]
    assert result["removed"][1:] == [
        ["remove", row[1], row[2]] for row in reversed(result["added"])
    ]
    assert result["timer"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_chronicle_event_geometry_keeps_points_and_dateline_paths_distinct():
    result = _run_chronicle("""
        // Geometry now goes through the shared annotation renderer, which
        // projects and splits at the seam itself.
        const controller = chronicle.create({
          document: {}, state: {},
          escapeHtml: value => String(value).replaceAll('<', '&lt;'),
        });
        return {
          point: controller.eventGeometry({
            type: 'battle', title: 'Ford <Nine>',
            description: 'Held <here>', colour: '#abc',
            geometry: {type: 'point', coordinates: [18, 9]},
          }),
          line: controller.eventGeometry({
            type: 'migration', title: 'The crossing', colour: '#def',
            geometry: {type: 'line', coordinates: [[170, 0], [175, 1], [-179, 1]]},
          }),
        };
    """)
    assert 'translate(550.00 225.00)' in result["point"]
    assert "Ford &lt;Nine&gt;" in result["point"]
    assert "Held &lt;here&gt;" in result["point"]
    assert 'class="chronicle-event chronicle-migration" style="--event-colour:#def"' in result["line"]
    # The seam ends the run: the point across it is not joined to the crossing.
    assert 'points="972.22,250.00 986.11,247.22"' in result["line"]
    assert result["line"].count("<polyline") == 1


def test_chronicle_loads_after_campaign_and_before_app_with_private_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert index.index('src="campaign.js"') < index.index('src="chronicle.js"')
    assert index.index('src="chronicle.js"') < index.index('src="app.js"')
    assert "const chronicleDomain = window.AtlasChronicle.create({" in app
    for name, owner in (
        ("loadHistoricalMap", "load"),
        ("stopChroniclePlayback", "stopPlayback"),
        ("setupChronicle", "init"),
    ):
        assert f"function {name}" in app
        assert f"chronicleDomain.{owner}" in app


def test_chronicle_module_owns_historical_routes_and_authoring_actions():
    source = (WEB / "chronicle.js").read_text(encoding="utf-8")
    assert "/historical-map" in source
    for action in (
        "initialize", "sync_lore", "add_era", "update_era", "delete_era",
        "set_base_map", "save_event", "delete_event", "accept_proposal",
    ):
        assert f"action: '{action}'" in source
    assert "state.historicalDrawPoints" in source
    assert "state.chroniclePlaybackTimer" in source
