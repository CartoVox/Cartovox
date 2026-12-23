"""Behavior-preserving frontend Chronicle domain extraction."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
from source_helpers import english_markup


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
    # stop, pin kind, add pin, pin list and the tracer's close (eight); and
    # the three contexts: the panel switch (click and arrow keys), Edit this
    # era, Continue editing, the Event and Era switch, the two editors'
    # unsaved-change watchers, and the editor's Accept and Delete (ten). The
    # Escape listener is on the document, which this fake does not offer.
    # Dated map changes add a button, change handler and remove handler.
    # The animation disclosure adds one owned toggle listener to this harness.
    # Calendar and visual event views own five listeners.
    # Event connections own click, place selection and Escape listeners.
    # The Design calendars button adds one (the calendar designer).
    # Undo and Redo add one click listener each; the participant picker one.
    # Ordering the era's events by drag (start, over, drop, end) and by the
    # keyboard adds five. The drafted history's Keep and Start from a blank
    # page add one each. Map markers own a click and a keyboard listener.
    # Print player chronicle adds one click listener, and Read again on a
    # stalled read one more. The optional event browser draws when its
    # disclosure opens: one toggle listener (PERF12). The lore wiki download
    # adds one click listener (FK-11).
    # The multi-track selection adds a jump to the chosen year.
    # The out-of-date note opens Run history: one click listener.
    # A two-sided disc's Front and Back own one click listener.
    # The seven year fields (event, era, compared year and growth) each write a
    # typed year back in the world's calendar.
    assert len(result["added"]) == 90
    assert result["removed"].count(["clear", 47]) == 1
    assert sorted(row[1:] for row in result["removed"] if row[0] == "remove") == sorted(
        row[1:] for row in result["added"]
    )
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


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('history', 'chronicleDomain', [
        ('loadHistoricalMap', 'load', [{'force': True, 'persist': False}]),
        ('stopChroniclePlayback', 'stopPlayback', []),
        ('setupChronicle', 'init', []),
    ])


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


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_every_event_says_where_it_came_from_in_one_set_of_words():
    result = _run_chronicle("""
        const words = status => chronicle.provenance({id: 'event_1', canon_status: status});
        return {
          run: words('living_history'),
          yours: words('author_canon'),
          unstated: words(undefined),
          editedRun: chronicle.provenance({id: 'lh_y40-war', canon_status: 'author_canon'}),
          lore: words('generated_suggestion'),
          measured: words('measured_foundation'),
          proposal: words('generated_proposal'),
          notes: {
            run: chronicle.provenanceNote({canon_status: 'living_history'}),
            editedRun: chronicle.provenanceNote({id: 'lh_y40-war', canon_status: 'author_canon'}),
            proposal: chronicle.provenanceNote({canon_status: 'generated_proposal'}),
            fresh: chronicle.provenanceNote(null),
          },
          contexts: chronicle.CONTEXTS,
        };
    """)
    assert result["run"] == {"kind": "run", "label": "From your history run"}
    assert result["yours"]["label"] == result["unstated"]["label"] == "Your event"
    # An edited run event is the author's, and the editor says what it was.
    assert result["editedRun"]["label"] == "Your event"
    assert result["editedRun"]["fromRun"] is True
    assert result["lore"]["label"] == result["measured"]["label"] == "From the lore"
    assert result["proposal"]["label"] == "From the lore · not yet accepted"
    assert result["notes"]["run"].startswith("From your history run.")
    assert "reruns keep it" in result["notes"]["run"]
    assert result["notes"]["editedRun"].startswith("Your event, edited from a run")
    assert "not in the history until accepted" in result["notes"]["proposal"]
    assert result["notes"]["fresh"] == "A new event of your own."
    # Read is first: it is the context the Chronicle opens on.
    assert result["contexts"] == ["read", "edit", "run"]


def test_the_chronicle_panel_reads_first_and_editing_controls_live_in_edit():
    """Read holds the year's events and the tracer and no editing control;
    the editors and branch management are in Edit; the run is in Run history.
    Every control kept its id when it moved."""
    import re

    index = english_markup((WEB / "index.html").read_text(encoding="utf-8"))
    start = index.index('<aside id="chronicle-panel"')
    panel = index[start:index.index("</aside>", start)]

    def section(name):
        begin = panel.index(f'<section id="chronicle-{name}" class="chronicle-context')
        ends = [panel.find(f'<section id="chronicle-{other}" class="chronicle-context', begin + 1)
                for other in ("read", "edit", "run")]
        ends = [end for end in ends if end > begin] + [panel.index('<p id="chronicle-status"')]
        return panel[begin:min(ends)]

    read, edit, run = section("read"), section("edit"), section("run")
    tabs = panel[panel.index('id="chronicle-context-tabs"'):panel.index('<section id="chronicle-read"')]
    assert re.findall(r'data-chronicle-context="(\w+)"', tabs) == ["read", "edit", "run"]
    assert re.search(r'aria-selected="true"[^>]*>Read</button>', tabs)
    assert ">Run history</button>" in tabs
    for control in ("chronicle-events", "chronicle-why", "chronicle-edit-era"):
        assert f'id="{control}"' in read
    assert "<input" not in read and "<select" not in read and "<textarea" not in read
    for control in ("chronicle-event-title", "chronicle-save-event", "chronicle-era-title",
                    "chronicle-save-era", "chronicle-branch", "chronicle-branch-add",
                    "chronicle-branch-adopt", "chronicle-branch-delete", "chronicle-delete-event",
                    "chronicle-add-era", "chronicle-sync", "chronicle-initialize"):
        assert f'id="{control}"' in edit, control
    for control in ("chronicle-history-run", "chronicle-history-pins", "chronicle-history-health",
                    "chronicle-history-consequences"):
        assert f'id="{control}"' in run, control
    # The run says what it changes before it is pressed.
    assert "Your own edits stay" in run
    assert 'class="chronicle-context hidden"' in edit and 'class="chronicle-context hidden"' in run
    # Each id exists once: moved, never copied.
    for control in re.findall(r'id="(chronicle-[\w-]+)"', panel):
        assert index.count(f'id="{control}"') == 1, control


@pytest.mark.skipif(not NODE, reason='node is required to exercise browser modules')
@pytest.mark.parametrize('failed', [False, True])
def test_late_history_reads_cannot_replace_another_worlds_state(failed):
    result = _run_chronicle("""
      return (async()=>{
        let release;
        const old={worldId:'source',eras:[],kept:'source'};
        const next={worldId:'next',eras:[],kept:'next'};
        const state={activeWorldId:'source',historicalMapData:old};
        const control={classList:{toggle(){},add(){},remove(){}},setAttribute(){}};
        const controller=chronicle.create({state,document:{getElementById:()=>control},
          fetch:()=>new Promise(resolve=>{release=resolve;})});
        const waiting=controller.load({force:true});
        state.activeWorldId='next';state.historicalMapData=next;
        release({ok:FAILED===false,json:async()=>({eras:[],error:'late failure'})});
        const outcome=await waiting.catch(()=>false);
        return {untouched:state.historicalMapData===next,outcome};
      })();
    """.replace('FAILED', 'true' if failed else 'false'))
    assert result == {'untouched': True, 'outcome': False}


@pytest.mark.skipif(not NODE, reason='node is required to exercise browser modules')
def test_chronicle_only_requests_a_backdrop_when_opened_for_the_current_world():
    result = _run_chronicle("""
      return (async () => {
        let open = false;
        let src = '';
        const read = [];
        const images = [];
        const controls = new Map();
        const document = {getElementById(id) {
          if (id === 'chronicle-date-content') return null;
          if (!controls.has(id)) controls.set(id, {
            classList: {
              contains(name) { return id === 'tab-chronicle' && name === 'active' && open; },
              toggle() {}, add() {}, remove() {},
            },
            dataset: {}, setAttribute() {}, removeAttribute() {},
            getAttribute(name) { return name === 'src' ? src : null; },
            closest() { return null; }, querySelectorAll() { return []; },
            set src(url) { src = url; images.push(url); },
          });
          return controls.get(id);
        }};
        const catalogue = id => [
          {id:'style_realms', available:true, layout:'world-map', url:'/' + id + '/styles/realms'},
        ];
        const state = {activeWorldId:'first', mapCatalog:catalogue('first')};
        const controller = chronicle.create({
          state, document, history:{render() {}, load() {}},
          fetch: async url => {
            read.push(url);
            return {ok:true, json:async () => ({eras:[]})};
          },
        });
        await controller.load({force:true});
        const initial = images.slice();
        open = true;
        await controller.load();
        const first = images.slice();
        open = false;
        state.activeWorldId = 'second';
        state.mapCatalog = catalogue('second');
        await controller.load({force:true});
        const hiddenAfterSwitch = images.slice();
        open = true;
        await controller.load();
        return {read, initial, first, hiddenAfterSwitch, images};
      })();
    """)
    assert result == {
        "read": ["/api/worlds/first/historical-map", "/api/worlds/second/historical-map"],
        "initial": [],
        "first": ["/first/styles/realms?caption=0"],
        "hiddenAfterSwitch": ["/first/styles/realms?caption=0"],
        "images": ["/first/styles/realms?caption=0", "/second/styles/realms?caption=0"],
    }


def _run_views(script):
    module = (WEB / "chronicle-views.js").as_posix()
    source = f"const views = require({json.dumps(module)});\n" \
        f"process.stdout.write(JSON.stringify((() => {{ {script} }})()));"
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_map_labels_wrap_whole_and_never_overlap_or_leave_the_sheet():
    """The Chronicle map's titles were cut at 35 characters with "…" and
    drawn over each other; now each wraps whole and takes a free spot."""
    result = _run_views("""
      const title = 'Northofordoy is founded as the seat of Hold of Fenmarrow';
      const points = [
        {x: 500, y: 250, text: title}, {x: 512, y: 252, text: 'Qelzigil is founded as the seat of Thror'},
        {x: 520, y: 246, text: 'Azothkarak is founded'}, {x: 995, y: 250, text: 'Traffic between Taimotu and Onetaiti'},
        {x: 5, y: 3, text: 'The Black Water of Qellun first marks the land'},
      ];
      const placed = views.placeLabels(points, {width: 1000, height: 500});
      return {placed, wrapped: views.wrapLabel(title), markup: views.labelMarkup(placed[0])};
    """)
    placed = [row for row in result["placed"] if row]
    assert len(placed) >= 4
    words = "Northofordoy is founded as the seat of Hold of Fenmarrow"
    assert " ".join(result["wrapped"]) == words and len(result["wrapped"]) <= 3
    assert "…" not in result["markup"] and "<tspan" in result["markup"]
    for row in placed:
        box = row["box"]
        assert box["x0"] >= 0 and box["y0"] >= 0 and box["x1"] <= 1000 and box["y1"] <= 500
    for a in placed:
        for b in placed:
            if a is b:
                continue
            assert not (a["box"]["x0"] < b["box"]["x1"] and b["box"]["x0"] < a["box"]["x1"]
                        and a["box"]["y0"] < b["box"]["y1"] and b["box"]["y0"] < a["box"]["y1"])
    # The label by the sheet's right edge moved to the dot's left.
    edge = next(row for row in placed if row["index"] == 3)
    assert edge["anchor"] == "end"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_crowded_chronicle_titles_use_rendered_widths_and_leaders():
    result = _run_views("""
      const points = [
        'A hearth becomes an early seat', 'The Widewater corridor opens',
        'Westerwood becomes a seat', 'A new town grows beside the river',
        'Work begins at the harbour', 'The northern road reaches its coast',
      ].map((text, i) => ({x: 499 + i % 3, y: 250 + i % 2, radius: 7, text}));
      let appended = false;
      let removed = false;
      const text = {setAttribute() {}, remove() { removed = true; },
                    getComputedTextLength() {return this.textContent.length * 12;},
                    getBBox() {return {width: this.textContent.length * 12 + 2};}};
      const overlay = {appendChild() { appended = true; }, ownerDocument: {
        createElementNS(_, tag) { return tag === 'g' ? {
          setAttribute() {}, appendChild(probe) { if (appended) throw Error('layout thrash'); this.firstChild ||= probe; },
          remove() { removed = true; },
        } : {...text}; },
        defaultView: {getComputedStyle() {return {fontSize: '17px', strokeWidth: '3px'};}},
      }};
      const placed = views.labelMetrics(overlay, points, options => views.placeLabels(points, options));
      return {appended, removed, points, placed, markup: placed.map(row => views.labelMarkup(row))};
    """)
    assert result["appended"] and result["removed"]
    placed = [row for row in result["placed"] if row]
    assert len(placed) == len(result["points"])
    assert any(row["leader"] for row in placed)
    assert any('class="chronicle-event-leader"' in line for line in result["markup"])
    for row in placed:
        box = row["box"]
        assert box["x1"] - box["x0"] == pytest.approx(
            max(map(len, row["lines"])) * 12 + 2 + 7)
        for other in placed:
            if row is other:
                continue
            edge = other["box"]
            assert (box["x1"] <= edge["x0"] or edge["x1"] <= box["x0"]
                    or box["y1"] <= edge["y0"] or edge["y1"] <= box["y0"])
        if row["leader"]:
            x1, y1, x2, y2 = row["leader"]
            point = result["points"][row["index"]]
            assert (x1 - point["x"]) ** 2 + (y1 - point["y"]) ** 2 == pytest.approx(49)
            assert box["x0"] <= x2 <= box["x1"] and box["y0"] <= y2 <= box["y1"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_delayed_map_catalogue_uses_relief_for_the_run_and_keeps_authored_realms_otherwise():
    result = _run_chronicle("""
      return (async () => {
        let src = '';
        const images = [], controls = new Map();
        const document = {getElementById(id) {
          if (id === 'chronicle-date-content') return null;
          if (!controls.has(id)) controls.set(id, {
            classList: {contains: name => id === 'tab-chronicle' && name === 'active',
              toggle() {}, add() {}, remove() {}},
            dataset: {}, setAttribute() {}, removeAttribute() {},
            closest: () => null, querySelectorAll: () => [],
            getAttribute: name => name === 'src' ? src : null,
            set src(url) { src = url; images.push(url); },
          });
          return controls.get(id);
        }};
        let running = true;
        const state = {activeWorldId:'one', mapCatalog:[]};
        const controller = chronicle.create({
          state, document,
          history:{render() {}, load() {}, running: () => running},
          fetch: async () => ({ok:true, json:async () => ({
            base_map_view:'style_realms', active_era_id:'era', realms:[], branches:[],
            eras:[{id:'era', title:'Era', events:[], realms:[]}],
          })}),
        });
        await controller.load();
        state.mapCatalog = [
          {id:'style_realms', available:true, layout:'world-map', url:'/realms'},
          {id:'relief', available:true, layout:'world-map', url:'/relief'},
        ];
        controller.render();
        controller.render();
        running = false;
        controller.render();
        return images;
      })();
    """)
    assert result == ["/relief?caption=0", "/realms?caption=0"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_short_tag_takes_one_line_and_a_number_only_dot_still_keeps_its_ground():
    """UI audit 3.8: the map's dots carry numbers, and only a short title is
    lettered beside one, on a single line; a dot with no text is still
    ground no other label may cover."""
    result = _run_views("""
      const points = [
        {x: 500, y: 250, text: '', radius: 7},
        {x: 516, y: 250, text: 'Market charter', maxChars: 28, maxLines: 1, radius: 7},
        {x: 300, y: 250, text: 'The great fire of the harbour quarter that burned for nine days'},
      ];
      return views.placeLabels(points, {width: 1000, height: 500});
    """)
    empty, short, whole = result
    assert empty is None
    assert short["lines"] == ["Market charter"]
    assert len(whole["lines"]) > 1
    box = short["box"]
    # The unlabelled dot at x=500 (radius 7, plus one) stays uncovered.
    assert box["x1"] <= 492 or box["x0"] >= 508 or box["y1"] <= 242 or box["y0"] >= 258
