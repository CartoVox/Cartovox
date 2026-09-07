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


@pytest.mark.parametrize('kind', list(objects.SYMBOLS))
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
    [item(),item()],[item(id=f'stamp-{i}') for i in range(201)],{},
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
