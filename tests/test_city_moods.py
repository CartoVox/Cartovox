"""Saved city mood keys feed the same worker, paper and server palettes."""
from city_node import run
from test_city_paint import LOADED
from world import looks


def test_all_moods_round_trip_and_filter_after_season():
    data = run("""
const art=await import('./web/cartovox-city-art-styles.js'),api=globalThis.CartoVoxLook;
const snapshots={};
for(const mode of ['hue','saturation','brightness','contrast','contours','slope','cliffs','ruin']){
 const key='plan@winter~~'+mode+':0.73';
 assert.equal(art.withSeason('plan~~'+mode+':0.73','winter'),key);
 const value=snapshots[key]=art.styleFor(key);
 assert.equal(value.id,key);
 assert.equal(value.render[mode],.73);
 assert.equal(api.key(api.parseKey(key)),key);
}
assert.equal(art.styleFor('plan~~missing:1'),art.STYLES.plan);
assert.deepEqual(art.seasonOf('plan@winter~~ruin:0.5'),['plan','winter']);
console.log(JSON.stringify(snapshots));
""")
    for key, style in data.items():
        assert looks.resolve(key) == style
    for mode in ('hue', 'saturation', 'brightness', 'contrast'):
        changed = data[f'plan@winter~~{mode}:0.73']
        original = looks.resolve('plan@winter')
        for k in ('land', 'water', 'roof', 'materials'):
            assert changed[k] != original[k], (mode, k)
        assert looks.resolve('plan@winter~~'+mode+':'+('0' if mode == 'hue' else '0.5'))['water'] == original['water']


def test_ruins_expose_the_same_houses_at_every_scale():
    run(LOADED + """
const roofs=await import('./web/cartovox-city-art-roofs.js');
const district=[...view.chunks.values()].sort((a,b)=>b.chunk.buildings.count-a.chunk.buildings.count)[0];
const t=district.chunk.buildings, items=Array.from({length:t.count},(_,i)=>i);
const ops=amount=>roofs.paintBuildings(district,items,styles.styleFor('plan~~ruin:'+amount),'full',view.ctx);
const before=ops(0),half=ops(.5),all=ops(1);
assert.deepEqual(before,roofs.paintBuildings(district,items,styles.styleFor('plan'),'full',view.ctx));
const fallen=items.filter(i=>roofs.isRuin(t.serial[i],.5));
assert.ok(fallen.length>.35*t.count&&fallen.length<.65*t.count);
assert.deepEqual(Array.from(half[0].source.items),fallen);
assert.deepEqual(Array.from(all[0].source.items),items);
assert.ok(all.some(o=>o.kind==='circles')&&all.some(o=>o.source.rings?.length));
assert.ok(!all.some(o=>o.layer===paint.LAYERS.shadows||o.layer===paint.LAYERS.roofDetail));
const box=[-3000,-3000,3000,3000];
const mass=paint.paint(district,'plan~~ruin:0.5','overview',box,{roofMass:box}).find(o=>o.roofMass);
assert.deepEqual(Array.from(mass.source.items),items.filter(i=>!fallen.includes(i)));
console.log('{}');
""")


def test_relief_moods_draw_real_heights_and_control_the_two_kinds_of_shading():
    run(LOADED + """
const ground=await import('./web/cartovox-city-art-ground.js');
const f=view.field,h=new Int16Array(f.cols*f.rows);
for(let r=0;r<f.rows;r++)for(let c=0;c<f.cols;c++){
 const x=f.origin[0]+(c+.5)*f.cellM,y=f.origin[1]+(r+.5)*f.cellM;
 h[r*f.cols+c]=Math.round(10*(40+60*Math.exp(-(x*x+y*y)/(2*250*250))));
}
const field=new f.constructor({cellM:f.cellM,cols:f.cols,rows:f.rows,origin:f.origin,height:h,water:f.water,cliffs:[[[-300,200],[-100,260],[100,240]]]});
const ops=key=>ground.paintGround(field,[],'engraved~~'+key,'blocks',[-400,-400,400,400],{mpp:1.5});
const labels=ops('contours:1').find(o=>o.kind==='text').items;
assert.ok(labels.length>1);
for(const l of labels)assert.ok(Math.abs(parseFloat(l.text)-field.heightAt([l.x,l.y]))<1);
assert.ok(!ops('contours:0').some(o=>o.kind==='text'));
assert.ok(!ops('slope:0').some(o=>o.raster));
assert.ok(ops('slope:1').some(o=>o.raster));
const cliff=key=>ops(key).filter(o=>o.layer===paint.LAYERS.contours&&o.source.segments).length;
assert.equal(cliff('cliffs:0')+1,cliff('cliffs:1'));
console.log('{}');
""")
