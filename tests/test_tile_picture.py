"""The World map's tiles in the smaller maps (web/tile-picture.js).

Travel, the campaign map and its template cards, and the Compendium's maps
draw the World map's tiles over their pictures. A tile must land on the
same share of the plate as the picture under it, so a route, a pin or a
locator dot placed on the plate stays on its ground, and the level must
follow the frame's size in device pixels.
"""
from pathlib import Path

from node_helpers import run_commonjs

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'web' / 'tile-picture.js'
CAPABILITY = ("{endpoint: '/api/worlds/w%201/map-tile', revision: 'r7', max_level: 6,"
              " tile_size: 512, bleed: 2, vector_geography: true}")


def run(script):
    return run_commonjs(MODULE, script, binding='pictures')


def test_level_follows_the_frame_in_device_pixels():
    result = run("""
      return {
        locator: pictures.levelFor(260, 130, 2),
        card: pictures.levelFor(700, 350, 1),
        retina: pictures.levelFor(1000, 500, 2),
        wide: pictures.levelFor(1700, 850, 2),
        zoomed: pictures.levelFor(6000, 3000, 2),
        capped: pictures.levelFor(1e6, 5e5, 2, 6),
        hidden: pictures.levelFor(0, 0, 2),
      };
    """)
    # A level's whole sheet is 1024 x 2^level pixels across: the first one
    # at least as wide as the frame on screen.
    assert result == {'locator': 0, 'card': 0, 'retina': 1, 'wide': 2,
                      'zoomed': 4, 'capped': 6, 'hidden': 0}


def test_only_the_tiles_on_screen_are_asked_for_each_on_its_share_of_the_plate():
    result = run("""
      const plate = {left: -1000, top: -500, width: 4000, height: 2000};
      const zoomed = pictures.plateTiles({plate, viewport: {left: 0, top: 0, width: 1000, height: 500}, dpr: 1});
      const whole = pictures.plateTiles({plate: {left: 0, top: 0, width: 600, height: 300}, dpr: 2});
      const gone = pictures.plateTiles({plate, viewport: {left: 5000, top: 0, width: 10, height: 10}});
      return {zoomed, whole, gone};
    """)
    zoomed = result['zoomed']
    # 4,000 px wide is level 2: 8 x 4 tiles; the viewport is the second
    # quarter across and down, so columns 2-3 and row 1.
    assert zoomed['level'] == 2
    assert sorted((tile['x'], tile['y']) for tile in zoomed['tiles']) == [(2, 1), (3, 1)]
    for tile in zoomed['tiles']:
        assert tile['left'] == tile['x'] * 12.5 and tile['top'] == tile['y'] * 25
        assert tile['width'] == 12.5 and tile['height'] == 25
    whole = result['whole']
    assert whole['level'] == 1 and len(whole['tiles']) == 8
    assert result['gone'] is None


def test_tile_addresses_carry_the_views_classes_revision_and_projection():
    result = run(f"""
      const view = {{id: 'biomes', url: '/api/worlds/w%201/file/02_biomes.png?include=rivers&palette=muted&scale=2',
                    resolution: {{tiles: {CAPABILITY}}}}};
      const url = pictures.tileUrl(view, 'equal-earth', {{level: 3, x: 5, y: 2}});
      const plain = pictures.tileUrl({{id: 'relief'}}, 'equirectangular', {{level: 0, x: 0, y: 0}});
      return {{url, plain}};
    """)
    path, query = result['url'].split('?')
    assert path == '/api/worlds/w%201/map-tile'
    params = dict(part.split('=') for part in query.split('&'))
    assert params == {'include': 'rivers', 'palette': 'muted', 'view': 'biomes', 'rev': 'r7',
                      'projection': 'equal-earth', 'level': '3', 'x': '5', 'y': '2'}
    # A view not drawn as tiles has no address: its picture shows alone.
    assert result['plain'] == ''


def test_a_catalogue_view_is_used_only_for_the_world_it_describes():
    result = run(f"""
      const relief = {{id: 'relief', url: '/x', resolution: {{tiles: {CAPABILITY}}}}};
      const drainage = {{id: 'drainage', url: '/y', resolution: {{}}}};
      const state = {{activeWorldId: 'w 1', mapCatalog: [relief, drainage]}};
      return {{
        relief: pictures.catalogueView(state, 'relief')?.id || null,
        untiled: pictures.catalogueView(state, 'drainage'),
        other: pictures.catalogueView({{...state, activeWorldId: 'w 2'}}, 'relief'),
        closed: pictures.catalogueView({{mapCatalog: [relief]}}, 'relief'),
      }};
    """)
    assert result == {'relief': 'relief', 'untiled': None, 'other': None, 'closed': None}


