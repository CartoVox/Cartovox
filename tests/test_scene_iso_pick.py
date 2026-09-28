"""The isometric picture: what a click picks, and the lamps and captions it draws.

A click is answered with the same exact line-of-sight test the depth order is
proved against (`hitHeight`): the piece met highest along the line through
the pixel is the one the reader sees, so it is the one picked.
"""
from test_scene_iso import run


PICTURE = r"""
/* Where a point in view metres at height z lands on a picture drawn at
   w x h, the way render() fits it (margin 4%). */
function pixel(model, w, h, x, y, z) {
  const [x0, y0, x1, y1] = iso.extent(model);
  const pad = Math.round(Math.min(w, h) * 0.04);
  const s = Math.min((w - pad * 2) / (x1 - x0), (h - pad * 2) / (y1 - y0));
  const ox = (w - (x1 - x0) * s) / 2 - x0 * s, oy = (h - (y1 - y0) * s) / 2 - y0 * s;
  const [sx, sy] = iso.project(x, y, z);
  return [sx * s + ox, sy * s + oy];
}
const top = (model, id) => {
  const u = model.units.find(v => v.object === id);
  const cx = u.poly.reduce((a, p) => a + p[0], 0) / u.poly.length, cy = u.poly.reduce((a, p) => a + p[1], 0) / u.poly.length;
  return [cx, cy, u.z1];
};
"""


def test_a_click_picks_the_piece_in_front_and_what_lies_on_the_floor():
    run(PICTURE + r"""
      // Two blocks, the second standing in front (south-east) of the first,
      // and a rug on the floor clear of both.
      const back = obj({id: 'back', kind: 'rectangle', name: 'Crate stack', x: 45, y: 45, size: 8, height: 8});
      const front = obj({id: 'front', kind: 'rectangle', name: 'Wall block', x: 51, y: 51, size: 8, height: 4});
      const rug = obj({id: 'rug', kind: 'rectangle', name: 'Rug', x: 25, y: 70, size: 8, fill: '#aa3322'});
      const model = iso.model(scene([back, front, rug]), catalog, {view: 0});
      const W = 1200, H = 900;
      const [fx, fy] = pixel(model, W, H, ...top(model, 'front'));
      assert.equal(iso.pick(model, {width: W, height: H}, fx, fy), 'front');
      const [bx, by] = pixel(model, W, H, ...top(model, 'back'));
      assert.equal(iso.pick(model, {width: W, height: H}, bx, by), 'back');
      // The rug lies on the ground: its middle, projected at z 0.
      const [rx, ry] = model.toView(250, 700);
      const [px, py] = pixel(model, W, H, rx, ry, 0);
      assert.equal(iso.pick(model, {width: W, height: H}, px, py), 'rug');
      // Bare ground picks nothing.
      const [gx, gy] = model.toView(900, 150);
      assert.equal(iso.pick(model, {width: W, height: H}, ...pixel(model, W, H, gx, gy, 0)), null);
      // Whichever corner it is seen from, the taller stack's top is in view.
      for (const view of [1, 2, 3]) {
        const turned = iso.model(scene([back, front, rug]), catalog, {view});
        const [tx, ty] = pixel(turned, W, H, ...top(turned, 'back'));
        assert.equal(iso.pick(turned, {width: W, height: H}, tx, ty), 'back');
      }
      // Seen from the north-west the tall stack stands in front of the low
      // block, and a click on the low block's middle meets the stack first.
      const behind = iso.model(scene([back, front, rug]), catalog, {view: 2});
      const [hx, hy] = pixel(behind, W, H, ...top(behind, 'front'));
      const hits = behind.units.filter(u => u.object).map(u => [u.object,
        iso.hitHeight(u, ...iso.project(...top(behind, 'front')))]).filter(([, z]) => z !== null);
      const seen = hits.reduce((a, b) => (b[1] > a[1] ? b : a))[0];
      assert.equal(iso.pick(behind, {width: W, height: H}, hx, hy), seen);
    """)


def test_a_click_on_a_door_picks_the_door():
    run(PICTURE + r"""
      const wall = obj({id: 'wall', kind: 'path', name: 'Wall', x: 50, y: 50, size: 40, height: 10, width: 6,
        points: [[-1, 0], [1, 0]], fill: 'none'});
      const door = obj({id: 'door', kind: 'door', name: 'Door', x: 50, y: 50 - 0.89 * 2.5, size: 5});
      const model = iso.model(scene([wall, door]), catalog, {view: 0, cutaway: 'full'});
      const u = model.units.find(v => v.object === 'door');
      assert.ok(u, 'the door is a piece of its own');
      const c = u.poly.reduce((a, p) => [a[0] + p[0] / u.poly.length, a[1] + p[1] / u.poly.length], [0, 0]);
      assert.equal(iso.pick(model, {width: 1000, height: 800}, ...pixel(model, 1000, 800, c[0], c[1], (u.z0 + u.z1) / 2)), 'door');
    """)


def test_the_scenes_lamps_and_captions_are_in_the_picture_when_asked_for():
    run(PICTURE + r"""
      const lit = {lighting: {enabled: true, darkness: 0.6, shade: '#101830',
        lights: [{id: 'l', name: 'Hearth', x: 30, y: 40, radius: 10, intensity: 0.9, softness: 0.5, color: '#ffaa55'}]},
        page_labels: [{text: 'The Crooked Oar', role: 'caption', x: 50, y: 8, size: 1.5},
                      {text: 'Taproom', role: 'region', x: 30, y: 40, size: 1}]};
      const block = obj({kind: 'rectangle', name: 'Bar', x: 50, y: 50, size: 6, height: 3});
      const model = iso.model(scene([block], {appearance: lit}), catalog, {view: 0});
      assert.equal(model.lighting.darkness, 0.6);
      const light = model.lighting.lights[0];
      const at = model.toView(300, 400);
      close(light.c[0], at[0]); close(light.c[1], at[1]);
      // A radius of 10% of the sheet, in metres: the scene is 100 ft across.
      close(light.r, 10 * 10 * model.sheet.m);
      assert.deepEqual(model.captions.map(c => [c.text, c.at === null]), [['The Crooked Oar', true], ['Taproom', false]]);
      // Off, or lighting off: none of it.
      assert.equal(iso.model(scene([block], {appearance: lit}), catalog, {lamps: false}).lighting, null);
      assert.deepEqual(iso.model(scene([block], {appearance: lit}), catalog, {captions: false}).captions, []);
      const dark = {...lit, lighting: {...lit.lighting, enabled: false}};
      assert.equal(iso.model(scene([block], {appearance: dark}), catalog, {}).lighting, null);
      // And a scene with neither draws exactly the model it drew before.
      const plain = iso.model(scene([block]), catalog, {});
      assert.equal(plain.lighting, null); assert.deepEqual(plain.captions, []);
    """)
