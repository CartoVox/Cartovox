"""The Maps list's Compare with opens the World map's one comparison, Split view."""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(script):
    prelude = """
      const nodes = {};
      function node(id) {
        return nodes[id] ||= {id, value: '', hidden: true, style: {}, innerHTML: '', textContent: '',
          addEventListener(type, fn) { this['on' + type] = fn; }, removeEventListener() {}};
      }
      const doc = {getElementById: node, addEventListener() {}, removeEventListener() {}};
      const state = {activeLayer: 'temperature', mapCatalog: [
        {id: 'temperature', title: 'Annual temperature', layout: 'world-map', available: true, url: '/t'},
        {id: 'biomes', title: 'Biomes', layout: 'world-map', available: true, url: '/b'},
        {id: 'glacial', title: 'Glacial legacy', layout: 'figure', available: true, url: '/g'},
        {id: 'koppen', title: 'Koppen', layout: 'world-map', available: false, url: '/k'}]};
      const opened = [];
      const compare = Compare.create({document: doc, appState: () => state,
        openSplit: id => opened.push(id)}).init();
    """
    result = subprocess.run(['node', '-e',
        f"const Compare=require({json.dumps(str(ROOT / 'web/map-compare.js'))});\n" + prelude + script],
        text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def test_only_plain_world_maps_are_offered_and_choosing_one_opens_split_view():
    result = run("""
      const offered = Compare.comparable(state.mapCatalog, 'temperature').map(view => view.id);
      const listed = node('map-compare-select').innerHTML;
      node('map-compare-select').value = 'biomes';
      node('map-compare-select').onchange({target: node('map-compare-select')});
      process.stdout.write(JSON.stringify({offered, opened, row: node('map-compare-row').hidden,
        listsBiomes: listed.includes('value="biomes"'), listsFigure: listed.includes('glacial'),
        reset: node('map-compare-select').value}));
    """)
    assert result['offered'] == ['biomes']
    assert result['opened'] == ['biomes']
    assert result['row'] is False
    assert result['listsBiomes'] and not result['listsFigure']
    # Split view's own picker holds the choice from here on.
    assert result['reset'] == ''


def test_a_figure_shown_offers_nothing_to_compare():
    result = run("""
      state.activeLayer = 'glacial'; compare.sync();
      const refused = compare.show('biomes');
      process.stdout.write(JSON.stringify({row: node('map-compare-row').hidden, refused, opened}));
    """)
    assert result == {'row': True, 'refused': False, 'opened': []}
