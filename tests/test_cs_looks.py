"""The look registry must reproduce every currently painted style."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from world import looks

ROOT = Path(__file__).resolve().parents[1]


def test_catalogue_matches_city_art_and_python():
    subprocess.run([sys.executable, 'tools/update_looks_index.py', '--check'], cwd=ROOT, check=True)
    output = subprocess.check_output(['node', '-e', """
      const assert = require('node:assert/strict'), fs=require('node:fs');
      const api=require('./web/cartovox-look.js');
      let calls=0;
      globalThis.fetch=async path=>({ok:true,json:()=>{calls++;return JSON.parse(fs.readFileSync('web'+path))}});
      (async()=>{
        await Promise.all([api.ready(),api.ready()]);
        const counts=Object.values(require('./web/looks/index.json')).map(list=>list.length);
        assert.equal(calls,2+counts.reduce((a,b)=>a+b,0));
        const fetched = api.ids().map(id=>api.resolve(id));
        const art=await import('./web/cartovox-city-art-styles.js');
        assert.deepEqual(fetched,art.STYLE_IDS.map(art.styleFor));
        assert.deepEqual(api.ids(),art.STYLE_IDS);
        assert.deepEqual(api.ids({featured:true}).sort(),[...art.FEATURED_STYLES].sort());
        const styles = {};
        for(const look of api.ids())for(const season of art.SEASONS){
          const name=api.key({look,season});
          const style=styles[name]=api.resolve(name);
          assert.deepEqual(style,art.styleFor(art.withSeason(look,season)));
        }
        for(const name of ['adventure@winter~norse~ruin:0.5','plan~~ruin:1','survey~norse']){
          assert.equal(api.key(api.parseKey(name)),name);
          styles[name]=api.resolve(name);
        }
        for(const bad of ['../bad','plan@wrong','plan~~ruin:2']) assert.throws(()=>api.resolve(bad));
        assert.throws(()=>api.validate({id:'demo',label:'Demo',schema:'cartovox-look/1'}));
        process.stdout.write(JSON.stringify(styles));
      })();
    """], cwd=ROOT)
    for key, style in json.loads(output).items():
        assert looks.key(looks.parse_key(key)) == key
        assert looks.resolve(key) == style, key
    assert looks.mix('#000', '#010101', .5) == '#010101'
    assert looks.resolve('adventure~norse~ruin:0.5')['render'] == {'ruin': .5}
    assert len(looks.ids(featured=True)) == 10
    with pytest.raises(ValueError):
        looks.validate(dict(id='demo', label='Demo', schema='cartovox-look/1'))
