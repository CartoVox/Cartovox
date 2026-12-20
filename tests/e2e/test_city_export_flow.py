"""City art and exports (Delta V15, workstream D): every featured style draws, the map key
and furniture appear, canvas tiles and the SVG sink agree, and the PNG, SVG, PDF and
Universal VTT exports come out valid, while panning stays inside a 60 fps budget at
three zooms."""
import io
import json
import re
import xml.etree.ElementTree as ET

import pytest

from clipped_text import format_rows, scan
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e

BUILDER = 'window.CartoVoxCityBuilder'
FEATURED = ['plan', 'verdigris', 'madder', 'saffron', 'iris', 'lichen', 'slate', 'copper', 'blush', 'night']

PROBE = """async (seconds) => {
  const view = window.CartoVoxCityBuilder.view, [cw, ch] = view.size;
  view.metrics.frameMs = [];
  const gaps = []; let last = performance.now(); const start = last;
  await new Promise(resolve => {
    function step(now) {
      gaps.push(now - last); last = now;
      const t = (now - start) / 1000;
      view.panBy(Math.cos(t * 1.7) * 12, Math.sin(t * 1.1) * 9);
      view.zoomAt(Math.exp(Math.sin(t * 2) * 0.04), cw / 2, ch / 2);
      if (t < seconds) requestAnimationFrame(step); else resolve();
    }
    requestAnimationFrame(step);
  });
  const sorted = list => [...list].sort((a, b) => a - b);
  const p95 = list => list.length ? sorted(list)[Math.floor(.95 * (list.length - 1))] : 0;
  return {frames: gaps.length, gapP95: p95(gaps.slice(2)), drawP95: p95(view.metrics.frameMs)};
}"""

# One tile drawn by the canvas sink and by the SVG sink, rasterised, compared pixel by pixel.
PARITY = """async ([z, style]) => {
  const b = window.CartoVoxCityBuilder, header = b.state.doc.header;
  const tiles = await import('./cartovox-city-tiles.js');
  const [sx, sy, side] = tiles.tileSquare(header), n = 2 ** z, size = side / n;
  const cx = Math.floor((0 - sx) / size), cy = Math.floor((0 - sy) / size);
  const {box} = tiles.tileBox(header, z, cx, cy);
  const {bitmap} = await b.tiles.run('tile', {z, x: cx, y: cy, style});
  const {svg} = await b.tiles.run('svg', {area: box, width: 512, height: 512, style, furniture: []});
  const img = new Image();
  img.src = URL.createObjectURL(new Blob([svg], {type: 'image/svg+xml'}));
  await img.decode();
  const a = new OffscreenCanvas(512, 512).getContext('2d'), c = new OffscreenCanvas(512, 512).getContext('2d');
  a.drawImage(bitmap, 0, 0); c.drawImage(img, 0, 0, 512, 512);
  const p = a.getImageData(0, 0, 512, 512).data, q = c.getImageData(0, 0, 512, 512).data;
  // A pixel differs when nothing within one pixel of it in the other image matches it:
  // the two rasterisers may place a glyph's anti-aliased edge half a pixel apart.
  const near = (i, x, y) => {
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      const xx = x + dx, yy = y + dy;
      if (xx < 0 || yy < 0 || xx > 511 || yy > 511) continue;
      const j = 4 * (yy * 512 + xx);
      if (Math.abs(p[i] - q[j]) + Math.abs(p[i + 1] - q[j + 1]) + Math.abs(p[i + 2] - q[j + 2]) <= 96) return true;
    }
    return false;
  };
  let differ = 0;
  for (let y = 0; y < 512; y++) for (let x = 0; x < 512; x++) if (!near(4 * (y * 512 + x), x, y)) differ++;
  return {share: differ / (512 * 512), bytes: svg.length};
}"""


def status(page, prefix, timeout=120000):
    page.wait_for_function('(prefix)=>document.getElementById("city-status").textContent.startsWith(prefix)',
                           arg=prefix, timeout=timeout)


def tiles_settled(page):
    page.wait_for_function(f'{BUILDER}.view.cache.size>0 && {BUILDER}.view.pending.size===0 && !{BUILDER}.view.gesturing',
                           timeout=60000)


