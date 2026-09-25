"""Full-detail references are bounded, portable and consistent across tiles."""
import base64
import io
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
import numpy as np
import pytest
from PIL import Image,ImageDraw
from world import map_reference as ref, map_objects, map_documents as docs, scene_projects as scenes, render_studio as rs
from test_map_objects import item


def sample(width=1200,height=600):
    image=Image.new('RGBA',(width,height),(180,200,220,180));draw=ImageDraw.Draw(image)
    draw.rectangle((0,0,width//2,height//2),fill=(240,120,30,255))
    out=io.BytesIO();image.save(out,format='PNG')
    return dict(ref.DEFAULT,name='Reference coast',data=ref.PREFIX+base64.b64encode(out.getvalue()).decode(),width=width,height=height)


def js(script,value):
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run(['node','-e',"const assert=require('node:assert/strict'),api=require(process.argv[1]),value=JSON.parse(process.argv[2]);"+script,str(root/'web/render-reference.js'),json.dumps(value)],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout) if result.stdout else None


def test_full_dimensions_and_fit_agree_between_client_and_server():
    value=sample();assert ref.clean(value)==value
    result=js("assert.deepEqual(api.validate(value),value);process.stdout.write(JSON.stringify([500,1000,1500,2000].map(h=>api.bounds(api.fit(value,h),h))));",value)
    for height,box in zip([500,1000,1500,2000],result):
        assert box['width']/box['height']==2
        assert box['width']<=1000 and box['height']<=height
        assert box['x']+box['width']/2==500
        assert box['y']+box['height']/2==height/2


@pytest.mark.parametrize('updates',[{'width':1},{'data':'data:image/png;base64,a==='},{'data':{}},{'opacity':True},{'opacity':2},{'x':-1},{'width_percent':0},{'visible':0},{'source_format':'svg'},{'name':'bad\x00name'},{'unexpected':1},{'rotation':True},{'rotation':181},{'rotation':'90'}])
def test_invalid_references_rejected_by_both_validators(updates):
    value={**sample(),**updates}
    with pytest.raises(ValueError):ref.clean(value)
    js('assert.throws(()=>api.validate(value));',value)


def test_animation_and_oversize_rejected():
    image=Image.new('RGBA',(16,16),'red');other=Image.new('RGBA',(16,16),'blue');out=io.BytesIO()
    image.save(out,format='PNG',save_all=True,append_images=[other],duration=100)
    value={**sample(16,16),'data':ref.PREFIX+base64.b64encode(out.getvalue()).decode()}
    with pytest.raises(ValueError):ref.clean(value)
    js('assert.throws(()=>api.validate(value),/Animated/);',value)
    value=sample(8193,1)
    with pytest.raises(ValueError):ref.clean(value)
    js('assert.throws(()=>api.validate(value),/8192/);',value)


def test_reference_blob_versions_copy_and_scene_backup(tmp_path,monkeypatch):
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Reference scene');folder=scenes.resolve(scene['id'])
    value=docs.read_document(folder,'composition');original=sample()
    value['settings']['appearance']['reference']=original;saved=docs.save_document(folder,value)
    blobs=list((folder/'map_documents').glob('document-*.png'));assert len(blobs)==1
    assert all(ref.PREFIX not in p.read_text() for p in (folder/'map_documents').glob('snapshot-*.json'))
    value=saved;value['settings']['appearance']['reference']=None;docs.save_document(folder,value)
    assert blobs[0].exists()  # retained version still owns the image
    assert docs.read_document(folder,'composition',saved['revision'])['settings']['appearance']['reference']==original
    restored=scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    assert docs.read_document(scenes.resolve(restored['id']),'composition',saved['revision'])['settings']['appearance']['reference']==original
    blobs[0].write_bytes(b'broken')
    with pytest.raises(ValueError,match='damaged'):docs.read_document(folder,'composition',saved['revision'])


@pytest.mark.parametrize('rotation',[0,37,90,-135])
@pytest.mark.parametrize('canvas',['wide','square','portrait'])
def test_reference_export_tiles_and_svg_preserve_aspect_and_guide_exclusion(tmp_path,monkeypatch,canvas,rotation):
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Render reference');folder=scenes.resolve(scene['id'])
    value={**sample(64,32),'width_percent':73,'x':43,'y':55,'opacity':.7,'export':True,'visible':False,'rotation':rotation}
    appearance={'reference':value,'objects':[],'scene':{'space':'local','canvas':canvas}}
    plan=rs.plan(str(folder),resolution=512,layers=['objects'],appearance=appearance)
    width,height=(plan['resolution'][k] for k in ('width','height'))
    whole=rs.render_tile(None,plan,'objects',rs.tile_grid(width,max(width,height),height=height)[0])
    tiled=np.zeros_like(whole);cache={}
    for tile in rs.tile_grid(width,128,height=height):
        pixels=rs.render_tile(None,plan,'objects',tile,cache=cache)
        tiled[tile['y']:tile['y']+tile['height'],tile['x']:tile['x']+tile['width']]=pixels
    assert np.array_equal(whole,tiled) and whole[...,3].max()>0
    svg=ET.fromstring(map_objects.svg_document(plan['appearance'],width,height))
    image=svg.find(".//*[@id='reference-map']");assert image is not None
    assert float(image.attrib['width'])/float(image.attrib['height'])==2
    assert image.attrib['transform'].startswith(f'rotate({rotation} ')
    appearance['reference']={**value,'export':False,'visible':True}
    excluded=rs.plan(str(folder),resolution=512,layers=['objects'],appearance=appearance)
    assert not rs.render_tile(None,excluded,'objects',rs.tile_grid(width,max(width,height),height=height)[0])[...,3].any()
    assert 'reference-map' not in map_objects.svg_document(excluded['appearance'],width,height)


def test_jpeg_header_limits_before_decode():
    stream=io.BytesIO();Image.new('RGB',(1200,600),'white').save(stream,format='JPEG')
    encoded=base64.b64encode(stream.getvalue()).decode()
    result=js("process.stdout.write(JSON.stringify(api.jpegSize(Uint8Array.from(atob(value),c=>c.charCodeAt(0)))));",encoded)
    assert result==dict(width=1200,height=600)
    js("assert.throws(()=>api.jpegSize(Uint8Array.from([1,2,3,4])),/PNG or JPEG/);",None)


def test_pixel_budget_and_eraser_preserve_reference_underlay(tmp_path,monkeypatch):
    value=sample(4001,4000)
    with pytest.raises(ValueError):ref.clean(value)
    js('assert.throws(()=>api.validate(value),/16 million/);',value)
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Reference underlay');folder=scenes.resolve(scene['id'])
    value={**sample(64,32),'export':True,'opacity':1}
    appearance={'reference':value,'objects':[],'scene':{'space':'local','canvas':'square'}}
    plan=rs.plan(str(folder),resolution=512,layers=['objects'],appearance=appearance)
    tile=rs.tile_grid(512,512)[0];baseline=rs.render_tile(None,plan,'objects',tile)
    appearance['objects']=[item(kind='rectangle',size=100,aspect=1,blend='erase')]
    erase=rs.plan(str(folder),resolution=512,layers=['objects'],appearance=appearance)
    assert np.array_equal(rs.render_tile(None,erase,'objects',tile),baseline)
    svg=ET.fromstring(map_objects.svg_document(erase['appearance'],512,512))
    # Erase masks are confined to the artwork sibling, never around the reference.
    image=svg.find(".//*[@id='reference-map']")
    parent=next(node for node in svg.iter() if image in list(node))
    assert 'mask' not in parent.attrib


def test_browser_presets_deduplicate_reference_and_round_trip():
    js("""
    const recipes=require(process.argv[1].replace('render-reference.js','render-recipes.js'));
    const entry={settings:{appearance:{assets:[],reference:value}}};
    const store={recipes:[entry,entry],recent:[{recipe:entry}]};
    const packed=recipes.packStore(store);
    assert.equal(Object.keys(packed.art).length,1);
    assert.ok(packed.store.recipes[0].settings.appearance.reference.data.startsWith('art:'));
    assert.deepEqual(recipes.unpackStore(packed.store,packed.art),store);
    assert.equal(store.recipes[0].settings.appearance.reference.data,value.data);
    """,sample())



def test_legacy_reference_defaults_to_zero_rotation():
    value=sample();value.pop('rotation')
    assert ref.clean(value)['rotation']==0
    js('assert.equal(api.validate(value).rotation,0);',value)


@pytest.mark.parametrize('height',[500,1000,2000])
def test_landmark_alignment_geometry_and_rotated_fit(height):
    value=sample();value['rotation']=17
    js("""
    const height="""+str(height)+""";
    const original=JSON.stringify(value),center={x:500,y:height/2};
    const points=[{x:400,y:center.y},{x:600,y:center.y},{x:450,y:center.y-50},{x:450,y:center.y+50}];
    const result=api.align(value,height,points);
    assert.ok(Math.abs(result.rotation-107)<1e-8);
    assert.ok(Math.abs(result.width_percent-50)<1e-8);
    for(let i=0;i<2;i++){
      const a=api.imagePoint(value,height,points[i]),b=api.imagePoint(result,height,points[i+2]);
      assert.ok(Math.abs(a.x-b.x)<1e-8&&Math.abs(a.y-b.y)<1e-8);
    }
    assert.equal(JSON.stringify(value),original);
    for(const angle of [0,37,90,-135]){
      const spec=api.fit({...value,rotation:angle},height),box=api.bounds(spec,height),a=angle*Math.PI/180;
      assert.ok(Math.abs(Math.cos(a))*box.width+Math.abs(Math.sin(a))*box.height<=1000+1e-9);
      assert.ok(Math.abs(Math.sin(a))*box.width+Math.abs(Math.cos(a))*box.height<=height+1e-9);
    }
    assert.throws(()=>api.align(value,height,[points[0],points[0],...points.slice(2)]),/distinct/);
    assert.throws(()=>api.align(value,height,[...points.slice(0,2),points[2],points[2]]),/distinct/);
    assert.throws(()=>api.align(value,height,[{x:-1,y:0},...points.slice(1)]),/inside/);
    assert.throws(()=>api.align(value,height,[{x:499,y:height/2},{x:501,y:height/2},{x:0,y:height/2},{x:1000,y:height/2}]),/limits/);
    """,value)


def test_clockwise_quarter_turn_samples_expected_quadrant():
    value={**sample(80,40),'export':True,'opacity':1,'rotation':90}
    pixels=ref.render(value,200,200,(200,200),(0,0),{})
    # Orange upper-left source quadrant becomes upper-right after clockwise rotation.
    assert pixels.getpixel((125,50))==(240,120,30,255)
    assert pixels.getpixel((75,150))==pytest.approx((180,200,220,180),abs=1)  # premultiplied-alpha resampling rounding


# --- what the source file said about itself (D-7) --------------------------

def _file_bytes(fmt):
    from PIL import PngImagePlugin
    image=Image.new('RGB',(40,20),(200,180,150));out=io.BytesIO()
    if fmt=='png':
        info=PngImagePlugin.PngInfo()
        info.add_text('Title','Coast of Veyra');info.add_text('Author','Ada Mercer')
        info.add_text('Copyright','2026 Ada Mercer');info.add_text('Software','Inkarnate')
        info.add_text('Ignored','not a field we keep')
        info.add_itxt('Description','Fjordså and the Whîle Sea','en','Description')
        image.save(out,format='PNG',pnginfo=info,dpi=(300,300))
    else:
        exif=Image.Exif()
        exif[0x013B]='Ada Mercer';exif[0x8298]='Copyright 2026 Ada Mercer'
        exif[0x0131]='Wonderdraft 1.1';exif[0x010E]='Northern reaches';exif[0x0132]='2026:09:01 10:00:00'
        image.save(out,format='JPEG',exif=exif,dpi=(150,150))
    return base64.b64encode(out.getvalue()).decode()


@pytest.mark.parametrize('fmt,expected',[
    ('png',{'title':'Coast of Veyra','author':'Ada Mercer','copyright':'2026 Ada Mercer',
            'software':'Inkarnate','description':'Fjordså and the Whîle Sea','dpi':[300.0,300.0]}),
    ('jpeg',{'author':'Ada Mercer','copyright':'Copyright 2026 Ada Mercer','software':'Wonderdraft 1.1',
             'description':'Northern reaches','created':'2026:09:01 10:00:00','dpi':[150.0,150.0]}),
])
def test_a_references_own_metadata_is_read_and_kept(fmt,expected):
    found=js("process.stdout.write(JSON.stringify(api.readMetadata(Uint8Array.from(Buffer.from(value.b64,'base64')),value.fmt)));",
             {'b64':_file_bytes(fmt),'fmt':fmt})
    assert found==expected
    value={**sample(),'metadata':found}
    assert ref.clean(value)==value
    js('assert.deepEqual(api.validate(value),value);',value)
    line=js('process.stdout.write(JSON.stringify(api.describeMetadata(value.metadata)));',value)
    assert line.startswith('Kept from the file: ') and 'Ada Mercer' in line
    assert ('300 dpi' in line) if fmt=='png' else ('made with Wonderdraft 1.1' in line)


def test_a_file_that_says_nothing_adds_no_metadata():
    image=Image.new('RGB',(8,8),'red');out=io.BytesIO();image.save(out,format='PNG')
    found=js("process.stdout.write(JSON.stringify(api.readMetadata(Uint8Array.from(Buffer.from(value,'base64')),'png')??null));",
             base64.b64encode(out.getvalue()).decode())
    assert found is None


@pytest.mark.parametrize('metadata',[{},{'camera':'x'},{'title':''},{'title':' padded '},{'title':'a\x07b'},
                                     {'title':'x'*301},{'title':3},{'dpi':[0,300]},{'dpi':[300]},
                                     {'dpi':'300'},{'dpi':[True,300]},[]])
def test_bad_metadata_is_refused_by_both_validators(metadata):
    value={**sample(),'metadata':metadata}
    with pytest.raises(ValueError):ref.clean(value)
    js('assert.throws(()=>api.validate(value));',value)


def test_exported_artwork_carries_the_source_metadata():
    spec={**sample(),'export':True,'metadata':{'title':'Coast of Veyra','dpi':[300,300]}}
    root=ET.Element('svg');ref.svg(root,spec,1000,500)
    node=root.find(".//metadata[@id='reference-source-metadata']")
    assert node is not None and json.loads(node.text)=={'title':'Coast of Veyra','dpi':[300,300]}
