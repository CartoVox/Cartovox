"""Exercise the shipped engine through the browser worker's actual message contract."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import pytest

ROOT=Path(__file__).resolve().parents[1]
VENDOR=ROOT/'web/vendor/settlemaker'
NODE=shutil.which('node')


def worker(code):
    if not NODE: pytest.skip('Node is required for the shipped worker contract')
    script="""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
globalThis.self={postMessage(value){this.response=value;}};
await import('./web/settlement-worker.js');
const recipe={version:1,engine:'auto',seed:42,burg:{name:'Test village',population:250,port:false,citadel:false,walls:true,plaza:true,temple:true,shanty:false,capital:false,biome:'temperate',roadBearings:[0,180]}};
async function call(action,values={}){await self.onmessage({data:{id:1,action,...values}});return self.response;}
async function generate(value=recipe){const result=await call('generate',{recipe:value});assert.equal(result.error,undefined);return result;}
"""+code
    proc=subprocess.run([NODE,'--input-type=module','-e',script],cwd=ROOT,text=True,capture_output=True,timeout=90)
    assert proc.returncode==0,proc.stderr
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def test_vendor_integrity_and_corresponding_sources():
    provenance=json.loads((VENDOR/'provenance.json').read_text())
    assert hashlib.sha256((VENDOR/'settlemaker.js').read_bytes()).hexdigest()==provenance['bundle_sha256']
    assert hashlib.sha256((VENDOR/'source.tar.gz').read_bytes()).hexdigest()==provenance['source_sha256']
    with tarfile.open(VENDOR/'source.tar.gz') as archive:
        names=archive.getnames()
        for suffix in ['src/index.ts','package-lock.json','symbols/LICENSE','symbols/CREDITS','LICENSE','NOTICE','node_modules/polygon-clipping/LICENSE.md','node_modules/splaytree/Readme.md','node_modules/robust-predicates/LICENSE']:
            assert any(n==suffix or n.endswith('/'+suffix) for n in names),suffix
    for name in ['LICENSE.txt','NOTICE.txt','ART-CREDITS.txt','ART-LICENSE.txt','README.md']:
        assert (VENDOR/name).stat().st_size>100


def test_seeded_geometry_and_saved_recipe_roundtrip():
    value=worker("""
const a=await generate(),b=await generate();assert.equal(a.source.svg,b.source.svg);
assert.deepEqual(a.source.geojson.features,b.source.geojson.features);
assert.deepEqual(a.source.geojson.metadata.atlas_generator.recipe,recipe);
console.log(JSON.stringify(a.source));
""")
    from world import settlement_source
    assert settlement_source.clean(value)==value


@pytest.mark.parametrize('population',[1,1000,2500,200000])
def test_supported_population_endpoints(population):
    source=worker(f"recipe.burg.population={population};const r=await generate();assert.equal(r.diagnostics.kind,{json.dumps('village' if population<=1000 else 'settlement')});console.log(JSON.stringify(r.source));")
    from world import settlement_source
    assert settlement_source.clean(source)==source


def test_all_palettes_and_village_themes():
    worker("""
const catalog=(await call('catalog')).catalog;assert.equal(catalog.palettes.length,10);
recipe.engine='city';recipe.burg.population=500;
for(const palette of catalog.palettes){recipe.palette=palette;const r=await generate();assert.equal(r.semantic.version,2);assert.ok(r.source.svg.includes('<svg'));}
delete recipe.palette;recipe.engine='auto';recipe.burg.population=200;
for(const theme of ['temperate','desert','tundra','tropical','coastal']){recipe.villageTheme=theme;const r=await generate();assert.equal(r.diagnostics.kind,'village');}
""")


@pytest.mark.parametrize('skin',['copperline','moon-glass'])
def test_portable_skins_both_planners(skin):
    worker(f"""
recipe.skin=JSON.parse(readFileSync('./web/vendor/settlemaker/{skin}.skin.json','utf8'));
for(const population of [150,2500]){{recipe.burg.population=population;const r=await generate();assert.deepEqual(r.source.geojson.metadata.atlas_generator.recipe.skin,recipe.skin);}}
""")


def test_water_roads_url_and_error_preserve_previous_tile():
    worker("""
recipe.burg.roadBearings=[{bearing_deg:0,kind:'main',route_id:'r1',through:true},{bearing_deg:170,kind:'town',route_id:'r1',through:true}];
recipe.burg.waterContext={version:1,status:'measured',coordinateSpace:'burg-local-metres',surveyRadiusM:3000,geometryErrorM:0.5,bodies:[]};
const original=await generate();assert.ok(original.diagnostics.water);
const tile=await call('tile',{z:1,x:0,y:1});assert.ok(tile.svg.includes('<svg'));
const exported=await call('url-export',{recipe});assert.equal(exported.error,undefined);
const decoded=await call('url',{url:exported.url});assert.deepEqual(decoded.recipe.burg,recipe.burg);assert.equal(decoded.recipe.seed,42);
const bad=structuredClone(recipe);bad.burg.population=2000;
assert.match((await call('generate',{recipe:bad})).error,/village-only/);
assert.equal((await call('tile',{z:1,x:0,y:1})).svg,tile.svg);
assert.match((await call('tile',{z:1,x:2,y:0})).error,/coordinates/);
delete recipe.burg.waterContext;
recipe.burg.rivers=[{centreline:[{x:-100,y:-500},{x:-100,y:500}],widthM:12,meander:false}];
const river=await generate();assert.notEqual(river.source.svg,original.source.svg);
recipe.burg.coastlineGeometry=[[{x:150,y:-700},{x:800,y:-700},{x:800,y:700},{x:150,y:700}]];
await generate();
""")


def test_renderer_scales_and_padding_alignment():
    worker("""
recipe.village={pxPerMetre:2};const v=await generate();assert.match(v.source.svg,/data-px-per-metre="2"/);
delete recipe.village;recipe.engine='city';recipe.svg={padding:35,symbols:false};recipe.geojson={padding:35,generatedAt:'2026-09-12T00:00:00Z'};
await generate();recipe.geojson.padding=25;assert.match((await call('generate',{recipe})).error,/padding must match/);
recipe.engine='village';assert.match((await call('generate',{recipe})).error,/City SVG/);
""")


def test_city_scene_rendering_and_complete_tile_pyramid():
    worker("""
import {gunzipSync} from 'node:zlib';
recipe.engine='city';recipe.burg.population=300;
const generated=await generate();
const rendered=await call('render-scene',{scene:generated.semantic,palette:'night'});
assert.equal(rendered.error,undefined);assert.ok(rendered.svg.includes('<svg'));assert.notEqual(rendered.svg,generated.source.svg);
const pack=await call('tile-pack',{z:1});assert.equal(pack.error,undefined);assert.equal(pack.count,5);
const tar=gunzipSync(Buffer.from(pack.archive));let offset=0,files=[];
while(tar[offset]){const name=tar.subarray(offset,offset+100).toString().split('\\0')[0];const length=parseInt(tar.subarray(offset+124,offset+136).toString().trim(),8);files.push(name);if(name==='manifest.json')assert.equal(JSON.parse(tar.subarray(offset+512,offset+512+length)).tiles.length,5);offset+=512+Math.ceil(length/512)*512;}
assert.deepEqual(files,['manifest.json','0/0/0.svg','1/0/0.svg','1/0/1.svg','1/1/0.svg','1/1/1.svg']);
assert.match((await call('tile-pack',{z:9})).error,/zoom/);
""")
