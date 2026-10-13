"""Style snapshots transfer explicit appearance groups while preserving authored content."""
import json
import subprocess
from pathlib import Path
from test_map_objects import item, png_asset
from world import render_studio as rs, map_objects

ROOT=Path(__file__).resolve().parents[1]


def test_style_snapshot_scope_validation_and_portable_contract(tmp_path):
    source=item(id='source',name='Source',fill='#aa3311',stroke='#223344',width=3,dash='dashed',cap='square',join='bevel',opacity=.4,blur=.5,shadow=.7,shadow_blur=1,shadow_x=1,shadow_y=2,shadow_color='#123456',blend='erase')
    targets=[item(id='a',kind='rectangle',group='room',group_names=['Dining room'],texture='art-1',masks=[dict(mode='erase',points=[[0,0]],width=.2,feather=0,opacity=.5)]),item(id='b',kind='art',asset='art-1',group='room',group_names=['Dining room'],locked=True,visible=False)]
    payload=tmp_path/'input.json';payload.write_text(json.dumps(dict(source=source,targets=targets,catalog=rs.catalog(),assets=[png_asset()])))
    script="""
    const assert=require('node:assert/strict'),fs=require('node:fs');
    const api=require('./web/render-object-style.js'),objects=require('./web/render-objects.js');
    const p=JSON.parse(fs.readFileSync(process.argv[1],'utf8'));
    const before=JSON.stringify(p.targets),snapshot=api.capture(p.source);
    p.source.fill='#ffffff';assert.equal(snapshot.values.fill,'#aa3311');
    const basic=['colors','lines','opacity','effects'];
    const applied=api.transfer(snapshot,p.targets,basic),fields=basic.flatMap(k=>api.FIELDS[k]);
    applied.forEach((obj,i)=>Object.keys(obj).forEach(key=>assert.deepEqual(obj[key],fields.includes(key)?snapshot.values[key]:p.targets[i][key],key)));
    assert.equal(applied[0].blend,'normal');
    const blend=api.transfer(snapshot,p.targets,['blend']);assert.equal(blend[0].blend,'erase');assert.equal(blend[0].fill,p.targets[0].fill);
    const lines=api.transfer(snapshot,p.targets,['lines']);
    assert.equal(lines[0].cap,'square');assert.equal(lines[0].join,'bevel');
    assert.equal(lines[0].fill,p.targets[0].fill);assert.equal(lines[0].opacity,p.targets[0].opacity);
    const oldSource={...p.source};delete oldSource.cap;delete oldSource.join;
    const old=api.capture(oldSource);assert.equal(old.values.cap,'auto');assert.equal(old.values.join,'round');
    for(const groups of [[],['unknown'],['colors','colors'],null])assert.throws(()=>api.transfer(snapshot,p.targets,groups));
    assert.throws(()=>api.transfer({values:{}},p.targets,['colors']));
    assert.throws(()=>api.transfer(null,p.targets,['colors']));
    const bad=api.transfer({values:{fill:'url(x)',stroke:'#000000'}},p.targets,['colors']);assert.throws(()=>objects.validate(bad,p.catalog,p.assets));
    assert.equal(JSON.stringify(p.targets),before);
    process.stdout.write(JSON.stringify(objects.validate(applied,p.catalog,p.assets)));
    """
    result=subprocess.run(['node','-e',script,str(payload)],cwd=ROOT,text=True,capture_output=True,check=True)
    applied=json.loads(result.stdout)
    assert applied==map_objects.clean_objects(applied,[png_asset()])
    assert applied[0]['texture']=='art-1' and applied[1]['asset']=='art-1'
