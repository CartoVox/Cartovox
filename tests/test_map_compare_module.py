"""World map Compare lays a second plain world map over the one shown."""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(script):
    prelude = """
      const nodes = {};
      function node(id) {
        return nodes[id] ||= {id, value: '', hidden: true, style: {}, innerHTML: '', textContent: '',
          offsetLeft: 4, offsetTop: 6, offsetWidth: 700, offsetHeight: 350,
          addEventListener(type, fn) { this['on' + type] = fn; }, removeEventListener() {},
          removeAttribute(name) { delete this[name]; }};
      }
      const doc = {getElementById: node, addEventListener() {}, removeEventListener() {}};
      const state = {activeLayer: 'temperature', mapCatalog: [
        {id: 'temperature', title: 'Annual temperature', layout: 'world-map', available: true, url: '/t'},
        {id: 'biomes', title: 'Biomes', layout: 'world-map', available: true, url: '/b'},
        {id: 'glacial', title: 'Glacial legacy', layout: 'figure', available: true, url: '/g'},
        {id: 'koppen', title: 'Koppen', layout: 'world-map', available: false, url: '/k'}]};
      const compare = Compare.create({document: doc, appState: () => state}).init();
    """
    result = subprocess.run(['node', '-e',
        f"const Compare=require({json.dumps(str(ROOT / 'web/map-compare.js'))});\n" + prelude + script],
        text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def test_only_plain_world_maps_are_offered_and_laid_over_the_map():
    result = run("""
      const offered = Compare.comparable(state.mapCatalog, 'temperature').map(view => view.id);
      node('map-compare-select').value = 'biomes';
      node('map-compare-select').onchange({target: node('map-compare-select')});
      node('map-compare-split').value = 30; node('map-compare-split').oninput();
      const overlay = node('map-compare-overlay');
      const shown = {src: overlay.src, hidden: overlay.hidden, clip: overlay.style.clipPath,
        left: overlay.style.left, width: overlay.style.width, chip: node('map-compare-chip').hidden,
        names: [node('map-compare-left').textContent, node('map-compare-right').textContent]};
      node('map-compare-close').onclick();
      process.stdout.write(JSON.stringify({offered, shown, closed: [overlay.hidden, node('map-compare-chip').hidden, compare.compared()]}));
    """)
    assert result['offered'] == ['biomes']
    assert result['shown'] == {'src': '/b', 'hidden': False, 'clip': 'inset(0 70% 0 0)',
                               'left': '4px', 'width': '700px', 'chip': False,
                               'names': ['Biomes', 'Annual temperature']}
    assert result['closed'] == [True, True, '']


def test_a_figure_shown_closes_the_comparison():
    result = run("""
      compare.show('biomes');
      state.activeLayer = 'glacial'; compare.sync();
      process.stdout.write(JSON.stringify({compared: compare.compared(), row: node('map-compare-row').hidden}));
    """)
    assert result == {'compared': '', 'row': True}
