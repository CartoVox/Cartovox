"""City paint compatibility at the JSON / module-worker boundary."""
from city_node import run


def test_first_worker_message_has_the_complete_catalogue_and_original_paint():
    assert run("""
const art = await import('./web/cartovox-city-art-styles.js');
const {paint} = await import('./web/cartovox-city-paint.js');
const {indexChunk} = await import('./web/cartovox-city-index.js');
const {createHash} = await import('node:crypto');
const looks = globalThis.CartoVoxLook;
assert.ok(looks, 'The tile worker must have looks before it receives load');
const generated = await city.generateCity(inputFor(800));
const district = generated.header.plan.districts.find(d=>d.type!=='network');
const chunk = doc.decodeChunk(generated.chunks.get(district.id));
const snapshot = id => {
  const ops = paint(indexChunk(chunk),id,'full',district.bbox);
  assert.ok(ops.length);
  // The chunk is the same object in both runs. Hash all the emitted commands,
  // including source indices, geometry, colours, stipples and their ordering.
  return createHash('sha256').update(JSON.stringify(ops, (k,v)=>v===chunk ? district.id : typeof v==='number' ? +v.toFixed(6) : v)).digest('hex');
};
const fixture = JSON.parse((await import('node:fs')).readFileSync('tests/fixtures/looks/paint.json'));
for (const [id, original] of Object.entries(fixture)) {
  assert.ok(art.STYLES[id], id);
  assert.equal(snapshot(id), original, id);
}
out(Object.keys(fixture).length);
""") == 63


def test_shared_groups_match_everywhere_and_do_not_replace_city_colours():
    from world import looks

    data = run("""
const art = await import('./web/cartovox-city-art-styles.js');
const api = globalThis.CartoVoxLook;
const names = [...Object.keys(art.STYLES), 'old-map@winter~norse~ruin:0.5'];
api.groups('old-map').ink.line = 'changed';
const result = Object.fromEntries(names.map(id => [id, api.groups(id)]));
assert.deepEqual(result.plan.light, art.DEFAULT_LIGHT);
out(result);
""")
    for key, groups in data.items():
        assert groups == looks.groups(key)
        style = looks.resolve(key)
        assert isinstance(style['paper'], str) and isinstance(style['ink'], str)
        assert groups['paper']['texture'] == style['textures']['paper']
        for role, mm in groups['type']['sizes_mm'].items():
            assert abs(mm * 96 / 25.4 - style['type'][role]['size']) < .001
    assert data['old-map']['ink']['line'] == 'double'
    assert data['plan']['forms'] == {'roofs': {}, 'footprints': {}}
    assert data['plan']['ink'] == {}
    norse = data['old-map@winter~norse~ruin:0.5']
    assert norse['forms']['roofs']['gable'] == .7
    assert norse['trees']['temperate'] == 'conifer'
    assert norse['materials']['roof.turf'] == looks.resolve('old-map@winter~norse~ruin:0.5')['materials']['turf']['base']


def test_optional_group_schema_in_both_readers():
    import json

    import pytest

    from world import looks

    good = dict(looks.ready()['looks']['plan'], forms={'roofs': {'flat': .6, 'hip': .4}},
                trees={'temperate': 'conifer'}, paper={'texture': 'grain'}, light={'sun': 0, 'shadows': False},
                ink={'line': 'wobble', 'wobble_mm': 0}, type={'sizes_mm': {'title': 6}},
                scene={'object_style': {'fill': '#ffffff'}, 'local': {}}, world={'map_style': 'natural'})
    bad = [{'forms': {'footprints': {'long': 2}}}, {'forms': {'roofs': {'a': -.4, 'b': 1.4}}},
           {'trees': {'temperate': []}}, {'ink': {'spacing_mm': -1}}, {'ink': '#abc'},
           {'paper': {'texture': 1}}, {'light': {'sun': 360}}, {'light': {'shadows': 0}},
           {'type': {'sizes_mm': {'title': 0}}}, {'scene': {'object_style': []}},
           {'scene': {'local': False}}, {'world': {'map_style': '../invalid'}}]
    looks.validate(good)
    for override in bad:
        with pytest.raises(ValueError):
            looks.validate({**good, **override})
    assert run("""
await import('./web/cartovox-city-art-styles.js');
const {validate} = globalThis.CartoVoxLook;
const [good,bad] = %s;
validate(good);
for (const override of bad) assert.throws(() => validate({...good, ...override}));
out(true);
""" % json.dumps([good, bad]))


def test_world_appearance_and_the_city_painted_on_each_ramp_are_preserved():
    import hashlib
    import json

    from world import cartography, looks
    from world.map_appearance import MAP_STYLES

    # All eight pre-catalogue directions, including the navy chart variant.
    payload = json.dumps(cartography.ART_DIRECTIONS, sort_keys=True).encode()
    assert hashlib.sha256(payload).hexdigest() == 'e86da0ecdf71aa8fb3ff7960c7ee2abeefae90582ce208db70c19446331d24ca'
    for name in looks.ids():
        assert looks.groups(name)['world']['map_style'] in MAP_STYLES
    painted = run("""
const {cityForWorld} = await import('./web/cartovox-city-art-styles.js');
const {PALETTES} = await import('./web/cartovox-settlement.js');
for (const name of Object.keys(PALETTES)) assert.ok(globalThis.CartoVoxLook.resolve(name));
out(%s.map(cityForWorld));
""" % json.dumps(list(MAP_STYLES)))
    expected = {id_: 'plan' for id_ in MAP_STYLES}
    for name, ramps in {
        'engraved': 'parchment vintage classic portolan', 'adventure': 'fantasy illustrated watercolour',
        'ink-and-wash': 'paper ink_wash woodcut', 'atlas-colour': 'tints tints_fine graphical minimal admiralty',
        'night': 'night dusk ember aurora', 'survey': 'blueprint',
    }.items():
        expected.update(dict.fromkeys(ramps.split(), name))
    assert dict(zip(MAP_STYLES, painted)) == expected
