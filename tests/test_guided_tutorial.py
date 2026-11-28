"""The guided tutorials: "Your first world in ten minutes" and three next steps.

A card names one thing to do, outlines the real control it is done with and
moves on when the reader has done it. The rule it lives under is the
project's "onboarding never traps": close at every step, its own path (Skip
step), a guided path (Show me), and a resume from Help and the palette.
These run web/guided-tutorial.js under Node against a small stand-in page.
"""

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
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
MODULE = (WEB / "guided-tutorial.js").as_posix()

pytestmark = pytest.mark.skipif(NODE is None, reason="node is required")


def _run(script):
    source = textwrap.dedent(f"""
        const api = require({json.dumps(MODULE)});

        /* A stand-in page: each element answers to the selectors it is
           registered under, and `closest` matches any of them. */
        const registry = new Map();
        function element(names, extra = {{}}) {{
          const classes = new Set(extra.classes || []);
          const attributes = new Map(Object.entries(extra.attributes || {{}}));
          const listeners = new Map();
          const el = {{
            names, hidden: false, value: extra.value ?? '', open: false, textContent: '',
            dataset: {{}}, scrolled: null, focused: 0, shown: extra.shown ?? true,
            classList: {{
              add: name => classes.add(name), remove: name => classes.delete(name),
              toggle(name, on) {{ if (on) classes.add(name); else classes.delete(name); }},
              contains: name => classes.has(name),
            }},
            setAttribute(name, value) {{ attributes.set(name, String(value)); }},
            getAttribute(name) {{ return attributes.has(name) ? attributes.get(name) : null; }},
            removeAttribute(name) {{ attributes.delete(name); }},
            addEventListener(type, handler) {{
              listeners.set(type, [...(listeners.get(type) || []), handler]);
            }},
            fire(type, event) {{ for (const handler of listeners.get(type) || []) handler(event); }},
            closest(selector) {{
              if (/\\.hidden|\\[hidden\\]|aria-hidden/.test(selector)) return null;
              return selector.split(',').map(part => part.trim()).some(part => names.includes(part)) ? el : null;
            }},
            contains: () => false,
            getClientRects: () => (el.shown ? [{{}}] : []),
            getBoundingClientRect: () => ({{ left: 0, top: 0, right: 100, bottom: 40, width: el.shown ? 100 : 0, height: el.shown ? 40 : 0 }}),
            scrollIntoView(options) {{ el.scrolled = options; }},
            focus() {{ el.focused += 1; }},
            click() {{ el.clicked = (el.clicked || 0) + 1; }},
            querySelectorAll: () => [],
            parentElement: null,
          }};
          for (const name of names) registry.set(name, el);
          return el;
        }}
        const docListeners = new Map();
        const root = {{ attributes: new Map(), getAttribute(name) {{ return this.attributes.get(name) ?? null; }} }};
        const document = {{
          documentElement: root,
          getElementById: id => registry.get('#' + id) || null,
          querySelector: selector => registry.get(selector) || null,
          addEventListener(type, handler) {{
            docListeners.set(type, [...(docListeners.get(type) || []), handler]);
          }},
          fire(type, event) {{ for (const handler of docListeners.get(type) || []) handler(event); }},
        }};
        const ids = ['guided-tutorial', 'guided-tutorial-name', 'guided-tutorial-progress',
                     'guided-tutorial-title', 'guided-tutorial-text', 'guided-tutorial-status',
                     'guided-tutorial-paths', 'guided-tutorial-back', 'guided-tutorial-show',
                     'guided-tutorial-skip', 'guided-tutorial-done'];
        const card = Object.fromEntries(ids.map(id => [id, element(['#' + id])]));
        card['guided-tutorial'].classList.add('hidden');
        const store = new Map();
        const storage = {{
          getItem: key => (store.has(key) ? store.get(key) : null),
          setItem: (key, value) => store.set(key, String(value)),
          removeItem: key => store.delete(key),
        }};
        const state = {{ activeWorldId: null, savedWorlds: [], activeLayer: 'relief' }};
        const visited = [];
        const tutorial = api.create({{
          document, window: {{}}, storage, state: () => state,
          go: tab => visited.push(tab),
          setTimeout: callback => callback(),
          setInterval: () => 1, clearInterval: () => {{}},
        }});
        const out = {{}};
        {script}
        console.log(JSON.stringify(out));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def _tutorials():
    return _run("""
      out.tutorials = api.TUTORIALS.map(row => ({ id: row.id, name: row.name,
        spotlight: Boolean(row.spotlight), focus: row.focus || null, tool: Boolean(row.opener),
        steps: row.steps.map(step => ({ id: step.id, title: step.title, text: step.text })) }));
      out.next = api.NEXT_STEPS;
    """)


def test_the_first_world_walks_the_nine_things_a_newcomer_does_first():
    data = _tutorials()
    first = data["tutorials"][0]
    assert first["id"] == "first-world"
    assert first["name"] == "Your first world in ten minutes"
    assert [step["id"] for step in first["steps"]] == [
        "describe", "candidate", "sketch", "view", "place", "sculpt", "town", "write", "export"]


def test_three_short_next_steps_follow_it():
    data = _tutorials()
    assert data["next"] == ["game-master", "novelist", "map-maker"]
    rest = {row["id"]: row for row in data["tutorials"][1:] if not row["spotlight"]}
    assert set(rest) == set(data["next"])
    for row in rest.values():
        assert 4 <= len(row["steps"]) <= 6, row["id"]
    assert [step["id"] for step in rest["game-master"]["steps"]] == [
        "campaign", "calendar", "today", "combat", "sheet"]
    assert [step["id"] for step in rest["novelist"]["steps"]] == [
        "book", "chapter", "corkboard", "book-map", "export"]
    assert [step["id"] for step in rest["map-maker"]["steps"]] == [
        "studio", "recipe", "furniture", "large-map", "cmyk"]


@pytest.mark.parametrize("language", ["de", "fr", "es", "pt", "pl"])
def test_every_word_on_the_card_is_translated(language):
    messages = json.loads((WEB / "locales" / f"{language}.json").read_text(encoding="utf-8"))["messages"]
    data = _tutorials()
    words = {"Step {number} of {count}", "Done: {step}", "Your first world is made",
             "Skip step", "Close tutorial", "Resume the tutorial", "Guided tutorials",
             "New here? Your first world in ten minutes",
             "Waiting for initiative or a turn on the tabletop…"}
    for row in data["tutorials"]:
        words.add(row["name"])
        for step in row["steps"]:
            words.update((step["title"], step["text"]))
    missing = sorted(word for word in words if word not in messages)
    assert missing == []


def test_a_step_waits_for_the_reader_and_moves_on_when_it_is_done():
    out = _run("""
      const brief = element(['#brief-thesis'], { value: '' });
      tutorial.start('first-world');
      out.open = !card['guided-tutorial'].classList.contains('hidden');
      out.outlined = brief.classList.contains('tutorial-target');
      out.title = card['guided-tutorial-title'].textContent;
      tutorial.tick();
      out.still = tutorial.current().step;
      brief.value = 'a cold northern sea';
      tutorial.tick();
      out.next = tutorial.current().step;
      out.status = card['guided-tutorial-status'].textContent;
      out.saved = JSON.parse(storage.getItem(api.PROGRESS_KEY));
      out.unoutlined = !brief.classList.contains('tutorial-target');
    """)
    assert out["open"] and out["outlined"]
    assert out["title"] == "Describe a world"
    assert out["still"] == "describe"
    assert out["next"] == "candidate"
    assert out["status"] == "Done: Describe a world"
    assert out["saved"] == {"tutorial": "first-world", "step": 1}
    assert out["unoutlined"]


def test_closing_keeps_the_place_and_resume_comes_back_to_it():
    out = _run("""
      tutorial.start('first-world', 4);
      tutorial.close();
      out.hidden = card['guided-tutorial'].classList.contains('hidden');
      out.saved = api.readProgress(storage);
      const again = api.create({ document, window: {}, storage, state: () => state,
        setTimeout: callback => callback(), setInterval: () => 1, clearInterval: () => {} });
      again.resume();
      out.resumed = again.current();
    """)
    assert out["hidden"]
    assert out["saved"] == {"tutorial": "first-world", "step": 4}
    assert out["resumed"]["tutorial"] == "first-world" and out["resumed"]["index"] == 4


def test_skip_and_back_never_trap_and_the_end_offers_the_next_steps():
    out = _run("""
      tutorial.start('map-maker');
      tutorial.back();
      out.first = tutorial.current().index;
      out.backDisabled = card['guided-tutorial-back'].disabled;
      for (let i = 0; i < 5; i += 1) tutorial.skip();
      out.finished = tutorial.current().finished;
      out.paths = !card['guided-tutorial-paths'].classList.contains('hidden');
      out.done = !card['guided-tutorial-done'].classList.contains('hidden');
      out.show = card['guided-tutorial-show'].classList.contains('hidden');
      out.saved = storage.getItem(api.PROGRESS_KEY);
    """)
    assert out["first"] == 0 and out["backDisabled"]
    assert out["finished"] and out["paths"] and out["done"] and out["show"]
    # Finished means nothing left to resume.
    assert out["saved"] is None


def test_a_step_that_needs_a_world_says_so_and_show_me_goes_to_the_library():
    out = _run("""
      tutorial.start('first-world', 3);
      out.text = card['guided-tutorial-text'].textContent;
      tutorial.showMe();
      out.visited = [...visited];
      state.activeWorldId = 'w1';
      const bar = element(['#layer-bar']);
      tutorial.render();
      tutorial.showMe();
      out.after = visited;
      out.scrolled = bar.scrolled;
    """)
    assert out["text"].startswith("Open a world first")
    assert out["visited"] == ["archive"]
    assert out["after"] == ["archive", "studio"]
    assert out["scrolled"]["behavior"] == "smooth"


def test_show_me_does_not_animate_the_scroll_when_motion_is_reduced():
    out = _run("""
      root.attributes.set('data-motion', 'reduced');
      element(['#brief-thesis']);
      tutorial.start('first-world');
      tutorial.showMe();
      out.scrolled = registry.get('#brief-thesis').scrolled;
    """)
    assert out["scrolled"]["behavior"] == "auto"


def test_show_me_unfolds_a_menu_and_the_step_folds_it_back_unless_it_was_used():
    out = _run("""
      state.activeWorldId = 'w1';
      const menu = element(['#write-book-menu'], { attributes: {} });
      menu.tagName = 'DETAILS';
      const outline = element(['#manuscript-outline-toggle']);
      outline.parentElement = menu;
      menu.contains = target => target === outline;
      tutorial.start('novelist', 2);
      tutorial.showMe();
      out.opened = menu.open;
      tutorial.skip();
      out.foldedBack = menu.open;
      tutorial.back();
      tutorial.showMe();
      document.fire('click', { target: outline });
      tutorial.skip();
      out.kept = menu.open;
    """)
    assert out["opened"] is True
    assert out["foldedBack"] is False
    # The reader used it, so it is theirs to close.
    assert out["kept"] is True


def test_show_me_shows_what_essentials_holds_back_and_puts_it_back_after():
    out = _run("""
      state.activeWorldId = 'w1';
      const app = element(['#app']);
      app.dataset.surface = 'essentials';
      const tool = element(['#btn-open-render', '[data-depth-scope]', '[data-depth-scope="tools"]'],
                           { attributes: { 'data-depth-scope': 'tools' } });
      const more = element(['[data-depth-more="tools"]']);
      more.click = () => {
        app.dataset.depthOpen = app.dataset.depthOpen ? '' : 'tools';
        document.fire('click', { target: more });
      };
      tutorial.start('map-maker', 0);
      tutorial.showMe();
      out.shown = app.dataset.depthOpen;
      // The card's own press of More is not the reader's click.
      out.counted = tutorial.probe().clicked('[data-depth-more="tools"]');
      tutorial.skip();
      out.heldAgain = app.dataset.depthOpen;

      tutorial.back();
      tutorial.showMe();
      document.fire('click', { target: tool });
      tutorial.skip();
      out.keptForUse = app.dataset.depthOpen;

      // A control Essentials hides outright, with no More entry.
      app.dataset.depthOpen = '';
      const hidden = '[data-depth="advanced"]:not([data-depth-scope])';
      const picker = element(['#render-recipe', hidden], { attributes: { 'data-depth': 'advanced' } });
      tutorial.showMe();
      out.unmarked = picker.getAttribute('data-depth');
      tutorial.close();
      out.marked = picker.getAttribute('data-depth');
    """)
    assert out["shown"] == "tools"
    assert out["counted"] is False
    assert out["heldAgain"] == ""
    assert out["keptForUse"] == "tools"
    assert out["unmarked"] is None
    assert out["marked"] == "advanced"


def test_the_combat_step_waits_for_a_fight_to_start_on_the_tabletop():
    out = _run("""
      state.activeWorldId = 'w1';
      const buses = [];
      class Channel {
        constructor(name) { this.name = name; this.closed = false; buses.push(this); }
        close() { this.closed = true; }
      }
      const frame = element(['#tabletop-frame']);
      frame.contentWindow = { location: { search: '?scene=&channel=' } };
      const tabletop = element(['#tab-tabletop']);
      const runner = api.create({ document, window: {}, storage, state: () => state,
        BroadcastChannel: Channel, go: () => {},
        setTimeout: callback => callback(), setInterval: () => 1, clearInterval: () => {} });
      runner.start('game-master', 3);
      runner.tick();
      out.beforeScene = buses.length;
      // A scene opens: the table writes its channel into its address.
      frame.contentWindow.location.search = '?scene=s&channel=' + 'a'.repeat(32);
      tabletop.classList.add('active');
      runner.tick();
      out.name = buses[0]?.name;
      out.waiting = card['guided-tutorial-status'].textContent;
      buses[0].onmessage({ data: { scene: 's', action: 'move', round: 0 } });
      out.afterMove = runner.current().step;
      buses[0].onmessage({ data: { scene: 's', action: 'initiative', round: 0 } });
      out.afterRoll = runner.current().step;
      out.closed = buses[0].closed;
    """)
    assert out["beforeScene"] == 0
    assert out["name"] == "cartovox-tabletop-" + "a" * 32
    assert out["waiting"] == "Waiting for initiative or a turn on the tabletop…"
    assert out["afterMove"] == "combat"
    assert out["afterRoll"] == "sheet"
    # The next step no longer listens.
    assert out["closed"] is True


def test_the_tabletop_tells_its_channel_what_it_just_saved():
    source = (WEB / "tabletop.js").read_text(encoding="utf-8")
    assert "displayBus?.postMessage({...target, action, round: data.state.round || 0, ...extra})" in source
    assert "announceDisplay(command.action)" in source
    for action in ("'initiative'", "'turn'"):
        assert f"{{action: {action}" in source


def test_clicks_on_the_steps_own_controls_finish_it():
    out = _run("""
      state.activeWorldId = 'w1';
      tutorial.start('game-master', 4);
      const sheet = element(['#campaign-session-sheet']);
      document.fire('click', { target: sheet });
      out.finished = tutorial.current().finished;
    """)
    assert out["finished"]


def test_the_sculpt_step_waits_for_a_real_rebuild_after_a_real_edit():
    out = _run("""
      state.activeWorldId = 'w1';
      const win = { mapEditor: { pendingEdits: { elevation_nudges: [] } } };
      const runner = api.create({ document, window: win, storage, state: () => state,
        setTimeout: callback => callback(), setInterval: () => 1, clearInterval: () => {} });
      runner.start('first-world', 5);
      state.isGenerating = true;
      runner.tick();
      out.notYet = runner.current().step;
      state.isGenerating = false;
      win.mapEditor.pendingEdits.elevation_nudges.push({});
      runner.tick();
      state.isGenerating = true;
      runner.tick();
      out.waiting = card['guided-tutorial-status'].textContent;
      state.isGenerating = false;
      win.mapEditor.pendingEdits.elevation_nudges.length = 0;
      runner.tick();
      out.after = runner.current().step;
    """)
    assert out["notYet"] == "sculpt"
    assert out["waiting"] == "Rebuilding the area around your edit…"
    assert out["after"] == "town"


def test_two_lines_and_a_link_is_what_the_writing_step_asks_for():
    out = _run("""
      out.rows = [
        api.hasTwoLinesAndLink('One line with [[Aearil]]'),
        api.hasTwoLinesAndLink('Two lines\\nbut no link'),
        api.hasTwoLinesAndLink('The road to [[Aearil]] was long.\\nIt rained.'),
      ];
    """)
    assert out["rows"] == [False, False, True]


def test_it_loads_on_demand_and_never_with_the_library():
    tag = re.search(r'<script src="guided-tutorial\.js"[^>]*>', INDEX).group(0)
    assert 'type="application/x-cartovox-workspace"' in tag
    assert 'data-workspace-asset="tutorial"' in tag
    help_source = (WEB / "app-help.js").read_text(encoding="utf-8")
    assert "workspaceAssets.ensure('tutorial')" in help_source


def test_the_card_has_a_close_its_own_path_and_a_guided_path():
    card = INDEX[INDEX.index('<aside id="guided-tutorial"'):]
    card = card[:card.index("</aside>")]
    assert 'data-panel-close' in card and 'aria-label="Close tutorial"' in card
    for control in ("guided-tutorial-skip", "guided-tutorial-show", "guided-tutorial-back"):
        assert f'id="{control}"' in card
    # Never modal: nothing behind it is blocked.
    assert 'aria-modal' not in card and 'role="dialog"' not in card


def test_help_the_welcome_the_palette_and_the_menu_all_offer_it():
    starts = set(re.findall(r'data-start-tutorial="([a-z-]+)"', INDEX))
    data = _tutorials()
    # The focus tours start from one control, "focus", for the focus put first.
    hands_on = {row["id"] for row in data["tutorials"] if not row["spotlight"]}
    tools = {row["id"] for row in data["tutorials"] if row["tool"]}
    assert len(tools) == 8
    assert hands_on | tools | {"resume", "focus"} == starts
    assert re.search(r'data-resume-tutorial[^>]*hidden', INDEX)
    welcome = INDEX[INDEX.index('id="title-welcome"'):]
    welcome = welcome[:welcome.index("</aside>")]
    assert 'data-start-tutorial="first-world"' in welcome
    command = (WEB / "command-actions.js").read_text(encoding="utf-8")
    for action in ("act:tutorial", "act:tutorial-resume", "act:tutorial-gm",
                   "act:tutorial-novelist", "act:tutorial-maps"):
        assert f"id: '{action}'" in command
    menu = (ROOT / "desktop" / "app_menu.py").read_text(encoding="utf-8")
    assert '"page:act:tutorial"' in menu and '"page:act:tutorial-resume"' in menu



# --- the focus tours ---------------------------------------------------------
# A minute's walk for the workspace focus put first: it shows each place
# itself, Next goes on, Skip leaves, and nothing is kept to resume.

FOCUS_CARD = """
  for (const id of ['guided-tutorial-next', 'guided-tutorial-end', 'guided-tutorial-example',
                    'guided-tutorial-note']) card[id] = element(['#' + id]);
  card['guided-tutorial-example'].classList.add('hidden');
  for (const id of ['guided-tutorial-next', 'guided-tutorial-end']) card[id].classList.add('hidden');
"""


def test_every_focus_but_everything_has_a_tour_of_three_or_four_steps():
    data = _tutorials()
    tours = {row["focus"]: row for row in data["tutorials"] if row["focus"]}
    assert set(tours) == {"novelist", "gm", "cartographer", "worldbuilder"}
    for row in tours.values():
        assert 3 <= len(row["steps"]) <= 4, row["id"]
    out = _run("""
      out.ids = ['everything', 'novelist', 'gm', 'cartographer', 'worldbuilder', 'nonsense']
        .map(focus => api.focusTour(focus));
    """)
    assert out["ids"] == [None, "focus-novelist", "focus-gm", "focus-cartographer",
                          "focus-worldbuilder", None]
    # A focus tour shows the places in the order the work goes there.
    assert [step["id"] for step in tours["novelist"]["steps"]] == [
        "place-page", "manuscript", "link", "checks"]
    assert [step["id"] for step in tours["gm"]["steps"]] == ["starter", "tabletop", "props"]
    assert [step["id"] for step in tours["cartographer"]["steps"]] == [
        "look", "ramps", "vectors", "export"]
    assert [step["id"] for step in tours["worldbuilder"]["steps"]] == [
        "inspect", "cataclysm", "studios", "search"]


def test_a_focus_tour_shows_each_place_itself_and_next_back_and_skip_never_trap():
    out = _run(FOCUS_CARD + """
      state.activeWorldId = 'w1';
      element(['#campaign-starters [data-campaign-starter]']);
      tutorial.start('focus-gm');
      out.first = [...visited];
      out.outlined = registry.get('#campaign-starters [data-campaign-starter]').classList.contains('tutorial-target');
      out.show = card['guided-tutorial-show'].classList.contains('hidden');
      out.skipStep = card['guided-tutorial-skip'].classList.contains('hidden');
      out.next = !card['guided-tutorial-next'].classList.contains('hidden');
      out.end = !card['guided-tutorial-end'].classList.contains('hidden');
      out.note = card['guided-tutorial-note'].textContent;
      tutorial.tick();
      out.stillFirst = tutorial.current().index;
      card['guided-tutorial'].fire('click', { target: card['guided-tutorial-next'] });
      out.second = tutorial.current().step;
      card['guided-tutorial'].fire('click', { target: card['guided-tutorial-back'] });
      out.backTo = tutorial.current().step;
      card['guided-tutorial'].fire('click', { target: card['guided-tutorial-next'] });
      card['guided-tutorial'].fire('click', { target: card['guided-tutorial-next'] });
      out.third = [...visited];
      card['guided-tutorial'].fire('click', { target: card['guided-tutorial-next'] });
      out.finished = tutorial.current().finished;
      out.title = card['guided-tutorial-title'].textContent;
      out.saved = storage.getItem(api.PROGRESS_KEY);
      tutorial.start('focus-gm');
      card['guided-tutorial'].fire('click', { target: card['guided-tutorial-end'] });
      out.closed = card['guided-tutorial'].classList.contains('hidden');
    """)
    assert out["first"] == ["campaign"] and out["outlined"]
    assert out["show"] and out["skipStep"] and out["next"] and out["end"]
    assert out["note"].startswith("About a minute")
    # Nothing is ever done by itself: only Next moves it on.
    assert out["stillFirst"] == 0
    assert out["second"] == "tabletop" and out["backTo"] == "starter"
    assert out["third"][-1] == "studio"
    assert out["finished"] and out["title"] == "That was the minute"
    # A minute's tour starts again from its start; nothing is kept.
    assert out["saved"] is None
    assert out["closed"]


def test_a_focus_tour_step_without_a_world_offers_one_and_goes_on_when_it_opens():
    out = _run(FOCUS_CARD + """
      // No world saved: nothing to go to, so Build the example world is the
      // way on and Go to my worlds stands down.
      tutorial.start('focus-novelist');
      out.noneHidden = card['guided-tutorial-show'].classList.contains('hidden');
      tutorial.close?.();
      state.savedWorlds = [{ id: 'w1', name: 'Saved' }];
      tutorial.start('focus-novelist');
      out.visited = [...visited];
      out.text = card['guided-tutorial-text'].textContent;
      out.show = card['guided-tutorial-show'].textContent;
      out.showHidden = card['guided-tutorial-show'].classList.contains('hidden');
      out.example = !card['guided-tutorial-example'].classList.contains('hidden');
      card['guided-tutorial'].fire('click', { target: card['guided-tutorial-show'] });
      out.asked = [...visited];
      state.activeWorldId = 'w1';
      tutorial.tick();
      out.opened = [...visited];
      out.exampleAfter = card['guided-tutorial-example'].classList.contains('hidden');
    """)
    assert out["noneHidden"] and out["visited"] == []
    assert out["text"].startswith("This step shows a place in a world")
    assert out["show"] == "Go to my worlds" and not out["showHidden"] and out["example"]
    assert out["asked"] == ["archive"]
    assert out["opened"] == ["archive", "dossier"] and out["exampleAfter"]


def test_the_welcome_offers_the_focus_tour_once_and_help_and_the_palette_start_it():
    welcome = INDEX[INDEX.index('id="title-welcome"'):]
    welcome = welcome[:welcome.index("</aside>")]
    assert re.search(r'id="tour-focus-tour"[^>]*hidden[^>]*data-start-tutorial="focus"', welcome)
    manual = INDEX[INDEX.index('class="manual-tutorials"'):]
    assert re.search(r'data-start-tutorial="focus" data-focus-tour hidden', manual)
    command = (WEB / "command-actions.js").read_text(encoding="utf-8")
    assert "id: 'act:focus-tour'" in command and "label: 'Tour for my focus'" in command
    tour = (WEB / "first-run-tour.js").read_text(encoding="utf-8")
    assert "'cartovox.focusTourOffered.v1'" in tour
    reset = (WEB / "app-settings.js").read_text(encoding="utf-8")
    assert "'cartovox.focusTourOffered.v1'" in reset


def test_the_search_step_points_at_the_chooser_until_it_is_answered():
    """Search candidates waits on Create's chooser (how to begin, then what
    the world is for). The step asked for a search that could not start and
    its card sat over that chooser; it now outlines and names the chooser
    while it still asks."""
    data = _run("""
      const step = api.TUTORIALS[0].steps.find(row => row.id === 'candidate');
      const probe = asking => ({ createAsking: () => asking, state: () => ({}) });
      out.rows = ['path', 'purpose', ''].map(asking => ({
        targets: step.targets(probe(asking)), waiting: step.waiting(probe(asking)) }));
    """)
    path, purpose, answered = data["rows"]
    assert path["targets"][0] == '#create-start-choices [data-route-choice="generate"]'
    assert path["waiting"] == "First choose Generate a world on the right."
    assert purpose["targets"] == ["#create-start-choices"]
    assert purpose["waiting"] == "Then choose what this world is for, or Skip."
    assert "#btn-create-to-candidates" in answered["targets"] and answered["waiting"] == ""
    for language in ("de", "fr", "es", "pt", "pl"):
        messages = json.loads((WEB / "locales" / f"{language}.json").read_text(encoding="utf-8"))["messages"]
        assert path["waiting"] in messages and purpose["waiting"] in messages


def test_a_step_whose_control_vanishes_under_the_focus_gives_it_to_the_card():
    out = _run(FOCUS_CARD + """
      state.activeWorldId = 'w1';
      document.body = {};
      const starter = element(['#campaign-starters [data-campaign-starter]']);
      const next = card['guided-tutorial-next'];
      next.focus = () => { document.activeElement = next; };
      // The step focuses its control, which is then hidden before the next
      // look: focus is on the document.
      starter.focus = () => { starter.shown = false; document.activeElement = document.body; };
      tutorial.start('focus-gm');
      out.lost = document.activeElement === next;
      // A control still standing keeps the focus it was given.
      tutorial.close();
      starter.shown = true;
      starter.focus = () => { document.activeElement = starter; };
      tutorial.start('focus-gm');
      out.kept = document.activeElement === starter;
    """)
    assert out["lost"]
    assert out["kept"]
