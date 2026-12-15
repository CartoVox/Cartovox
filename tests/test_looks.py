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
