"""The printed city key and street directory's lists (web/cartovox-city-key.js) and the
pages of text the PDF sink adds after the plan (cartovox-city-tiles.js areaPdf)."""
import base64
import re
import zlib

from city_node import run


def test_the_key_lists_places_districts_and_streets_with_grid_squares():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const key=await import('./web/cartovox-city-key.js');
const input=inputFor(60000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:40}});
Object.assign(input.recipe.settlement,{walls:true,capital:true,citadel:true});
const made=await city.generateCity(input);
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const k=key.cityKey(view);
// One named street, given in names.json, is listed by its name across its pieces.
const chunk=[...view.chunks.values()].find(v=>v.chunk.streets.count>20).chunk;
const lane=doc.featureId(chunk.district,'streets',chunk.streets.serial[0]),lane2=doc.featureId(chunk.district,'streets',chunk.streets.serial[1]);
tiles.setNames(view,{[lane]:'Abbot Lane',[lane2]:'Abbot Lane'});
const named=key.cityKey(view).streets.filter(s=>s.name==='Abbot Lane');
// Pages of text after the plan.
const text={layer:24,kind:'text',items:[{text:'Butchers’ Row, Zürich',x:42,y:50,size:12,width:40,weight:700,italic:false,tracking:0,fill:'#000',halo:null,align:'left',angle:0}],source:{rings:[]}};
const parts=await tiles.areaPdf(view,{area:k.grid.area,sheet:[841.89,595.28],extraPages:[{size:[595.28,841.89],ops:[text]},{size:[595.28,841.89],ops:[text]}],title:'Key'});
const bytes=Uint8Array.from(parts.flatMap(p=>[...p])),pdf=new TextDecoder('latin1').decode(bytes);
out({grid:k.grid,places:k.places.map(p=>({n:p.n,kind:p.kind,ref:p.ref})),districts:k.districts.slice(0,6),
 streets:k.streets.length,first:k.streets.slice(0,40),named,refs:[0,25,26,27,701,702].map(key.columnLetters),
 at:[key.gridRef(k.grid,[k.grid.area[0]+1,k.grid.area[1]+1]),key.gridRef(k.grid,[k.grid.area[0]-1,k.grid.area[1]])],
 count:(pdf.match(/\\/Count (\\d+)/)||[])[1],pdf:Buffer.from(bytes).toString('base64')});
""", timeout=300)
    grid = result['grid']
    # About ten squares across the longer side, of a round size.
    assert 6 <= max(grid['cols'], grid['rows']) <= 13
    assert grid['cell'] in (50, 100, 200, 250, 500, 1000, 2000)
    assert result['refs'] == ['A', 'Z', 'AA', 'AB', 'ZZ', 'AAA']
    assert result['at'] == ['A1', None]
    square = re.compile(r'^[A-Z]+\d+$')
    # Every numbered place has its square; the capital's castle is one of them.
    assert result['places'] and all(square.match(p['ref']) for p in result['places'])
    assert any(p['kind'] == 'castle' for p in result['places'])
    # Districts by size with their working grounds counted.
    assert all(d['name'] and d['type'] and square.match(d['ref'] or 'A1') for d in result['districts'])
    assert any(d['wards'] for d in result['districts'])
    # Streets in alphabetical order, each with its squares in reading order.
    first = result['first']
    assert result['streets'] > 10
    assert [s['name'].lower() for s in first] == sorted(s['name'].lower() for s in first)
    assert all(s['refs'] and all(square.match(r) for r in s['refs']) for s in first)
    assert len(result['named']) == 1 and result['named'][0]['refs']
    # The plan's page, then the two pages of text.
    assert result['count'] == '3'
    # Its words are written in the standard fonts' own bytes: a curly apostrophe is one
    # byte (0x92), not the two of UTF-8 that a reader showed as "Â’".
    pdf = base64.b64decode(result['pdf'])
    streams = [zlib.decompress(m) for m in re.findall(rb'stream\n(.*?)\nendstream', pdf, re.S) if m[:1] == b'x']
    assert any(b'(Butchers\x92 Row, Z\xfcrich)' in s for s in streams)


def test_open_places_between_the_roads_are_squares_greens_and_churchyards():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const key=await import('./web/cartovox-city-key.js');
const editor=await import('./web/city-editor.js');
const input=inputFor(60000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:40}});
Object.assign(input.recipe.settlement,{walls:true,capital:true,citadel:true});
const made=await city.generateCity(input);
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const places=made.header.plan.districts.filter(d=>d.place);
const listed=key.districtKey(view,key.cityKey(view).grid).filter(d=>d.place);
const blocks=tiles.areaFeatures(view,[-1e5,-1e5,1e5,1e5],{classes:['blocks']}).features.filter(f=>f.properties.place);
out({places:places.map(d=>({place:d.place,type:d.type,label:editor.districtTypeLabel(d)})),listed:listed.length,
 stats:made.header.stats,blocks:[...new Set(blocks.map(f=>f.properties.place))],
 words:['old-town','slums','residential'].map(type=>editor.districtTypeLabel({type}))});
""", timeout=300)
    places = result['places']
    assert places, 'a walled capital of 60,000 keeps open places between its roads'
    want = {'square': ('square', 'Town square'), 'garden': ('green', 'Town green'), 'churchyard': ('cemetery', 'Churchyard')}
    for p in places:
        assert (p['type'], p['label']) == want[p['place']]
    assert result['listed'] == len(places)
    # Counted apart from the districts, and said on their blocks in a GeoJSON export.
    assert result['stats']['places'] == len(places)
    assert set(result['blocks']) == {p['place'] for p in places}
    assert result['words'] == ['Old town', 'Slums', 'Residential']
