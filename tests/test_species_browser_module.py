"""The Species & creatures tab: the bestiary and the world's species, listed,
searched and opened as pages, with the existing editors on each page."""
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
    module = (WEB / "species-browser.js").as_posix()
    source = textwrap.dedent(f"""
        const species = require({json.dumps(module)});
        const result = (async () => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


DRIVER = """
  function element(tag) {
    const node = {
      tagName: String(tag).toUpperCase(), children: [], textContent: '',
      className: '', attributes: {}, dataset: {}, scrollTop: 0,
      setAttribute(name, value) { this.attributes[name] = String(value); },
      getAttribute(name) { return this.attributes[name] ?? null; },
      append(...items) { this.children.push(...items); },
      replaceChildren(...items) { this.children = [...items]; },
      querySelector() { return null; },
      addEventListener() {}, removeEventListener() {},
      focus() {}, contains() { return true; },
    };
    return node;
  }
  function textOf(node) {
    return [node.textContent || '', ...(node.children || []).map(textOf)].join(' ');
  }
  const host = element('div');
  const state = {activeWorldId: 'w1', activeCodexView: 'species', codexSearchQuery: ''};
  const calls = [];
  function request(path) {
    calls.push(path);
    const body = path.endsWith('/bestiary')
      ? {revision: 7, creatures: [{
          id: 'fenhound1', name: 'Fen hound', danger: 3, lair: 'cave',
          description: 'Hunts the reed beds at dusk.', range_share: 0.12,
          realms: ['Westreach'], lairs: ['The Reed Cave'],
          stats: [{name: 'Armour', value: '12'}],
        }]}
      : {species: [{
          id: 'author_marshheron', name: 'Marsh heron', kind: 'animal',
          domain: 'land', note: 'Stalks the shallows at dawn.', uses: ['game'],
        }], builtins: [{
          id: 'cattle', name: 'Cattle', kind: 'animal', domain: 'land',
          note: 'Herded for milk.', uses: ['milk'],
        }]};
    return Promise.resolve({ok: true, json: async () => body});
  }
  function documentOf() {
    const listeners = [];
    return {listeners,
      createElement: element,
      addEventListener(type, handler) { listeners.push(['add', type, handler]); },
      removeEventListener(type, handler) { listeners.push(['remove', type, handler]); }};
  }
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_species_lifecycle_owns_its_listeners_once():
    result = _run(DRIVER + """
      const doc = documentOf();
      const changes = [];
      const page = element('div');
      page.addEventListener = (type, handler) => changes.push(['add', 'click']);
      page.removeEventListener = (type, handler) => changes.push(['remove', 'click']);
      const controller = species.create({document: doc, state, host: () => page,
        fetch: request, authoredLoreRows: () => []});
      const first = controller.init(), second = controller.init();
      controller.dispose(); controller.dispose();
      return {same: first === controller && second === controller,
        lifecycle: ['init', 'render', 'dispose'].every(name => typeof controller[name] === 'function'),
        changes,
        events: doc.listeners.map(row => row.slice(0, 2))};
    """)
    assert result["same"] and result["lifecycle"]
    assert result["changes"] == [["add", "click"], ["remove", "click"]]
    assert ["add", "atlas:wildlife-saved"] in result["events"]
    assert ["add", "atlas:bestiary-saved"] in result["events"]
    assert ["remove", "atlas:wildlife-saved"] in result["events"]
    assert ["remove", "atlas:bestiary-saved"] in result["events"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_species_and_creatures_list_search_and_open_a_page():
    result = _run(DRIVER + """
      const controller = species.create({
        document: {createElement: element, addEventListener() {}, removeEventListener() {}},
        state, host: () => host, fetch: request,
        authoredLoreRows: () => [{id: 'lore1', title: 'Heron notes',
          category_label: 'Creature or species', excerpt: 'Written by you.'}],
      });
      await controller.load();
      controller.render();
      const listing = textOf(host);
      state.codexSearchQuery = 'heron';
      controller.render();
      const searched = textOf(host);
      state.codexSearchQuery = '';
      state.activeSpeciesEntry = {kind: 'creature', id: 'fenhound1'};
      controller.render();
      const detail = textOf(host);
      state.activeSpeciesEntry = {kind: 'species', id: 'author_marshheron'};
      controller.render();
      const speciesPage = textOf(host);
      return {listing, searched, detail, speciesPage, calls};
    """)
    listing = result["listing"]
    assert "Fen hound" in listing and "Marsh heron" in listing and "Cattle" in listing
    assert "Your creatures" in listing and "Species of this world" in listing
    assert "Your creatures and species" in listing and "Heron notes" in listing
    assert "Danger 3 of 5" in listing
    assert "Written by you" in listing
    searched = result["searched"]
    assert "Marsh heron" in searched and "Heron notes" in searched
    assert "Fen hound" not in searched and "Cattle" not in searched
    assert "2 of 4 species and creatures match this search." in searched
    detail = result["detail"]
    assert "Hunts the reed beds at dusk." in detail
    assert "Edit creature" in detail and "Stats" in detail and "Armour" in detail
    assert "Met in" in detail and "Westreach" in detail
    assert result["speciesPage"].count("Marsh heron") >= 1
    assert "Open full page" in result["speciesPage"]
    assert "Show on map" in result["speciesPage"]
    assert "/api/worlds/w1/bestiary" in result["calls"]
    assert "/api/worlds/w1/wildlife" in result["calls"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_species_tab_hands_edits_to_the_existing_editors():
    source = (WEB / "species-browser.js").read_text(encoding="utf-8")
    assert "context.openCreature" in source and "context.openSpecies" in source
    assert "context.openGazetteer" in source and "context.showOnMap" in source
    assert "context.openLore" in source and "context.newCreature" in source


def test_species_module_reads_with_text_nodes_and_never_inner_html():
    source = (WEB / "species-browser.js").read_text(encoding="utf-8")
    app = (WEB / "app-compendium-content.js").read_text(encoding="utf-8")
    assert ".filter(row => row.category === 'creature')" in app
    assert "/bestiary`" in source and "/wildlife`" in source
    assert "state.activeSpeciesEntry" in source
    assert "node.textContent = String(text)" in source
    assert "replaceChildren" in source
    assert "innerHTML" not in source
    assert "atlas:wildlife-saved" in source and "atlas:bestiary-saved" in source
