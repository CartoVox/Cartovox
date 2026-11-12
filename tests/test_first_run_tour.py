"""The welcome, and the explanations a newcomer needs to read it.

Two features that only matter on someone's first hour: the illustrated tour
that replaced a 1,587-word text modal, and the decision to leave every control's
explanation standing until the app is familiar.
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

        const ids = ['tour-modal', 'tour-title', 'tour-text', 'tour-figure',
                     'tour-dots', 'tour-back', 'tour-next', 'tour-skip',
                     'tour-own', 'tour-example', 'tour-example-note',
                     'tour-why', 'tour-why-reading'];
        const nodes = Object.fromEntries(ids.map(id => [id, node(id)]));
        const docListeners = new Map();
        const document = {{
          getElementById: id => nodes[id] || null,
          activeElement: null,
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

        /* A click on `target`, reported the way the real listener reads it. */
        const clickOn = id => nodes['tour-modal'].fire('click', {{
          target: {{ closest: selector => (
            selector === `#${{id}}` || (selector === '[data-tour-go]' && id.startsWith('go:'))
              ? (id.startsWith('go:')
                 ? {{ getAttribute: () => id.slice(3) }}
                 : nodes[id])
              : (selector === '[data-close-tour]' && id === 'close' ? {{}} : null)
          ) }},
        }});

        let ownWorldCalls = 0;
        const controller = tour.create({{ document, storage,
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


# --- the panels themselves --------------------------------------------------

def test_the_tour_is_six_illustrated_panels_not_a_wall_of_text():
    """The guide it replaced was 1,587 words, 20 paragraphs and zero images."""
    panels = re.findall(r"id: '([a-z]+)',", TOUR)
    assert len(panels) == 6, panels
    # Every panel carries a real plate: four map renders and, since the
    # Survey Sheet, two captures of the interface for the panels that are
    # about controls. The drawings they replaced read as placeholders.
    assert TOUR.count("<svg ") == 0, "no panel is a diagram any more"
    assert len(re.findall(r"art: plate\(", TOUR)) == 6, "six panels show real plates"
    assert len(re.findall(r"art: plate\(", TOUR)) == len(panels)


def _panel_art():
    """The art each panel actually renders, with the helper already applied."""
    return _run("console.log(JSON.stringify("
                "tour.PANELS.map(p => ({ id: p.id, art: p.art }))));")


def test_every_plate_is_a_map_and_is_on_disk():
    """Four plates are world renders, which do not age when the dashboard is
    redesigned. Two are captures of the brief and the tier control, framed on
    the well by tools/build_tour_art.py; they are the panels about controls,
    and they are recaptured whenever the chrome changes."""
    sources = []
    for panel in _panel_art():
        sources += re.findall(r'src="tour/([a-z-]+)\.webp"', panel["art"])
    assert len(sources) == 6, sources
    banned = ("dashboard", "screen", "panel", "window", "settings")
    assert not [name for name in sources
                if any(word in name for word in banned)], sources
    for name in sources:
        plate = ROOT / "web" / "tour" / f"{name}.webp"
        assert plate.exists(), f"{plate} is referenced but not shipped"
        assert plate.stat().st_size < 120_000, f"{plate} is heavy for a modal"


def test_every_illustration_is_described_for_a_reader_who_cannot_see_it():
    """Whether it is a drawing or a photograph, it needs a sentence."""
    described = []
    for panel in _panel_art():
        for text in (re.findall(r'aria-label="([^"]+)"', panel["art"])
                     + re.findall(r'alt="([^"]+)"', panel["art"])):
            if len(text.split()) >= 4:
                described.append((panel["id"], text))
    ids = {panel_id for panel_id, _ in described}
    assert len(ids) == 6, f"every panel needs a description, got {sorted(ids)}"


def test_no_panel_outstays_a_first_reading():
    """Two sentences a panel. Someone who wanted an essay has the manual."""
    texts = re.findall(r"text: '(.+?)',\n\s+art:", TOUR, re.S)
    assert len(texts) == 6
    for text in texts:
        words = len(re.sub(r"['\s+]+", " ", text).split())
        assert words <= 60, f"{words} words is a paragraph, not a panel"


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
def test_a_new_version_earns_a_new_welcome():
    result = _run("""
      controller.offer('0.8.4');
      controller.setOpen(false);
      process.stdout.write(JSON.stringify({ again: controller.offer('0.9.0') }));
    """)
    assert result["again"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_closing_halfway_still_counts_as_seen():
    """The bug this pins: the handlers are bound before the version is known,
    so marking it seen under the wrong name reopened the tour every launch."""
    result = _run("""
      controller.init();
      controller.offer('0.8.4');
      controller.show(2);
      document.fire('keydown', { key: 'Escape' });
      process.stdout.write(JSON.stringify({
        seen: records.get(tour.SEEN_KEY),
        reopens: controller.offer('0.8.4'),
        open: controller.isOpen() }));
    """)
    assert result["seen"] == "0.8.4"
    assert result["reopens"] is False
    assert result["open"] is False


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
def test_the_last_panel_hands_over_the_world_instead_of_describing_it():
    result = _run("""
      controller.offer('0.8.4');
      controller.show(5);
      process.stdout.write(JSON.stringify({
        title: nodes['tour-title'].textContent,
        nextHidden: nodes['tour-next'].classList.contains('hidden'),
        exampleHidden: nodes['tour-example'].classList.contains('hidden'),
        skipHidden: nodes['tour-skip'].classList.contains('hidden') }));
    """)
    assert "already finished" in result["title"]
    # A "Next" on the last panel would be a button that lies.
    assert result["nextHidden"] is True
    assert result["exampleHidden"] is False
    assert result["skipHidden"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_last_panel_also_offers_the_readers_own_world():
    """A tester reached the end and found one button: build the example. No
    way to close, no way to start their own. The close control was there but
    positioned against the viewport, up in the app header; the own-world
    action did not exist. Now both are in the card."""
    result = _run("""
      controller.init();
      controller.offer('0.8.4');
      const onFirst = nodes['tour-own'].classList.contains('hidden');
      controller.show(5);
      const onLast = nodes['tour-own'].classList.contains('hidden');
      clickOn('tour-own');
      process.stdout.write(JSON.stringify({
        onFirst, onLast, ownWorldCalls,
        open: controller.isOpen(),
        seen: records.get(tour.SEEN_KEY) }));
    """)
    assert result["onFirst"] is True
    assert result["onLast"] is False
    assert result["ownWorldCalls"] == 1
    # Leaving for Create counts as having read the welcome.
    assert result["open"] is False
    assert result["seen"] == "0.8.4"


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


def test_the_last_panel_offers_tools_shown_once_and_it_is_a_choice_not_a_step():
    """Design audit 2026-10-01: offer Essentials at first use. On the last
    panel only, beside (never instead of) the two ways forward; answering is
    the preference itself; leaving it is Everything; and a later version's
    welcome does not ask again."""
    result = _run("""
      offering.init();
      offering.offer('0.9.6');
      const box = nodes['tour-tools-shown'];
      const onFirst = box.classList.contains('hidden');
      offering.show(5);
      const onLast = !box.classList.contains('hidden');
      const checked = radios.filter(radio => radio.checked).map(radio => radio.value);
      const ownVisible = !nodes['tour-own'].classList.contains('hidden');
      nodes['tour-modal'].fire('change', { target: {
        name: 'tour-tools-shown', value: 'essentials', checked: true } });
      offering.setOpen(false);
      offering.offer('0.9.7');
      offering.show(5);
      const again = !box.classList.contains('hidden');
      process.stdout.write(JSON.stringify({ onFirst, onLast, checked, ownVisible,
        chosen, again, offered: records.get(tour.TOOLS_OFFERED_KEY) }));
    """, extra=TOOLS_SHOWN_EXTRA)
    assert result == {
        "onFirst": True, "onLast": True, "checked": ["everything"],
        "ownVisible": True, "chosen": ["essentials"], "again": False,
        "offered": "true"}


def test_a_welcome_without_the_preferences_store_never_offers_it():
    result = _run("""
      controller.init();
      nodes['tour-tools-shown'] = node('tour-tools-shown');
      controller.offer('0.9.6');
      controller.show(5);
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


