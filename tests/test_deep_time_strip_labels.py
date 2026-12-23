"""The Deep Time strip names each step in the interface language.

The generator stores a phase as a lower-case English name
("assembled supercontinent", "breakup", "dispersal", "reassembly").
The World-map time strip used to print that name, and the step titles
around it, in English whatever language the rest of the page used.
"""
import csv
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
LANGUAGES = ("en", "de", "fr", "es", "pt", "pl")
PHASES = {
    "assembled supercontinent": "Assembled supercontinent",
    "breakup": "Breakup",
    "dispersal": "Dispersal",
    "reassembly": "Reassembly",
}
STRIP_KEYS = (
    "The present",
    "{age} Myr",
    "{age} Myr before",
    "{age} Myr ahead",
    "The era this world was built from",
    "{years} million years before the present",
    "{years} million years after the present",
    "{years} million years after the first assembly",
    "Deep Time · this world’s plates",
    *PHASES.values(),
)


def _catalogue():
    rows = {}
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        reader = csv.reader(source, delimiter="\t")
        header = next(reader)
        assert header == ["English", "de", "fr", "es", "pt", "pl"]
        for row in reader:
            if row:
                rows[row[0]] = dict(zip(LANGUAGES, row))
    return rows


def test_deep_time_strip_step_words_exist_in_six_languages():
    catalogue = _catalogue()
    missing = [key for key in STRIP_KEYS if key not in catalogue]
    assert missing == [], f"Deep Time strip words missing from messages.tsv: {missing}"
    for key in STRIP_KEYS:
        row = catalogue[key]
        empty = [language for language in LANGUAGES if not str(row.get(language, "")).strip()]
        assert empty == [], f"{key!r} is empty in {empty}"
        same = [language for language in LANGUAGES[1:] if row[language] == key]
        assert same == [], f"{key!r} is still English in {same}"


