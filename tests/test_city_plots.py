"""One plot or building changed by hand (web/cartovox-city-plots.js through the editor's
plot.edit): split, join, reshape, pull down and stamp, each undone exactly, locks kept."""
from city_node import run

SETUP = """
const ed=await import('./web/city-editor.js');
const plots=await import('./web/cartovox-city-plots.js');
const {CityHistory}=await import('./web/city-history.js');
let base=await city.generateCity(inputFor(3000));
base={...base,names:ed.namesTable(base.names)};
const district=base.header.plan.districts[0].id;
const c=doc.decodeChunk(base.chunks.get(district));
const area=r=>Math.abs(plots.ringArea(r));
let k=-1;
for(let i=0;i<c.lots.count&&k<0;i++){let n=0;for(let b=0;b<c.buildings.count;b++)if(c.buildings.lot[b]===i)n++;if(n===1&&area(doc.ringOf(c,'lots',i))>150)k=i;}
const ring=doc.ringOf(c,'lots',k),lot=doc.featureId(district,'lots',c.lots.serial[k]);
const xs=ring.map(p=>p[0]),ys=ring.map(p=>p[1]),cx=(Math.min(...xs)+Math.max(...xs))/2,cy=(Math.min(...ys)+Math.max(...ys))/2,w=Math.max(...xs)-Math.min(...xs)+20;
const editor=new ed.CityEditor({history:new CityHistory()});
editor.open(base);
const chunk=()=>doc.decodeChunk(editor.doc.chunks.get(district));
const same=(a,b)=>JSON.stringify(a.header)===JSON.stringify(b.header)&&[...a.chunks.keys()].every(id=>a.chunks.get(id).length===b.chunks.get(id).length&&a.chunks.get(id).every((v,i)=>v===b.chunks.get(id)[i]));
"""


def test_split_then_join_and_undo_puts_the_city_back_exactly():
    result = run(SETUP + """
const before=area(ring);
const split=await editor.run({type:'plot.edit',edit:{type:'split-lot',id:lot,line:[[cx-w,cy-.2],[cx+w,cy+.2]]}},'split');
const s=chunk(),kept=s.lots.serial.indexOf(c.lots.serial[k]),made=split.created.find(id=>id.includes(':lot:'));
const halves=area(doc.ringOf(s,'lots',kept))+area(doc.ringOf(s,'lots',s.lots.serial.indexOf(Number(made.split(':')[2]))));
const people=editor.doc.header.population.placed;
await editor.run({type:'plot.edit',edit:{type:'merge-lots',id:lot,with:made}},'join');
const m=chunk(),joined=area(doc.ringOf(m,'lots',m.lots.serial.indexOf(c.lots.serial[k])));
await editor.undo();await editor.undo();
out({lots:[c.lots.count,s.lots.count,m.lots.count],before,halves,joined,people,target:base.header.population.placed,back:same(editor.doc,base),
 others:[...base.chunks.keys()].filter(id=>id!==district).length});
""")
    assert result['lots'][1] == result['lots'][0] + 1 and result['lots'][2] == result['lots'][0]
    assert abs(result['halves'] - result['before']) < 0.5 and abs(result['joined'] - result['before']) < 0.5
    assert result['people'] == result['target']
    assert result['back']


def test_reshape_pull_down_and_stamp_move_people_and_keep_locks():
    result = run(SETUP + """
const grown=ring.map(p=>[p[0]+(p[0]-cx)*.1,p[1]+(p[1]-cy)*.1]);
await editor.run({type:'plot.edit',edit:{type:'reshape-lot',id:lot,ring:grown}},'reshape');
const r=chunk(),reshaped=area(doc.ringOf(r,'lots',r.lots.serial.indexOf(c.lots.serial[k])));
const house=[...Array(r.buildings.count).keys()].find(i=>r.enums['buildings.kind'][r.buildings.kind[i]]==='house');
const id=doc.featureId(district,'buildings',r.buildings.serial[house]);
const people0=editor.doc.header.population.placed;
await editor.run({type:'plot.edit',edit:{type:'delete-building',id}},'pull down');
const people1=editor.doc.header.population.placed;
const stamped=await editor.run({type:'plot.edit',edit:{type:'stamp-building',lot,ring:plots.stampFootprint('cross',[cx,cy],12,0),kind:'church',shape:'cross'},name:'Minster of Test'},'stamp');
const made=stamped.created[0];
let refused=null;
try{await editor.run({type:'plot.edit',edit:{type:'delete-building',id:made}},'again');}catch(e){refused=e.message;}
let reshapeRefused=null;
try{await editor.run({type:'plot.edit',edit:{type:'reshape-lot',id:lot,ring}},'back');}catch(e){reshapeRefused=e.message;}
const after=chunk(),i=after.buildings.serial.indexOf(Number(made.split(':')[2]));
out({reshaped,before:area(ring),people0,people1,locked:editor.doc.header.author.locks.includes(made),name:editor.doc.names.names[made],
 kind:after.enums['buildings.kind'][after.buildings.kind[i]],refused,reshapeRefused,steps:editor.history.list().length});
""")
    assert result['reshaped'] > result['before'] * 1.15
    assert result['people1'] < result['people0']
    assert result['locked'] and result['name'] == 'Minster of Test' and result['kind'] == 'church'
    assert 'locked' in result['refused'] and 'locked' in result['reshapeRefused']
    assert result['steps'] == 3


def test_join_rings_needs_a_shared_side():
    result = run("""
const plots=await import('./web/cartovox-city-plots.js');
const a=[[0,0],[10,0],[10,10],[0,10]],b=[[10,0],[20,0],[20,10],[10,10]],far=[[30,0],[40,0],[40,10],[30,10]];
// A neighbour whose side runs along two of this plot's.
const t=[[10,0],[20,0],[20,10],[10,10],[10,5]];
out({joined:Math.abs(plots.ringArea(plots.joinRings(a,b))),tee:Math.abs(plots.ringArea(plots.joinRings(a,t))),none:plots.joinRings(a,far)});
""")
    assert result['joined'] == 200 and result['tee'] == 200 and result['none'] is None


def test_hiding_a_part_of_the_underground_is_undone_and_plans_nothing():
    result = run(SETUP + """
await editor.run({type:'underground.show',parts:{tunnels:false,sewers:false}},'hide');
const hidden=editor.doc.header.author.underground.hidden,chunks=editor.doc.chunks===base.chunks;
await editor.undo();
out({hidden,chunks,back:same(editor.doc,base)});
""")
    assert result['hidden'] == ['sewers', 'tunnels'] and result['chunks'] and result['back']