def export(page, fmt, area='view', detail=None, extra=None):
    page.locator('#city-export-open').click()
    dialog = page.locator('#city-export')
    dialog.wait_for()
    page.locator('#city-export-format').select_option(fmt)
    if area and fmt not in ('dd2vtt', 'battle-png'):
        page.locator('#city-export-area').select_option(area)
    if detail:
        page.locator('#city-export-detail').select_option(detail)
    for selector, value in (extra or {}).items():
        page.locator(selector).select_option(value)
    assert scan(page) == [], format_rows(scan(page))
    with page.expect_download(timeout=120000) as event:
        page.locator('#city-export-go').click()
    path = event.value.path()
    page.wait_for_function('document.getElementById("city-export-note").textContent.startsWith("Saved ")')
    page.locator('#city-export [data-panel-close]').click()
    dialog.wait_for(state='detached')
    info = page.evaluate(f'{BUILDER}.view.lastExport')
    info['download_name'] = event.value.suggested_filename
    return path.read_bytes(), info


@pytest.mark.solo
def test_city_styles_furniture_and_exports(atlas_page):
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-name').fill('Harrowgate')
    page.locator('#city-population').fill('30000')
    page.locator('#city-water').select_option('river')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    tiles_settled(page)

    # Every featured style draws its tiles; the picker lists them first.
    page.locator('#city-looks').click()
    options = page.locator('#city-style option').evaluate_all('els=>els.map(e=>e.value)')
    assert options[:len(FEATURED)] == FEATURED and len(options) >= 17
    page.keyboard.press('Escape')
    for style in FEATURED:
        page.locator('#city-looks').click()
        page.locator(f'[data-look="{style}"]').click()
        page.locator('#city-look-apply').click()
        page.wait_for_function(f'[...{BUILDER}.view.cache.keys()].some(k=>k.startsWith({json.dumps(style + "|")}))'
                               f' && {BUILDER}.view.pending.size===0', timeout=60000)

    # The map key: title, key, scale and compass, the key listing what the map shows.
    page.locator('#city-looks').click()
    page.locator('#city-style').select_option('engraved')
    page.locator('#city-look-apply').click()
    page.locator('#city-key-toggle').click()
    assert page.locator('#city-key-toggle').get_attribute('aria-pressed') == 'true'
    page.wait_for_function(f'{BUILDER}.view.legendKeys.length>3')
    keys = page.evaluate(f'{BUILDER}.view.legendKeys')
    assert 'water' in keys and any(k.startswith('ward:') for k in keys), keys
    assert scan(page) == [], format_rows(scan(page))

    # The SVG sink draws what a canvas tile draws, at three zooms.
    for z in (0, 3, 6):
        parity = page.evaluate(PARITY, [z, 'engraved'])
        assert parity['share'] <= 0.01, (z, parity)

    # PNG of the whole city at 2 m a pixel: a real PNG of the size the dialog promised.
    data, info = export(page, 'png', area='city', detail='2')
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    width, height = int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
    assert (width, height) == (info['width'], info['height']) and width > 500
    from PIL import Image
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        assert image.size == (width, height)

    # A picture's names are sized for the paper it will print on (CS-1): the dialog says how
    # tall a street name prints, at least 1.6 mm, and the export letters it so.
    page.locator('#city-export-open').click()
    page.locator('#city-export-format').select_option('png')
    page.locator('#city-export-area').select_option('city')
    page.locator('#city-export-detail').select_option('0.25')
    # Until a paper is picked, a picture keeps the screen's lettering (for screens and VTTs).
    assert page.locator('#city-export-paper').input_value() == 'screen'
    page.locator('#city-export-paper').select_option('A1')
    assert page.locator('#city-export-paper').is_visible() and page.locator('#city-export-sheets').is_hidden()
    note = page.locator('#city-export-note').inner_text()
    printed = float(re.search(r'street names ([\d.]+) mm tall', note).group(1))
    assert printed >= 1.6, note
    # A picture for a screen keeps the map's lettering; a PDF is always on paper.
    page.locator('#city-export-paper').select_option('screen')
    assert page.locator('#city-export-orientation').is_hidden()
    assert 'at the size the map shows them' in page.locator('#city-export-note').inner_text()
    page.locator('#city-export-format').select_option('pdf')
    assert page.locator('#city-export-paper').input_value() == 'A3'
    assert page.locator('#city-export-paper option[value="screen"]').evaluate('o=>o.hidden&&o.disabled')
    page.locator('#city-export [data-panel-close]').click()

    # SVG of what is on screen: well-formed, with text and patterns.
    data, info = export(page, 'svg', area='view', detail='1')
    root = ET.fromstring(data)
    assert root.tag.endswith('svg') and int(root.get('width')) == info['width']
    assert b'<text' in data and b'<path' in data

    # A two-by-two A4 poster: four vector pages.
    data, info = export(page, 'pdf', area='city', extra={'#city-export-paper': 'A4', '#city-export-sheets': '2'})
    assert data.startswith(b'%PDF-1.4') and data.rstrip().endswith(b'%%EOF')
    assert len(re.findall(rb'/Type /Page\b', data)) == 4
    startxref = int(re.search(rb'startxref\n(\d+)', data).group(1))
    assert data[startxref:startxref + 4] == b'xref'

    # A battle map of a street corner: walls from the buildings, a door in each to the street.
    page.evaluate(f'(()=>{{const v={BUILDER}.view;v.fit();v.zoomBy(25);}})()')
    tiles_settled(page)
    data, info = export(page, 'dd2vtt')
    vtt = json.loads(data)
    assert vtt['format'] == 0.3 and vtt['line_of_sight'] and vtt['portals'] and vtt['image']
    assert max(vtt['resolution']['map_size'].values()) <= 200
    assert info['doors'] == len(vtt['portals'])
    # The same corner as a picture for Owlbear Rodeo or Roll20: its squares in its name.
    data, info = export(page, 'battle-png')
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    columns, rows = info['squares']
    assert info['download_name'].endswith(f'_{columns}x{rows}.png'), info['download_name']
    assert int.from_bytes(data[16:20], 'big') % columns == 0 and int.from_bytes(data[20:24], 'big') % rows == 0

    # Panning stays inside a 60 fps budget wide, mid and close.
    for factor in (1, 6, 30):
        page.evaluate(f'(f)=>{{const v={BUILDER}.view;v.fit();if(f>1)v.zoomBy(f);}}', factor)
        tiles_settled(page)
        probe = page.evaluate(PROBE, 1.0)
        assert probe['frames'] > 20 and probe['drawP95'] < 16.7, (factor, probe)


