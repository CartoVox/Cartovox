/* Live pictures of the worlds that are not a globe, drawn as their settings
   change and before any search: the flat world's sheet with its edge, the
   sun's path and the reach of its light (world/flat_sun.py); the doughnut
   planet to scale from above and side on (world/torus_world.py, the
   section from torus-create.js shape()); and the disc's climate from hub
   to rim (world/disc_shape.py climate_lat_deg on the plan's own rings).

   The geometry functions are plain and run under Node
   (tests/test_shape_previews.py holds them to the Python models); the
   draw functions build SVG into a host element. */
(function attachAtlasShapePreviews(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasShapePreviews = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function shapePreviewsModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A figure as the reader's language writes it (web/formatting.js): "1.803 km"
  // in German, not the device's "1,803"; an English interface is unchanged.
  const figure = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(Number(value), options, null);
  const SVG = 'http://www.w3.org/2000/svg';
  const DEG = Math.PI / 180;

  /* world/flat_sun.py: a circling sun's mean path is half the sheet's
     half-diagonal from its middle, swinging by the season swing; a twin's
     second sun rides opposite, its path swinging against the first's. */
  const PATH_SHARE = 0.5;
  function flatGeometry(values) {
    const width = Math.max(1, Number(values.flat_width_km) || 6000);
    const height = Math.max(1, Number(values.flat_height_km) || 4000);
    const half = 0.5 * Math.hypot(width, height);
    const sun = ['circling', 'fixed', 'twin'].includes(values.flat_sun) ? values.flat_sun : 'circling';
    const swing = Math.min(Math.max(Number(values.flat_season_swing) || 0, 0), 0.9);
    const mean = sun === 'fixed' ? 0 : PATH_SHARE * half;
    return {
      width_km: width, height_km: height, outline: values.flat_outline === 'ellipse' ? 'ellipse' : 'rectangle',
      edge: ['sea', 'walled', 'wrap'].includes(values.flat_edge) ? values.flat_edge : 'sea', sun,
      path_km: mean, inner_km: mean * (1 - swing), outer_km: mean * (1 + swing),
      reach_km: Math.max(1, (Number(values.flat_sun_reach) || 1.2) * half),
      height_above_km: Math.max(1, Number(values.flat_sun_height_km) || 3000),
    };
  }

  /* The doughnut to scale: R, its tube's reach out to the outer equator and
     in to the inner (torus-create.js shape()), and how much wider than tall
     its section is. */
  function torusGeometry({major_km, aspect, outer_km, inner_km, wide_by}) {
    const minor = major_km / aspect;
    const tau = 2 * Math.PI;
    const out = Number.isFinite(outer_km) ? outer_km / tau - major_km : minor;
    const inward = Number.isFinite(inner_km) ? major_km - inner_km / tau : minor;
    const across = out + inward;
    const tall = across / Math.max(1, Number(wide_by) || 1);
    return {major_km, minor_km: minor, outer_reach_km: out, inner_reach_km: inward,
      outer_radius_km: major_km + out, hole_radius_km: Math.max(0, major_km - inward), tall_km: tall};
  }

  /* world/disc_shape.py climate_lat_deg, as the plan's disc record places
     its rings, and how far that ground is from the sun's own latitude: a
     sun over the rim circles over the latitude 0 ring; one over the hub
     stands over latitude 90. Zones by that distance. */
  const ZONES = [[15, 'tropical', 'Tropical'], [30, 'warm', 'Warm'], [50, 'temperate', 'Temperate'],
    [66, 'cold', 'Cold'], [91, 'polar', 'Polar']];
  function discClimateLat(arcDeg, disc) {
    const ring = Number(disc.warm_ring_deg ?? 90);
    const scale = Number(disc.climate_scale ?? 1);
    const cold = Number(disc.cold_ring_deg ?? 0);
    if (ring === 90 && scale === 1 && !(cold > 0)) return 90 - arcDeg;
    if (cold > 0) return Math.min(Math.max(90 - scale * Math.abs(arcDeg - cold), 0), 90);
    return Math.min(Math.max(scale * (ring - arcDeg), -90), 90);
  }
  function discZones(disc, rings = 48) {
    const rim = Number(disc.rim_km);
    const radius = Number(disc.globe_radius_km);
    if (!(rim > 0) || !(radius > 0)) return [];
    const rows = [];
    for (let i = 0; i < rings; i++) {
      const plane = rim * (i + 0.5) / rings;
      const arc = 2 * Math.asin(Math.min(1, plane / (2 * radius))) / DEG;
      const lat = discClimateLat(arc, disc);
      const fromSun = disc.sun === 'hub' ? 90 - lat : Math.abs(lat);
      const zone = ZONES.find(([limit]) => fromSun < limit) || ZONES.at(-1);
      rows.push({from_km: rim * i / rings, to_km: rim * (i + 1) / rings, lat, zone: zone[1]});
    }
    return rows;
  }

  function svgNode(tag, attrs = {}, text = '') {
    const node = document.createElementNS(SVG, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
    if (text) node.textContent = text;
    return node;
  }
  function picture(host, viewBox, label) {
    let svg = host.querySelector('svg.shape-preview-svg');
    if (!svg) {
      svg = svgNode('svg', {class: 'shape-preview-svg', role: 'img'});
      host.prepend(svg);
    }
    svg.setAttribute('viewBox', viewBox);
    svg.setAttribute('aria-label', label);
    svg.replaceChildren();
    return svg;
  }
  const km = value => t('{km} km', {km: figure(Math.round(value))});
  /* A scale bar of a round length about a fifth of the span. */
  function scaleBar(svg, x, y, pxPerKm, spanKm) {
    const raw = spanKm / 5;
    const step = 10 ** Math.floor(Math.log10(raw));
    const length = [1, 2, 5, 10].map(f => f * step).find(v => v >= raw) || raw;
    svg.append(svgNode('line', {x1: x, y1: y, x2: x + length * pxPerKm, y2: y, class: 'shape-preview-scale'}),
      svgNode('text', {x, y: y - 4, class: 'shape-preview-label'}, km(length)));
  }

  /* The flat world: the sheet to its own proportions, its edge, the sun's
     mean path and the season's inner and outer paths, the light at one
     moment (the reach round the sun) and a candidate's relief under it.
     `bare` leaves out the scale bar, for a preset's small picture. */
  function drawFlat(host, values, image = null, {bare = false} = {}) {
    const g = flatGeometry(values);
    const span = Math.max(g.width_km, g.height_km);
    const px = 360 / span;
    const w = g.width_km * px;
    const h = g.height_km * px;
    const pad = 14;
    const cx = pad + w / 2;
    const cy = pad + h / 2;
    const svg = picture(host, `0 0 ${w + 2 * pad} ${h + 2 * pad + (bare ? 0 : 18)}`, t('The flat world from above'));
    const clipId = (host.id || 'flat') + '-sheet-clip';
    const clip = svgNode('clipPath', {id: clipId});
    const shape = () => g.outline === 'ellipse'
      ? svgNode('ellipse', {cx, cy, rx: w / 2, ry: h / 2})
      : svgNode('rect', {x: pad, y: pad, width: w, height: h});
    clip.append(shape());
    const defs = svgNode('defs');
    defs.append(clip);
    svg.append(defs);
    const sheet = shape();
    sheet.setAttribute('class', 'shape-preview-night');
    svg.append(sheet);
    const lit = svgNode('g', {'clip-path': `url(#${clipId})`});
    if (image) {
      lit.append(svgNode('image', {href: image, x: pad, y: pad, width: w, height: h, preserveAspectRatio: 'none',
        class: 'shape-preview-relief'}));
    }
    // The light at one moment: round each sun as far as its reach.
    const suns = g.sun === 'fixed' ? [[0, 0]] : g.sun === 'twin'
      ? [[g.path_km, 0], [-g.path_km, 0]] : [[g.path_km, 0]];
    for (const [x, y] of suns) {
      lit.append(svgNode('circle', {cx: cx + x * px, cy: cy + y * px, r: g.reach_km * px, class: 'shape-preview-light'}));
    }
    if (g.sun !== 'fixed') {
      for (const [radius, kind] of [[g.inner_km, 'season'], [g.outer_km, 'season'], [g.path_km, 'path']]) {
        if (radius > 0) lit.append(svgNode('circle', {cx, cy, r: radius * px, class: `shape-preview-${kind}`}));
      }
    }
    svg.append(lit);
    const edge = shape();
    edge.setAttribute('class', `shape-preview-edge shape-preview-edge-${g.edge}`);
    svg.append(edge);
    if (g.edge === 'wrap') {
      for (const [x1, y1, x2, y2] of [[pad - 8, cy, pad + 4, cy], [pad + w + 8, cy, pad + w - 4, cy],
        [cx, pad - 8, cx, pad + 4], [cx, pad + h + 8, cx, pad + h - 4]]) {
        svg.append(svgNode('line', {x1, y1, x2, y2, class: 'shape-preview-wrap'}));
      }
    }
    for (const [x, y] of suns) {
      svg.append(svgNode('circle', {cx: cx + x * px, cy: cy + y * px, r: 5, class: 'shape-preview-sun'}));
    }
    if (!bare) {
      scaleBar(svg, pad, h + 2 * pad + 12, px, g.width_km);
      let key = host.querySelector('.flat-light-key');
      if (!key) {
        key = document.createElement('p');
        key.className = 'flat-light-key';
        svg.after(key);
      }
      key.textContent = g.edge === 'wrap'
        ? t('Gold shows daylight. Opposite edges join at the marks.')
        : t('Gold shows daylight. The map stops at the rim.');
    }
    return g;
  }

  /* The doughnut from above (the hole, the tube and its centre line) and
     side on (the spin axis and the tube's section either side), to one
     scale. `bare` leaves out the words and the scale bar, for a preset's
     small picture. */
  // Unroll the surface. The torus shows which way a round tube faces
  // at solstice, before self-shadowing. A ring shows one lighting cycle.
  function lightKey(host, width, height, wraps, label) {
    let key = host.querySelector('.surface-light');
    if (!key) {
      key = document.createElement('figure');
      key.className = 'surface-light';
      host.prepend(key);
    }
    key.replaceChildren();
    const caption = document.createElement('figcaption');
    caption.textContent = label + ' · ' + km(width) + ' × ' + km(height);
    const svg = svgNode('svg', {viewBox: '0 0 320 96', 'aria-hidden': 'true'});
    key.append(svg, caption);
    const h = Math.max(12, Math.min(76, 300 * height / width));
    const group = svgNode('g', {transform: `translate(10 ${48 - h / 2}) scale(1 ${h / 76})`});
    group.append(svgNode('rect', {width: 300, height: 76, class: 'shape-preview-night'}));
    svg.append(group);
    for (const x of [6, 314]) svg.append(svgNode('path', {
      d: `M${x} ${47 - h / 2}v${h + 2}`, class: 'shape-preview-wrap', 'stroke-dasharray': '4 3',
    }));
    if (wraps) for (const y of [6, 90]) svg.append(svgNode('path', {
      d: `M10 ${y}h300`, class: 'shape-preview-wrap', 'stroke-dasharray': '4 3',
    }));
    return group;
  }

  function ringLight(host, width, height, daylight, count, orbital) {
    if (!host?.prepend || !(width > 0 && height > 0)) return;
    const group = lightKey(host, width, height, false, orbital
      ? t('Equinox light and shadow. The ends join, the rims stay apart.')
      : t('Gold shows daylight. The ends join, the rims stay apart.'));
    const bands = Math.min(128, Math.max(1, Math.round(count) || 1));
    const span = 300 / bands;
    const lit = span * Math.min(1, Math.max(0, daylight));
    for (let i = 0; i < bands; ++i) group.append(svgNode('rect', {
      x: i * span + (span - lit) / 2, width: lit, height: 76, class: 'shape-preview-light',
    }));
  }

  function torusLight(host, facts) {
    const group = lightKey(host, facts.outer_km, facts.tube_km, true,
      t('Gold faces the sun at solstice, before shadows. Both pairs of edges join.'));
    const tilt = facts.tilt * Math.PI / 180;
    // A row spans the long way round. Sunrise and sunset depend on
    // which way the local surface faces, reversing on the inner wall.
    const rows = [];
    for (let y = 0; y < 152; y++) {
      const angle = ((y + .5) / 152 - .5) * 2 * Math.PI;
      const threshold = -Math.sin(angle) * Math.tan(tilt) / Math.abs(Math.cos(angle));
      const lit = 300 * Math.acos(Math.max(-1, Math.min(1, threshold))) / Math.PI;
      const spans = Math.cos(angle) > 0 ? [[(300 - lit) / 2, lit]] : [[0, lit / 2], [300 - lit / 2, lit / 2]];
      for (const [x, width] of spans) rows.push(`M${x} ${y / 2}h${width}v.5H${x}z`);
    }
    group.append(svgNode('path', {d: rows.join(''), class: 'shape-preview-light'}));
  }

  function drawTorus(host, facts, {bare = false} = {}) {
    if (!bare && facts.tube_km && facts.outer_km) torusLight(host, facts);
    const g = torusGeometry(facts);
    if (![g.outer_radius_km, g.hole_radius_km, g.tall_km].every(Number.isFinite) || !(g.outer_radius_km > 0)) return g;
    const size = 320;
    const px = (size / 2 - 10) / g.outer_radius_km;
    const side = g.tall_km * px;
    const top = bare ? 0 : 22;
    const below = bare ? 10 : 30;
    const height = top + size + below + side + (bare ? 12 : 40);
    const svg = picture(host, `0 0 ${size} ${height}`, t('The doughnut planet from above and side on'));
    const c = size / 2;
    const cy = top + c;
    if (!bare) svg.append(svgNode('text', {x: 0, y: 14, class: 'shape-preview-label'}, t('From above')));
    svg.append(svgNode('circle', {cx: c, cy, r: g.outer_radius_km * px, class: 'shape-preview-ground'}));
    svg.append(svgNode('circle', {cx: c, cy, r: g.hole_radius_km * px, class: 'shape-preview-hole'}));
    svg.append(svgNode('circle', {cx: c, cy, r: g.major_km * px, class: 'shape-preview-path'}));
    if (!bare && g.hole_radius_km * px > 40) {
      svg.append(svgNode('text', {x: c, y: cy + 4, class: 'shape-preview-label', 'text-anchor': 'middle'}, t('The hole')));
    }
    if (!bare) svg.append(svgNode('text', {x: 0, y: top + size + 20, class: 'shape-preview-label'}, t('Side on')));
    const y = top + size + below + side / 2;
    svg.append(svgNode('line', {x1: c, y1: y - side / 2 - 10, x2: c, y2: y + side / 2 + 10, class: 'shape-preview-axis'}));
    for (const sense of [-1, 1]) {
      const centre = c + sense * g.major_km * px;
      const outer = centre + sense * g.outer_reach_km * px;
      const inner = centre - sense * g.inner_reach_km * px;
      svg.append(svgNode('ellipse', {cx: (outer + inner) / 2, cy: y, rx: Math.abs(outer - inner) / 2,
        ry: Math.max(0.5, side / 2), class: 'shape-preview-ground'}));
    }
    if (!bare) scaleBar(svg, 0, height - 6, px, 2 * g.outer_radius_km);
    return g;
  }

  /* The disc from above: its climate rings hub to rim, its Edge, and its
     sun, over the hub or circling over its warmest ring. */
  function drawDisc(host, disc) {
    const two = disc?.faces === 'two';
    const zones = disc && !two ? discZones(disc) : [];
    const size = 220;
    const c = size / 2;
    const rim = Number(disc?.rim_km) || 1;
    const px = (c - 14) / rim;
    const svg = picture(host, `0 0 ${size} ${size + 22}`, t('The disc from above'));
    if (!disc) return zones;
    svg.append(svgNode('circle', {cx: c, cy: c, r: rim * px + 8,
      class: `shape-preview-edge-band shape-preview-edge-${disc.edge === 'ice' ? 'ice' : 'falls'}`}));
    if (two) svg.append(svgNode('circle', {cx: c, cy: c, r: rim * px, class: 'shape-preview-ground'}));
    for (const row of [...zones].reverse()) {
      svg.append(svgNode('circle', {cx: c, cy: c, r: row.to_km * px, class: `shape-preview-zone-${row.zone}`}));
    }
    if (!two && disc.sun === 'hub') {
      svg.append(svgNode('circle', {cx: c, cy: c, r: 6, class: 'shape-preview-sun'}));
    } else if (!two) {
      // The sun circles over the warmest ring: where |lat| is least.
      const warmest = zones.reduce((best, row) => (Math.abs(row.lat) < Math.abs(best.lat) ? row : best), zones[0]);
      const at = warmest ? (warmest.from_km + warmest.to_km) / 2 : rim;
      svg.append(svgNode('circle', {cx: c, cy: c, r: at * px, class: 'shape-preview-path'}),
        svgNode('circle', {cx: c + at * px, cy: c, r: 5, class: 'shape-preview-sun'}));
    }
    svg.append(svgNode('text', {x: c, y: size + 16, class: 'shape-preview-label', 'text-anchor': 'middle'},
      t('{size} across', {size: km(2 * rim)})));
    const light = host.querySelector('#disc-illumination');
    if (light) {
      const circles = light.querySelector('svg');
      const face = (x, fill) => svgNode('circle', {cx: x, cy: 24, r: 20, class: fill, stroke: 'currentColor'});
      const day = 'shape-preview-sun';
      const night = 'shape-preview-night';
      if (two) circles.replaceChildren(face(24, day), face(76, night));
      else if (disc.sun === 'hub') circles.replaceChildren(face(50, day));
      else circles.replaceChildren(face(50, night), svgNode('path', {
        d: 'M50 4 A20 20 0 0 1 50 44Z', class: day,
      }));
      light.querySelector('span').textContent = two
        ? t('Day on one face means night on the other. The faces meet at the rim.')
        : disc.sun === 'hub' ? t('Daylight reaches the rim. There is no night or wrap.')
          : t('Day and night move around the hub. The map ends at the rim.');
    }
    return zones;
  }

  /* The legend for the disc's zones, the ones it has, hub first. */
  function discLegend(zones) {
    const seen = [];
    for (const row of zones) if (!seen.includes(row.zone)) seen.push(row.zone);
    return seen.map(id => [id, ZONES.find(zone => zone[1] === id)[2]]);
  }

  /* A preset menu's choices as small pictures, drawn by the code above at
     small size, put after the menu's label: a button each that chooses
     its preset as the menu does (the menu stays, and says which is
     chosen). `draw(host, value)` draws one preset bare into its host. */
  function presetPictures(select, draw) {
    const holder = document.createElement('div');
    holder.className = 'shape-preset-pictures';
    holder.setAttribute('role', 'group');
    const named = select.getAttribute('aria-labelledby');
    if (named) holder.setAttribute('aria-labelledby', named);
    const buttons = [];
    for (const option of select.options) {
      if (option.value === 'custom') continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'shape-preset-picture';
      button.dataset.preset = option.value;
      button.title = t('Apply a starting set of settings, then adjust individual values.');
      const art = document.createElement('span');
      art.className = 'shape-preset-art';
      // The flat sheet's clip is named after its host.
      art.id = `${select.id || select.name}-picture-${option.value}`;
      draw(art, option.value);
      art.querySelector('svg')?.setAttribute('aria-hidden', 'true');
      const name = document.createElement('span');
      name.className = 'shape-preset-name';
      name.textContent = option.textContent;
      if (option.dataset.i18n) name.dataset.i18n = option.dataset.i18n;
      button.append(art, name);
      button.addEventListener('click', () => {
        if (select.value === option.value) return;
        select.value = option.value;
        for (const kind of ['input', 'change']) select.dispatchEvent(new Event(kind, {bubbles: true}));
      });
      buttons.push(button);
    }
    holder.append(...buttons);
    const sync = () => {
      for (const button of buttons) button.setAttribute('aria-pressed', String(button.dataset.preset === select.value));
    };
    // A setting moved by hand makes the menu Custom; the pictures follow.
    select.form?.addEventListener('input', sync);
    select.form?.addEventListener('change', sync);
    sync();
    (select.closest('label') || select).after(holder);
    return {holder, sync};
  }

  return Object.freeze({flatGeometry, torusGeometry, discClimateLat, discZones, discLegend,
    ringLight, drawFlat, drawTorus, drawDisc, presetPictures, ZONES, PATH_SHARE});
}));
