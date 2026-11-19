""""You have not tried N of these": the capability tour, promoted.

Two promises are tested here. A tool counts as tried only when the author
clicks it -- never because the tour opened its menu or selected its map for
them -- and what counts as "clicking it" is the usage counter's own name for
the control, so the strip and the Delta usage report cannot disagree about
what was used. The second half of this file proves every name a tour task
gives is a name `AtlasUsage.nameFor` really produces for the control.
"""

import html
import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from world import workflows


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
TASKS = workflows.catalog()["capability_tour"]

pytestmark = pytest.mark.skipif(NODE is None, reason="node is required")


def _node(script):
    result = subprocess.run([NODE, "-e", script], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def _run(script, tasks=None):
    module = (WEB / "untried-tools.js").as_posix()
    source = textwrap.dedent(f"""
        const strip = require({json.dumps(module)});

        function node(id) {{
          const classes = new Set(id === 'untried-tools-list' ? ['hidden'] : []);
          return {{
            id, textContent: '', innerHTML: '', attributes: new Map(),
            classList: {{
              add: name => classes.add(name),
              remove: name => classes.delete(name),
              toggle(name, on) {{ if (on) classes.add(name); else classes.delete(name); }},
              contains: name => classes.has(name),
            }},
            setAttribute(name, value) {{ this.attributes.set(name, String(value)); }},
            getAttribute(name) {{ return this.attributes.get(name) ?? null; }},
            contains: () => false,
          }};
        }}
        const ids = ['untried-tools', 'untried-tools-count', 'untried-tools-toggle',
                     'untried-tools-list', 'untried-tools-items', 'untried-tools-dismiss'];
        const nodes = Object.fromEntries(ids.map(id => [id, node(id)]));
        const listeners = {{}};
        const document = {{
          getElementById: id => nodes[id] || null,
          addEventListener(type, handler) {{ (listeners[type] ||= []).push(handler); }},
        }};
        const records = new Map();
        const storage = {{
          getItem: key => (records.has(key) ? records.get(key) : null),
          setItem: (key, value) => records.set(key, String(value)),
        }};
        const tasks = {json.dumps(tasks if tasks is not None else TASKS)};
        const went = [];
        /* A click on a control the usage counter names `name`. */
        const clickNamed = name => listeners.click.forEach(handler => handler({{
          target: {{ name, closest: () => null }} }}));
        const make = () => strip.create({{
          document, storage, tasks: () => tasks,
          go: id => went.push(id), hasWorld: () => true,
          nameFor: target => target?.name || null,
        }});
        const visible = () => !nodes['untried-tools'].classList.contains('hidden');
        let controller = make().init();
        {script}
    """)
    return _node(source)


def test_the_count_starts_at_every_tool_and_names_them_all():
    out = _run("console.log(JSON.stringify({ visible: visible(), "
               "count: nodes['untried-tools-count'].textContent, "
               "items: (nodes['untried-tools-items'].innerHTML.match("
               "/data-untried-task=/g) || []).length }));")
    assert out["visible"] is True
    assert out["count"] == f"Discover {len(TASKS)} tools"
    assert out["items"] == len(TASKS)


def test_a_click_on_the_named_control_retires_its_task_and_nothing_else():
    out = _run("""
        clickNamed('control:capability-tour-go');      // the tour's own button
        clickNamed('control:btn-map-measure');         // an unrelated tool
        const before = controller.untried().length;
        clickNamed('map:water_security');              // a decision map, chosen
        clickNamed('control:btn-climate-explain');
        console.log(JSON.stringify({ before, after: controller.untried(),
          tried: controller.tried(), count: nodes['untried-tools-count'].textContent,
          stored: JSON.parse(records.get(strip.STORE_KEY)) }));
    """)
    assert out["before"] == len(TASKS)
    assert out["tried"] == ["decision_maps", "explain_climate"]
    assert "decision_maps" not in out["after"]
    assert out["count"] == f"Discover {len(TASKS) - 2} tools"
    assert out["stored"] == {
        "tried": ["decision_maps", "explain_climate"], "dismissed": False,
        # It has been shown floating once, so the next session docks it.
        "floated": True,
        # Every named control used is kept too: it is what folds an
        # explanation under Auto (ui-hints.js reads it via familiarNames).
        "used": ["control:btn-climate-explain", "control:btn-map-measure",
                 "control:capability-tour-go", "map:water_security"]}


def test_used_controls_are_the_one_record_the_hint_layer_reads():
    """A change made from the keyboard is a use; asking a control to explain
    itself (the hint mark) is not; and `familiarNames` reads back exactly
    what was used, surviving a restart."""
    out = _run("""
        listeners.change.forEach(handler => handler({ target: { name: 'control:brief-land' } }));
        const mark = { name: 'control:header-seed-input',
                       closest: selector => selector === '.hint-mark' ? {} : null };
        listeners.click.forEach(handler => handler({ target: mark }));
        clickNamed('control:btn-map-measure');
        controller = make().init();
        const familiar = strip.familiarNames(storage);
        records.set(strip.STORE_KEY, 'not json');
        console.log(JSON.stringify({ used: controller.used(), familiar,
          none: strip.familiarNames(null),
          damaged: strip.familiarNames(storage) }));
    """)
    assert out == {
        "used": ["control:brief-land", "control:btn-map-measure"],
        "familiar": ["control:brief-land", "control:btn-map-measure"],
        "none": [], "damaged": []}


def test_being_sent_to_a_tool_is_not_trying_it():
    """The strip's own list jumps exactly as the tour does; that is a click
    inside the strip, which is never matched against the tasks."""
    out = _run("""
        const item = { closest: s => s === '[data-untried-task]'
          ? { getAttribute: () => 'decision_maps' } : null };
        nodes['untried-tools'].contains = target => target === item;
        listeners.click.forEach(handler => handler({ target: item }));
        console.log(JSON.stringify({ went, tried: controller.tried() }));
    """)
    assert out == {"went": ["decision_maps"], "tried": []}


def test_dismissal_and_progress_survive_a_restart():
    out = _run("""
        clickNamed('control:map-tools-menu');
        controller.dismiss();
        const hiddenNow = !visible();
        nodes['untried-tools'].classList.remove('hidden');
        controller = make().init();
        console.log(JSON.stringify({ hiddenNow, hiddenAfter: !visible(),
          dismissed: controller.isDismissed(), tried: controller.tried() }));
    """)
    assert out == {"hiddenNow": True, "hiddenAfter": True, "dismissed": True,
                   "tried": ["tools_overview"]}


def test_the_line_floats_for_one_session_then_lives_in_help_and_the_palette():
    """1.0 polish item 32: never nagging on every open. The first session
    shows the line over the map; the next leaves the map alone, and the same
    tools are listed in the Help manual and offered to the palette."""
    out = _run("""
        const first = visible();
        controller = make().init();
        for (const id of ['help-untried-tools', 'help-untried-tools-count', 'help-untried-tools-items']) {
          nodes[id] = node(id);
        }
        controller.render();
        const items = (nodes['help-untried-tools-items'].innerHTML.match(/data-untried-task=/g) || []).length;
        const remaining = controller.remaining();
        controller.open(remaining[0].id);
        console.log(JSON.stringify({ first, second: visible(), docked: controller.isDocked(),
          helpHidden: nodes['help-untried-tools'].hidden, items,
          count: nodes['help-untried-tools-count'].textContent,
          remaining: remaining.length, shape: Object.keys(remaining[0]).sort(), went }));
    """)
    assert out["first"] is True
    assert out["second"] is False and out["docked"] is True
    assert out["helpHidden"] is False and out["items"] == len(TASKS)
    assert out["count"] == f"{len(TASKS)} of {len(TASKS)} tools are new to you"
    assert out["remaining"] == len(TASKS)
    assert out["shape"] == ["id", "label", "summary"]
    assert out["went"] == [TASKS[0]["id"]]


def test_a_help_row_goes_to_its_tool_and_the_section_hides_when_all_are_tried():
    names = [task["used_by"][0] for task in TASKS]
    out = _run(f"""
        for (const id of ['help-untried-tools', 'help-untried-tools-count', 'help-untried-tools-items']) {{
          nodes[id] = node(id);
        }}
        const row = {{ getAttribute: () => 'decision_maps' }};
        const target = {{ closest: s => s === '#help-untried-tools [data-untried-task]' ? row : null }};
        listeners.click.forEach(handler => handler({{ target }}));
        for (const name of {json.dumps(names)}) clickNamed(name);
        console.log(JSON.stringify({{ went, hidden: nodes['help-untried-tools'].hidden }}));
    """)
    assert out == {"went": ["decision_maps"], "hidden": True}


def test_the_line_goes_away_when_everything_is_tried():
    names = [task["used_by"][0] for task in TASKS]
    out = _run(f"""
        for (const name of {json.dumps(names)}) clickNamed(name);
        console.log(JSON.stringify({{ visible: visible(),
          untried: controller.untried(), dismissed: controller.isDismissed() }}));
    """)
    assert out == {"visible": False, "untried": [], "dismissed": False}


def test_a_hidden_task_is_not_counted():
    """Essentials hides some controls, and the app hands over only the tasks
    it still offers; the count is of those."""
    out = _run("console.log(JSON.stringify(nodes['untried-tools-count'].textContent));",
               tasks=TASKS[:3])
    assert out == "Discover 3 tools"


# --- the names are the usage counter's names ---------------------------------

def _tag_with(attribute, value=None):
    """The opening tag in index.html carrying ``attribute`` (= ``value``)."""
    if value is None:
        pattern = rf"<(\w+)\b[^>]*\s{re.escape(attribute)}(?=[\s>=])[^>]*>"
    else:
        pattern = (rf"<(\w+)\b[^>]*\s{re.escape(attribute)}="
                   rf"\"{re.escape(value)}\"[^>]*>")
    match = re.search(pattern, INDEX)
    assert match, f"no element in index.html carries {attribute}={value!r}"
    tag = match.group(0)
    attributes = {name: html.unescape(found or "")
                  for name, found in re.findall(
                      r"\s([\w-]+)(?:=\"([^\"]*)\")?", tag[len(match.group(1)) + 1:])}
    return match.group(1).upper(), attributes


def _element_for(name):
    kind, _, value = name.partition(":")
    if name == "control:map-tools-menu":
        # The dock builds the Tools menu at runtime; the author clicks its
        # summary, which has no id, and the count walks up to the menu.
        source = (WEB / "map-dock.js").read_text(encoding="utf-8")
        assert "menu('Tools', 'map-tools-menu')" in source
        assert "make('details', 'map-dock-menu')" in source
        assert "make('summary', 'map-dock-trigger')" in source
        return "SUMMARY", {"class": "map-dock-trigger",
                           "__parent": ["DETAILS", {"id": value}]}
    if kind == "control":
        return _tag_with("id", value)
    if kind == "do":
        return _tag_with(f"data-{value}")
    if kind == "compendium-view":
        return _tag_with("data-view", value)
    if kind == "map":
        # The map library and the layer bar draw every view as this button
        # (web/map-catalog.js), so the name follows from the view id.
        source = (WEB / "map-catalog.js").read_text(encoding="utf-8")
        assert 'data-layer="${escapeHtml(view.id)}"\n' in source
        assert value in workflows.LATE_MAP_VIEWS + workflows.DECISION_MAP_VIEWS
        return "BUTTON", {"data-layer": value, "class": "layer-btn"}
    raise AssertionError(f"{name!r} is not a usage name the strip understands")


def test_every_tour_task_names_a_control_the_usage_counter_names_that_way():
    rows = [(name, *_element_for(name))
            for task in TASKS for name in task["used_by"]]
    usage = (WEB / "usage.js").as_posix()
    produced = _node(textwrap.dedent(f"""
        const usage = require({json.dumps(usage)});
        const rows = {json.dumps(rows)};
        const build = (tag, attributes) => ({{
          nodeType: 1, tagName: tag, id: attributes.id || '',
          parentElement: attributes.__parent ? build(...attributes.__parent) : null,
          getAttribute: key => (key in attributes ? attributes[key] : null),
          hasAttribute: key => key in attributes,
        }});
        console.log(JSON.stringify(rows.map(([name, tag, attributes]) =>
          [name, usage.nameFor(build(tag, attributes))])));
    """))
    assert [name for name, got in produced if name != got] == [], produced


def test_the_strip_lives_in_the_world_workspace_and_loads_before_the_app():
    world = INDEX[INDEX.index('<section id="tab-studio"'):]
    assert 'id="untried-tools"' in world[:world.index('class="map-panel"')]
    scripts = re.findall(r'<script src="([^"]+)"', INDEX)
    assert scripts.index("untried-tools.js") < scripts.index("app.js")
    assert scripts.index("usage.js") < scripts.index("app.js")
