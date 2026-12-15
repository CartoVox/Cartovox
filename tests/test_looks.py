"""City paint compatibility at the JSON / module-worker boundary."""
from city_node import run


def test_first_worker_message_has_the_complete_catalogue_and_original_paint():
    assert run("""
const old = await import('./tests/fixtures/looks/legacy-styles.mjs');
const art = await import('./web/cartovox-city-art-styles.js');
const {paint} = await import('./web/cartovox-city-paint.js');
const {indexChunk} = await import('./web/cartovox-city-index.js');
const {createHash} = await import('node:crypto');
const looks = globalThis.CartoVoxLook;
assert.ok(looks, 'The tile worker must have looks before it receives load');
assert.deepEqual(art.STYLE_IDS, old.STYLE_IDS);
assert.deepEqual(art.FEATURED_STYLES, old.FEATURED_STYLES);
assert.deepEqual(Object.keys(art.STYLES), Object.keys(old.STYLES));
const generated = await city.generateCity(inputFor(800));
const district = generated.header.plan.districts.find(d=>d.type!=='network');
const chunk = doc.decodeChunk(generated.chunks.get(district.id));
const snapshot = id => {
  const ops = paint(indexChunk(chunk),id,'full',district.bbox);
  assert.ok(ops.length);
  // The chunk is the same object in both runs. Hash all the emitted commands,
  // including source indices, geometry, colours, stipples and their ordering.
  return createHash('sha256').update(JSON.stringify(ops, (k,v)=>v===chunk ? district.id : v)).digest('hex');
};
for (const [id, original] of Object.entries(old.STYLES)) {
  const resolved = art.STYLES[id];
  assert.deepEqual(resolved, original, id);
  const actual = snapshot(id);
  art.STYLES[id] = original;
  assert.equal(actual, snapshot(id), id);
  art.STYLES[id] = resolved;
}
out(Object.keys(art.STYLES).length);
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
