"""Realms & settlements on a saved world: one control, every door (web/realms-control.js).

A tester wanted to "remove the pre-generated realms and make my own" and
could not find where. The choice is now a row on the world dashboard, a line
at the top of the Sculptor's Realm tool, a line in the Lore editor and two
commands in the palette. These tests hold that every one of them is the same
control -- the same words, the same request -- and that the dashboard row,
the Lore editor and the Sculptor host it rather than carry a copy.
"""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from world.config import SETTING_CHOICES

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def _run(script):
    module = (WEB / "realms-control.js").as_posix()
    source = textwrap.dedent(f"""
        const Realms = require({json.dumps(module)});
        function host(kind) {{
          const node = {{dataset: {{realmsHost: kind}}, hidden: false, innerHTML: '',
            contains: () => false, querySelector: () => null}};
          return node;
        }}
        const hosts = [host('row'), host('panel'), host('lore')];
        const listeners = new Map();
        const document = {{
          querySelectorAll: selector => selector === '[data-realms-host]' ? hosts : [],
          querySelector: () => null,
          addEventListener(name, handler) {{ listeners.set(name, handler); }},
          removeEventListener(name) {{ listeners.delete(name); }},
        }};
        const posts = [];
        const answer = {{}};
        const fetch = async (url, init) => {{
          const body = JSON.parse(init.body);
          posts.push({{url, body}});
          const data = body.preview
            ? {{price: {{starts_at: 'peoples', seconds: 12}}}}
            : {{label: body.clear ? 'Generated realms cleared' : 'Realms & settlements',
                civilisation: 'full', realm_source: body.clear ? 'authored' : 'generated',
                build_realms: true, price: {{starts_at: 'peoples', seconds: 12}}}};
          return {{ok: true, json: async () => data}};
        }};
        function click(action) {{
          return listeners.get('click')({{target: {{closest: () => ({{dataset: {{realmsAction: action}}, disabled: false}})}}}});
        }}
        const tick = () => new Promise(resolve => setTimeout(resolve, 0));
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_the_words_are_the_settings_words():
    """One set of labels: Advanced settings, Create, the dashboard and the palette."""
    module = (WEB / "realms-control.js").read_text(encoding="utf-8")
    for field in ("realm_source", "civilisation"):
        for _value, label in SETTING_CHOICES[field]:
            assert f"'{label}'" in module, label
    assert "'No realm borders'" in module  # build_realms, folded into Realms
    # Create offers the same answers in its one select.
    create = re.search(r'<select id="brief-density">(.*?)</select>', INDEX, re.S).group(1)
    assert '<optgroup label="Only the realms I draw">' in create
    assert 'value="balanced:authored"' in create and 'value="authored:authored"' in create


def test_every_door_is_a_host_of_the_one_control():
    assert 'data-realms-host="lore"' in INDEX
    assert 'id="editor-realm-source" data-realms-host="panel"' in INDEX
    dashboard = (WEB / "world-dashboard.js").read_text(encoding="utf-8")
    assert 'data-realms-host="row"' in dashboard and "context.renderRealms?.()" in dashboard
    assert INDEX.index('src="realms-control.js"') < INDEX.index('src="app.js"')
    # The Lore editor keeps no copy of the request.
    lore = (WEB / "lore-editor.js").read_text(encoding="utf-8")
    assert "/civilisation" not in lore
    command = (WEB / "command-actions.js").read_text(encoding="utf-8")
    for label in ("Realms & settlements for this world", "Clear generated realms"):
        assert f"label: '{label}'" in command
    # The hint shows; the synonyms it used to carry in brackets are search
    # keywords now (user, 2026-10-02: no essays on a palette row).
    found = re.search(r"id: 'act:world-realms'.*?hint: '([^']*)',\s*keywords: '([^']*)'", command, re.S)
    words = (found.group(1) + " " + found.group(2)).lower()
    for word in ("realms", "nations", "kingdoms", "borders", "civilization"):
        assert word in words, word
    editor = (WEB / "editor.js").read_text(encoding="utf-8")
    assert "window.AtlasEditorBridge?.realms?.clear()" in editor
    assert 'id="feature-selection-clear-realms"' in INDEX


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_summary_says_whose_realms_in_words():
    result = _run("""
      const say = setting => Realms.summary({available: true, civilisation: 'full',
        realm_source: 'generated', build_realms: true, ...setting});
      process.stdout.write(JSON.stringify([
        say({counts: {realms: 9}}),
        say({realm_source: 'authored', counts: {realms: 2}}),
        say({realm_source: 'authored', counts: {realms: 1}}),
        say({realm_source: 'authored', counts: {realms: 0}}),
        say({build_realms: false, counts: {realms: 0}}),
        say({civilisation: 'none', counts: {realms: 0}}),
        Realms.realmsOf({build_realms: false, realm_source: 'authored'}),
        Realms.settingsFor('off', 'full', {realm_source: 'authored'}),
        Realms.settingsFor('authored', 'authored'),
      ]));
    """)
    assert result[:6] == [
        "Generated realms · 9 realms",
        "Only the realms you draw · 2 realms",
        "Only the realms you draw · 1 realm",
        "Only the realms you draw · none drawn yet",
        "No realms · realm borders are off",
        "No realms · no peoples, a physical world",
    ]
    assert result[6] == "off"
    assert result[7] == {"civilisation": "full", "realm_source": "authored", "build_realms": False}
    assert result[8] == {"civilisation": "authored", "realm_source": "authored", "build_realms": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_clear_from_any_door_is_one_request_and_every_door_follows_it():
    result = _run("""
      let saved = {available: true, civilisation: 'full', realm_source: 'generated',
        build_realms: true, counts: {realms: 9}};
      let followed = 0;
      const control = Realms.create({document, fetch, worldId: () => 'world_1',
        worldSetting: () => saved, followJob: () => { followed += 1; }}).init();
      control.render();
      const first = hosts.map(node => node.innerHTML);
      (async () => {
        click('clear');
        await tick(); await tick();
        const during = hosts.map(node => node.innerHTML);
        // The rebuild commits: the saved setting agrees, the counts are new.
        saved = {...saved, realm_source: 'authored', counts: {realms: 0}};
        control.render();
        const after = hosts.map(node => node.innerHTML);
        click('change');
        await tick(); await tick();
        control.dispose();
        process.stdout.write(JSON.stringify({first, during, after, posts, followed,
          open: hosts[0].innerHTML, listeners: listeners.size}));
      })();
    """)
    row, panel, lore = result["first"]
    assert "Generated realms · 9 realms" in row and 'data-realms-action="change"' in row
    assert re.search(r'data-realms-action="keep"[^>]*disabled', panel)  # already generated
    assert 'data-realms-action="reveal"' in lore
    assert result["posts"][0] == {"url": "/api/worlds/world_1/civilisation", "body": {"clear": True}}
    assert result["followed"] == 1
    assert all("Rebuilding the peoples" in html for html in result["during"])
    assert all("Only the realms you draw · none drawn yet" in html for html in result["after"])
    assert re.search(r'data-realms-action="clear"[^>]*disabled', result["after"][1])
    # Change opens the form, priced by the world itself.
    assert result["posts"][1]["body"]["preview"] is True
    assert "Rebuilds from the peoples onward, about 12 s" in result["open"]
    assert re.search(r'<p[^>]*data-realms-cost[^>]*data-keep-note', result["open"])
    assert result["listeners"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_roads_line_says_whose_roads_and_sea_lanes():
    """Roads by who made them: drawn (Road tool, blank canvas) or from the
    author's imported map; and sea lanes asked the same three ways as roads."""
    result = _run("""
      const line = (setting) => Realms.roadsLine({available: true, ...setting});
      const counts = {roads_drawn: 3, roads_imported: 12, sea_lanes_drawn: 0,
                      sea_lanes_imported: 4};
      process.stdout.write(JSON.stringify({
        generated: line({build_roads: true, build_sea_lanes: true, counts}),
        own: line({build_roads: false, drawn_roads: true, build_sea_lanes: false,
                   drawn_sea_lanes: true, counts}),
        none: line({build_roads: false, drawn_roads: false, build_sea_lanes: false,
                    drawn_sea_lanes: false, counts: {}}),
        empty: line({build_roads: false, build_sea_lanes: false, counts: {}}),
        lanes: [Realms.lanesOf({build_sea_lanes: true}), Realms.lanesOf({build_sea_lanes: false}),
                Realms.lanesOf({build_sea_lanes: false, drawn_sea_lanes: false}),
                Realms.lanesOf({sea_lanes: 'authored', build_sea_lanes: true})],
        request: Realms.roadsRequest('authored', 'none'),
        labels: Realms.LANES.map(row => [row.value, row.label]),
      }));
    """)
    assert result["generated"] == (
        "Roads: generated · 3 you drew · 12 from your map · sea lanes between ports · "
        "4 from your map")
    assert result["own"] == (
        "Roads: only your own · 3 you drew · 12 from your map · only your own sea lanes · "
        "4 from your map")
    assert result["none"] == "Roads: none · no sea lanes"
    assert result["empty"] == (
        "Roads: only your own · none drawn yet · only your own sea lanes · none yet")
    assert result["lanes"] == ["generated", "authored", "none", "authored"]
    assert result["request"] == {"roads": "authored", "sea_lanes": "none"}
    # The same words as the server's (studio_routes/jobs.LANE_LABELS).
    from studio_routes.jobs import LANE_LABELS
    assert dict(result["labels"]) == LANE_LABELS
