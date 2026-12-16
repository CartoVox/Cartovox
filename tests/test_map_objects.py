"""Map objects are portable authored artwork with reproducible tiled output."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from world import cartography as cart, map_objects as objects, render_studio as rs
from test_render_studio import world


def item(**values):
    return {**objects.DEFAULT, 'id':'stamp-1', **values}


@pytest.mark.parametrize('kind', [kind for kind in objects.SYMBOLS if kind != 'art'])
def test_symbols_render_without_seams_when_rotated_and_translucent(world, kind):
    appearance = {'objects':[item(kind=kind, size=8, aspect=1.6, angle=37, flip=True, opacity=.6)]}
    plan = rs.plan(world, resolution=512, layers=['objects'], appearance=appearance)
    source = rs.Source(world)
    whole = rs.render_tile(source, plan, 'objects', rs.tile_grid(512,512)[0])
    tiled = np.zeros_like(whole)
    cache = {}
    for tile in rs.tile_grid(512,128):
        pixels=rs.render_tile(source,plan,'objects',tile,cache=cache)
        tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
    assert np.array_equal(whole,tiled)
    assert whole[...,3].max()>0
    assert whole[...,3].max()<=153


def test_object_order_visibility_color_and_opacity_affect_export(world):
    source=rs.Source(world)
    tile=rs.tile_grid(512)[0]
    red=item(kind='rectangle',fill='#ff0000',stroke='#ff0000',size=10)
    blue=item(id='blue',kind='ellipse',fill='#0000ff',stroke='#0000ff',size=8)
    def draw(items, style=None):
        plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':items,'layer_styles':{'objects':style or {}}})
        return rs.render_tile(source,plan,'objects',tile)
    assert tuple(draw([red,blue])[128,256,:3])==(0,0,255)
    assert tuple(draw([blue,red])[128,256,:3])==(255,0,0)
    assert tuple(draw([red,{**blue,'visible':False}])[128,256,:3])==(255,0,0)
    assert not draw([{**red,'visible':False}])[...,3].any()
    assert tuple(draw([red],{'color':'#448866','opacity':.5})[128,256])==(68,136,102,128)


def test_svg_and_manifest_preserve_safe_editable_objects_without_touching_world(world,tmp_path):
    root=Path(world)
    before={p.name:hashlib.sha256(p.read_bytes()).digest() for p in root.iterdir() if p.is_file()}
    authored=[item(name='Keep <script> & town',kind='castle',angle=45),item(id='hidden',visible=False,locked=True)]
    manifest=rs.render(world,str(tmp_path/'bundle'),resolution=512,layers=['ocean','land','objects'],appearance={'objects':authored})
    assert manifest['object_svg']=='objects.svg'
    svg=ET.parse(tmp_path/'bundle/objects.svg')
    ns={'s':'http://www.w3.org/2000/svg'}
    assert svg.find('.//s:title',ns).text=='Keep <script> & town'
    assert len(svg.findall('.//s:g[@id]',ns))==2
    assert not svg.findall('.//s:script',ns)
    assert 'href' not in (tmp_path/'bundle/objects.svg').read_text()
    assert manifest['appearance']['objects']==objects.clean_objects(authored)
    restored=rs.render(world,str(tmp_path/'restored'),resolution=512,layers=['ocean','land','objects'],appearance=manifest['appearance'])
    assert np.array_equal(np.asarray(rs.flatten(manifest,str(tmp_path/'bundle'))),np.asarray(rs.flatten(restored,str(tmp_path/'restored'))))
    assert all(hashlib.sha256(root.joinpath(name).read_bytes()).digest()==digest for name,digest in before.items())


@pytest.mark.parametrize('value',[
    [item(id='../bad')],[item(kind='external.svg')],[item(fill='url(https://example.com)')],
    [item(x=-1)],[item(angle=181)],[item(size=0)],[item(visible='yes')],
    [item(opacity=float('nan'))],[item(width=True)],[item(name='')],
    [item(),item()],[item(id=f'stamp-{i}') for i in range(objects.MAX_OBJECTS + 1)],{},
])
def test_invalid_objects_are_rejected(value):
    with pytest.raises(ValueError):
        cart.clean_appearance({'objects':value},rs.LAYER_IDS)


def test_browser_validation_matches_server_catalog():
    node=shutil.which('node')
    if not node: pytest.skip('node is required')
    script='''
      const api=require(process.argv[1]),catalog=JSON.parse(process.argv[2]);
      const valid=api.validate([{id:'new',kind:'ship',x:10,angle:90}],catalog);
      for (const items of [[{id:'bad',fill:'url(x)'}],[{id:'a'},{id:'a'}],[{id:'bad',locked:'yes'}],[{id:'bad',size:0}]]) {
        let rejected=false;try{api.validate(items,catalog);}catch(_){rejected=true;}
        if(!rejected)throw Error('Accepted malformed objects');
      }
      process.stdout.write(JSON.stringify(valid));
    '''
    module=Path(__file__).resolve().parents[1]/'web/render-objects.js'
    result=subprocess.run([node,'-e',script,str(module),json.dumps(rs.catalog())],text=True,capture_output=True,check=True)
    assert json.loads(result.stdout)==objects.clean_objects([{'id':'new','kind':'ship','x':10,'angle':90}])


def png_asset(identifier='art-1',size=(24,16)):
    import base64
    import io
    from PIL import Image, ImageDraw
    buffer=io.BytesIO()
    image=Image.new('RGBA',size,(40,180,90,0))
    draw=ImageDraw.Draw(image)
    draw.rectangle((2,2,size[0]-3,size[1]-3),fill=(220,80,20,180))
    draw.ellipse((3,3,10,10),fill=(30,40,240,255))
    image.save(buffer,format='PNG')
    return {'id':identifier,'name':'My <art>','pack':'Woodland','tags':'trees, spring','data':'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode()}


@pytest.mark.parametrize('kind,texture,dash',[
    ('art','','solid'),('path','art-1','solid'),('polygon','art-1','dashed'),('polygon','','dotted'),
])
def test_custom_art_drawings_shadows_and_textures_have_no_tile_seams(world,kind,texture,dash):
    authored=item(kind=kind,asset='art-1' if kind=='art' else '',texture=texture,
                  points=[[-1,.1],[-.7,-.5],[.5,-.8],[1,.6]],size=65,aspect=1.2,
                  angle=37,flip=True,shadow=.8,shadow_blur=8,shadow_x=-13,shadow_y=11,
                  opacity=.75,width=9,dash=dash,group='my-group')
    plan=rs.plan(world,resolution=512,layers=['objects'],appearance={'objects':[authored],'assets':[png_asset()]})
    source=rs.Source(world)
    whole=rs.render_tile(source,plan,'objects',rs.tile_grid(512,512)[0])
    tiled=np.zeros_like(whole)
    cache={}
    for tile in rs.tile_grid(512,128):
        pixels=rs.render_tile(source,plan,'objects',tile,cache=cache)
        tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
    assert whole[...,3].any()
    assert np.array_equal(whole,tiled), (np.abs(whole.astype(int)-tiled.astype(int)).max(),np.count_nonzero(whole!=tiled))


def test_embedded_art_survives_bundle_and_svg_without_external_references(world,tmp_path):
    art=png_asset()
    authored=[item(kind='art',asset=art['id'],shadow=.5,group='keep'),item(id='wall',kind='path',texture=art['id'],points=[[-1,-1],[0,.5],[1,0]],dash='dashed')]
    manifest=rs.render(world,str(tmp_path/'art'),resolution=512,layers=['scene','objects'],appearance={'assets':[art],'objects':authored})
    restored=cart.clean_appearance(manifest['appearance'],rs.LAYER_IDS)
    assert restored['assets']==[art]
    root=ET.parse(tmp_path/'art/objects.svg')
    ns={'s':'http://www.w3.org/2000/svg'}
    images=root.findall('.//s:image',ns)
    assert len(images)==1 and images[0].get('href')==art['data']
    assert len(root.findall('.//s:use',ns)) == 2
    assert root.find('.//s:g[@data-group="keep"]',ns) is not None
    assert root.find('.//s:feDropShadow',ns) is not None
    assert 'flat author scene' in manifest['georeferencing']['projection']
    assert not list((tmp_path/'art').rglob('*.pgw'))


@pytest.mark.parametrize('mutation',[
    lambda a:{**a,'data':'https://example.com/art.png'},
    lambda a:{**a,'data':'data:image/svg+xml;base64,PHN2Zz4='},
    lambda a:{**a,'id':'../art'},lambda a:{**a,'name':''},
    lambda a:{**a,'data':a['data'][:-20]},
])
def test_invalid_or_external_custom_art_is_rejected(mutation):
    from world.map_art import clean_assets
    with pytest.raises(ValueError):clean_assets([mutation(png_asset())])


def test_a_png_with_a_broken_chunk_is_invalid_artwork():
    """A flipped IDAT byte is a bad picture. Pillow may report that as
    SyntaxError; the save must still refuse it as invalid artwork, and the
    browser must reject it on the chunk checksum before it decodes."""
    import base64
    from world.map_art import clean_assets
    asset = png_asset()
    raw = bytearray(base64.b64decode(asset['data'].split(',', 1)[1]))
    raw[raw.index(b'IDAT') + 8] ^= 0xff
    asset['data'] = 'data:image/png;base64,' + base64.b64encode(raw).decode()
    with pytest.raises(ValueError, match='invalid embedded PNG'):
        clean_assets([asset])
    node = shutil.which('node')
    if not node:
        pytest.skip('node required')
    script = r'''
      const api = require(process.argv[1]);
      const good = JSON.parse(process.argv[2]);
      const bad = JSON.parse(process.argv[3]);
      let decoded = 0;
      globalThis.createImageBitmap = async () => { decoded += 1; return {close(){}}; };
      (async () => {
        await api.verifyImages([good]);
        if (decoded !== 1) throw Error('a sound PNG was not decoded');
        decoded = 0;
        let refused = false;
        try { await api.verifyImages([bad]); }
        catch (error) { refused = String(error.message).includes('could not be decoded'); }
        if (!refused || decoded !== 0) throw Error('a broken chunk reached the decoder');
      })().catch(error => { console.error(error); process.exit(1); });
    '''
    subprocess.run(
        [node, '-e', script, str(Path(__file__).resolve().parents[1] / 'web' / 'render-art.js'),
         json.dumps(png_asset()), json.dumps(asset)],
        text=True, check=True)


def test_art_limits_and_missing_references_are_rejected():
    from world.map_art import clean_assets
    from world.map_art import MAX_ASSETS
    assert MAX_ASSETS == 1000 and len(clean_assets([png_asset(str(i)) for i in range(MAX_ASSETS)])) == MAX_ASSETS
    with pytest.raises(ValueError):clean_assets([png_asset(str(i)) for i in range(MAX_ASSETS + 1)])
    with pytest.raises(ValueError):clean_assets([png_asset(size=(513,16))])
    with pytest.raises(ValueError):cart.clean_appearance({'objects':[item(kind='art',asset='missing')]},rs.LAYER_IDS)
    with pytest.raises(ValueError):cart.clean_appearance({'objects':[item(texture='missing')]},rs.LAYER_IDS)
    with pytest.raises(ValueError):cart.clean_appearance({'objects':[item(kind='path',points=[[True,0],[1,0]])]},rs.LAYER_IDS)


@pytest.mark.parametrize('grid',['none','square','hex'])
def test_scene_grid_tiling_and_author_scale(world,grid):
    plan=rs.plan(world,resolution=512,layers=['scene_grid'],appearance={'scene':{'grid':grid,'columns':23,'cell_size':10,'unit':'m'}})
    source=rs.Source(world)
    whole=rs.render_tile(source,plan,'scene_grid',rs.tile_grid(512,512)[0])
    tiled=np.zeros_like(whole)
    for tile in rs.tile_grid(512,128):
        pixels=rs.render_tile(source,plan,'scene_grid',tile)
        tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
    assert np.array_equal(whole,tiled)
    assert bool(whole[...,3].any()) == (grid != 'none')
    assert plan['appearance']['scene']['cell_size']==10


def test_browser_art_drawing_and_scene_validation_match_server():
    node=shutil.which('node')
    if not node:pytest.skip('node required')
    appearance={'assets':[png_asset()],'objects':[item(kind='art',asset='art-1',shadow=.45),item(id='path',kind='path',points=[[-1,0],[1,1]],texture='art-1',dash='dotted')], 'scene':{'grid':'hex','columns':20}}
    script='''const path=require('path'),base=process.argv[1],catalog=JSON.parse(process.argv[2]),value=JSON.parse(process.argv[3]);
    value.assets=require(path.join(base,'render-art.js')).validate(value.assets);
    value.objects=require(path.join(base,'render-objects.js')).validate(value.objects,catalog,value.assets);
    value.scene=require(path.join(base,'render-scenes.js')).validate(value.scene,catalog.scene_defaults);
    process.stdout.write(JSON.stringify(value));'''
    result=subprocess.run([node,'-e',script,str(Path(__file__).resolve().parents[1]/'web'),json.dumps(rs.catalog()),json.dumps(appearance)],text=True,capture_output=True,check=True)
    clean=cart.clean_appearance(appearance,rs.LAYER_IDS)
    assert json.loads(result.stdout)=={key:clean[key] for key in appearance}


def test_scene_plan_does_not_claim_a_scientific_resolution(world):
    plan=rs.plan(world,layers=['scene','objects'])
    assert plan['honesty']['simulation'] is None
    assert 'no geographic coordinates' in plan['honesty']['statement']
    assert 'km_per_pixel' not in plan['honesty']['render']


def test_encounter_grid_can_overlay_opaque_floor_art(world,tmp_path):
    floor=item(kind='rectangle',size=100,fill='#888888',stroke='#888888')
    manifest=rs.render(world,str(tmp_path/'grid'),resolution=512,layers=['scene','objects','scene_grid'],appearance={'objects':[floor],'scene':{'columns':20,'color':'#ffffff','opacity':1}})
    pixels=np.asarray(rs.flatten(manifest,str(tmp_path/'grid')))
    assert tuple(pixels[100,256,:3])==(255,255,255)
    assert tuple(pixels[100,260,:3])==(136,136,136)


# --- a group drawn as one picture (C-4) -----------------------------------

def _pair(**extra):
    left = item(id='left', kind='rectangle', fill='#204080', stroke='#204080', size=10,
                x=48, group='g', group_path=['g'], **extra)
    right = item(id='right', kind='rectangle', fill='#204080', stroke='#204080', size=10,
                 x=52, group='g', group_path=['g'], **extra)
    return [left, right]


def _alpha(world, appearance, tile_size=512):
    plan = rs.plan(world, resolution=512, layers=['objects'], appearance=appearance)
    source = rs.Source(world)
    whole = rs.render_tile(source, plan, 'objects', rs.tile_grid(512, 512)[0])
    tiled = np.zeros_like(whole)
    cache = {}
    for tile in rs.tile_grid(512, 128):
        pixels = rs.render_tile(source, plan, 'objects', tile, cache=cache)
        tiled[tile['y']:tile['y'] + tile['height'], tile['x']:tile['x'] + tile['width']] = pixels
    assert np.array_equal(whole, tiled), 'a group composites the same whole or in tiles'
    return whole


def test_a_translucent_group_is_flattened_before_it_is_laid_down(world):
    row = 128   # through the middle of both rectangles, at y = 50%
    grouped = _alpha(world, {'objects': _pair(), 'object_groups': {'g': {'opacity': 0.5}}})[row, :, 3]
    each = _alpha(world, {'objects': _pair(opacity=0.5)})[row, :, 3]
    # Each rectangle at half opacity darkens where they overlap; the group,
    # flattened first, is one even half-opacity shape.
    shown = grouped[grouped > 0]
    assert shown.min() == shown.max() == 128
    assert each.max() > 128 and each[each > 0].min() == 128
    assert np.count_nonzero(grouped) == np.count_nonzero(each)


def test_a_group_with_default_look_draws_exactly_as_before(world):
    plain = _alpha(world, {'objects': _pair()})
    flagged = _alpha(world, {'objects': _pair(),
                             'object_groups': {'g': {'visible': True, 'locked': True}}})
    assert np.array_equal(plain, flagged)


def test_group_look_is_validated_kept_and_exported_as_one_g():
    objs = _pair()
    kept = objects.clean_groups({'g': {'opacity': 0.4, 'blend': 'multiply'},
                                 'none': {'opacity': 0.4}, 'same': {'opacity': 1, 'blend': 'normal'}}, objs)
    assert kept == {'g': {'visible': True, 'locked': False, 'opacity': 0.4, 'blend': 'multiply'}}
    for bad, message in (({'g': {'opacity': 2}}, 'opacity'), ({'g': {'opacity': True}}, 'opacity'),
                         ({'g': {'blend': 'erase'}}, 'blend')):
        with pytest.raises(ValueError, match=message):
            objects.clean_groups(bad, objs)
    assert objects.composite_chain(objs[0], kept) == ['g']
    assert objects.composite_chain(objs[0], {}) == []
    svg = ET.fromstring(objects.svg_document({'objects': objs, 'object_groups': kept}, 1000, 500))
    composite = svg.find(".//*[@data-composite-group='g']")
    assert composite.attrib['opacity'] == '0.4' and 'mix-blend-mode:multiply' in composite.attrib['style']
    assert [child.attrib['id'] for child in composite] == ['object-left', 'object-right']


def test_the_browser_keeps_and_nests_group_looks_like_the_server():
    objs = _pair()
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(['node', '-e', """
      const api=require(process.argv[1]),items=JSON.parse(process.argv[2]);
      const kept=api.validateGroups({g:{opacity:0.4,blend:'multiply'},none:{opacity:0.4},same:{opacity:1,blend:'normal'}},items);
      const errors=[{g:{opacity:2}},{g:{opacity:true}},{g:{blend:'erase'}}].map(v=>{try{api.validateGroups(v,items);return null;}catch(e){return e.message;}});
      process.stdout.write(JSON.stringify({kept,errors,chain:api.compositeChain(items[0],kept),none:api.compositeChain(items[0],{})}));
    """, str(root / 'web/render-objects.js'), json.dumps(objs)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out['kept'] == objects.clean_groups({'g': {'opacity': 0.4, 'blend': 'multiply'},
                                                'none': {'opacity': 0.4}, 'same': {'opacity': 1, 'blend': 'normal'}}, objs)
    assert all(out['errors']) and out['chain'] == ['g'] and out['none'] == []


# --- line ends and corners (walls and roads that meet properly) -------------

def _vee(**extra):
    # A path that climbs to a sharp peak in the middle of the sheet.
    return item(id='vee', kind='path', points=[[-1, 0.8], [0, -0.8], [1, 0.8]], size=20,
                width=30, fill='none', stroke='#204080', **extra)


def _top_row(world, **extra):
    alpha = _alpha(world, {'objects': [_vee(**extra)]})[..., 3]
    return int(np.argmax((alpha > 0).any(axis=1)))


def test_sharp_corners_reach_past_round_ones_and_bevels_stop_short(world):
    miter, round_, bevel = (_top_row(world, join=join) for join in ('miter', 'round', 'bevel'))
    assert miter < round_ < bevel


def test_default_ends_and_corners_draw_exactly_as_before(world):
    automatic = _alpha(world, {'objects': [_vee()]})
    assert objects.DEFAULT['cap'] == 'auto' and objects.DEFAULT['join'] == 'round'
    assert np.array_equal(automatic, _alpha(world, {'objects': [_vee(cap='round')]}))


def test_square_ends_reach_half_a_width_past_flat_ones():
    flat = objects.stroke_polygons([(0, 0), (100, 0)], 10, 'miter', 'butt')
    square = objects.stroke_polygons([(0, 0), (100, 0)], 10, 'miter', 'square')
    xs = lambda shapes: [x for _kind, points in shapes for x, _y in points]
    assert (min(xs(flat)), max(xs(flat))) == (0, 100)
    assert (min(xs(square)), max(xs(square))) == (-5, 105)


def test_a_needle_corner_is_bevelled_where_svg_would_bevel_it():
    # Nearly doubling back: the miter would be ~38 widths long, past SVG's 4.
    needle = objects.stroke_polygons([(0, 0), (100, 0), (0, 3)], 10, 'miter', 'butt')
    corner = [points for kind, points in needle[2:] if kind == 'polygon']
    assert len(corner) == 1 and len(corner[0]) == 3
    # A right angle is well inside the limit and gets its point.
    square = objects.stroke_polygons([(0, 0), (100, 0), (100, 100)], 10, 'miter', 'butt')
    tip = [points for kind, points in square[2:] if kind == 'polygon'][0]
    assert len(tip) == 4 and max(x for x, _y in tip) == pytest.approx(105)


def test_a_closed_outline_turns_its_last_corner_too():
    ring = objects.stroke_polygons([(0, 0), (100, 0), (100, 100), (0, 100)], 10,
                                   'miter', 'butt', ring=True)
    assert sum(kind == 'polygon' for kind, _points in ring) == 8   # four sides, four corners


@pytest.mark.parametrize('bad', [{'cap': 'arrow'}, {'join': 'curly'}])
def test_unknown_ends_and_corners_are_refused(bad):
    with pytest.raises(ValueError):
        cart.clean_appearance({'objects': [_vee(**bad)]}, rs.LAYER_IDS)


def test_ends_and_corners_reach_the_svg_export(world, tmp_path):
    plan = rs.render(world, str(tmp_path / 'b'), resolution=512, layers=['ocean', 'objects'],
                     appearance={'objects': [_vee(join='miter', cap='square')]})
    svg = (tmp_path / 'b' / 'objects.svg').read_text()
    assert 'stroke-linejoin="miter"' in svg and 'stroke-linecap="square"' in svg
    assert 'stroke-miterlimit="4"' in svg
    assert plan


def test_the_browser_checks_ends_and_corners_like_the_server():
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required')
    script = '''
      const api=require(process.argv[1]),catalog=JSON.parse(process.argv[2]);
      const valid=api.validate([{id:'wall',kind:'path',points:[[-1,0],[0,-1],[1,0]],cap:'square',join:'miter'}],catalog);
      for (const bad of [{cap:'arrow'},{join:'curly'}]) {
        let rejected=false;try{api.validate([{id:'x',kind:'path',...bad}],catalog);}catch(_){rejected=true;}
        if(!rejected)throw Error('Accepted an unknown end or corner');
      }
      process.stdout.write(JSON.stringify(valid));
    '''
    module = Path(__file__).resolve().parents[1] / 'web/render-objects.js'
    result = subprocess.run([node, '-e', script, str(module), json.dumps(rs.catalog())],
                            text=True, capture_output=True, check=True)
    assert json.loads(result.stdout) == objects.clean_objects([
        {'id': 'wall', 'kind': 'path', 'points': [[-1, 0], [0, -1], [1, 0]],
         'cap': 'square', 'join': 'miter'}])


# --- floors (a scene shows, renders and exports one floor at a time) --------

def _floors(level):
    upper = {**objects.LAYER_DEFAULT, 'id': 'upper', 'name': 'Floor 1 up', 'level': 1}
    ground_box = item(id='ground-box', kind='rectangle', fill='#204080', stroke='#204080', size=10, x=30)
    upper_box = item(id='upper-box', kind='rectangle', fill='#204080', stroke='#204080', size=10, x=70,
                     layer='upper')
    from world.cartography import DEFAULTS
    return {'objects': [ground_box, upper_box],
            'object_layers': [dict(objects.LAYER_DEFAULT), upper],
            'scene': {**DEFAULTS['scene'], 'level': level}}


def test_a_scene_renders_the_floor_it_shows_and_no_other(world):
    row = 128
    ground = _alpha(world, _floors(0))[row, :, 3]
    upper = _alpha(world, _floors(1))[row, :, 3]
    assert ground[:256].any() and not ground[256:].any()     # the ground box at x 30%
    assert upper[256:].any() and not upper[:256].any()       # the upper box at x 70%


def test_an_object_on_another_floor_is_not_visible_anywhere():
    appearance = _floors(0)
    shown = {entry['id']: objects.effective(entry, appearance)['visible'] for entry in appearance['objects']}
    assert shown == {'ground-box': True, 'upper-box': False}
    appearance['scene']['level'] = 1
    assert objects.effective(appearance['objects'][1], appearance)['visible']


@pytest.mark.parametrize('level', [1.5, 11, -6, True, '2'])
def test_floor_numbers_are_whole_and_in_range(level):
    from world.map_scene import clean
    layers = [dict(objects.LAYER_DEFAULT), {**objects.LAYER_DEFAULT, 'id': 'x', 'name': 'X', 'level': level}]
    with pytest.raises(ValueError):
        objects.clean_layers(layers, [])
    with pytest.raises(ValueError):
        clean({'level': level})


def test_the_browser_checks_floors_like_the_server():
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required')
    script = '''
      const api=require(process.argv[1]),scenes=require(process.argv[2]),catalog=JSON.parse(process.argv[3]);
      const layers=api.validateLayers([{id:'base',name:'Base',visible:true,locked:false},
        {id:'up',name:'Up',visible:true,locked:false,level:2}]);
      let rejected=false;try{api.validateLayers([{id:'base',name:'Base',visible:true,locked:false,level:1.5}]);}catch(_){rejected=true;}
      if(!rejected)throw Error('Accepted a fractional floor');
      const scene=scenes.validate({level:'-1'},catalog.scene_defaults);
      rejected=false;try{scenes.validate({level:11},catalog.scene_defaults);}catch(_){rejected=true;}
      if(!rejected)throw Error('Accepted a floor out of range');
      process.stdout.write(JSON.stringify({levels:layers.map(l=>l.level),scene:scene.level}));
    '''
    root = Path(__file__).resolve().parents[1] / 'web'
    result = subprocess.run([node, '-e', script, str(root / 'render-objects.js'), str(root / 'render-scenes.js'),
                             json.dumps(rs.catalog())], text=True, capture_output=True, check=True)
    assert json.loads(result.stdout) == {'levels': [0, 2], 'scene': -1}
