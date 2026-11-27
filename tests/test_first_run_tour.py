"""The welcome, and the explanations a newcomer needs to read it.

Two features that only matter on someone's first hour: the welcome (since 1.0
one card on the title screen, the example world's map to ask why and three
ways on), and the decision to leave every control's explanation standing until
the app is familiar.
"""

from app_composition_probe import run_app_section


import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from conftest import strip_comments


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
TOUR = (WEB / "first-run-tour.js").read_text(encoding="utf-8")


def _run(script, module_name="first-run-tour.js", extra=""):
    module = (WEB / module_name).as_posix()
    source = textwrap.dedent(f"""
        const tour = require({json.dumps(module)});

        function node(id) {{
          const classes = new Set();
          const listeners = new Map();
          return {{
            id, textContent: '', innerHTML: '', disabled: false,
            focusCount: 0,
            classList: {{
              add: name => classes.add(name),
              remove: name => classes.delete(name),
              toggle(name, on) {{ if (on) classes.add(name); else classes.delete(name); }},
              contains: name => classes.has(name),
            }},
            attributes: new Map(),
            setAttribute(name, value) {{ this.attributes.set(name, String(value)); }},
            getAttribute(name) {{ return this.attributes.get(name) ?? null; }},
            addEventListener(type, handler) {{
              const rows = listeners.get(type) || [];
              rows.push(handler);
              listeners.set(type, rows);
            }},
            fire(type, event) {{
              for (const handler of [...(listeners.get(type) || [])]) handler(event);
            }},
            focus() {{ this.focusCount += 1; }},
            querySelectorAll: () => [],
          }};
        }}

        const ids = ['title-welcome', 'tour-text', 'tour-figure', 'tour-why-again',
                     'tour-own', 'tour-example', 'tour-example-note',
                     'tour-why', 'tour-why-reading', 'tour-why-mark'];
        const nodes = Object.fromEntries(ids.map(id => [id, node(id)]));
        nodes['tour-why-mark'].style = {{}};
        const docListeners = new Map();
        /* The root: the title screen is up, as it is when the welcome shows. */
        const root = {{
          attributes: new Map([['data-title-screen', 'shown']]),
          getAttribute(name) {{ return this.attributes.get(name) ?? null; }},
          setAttribute(name, value) {{ this.attributes.set(name, String(value)); }},
          hasAttribute(name) {{ return this.attributes.has(name); }},
          removeAttribute(name) {{ this.attributes.delete(name); }},
        }};
        const document = {{
          documentElement: root,
          getElementById: id => nodes[id] || null,
          activeElement: null,
          querySelectorAll: () => [],
          addEventListener(type, handler) {{
            const rows = docListeners.get(type) || [];
            rows.push(handler);
            docListeners.set(type, rows);
          }},
          fire(type, event) {{
            for (const handler of [...(docListeners.get(type) || [])]) handler(event);
          }},
        }};

        const records = new Map();
        const storage = {{
          getItem: key => (records.has(key) ? records.get(key) : null),
          setItem: (key, value) => records.set(key, String(value)),
          removeItem: key => records.delete(key),
        }};

        /* A click on `id` inside the card, read the way the listener reads it. */
        const clickOn = id => nodes['title-welcome'].fire('click', {{
          target: {{ closest: selector => (
            selector === `#${{id}}` ? nodes[id]
              : (selector === '[data-close-tour]' && id === 'close' ? {{}} : null)
          ) }},
        }});
        let titleShows = 0;

        let ownWorldCalls = 0;
        const controller = tour.create({{ document, storage,
          showTitle: () => {{ titleShows += 1; root.setAttribute('data-title-screen', 'shown'); }},
          onOwnWorld: () => {{ ownWorldCalls += 1; }} }});
        {extra}
        (async () => {{
        {script}
        }})();
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


# --- the card itself ----------------------------------------------------------

def _welcome_markup():
    card = INDEX[INDEX.index('<aside class="title-welcome" id="title-welcome"'):]
    return card[:card.index("</aside>")]


def test_the_welcome_is_a_card_on_the_title_screen_not_a_second_greeting():
    """1.0: the title screen, a six-panel modal over a dimmed Library, the
    example's build and the Library again were four greetings. The welcome
    is one card inside the title screen, and the modal is gone."""
    title = INDEX[INDEX.index('<section id="title-screen"'):INDEX.index('<div id="app">')]
    assert 'id="title-welcome"' in title
    assert 'id="tour-modal"' not in INDEX
    assert "PANELS" not in TOUR and "tour-next" not in TOUR
    # Shown from the first frame for someone new: the head decides it.
    head = INDEX[:INDEX.index("</head>")]
    assert "root.setAttribute('data-title-welcome', 'shown');" in head
    assert "localStorage.getItem('cartovox.tourSeenVersion.v1')" in head
    css = (WEB / "title-screen.css").read_text(encoding="utf-8")
    assert ":root[data-title-welcome] #title-screen .title-welcome {" in css


def test_the_card_keeps_its_three_ways_on_and_its_close_in_view():
    """Onboarding never traps: close, the reader's own world and the guided
    path are always on the card, beside the example."""
    card = _welcome_markup()
    for marker in ('id="tour-example"', 'data-example-world-action', 'id="tour-own"',
                   'data-start-tutorial="first-world"', 'data-close-tour', 'data-panel-close',
                   'aria-label="Close welcome"'):
        assert marker in card, marker
    actions = card[card.index('class="title-welcome-actions"'):]
    actions = actions[:actions.index("</div>")]
    assert "hidden" not in actions


def test_three_sentences_say_what_the_panels_said():
    """Panels two to five (describe, candidates, build, draw) became the
    card's three sentences; nobody reads an essay on a first screen."""
    text = re.search(r'id="tour-text"[^>]*>([^<]+)</p>', _welcome_markup()).group(1)
    sentences = [part for part in re.split(r"(?<=\.)\s+", text.strip()) if part]
    assert len(sentences) == 3, sentences
    assert len(text.split()) <= 45


def test_the_map_and_the_plate_are_shipped_and_described():
    card = _welcome_markup()
    for name in ("why", "example"):
        plate = WEB / "tour" / f"{name}.webp"
        assert f'src="tour/{name}.webp"' in card
        assert plate.stat().st_size < 120_000, f"{plate} is heavy for a first screen"
    alt = re.search(r'data-tour-why-map[^>]*alt="([^"]+)"', card, re.S)
    assert alt and len(alt.group(1).split()) >= 8
    # The panels' other art went with the panels; What's new keeps its plate.
    for gone in ("brief", "build", "seeds"):
        assert not (WEB / "tour" / f"{gone}.webp").exists()
    assert (WEB / "tour" / "draw.webp").exists()


def test_the_manual_is_still_reachable_now_that_it_is_not_the_greeting():
    # Help, the footer, the composer and the first-world card.
    assert INDEX.count("data-open-manual") >= 3
    assert 'id="manual-modal"' in INDEX


# --- behaviour --------------------------------------------------------------

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_it_opens_once_for_a_version_and_not_again():
    result = _run("""
      const first = controller.offer('0.8.4');
      controller.setOpen(false);
      const second = controller.offer('0.8.4');
      process.stdout.write(JSON.stringify({
        first, second, seen: records.get(tour.SEEN_KEY) }));
    """)
    assert result["first"] is True
    assert result["second"] is False
    assert result["seen"] == "0.8.4"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_new_version_does_not_reopen_the_newcomers_welcome():
    """Someone who has seen the welcome once is not a newcomer: CartoVox 1.0.1
    reopened it for everyone updating from 1.0. The new version counts as
    seen, and nothing opens."""
    result = _run("""
      controller.offer('0.8.4');
      controller.setOpen(false);
      const again = controller.offer('0.9.0');
      process.stdout.write(JSON.stringify({ again, open: controller.isOpen(),
        seen: records.get(tour.SEEN_KEY) }));
    """)
    assert result == {"again": False, "open": False, "seen": "0.9.0"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_closing_it_counts_as_seen_and_leaves_the_menu():
    """The handlers are bound before the version is known, so marking it
    seen under the wrong name reopened it every launch. Closing the card
    leaves the title screen up."""
    result = _run("""
      controller.init();
      controller.offer('0.8.4');
      const shown = root.getAttribute('data-title-welcome');
      clickOn('close');
      process.stdout.write(JSON.stringify({
        shown, after: root.getAttribute('data-title-welcome'),
        title: root.getAttribute('data-title-screen'),
        seen: records.get(tour.SEEN_KEY),
        reopens: controller.offer('0.8.4'),
        open: controller.isOpen() }));
    """)
    assert result == {"shown": "shown", "after": None, "title": "shown", "seen": "0.8.4",
                      "reopens": False, "open": False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_without_a_version_it_does_not_offer_something_it_cannot_dismiss():
    result = _run("""
      process.stdout.write(JSON.stringify({
        blank: controller.offer(''),
        missing: controller.offer(undefined),
        open: controller.isOpen() }));
    """)
    assert result["blank"] is False
    assert result["missing"] is False
    assert result["open"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_put_up_before_first_paint_it_is_open_and_closed_early_it_stays_closed():
    """The head's bootstrap shows the card before this script runs. Left
    before the version was read, the later offer only marks it seen: the
    title screen is never put back over the app."""
    result = _run("""
      root.setAttribute('data-title-welcome', 'shown');
      controller.init();
      const open = controller.isOpen();
      clickOn('close');
      const offered = controller.offer('1.0.0');
      process.stdout.write(JSON.stringify({ open, offered, titleShows,
        card: root.getAttribute('data-title-welcome'), seen: records.get(tour.SEEN_KEY) }));
    """)
    assert result == {"open": True, "offered": True, "titleShows": 0, "card": None,
                      "seen": "1.0.0"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_library_with_worlds_takes_the_newcomers_card_down():
    """UI audit 3.5: fresh browser storage over a Library that already holds
    worlds showed the newcomer's card over the planet. Whether the Library
    answers before or after the version, no card stays and it counts as
    seen; an empty Library keeps the welcome."""
    result = _run("""
      root.setAttribute('data-title-welcome', 'shown');
      controller.init();
      controller.libraryAnswered(true);
      const before = root.getAttribute('data-title-welcome');
      const offered = controller.offer('1.0.2');
      const early = { before, offered, seen: records.get(tour.SEEN_KEY) };

      records.clear();
      const late = tour.create({ document, storage, showTitle: () => {} });
      root.setAttribute('data-title-welcome', 'shown');
      late.init();
      late.offer('1.0.2');
      late.libraryAnswered(true);
      const after = { card: root.getAttribute('data-title-welcome'), seen: records.get(tour.SEEN_KEY) };

      records.clear();
      const empty = tour.create({ document, storage, showTitle: () => {} });
      root.setAttribute('data-title-welcome', 'shown');
      empty.init();
      empty.libraryAnswered(false);
      empty.offer('1.0.2');
      process.stdout.write(JSON.stringify({ early, after,
        empty: root.getAttribute('data-title-welcome') }));
    """)
    assert result == {"early": {"before": None, "offered": False, "seen": "1.0.2"},
                      "after": {"card": None, "seen": "1.0.2"}, "empty": "shown"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_offered_with_the_title_screen_gone_it_puts_the_title_screen_back():
    result = _run("""
      root.setAttribute('data-title-screen', 'left');
      controller.init();
      controller.offer('1.0.0');
      process.stdout.write(JSON.stringify({ titleShows,
        card: root.getAttribute('data-title-welcome'), open: controller.isOpen() }));
    """)
    assert result == {"titleShows": 1, "card": "shown", "open": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_starting_your_own_world_closes_it_and_hands_over():
    result = _run("""
      controller.init();
      controller.offer('0.8.4');
      clickOn('tour-own');
      process.stdout.write(JSON.stringify({ ownWorldCalls,
        open: controller.isOpen(), seen: records.get(tour.SEEN_KEY) }));
    """)
    # Leaving for Create counts as having read the welcome.
    assert result == {"ownWorldCalls": 1, "open": False, "seen": "0.8.4"}


TOOLS_SHOWN_EXTRA = """
        const radios = [{ value: 'essentials', checked: false },
                        { value: 'everything', checked: false }];
        nodes['tour-tools-shown'] = node('tour-tools-shown');
        nodes['tour-tools-shown'].querySelectorAll = () => radios;
        const chosen = [];
        const offering = tour.create({ document, storage,
          toolsShown: () => 'everything',
          chooseToolsShown: value => chosen.push(value) });
"""


def test_the_welcome_offers_tools_shown_once_and_it_is_a_choice_not_a_step():
    """Design audit 2026-10-01: offer Essentials at first use, beside (never
    instead of) the ways forward; answering is the preference itself;
    leaving it is Everything; and a later version's welcome does not ask
    again."""
    result = _run("""
      offering.init();
      offering.offer('0.9.6');
      const box = nodes['tour-tools-shown'];
      const shown = !box.classList.contains('hidden');
      const checked = radios.filter(radio => radio.checked).map(radio => radio.value);
      nodes['title-welcome'].fire('change', { target: {
        name: 'tour-tools-shown', value: 'essentials', checked: true } });
      offering.setOpen(false);
      offering.offer('0.9.7');
      const again = !box.classList.contains('hidden');
      process.stdout.write(JSON.stringify({ shown, checked, chosen, again,
        offered: records.get(tour.TOOLS_OFFERED_KEY) }));
    """, extra=TOOLS_SHOWN_EXTRA)
    assert result == {"shown": True, "checked": ["everything"], "chosen": ["essentials"],
                      "again": False, "offered": "true"}


FOCUS_EXTRA = TOOLS_SHOWN_EXTRA.replace(
    "chooseToolsShown: value => chosen.push(value) });",
    """chooseToolsShown: value => chosen.push(value),
          focus: () => 'everything', chooseFocus: value => focused.push(value) });""").replace(
    "const chosen = [];", """const chosen = [];
        const focused = [];
        nodes['tour-focus-row'] = node('tour-focus-row');
        nodes['tour-focus'] = node('tour-focus');""")


def test_the_welcome_asks_what_to_put_first_under_the_same_once_only_offer():
    """Owner idea #15: the workspace focus is asked beside Tools shown,
    starts on Everything, and is the preference itself when answered."""
    result = _run("""
      offering.init();
      offering.offer('1.0.2');
      const row = nodes['tour-focus-row'];
      const shown = !row.classList.contains('hidden');
      const start = nodes['tour-focus'].value;
      nodes['title-welcome'].fire('change', { target: { name: 'tour-focus', value: 'gm' } });
      offering.setOpen(false);
      offering.offer('1.0.3');
      process.stdout.write(JSON.stringify({ shown, start, focused, chosen,
        again: !row.classList.contains('hidden') }));
    """, extra=FOCUS_EXTRA)
    assert result == {"shown": True, "start": "everything", "focused": ["gm"], "chosen": [],
                      "again": False}


def test_putting_a_focus_first_offers_its_minute_tour_once():
    """UI follow-up 4.3: right after a focus other than Everything is put
    first, the welcome offers its tour; Everything offers none, and a later
    welcome never offers it again."""
    result = _run("""
      nodes['tour-focus-tour'] = node('tour-focus-tour');
      nodes['tour-focus-tour'].classList.add('hidden');
      offering.init();
      offering.offer('1.0.2');
      const button = nodes['tour-focus-tour'];
      const before = !button.classList.contains('hidden');
      nodes['title-welcome'].fire('change', { target: { name: 'tour-focus', value: 'novelist' } });
      const offered = !button.classList.contains('hidden');
      nodes['title-welcome'].fire('change', { target: { name: 'tour-focus', value: 'everything' } });
      const everything = !button.classList.contains('hidden');
      nodes['title-welcome'].fire('change', { target: { name: 'tour-focus', value: 'gm' } });
      const back = !button.classList.contains('hidden');
      offering.setOpen(false);
      const closed = !button.classList.contains('hidden');
      process.stdout.write(JSON.stringify({ before, offered, everything, back, closed,
        key: records.get(tour.FOCUS_TOUR_KEY) }));
    """, extra=FOCUS_EXTRA)
    assert result == {"before": False, "offered": True, "everything": False, "back": True,
                      "closed": False, "key": "true"}


def test_a_welcome_without_the_preferences_store_never_offers_it():
    result = _run("""
      nodes['tour-tools-shown'] = node('tour-tools-shown');
      controller.init();
      controller.offer('0.9.6');
      process.stdout.write(JSON.stringify({
        hidden: nodes['tour-tools-shown'].classList.contains('hidden'),
        offered: records.get(tour.TOOLS_OFFERED_KEY) ?? null }));
    """)
    assert result == {"hidden": True, "offered": None}


def test_starting_your_own_world_lands_on_the_brief():
    assert 'id="tour-own"' in INDEX
    calls = run_app_section('shell', """
      let config;const calls=[];global.localStorage={};
      window.CartoVoxFirstRunTour={create:options=>{config=options;return {};}};
      services.workspaceNavigationDomain={switchTab:tab=>calls.push(tab)};
      section.composeFirstRunTourDomain();config.onOwnWorld();return calls;
    """)
    assert calls == ['explorer']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_example_button_belongs_to_the_module_that_owns_that_world():
    """The welcome never learns whether the world exists; it only counts as
    seen once the reader has acted."""
    assert "data-example-world-action" in INDEX
    assert "example_world" not in TOUR.lower().replace("example-world.js", "")
    result = _run("""
      controller.init();
      controller.offer('0.8.4');
      nodes['title-welcome'].fire('click', { target: {
        closest: selector => selector === '[data-example-world-action]'
          ? nodes['tour-example'] : null } });
      process.stdout.write(JSON.stringify({ open: controller.isOpen() }));
    """)
    assert result["open"] is False


# --- explanations live on hover ---------------------------------------------

HINTS = (WEB / "ui-hints.js").read_text(encoding="utf-8")
SETTINGS = (WEB / "app-settings.js").read_text(encoding="utf-8")
# The dialog's markup, mounted on first open (49e3d7bc).
SETTINGS_MARKUP = (WEB / "app-settings.html").read_text(encoding="utf-8")


def test_the_explanations_preference_is_a_published_choice_not_a_constant():
    assert "'appearance.explanations': EXPLANATIONS" in SETTINGS
    assert "['folded', 'always']" in SETTINGS
    # The first paint must agree with the module, or the notes flash.
    assert "data-explanations" in INDEX
    assert "data-explanations" in SETTINGS


def test_the_preference_is_reachable_without_reading_the_source():
    assert 'name="explanations"' in SETTINGS_MARKUP
    for value in ("folded", "always"):
        assert f'name="explanations" value="{value}"' in SETTINGS_MARKUP


def test_notes_fold_by_default_and_always_show_is_the_one_override():
    """Delta V5: "If we have something unique, explain them on hover, not
    blasting text at their faces all the time." No familiarity scheme."""
    assert "explanations: 'folded'," in SETTINGS
    assert "'auto'" not in SETTINGS[SETTINGS.index("const EXPLANATIONS"):][:80]
    assert "familiar" not in HINTS
    assert "!== 'always'" in HINTS


def test_changing_the_preference_moves_the_page_rather_than_the_next_launch():
    assert "PREFERENCES_EVENT, onPreferences" in HINTS
    assert "atlas:preferences-changed" in HINTS


def test_the_familiar_record_is_read_where_the_key_contract_can_see_it():
    """`storage?.getItem(...)` is invisible to the storage-key scanner in
    `test_app_settings.py`, so a key nobody had classified would have slipped
    through. Checked against the code, not the comment explaining the rule."""
    code = strip_comments((WEB / "untried-tools.js").read_text(encoding="utf-8"))
    assert "storage.getItem(STORE_KEY)" in code
    assert "?.getItem" not in code
    assert "?.setItem" not in code


# --- the map asks why (Delta V5; on the title screen since 1.0) ----------------

WHY = json.loads((WEB / "tour" / "why.json").read_text(encoding="utf-8"))


def test_the_welcome_demonstrates_instead_of_describing():
    """POSITIONING-AND-ONBOARDING 5.3: one gesture, and the thesis lands."""
    card = _welcome_markup()
    assert "data-tour-why-map" in card
    assert "Click a place. Ask it why." in card
    assert "A world, not a picture of one" not in INDEX


def test_the_readings_are_baked_small_and_beside_their_plate():
    """No wait on a first run: a 960x840 plate and one JSON, both shipped."""
    data = WEB / "tour" / "why.json"
    assert data.stat().st_size < 140_000, "the readings are heavy for a modal"
    assert (WEB / "tour" / "why.webp").stat().st_size < 120_000
    assert WHY["schema_version"] == 1
    assert len(WHY["cells"]) == WHY["columns"] * WHY["rows"]
    assert WHY["columns"] * 7 == WHY["rows"] * 8, "blocks share the plate's 8:7"
    land = [cell for cell in WHY["cells"] if cell]
    assert len(land) > 100


def test_every_reading_is_the_inspectors_own_words():
    """world.climate_explain._summarise wrote these; nothing is hand copy."""
    from world.climate_explain import _NOTES, _cause
    # The inspector's words for its causes ("Sea on the wind's way here").
    causes = {str(_cause(name)).capitalize() for name in _NOTES}
    for cell in (cell for cell in WHY["cells"] if cell):
        assert re.fullmatch(
            r"Annual rainfall is -?\d+ mm, against -?\d+ mm for this latitude\.",
            cell["lines"][0]), cell["lines"][0]
        for line in cell["lines"][1:]:
            cause = line.split(":", 1)[0]
            assert cause in causes | {"Unexplained"}, line
        for key in ("k", "b", "g"):
            assert 0 <= cell[key] < len(WHY["names"])


def test_the_suggested_places_are_dry_and_wet_land_with_a_named_cause():
    dry = WHY["cells"][WHY["suggested"]["dry"]]
    wet = WHY["cells"][WHY["suggested"]["wet"]]
    assert dry["rain"] < dry["average"] and wet["rain"] > wet["average"]
    assert not dry["lines"][1].startswith("Unexplained")
    assert not wet["lines"][1].startswith("Unexplained")


def test_the_baked_world_is_the_example_the_welcome_offers():
    from world import example_world
    assert WHY["world"]["name"] == example_world.NAME
    assert WHY["world"]["recipe"] == example_world.RECIPE


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_asking_answers_in_the_same_column_and_back_brings_the_sentences():
    result = _run("""
      const fs = require('fs');
      const path = require('path');
      const file = path.join(%s, 'web', 'tour', 'why.json');
      const asking = tour.create({ document, storage,
        fetch: async () => ({ ok: true, json: async () => JSON.parse(fs.readFileSync(file)) }) });
      asking.init();
      asking.offer('0.9.6');
      await asking.loadWhy();
      const before = { intro: nodes['tour-text'].classList.contains('hidden'),
                       again: nodes['tour-why-again'].classList.contains('hidden'),
                       asking: nodes['tour-figure'].classList.contains('is-asking') };
      asking.askSuggested('dry');
      const dry = nodes['tour-why-reading'].innerHTML;
      const introAfter = nodes['tour-text'].classList.contains('hidden');
      const mark = nodes['tour-why-mark'].classList.contains('hidden');
      nodes['title-welcome'].fire('click', { target: { closest: selector =>
        selector === '#tour-why-again' ? nodes['tour-why-again'] : null } });
      process.stdout.write(JSON.stringify({ before, dry, introAfter, mark,
        back: nodes['tour-text'].classList.contains('hidden'),
        cleared: nodes['tour-why-reading'].innerHTML,
        own: nodes['tour-own'].classList.contains('hidden') }));
    """ % json.dumps(str(ROOT)))
    assert result["before"] == {"intro": False, "again": True, "asking": True}
    assert "Why is it dry here?" in result["dry"]
    assert "Annual rainfall is" in result["dry"]
    assert result["introAfter"] is True and result["mark"] is False
    assert result["back"] is False and result["cleared"] == ""
    # The ways on stay where they were.
    assert result["own"] is False


def test_the_why_map_has_a_keyboard_and_guided_way_in():
    card = _welcome_markup()
    for kind in ("dry", "wet"):
        assert f'data-tour-why-pick="{kind}"' in card
    assert 'id="tour-why-reading" aria-live="polite"' in card


def test_the_bake_refuses_a_world_that_is_not_the_example(tmp_path):
    from tools import build_tour_why
    (tmp_path / "world.json").write_text(json.dumps(
        {"name": "Elsewhere", "seed": 7}), encoding="utf-8")
    with pytest.raises(SystemExit):
        build_tour_why.main(["--world", str(tmp_path)])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("language", ["en", "de"])
def test_the_readings_are_said_in_the_readers_language(language):
    """The why panel's two lines are said from the pieces baked beside their
    English: in English the baked lines, the cause's signed effect said as
    the inspector says it ("736 mm drier", not "-736 mm"); in German every
    one changes."""
    source = textwrap.dedent("""
      const fs = require('fs');
      const root = process.argv[1], language = process.argv[2];
      if (language !== 'en') {
        const messages = JSON.parse(fs.readFileSync(root + '/web/locales/' + language + '.json')).messages;
        globalThis.AtlasInterfaceLanguage = {t: (key, values = {}) => (messages[key] ?? key)
          .replace(/\\{(\\w+)\\}/g, (match, name) => (name in values ? String(values[name]) : match))};
      }
      const tour = require(root + '/web/first-run-tour.js');
      const data = JSON.parse(fs.readFileSync(root + '/web/tour/why.json'));
      const cells = data.cells.filter(Boolean);
      process.stdout.write(JSON.stringify(cells.map(cell => [cell.lines.slice(0, 2), tour.whyLines(data, cell)])));
    """)
    result = json.loads(subprocess.run([NODE, "-e", source, str(ROOT), language], check=True,
                                       capture_output=True, text=True).stdout)
    assert len(result) > 100
    for english, said in result:
        if language == "en":
            # "Rain shadow: -709 mm. The air crossed ..." is said as the note,
            # then what it does: "The air crossed ... That makes it 709 mm drier."
            def worded(line):
                match = re.fullmatch(r"[^:]+: ([+-]?\d+) mm\. (.+)", line)
                if not match:
                    return line
                amount = int(match.group(1))
                return f"{match.group(2)} That makes it {abs(amount)} mm {'drier' if amount < 0 else 'wetter'}."
            assert said == [english[0], *(worded(line) for line in english[1:])]
        else:
            assert len(said) == len(english) == 2
            assert all(line != baked for line, baked in zip(said, english)), said
            assert "for this latitude" not in " ".join(said) and "{" not in " ".join(said)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_reading_names_its_climate_without_the_koppen_code():
    """The dry place read "BWh · Hot desert": a newcomer is told the class in
    plain words, and every baked class still has a name to say."""
    source = textwrap.dedent("""
      const fs = require('fs');
      const root = process.argv[1];
      const tour = require(root + '/web/first-run-tour.js');
      const data = JSON.parse(fs.readFileSync(root + '/web/tour/why.json'));
      const classes = [...new Set(data.cells.filter(Boolean).map(cell => data.names[cell.k]))].filter(Boolean);
      process.stdout.write(JSON.stringify(classes.map(name => [name, tour.plainName(name)])));
    """)
    said = json.loads(subprocess.run([NODE, "-e", source, str(ROOT)], check=True,
                                     capture_output=True, text=True).stdout)
    assert any(baked.startswith("BWh · ") for baked, _ in said)
    for baked, plain in said:
        assert plain and " · " not in plain, (baked, plain)
        assert plain == baked.split(" · ")[-1]


def test_the_tools_shown_offer_says_it_can_be_changed_later():
    # A first-run choice that reads as final is a trap of its own: the
    # offer says where the same setting lives afterwards.
    fieldset = INDEX[INDEX.index('id="tour-tools-shown"'):]
    fieldset = fieldset[:fieldset.index("</fieldset>")]
    assert "You can change this later in App settings." in fieldset
