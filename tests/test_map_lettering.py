"""Caption shapes, copied paths, editable export and bounded import validation."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from world import map_lettering as lettering, cartography, render_studio as rs
from test_render_studio import world


def caption(**values):
    return {**lettering.DEFAULT,'text':'The Northern Isles',**values}


@pytest.mark.parametrize('spec',[
    {'angle':37},{'curve':125},{'curve':-160,'angle':-47,'spacing':.12},
    {'path':[[-25,2],[-10,-8],[10,5],[25,0]],'angle':20},
    {'path':[[15,0],[0,-10],[-15,0]],'path_offset':10,'spacing':.4},
    {'path':[[-1,0],[1,0]],'size':4},
    {'text':'Îles du Cafe\u0301','curve':100,'font':'italic'},
])
def test_rotated_curved_and_path_captions_are_identical_across_tiles(world,spec):
    appearance={'page_labels':[caption(**{'x':50,'y':50,'size':2,**spec})]}
    plan=rs.plan(world,resolution=512,layers=['captions'],appearance=appearance)
    source=rs.Source(world)
    whole=rs.render_tile(source,plan,'captions',rs.tile_grid(512,512)[0])
    stitched=np.zeros_like(whole);cache={}
    for tile in rs.tile_grid(512,128):
        pixels=rs.render_tile(source,plan,'captions',tile,cache=cache)
        stitched[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
    assert np.array_equal(whole,stitched)
    assert whole[...,3].any()
    assert cache.get('caption_glyph_bytes',0)<=lettering.GLYPH_CACHE_BYTES


def test_arc_direction_spacing_and_copied_path_fit():
    appearance={'layer_styles':{}}
    up=lettering.layout(caption(curve=120),appearance,1000,500,{})
    down=lettering.layout(caption(curve=-120),appearance,1000,500,{})
    assert up['glyphs'][0]['y']>up['center'][1]
    assert down['glyphs'][0]['y']<down['center'][1]
    spaced=lettering.layout(caption(spacing=.3),appearance,1000,500,{})
    assert spaced['length']>up['length']
    fitted=lettering.layout(caption(path=[[-1,0],[1,0]],size=4),appearance,1000,500,{})
    assert fitted['fit']<.1
    assert all(490<=glyph['x']<=510 for glyph in fitted['glyphs'])
    assert lettering.notes({'page_labels':[caption(path=[[-1,0],[1,0]],size=4)]},1000,500)


def test_semantic_path_labels_stay_upright_and_can_clear_the_feature_line():
    appearance = {'layer_styles': {}}
    reverse = caption(role='river', source='river:R1', path=[[20, 0], [0, 0], [-20, 0]],
                      path_shift=-1)
    upright = lettering.layout(reverse, appearance, 1000, 500, {})
    upside_down = lettering.layout({**reverse, 'upright': False, 'path_shift': 0}, appearance, 1000, 500, {})
    assert all(-90 <= glyph['angle'] <= 90 for glyph in upright['glyphs'])
    assert any(abs(glyph['angle']) > 90 for glyph in upside_down['glyphs'])
    assert all(glyph['y'] < upright['center'][1] for glyph in upright['glyphs'])
    assert lettering.notes({'page_labels': [caption(role='road')]}, 1000, 500)[0].startswith(
        'Caption 1 is a road label without a path')


def test_semantic_straight_caption_uses_the_same_role_ink_as_svg():
    record = caption(text='Lume', role='river', size=2)
    appearance = {'page_labels': [record], 'layer_styles': {}}
    window = type('Window', (), {
        'plan': {'resolution': {'width': 600, 'height': 300},
                 'appearance': appearance},
        'size': (600, 300), 'origin': (0, 0),
    })()
    pixels = lettering.render(window, {})
    expected = np.array([53, 95, 120])
    assert np.any(np.all(pixels[..., :3] == expected, axis=-1))
    assert '#355f78' in lettering.svg_document(appearance, 600, 300)


def test_combining_marks_stay_with_their_letter():
    assert lettering.clusters('Cafe\u0301')==['C','a','f','e\u0301']


@pytest.mark.parametrize('value',[
    caption(angle=True),caption(curve=181),caption(spacing=-1),caption(font='../../font'),
    caption(path=[[0,0]]),caption(path=[[0,0],[0,0]]),caption(path=[[False,0],[1,1]]),
    caption(path=[[0,0],[float('nan'),1]]),caption(path=[[0,0],[401,1]]),
    caption(path=[[i,0] for i in range(257)]),caption(path_offset=101),caption(path_shift=5),
    caption(role='ocean'),caption(source='../river'),caption(upright='yes'),
    caption(text='<bad>\nname'),caption(text='مرحبا',spacing=.1),caption(text='नदी',spacing=.1),
])
def test_invalid_caption_geometry_is_rejected(value):
    with pytest.raises(ValueError):cartography.clean_appearance({'page_labels':[value]},rs.LAYER_IDS)


def test_straight_contextual_text_remains_allowed(world):
    plan=rs.plan(world,resolution=512,layers=['captions'],appearance={'page_labels':[{'text':'مرحبا بالعالم'}]})
    pixels=rs.render_tile(rs.Source(world),plan,'captions',rs.tile_grid(512,512)[0])
    assert pixels[...,3].any()


def test_svg_and_manifest_preserve_safe_caption_text_and_leave_world_unchanged(world,tmp_path):
    before={p.name:hashlib.sha256(p.read_bytes()).digest() for p in Path(world).iterdir() if p.is_file()}
    records=[caption(text='The <North> & Isles',curve=100,angle=-15,spacing=.1),caption(text='Winding road',role='road',source='route:road_1',path=[[-15,0],[0,8],[15,0]],font='italic',path_shift=-.5)]
    appearance={'page_labels':records,'layer_styles':{'captions':{'opacity':.6,'color':'#336699','halo_color':'#fff0cc','halo_width':2}}}
    first=rs.render(world,str(tmp_path/'first'),resolution=512,layers=['ocean','land','captions'],appearance=appearance)
    assert first['caption_svg']=='captions.svg'
    root=ET.parse(tmp_path/'first/captions.svg');ns={'s':'http://www.w3.org/2000/svg'}
    assert len(root.findall('.//s:g[@id]',ns))==2
    assert root.find('.//s:title',ns).text=='The <North> & Isles'
    assert root.findall('.//s:tspan[@rotate]',ns)
    assert root.findall('.//s:g[@data-label-role="road"]',ns)
    assert root.findall('.//s:g[@data-source="route:road_1"]',ns)
    assert not root.findall('.//s:script',ns)
    assert 'href=' not in (tmp_path/'first/captions.svg').read_text()
    second=rs.render(world,str(tmp_path/'second'),resolution=512,layers=['ocean','land','captions'],appearance=first['appearance'])
    assert np.array_equal(np.asarray(rs.flatten(first,str(tmp_path/'first'))),np.asarray(rs.flatten(second,str(tmp_path/'second'))))
    assert all(hashlib.sha256(Path(world,name).read_bytes()).digest()==digest for name,digest in before.items())


def test_browser_validation_and_copied_path_match_backend():
    node=shutil.which('node')
    if not node:pytest.skip('node required')
    catalog=rs.catalog();module=Path(__file__).resolve().parents[1]/'web/render-lettering.js'
    records=[caption(angle=45,curve=-120,spacing=.2),caption(path=[[-15,0],[0,-8],[15,0]],font='italic')]
    script='''const api=require(process.argv[1]),catalog=JSON.parse(process.argv[2]),input=JSON.parse(process.argv[3]);
      const object={...catalog.object_defaults,kind:'path',points:[[-1,0],[0,-1],[1,0]],angle:90,flip:true,size:20,aspect:2};
      const before=JSON.stringify(object),path=api.copyPath(object,catalog);object.points[0][0]=0;
      const rejected=[];for(const patch of [{angle:true},{curve:181},{path:[[0,0],[0,0]]},{path:[[false,0],[1,1]]},{text:'مرحبا',spacing:.2},{role:'ocean'},{source:'../river'},{upright:'yes'},{path_shift:5}]){try{api.validate([{...input[0],...patch}]);rejected.push(false);}catch(_){rejected.push(true);}}
      const preset=api.preset({...input[1],role:'river'});
      process.stdout.write(JSON.stringify({captions:api.validate(input),path,rejected,preset}));'''
    result=subprocess.run([node,'-e',script,str(module),json.dumps(catalog),json.dumps(records)],text=True,capture_output=True,check=True)
    value=json.loads(result.stdout)
    assert value['captions']==lettering.clean_captions(records)
    assert np.allclose(value['path'],[[0,20],[10,0],[0,-20]])
    assert all(value['rejected'])
    assert value['preset']['font']=='italic' and value['preset']['path_shift']==-.7


@pytest.mark.parametrize('spec',[
 {'text':'مرحبا بالعالم','curve':120},
 {'text':'नदी और पर्वत','curve':-80,'angle':20},
 {'text':'שלום עולם','path':[[-22,0],[0,-5],[22,0]],'path_shift':-.5},
 {'text':'مرحبا River 123','angle':35},
 {'text':'แม่น้ำ','curve':45},
 {'text':'ទន្លេ','path':[[-20,0],[20,0]]},
])
def test_contextual_runs_preserve_joining_and_tile_parity(world,spec):
    record=caption(x=50,y=50,size=3,**spec)
    appearance={'page_labels':[record]}
    plan=rs.plan(world,resolution=512,layers=['captions'],appearance=appearance)
    source=rs.Source(world)
    whole=rs.render_tile(source,plan,'captions',rs.tile_grid(512,512)[0])
    stitched=np.zeros_like(whole);cache={}
    for tile in rs.tile_grid(512,128):
        pixels=rs.render_tile(source,plan,'captions',tile,cache=cache)
        stitched[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
    assert np.array_equal(whole,stitched)
    assert np.count_nonzero(whole[...,3])>30
    assert cache['contextual_mask_bytes']<=lettering.GLYPH_CACHE_BYTES
    root=ET.fromstring(lettering.svg_document(plan['appearance'],512,256))
    ns={'s':'http://www.w3.org/2000/svg'}
    assert not root.findall('.//s:tspan',ns)
    if record['path'] or record['curve']:
        texts=root.findall('.//s:textPath',ns)
        assert len(texts)==2 and all(t.text==record['text'] for t in texts)
        assert all(t.get('href').startswith('#caption-path-') for t in texts)


def test_contextual_shaper_uses_joined_forms_and_keeps_latin_digits_in_order():
    from world.contextual_lettering import shape,visual_runs
    font=rs._font_for({},40,'serif')
    joined=shape('لا',font,40)
    isolated=[shape(c,font,40) for c in 'لا']
    # This Noto family builds lam-alef from two joining forms rather than one glyph.
    assert [g['id'] for g in joined['glyphs']] != [g['id'] for r in reversed(isolated) for g in r['glyphs']]
    assert joined['length'] < sum(r['length'] for r in isolated)
    assert all(g['id'] for g in joined['glyphs'])
    runs=visual_runs('مرحبا River 123',font.path)
    assert any('River 123' in r['text'] for r in runs)
    assert all('ابحرم' not in r['text'] for r in runs)


def test_contextual_role_presets_use_zero_tracking_and_curved_geometry():
    module=Path(__file__).resolve().parents[1]/'web/render-lettering.js'
    result=subprocess.run(['node','-e',
      "const a=require(process.argv[1]);console.log(JSON.stringify(a.preset({text:'مرحبا',role:'region'})))",
      str(module)],text=True,capture_output=True,check=True)
    value=json.loads(result.stdout)
    assert value['spacing']==0 and value['curve']==-18
    assert lettering.clean_captions([value])==[value]


def test_contextual_fonts_match_pinned_offline_sources():
    from world.contextual_lettering import FONT_DIR,FALLBACKS
    sources=json.loads((FONT_DIR/'contextual-sources.json').read_text())
    assert len(sources['files'])==10
    for row in sources['files']:
        assert hashlib.sha256((FONT_DIR/row['file']).read_bytes()).hexdigest()==row['sha256']
        assert row['source'].startswith('https://raw.githubusercontent.com/')
    assert all(p.is_file() for p in FALLBACKS)


def test_contextual_mask_bounds_long_high_resolution_captions():
    from world.contextual_lettering import shape,mask,MAX_MASK_PIXELS
    run=shape('مرحبا '*24,rs._font_for({},400,'serif'),400)
    pixels,scale,_=mask(run,30)
    assert pixels.nbytes<=MAX_MASK_PIXELS
    assert 0<scale<1 and pixels.any()
