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

  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

  function beltNormal(inclination, node) {
    const i = inclination * RAD;
    const o = node * RAD;
    return [Math.sin(i) * Math.sin(o), -Math.sin(i) * Math.cos(o), Math.cos(i)];
  }

  /* The sampler uses y * 2π / mapped length across the great circle.
     In view space, a point's dot product with the normal is sin(across). */
  function beltFootprint(inclination, node, width, length, lat, lon) {
    const normal = beltNormal(inclination, node);
    const halfTurn = width > 0 && length > 0 ? Math.min(0.5, width / length) : 0;
    return {
      normal: [vector({lat: 0, lon: lon + 90}), vector({lat: lat + 90, lon}), vector({lat, lon})]
        .map(axis => dot(normal, axis)),
      edge: Math.sin(Math.PI * halfTurn),
    };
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
    const across = dot(beltNormal(inclination, node), vector(point));
    return Math.abs(Math.asin(Math.max(-1, Math.min(1, across)))) / RAD;
  }

  /* Undo the node and tilt in world/ringworld.py's globe_coordinates.
     The click's along angle is the nearest point on the belt's midline.
     The map edge is 180 degrees from its middle. */
  function seamPhase(point, {mode, inclination, node}) {
    const lat = point.lat * RAD;
    const lon = (point.lon - node) * RAD;
    const x = Math.cos(lat) * Math.cos(lon);
    const east = Math.cos(lat) * Math.sin(lon);
    const tilt = mode === 'full_wrap' ? 0 : inclination * RAD;
    const y = east * Math.cos(tilt) + Math.sin(lat) * Math.sin(tilt);
    if (Math.hypot(x, y) < 1e-9) return null;
    return round(wrap180(Math.atan2(y, x) / RAD - 180));
  }

  /* -- The cross-section, to scale ---------------------------------------- */

  const SECTION = {width: 400, side: 24, top: 34, rise: 120, foot: 48};

  // One nominal rim profile in kilometres. The shore widths and design depths
  // follow finish_rims in world/ringworld.py, before it resolves the terrain
  // and rounds to grid cells. A spillway profile passes through a chute.
  // Heights are measured inward from the floor datum. ``air`` is the scale
  // height the section draws above the floor; ``depth`` is the designed
  // terrain between the floor and the keel, which the sea replaces where it
  // lies.
  function rimProfile({width_km: width, radius_km: radius, rim_km, field, holder, edge, sea_share = 0,
    keel_km = 0, air_km = 0, inset_km = 0}) {
    const crest = field ? 0 : Math.min(rim_km, radius);
    // A field set in from each edge leaves the ground beyond it exposed to
    // space; at least a fifth of the belt stays in air (world/ringworld.py).
    const inset = field ? Math.max(0, Math.min(Number(inset_km) || 0, width * .4)) : 0;
    const terraces = crest > 0 && holder === 'terraces';
    const toe = crest > 0 ? width * (terraces ? .08 : .04) : 0;
    const sea = width * sea_share;
    const reach = edge === 'shelves' || edge === 'spillways' ? width * .08 : 0;
    const depth = edge === 'shelves' ? .06 : edge === 'spillways' ? .4 : sea > 0 ? .45 : 0;
    const strips = [];
    // Each strip has a straight top and bottom between its two across-belt positions.
    if (terraces) {
      for (let step = 0; step < 4; step++) {
        const height = crest * (4 - step) / 4;
        strips.push({kind: 'wall', x0: toe * step / 4, x1: toe * (step + 1) / 4,
          top: [height, height], bottom: [0, 0]});
      }
    } else if (crest > 0) {
      strips.push({kind: 'wall', x0: 0, x1: toe, top: [crest, 0], bottom: [0, 0]});
    }
    if (sea > 0) strips.push({kind: 'sea', x0: toe, x1: toe + sea, top: [0, 0], bottom: [-depth, -depth]});
    if (reach > 0) strips.push({kind: 'shore', x0: toe + sea, x1: toe + sea + reach,
      top: [0, 0], bottom: [-depth, 0]});
    // The foundation begins below the illustrated channel and shoreline.
    return {width, crest, terraces, sea, reach, edge, depth, keel: keel_km, air: Math.max(0, air_km),
      edgeEnd: toe + sea + reach, inset, strips};
  }

  /* The overview fits the rim and keel at one scale. Break the span to
     the axis when needed, keeping the drawn heights at that same scale. */
  function sectionGeometry(dims, profile = rimProfile(dims)) {
    const {width, side, top, rise, foot} = SECTION;
    const {radius_km, air_km, holder, field, lamp} = dims;
    const scale = Math.min((width - 2 * side) / profile.width, rise / (profile.crest + profile.depth + profile.keel));
    const floor = profile.width * scale;
    const centre = width / 2;
    const left = centre - floor / 2;
    const right = centre + floor / 2;
    const radius = radius_km * scale;
    const broken = radius > rise;
    const floorY = top + (broken ? rise : radius);
    const lampX = km => Math.max(left, Math.min(right, centre + km * scale));
    const tilt = deg => Math.tan(Math.max(-89, Math.min(89, deg)) * RAD) * radius_km;
    return {
      viewBox: [0, 0, width, floorY + (profile.depth + profile.keel) * scale + foot],
      scale, broken, left, right, centre, floorY, axisY: top,
      wall: profile.crest * scale, closed: holder === 'dome' || (!field && profile.crest >= radius_km),
      air: Math.min(air_km * scale, floorY - top), sea: profile.sea * scale,
      lamp: lamp ? {x: lampX(tilt(lamp.offset_deg)),
        from: lampX(tilt(lamp.offset_deg - lamp.swing_deg)), to: lampX(tilt(lamp.offset_deg + lamp.swing_deg))} : null,
    };
  }

  function rimInset(profile, overviewScale) {
    const span = Math.max(profile.edgeEnd, profile.inset) + profile.width * .06;
    // The magnified panel fits the air the section draws as well as the wall,
    // terrain and keel, all at the one scale.
    const above = Math.max(profile.crest, profile.air * 3);
    const height = above + profile.depth + profile.keel;
    const scale = Math.min(328 / span, 126 / height);
    // A round physical length that occupies between 12 and 120 SVG units.
    const bar = 10 ** Math.floor(Math.log10(120 / scale));
    return {span, above, scale, magnification: scale / overviewScale, bar};
  }

  function layerLabels(profile) {
    const labels = [];
    if (profile.crest > 0) labels.push(['wall', profile.terraces
      ? t('Terraced wall {height}, four steps of {step}', {height: distance(profile.crest), step: distance(profile.crest / 4)})
      : t('Rim walls {height}', {height: distance(profile.crest)})]);
    if (profile.air > 0) labels.push(['air', t('Air thins by half every {height}', {height: distance(profile.air * Math.LN2)})]);
    if (profile.depth > 0) labels.push(['terrain', t('Terrain {depth} deep below the floor', {depth: distance(profile.depth)})]);
    if (profile.sea > 0) labels.push(['sea', t('Rim sea at least {width} wide', {width: distance(profile.sea)})]);
    if (profile.reach > 0) labels.push(['shore', profile.edge === 'shelves'
      ? t('Shelf {width} wide, {depth} deep at its outer edge', {width: distance(profile.reach), depth: distance(profile.depth)})
      : t('Spillway {width} wide, {depth} deep through the chute', {width: distance(profile.reach), depth: distance(profile.depth)})]);
    if (profile.keel > 0) labels.push(['keel', t('Keel {thickness} thick', {thickness: distance(profile.keel)})]);
    if (profile.inset > 0) labels.push(['exposed', t('Exposed to space: {width} at each edge, airless, frozen and bare', {
      width: distance(profile.inset)})]);
    return labels;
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

  function drawRim(parent, profile, left, right, floorY, scale, span) {
    const at = (x, height) => [left + x * scale, floorY - height * scale];
    const region = (points, kind, project = at) => {
      const d = points.map(([x, y]) => project(x, y).join(' ')).join(' L ');
      parent.append(svgNode('path', {d: `M ${d} Z`, class: `ring-layer ring-layer-${kind}`}));
    };
    if (profile.depth > 0) {
      // The designed terrain between the floor datum and the keel; the sea
      // and shore strips drawn later replace it where they lie.
      region([[0, 0], [span, 0], [span, -profile.depth], [0, -profile.depth]], 'terrain');
    }
    if (profile.keel > 0) {
      region([[0, -profile.depth], [span, -profile.depth], [span, -profile.depth - profile.keel],
        [0, -profile.depth - profile.keel]], 'keel');
    }
    parent.append(svgNode('line', {x1: left, x2: left + span * scale, y1: floorY, y2: floorY,
      class: 'ring-section-floor'}));
    const draw = project => {
      const walls = profile.strips.filter(strip => strip.kind === 'wall');
      if (walls.length) {
        const points = walls.flatMap(({x0, x1, top}) => [[x0, top[0]], [x1, top[1]]]);
        region([[0, 0], ...points, [walls.at(-1).x1, 0]], 'wall', project);
      }
      for (const {kind, x0, x1, top, bottom} of profile.strips) {
        if (kind !== 'wall') region([[x0, top[0]], [x1, top[1]], [x1, bottom[1]], [x0, bottom[0]]], kind, project);
      }
    };
    draw(at);
    if (right !== null) draw((x, height) => [right - x * scale, floorY - height * scale]);
    if (profile.inset > 0) {
      // The bare strip outside the field, a band over the floor at each edge.
      const reach = Math.min(profile.inset, span) * scale;
      for (const x of right === null ? [left] : [left, right - reach]) {
        parent.append(svgNode('rect', {x, y: floorY - 3, width: reach, height: 5,
          class: 'ring-layer ring-layer-exposed'}));
      }
    }
  }

  function drawRimInset(svg, profile, g) {
    const inset = rimInset(profile, g.scale);
    const {side, width} = SECTION;
    const y = g.viewBox[3] + 6;
    const floorY = y + 33 + inset.above * inset.scale;
    const barY = floorY + (profile.depth + profile.keel) * inset.scale + 14;
    const detail = svgNode('g', {class: 'ring-section-inset'});
    detail.append(svgNode('rect', {x: side, y, width: width - 2 * side, height: barY + 19 - y,
      rx: 4, class: 'ring-section-inset-frame'}));
    detail.append(svgNode('text', {x: side + 12, y: y + 19, class: 'ring-section-label'},
      t('Magnified rim detail · {factor}×', {factor: figure(inset.magnification, {maximumFractionDigits: 1})})));
    const fieldAt = Math.min(profile.inset, inset.span);
    if (profile.air > 0 && fieldAt < inset.span) {
      const airTop = floorY - profile.air * 3 * inset.scale;
      detail.append(svgNode('rect', {x: side + 12 + fieldAt * inset.scale, y: airTop,
        width: (inset.span - fieldAt) * inset.scale,
        height: floorY - airTop, fill: `url(#${svg.dataset.gradient})`, class: 'ring-section-air'}));
    }
    drawRim(detail, profile, side + 12, null, floorY, inset.scale, inset.span);
    if (profile.inset > 0 && profile.inset < inset.span) {
      const x = side + 12 + profile.inset * inset.scale;
      detail.append(svgNode('line', {x1: x, y1: floorY, x2: x, y2: floorY - Math.max(profile.air * 3, profile.crest) * inset.scale,
        class: 'ring-section-field'}));
    }
    const barStart = side + 12;
    const barEnd = barStart + inset.bar * inset.scale;
    detail.append(svgNode('path', {d: `M ${barStart} ${barY - 3} v 6 M ${barStart} ${barY} H ${barEnd} M ${barEnd} ${barY - 3} v 6`,
      class: 'ring-section-scale'}));
    detail.append(svgNode('text', {x: barEnd + 6, y: barY + 4, class: 'ring-section-label'}, distance(inset.bar)));
    svg.append(detail);
    g.viewBox[3] = barY + 22;
  }

  let sections = 0;
  /* Draw the section into ``svg`` (cleared first). */
  function drawSection(svg, dims, profile = rimProfile(dims)) {
    const g = sectionGeometry(dims, profile);
    const id = svg.dataset.gradient || (svg.dataset.gradient = 'ring-air-' + (++sections));
    svg.replaceChildren();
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
    // A field set in from the edges holds it only between the two fields.
    const airTop = Math.max(g.axisY, g.floorY - g.air * 3);
    const fieldIn = profile.inset * g.scale;
    svg.append(svgNode('rect', {x: g.left + fieldIn, y: airTop, width: g.right - g.left - 2 * fieldIn, height: g.floorY - airTop,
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
    text(g.centre + 12, g.axisY + (g.floorY - g.axisY) / 2 - 10, t('{radius} to the spin axis',
      {radius: distance(dims.radius_km)}), 'start');
    text(g.left, g.axisY - 8, t('Spin axis'), 'start', 'ring-section-quiet');
    if (g.lamp) {
      svg.append(svgNode('line', {x1: g.lamp.from, y1: g.axisY, x2: g.lamp.to, y2: g.axisY, class: 'ring-section-swing'}));
      svg.append(svgNode('circle', {cx: g.lamp.x, cy: g.axisY, r: 6, class: 'ring-section-lamp'}));
      text(g.lamp.x, g.axisY - 10, t('Lamp'), 'middle', 'ring-section-quiet');
    }
    const span = g.right - g.left;
    drawRim(svg, profile, g.left, g.right, g.floorY, g.scale, profile.width);
    if (dims.field) {
      for (const x of [g.left + fieldIn, g.right - fieldIn]) {
        svg.append(svgNode('line', {x1: x, y1: g.floorY, x2: x, y2: airTop, class: 'ring-section-field'}));
      }
    }
    if (profile.inset > 0) {
      text(g.left, g.floorY - 8, t('Exposed to space'), 'start', 'ring-section-quiet');
    }
    if (dims.holder === 'dome') {
      const y = g.floorY - g.wall;
      const rise = Math.min((g.right - g.left) * .05, y - g.axisY);
      svg.append(svgNode('path', {d: `M ${g.left} ${y} Q ${g.centre} ${y - 2 * rise} ${g.right} ${y}`,
        fill: 'none', class: 'ring-section-field'}));
    }
    const under = g.floorY + (profile.depth + profile.keel) * g.scale + 16;
    text(SECTION.side, under, t('South rim'), 'start', 'ring-section-quiet');
    text(SECTION.width - SECTION.side, under, t('North rim'), 'end', 'ring-section-quiet');
    text(g.centre, under, t('Floor {width}', {width: distance(dims.width_km)}));
    const notes = [profile.inset > 0
      ? t('Field set in {distance} from each edge', {distance: distance(profile.inset)})
      : dims.field ? t('Transparent field at both rims')
      : dims.holder === 'dome' ? t('Roofed dome')
        : g.closed ? t('End walls {height}, closing the cylinder', {height: distance(dims.rim_km)})
        : t('Rim walls {height}', {height: distance(dims.rim_km)}),
    t('Air thins by half every {height}', {height: distance(dims.air_km * Math.LN2)})];
    text(g.centre, under + 18, notes.join(' · '), 'middle', 'ring-section-quiet');
    if (profile.strips.length || profile.keel > 0 || profile.inset > 0) drawRimInset(svg, profile, g);
    svg.setAttribute('viewBox', g.viewBox.join(' '));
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
uniform float uExposed;
out vec4 colour;
void main() {
  vec3 n = normalize(vNormal);
  vec3 base;
  float lit;
  if (vKind < 0.5) {
    base = uHasPicture ? texture(uPicture, vUv).rgb : vec3(0.55, 0.62, 0.50);
    // Beyond a field set in from the edges the ground is bare and airless.
    float across = min(vUv.y, 1.0 - vUv.y);
    if (across < uExposed) base = vec3(0.50, 0.50, 0.53);
    else if (uExposed > 0.0 && across < uExposed + 0.006) base = vec3(0.55, 0.82, 1.0);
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
    if (vKind < 1.5) base = vec3(0.62, 0.62, 0.66); // Wall
    else if (vKind < 2.5) base = vec3(0.34, 0.35, 0.40); // Hull
    else if (vKind < 3.5) base = vec3(0.21, 0.60, 0.93); // Rim sea
    else if (vKind < 4.5) base = vec3(0.28, 0.78, 0.73); // Shelf or chute
    else if (vKind < 5.5) base = vec3(0.81, 0.56, 0.31); // Keel
    else if (vKind < 6.5) base = vec3(0.51, 0.60, 0.47); // Floor
    else if (vKind < 7.5) base = vec3(0.50, 0.50, 0.53); // Exposed to space
    else base = vec3(0.55, 0.82, 1.0); // The field's foot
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

  /* Rotate a point or normal from a ring's local plane (axis along y) by its
     orbital tilt and ascending-node longitude. */
  function rotatePlane(x, y, z, tiltDeg, nodeDeg) {
    const tilt = (Number(tiltDeg) || 0) * RAD;
    const node = (Number(nodeDeg) || 0) * RAD;
    const ct = Math.cos(tilt), st = Math.sin(tilt);
    const cn = Math.cos(node), sn = Math.sin(node);
    const y1 = y * ct - z * st;
    const z1 = y * st + z * ct;
    return [x * cn + z1 * sn, y1, -x * sn + z1 * cn];
  }

  /* Combined 3D bands for a system of 2–5 rings round one star. Each ring
     keeps its relative radius and tilted plane; the active ring wears the
     candidate floor picture while siblings frame it in neutral metal. */
  function systemBandsMesh(rings, activeIndex, segments = 96) {
    const maxRadius = Math.max(...rings.map(r => Number(r.radius_km) || 1), 1);
    const values = [];
    let reach = 1;
    rings.forEach((ring, idx) => {
      const rKm = Math.max(1e-6, Number(ring.radius_km) || 1);
      const wKm = Math.max(1e-6, Number(ring.width_km) || 1);
      const scale = rings.length > 1 ? 0.24 + 0.76 * (rKm / maxRadius) : 1;
      const across = Math.max(0.03, Math.min(0.65, (wKm / rKm) * scale));
      const wall = idx === activeIndex ? Math.max(0.008, Math.min(0.12, (Number(ring.rim_km) || 0) / rKm * scale)) : 0;
      const tilt = Number(ring.tilt_deg) || 0;
      const node = Number(ring.node_deg) || 0;
      const half = across / 2;
      reach = Math.max(reach, Math.hypot(scale, half));
      const active = idx === activeIndex;
      const push = (x, y, z, nx, ny, nz, u, v, kind) => {
        const [px, py, pz] = rotatePlane(x * scale, y, z * scale, tilt, node);
        const [rx, ry, rz] = rotatePlane(nx, ny, nz, tilt, node);
        values.push(px, py, pz, rx, ry, rz, u, v, kind);
      };
      const quad = (corners, kind) => {
        const [a, b, c, d] = corners;
        for (const corner of [a, b, c, a, c, d]) push(...corner, kind);
      };
      const floorKind = active ? 0 : 1;
      const hullKind = active ? 2 : 2;
      for (let i = 0; i < segments; i++) {
        const u0 = i / segments, u1 = (i + 1) / segments;
        const [c0, s0, c1, s1] = [Math.cos(u0 * TAU), Math.sin(u0 * TAU), Math.cos(u1 * TAU), Math.sin(u1 * TAU)];
        quad([[c0, -half, s0, -c0, 0, -s0, u0, 1], [c1, -half, s1, -c1, 0, -s1, u1, 1],
          [c1, half, s1, -c1, 0, -s1, u1, 0], [c0, half, s0, -c0, 0, -s0, u0, 0]], floorKind);
        quad([[c0, half, s0, c0, 0, s0, u0, 0], [c1, half, s1, c1, 0, s1, u1, 0],
          [c1, -half, s1, c1, 0, s1, u1, 1], [c0, -half, s0, c0, 0, s0, u0, 1]], hullKind);
        if (wall > 0) {
          const inner = 1 - wall / scale;
          for (const [y, ny] of [[half, -1], [-half, 1]]) {
            const rim = [[c0, y, s0], [c1, y, s1], [c1 * inner, y, s1 * inner], [c0 * inner, y, s0 * inner]];
            const face = rim.map(([x, py, z]) => [x, py, z, 0, ny, 0, 0, 0]);
            quad(ny < 0 ? face : [face[0], face[3], face[2], face[1]], 1);
          }
        }
      }
    });
    return {mesh: new Float32Array(values), reach};
  }

  /* Oblique SVG overview of a 2–5 ring system round one star, or a planet +
     ring pair with its central globe and optional orbital tethers (works in
     every graphics mode, including reduced motion and Safe graphics). The
     orbits are fitted to the drawing box with an even margin, so no ring
     reaches the caption below it whatever its tilt. Captions stay in HTML
     below the drawing, never in the SVG. */
  function drawSystem(svg, system) {
    svg.replaceChildren();
    const rings = Array.isArray(system?.rings) ? system.rings : [];
    const planet = system?.planet || null;
    const activeIndex = Number(system?.activeIndex) || 0;
    const width = 400, height = 210, cx = width / 2, cy = height / 2;
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    const active = rings[activeIndex] || rings[0];
    const desc = planet
      ? t('Planet + ring overview: {planet} with {ring}', {
        planet: planet.name || t('Home world'), name: active?.name || '', ring: active?.name || t('Habitat'),
      })
      : t('Ring system overview: {count} rings round one star, active ring {name}', {
        count: rings.length, name: active?.name || '',
      });
    svg.setAttribute('aria-label', desc);
    svg.append(svgNode('title', {}, desc));
    const maxRadius = Math.max(...rings.map(r => Number(r.radius_km) || 1), 1);
    const camPitch = 32 * RAD;
    const cp = Math.cos(camPitch), sp = Math.sin(camPitch);
    const steps = 96;
    if (planet && active) {
      const rKm = Math.max(1e-6, Number(active.radius_km) || 10000);
      const pKm = Math.max(1e-6, Number(planet.radius_km) || 6371);
      const tilt = Number(active.tilt_deg) || 0;
      const node = Number(active.node_deg) || 0;
      const rawPts = [];
      let reachX = 0, reachY = 0;
      for (let i = 0; i <= steps; i++) {
        const a = i / steps * TAU;
        const [rx, ry, rz] = rotatePlane(Math.cos(a), 0, Math.sin(a), tilt, node);
        const px = rx, py = -(ry * cp - rz * sp);
        const depth = ry * sp + rz * cp;
        rawPts.push([px, py, depth]);
        reachX = Math.max(reachX, Math.abs(px));
        reachY = Math.max(reachY, Math.abs(py));
      }
      const margin = 14;
      const fit = Math.min((width / 2 - margin) / Math.max(reachX, 1e-6),
        (height / 2 - margin) / Math.max(reachY, 1e-6));
      const globeR = Math.max(16, Math.min(fit * 0.38, (height / 2 - margin - 6), fit * (pKm / rKm) * 0.44));
      const backPts = [];
      const frontPts = [];
      for (const [px, py, depth] of rawPts) {
        const pt = `${(cx + px * fit).toFixed(1)} ${(cy + py * fit).toFixed(1)}`;
        if (depth < 0) backPts.push(pt);
        else frontPts.push(pt);
      }
      if (backPts.length >= 2) {
        svg.append(svgNode('path', {d: `M ${backPts.join(' L ')}`, class: 'ring-system-orbit', 'data-ring-index': 0}));
      }
      if (planet.habitat_mode === 'outside') {
        const offsets = Math.abs(tilt) >= 1 ? [0, Math.PI] : [0, Math.PI / 2, Math.PI, 1.5 * Math.PI];
        for (const a of offsets) {
          const [ix, iy, iz] = rotatePlane(Math.cos(a) * globeR, 0, Math.sin(a) * globeR, tilt, node);
          const [ox, oy, oz] = rotatePlane(Math.cos(a) * fit, 0, Math.sin(a) * fit, tilt, node);
          const x1 = cx + ix, y1 = cy - (iy * cp - iz * sp);
          const x2 = cx + ox, y2 = cy - (oy * cp - oz * sp);
          svg.append(svgNode('line', {x1: x1.toFixed(1), y1: y1.toFixed(1), x2: x2.toFixed(1), y2: y2.toFixed(1), class: 'ring-system-tether'}));
        }
      }
      svg.append(svgNode('circle', {cx, cy, r: (globeR + 4).toFixed(1), class: 'ring-system-planet-halo'}));
      svg.append(svgNode('circle', {cx, cy, r: globeR.toFixed(1), class: 'ring-system-planet'}));
      if (frontPts.length >= 2) {
        svg.append(svgNode('path', {d: `M ${frontPts.join(' L ')}`, class: 'ring-system-orbit ring-system-orbit-active', 'data-ring-index': 0}));
      }
      return;
    }
    // Project each orbit around the star, then fit every point into the box
    // with a margin wide enough for the active orbit's stroke.
    const orbits = rings.map((ring, idx) => {
      const rKm = Math.max(1e-6, Number(ring.radius_km) || 1);
      const screenR = 0.24 + 0.76 * (rKm / maxRadius);
      const tilt = Number(ring.tilt_deg) || 0;
      const node = Number(ring.node_deg) || 0;
      const pts = [];
      for (let i = 0; i <= steps; i++) {
        const a = i / steps * TAU;
        const [rx, ry, rz] = rotatePlane(Math.cos(a) * screenR, 0, Math.sin(a) * screenR, tilt, node);
        pts.push([rx, ry * cp - rz * sp]);
      }
      return {idx, pts};
    });
    let reachX = 0, reachY = 0;
    for (const {pts} of orbits) {
      for (const [x, y] of pts) {
        reachX = Math.max(reachX, Math.abs(x));
        reachY = Math.max(reachY, Math.abs(y));
      }
    }
    const margin = 14;
    const fit = Math.min((width / 2 - margin) / Math.max(reachX, 1e-6),
      (height / 2 - margin) / Math.max(reachY, 1e-6));
    // Central star
    svg.append(svgNode('circle', {cx, cy, r: 9, class: 'ring-system-star-halo'}));
    svg.append(svgNode('circle', {cx, cy, r: 4.5, class: 'ring-system-star'}));
    const order = orbits.slice().sort((a, b) =>
      (a.idx === activeIndex ? 1 : b.idx === activeIndex ? -1
        : (rings[a.idx].radius_km || 0) - (rings[b.idx].radius_km || 0)));
    for (const {idx, pts} of order) {
      const d = pts.map(([x, y]) => `${(cx + x * fit).toFixed(1)} ${(cy + y * fit).toFixed(1)}`);
      const cls = idx === activeIndex ? 'ring-system-orbit ring-system-orbit-active' : 'ring-system-orbit';
      svg.append(svgNode('path', {d: `M ${d.join(' L ')} Z`, class: cls, 'data-ring-index': idx}));
    }
  }

  /* Sweep the same section strips through a short arc of the ring. Working
     near the cut keeps sub-kilometre layers precise even at a radius of 1 AU. */
  function cutawayMesh(profile, radius) {
    const {width, crest, depth, keel, edgeEnd, inset = 0} = profile;
    const below = depth + keel;
    const extent = Math.max(width, crest + below);
    const mid = (crest - below) / 2;
    const halfAngle = Math.min(Math.PI / 6, width / (2 * radius));
    const segments = 32;
    const angles = Array.from({length: segments + 1}, (_, i) => halfAngle * (2 * i / segments - 1));
    const values = [];
    const kinds = {wall: 1, sea: 3, shore: 4, keel: 5, floor: 6, exposed: 7, field: 8};
    const vertex = (across, height, angle, normal) => [
      (radius - height) * Math.sin(angle) / extent,
      (height * Math.cos(angle) + 2 * radius * Math.sin(angle / 2) ** 2 - mid) / extent,
      (across - width / 2) / extent, ...normal(angle), 0, 0,
    ];
    const radial = angle => [-Math.sin(angle), Math.cos(angle), 0];
    const outer = angle => [Math.sin(angle), -Math.cos(angle), 0];
    const quad = ([a, b, c, d], kind) => {
      for (const point of [a, b, c, a, c, d]) values.push(...point, kind);
    };
    function sweep({kind, x0, x1, top, bottom}, {cover = true, underside = true} = {}) {
      const colour = kinds[kind];
      const hasVolume = top[0] !== bottom[0] || top[1] !== bottom[1];
      const face = (a, b, heights, normal) => quad([vertex(x0, heights[0], a, normal), vertex(x1, heights[1], a, normal),
        vertex(x1, heights[1], b, normal), vertex(x0, heights[0], b, normal)], colour);
      for (let i = 0; i < segments; i++) {
        const a = angles[i], b = angles[i + 1];
        if (cover) face(a, b, top, radial);
        if (underside && hasVolume) face(a, b, bottom, outer);
        for (const [index, x, sign] of [[0, x0, -1], [1, x1, 1]]) {
          if (top[index] === bottom[index]) continue;
          const normal = () => [0, 0, sign];
          quad([vertex(x, bottom[index], a, normal), vertex(x, top[index], a, normal),
            vertex(x, top[index], b, normal), vertex(x, bottom[index], b, normal)], colour);
        }
      }
      if (!hasVolume) return;
      for (const sign of [-1, 1]) {
        const angle = sign * halfAngle;
        const normal = a => [sign * Math.cos(a), sign * Math.sin(a), 0];
        quad([vertex(x0, bottom[0], angle, normal), vertex(x1, bottom[1], angle, normal),
          vertex(x1, top[1], angle, normal), vertex(x0, top[0], angle, normal)], colour);
      }
    }

    if (keel > 0) sweep({kind: 'keel', x0: 0, x1: width, top: [-depth, -depth], bottom: [-below, -below]},
      {cover: false});
    for (const strip of profile.strips) {
      for (const part of [strip, {...strip, x0: width - strip.x1, x1: width - strip.x0,
        top: [...strip.top].reverse(), bottom: [...strip.bottom].reverse()}]) {
        sweep(part, {underside: false});
        if (depth > 0) sweep({...part, kind: 'floor', top: part.bottom, bottom: [-depth, -depth]},
          {cover: false, underside: !keel});
      }
    }
    // A field set in from the edges: bare ground out to it, a line at its foot.
    const foot = width * .006;
    const bare = inset > edgeEnd + foot ? inset : edgeEnd;
    if (bare > edgeEnd) {
      for (const [kind, x0, x1] of [['exposed', edgeEnd, bare - foot], ['field', bare - foot, bare]]) {
        for (const [a, b] of [[x0, x1], [width - x1, width - x0]]) {
          sweep({kind, x0: a, x1: b, top: [0, 0], bottom: [-depth, -depth]}, {underside: !keel});
        }
      }
    }
    sweep({kind: 'floor', x0: bare, x1: width - bare, top: [0, 0], bottom: [-depth, -depth]},
      {underside: !keel});
    const arc = (radius + below) * Math.sin(halfAngle);
    const bend = 2 * (radius + below) * Math.sin(halfAngle / 2) ** 2;
    const reach = Math.hypot(arc, (crest + below) / 2 + bend, width / 2) / extent;
    return {mesh: new Float32Array(values), reach};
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
    const viewText = doc.createElement('span');
    viewCaption.append(viewText);
    view.append(canvas, viewCaption);
    const section = doc.createElement('figure');
    section.className = 'ring-section';
    // The cross-section's header carries the cutaway button, so it never
    // floats over a drawing, and the drawing's caption stays below it.
    const sectionHead = doc.createElement('div');
    sectionHead.className = 'ring-section-head';
    const sectionTitle = doc.createElement('span');
    sectionTitle.className = 'ring-section-title';
    sectionTitle.textContent = t('Cross-section');
    const cutawayButton = doc.createElement('button');
    cutawayButton.type = 'button';
    cutawayButton.className = 'btn btn-secondary btn-sm';
    cutawayButton.textContent = t('3D cutaway');
    cutawayButton.setAttribute('aria-pressed', 'false');
    cutawayButton.hidden = true;
    sectionHead.append(sectionTitle, cutawayButton);
    const svg = doc.createElementNS(SVG, 'svg');
    svg.setAttribute('role', 'img');
    svg.classList.add('ring-section-svg');
    const sectionCaption = doc.createElement('figcaption');
    const sectionText = doc.createElement('span');
    const layers = doc.createElement('ul');
    layers.className = 'ring-layer-key';
    layers.id = 'ring-layer-key-' + (++sections);
    const shoreNote = doc.createElement('span');
    shoreNote.className = 'ring-section-shore-note';
    sectionCaption.append(sectionText, layers, shoreNote);
    section.append(sectionHead, svg, sectionCaption);
    const systemOverview = doc.createElement('figure');
    systemOverview.className = 'ring-system-overview';
    systemOverview.hidden = true;
    const systemSvg = doc.createElementNS(SVG, 'svg');
    systemSvg.setAttribute('role', 'img');
    systemSvg.classList.add('ring-system-svg');
    const systemCaption = doc.createElement('figcaption');
    const systemSummary = doc.createElement('span');
    systemSummary.className = 'ring-system-summary';
    const systemActive = doc.createElement('span');
    systemActive.className = 'ring-system-caption-active';
    systemCaption.append(systemSummary, systemActive);
    systemOverview.append(systemSvg, systemCaption);
    const reason = doc.createElement('p');
    reason.className = 'field-note ring-stage-reason';
    reason.hidden = true;
    host.append(view, systemOverview, section, reason);

    let gl = null;
    let program = null;
    let buffer = null;
    let texture = null;
    let count = 0;
    let picture = null;
    let pictureUrl = null;
    let state = null;
    let profile = null;
    let radius = 0;
    let shape = '';
    let reach = 1;
    let cutaway = false;
    const poses = {
      band: {yaw: Math.PI - 0.5, pitch: 0.62},
      cutaway: {yaw: 0.95, pitch: 0.38},
    };
    const pose = () => cutaway ? poses.cutaway : poses.band;
    let pending = 0;
    let dirty = true;
    let onScreen = true;
    const uniforms = {};

    function setMode(mode, why = '') {
      host.dataset.mode = mode;
      host.dataset.reason = why;
      view.hidden = mode !== '3d';
      cutawayButton.hidden = mode !== '3d';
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
      for (const name of ['uView', 'uPicture', 'uHasPicture', 'uLight', 'uScreens', 'uDaylight', 'uLampY', 'uExposed']) {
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
      schedule();
    }

    canvas.addEventListener('webglcontextlost', event => {
      event.preventDefault();
      fallback('lost');
    });

    function upload() {
      const sysKey = !cutaway && state.system ? JSON.stringify(state.system) : '';
      const key = cutaway ? JSON.stringify([profile, radius]) : sysKey || [state.across, state.wall].join();
      if (key === shape) return;
      const geometry = cutaway ? cutawayMesh(profile, radius)
        : state.system ? systemBandsMesh(state.system.rings, state.system.activeIndex)
          : {mesh: bandMesh(state.across, state.wall), reach: Math.hypot(1, state.across / 2)};
      reach = geometry.reach;
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, geometry.mesh, gl.STATIC_DRAW);
      count = geometry.mesh.length / 9;
      shape = key;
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
      if (cutaway) gl.disable(gl.CULL_FACE);
      else gl.enable(gl.CULL_FACE);
      gl.useProgram(program);
      const {yaw, pitch} = pose();
      gl.uniformMatrix4fv(uniforms.uView, false, camera(width / height, yaw, pitch, reach));
      gl.uniform1i(uniforms.uHasPicture, texture ? 1 : 0);
      gl.uniform1i(uniforms.uLight, {central: 0, orbital: 1, distributed: 2}[state.light] ?? 0);
      gl.uniform1f(uniforms.uScreens, state.screens);
      gl.uniform1f(uniforms.uDaylight, state.daylight);
      gl.uniform1f(uniforms.uLampY, Math.tan(state.lamp_deg * RAD));
      gl.uniform1f(uniforms.uExposed, state.exposed || 0);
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
      const cameraPose = pose();
      cameraPose.yaw += dx;
      cameraPose.pitch = Math.max(-1.45, Math.min(1.45, cameraPose.pitch + dy));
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
      canvas.setAttribute('aria-label', cutaway
        ? t('3D cutaway of the ring floor and rims. Drag or use the arrow keys to turn it.')
        : picture ? t('The ring in 3D, wrapped in the candidate’s terrain. Drag or use the arrow keys to turn it.')
          : t('The ring in 3D, a plain floor until there are candidates. Drag or use the arrow keys to turn it.'));
      if (cutaway && layers.childElementCount) canvas.setAttribute('aria-describedby', layers.id);
      else canvas.removeAttribute('aria-describedby');
      viewText.textContent = cutaway ? t('3D cutaway of the ring floor and rims')
        : picture ? t('The ring with the chosen candidate’s terrain')
          : t('The ring’s shape and light; its terrain comes with the candidates');
    }

    cutawayButton.addEventListener('click', () => {
      if (!gl || reducedMotion()) return;
      cutaway = !cutaway;
      cutawayButton.setAttribute('aria-pressed', String(cutaway));
      host.dataset.view = cutaway ? 'cutaway' : 'band';
      describe();
      schedule();
    });

    /* What the band and the section show. Unchanged values draw nothing. */
    function update(next) {
      const hasSystem = next.system && Array.isArray(next.system.rings)
        && (next.system.rings.length >= 2 || (next.system.planet && next.system.rings.length >= 1));
      const sys = hasSystem
        ? {
          activeIndex: Number(next.system.activeIndex) || 0,
          planet: next.system.planet ? {
            name: String(next.system.planet.name || ''),
            radius_km: Number(next.system.planet.radius_km) || 6371,
            habitat_mode: String(next.system.planet.habitat_mode || 'inside'),
          } : null,
          rings: next.system.rings.map(r => ({
            name: String(r.name || ''),
            role: String(r.role || ''),
            radius_km: Number(r.radius_km) || 1,
            width_km: Number(r.width_km) || 1,
            rim_km: Number(r.rim_km) || 0,
            tilt_deg: Number(r.tilt_deg) || 0,
            node_deg: Number(r.node_deg) || 0,
          })),
        } : null;
      const ring = {
        across: Math.max(0.02, Math.min(4, next.width_km / next.radius_km)),
        wall: next.field ? 0 : Math.max(0.006, Math.min(1, next.rim_km / next.radius_km)),
        exposed: next.field ? Math.max(0, Math.min(.4, (Number(next.inset_km) || 0) / next.width_km)) : 0,
        light: next.light, screens: Math.max(1, next.screens || 1),
        daylight: next.light === 'central' ? Math.max(0.05, Math.min(1, next.daylight || 0.5)) : 1,
        lamp_deg: next.light === 'central' ? next.lamp?.offset_deg || 0 : 0,
        system: sys,
      };
      systemOverview.hidden = !sys;
      if (sys) {
        const sysSvgKey = JSON.stringify(sys);
        if (systemSvg.dataset.key !== sysSvgKey) {
          systemSvg.dataset.key = sysSvgKey;
          drawSystem(systemSvg, sys);
          const active = sys.rings[sys.activeIndex] || sys.rings[0];
          if (sys.planet) {
            const modeText = t({
              orbit: 'Orbiting habitat',
              inside: 'Inner surface · spin gravity',
              outside: 'Outer highway · planet gravity',
            }[sys.planet.habitat_mode] || 'Planet + ring');
            systemSummary.textContent = `${sys.planet.name || t('Home world')} · ${modeText}`;
            systemActive.textContent = sys.planet.habitat_mode === 'outside'
              ? t('{planet} + {ring} · Altitude {altitude} · Tilt {tilt}°', {
                planet: sys.planet.name || t('Home world'),
                ring: active.name || t('Habitat'),
                altitude: distance(Math.max(0, active.radius_km - sys.planet.radius_km)),
                tilt: figure(active.tilt_deg, {maximumFractionDigits: 1}),
              })
              : t('{planet} + {ring} · Radius {radius} · Tilt {tilt}°', {
                planet: sys.planet.name || t('Home world'),
                ring: active.name || t('Habitat'),
                radius: distance(active.radius_km),
                tilt: figure(active.tilt_deg, {maximumFractionDigits: 1}),
              });
          } else {
            systemSummary.textContent = t('{count} rings · shared star', {count: sys.rings.length});
            systemActive.textContent = t('Active ring: {name} · Radius {radius} · Tilt {tilt}°', {
              name: active.name,
              radius: distance(active.radius_km),
              tilt: figure(active.tilt_deg, {maximumFractionDigits: 1}),
            });
          }
        }
      }
      const sectionKey = JSON.stringify({...next, system: undefined});
      if (svg.dataset.key !== sectionKey) {
        svg.dataset.key = sectionKey;
        const nextProfile = rimProfile(next);
        const changed = radius !== next.radius_km || JSON.stringify(profile) !== JSON.stringify(nextProfile);
        profile = nextProfile;
        radius = next.radius_km;
        drawSection(svg, next, profile);
        sectionText.textContent = [t('Across the belt, drawn to scale'), next.sectionChoices].filter(Boolean).join(' · ');
        layers.replaceChildren(...layerLabels(profile).map(([kind, description]) => {
          const item = doc.createElement('li');
          const swatch = doc.createElement('span');
          swatch.className = `ring-layer ring-layer-${kind}`;
          swatch.setAttribute('aria-hidden', 'true');
          item.append(swatch, description);
          return item;
        }));
        if (layers.childElementCount) svg.setAttribute('aria-describedby', layers.id);
        else svg.removeAttribute('aria-describedby');
        shoreNote.hidden = !profile.depth;
        shoreNote.textContent = profile.depth ? t('The rim profile shows design dimensions. Terrain and water depth vary along the ring.') : '';
        if (cutaway && changed) schedule();
      }
      describe();
      if (JSON.stringify(ring) === JSON.stringify(state)) return;
      state = ring;
      if (!cutaway) schedule();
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

    setMode('section');
    if (reducedMotion()) fallback('motion');
    else safeGraphics().then(safe => safe ? fallback('safe') : start());
    return {update, setPicture, mode: () => host.dataset.mode, canvas, svg};
  }

  /* -- The small globe the great circle is picked on ---------------------- */

  function drawPickerLabels(context, labels, size, scale, halo, ink) {
    context.font = `600 ${13 * scale}px sans-serif`;
    context.lineWidth = 3 * scale;
    context.strokeStyle = halo;
    context.fillStyle = ink;
    const gap = 9 * scale;
    const padding = 3 * scale;
    const clamp = (value, low, high) => Math.max(low, Math.min(value, high));
    const drawn = [];
    for (const {point, label} of labels) {
      const bounds = context.measureText(label);
      const left = bounds.actualBoundingBoxLeft;
      const right = bounds.actualBoundingBoxRight;
      const ascent = bounds.actualBoundingBoxAscent;
      const descent = bounds.actualBoundingBoxDescent;
      const positions = [point.y - gap - descent, point.y + gap + ascent].flatMap(baseline =>
        [point.x + gap + left, point.x - gap - right].map(start => {
          const x = clamp(start, padding + left, size - padding - right);
          const y = clamp(baseline, padding + ascent, size - padding - descent);
          return {x, y, left: x - left, right: x + right, top: y - ascent, bottom: y + descent};
        }));
      const position = positions.find(box => drawn.every(used =>
        box.left >= used.right + padding || box.right <= used.left - padding ||
        box.top >= used.bottom + padding || box.bottom <= used.top - padding)) || positions[0];
      context.strokeText(label, position.x, position.y);
      context.fillText(label, position.x, position.y);
      drawn.push(position);
    }
  }

  /* Same periodic cubic, curvature bounds and arc quadrature as world/ring_path.py.
     Angles are radians here. The node anchors the knots, independently of the seam. */
  function beltPath(offsets, halfWidth) {
    const f = offsets.map(value => value * RAD);
    const n = f.length;
    const h = TAU / n;
    const rhs = f.map((v, i) => 6 * (f[(i+n-1)%n] - 2*v + f[(i+1)%n]) / (h*h));
    // Each iteration halves the maximum error in the cyclic system.
    let m = f.map(() => 0);
    for (let turn = 0; turn < 54; turn++) {
      m = rhs.map((v, i) => (v - m[(i+n-1)%n] - m[(i+1)%n]) / 4);
    }
    function sample(t) {
      const left = Math.floor(t/h);
      const i = (left % n + n) % n, j = (i+1)%n;
      const b = t/h - left, a = 1-b;
      const lat = a*f[i] + b*f[j] + ((a**3-a)*m[i] + (b**3-b)*m[j]) * h*h/6;
      const slope = (f[j]-f[i])/h + ((1-3*a*a)*m[i] + (3*b*b-1)*m[j]) * h/6;
      return {lat, slope, second: a*m[i] + b*m[j], speed: Math.hypot(Math.cos(lat), slope)};
    }
    const dt = h / 128;
    const bend = Math.tan(halfWidth);
    let safe = halfWidth < Math.PI/2, length = 0, prev = sample(0);
    for (let k = 1; k <= 128*n; k++) {
      const p = sample(dt*k);
      const dd = Math.max(Math.abs(prev.second), Math.abs(p.second));
      const error = dd * dt*dt/8;
      const peak = Math.max(Math.abs(prev.lat), Math.abs(p.lat));
      const bound = peak + error;
      const d = Math.max(Math.abs(prev.slope), Math.abs(p.slope)) + dd*dt/2;
      const low = Math.max(0, d - dd*dt*1.5);
      const c = Math.cos(bound), high = Math.cos(Math.max(0, peak - d*dt - error));
      const numerator = dd*high + Math.sin(bound)*(high*high + 2*d*d);
      safe &&= bound < Math.PI/2 && bend*numerator < Math.hypot(c, low)**3 &&
        bend*Math.sin(bound)*Math.hypot(high, d) < c*c;
      length += (prev.speed + p.speed) * dt/2;
      prev = p;
    }
    function point(t, across = 0) {
      const {lat, slope, speed} = sample(t);
      const c = Math.cos(lat), s = Math.sin(lat), x = Math.cos(t), y = Math.sin(t);
      const a = Math.cos(across), b = Math.sin(across)/speed;
      return [a*c*x + b*(slope*y - c*s*x), a*c*y - b*(slope*x + c*s*y), a*s + b*c*c];
    }
    return {point, sample, length, safe};
  }

  /* Each safe edge is single-valued in longitude. Tabulate its height so
     shading a rotating globe takes one lookup per pixel, even near a turn. */
  function beltMask(path, halfWidth, circle, lat, lon) {
    const count = 1440;
    function edge(across) {
      const heights = new Float64Array(count);
      let previous, z0;
      for (let i = 0; i <= count; i++) {
        const [x, y, z] = path.point(i * TAU/count, across);
        const end = Math.atan2(y, x) * count/TAU;
        if (i) {
          if (previous > end) previous -= count;
          for (let k = Math.ceil(previous); k < end; k++) {
            heights[(count+k)%count] = z0 + (z-z0)*(k-previous)/(end-previous);
          }
        }
        previous = end;
        z0 = z;
      }
      return heights;
    }
    const lower = edge(-halfWidth), upper = edge(halfWidth);
    const view = [vector({lat: 0, lon: lon+90}), vector({lat: lat+90, lon}), vector({lat, lon})];
    const basis = angle => {
      const u = vector(circlePoint(circle.inclination, circle.node, angle));
      return view.map(axis => dot(u, axis));
    };
    const [ux, uy, uz] = basis(0), [vx, vy, vz] = basis(90);
    return (x, y, z, height) => {
      const angle = Math.atan2(vx*x + vy*y + vz*z, ux*x + uy*y + uz*z);
      const i = (count + Math.round(angle * count/TAU)) % count;
      return lower[i] <= height && height <= upper[i];
    };
  }

  const foldWarning = () => t('This bend would fold the belt. Move the points closer to the circle or make the belt narrower.');

  /* A saved globe the author turns by dragging. Clicks set A, B or the
     seam. ``onCircle`` hears a new great circle, ``onSeam`` a seam phase. */
  function createPicker(host, {onCircle, onSeam, onPath}) {
    const doc = root.document;
    const canvas = doc.createElement('canvas');
    canvas.className = 'ring-picker-canvas';
    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'img');
    canvas.dataset.draws = '0';
    const tools = doc.createElement('div');
    tools.className = 'ring-picker-tools';
    const pointButtons = {};
    for (const [which, label] of [['A', t('Place point A')], ['B', t('Place point B')], ['seam', t('Place seam')], ['bend', t('Bend belt')]]) {
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'btn btn-ghost';
      button.textContent = label;
      button.dataset.point = which;
      button.title = which === 'bend' ? t('Drag a numbered point sideways or use the slider to bend the belt.')
        : which === 'seam' ? t('Click the globe to place the seam along the belt’s centreline.')
        : t('Click the globe to move point {point} and change the path of the belt.', {point: which});
      button.addEventListener('click', () => {
        next = which;
        problem = '';
        drawSoon();
        // Keep the globe and the slider together when the editor opens
        // near the bottom of a short workshop.
        if (which === 'bend') canvas.scrollIntoView({block: 'start', behavior: 'instant'});
      });
      pointButtons[which] = button;
      tools.append(button);
    }
    const reading = doc.createElement('output');
    reading.className = 'ring-picker-reading';
    reading.setAttribute('aria-live', 'polite');
    const editor = doc.createElement('div');
    editor.className = 'ring-bends';
    editor.hidden = true;
    const select = doc.createElement('select');
    select.title = t('Choose a point to move and turn the globe to face it.');
    select.setAttribute('aria-label', t('Belt point'));
    const offset = doc.createElement('input');
    Object.assign(offset, {type: 'range', min: '-60', max: '60', step: '0.25',
      title: t('Move this point sideways from the great circle.')});
    offset.setAttribute('aria-label', t('Offset from the circle'));
    const angle = doc.createElement('output');
    const distortion = doc.createElement('output');
    distortion.className = 'ring-distortion';
    const actions = doc.createElement('div');
    actions.className = 'ring-picker-tools';
    function action(label, tip, run) {
      const button = doc.createElement('button');
      Object.assign(button, {type: 'button', className: 'btn btn-ghost btn-sm', title: tip, textContent: label});
      button.addEventListener('click', run);
      actions.append(button);
      return button;
    }
    const add = action(t('Add point'), t('Add a point and space the points evenly around the belt.'), () => resize(1));
    const remove = action(t('Remove point'), t('Use one fewer point and space the points evenly around the belt.'), () => resize(-1));
    action(t('Reset to circle'), t('Remove all bends and keep the inclination and seam.'), () => {
      selected = 0;
      onPath([]);
    });
    editor.append(select, angle, offset, actions);
    for (const event of ['input', 'change']) editor.addEventListener(event, e => e.stopPropagation());
    host.append(canvas, tools, editor, distortion, reading);

    let selected = 0;
    let knots = Array(6).fill(0);
    let path = null;
    let halfWidth = 0;
    function at(degrees) {
      if (!path) return circlePoint(circle.inclination, circle.node, degrees);
      const [x, y, z] = path.point(degrees*RAD);
      const u = vector(circlePoint(circle.inclination, circle.node, 0));
      const v = vector(circlePoint(circle.inclination, circle.node, 90));
      const w = beltNormal(circle.inclination, circle.node);
      return place(u.map((value, i) => x*value + y*v[i] + z*w[i]));
    }
    function focusPoint() {
      const point = at(360*selected/knots.length);
      lon0 = point.lon;
      lat0 = point.lat;
      drawSoon();
    }
    function resize(delta) {
      const length = knots.length + delta;
      selected = Math.round(selected*length/knots.length) % length;
      onPath(Array.from({length}, (_, i) => path
        ? Math.max(-60, Math.min(60, round(path.sample(i*TAU/length).lat/RAD, 4))) : 0));
      focusPoint();
    }
    function move(value) {
      const values = [...knots];
      values[selected] = value;
      onPath(values);
    }
    select.addEventListener('change', () => {
      selected = select.selectedIndex;
      focusPoint();
    });
    offset.addEventListener('input', () => move(offset.valueAsNumber));
    function showEditor() {
      editor.hidden = next !== 'bend' || circle.mode === 'full_wrap';
      if (!editor.hidden) {
        if (select.length !== knots.length) {
          select.replaceChildren(...knots.map((_, i) => new Option(t('Point {number}', {number: i+1}), i)));
        }
        select.selectedIndex = selected;
        offset.value = String(knots[selected]);
        angle.textContent = figure(knots[selected]) + '°';
        offset.setAttribute('aria-valuetext', angle.textContent);
        add.disabled = knots.length >= 24;
        remove.disabled = knots.length <= 4;
      }
      distortion.hidden = !path;
      if (!path) {
        distortion.textContent = '';
        distortion.classList.remove('ring-fold');
        return;
      }
      const ratio = TAU/path.length;
      const values = {percent: figure(Math.abs(ratio-1)*100, {maximumFractionDigits: 2})};
      distortion.classList.toggle('ring-fold', !path.safe);
      distortion.textContent = !path.safe ? foldWarning() : ratio < 1
        ? t('The belt keeps its length. The globe is squeezed by {percent}% along it.', values)
        : t('The belt keeps its length. The globe is stretched by {percent}% along it.', values);
    }


    let pixels = null;
    let loadedFor = '';
    let lon0 = 0;
    let lat0 = 15;
    let next = 'A';
    let points = {A: {lat: 0, lon: 0}, B: {lat: 0, lon: 90}};
    let circle = {mode: 'great_circle', inclination: 0, node: 0, phase: 0, width: 0, length: 0};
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
      if (canvas.width !== size || canvas.height !== size) Object.assign(canvas, {width: size, height: size});
      const context = canvas.getContext('2d');
      const radius = size / 2 - (next === 'bend' ? 8 : 2) * scale;
      const centre = size / 2;
      const image = context.createImageData(size, size);
      const data = image.data;
      const p0 = lat0 * RAD;
      const sinTilt = Math.sin(p0);
      const cosTilt = Math.cos(p0);
      const wrapped = circle.mode === 'full_wrap';
      const belt = beltFootprint(circle.inclination, circle.node, circle.width, circle.length, lat0, lon0);
      const [nx, ny, nz] = belt.normal;
      const beltEdge = wrapped ? 0 : belt.edge;
      const mask = path?.safe && beltMask(path, halfWidth, circle, lat0, lon0);
      for (let row = 0; row < size; row++) {
        const y = (centre - row - 0.5) / radius;
        for (let column = 0; column < size; column++) {
          const x = (column + 0.5 - centre) / radius;
          const rho2 = x * x + y * y;
          if (rho2 > 1) continue;
          // The view ray's point on the ball, turned back to the globe.
          const z = Math.sqrt(1 - rho2);
          const wy = y * cosTilt + z * sinTilt;
          const wz = -y * sinTilt + z * cosTilt;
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
          const height = nx*x + ny*y + nz*z;
          if (beltEdge && (path ? mask && mask(x, y, z, height) : Math.abs(height) <= beltEdge)) {
            data[at] = data[at] * 0.66 + 243 * 0.34;
            data[at + 1] = data[at + 1] * 0.66 + 151 * 0.34;
            data[at + 2] = data[at + 2] * 0.66 + 62 * 0.34;
          }
          data[at + 3] = 255;
        }
      }
      context.putImageData(image, 0, 0);
      const toCanvas = point => {
        const p = project(point);
        return {x: centre + p.x * radius, y: centre - p.y * radius, visible: p.visible};
      };
      // A light halo under the line reads on sea and land alike.
      const halo = 'rgba(255, 255, 255, 0.85)';
      const line = 'rgb(232, 120, 40)';
      const ink = 'rgb(20, 24, 32)';
      let drawing = false;
      const seamLon = wrap180(circle.phase + circle.node + 180);
      const trace = wrapped
        ? Array.from({length: 91}, (_, index) => ({lat: index * 2 - 90, lon: seamLon}))
        : Array.from({length: 361}, (_, index) => at(index));
      context.beginPath();
      for (const point of trace) {
        const p = toCanvas(point);
        if (!p.visible) { drawing = false; continue; }
        if (drawing) context.lineTo(p.x, p.y); else context.moveTo(p.x, p.y);
        drawing = true;
      }
      context.lineJoin = 'round';
      const widths = wrapped ? [5, 2.5] : [3, 1.5];
      for (const [colour, wide] of [[halo, widths[0]], [line, widths[1]]]) {
        context.lineWidth = wide * scale;
        context.strokeStyle = colour;
        context.stroke();
      }
      const labels = [];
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
        labels.push({point: p, label});
      };
      if (wrapped) {
        mark({lat: 0, lon: seamLon}, t('Seam'), true);
      } else {
        if (next === 'bend') {
          knots.forEach((_, i) => mark(at(360*i/knots.length), String(i+1), selected === i));
        } else {
          mark(at(circle.phase + 180), t('Seam'), next === 'seam');
          mark(points.A, t('A|belt-point'), next === 'A');
          mark(points.B, t('B|belt-point'), next === 'B');
        }
      }
      drawPickerLabels(context, labels, size, scale, halo, ink);
      for (const [which, button] of Object.entries(pointButtons)) {
        button.setAttribute('aria-pressed', String(next === which));
        button.hidden = wrapped;
      }
      const where = ({lat, lon}) => t('{lat}° {ns}, {lon}° {ew}', {
        lat: tenths(Math.abs(lat)), ns: t(lat < 0 ? 'S' : 'N'), lon: tenths(Math.abs(lon)), ew: t(lon < 0 ? 'W' : 'E')});
      showEditor();
      if (problem) reading.textContent = problem;
      else if (wrapped) reading.textContent = t('Click the globe where the map’s east–west seam should fall. Seam at {lon}° longitude.',
        {lon: figure(round(seamLon, 1))});
      else if (next === 'bend') reading.textContent = t('Drag a numbered point sideways or use the slider to bend the belt.');
      else if (next === 'seam') reading.textContent = t('Click the globe to place the seam along the belt’s centreline.');
      else reading.textContent = t('The belt runs from A ({a}) toward B ({b}). Click the globe to move point {next}.',
        {a: where(points.A), b: where(points.B), next});
      canvas.setAttribute('aria-label', wrapped
        ? t('A saved globe with the map seam. Drag or use the arrow keys to turn the globe.')
        : t('A saved globe with the selected belt. Drag or use the arrow keys to turn the globe.'));
      canvas.dataset.draws = String(Number(canvas.dataset.draws) + 1);
    }

    function drawSoon() {
      if (!pending) pending = root.requestAnimationFrame(draw);
    }

    function pick(point) {
      problem = '';
      drawSoon();
      if (circle.mode === 'full_wrap' || next === 'seam') {
        const phase = seamPhase(point, circle);
        if (phase !== null && phase !== circle.phase) onSeam?.(phase);
        return;
      }
      if (next === 'bend') return;
      const placed = {...points, [next]: point};
      const found = greatCircle(placed.A, placed.B);
      if (!found) {
        problem = t('Points A and B must be two different places that are not opposite each other.');
        return;
      }
      points = placed;
      next = next === 'A' ? 'B' : 'A';
      onCircle?.(found);
    }

    let press = null;
    canvas.addEventListener('pointerdown', event => {
      if (event.button !== 0 || !event.isPrimary) return;
      press = {id: event.pointerId, x: event.clientX, y: event.clientY, moved: false};
      if (next === 'bend' && circle.mode !== 'full_wrap') {
        const box = canvas.getBoundingClientRect();
        const r = box.width/2 - 8;
        let closest = 14;
        knots.forEach((_, i) => {
          const p = project(at(360*i/knots.length));
          const distance = Math.hypot(press.x - box.left - box.width/2 - r*p.x, press.y - box.top - box.height/2 + r*p.y);
          if (p.visible && distance < closest) {
            closest = distance;
            selected = i;
            press.bending = true;
          }
        });
        drawSoon();
      }
      canvas.setPointerCapture?.(event.pointerId);
    });
    canvas.addEventListener('pointermove', event => {
      if (press?.id !== event.pointerId) return;
      if (press.bending) {
        const box = canvas.getBoundingClientRect();
        const r = box.width/2 - 8;
        const point = unproject((event.clientX - box.left - box.width/2)/r, (box.top + box.height/2 - event.clientY)/r);
        if (point) {
          const height = dot(vector(point), beltNormal(circle.inclination, circle.node));
          const value = Math.asin(Math.max(-1, Math.min(1, height))) / RAD;
          const rounded = Math.max(-60, Math.min(60, Math.round(4*value)/4));
          if (rounded !== knots[selected]) move(rounded);
        }
        return;
      }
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
      if (press?.id !== event.pointerId) return;
      const was = press;
      press = null;
      if (was.moved || was.bending) return;
      const box = canvas.getBoundingClientRect();
      const radius = box.width / 2 - 2;
      const point = unproject((event.clientX - box.left - box.width / 2) / radius,
        (box.top + box.height / 2 - event.clientY) / radius);
      if (point) pick(point);
    });
    canvas.addEventListener('pointercancel', event => {
      if (press?.id === event.pointerId) press = null;
    });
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
    function update({globe, mode, inclination, node, phase, width, length, offsets = []}) {
      load(globe || '');
      const nextCircle = {mode, offsets, inclination: inclination || 0, node: node || 0, phase: phase || 0,
        width: width || 0, length: length || 0};
      if (JSON.stringify(nextCircle) === JSON.stringify(circle)) return path && !path.safe ? foldWarning() : '';
      if (mode === 'full_wrap') next = 'seam';
      else if (circle.mode === 'full_wrap' || !circle.offsets?.some(Boolean) && offsets.some(Boolean)) {
        next = offsets.some(Boolean) ? 'bend' : 'A';
      }
      knots = offsets.length ? offsets : Array(6).fill(0);
      selected = Math.min(selected, knots.length-1);
      halfWidth = width > 0 && length > 0 ? Math.PI * width/length : 0;
      path = knots.some(Boolean) ? beltPath(knots, halfWidth) : null;
      if (mode !== 'full_wrap' && [points.A, points.B].some(point => offCircle(nextCircle.inclination, nextCircle.node, point) > 0.05)) {
        points = {A: circlePoint(nextCircle.inclination, nextCircle.node, nextCircle.phase),
          B: circlePoint(nextCircle.inclination, nextCircle.node, nextCircle.phase + 90)};
      }
      circle = nextCircle;
      problem = '';
      drawSoon();
      return path && !path.safe ? foldWarning() : '';
    }

    return {update, canvas};
  }

  root.AtlasRingworldStage = Object.freeze({
    greatCircle, circlePoint, seamPhase, beltFootprint, beltPath, rimProfile, rimInset, layerLabels, sectionGeometry,
    cutawayMesh, drawSection, drawSystem, systemBandsMesh, createStage, createPicker,
    reducedMotion, REASONS,
  });
})();
