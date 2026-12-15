"""The dormant look registry must reproduce every currently painted style."""
import json
from pathlib import Path
import subprocess

import pytest

from world import looks

ROOT = Path(__file__).resolve().parents[1]


def test_catalogue_matches_city_art_and_python():
    subprocess.run(['python', 'tools/update_looks_index.py', '--check'], cwd=ROOT, check=True)
    output = subprocess.check_output(['node', '-e', """
      const assert = require('node:assert/strict'), fs=require('node:fs');
      const api=require('./web/cartovox-look.js'), old=require('./web/cartovox-city-art-styles.js');
      let calls=0;
      globalThis.fetch=async path=>({ok:true,json:()=>{calls++;return JSON.parse(fs.readFileSync('web'+path))}});
      (async()=>{
        await Promise.all([api.ready(),api.ready()]);
        assert.equal(calls,22);
        assert.deepEqual(api.ids(),old.STYLE_IDS);
        assert.deepEqual(api.ids({featured:true}).sort(),[...old.FEATURED_STYLES].sort());
        const styles = {};
        for(const look of api.ids())for(const season of old.SEASONS){
          const name=api.key({look,season});
          const style=styles[name]=api.resolve(name);
          assert.deepEqual(style,old.styleFor(old.withSeason(look,season)));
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
    assert len(looks.ids(featured=True)) == 9
    with pytest.raises(ValueError):
        looks.validate(dict(id='demo', label='Demo', schema='cartovox-look/1'))
