import base64
import copy
import json
from pathlib import Path

import pytest

from city_node import run
from world import city_document, city_uses as uses, town_services
from world.city_occupants import occupants

BUILDINGS = json.loads((Path(__file__).parent / 'fixtures/cs/buildings.json').read_text())


def test_optional_columns_and_anchor_agree_in_city_v1():
    result = run("""
      const api=(await import('./web/cartovox-city-uses.js')).default;
      const {hash32}=await import('./web/cartovox-city-art-styles.js');
      const sample=JSON.parse((await import('node:fs')).readFileSync('tests/fixtures/cs/buildings.json'));
      api.validateBuildings(sample);
      assert.throws(()=>api.validateBuildings({'0123abcd':{at:[1,1],use:'missing'}}));
      const points=[[0,0],[-15,27],[2046.3,-999.5]];
      for (const p of points) assert.equal(api.anchor(p),hash32(...p.map(v=>Math.round(v/2))));
      const made=await city.generateCity(inputFor(400));
      const ward=made.header.plan.districts.find(d=>d.counts.buildings);
      const raw=made.chunks.get(ward.id);
      const row=doc.decodeChunk(raw);
      api.validateChunk(row);
      assert.deepEqual(doc.encodeChunk(row),raw);
      const n=row.buildings.count;
      row.enums['buildings.use']=['inn','house'];
      row.enums['buildings.trade']=['','smith'];
      // This fixture deliberately substitutes a two-entry dictionary.
      for(const [key,,a] of row.extra)if(['buildings.use','buildings.trade'].includes(key))a.fill(0);
      for(const [field,type] of Object.entries(api.columns)){
        const key='buildings.'+field;
        if(!row.extra.some(([k])=>k===key))row.extra.push([key,type,new ({u8:Uint8Array,u16:Uint16Array,u32:Uint32Array}[type])(n)]);
      }
      const widened=doc.encodeChunk(api.validateChunk(row));
      assert.deepEqual(doc.encodeChunk(api.validateChunk(doc.decodeChunk(widened))),widened);
      row.extra.find(([k])=>k==='buildings.use')[2][0]=9;
      assert.throws(()=>api.validateChunk(row));
      out({bytes:Buffer.from(widened).toString('base64'),points,anchors:points.map(api.anchor),
           ids:api.BUILDING_USES.map(r=>r.id),rates:Object.fromEntries(Object.entries(api).filter(([k])=>k.startsWith('PEOPLE_PER_')))});
    """)
    head = city_document.check_chunk(base64.b64decode(result['bytes']))
    assert {name: dtype for name, dtype, n in head['arrays']}.items() >= {
        'buildings.'+k: v for k, v in uses.COLUMNS.items()}.items()
    assert result['ids'] == list(uses.BUILDING_USES) and len(result['ids']) == 47
    assert result['anchors'] == list(map(uses.anchor, result['points']))
    assert all(v == getattr(town_services, k) for k, v in result['rates'].items())


def test_validate_optional_and_authored_data():
    uses.validate_columns(1, [('buildings.use', 'u8', [0])], {'buildings.use': ['inn']})
    for column in [('buildings.use', 'u8', [1]), ('buildings.people', 'u16', []),
                   ('buildings.use_flags', 'u8', [16]), ('buildings.anchor', 'u16', [1])]:
        with pytest.raises(ValueError):
            uses.validate_columns(1, [column], {'buildings.use': ['inn']})
    city = dict(seed=42, id='test', author=dict(buildings=copy.deepcopy(BUILDINGS)))
    assert occupants(city, 0x0123abcd)['staff'][0]['name'] == 'Ana'
    assert city['author']['buildings'] == BUILDINGS
    for bad in [dict(use='other'), dict(at=[0]), dict(people=-1), dict(occupants={'one': {}})]:
        with pytest.raises(ValueError):
            uses.validate_buildings({'0123abcd': {**BUILDINGS['0123abcd'], **bad}})