@pytest.mark.skipif(not NODE, reason="node is required to exercise the time strip")
def test_the_deep_time_strip_says_generator_steps_in_the_interface_language():
    extras = (WEB / "map-extras.js").as_posix()
    helpers = (WEB / "shared-helpers.js").as_posix()
    source = textwrap.dedent(f"""
      require({json.dumps(helpers)});
      const extras = require({json.dumps(extras)});
      const catalogue = {json.dumps({
          "The present": "Teraźniejszość",
          "{age} Myr": "{age} mln lat",
          "{age} Myr before": "{age} mln lat wcześniej",
          "{age} Myr ahead": "{age} mln lat naprzód",
          "The era this world was built from": "Era, z której zbudowano ten świat",
          "{years} million years before the present": "{years} milionów lat przed teraźniejszością",
          "{years} million years after the present": "{years} milionów lat po teraźniejszości",
          "{years} million years after the first assembly": "{years} milionów lat po pierwszym złożeniu",
          "Deep Time · this world’s plates": "Czas geologiczny · płyty tego świata",
          "Assembled supercontinent": "Złączony superkontynent",
          "Breakup": "Rozpad",
          "Dispersal": "Rozproszenie",
          "Reassembly": "Ponowne złączenie",
          "Time strip": "Pasek czasu",
          "Play": "Odtwórz",
          "Timeline source": "Źródło osi czasu",
          "Close time strip": "Zamknij pasek czasu",
          "Scrub through time": "Przewijaj w czasie",
          "Show the map at this point in time: {name}": "Pokaż mapę w tym momencie: {name}",
          "Reading the world’s history…": "Czytam historię świata…",
      }, ensure_ascii=False)};
      const fill = (key, values = {{}}) => String(catalogue[key] || key)
        .replace(/\\{{(\\w+)\\}}/g, (match, name) => (name in values ? String(values[name]) : match));
      function node(tag) {{
        const attrs = new Map();
        const children = [];
        const classes = new Set();
        const el = {{
          tag, children, attrs, style: {{}}, hidden: false, dataset: {{}},
          className: '', textContent: '', value: '', disabled: false, src: '',
          classList: {{
            add: name => classes.add(name),
            remove: name => classes.delete(name),
            contains: name => classes.has(name),
            toggle(name, on) {{
              if (on === undefined) {{ classes.has(name) ? classes.delete(name) : classes.add(name); }}
              else if (on) classes.add(name); else classes.delete(name);
            }},
          }},
          setAttribute(name, value) {{
            attrs.set(name, String(value));
            if (name === 'hidden') el.hidden = true;
            if (name.startsWith('data-')) {{
              const key = name.slice(5).replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
              el.dataset[key] = String(value);
            }}
          }},
          getAttribute(name) {{ return name === 'src' ? el.src : (attrs.has(name) ? attrs.get(name) : null); }},
          removeAttribute(name) {{ attrs.delete(name); if (name === 'hidden') el.hidden = false; }},
          appendChild(child) {{ children.push(child); return child; }},
          append(...nodes) {{ nodes.forEach(child => children.push(child)); }},
          replaceChildren(...nodes) {{ children.length = 0; nodes.forEach(child => children.push(child)); }},
          addEventListener() {{}},
          querySelector(selector) {{ return find(el, selector)[0] || null; }},
          querySelectorAll(selector) {{ return find(el, selector); }},
          getBoundingClientRect() {{ return {{ left: 0, right: 400, width: 400, top: 0, bottom: 24, height: 24 }}; }},
        }};
        return el;
      }}
      function find(root, selector) {{
        const byClass = selector.startsWith('.');
        const wanted = byClass ? selector.slice(1) : selector;
        const hits = [];
        const walk = current => {{
          const match = byClass
            ? (current.className || '').split(/\\s+/).includes(wanted)
            : current.tag === wanted;
          if (match) hits.push(current);
          (current.children || []).forEach(walk);
        }};
        (root.children || []).forEach(walk);
        return hits;
      }}
      const stage = node('div');
      const viewport = node('div');
      viewport.clientWidth = 800; viewport.clientHeight = 400;
      stage.clientWidth = 800; stage.clientHeight = 400;
      const doc = {{
        createElement: tag => node(tag),
        createElementNS: () => node('svg'),
        getElementById: id => ({{ 'map-container': stage, 'map-viewport': viewport }}[id] || null),
        querySelector: () => null,
        addEventListener() {{}},
        removeEventListener() {{}},
        documentElement: {{}},
      }};
      const listeners = {{}};
      const win = {{
        localStorage: {{ getItem() {{ return null; }}, setItem() {{}} }},
        addEventListener(name, handler) {{ (listeners[name] ||= []).push(handler); }},
        removeEventListener() {{}},
        matchMedia: () => ({{ matches: false }}),
        AtlasInterfaceLanguage: {{ t: fill }},
        fetch: async url => {{
          if (String(url).includes('/historical-map')) return {{ json: async () => ({{ eras: [] }}) }};
          if (String(url).includes('/build-record')) {{
            return {{ json: async () => ({{ geologic_history_id: 'hist-1', geologic_foundation_age_myr: 200 }}) }};
          }}
          if (String(url).includes('/geologic-history/')) {{
            return {{ ok: true, json: async () => ({{
              selected_foundation: {{ selected_age_myr: 200 }},
              snapshots: [
                {{ age_myr: 100, phase: 'assembled supercontinent', frame_url: '/f1.png' }},
                {{ age_myr: 200, phase: 'breakup', frame_url: '/f2.png' }},
                {{ age_myr: 280, phase: 'dispersal', frame_url: '/f3.png' }},
                {{ age_myr: 360, phase: 'reassembly', frame_url: '/f4.png' }},
              ],
            }}) }};
          }}
          return {{ ok: false, json: async () => ({{}}) }};
        }},
      }};
      global.state = {{ activeWorldId: 'world-1' }};
      (async () => {{
        const api = extras.create(doc, win);
        api.init();
        await api.setTimeline(true);
        const strip = viewport.children.find(child => child.className === 'map-timeline');
        const ticks = strip.querySelectorAll('.map-timeline-tick').map(tick => tick.querySelector('span').textContent);
        const title = strip.querySelector('.map-timeline-title').textContent;
        const caption = strip.querySelector('.map-timeline-caption').textContent;
        const lane = strip.querySelector('.map-timeline-lane').children.map(option => option.textContent);
        process.stdout.write(JSON.stringify({{ ticks, title, caption, lane }}));
      }})().catch(error => {{ console.error(error); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr.strip() or result.stdout
    shown = json.loads(result.stdout)
    assert shown["ticks"] == [
        "100 mln lat wcześniej",
        "Teraźniejszość",
        "80 mln lat naprzód",
        "160 mln lat naprzód",
    ]
    # The strip opens on the first step, 100 Myr before the present.
    assert shown["title"] == "100 mln lat wcześniej"
    assert shown["caption"] == (
        "100 milionów lat przed teraźniejszością · Złączony superkontynent"
    )
    assert shown["lane"] == ["Czas geologiczny · płyty tego świata"]
    raw = ("assembled supercontinent", "breakup", "dispersal", "reassembly",
           "The present", "Myr before", "Myr ahead")
    blob = json.dumps(shown, ensure_ascii=False)
    for word in raw:
        assert word not in blob, f"the strip still shows the generator's English {word!r}"