def test_the_welcome_is_a_card_not_a_sheet_that_covers_the_desk():
    """It was 1180x720 with the plate cropped mid-label by a stretched column
    and the close button absolutely positioned outside the card. The plates
    are 960x840; the frame keeps that 8:7 so nothing is cropped."""
    sheet = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
    base = (WEB / "styles.css").read_text(encoding="utf-8")
    block = sheet[sheet.index("sheet 0 */"):sheet.index("The guided tour, when summoned")]
    assert "width: min(840px, 92vw);" in block
    assert "1180px" not in block
    assert "grid-template-columns: 420px" in block
    assert "min-height: calc(420px * 7 / 8);" in block
    assert "position: absolute" not in block
    assert "#tour-modal .close-modal { position: static;" in block
    assert "aspect-ratio: 8 / 7;" in base


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_example_button_belongs_to_the_module_that_owns_that_world():
    """The tour never learns whether the world exists; it only gets out of the
    way once the reader has acted."""
    assert "data-example-world-action" in INDEX
    assert "example_world" not in TOUR.lower().replace("example-world.js", "")
    result = _run("""
      controller.init();
      controller.offer('0.8.4');
      controller.show(5);
      nodes['tour-modal'].fire('click', { target: {
        closest: selector => selector === '[data-example-world-action]'
          ? nodes['tour-example'] : null } });
      process.stdout.write(JSON.stringify({ open: controller.isOpen() }));
    """)
    assert result["open"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_arrow_keys_walk_the_panels_and_stop_at_the_ends():
    result = _run("""
      controller.init();
      controller.offer('0.8.4');
      const seen = [];
      document.fire('keydown', { key: 'ArrowLeft' });
      seen.push(controller.at());
      for (let step = 0; step < 7; step += 1) {
        document.fire('keydown', { key: 'ArrowRight' });
      }
      seen.push(controller.at());
      process.stdout.write(JSON.stringify({ seen }));
    """)
    # Clamped at both ends rather than wrapping or running off.
    assert result["seen"] == [0, 5]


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


# --- the first panel asks the map why (Delta V5) -----------------------------

WHY = json.loads((WEB / "tour" / "why.json").read_text(encoding="utf-8"))


def test_the_first_panel_demonstrates_instead_of_describing():
    """POSITIONING-AND-ONBOARDING 5.3: one gesture, and the thesis lands."""
    first = re.search(r"id: '([a-z]+)',", TOUR).group(1)
    assert first == "why"
    assert "A world, not a picture of one" not in TOUR
    assert "why: true" in TOUR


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
    # The inspector's words for its causes ("Sea the wind crossed").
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


def test_the_baked_world_is_the_example_the_last_panel_offers():
    from world import example_world
    assert WHY["world"]["name"] == example_world.NAME
    assert WHY["world"]["recipe"] == example_world.RECIPE


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_asking_answers_in_the_same_column_and_the_panel_keeps_its_ways_out():
    result = _run("""
      const fs = require('fs');
      const path = require('path');
      const file = path.join(%s, 'web', 'tour', 'why.json');
      const asking = tour.create({ document, storage,
        fetch: async () => ({ ok: true, json: async () => JSON.parse(fs.readFileSync(file)) }) });
      asking.init();
      asking.offer('0.9.6');
      await asking.loadWhy();
      const before = { why: nodes['tour-why'].classList.contains('hidden'),
                       intro: nodes['tour-text'].classList.contains('hidden'),
                       figure: nodes['tour-figure'].getAttribute('aria-hidden') };
      asking.askSuggested('dry');
      const dry = nodes['tour-why-reading'].innerHTML;
      const introAfter = nodes['tour-text'].classList.contains('hidden');
      asking.ask(0.999, 0.999);
      const corner = nodes['tour-why-reading'].innerHTML;
      asking.show(1);
      const away = { why: nodes['tour-why'].classList.contains('hidden'),
                     intro: nodes['tour-text'].classList.contains('hidden'),
                     figure: nodes['tour-figure'].getAttribute('aria-hidden') };
      asking.show(0);
      const back = nodes['tour-why-reading'].innerHTML === dry || corner === nodes['tour-why-reading'].innerHTML;
      process.stdout.write(JSON.stringify({ before, dry, introAfter, away, back,
        skipHidden: nodes['tour-skip'].classList.contains('hidden'),
        nextHidden: nodes['tour-next'].classList.contains('hidden') }));
    """ % json.dumps(str(ROOT)))
    assert result["before"] == {"why": False, "intro": False, "figure": "false"}
    assert "Why is it dry here?" in result["dry"]
    assert "Annual rainfall is" in result["dry"]
    assert result["introAfter"] is True
    assert result["away"] == {"why": True, "intro": False, "figure": "true"}
    assert result["back"] is True
    # Close, skip and the way forward stay where they were.
    assert result["skipHidden"] is False and result["nextHidden"] is False


def test_the_why_panel_has_a_keyboard_and_guided_way_in():
    for kind in ("dry", "wet"):
        assert f'data-tour-why-pick="{kind}"' in INDEX
    assert 'id="tour-why-reading" aria-live="polite"' in INDEX
    sheet = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
    # The answer takes the free rows and never grows the card.
    assert "contain: size;" in sheet[sheet.index("#tour-modal .tour-why {"):][:200]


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
            def worded(match):
                amount = int(match.group(1))
                return f": {abs(amount)} mm {'drier' if amount < 0 else 'wetter'}."
            assert said == [english[0], *(re.sub(r": ([+-]?\d+) mm\.", worded, line, count=1)
                                          for line in english[1:])]
        else:
            assert len(said) == len(english) == 2
            assert all(line != baked for line, baked in zip(said, english)), said
            assert "for this latitude" not in " ".join(said) and "{" not in " ".join(said)


def test_the_tools_shown_offer_says_it_can_be_changed_later():
    # A first-run choice that reads as final is a trap of its own: the
    # offer says where the same setting lives afterwards.
    fieldset = INDEX[INDEX.index('id="tour-tools-shown"'):]
    fieldset = fieldset[:fieldset.index("</fieldset>")]
    assert "You can change this later in App settings." in fieldset
