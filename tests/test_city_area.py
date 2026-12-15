"""An optional urban area on a city recipe, and the pre-area plans it must preserve."""
import hashlib
import json
import subprocess

import pytest

from city_node import NODE, ROOT, run


def test_ordinary_plans_and_encoded_districts_keep_their_pre_area_fingerprints():
    # Captured on f3f3af883, before the area path existed. The parity fixture
    # fingerprints the entire plan (except elapsed time) and every district's CVD1 bytes.
    # The 60,000 city re-pinned for CB2: its footprint now grows era by era from a nucleus
    # (cartovox-city-growth-sim.js). The village re-pinned for CN-1/CS-2 (1.2.1): its roads
    # out now run on along its street's line to the sheet's edge.
    # CS-6 D2 re-pins only the river city. Its old town now has street rows,
    # rear courts and backhouses in place of scattered detached houses.
    # CS-5 C5 scores ward patterns from slopes and frontage before that fill.
    # CB1 D3 adds typed premises, anchors and household counts to the hashed chunks.
    old = {
        'village-150': '315c2f4f767aa544351de48b1f4b345cfc400d3fe5ba2cb89ffd4fca59320f1e',
        'city-60000-river': 'ba56bd86164b3ff03f4bf37090959bef203e40d65527c9dfa603fc26b928d7c9',
    }
    if not NODE:
        pytest.skip('Node is required for the city engine tests')
    result = subprocess.run([NODE, 'tests/fixtures/city-engines/parity.mjs', *old],
                            cwd=ROOT, check=True, capture_output=True, text=True)
    for name, output in json.loads(result.stdout).items():
        assert hashlib.sha256(json.dumps(output, sort_keys=True).encode()).hexdigest() == old[name]


def test_area_drives_growth_before_streets_and_quarters_are_filled():
    run("""
    for(const [people,areas] of [[3000,[0.05,0.18,1.2]], [90000,[3,12]]]){
      for(const target of areas){
        const input=inputFor(people);
        input.recipe.settlement.targetAreaKm2=target;
        const made=await city.generateCity(input);
        const rings=made.header.plan.footprint;
        const built=rings.reduce((sum,r)=>sum+Math.abs(r.reduce((a,p,i)=>{
          const q=r[(i+1)%r.length];return a+p[0]*q[1]-p[1]*q[0];
        },0))/2e6,0);
        assert.ok(Math.abs(built/target-1)<0.08,JSON.stringify({people,target,built}));
        assert.ok(Math.abs(made.header.plan.area_km2/target-1)<0.08);
        assert.ok(made.header.population.placed>=people*.90,JSON.stringify(made.header.population));
        assert.ok(made.header.stats.blocks>0 && made.header.stats.buildings>0);
      }
    }
    """)


def test_warning_thresholds_and_units():
    run("""
    const {unusualDensity}=await import('./web/city-editor.js');
    await import('./web/units.js');
    const u=globalThis.AtlasUnits;
    assert.equal(u.areaKm2('', 'metric'),null);
    assert.equal(u.areaKm2('3.5','metric'),3.5);
    assert.ok(Math.abs(u.areaKm2(1,'imperial')-2.589988110336)<1e-12);
    for(const population of [49,50,60000,60001]){
      const km2=u.areaKm2(u.convert('area-km2',1,'imperial'),'imperial');
      assert.equal(unusualDensity(population,km2),population===49||population===60001);
    }
    """)


def test_explicit_blank_and_absent_area_have_identical_saved_output():
    run("""
    const {createHash}=await import('node:crypto');
    async function fingerprint(input){
      const packed=await doc.packForSave(await city.generateCity(input));
      return createHash('sha256').update(doc.canonicalJSON(packed)).digest('hex');
    }
    for(const n of [800,60000]){
      const input=inputFor(n);
      const before=await fingerprint(input);
      input.recipe.settlement.targetAreaKm2='';
      assert.equal(await fingerprint(input),before);
      input.recipe.settlement.targetAreaKm2=null;
      assert.equal(await fingerprint(input),before);
    }
    """)