def test_tiles_replace_the_layer_only_once_all_have_loaded_with_their_ink():
    result = run(f"""
      const made = [];
      const element = tag => {{
        const node = {{tag, attributes: {{}}, children: [], style: {{}}, dataset: {{}}, className: '',
          setAttribute(name, value) {{ this.attributes[name] = String(value); }},
          appendChild(child) {{ this.children.push(child); return child; }},
          append(...nodes) {{ this.children.push(...nodes); }},
          replaceChildren(...nodes) {{ this.children = nodes; }},
        }};
        made.push(node);
        return node;
      }};
      const doc = {{createElement: element, createElementNS: (_ns, tag) => element(tag),
        defaultView: {{Image: class {{ decode() {{ return Promise.resolve(); }} }}}}}};
      const layer = element('div');
      layer.ownerDocument = doc;
      layer.offsetWidth = 600; layer.offsetHeight = 300;
      const asked = [];
      const fetch = async url => {{
        asked.push(url);
        return {{ok: true, json: async () => ({{bleed: 2,
          ...(url.includes('x=0') ? {{limb_clip: 'polygon(0% 0%,100% 0%,20% 100%,0% 100%)'}} : {{}}),
          paths: [{{kind: 'coast', d: 'M0 0L9 9', colour: '#123', width: 1}},
          {{kind: 'rivers', d: 'M1 1L5 5', colour: '#456', width: 0.8}}]}})}};
      }};
      const view = {{id: 'relief', url: '/x', resolution: {{tiles: {CAPABILITY}}}}};
      const tiles = pictures.plateTiles({{plate: {{left: 0, top: 0, width: 600, height: 300}}, dpr: 1}}).tiles;
      const drawn = await pictures.paint(layer, tiles, {{view, projection: 'equirectangular', fetch}});
      const again = await pictures.paint(layer, tiles, {{view, projection: 'equirectangular', fetch}});
      const group = layer.children[0];
      const tile = group.children[0];
      const svg = tile.children[0];
      const strokes = svg.children[1].children.map(path => path.attributes.stroke);
      return {{drawn, again, asked: asked.length, groupClass: group.className, tiles: group.children.length,
        left: tile.style.left, width: tile.style.width, image: svg.children[0].attributes,
        strokes, clip: svg.children[1].style.clipPath,
        inkBounds: svg.children[1].attributes,
        innerClip: group.children[1].children[0].children[1].style.clipPath ?? null,
        level: layer.dataset.tileLevel}};
    """)
    assert result['drawn'] is True and result['again'] is True
    # One geography read per tile; the same tiles asked again read nothing.
    assert result['asked'] == 2
    assert result['groupClass'] == 'tile-picture-group' and result['tiles'] == 2
    assert result['left'] == '0%' and result['width'] == '50%'
    assert result['image']['x'] == '-2' and result['image']['width'] == '516'
    assert 'level=0' in result['image']['href'] and 'view=relief' in result['image']['href']
    # The coast, then the river's casing under its core.
    assert result['strokes'] == ['#123', '#244354', '#456']
    assert result['clip'] == 'polygon(0% 0%,100% 0%,20% 100%,0% 100%) view-box'
    assert result['inkBounds']['viewBox'] == '0 0 512 512'
    assert result['inkBounds']['overflow'] == 'hidden'
    assert result['innerClip'] is None
    assert result['level'] == '0'


def test_a_small_whole_world_is_drawn_without_ink_a_large_one_with_it():
    result = run(f"""
      const element = tag => ({{tag, attributes: {{}}, children: [], style: {{}}, dataset: {{}},
        setAttribute(name, value) {{ this.attributes[name] = String(value); }},
        appendChild(child) {{ this.children.push(child); return child; }},
        append(...nodes) {{ this.children.push(...nodes); }},
        replaceChildren(...nodes) {{ this.children = nodes; }}}});
      const doc = {{createElement: element, createElementNS: (_ns, tag) => element(tag),
        defaultView: {{devicePixelRatio: 1, Image: class {{ decode() {{ return Promise.resolve(); }} }}}}}};
      const view = {{id: 'relief', url: '/x', resolution: {{tiles: {CAPABILITY}}}}};
      const asked = [];
      const fetch = async url => {{ asked.push(url); return {{ok: true, json: async () => ({{paths: []}})}}; }};
      const draw = async width => {{
        const layer = element('div');
        layer.ownerDocument = doc;
        layer.offsetWidth = width;
        asked.length = 0;
        await pictures.paintPlate(layer, {{view, projection: 'equirectangular', fetch,
          plate: {{left: 0, top: 0, width, height: width / 2}}}});
        return asked.length;
      }};
      return {{locator: await draw(280), home: await draw(900)}};
    """)
    # The locator reads no vectors; the home map reads one per tile.
    assert result == {'locator': 0, 'home': 2}