def test_places_number_the_city_s_sights_on_the_map_and_in_an_export(atlas_page):
    """Places numbers a city's sights on the map, with their key and the greatest church's
    inset plan, and an SVG export with Numbered places carries the same key (Delta V16)."""
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-population').fill('20000')
    page.locator('#city-water').select_option('river')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    tiles_settled(page)
    page.locator('#city-places-toggle').click()
    assert page.locator('#city-places-toggle').get_attribute('aria-pressed') == 'true'
    page.wait_for_function(f'{BUILDER}.view.places.length>=5')
    places = page.evaluate(f'{BUILDER}.view.places')
    assert [p['n'] for p in places] == list(range(1, len(places) + 1))
    assert page.evaluate(f'{BUILDER}.view.inset?.ring?.length') >= 4
    assert scan(page) == [], format_rows(scan(page))
    page.locator('#city-export-open').click()
    page.locator('#city-export').wait_for()
    page.locator('#city-export-format').select_option('svg')
    page.locator('#city-export-area').select_option('city')
    page.locator('#city-export-places').check()
    assert scan(page) == [], format_rows(scan(page))
    with page.expect_download(timeout=120000) as event:
        page.locator('#city-export-go').click()
    text = event.value.path().read_text()
    # The key's heading and a keyed place's name are on the sheet.
    assert '>PLACES<' in text and places[0]['name'][:5] in text


