"""An optional urban area on a city recipe, and the pre-area plans it must preserve."""
import hashlib
import json
import subprocess

from city_node import NODE, ROOT


def test_ordinary_plans_and_encoded_districts_keep_their_pre_area_fingerprints():
    # Captured on f3f3af883, before the area path existed. The parity fixture
    # fingerprints the entire plan (except elapsed time) and every district's CVD1 bytes.
    old = {
        'village-150': '163c388a184c8709cfc8af42ae7858537b605afe8bae5fc49a76f13d64f8e8af',
        'city-60000-river': '8f24cf2e60b5b262d7afdf60cb7c62aefbcf9ff3eacec30ff048ef9d5f9dbc0a',
    }
    result = subprocess.run([NODE, 'tests/fixtures/city-engines/parity.mjs', *old],
                            cwd=ROOT, check=True, capture_output=True, text=True)
    for name, output in json.loads(result.stdout).items():
        assert hashlib.sha256(json.dumps(output, sort_keys=True).encode()).hexdigest() == old[name]


def test_area_drives_growth_before_streets_and_quarters_are_filled():
    from city_node import run
    run("""
    for(const [people,areas] of [[3000,[0.18,1.2]], [90000,[3,12]]]){
      for(const target of areas){
        const input=inputFor(people);
        input.recipe.settlement.targetAreaKm2=target;
        const made=await city.generateCity(input);
        const rings=made.header.plan.footprint;
        const built=rings.reduce((sum,r)=>sum+Math.abs(r.reduce((a,p,i)=>{
          const q=r[(i+1)%r.length];return a+p[0]*q[1]-p[1]*q[0];
        },0))/2e6,0);
        assert.ok(Math.abs(built/target-1)<0.08,JSON.stringify({people,target,built}));
        assert.ok(made.header.population.placed>=people*.90,JSON.stringify(made.header.population));
        assert.ok(made.header.stats.blocks>0 && made.header.stats.buildings>0);
      }
    }
    """)
