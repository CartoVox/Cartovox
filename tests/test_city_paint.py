"""Paint operations, level of detail and the tile grid (web/cartovox-city-paint.js, -tiles.js)."""
from city_node import run


def test_each_level_of_detail_draws_its_own_layers():
    result = run("""
const paint=await import('./web/cartovox-city-paint.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const generated=await city.generateCity(inputFor(20000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const view=tiles.loadDocView(generated.header,{terrain:{height:generated.terrainFiles.height,water:generated.terrainFiles.water},chunks:{d1:generated.chunks.get('d1')}});
const zmax=tiles.maxZoom(generated.header);
const bands={};
for(let z=0;z<=zmax;z++){
 const n=2**z,mid=Math.floor(n/2);
 const {ops,lod,mpp}=tiles.tileOps(view,z,mid,mid,'plan');
 const layers=[...new Set(ops.map(op=>op.layer))].sort((a,b)=>a-b);
 const drawn=ops.reduce((n,op)=>n+(op.source.items?op.source.items.length:op.source.rings.length),0);
 (bands[lod]||(bands[lod]=[])).push({z,mpp,layers,drawn});
}
assert.equal(paint.lodFor(10),'overview');assert.equal(paint.lodFor(.1),'full');
// The tile key names the revision of every district a tile touches.
const key=tiles.tileKey(generated.header,'plan',0,0,0);
const header2=structuredClone(generated.header);header2.plan.districts[0].revision=3;
out({bands,zmax,key,key2:tiles.tileKey(header2,'plan',0,0,0),square:tiles.tileSquare(generated.header)});
""")
    L = {'ground': 0, 'water': 1, 'blocks': 2, 'streetCasing': 4, 'streets': 5, 'buildings': 6, 'roofs': 7}
    bands = result['bands']
    assert set(bands) == {'overview', 'blocks', 'buildings', 'full'}
    for tile in bands['overview'] + bands['blocks']:
        assert L['buildings'] not in tile['layers']
    assert any(L['buildings'] in t['layers'] for t in bands['buildings'])
    assert any(L['roofs'] in t['layers'] for t in bands['full'])
    assert all(L['roofs'] not in t['layers'] for t in bands['buildings'])
    assert L['water'] in bands['overview'][0]['layers']
    # z0 is the whole city in one tile.
    assert bands['overview'][0]['z'] == 0
    assert result['key'] == 'plan|0/0/0|d1@0' and result['key2'] == 'plan|0/0/0|d1@3'
    assert result['zmax'] >= 6