def test_settlement_dossier_target_reaches_city_site_plan_and_saved_record(tmp_path, monkeypatch):
    from settlement_world_fixtures import inland_site
    from tests.professionalization_world import build_professionalization_world
    from world import city_document, city_world, gazetteer
    from world.city_site import city_site
    from world.lore_override import save_lore_overrides

    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    folder = build_professionalization_world(tmp_path)
    inland_site(folder)
    def site():
        return city_site(str(folder), folder.name, 'C1', cell_m=25)

    def fingerprint(reading):
        reading['recipe']['worldContext']['source'].pop('captured_at')
        return hashlib.sha256(json.dumps(reading, sort_keys=True).encode()).hexdigest()

    plain = fingerprint(site())
    edits = {'settlements': {'C1': {'summary': 'Market town', 'target_area_km2': 1.7}}}
    save_lore_overrides(str(folder), edits)
    dossier = gazetteer.build_gazetteer_entry(str(folder), 'cities:C1')
    assert dossier['target_area_km2'] == 1.7
    reading = site()
    assert reading['recipe']['settlement']['targetAreaKm2'] == 1.7
    # Use the same ground and recipe the browser decodes from city-site.
    packed = run("const site=" + json.dumps(reading) + """;
    const field=terrain.fieldToDocument(await terrain.fieldFromSite(site));
    const made=await city.generateCity({version:1,site:site.site,id:'C1',recipe:site.recipe,terrain:field});
    out(await doc.packForSave(made));
    """)
    from studio_routes.cities import dispatch_city_route
    saved = dispatch_city_route('POST', '/api/cities', worlds_root=str(folder.parent),
                                body={**packed, 'world_id': folder.name, 'place_id': 'C1'})
    assert saved.status == 201, saved.body
    stats = city_world.stats(city_document.read_header(folder / 'cities' / 'C1'), {})
    assert stats['target_area_km2'] == 1.7
    assert stats['area_km2'] == pytest.approx(1.7, rel=.08)
    assert stats['density_per_km2'] == pytest.approx(stats['population']['placed'] / stats['area_km2'])
    section = next(s for s in gazetteer.build_gazetteer_entry(str(folder), 'cities:C1')['sections'] if s['id'] == 'city')
    assert any('Aimed 1.7 km², built' in str(f['value']) for f in section['facts'])
    assert any(f['label'] == 'Density' for f in section['facts'])
    edits['settlements']['C1']['target_area_km2'] = None
    save_lore_overrides(str(folder), edits)
    assert fingerprint(site()) == plain


def test_world_map_sketch_and_generated_sheet_plan_on_the_target(tmp_path, monkeypatch):
    from settlement_world_fixtures import inland_site
    from tests.professionalization_world import build_professionalization_world
    from world import city_fabric, city_plans, town_plans
    from world.lore_override import save_lore_overrides

    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    folder = build_professionalization_world(tmp_path)
    inland_site(folder)
    def outline_area(drawing):
        flat = drawing['layers']['outline'][0]
        return city_fabric.polygon_area(list(zip(flat[::2], flat[1::2]))) / 1e6

    plain = town_plans.town_sketch(str(folder), 'C1')
    save_lore_overrides(str(folder), {'settlements': {'C1': {'target_area_km2': 3}}})
    sketch = town_plans.town_sketch(str(folder), 'C1')
    assert outline_area(sketch) == pytest.approx(3, rel=.03)
    assert sketch['layers']['ground'] != plain['layers']['ground']
    index = town_plans.plans_index(str(folder))
    assert next(row for row in index['unplanned'] if row[0] == 'C1')[-1] == 3
    city_plans.render_saved_city_plans(str(folder), width_px=360)
    assert outline_area(town_plans.plan_drawing(str(folder), 'C1')) == pytest.approx(3, rel=.03)
    save_lore_overrides(str(folder), {})
    assert town_plans.town_sketch(str(folder), 'C1') == plain


def test_a_confined_site_reports_the_ground_it_could_build():
    run("""
    const input=inputFor(1000);
    input.recipe.settlement.targetAreaKm2=2;
    input.terrain=terrain.fieldToDocument(terrain.flatField({
      extent:[-250,-250,500,500],heightM:10,cellM:5,
      water:[{kind:'lake',id:'lake-1',polygon:[[50,50],[150,50],[150,150],[50,150]]}],
    }));
    const {header}=await city.generateCity(input);
    assert.equal(header.recipe.settlement.targetAreaKm2,2);
    // The half-kilometre square is all the site offers. The interior lake
    // is excluded even though the city's outer outline surrounds it.
    assert.ok(Math.abs(header.plan.area_km2-.24)<.002);
    assert.ok(header.population.placed>0);
    """)