def test_a_city_key_and_a_street_directory_print_the_plan_with_its_lists(atlas_page):
    """The city key and the street directory are PDFs: the whole city's plan with its
    lettered grid, then pages of text (Delta V16)."""
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-population').fill('40000')
    page.locator('#city-water').select_option('river')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    tiles_settled(page)
    for fmt, label in (('city-key', 'City key'), ('street-directory', 'Street directory')):
        data, info = export(page, fmt, area=None, extra={'#city-export-paper': 'A4'})
        assert data.startswith(b'%PDF-1.4') and data.rstrip().endswith(b'%%EOF')
        pages = len(re.findall(rb'/Type /Page\b', data))
        assert pages == info['pages'] and pages >= 2, (fmt, pages, info)
        assert info['download_name'].endswith(f'({label}).pdf'), info['download_name']
    assert info['streets'] > 10


@pytest.mark.viewports('desktop', reason='one real model is the point; one viewport is enough')
def test_a_walled_city_exports_as_a_3d_model(atlas_page):
    """Export › 3D model (GLB): the city's buildings, walls and ground as one binary glTF
    whose districts and lots are named nodes (web/cartovox-city-glb.js, Delta V16)."""
    import struct
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-settings-toggle').click()
    page.locator('#city-population').fill('8000')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ')
    tiles_settled(page)
    data, info = export(page, 'glb', area='city')
    magic, version, length = struct.unpack_from('<III', data, 0)
    assert magic == 0x46546C67 and version == 2 and length == len(data)
    size, kind = struct.unpack_from('<II', data, 12)
    gltf = json.loads(data[20:20 + size])
    assert kind == 0x4E4F534A and gltf['asset']['version'] == '2.0'
    names = [node['name'] for node in gltf['nodes']]
    assert 'Ground' in names and 'Districts' in names
    assert any(': lot ' in name for name in names)
    assert info['download_name'].endswith('(3D model).glb') and info['buildings'] > 50, info


@pytest.mark.viewports('desktop', reason='The two 128 px tiles and the SVG have a fixed 1:1 scale.')
def test_pen_strokes_cross_a_tile_edge_and_match_the_svg(atlas_page):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
    metrics = page.evaluate("""async () => {
      const {drawOps}=await import('./cartovox-city-paint.js');
      const {penOps,inkFor}=await import('./cartovox-city-pen.js');
      const {opsToSvg}=await import('./cartovox-city-art-svg.js');
      const style='engraved', scale=8, height=96, width=256;
      const chunk={origin:[-16,0],streets:{serial:[2,15],
        coords:[0,1,8,1,-1,5,16,7,33,5],offsets:[0,2,5]}};
      const draw=items=>penOps([{kind:'lines',layer:1,stroke:'#000000',width:.36,
        source:{chunk,cls:'streets',items}}],inkFor(style),{mmPerM:25.4*scale/96});
      const context=w=>{
        const c=new OffscreenCanvas(w,height).getContext('2d');
        c.fillStyle='#fff'; c.fillRect(0,0,w,height);
        return c;
      };
      // Independently query adjacent tiles with a one-pixel gutter. Only
      // the left tile sees feature 2. Compare both at the shared column.
      const tile=(x,items)=>{
        const c=context(129);
        drawOps(c,draw(items),{box:[x,0,x+129/scale,12],scale,style,tile:true});
        return c;
      };
      const left=tile(-16,[0,1]),right=tile(0,[1]);
      const svg=await opsToSvg(draw([0,1]),{box:[-16,0,16,12],width,height,style});
      const img=new Image(),vector=context(width);
      img.src=URL.createObjectURL(new Blob([svg],{type:'image/svg+xml'}));
      await img.decode(); vector.drawImage(img,0,0); URL.revokeObjectURL(img.src);
      function centre(c,x) {
        const pixels=c.getImageData(x,24,1,64).data;
        let mass=0,moment=0;
        for(let y=0;y<64;y++){
          const weight=255-pixels[y*4];
          mass+=weight; moment+=weight*y;
        }
        if(mass<400) throw Error('missing stroke at '+x);
        return moment/mass;
      }
      let error=0;
      for(let x=0;x<width;x++){
        const y=x<128?centre(left,x):centre(right,x-128);
        error=Math.max(error,Math.abs(y-centre(vector,x)));
      }
      return {edge:Math.abs(centre(left,128)-centre(right,0)),error};
    }""")
    assert metrics['edge'] <= .1, metrics
    assert metrics['error'] <= .5, metrics
