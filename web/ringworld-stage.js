/* The ringworld workshop's pictures (ringworld-create.js): the ring as a
   turnable 3D band, its true-scale cross-section, and the small globe the
   author picks a saved globe's great circle on.

   Nothing here makes terrain. Before candidates the band is a plain floor;
   once the workshop has a candidate, the band is wrapped in the server's own
   unrolled relief for that seed (the picture its ring portrait is painted
   from). Every picture is drawn when something it shows changes, never on a
   timer: a drag draws one frame per move and stops when the pointer does.

   The 3D band gives way to the cross-section alone when motion is reduced,
   Safe graphics is on, WebGL 2 is missing or the browser draws without a
   graphics processor, or when the graphics device is lost. */
(() => {
  'use strict';
  const root = globalThis;
  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const SVG = 'http://www.w3.org/2000/svg';
  const RAD = Math.PI / 180;
  const TAU = Math.PI * 2;
  const wrap180 = value => ((value + 180) % 360 + 360) % 360 - 180;
  const round = (value, places = 2) => Number(value.toFixed(places)) || 0;
  // A reading as the reader's language writes it (web/formatting.js): "12,5" in German.
  const figure = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(Number(value), options, null);
  const tenths = value => figure(value, {minimumFractionDigits: 1, maximumFractionDigits: 1});

  /* -- The saved globe's great circle ------------------------------------- */

  function vector({lat, lon}) {
    const phi = lat * RAD;
    const lambda = lon * RAD;
    return [Math.cos(phi) * Math.cos(lambda), Math.cos(phi) * Math.sin(lambda), Math.sin(phi)];
  }

  function place([x, y, z]) {
    return {lat: Math.asin(Math.max(-1, Math.min(1, z))) / RAD, lon: Math.atan2(y, x) / RAD};
  }

  /* The great circle from point a through point b, as world/ringworld.py
     globe_coordinates reads it: the belt's centreline leaves the ascending
     node (longitude ``node_deg``) heading north at ``inclination_deg`` to
     the equator, and the map's east runs from a toward b. None when the two
     points are one place or opposite ends of the globe. */
  function greatCircle(a, b) {
    const [ax, ay, az] = vector(a);
    const [bx, by, bz] = vector(b);
    const normal = [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx];
    const length = Math.hypot(...normal);
    if (length < 1e-6) return null;
    const [nx, ny, nz] = normal.map(value => value / length);
    const inclination = Math.acos(Math.max(-1, Math.min(1, nz))) / RAD;
    const node = Math.hypot(nx, ny) < 1e-9 ? 0 : Math.atan2(nx, -ny) / RAD;
    return {inclination_deg: round(inclination), node_deg: round(wrap180(node))};
  }

  /* The point ``along`` degrees past the ascending node on that circle. */
  function circlePoint(inclination, node, along) {
    const i = inclination * RAD;
    const o = node * RAD;
    const a = along * RAD;
    return place([
      Math.cos(a) * Math.cos(o) - Math.sin(a) * Math.cos(i) * Math.sin(o),
      Math.cos(a) * Math.sin(o) + Math.sin(a) * Math.cos(i) * Math.cos(o),
      Math.sin(a) * Math.sin(i),
    ]);
  }

  /* How far from the circle a point lies, degrees. */
  function offCircle(inclination, node, point) {
    const i = inclination * RAD;
    const o = node * RAD;
    const normal = [Math.sin(i) * Math.sin(o), -Math.sin(i) * Math.cos(o), Math.cos(i)];
    const [x, y, z] = vector(point);
    return Math.abs(Math.asin(Math.max(-1, Math.min(1, normal[0] * x + normal[1] * y + normal[2] * z)))) / RAD;
  }

  /* The whole globe stretched onto the belt puts the map's east-west seam
     at longitude 180 + phase (+ the node, which that placement does not
     send): the seam phase that puts it at ``lon``. */
  function seamPhase(lon) {
    return round(wrap180(lon - 180));
  }

  /* -- The cross-section, to scale ---------------------------------------- */

  const SECTION = {width: 400, side: 24, top: 34, rise: 120, foot: 48};

  /* Where each part of the section is drawn, in the SVG's units: the floor
     across the width, the spin axis above it (broken off when it is too far
     to draw), the rim walls, one scale height of air, the rim seas and the
     lamp on the axis. One scale for both directions. */
  function sectionGeometry({width_km, radius_km, rim_km, field, holder, air_km, sea_share = 0,
    lamp = null}) {
    const {width, side, top, rise, foot} = SECTION;
    const floor = width - 2 * side;
    const scale = floor / width_km;
    const radius = radius_km * scale;
    const broken = !(radius <= rise);
    const height = broken ? rise : radius;
    const floorY = top + height;
    const axisY = top;
    const reach = Math.min(rim_km, radius_km) * scale;
    const wall = field ? 0 : Math.min(reach, height);
    const air = Math.min(air_km * scale, height);
    const centre = side + floor / 2;
    const lampX = km => Math.max(side, Math.min(side + floor, centre + km * scale));
    const tilt = deg => Math.tan(Math.max(-89, Math.min(89, deg)) * RAD) * radius_km;
    return {
      viewBox: [0, 0, width, floorY + foot], scale, broken, left: side, right: side + floor, centre,
      floorY, axisY, wall, wallThin: !field && rim_km * scale < 1, closed: holder === 'dome' || (!field && rim_km >= radius_km),
      air, airThin: air_km * scale < 1, sea: floor * Math.max(0, sea_share),
      lamp: lamp ? {x: lampX(tilt(lamp.offset_deg)),
        from: lampX(tilt(lamp.offset_deg - lamp.swing_deg)), to: lampX(tilt(lamp.offset_deg + lamp.swing_deg))} : null,
    };
  }

  function distance(km) {
    // As the reader's language writes it (web/formatting.js): "1.910 km" in German.
    const format = value => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, {maximumSignificantDigits: 4}, null);
    return km < 1 ? t('{m} m', {m: format(km * 1000)}) : t('{km} km', {km: format(km)});
  }

  function svgNode(tag, attributes = {}, text = '') {
    const node = root.document.createElementNS(SVG, tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
    if (text) node.textContent = text;
    return node;
  }

  let sections = 0;
  /* Draw the section into ``svg`` (cleared first). */
  function drawSection(svg, dims) {
    const g = sectionGeometry(dims);
    const id = svg.dataset.gradient || (svg.dataset.gradient = 'ring-air-' + (++sections));
    svg.replaceChildren();
    svg.setAttribute('viewBox', g.viewBox.join(' '));
    const label = t('Cross-section to scale: floor {width}, rim walls {walls}, spin axis {radius} above the floor', {
      width: distance(dims.width_km), walls: dims.field ? t('none') : distance(dims.rim_km),
      radius: distance(dims.radius_km),
    });
    const description = [label, dims.sectionChoices].filter(Boolean).join(' · ');
    svg.setAttribute('aria-label', description);
    svg.append(svgNode('title', {}, description));
    const fade = svgNode('linearGradient', {id, x1: 0, y1: 1, x2: 0, y2: 0});
    fade.append(svgNode('stop', {offset: 0, class: 'ring-section-air-stop'}),
      svgNode('stop', {offset: 1, class: 'ring-section-air-stop', 'stop-opacity': 0}));
    const defs = svgNode('defs');
    defs.append(fade);
    svg.append(defs);
    const text = (x, y, words, anchor = 'middle', extra = '') => svg.append(svgNode('text', {
      x, y, 'text-anchor': anchor, class: ('ring-section-label ' + extra).trim()}, words));
    // Air: three scale heights, fading, so its depth reads against the walls.
    const airTop = Math.max(g.axisY, g.floorY - Math.max(1, g.air * 3));
    svg.append(svgNode('rect', {x: g.left, y: airTop, width: g.right - g.left, height: g.floorY - airTop,
      fill: `url(#${id})`, class: 'ring-section-air'}));
    // The spin axis, broken off when it is too far above the floor to draw.
    svg.append(svgNode('line', {x1: g.left, y1: g.axisY, x2: g.right, y2: g.axisY, class: 'ring-section-axis'}));
    svg.append(svgNode('line', {x1: g.centre, y1: g.floorY, x2: g.centre, y2: g.axisY, class: 'ring-section-radius'}));
    if (g.broken) {
      const y = g.axisY + (g.floorY - g.axisY) / 2;
      for (const shift of [-3, 3]) {
        svg.append(svgNode('line', {x1: g.centre - 7, y1: y + shift + 3, x2: g.centre + 7, y2: y + shift - 3,
          class: 'ring-section-break'}));
      }
    }
    text(g.centre + 6, g.axisY + (g.floorY - g.axisY) / 2 - 8, t('{radius} to the spin axis',
      {radius: distance(dims.radius_km)}), 'start');
    text(g.left, g.axisY - 8, t('Spin axis'), 'start', 'ring-section-quiet');
    if (g.lamp) {
      svg.append(svgNode('line', {x1: g.lamp.from, y1: g.axisY, x2: g.lamp.to, y2: g.axisY, class: 'ring-section-swing'}));
      svg.append(svgNode('circle', {cx: g.lamp.x, cy: g.axisY, r: 6, class: 'ring-section-lamp'}));
      text(g.lamp.x, g.axisY - 10, t('Lamp'), 'middle', 'ring-section-quiet');
    }
    // The floor, its seas inside each rim, and the walls.
    svg.append(svgNode('line', {x1: g.left, y1: g.floorY, x2: g.right, y2: g.floorY, class: 'ring-section-floor'}));
    const span = g.right - g.left;
    const hasTreatment = dims.edge === 'shelves' || dims.edge === 'spillways';
    const toe = dims.field || !dims.rim_km ? 0 : span * (dims.holder === 'terraces' ? .08 : .04);
    for (const [x, sign] of [[g.left, 1], [g.right, -1]]) {
      const shore = x + sign * (hasTreatment || dims.holder === 'terraces' ? toe : 0);
      if (g.sea > 0) {
        svg.append(svgNode('line', {x1: shore, y1: g.floorY, x2: shore + sign * g.sea,
          y2: g.floorY, class: 'ring-section-sea'}));
      }
      if (hasTreatment) {
        // Show the shallow shelf or a section through a chute; the
        // candidate map supplies the actual inland heights and headlands.
        const start = shore + sign * g.sea, end = start + sign * span * .08;
        const depth = (dims.edge === 'shelves' ? .06 : .4) * g.scale;
        svg.append(svgNode('path', {d: `M ${shore} ${g.floorY + depth} H ${start} L ${end} ${g.floorY}`,
          fill: 'none', class: 'ring-section-sea'}));
      }
    }
    for (const x of [g.left, g.right]) {
      if (dims.field) {
        svg.append(svgNode('line', {x1: x, y1: g.floorY, x2: x, y2: airTop, class: 'ring-section-field'}));
      } else if (dims.holder === 'terraces' && g.wall > 0) {
        const tread = (g.right - g.left) * .02 * (x === g.left ? 1 : -1);
        let d = `M ${x} ${g.floorY} v ${-g.wall}`;
        for (let i = 0; i < 4; i++) d += ` h ${tread} v ${g.wall / 4}`;
        svg.append(svgNode('path', {d, fill: 'none', class: 'ring-section-wall'}));
      } else {
        svg.append(svgNode('line', {x1: x, y1: g.floorY, x2: x, y2: g.floorY - Math.max(1, g.wall),
          class: 'ring-section-wall'}));
      }
    }
    if (dims.holder === 'dome') {
      const y = g.floorY - g.wall;
      const rise = Math.min((g.right - g.left) * .05, y - g.axisY);
      svg.append(svgNode('path', {d: `M ${g.left} ${y} Q ${g.centre} ${y - 2 * rise} ${g.right} ${y}`,
        fill: 'none', class: 'ring-section-field'}));
    }
    const under = g.floorY + 16;
    text(g.left, under, t('South rim'), 'start', 'ring-section-quiet');
    text(g.right, under, t('North rim'), 'end', 'ring-section-quiet');
    text(g.centre, under, t('Floor {width}', {width: distance(dims.width_km)}));
    const notes = [dims.field ? t('Transparent field at both rims')
      : dims.holder === 'dome' ? t('Roofed dome')
        : g.closed ? t('End walls {height}, closing the cylinder', {height: distance(dims.rim_km)})
        : t('Rim walls {height}', {height: distance(dims.rim_km)}),
    t('Air thins by half every {height}', {height: distance(dims.air_km * Math.LN2)})];
    text(g.centre, under + 18, notes.join(' · '), 'middle', 'ring-section-quiet');
    svg.dataset.broken = String(g.broken);
    return g;
  }

  /* -- Whether the 3D band may draw -------------------------------------- */

  function reducedMotion(win = root) {
    return win.document?.documentElement?.getAttribute?.('data-motion') === 'reduced'
      || Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
  }

  function softwareRenderer(gl) {
    const debug = gl.getExtension('WEBGL_debug_renderer_info');
    const name = String(gl.getParameter(debug ? debug.UNMASKED_RENDERER_WEBGL : gl.RENDERER) || '');
    return /SwiftShader|llvmpipe|softpipe|software|WARP/i.test(name);
  }

  async function safeGraphics(win = root) {
    try {
      const answer = await win.pywebview?.api?.graphics_settings?.();
      return Boolean(answer?.safe);
    } catch (_error) {
      return false;
    }
  }

  const REASONS = {
    motion: 'The 3D ring is off because motion is reduced.',
    safe: 'The 3D ring is off because Safe graphics is on.',
    webgl: 'The 3D ring is off because this browser has no WebGL 2.',
    software: 'The 3D ring is off because this computer is drawing without a graphics processor.',
    lost: 'The 3D ring stopped because the graphics device was lost.',
  };

  /* -- The 3D band ------------------------------------------------------- */

  const VERTEX = `#version 300 es
in vec3 aPos;
in vec3 aNormal;
in vec2 aUv;
in float aKind;
uniform mat4 uView;
out vec3 vPos;
out vec3 vNormal;
out vec2 vUv;
out float vKind;
void main() {
  vPos = aPos; vNormal = aNormal; vUv = aUv; vKind = aKind;
  gl_Position = uView * vec4(aPos, 1.0);
}`;
  const FRAGMENT = `#version 300 es
precision highp float;
in vec3 vPos;
in vec3 vNormal;
in vec2 vUv;
in float vKind;
uniform sampler2D uPicture;
uniform bool uHasPicture;
uniform int uLight;
uniform float uScreens;
uniform float uDaylight;
uniform float uLampY;
out vec4 colour;
void main() {
  vec3 n = normalize(vNormal);
  vec3 base;
  float lit;
  if (vKind < 0.5) {
    base = uHasPicture ? texture(uPicture, vUv).rgb : vec3(0.55, 0.62, 0.50);
    if (uLight == 0) {
      lit = max(dot(n, normalize(vec3(0.0, uLampY, 0.0) - vPos)), 0.0);
      if (uDaylight < 0.999) {
        float turn = fract(vUv.x * uScreens);
        float edge = 0.01 * uScreens;
        lit *= mix(1.0, 0.4, smoothstep(uDaylight - edge, uDaylight, turn));
      }
    } else if (uLight == 1) {
      lit = 0.25 + 0.75 * max(dot(n, normalize(vec3(0.8, 0.35, 0.5))), 0.0);
    } else {
      lit = 0.9;
    }
  } else {
    base = vKind < 1.5 ? vec3(0.62, 0.62, 0.66) : vec3(0.34, 0.35, 0.40);
    lit = 0.45 + 0.55 * max(dot(n, normalize(vec3(0.3, 0.8, 0.5))), 0.0);
  }
  colour = vec4(base * (0.22 + 0.78 * lit), 1.0);
}`;

  /* The band, its two rim walls and its outer hull, the ring's axis along
     y and its floor at radius 1: ``across`` is the belt's width over its
     radius and ``wall`` the walls' height over it. Triangles face the side
     they are seen from, so the floor shows from inside and the hull from
     outside without fighting. */
  function bandMesh(across, wall, segments = 192) {
    const values = [];
    const push = (x, y, z, nx, ny, nz, u, v, kind) => values.push(x, y, z, nx, ny, nz, u, v, kind);
    const half = across / 2;
    const quad = (corners, kind) => {
      const [a, b, c, d] = corners;
      for (const corner of [a, b, c, a, c, d]) push(...corner, kind);
    };
    for (let index = 0; index < segments; index++) {
      const u0 = index / segments;
      const u1 = (index + 1) / segments;
      const [c0, s0, c1, s1] = [Math.cos(u0 * TAU), Math.sin(u0 * TAU), Math.cos(u1 * TAU), Math.sin(u1 * TAU)];
      // Floor, facing the axis; the picture's top row is the north rim (+y).
      quad([[c0, -half, s0, -c0, 0, -s0, u0, 1], [c1, -half, s1, -c1, 0, -s1, u1, 1],
        [c1, half, s1, -c1, 0, -s1, u1, 0], [c0, half, s0, -c0, 0, -s0, u0, 0]], 0);
      // Hull, facing out.
      quad([[c0, half, s0, c0, 0, s0, u0, 0], [c1, half, s1, c1, 0, s1, u1, 0],
        [c1, -half, s1, c1, 0, s1, u1, 1], [c0, -half, s0, c0, 0, s0, u0, 1]], 2);
      if (wall > 0) {
        const r = 1 - wall;
        for (const [y, ny] of [[half, -1], [-half, 1]]) {
          const ring = [[c0, y, s0], [c1, y, s1], [c1 * r, y, s1 * r], [c0 * r, y, s0 * r]];
          const face = ring.map(([x, py, z]) => [x, py, z, 0, ny, 0, 0, 0]);
          const back = ring.map(([x, py, z]) => [x, py, z, 0, -ny, 0, 0, 0]);
          quad(ny < 0 ? face : [face[0], face[3], face[2], face[1]], 1);
          quad(ny < 0 ? [back[0], back[3], back[2], back[1]] : back, 1);
        }
      }
    }
    return new Float32Array(values);
  }

  function multiply(a, b) {
    const out = new Array(16).fill(0);
    for (let column = 0; column < 4; column++) {
      for (let row = 0; row < 4; row++) {
        for (let k = 0; k < 4; k++) out[column * 4 + row] += a[k * 4 + row] * b[column * 4 + k];
      }
    }
    return out;
  }

  function camera(aspect, yaw, pitch, reach) {
    const fov = 40 * RAD;
    const distance = reach / Math.sin(fov / 2) * 1.04;
    const near = Math.max(0.01, distance - reach * 1.2);
    const far = distance + reach * 1.2;
    const f = 1 / Math.tan(fov / 2);
    const projection = [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1,
      0, 0, 2 * far * near / (near - far), 0];
    const eye = [distance * Math.cos(pitch) * Math.sin(yaw), distance * Math.sin(pitch),
      distance * Math.cos(pitch) * Math.cos(yaw)];
    const len = Math.hypot(...eye);
    const z = eye.map(value => value / len);
    const upHint = [0, 1, 0];
    let x = [upHint[1] * z[2] - upHint[2] * z[1], upHint[2] * z[0] - upHint[0] * z[2], upHint[0] * z[1] - upHint[1] * z[0]];
    const xl = Math.hypot(...x) || 1;
    x = x.map(value => value / xl);
    const y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const view = [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1];
    return multiply(projection, view);
  }

  function compile(gl, type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader) || 'GL_COMPILE_STATUS');
    return shader;
  }

  /* The stage: a 3D band above the section, or the section alone. ``host``
     receives both; ``onMode`` hears which one shows and why. */
  function createStage(host, {onMode} = {}) {
    const doc = root.document;
    const view = doc.createElement('figure');
    view.className = 'ring-stage-view';
    const canvas = doc.createElement('canvas');
    canvas.className = 'ring-stage-canvas';
    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'img');
    canvas.dataset.draws = '0';
    const viewCaption = doc.createElement('figcaption');
    view.append(canvas, viewCaption);
    const section = doc.createElement('figure');
    section.className = 'ring-section';
    const svg = doc.createElementNS(SVG, 'svg');
    svg.setAttribute('role', 'img');
    svg.classList.add('ring-section-svg');
    const sectionCaption = doc.createElement('figcaption');
    sectionCaption.textContent = t('Across the belt, drawn to scale');
    section.append(svg, sectionCaption);
    const reason = doc.createElement('p');
    reason.className = 'field-note ring-stage-reason';
    reason.hidden = true;
    host.append(view, section, reason);

    let gl = null;
    let program = null;
    let buffer = null;
    let texture = null;
    let count = 0;
    let picture = null;
    let pictureUrl = null;
    let state = null;
    let shape = '';
    // Looking across at the far side's inner floor, the first lit arc.
    let yaw = Math.PI - 0.5;
    let pitch = 0.62;
    let pending = 0;
    let dirty = true;
    let onScreen = true;
    const uniforms = {};

    function setMode(mode, why = '') {
      host.dataset.mode = mode;
      host.dataset.reason = why;
      view.hidden = mode !== '3d';
      reason.hidden = !why;
      reason.textContent = why ? t(REASONS[why]) : '';
      onMode?.(mode, why);
    }

    function fallback(why) {
      if (pending) root.cancelAnimationFrame(pending);
      pending = 0;
      gl = null;
      setMode('section', why);
    }

    function start() {
      if (reducedMotion()) return fallback('motion');
      const context = canvas.getContext('webgl2', {antialias: true, preserveDrawingBuffer: false});
      if (!context) return fallback('webgl');
      if (softwareRenderer(context)) return fallback('software');
      try {
        program = context.createProgram();
        context.attachShader(program, compile(context, context.VERTEX_SHADER, VERTEX));
        context.attachShader(program, compile(context, context.FRAGMENT_SHADER, FRAGMENT));
        context.linkProgram(program);
        if (!context.getProgramParameter(program, context.LINK_STATUS)) throw new Error(context.getProgramInfoLog(program) || 'GL_LINK_STATUS');
      } catch (_error) {
        return fallback('webgl');
      }
      gl = context;
      for (const name of ['uView', 'uPicture', 'uHasPicture', 'uLight', 'uScreens', 'uDaylight', 'uLampY']) {
        uniforms[name] = gl.getUniformLocation(program, name);
      }
      buffer = gl.createBuffer();
      const vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      const stride = 9 * 4;
      for (const [name, size, offset] of [['aPos', 3, 0], ['aNormal', 3, 3], ['aUv', 2, 6], ['aKind', 1, 8]]) {
        const location = gl.getAttribLocation(program, name);
        gl.enableVertexAttribArray(location);
        gl.vertexAttribPointer(location, size, gl.FLOAT, false, stride, offset * 4);
      }
      setMode('3d');
      // Safe graphics is the desktop's answer, and it comes back later.
      safeGraphics().then(safe => { if (safe && gl) fallback('safe'); });
      schedule();
    }

    canvas.addEventListener('webglcontextlost', event => {
      event.preventDefault();
      fallback('lost');
    });

    function upload() {
      if (!gl || !state) return;
      const key = [state.across, state.wall].map(value => value.toFixed(4)).join();
      if (key !== shape) {
        const mesh = bandMesh(state.across, state.wall);
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.bufferData(gl.ARRAY_BUFFER, mesh, gl.STATIC_DRAW);
        count = mesh.length / 9;
        shape = key;
      }
    }

    function draw() {
      pending = 0;
      if (!gl || !state) return;
      if (!onScreen || view.hidden || !canvas.isConnected || !canvas.getClientRects().length) {
        dirty = true;
        return;
      }
      dirty = false;
      const scale = Math.min(root.devicePixelRatio || 1, 2);
      const width = Math.max(1, Math.round(canvas.clientWidth * scale));
      const height = Math.max(1, Math.round(canvas.clientHeight * scale));
      if (canvas.width !== width || canvas.height !== height) Object.assign(canvas, {width, height});
      upload();
      gl.viewport(0, 0, width, height);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.DEPTH_TEST);
      gl.enable(gl.CULL_FACE);
      gl.useProgram(program);
      const reach = Math.hypot(1, state.across / 2);
      gl.uniformMatrix4fv(uniforms.uView, false, camera(width / height, yaw, pitch, reach));
      gl.uniform1i(uniforms.uHasPicture, texture ? 1 : 0);
      gl.uniform1i(uniforms.uLight, {central: 0, orbital: 1, distributed: 2}[state.light] ?? 0);
      gl.uniform1f(uniforms.uScreens, state.screens);
      gl.uniform1f(uniforms.uDaylight, state.daylight);
      gl.uniform1f(uniforms.uLampY, Math.tan(state.lamp_deg * RAD));
      if (texture) {
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.uniform1i(uniforms.uPicture, 0);
      }
      gl.drawArrays(gl.TRIANGLES, 0, count);
      canvas.dataset.draws = String(Number(canvas.dataset.draws) + 1);
    }

    function schedule() {
      if (!gl || pending) return;
      pending = root.requestAnimationFrame(draw);
    }

    // Drawn again only when it comes back into view after a change.
    if (root.IntersectionObserver) {
      new root.IntersectionObserver(entries => {
        onScreen = entries.some(entry => entry.isIntersecting);
        if (onScreen && dirty) schedule();
      }).observe(canvas);
    }
    if (root.ResizeObserver) new root.ResizeObserver(() => { dirty = true; schedule(); }).observe(canvas);

    function turn(dx, dy) {
      yaw += dx;
      pitch = Math.max(-1.45, Math.min(1.45, pitch + dy));
      schedule();
    }
    let drag = null;
    canvas.addEventListener('pointerdown', event => {
      if (!gl) return;
      drag = {x: event.clientX, y: event.clientY};
      canvas.setPointerCapture?.(event.pointerId);
    });
    canvas.addEventListener('pointermove', event => {
      if (!drag) return;
      turn((event.clientX - drag.x) * 0.01, (event.clientY - drag.y) * 0.01);
      drag = {x: event.clientX, y: event.clientY};
    });
    for (const type of ['pointerup', 'pointercancel']) canvas.addEventListener(type, () => { drag = null; });
    canvas.addEventListener('keydown', event => {
      const step = {ArrowLeft: [-0.15, 0], ArrowRight: [0.15, 0], ArrowUp: [0, 0.1], ArrowDown: [0, -0.1]}[event.key];
      if (!step || !gl) return;
      event.preventDefault();
      turn(...step);
    });

    function describe() {
      canvas.setAttribute('aria-label', picture
        ? t('The ring in 3D, wrapped in the candidate’s terrain. Drag or use the arrow keys to turn it.')
        : t('The ring in 3D, a plain floor until there are candidates. Drag or use the arrow keys to turn it.'));
      viewCaption.textContent = picture ? t('The ring with the chosen candidate’s terrain')
        : t('The ring’s shape and light; its terrain comes with the candidates');
    }

    /* What the band and the section show. Unchanged values draw nothing. */
    function update(next) {
      const ring = {
        across: Math.max(0.02, Math.min(4, next.width_km / next.radius_km)),
        wall: next.field ? 0 : Math.max(0.006, Math.min(1, next.rim_km / next.radius_km)),
        light: next.light, screens: Math.max(1, next.screens || 1),
        daylight: next.light === 'central' ? Math.max(0.05, Math.min(1, next.daylight || 0.5)) : 1,
        lamp_deg: next.light === 'central' ? next.lamp?.offset_deg || 0 : 0,
      };
      const sectionKey = JSON.stringify(next);
      if (svg.dataset.key !== sectionKey) {
        svg.dataset.key = sectionKey;
        drawSection(svg, next);
        sectionCaption.textContent = [t('Across the belt, drawn to scale'), next.sectionChoices].filter(Boolean).join(' · ');
      }
      if (JSON.stringify(ring) === JSON.stringify(state)) return;
      state = ring;
      describe();
      schedule();
    }

    /* The candidate's unrolled relief, or null for the plain floor. */
    function setPicture(url) {
      if (url === pictureUrl) return;
      pictureUrl = url;
      if (!url) {
        picture = null;
        if (gl && texture) gl.deleteTexture(texture);
        texture = null;
        describe();
        schedule();
        return;
      }
      const image = new root.Image();
      image.onload = () => {
        if (pictureUrl !== url) return;
        picture = image;
        describe();
        if (!gl) return;
        texture ??= gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
        gl.generateMipmap(gl.TEXTURE_2D);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        schedule();
      };
      image.src = url;
    }

    start();
    return {update, setPicture, mode: () => host.dataset.mode, canvas, svg};
  }

  /* -- The small globe the great circle is picked on ---------------------- */

  /* A saved globe drawn as a ball the author turns by dragging; a click
     places the next point, or the seam when the whole globe is wrapped.
     ``onCircle`` hears a new great circle, ``onSeam`` a seam longitude. */
  function createPicker(host, {onCircle, onSeam}) {
    const doc = root.document;
    const canvas = doc.createElement('canvas');
    canvas.className = 'ring-picker-canvas';
    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'img');
    canvas.dataset.draws = '0';
    const tools = doc.createElement('div');
    tools.className = 'ring-picker-tools';
    const pointButtons = {};
    for (const which of ['A', 'B']) {
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'btn btn-ghost';
      button.textContent = t(which === 'A' ? 'Place point A' : 'Place point B');
      button.dataset.point = which;
      button.addEventListener('click', () => { next = which; drawSoon(); });
      pointButtons[which] = button;
      tools.append(button);
    }
    const reading = doc.createElement('output');
    reading.className = 'ring-picker-reading';
    reading.setAttribute('aria-live', 'polite');
    host.append(canvas, tools, reading);

    let pixels = null;
    let loadedFor = '';
    let lon0 = 0;
    let lat0 = 15;
    let next = 'A';
    let points = {A: {lat: 0, lon: 0}, B: {lat: 0, lon: 90}};
    let circle = {mode: 'great_circle', inclination: 0, node: 0, phase: 0};
    let pending = 0;
    let problem = '';

    function load(id) {
      if (id === loadedFor) return;
      loadedFor = id;
      pixels = null;
      drawSoon();
      if (!id) return;
      const base = '/api/worlds/' + encodeURIComponent(id) + '/file/';
      const tryLoad = names => {
        if (!names.length || loadedFor !== id) return;
        const image = new root.Image();
        image.onload = () => {
          if (loadedFor !== id) return;
          const sheet = doc.createElement('canvas');
          Object.assign(sheet, {width: 720, height: 360});
          const context = sheet.getContext('2d', {willReadFrequently: true});
          context.drawImage(image, 0, 0, 720, 360);
          pixels = context.getImageData(0, 0, 720, 360);
          drawSoon();
        };
        image.onerror = () => tryLoad(names.slice(1));
        image.src = base + names[0];
      };
      tryLoad(['01_relief.png?globe=1', '02_biomes.png?globe=1']);
    }

    function project({lat, lon}) {
      const phi = lat * RAD;
      const dl = (lon - lon0) * RAD;
      const p0 = lat0 * RAD;
      const visible = Math.sin(p0) * Math.sin(phi) + Math.cos(p0) * Math.cos(phi) * Math.cos(dl);
      return {x: Math.cos(phi) * Math.sin(dl), y: Math.cos(p0) * Math.sin(phi) - Math.sin(p0) * Math.cos(phi) * Math.cos(dl),
        visible: visible >= 0};
    }

    function unproject(x, y) {
      const rho = Math.hypot(x, y);
      if (rho > 1) return null;
      const c = Math.asin(rho);
      const p0 = lat0 * RAD;
      if (rho < 1e-9) return {lat: lat0, lon: lon0};
      const lat = Math.asin(Math.cos(c) * Math.sin(p0) + y * Math.sin(c) * Math.cos(p0) / rho) / RAD;
      const lon = lon0 + Math.atan2(x * Math.sin(c), rho * Math.cos(c) * Math.cos(p0) - y * Math.sin(c) * Math.sin(p0)) / RAD;
      return {lat, lon: wrap180(lon)};
    }

    function draw() {
      pending = 0;
      if (!canvas.getClientRects().length) return;
      const scale = Math.min(root.devicePixelRatio || 1, 2);
      const size = Math.max(64, Math.round(canvas.clientWidth * scale));
      if (canvas.width !== size) Object.assign(canvas, {width: size, height: size});
      const context = canvas.getContext('2d');
      const radius = size / 2 - 2 * scale;
      const centre = size / 2;
      const image = context.createImageData(size, size);
      const data = image.data;
      const p0 = lat0 * RAD;
      for (let row = 0; row < size; row++) {
        const y = (centre - row - 0.5) / radius;
        for (let column = 0; column < size; column++) {
          const x = (column + 0.5 - centre) / radius;
          const rho2 = x * x + y * y;
          if (rho2 > 1) continue;
          // The view ray's point on the ball, turned back to the globe.
          const z = Math.sqrt(1 - rho2);
          const wy = y * Math.cos(p0) + z * Math.sin(p0);
          const wz = -y * Math.sin(p0) + z * Math.cos(p0);
          const lat = Math.asin(Math.max(-1, Math.min(1, wy)));
          const lon = lon0 * RAD + Math.atan2(x, wz);
          const at = (row * size + column) * 4;
          const shade = 0.55 + 0.45 * z;
          if (pixels) {
            const u = Math.floor(((lon / TAU + 0.5) % 1 + 1) % 1 * pixels.width) % pixels.width;
            const v = Math.min(pixels.height - 1, Math.floor((0.5 - lat / Math.PI) * pixels.height));
            const from = (v * pixels.width + u) * 4;
            data[at] = pixels.data[from] * shade;
            data[at + 1] = pixels.data[from + 1] * shade;
            data[at + 2] = pixels.data[from + 2] * shade;
          } else {
            data[at] = 70 * shade;
            data[at + 1] = 98 * shade;
            data[at + 2] = 122 * shade;
          }
          data[at + 3] = 255;
        }
      }
      context.putImageData(image, 0, 0);
      const toCanvas = point => {
        const p = project(point);
        return {x: centre + p.x * radius, y: centre - p.y * radius, visible: p.visible};
      };
      // Drawn over the globe's own colours, not the page's: a light halo
      // under a bright line reads on sea and land alike.
      const halo = 'rgba(255, 255, 255, 0.85)';
      const line = 'rgb(232, 120, 40)';
      const ink = 'rgb(20, 24, 32)';
      let drawing = false;
      const path = circle.mode === 'full_wrap'
        ? Array.from({length: 91}, (_, index) => ({lat: index * 2 - 90, lon: wrap180(circle.phase + 180)}))
        : Array.from({length: 361}, (_, index) => circlePoint(circle.inclination, circle.node, index));
      context.beginPath();
      for (const point of path) {
        const p = toCanvas(point);
        if (!p.visible) { drawing = false; continue; }
        if (drawing) context.lineTo(p.x, p.y); else context.moveTo(p.x, p.y);
        drawing = true;
      }
      context.lineJoin = 'round';
      for (const [colour, wide] of [[halo, 5], [line, 2.5]]) {
        context.lineWidth = wide * scale;
        context.strokeStyle = colour;
        context.stroke();
      }
      const mark = (point, label, filled) => {
        const p = toCanvas(point);
        if (!p.visible) return;
        context.beginPath();
        context.arc(p.x, p.y, 6 * scale, 0, TAU);
        context.fillStyle = filled ? line : halo;
        context.fill();
        context.lineWidth = 2 * scale;
        context.strokeStyle = filled ? halo : line;
        context.stroke();
        context.font = `600 ${13 * scale}px sans-serif`;
        context.lineWidth = 3 * scale;
        context.strokeStyle = halo;
        context.strokeText(label, p.x + 9 * scale, p.y - 8 * scale);
        context.fillStyle = ink;
        context.fillText(label, p.x + 9 * scale, p.y - 8 * scale);
      };
      if (circle.mode === 'full_wrap') {
        mark({lat: 0, lon: wrap180(circle.phase + 180)}, t('Seam'), true);
      } else {
        mark(circlePoint(circle.inclination, circle.node, circle.phase + 180), t('Seam'), false);
        mark(points.A, 'A', next === 'A');
        mark(points.B, 'B', next === 'B');
      }
      for (const [which, button] of Object.entries(pointButtons)) {
        button.setAttribute('aria-pressed', String(next === which));
        button.hidden = circle.mode === 'full_wrap';
      }
      const where = ({lat, lon}) => t('{lat}° {ns}, {lon}° {ew}', {
        lat: tenths(Math.abs(lat)), ns: t(lat < 0 ? 'S' : 'N'), lon: tenths(Math.abs(lon)), ew: t(lon < 0 ? 'W' : 'E')});
      reading.textContent = problem || (circle.mode === 'full_wrap'
        ? t('Click the globe where the map’s east–west seam should fall. Seam at {lon}° longitude.', {lon: figure(round(wrap180(circle.phase + 180), 1))})
        : t('The belt runs from A ({a}) toward B ({b}). Click the globe to move point {next}.', {
          a: where(points.A), b: where(points.B), next}));
      canvas.setAttribute('aria-label', t('A saved globe with the belt’s line drawn on it. Drag or use the arrow keys to turn it; the number fields beside it set the same line.'));
      canvas.dataset.draws = String(Number(canvas.dataset.draws) + 1);
    }

    function drawSoon() {
      if (!pending) pending = root.requestAnimationFrame(draw);
    }

    function pick(point) {
      problem = '';
      if (circle.mode === 'full_wrap') {
        onSeam?.(point.lon);
        return;
      }
      const placed = {...points, [next]: point};
      const found = greatCircle(placed.A, placed.B);
      if (!found) {
        problem = t('Points A and B must be two different places that are not opposite each other.');
        drawSoon();
        return;
      }
      points = placed;
      next = next === 'A' ? 'B' : 'A';
      onCircle?.(found);
    }

    let press = null;
    canvas.addEventListener('pointerdown', event => {
      press = {x: event.clientX, y: event.clientY, moved: false};
      canvas.setPointerCapture?.(event.pointerId);
    });
    canvas.addEventListener('pointermove', event => {
      if (!press) return;
      const dx = event.clientX - press.x;
      const dy = event.clientY - press.y;
      if (!press.moved && Math.hypot(dx, dy) < 4) return;
      press.moved = true;
      const degrees = 180 / Math.max(1, canvas.clientWidth);
      lon0 = wrap180(lon0 - dx * degrees);
      lat0 = Math.max(-89, Math.min(89, lat0 + dy * degrees));
      press.x = event.clientX;
      press.y = event.clientY;
      drawSoon();
    });
    canvas.addEventListener('pointerup', event => {
      const was = press;
      press = null;
      if (!was || was.moved) return;
      const box = canvas.getBoundingClientRect();
      const radius = box.width / 2 - 2;
      const point = unproject((event.clientX - box.left - box.width / 2) / radius,
        (box.top + box.height / 2 - event.clientY) / radius);
      if (point) pick(point);
    });
    canvas.addEventListener('pointercancel', () => { press = null; });
    canvas.addEventListener('keydown', event => {
      const step = {ArrowLeft: [-10, 0], ArrowRight: [10, 0], ArrowUp: [0, 10], ArrowDown: [0, -10]}[event.key];
      if (!step) return;
      event.preventDefault();
      lon0 = wrap180(lon0 + step[0]);
      lat0 = Math.max(-89, Math.min(89, lat0 + step[1]));
      drawSoon();
    });
    if (root.ResizeObserver) new root.ResizeObserver(drawSoon).observe(canvas);

    /* The fields' line: the globe, the placement and its numbers. Points the
       author placed stay while they still lie on it. */
    function update({globe, mode, inclination, node, phase}) {
      load(globe || '');
      const nextCircle = {mode, inclination: inclination || 0, node: node || 0, phase: phase || 0};
      if (JSON.stringify(nextCircle) === JSON.stringify(circle) && globe === loadedFor) return;
      if (mode !== 'full_wrap' && [points.A, points.B].some(point => offCircle(nextCircle.inclination, nextCircle.node, point) > 0.05)) {
        points = {A: circlePoint(nextCircle.inclination, nextCircle.node, nextCircle.phase),
          B: circlePoint(nextCircle.inclination, nextCircle.node, nextCircle.phase + 90)};
      }
      circle = nextCircle;
      problem = '';
      drawSoon();
    }

    return {update, canvas};
  }

  root.AtlasRingworldStage = Object.freeze({
    greatCircle, circlePoint, seamPhase, sectionGeometry, drawSection, createStage, createPicker,
    reducedMotion, REASONS,
  });
})();
