/* CartoVox continent and region map measuring: Measure distance on a
   continent's or a region's own map.

   The World map's Measure (map-measurement.js) works on the World map's
   sheet; with a continent or region map open its button, and the grid's
   "Measure distance" link, measure here instead. Each click on the map
   adds a point; the path is the great circle between them, traced through
   the map's own frame (on a flat world's, a ring's or a torus's sheet, a
   straight line in km, map-geometry.js groundSheet), and its length is said in the author's units as it
   grows. A disc world is flat: on its disc the path runs straight and is
   measured on the disc's own plane, as its scale bar is. Undo takes the
   last point back, Clear starts again and the header's × (or Esc) stops
   measuring, as the World map's Measure does (owner, 20 Dec).
   Area closes the path back to its first point and says the area it
   encloses as well (on the sphere, or on a disc's own plane). A path is
   for reading the map, so it is not kept.

   Loads with the World workspace, before continent-maps.js. */
(function attachAtlasContinentMeasure(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentMeasure = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentMeasureModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const RAD = Math.PI / 180;
  const MAX_POINTS = 200;
  const INK = 'rgb(255, 214, 102)';

  /* Kilometres along the great circle between two points of a sphere. */
  function arcKm(a, b, radiusKm) {
    const p1 = a.lat * RAD;
    const p2 = b.lat * RAD;
    const dp = p2 - p1;
    const dl = (b.lon - a.lon) * RAD;
    const h = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    return 2 * radiusKm * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  /* The length of a path of points, in km. */
  function pathKm(points, radiusKm) {
    let km = 0;
    for (let i = 1; i < points.length; i += 1) km += arcKm(points[i - 1], points[i], radiusKm);
    return km;
  }

  /* Points along the great circle from a to b, `steps` of them past a. */
  function greatCircle(a, b, steps = 24) {
    const toVector = p => [Math.cos(p.lat * RAD) * Math.cos(p.lon * RAD),
      Math.cos(p.lat * RAD) * Math.sin(p.lon * RAD), Math.sin(p.lat * RAD)];
    const u = toVector(a);
    const v = toVector(b);
    const dot = Math.max(-1, Math.min(1, u[0] * v[0] + u[1] * v[1] + u[2] * v[2]));
    const omega = Math.acos(dot);
    if (omega < 1e-9) return [b];
    const out = [];
    for (let k = 1; k <= steps; k += 1) {
      const f = k / steps;
      const s1 = Math.sin((1 - f) * omega) / Math.sin(omega);
      const s2 = Math.sin(f * omega) / Math.sin(omega);
      const x = s1 * u[0] + s2 * v[0];
      const y = s1 * u[1] + s2 * v[1];
      const z = s1 * u[2] + s2 * v[2];
      out.push({ lat: Math.atan2(z, Math.hypot(x, y)) / RAD, lon: Math.atan2(y, x) / RAD });
    }
    return out;
  }

  /* A disc world's disc is its hidden globe's cap laid flat round the pole
     on the equal-area plane (world/disc_worlds.py plane_km): a point of the
     globe is so many km right of and above the hub, and back. */
  function discPlane(p, radiusKm) {
    const rho = 2 * radiusKm * Math.sin((90 - p.lat) * RAD / 2);
    return { x: rho * Math.sin(p.lon * RAD), y: -rho * Math.cos(p.lon * RAD) };
  }

  function discPoint(x, y, radiusKm) {
    const rho = Math.hypot(x, y);
    const arc = 2 * Math.asin(Math.min(1, rho / (2 * radiusKm)));
    return { lat: 90 - arc / RAD, lon: rho > 1e-9 ? Math.atan2(x, -y) / RAD : 0 };
  }

  /* The area enclosed by a closed path on a sphere, in km²: each edge's
     share of the polygon by the trapezoid rule on the sphere (Chamberlain
     and Duquette's formula), whichever way round the path goes. */
  function sphereAreaKm2(points, radiusKm) {
    if (points.length < 3) return 0;
    let sum = 0;
    for (let i = 0; i < points.length; i += 1) {
      const a = points[i];
      const b = points[(i + 1) % points.length];
      let dl = (b.lon - a.lon) * RAD;
      if (dl > Math.PI) dl -= 2 * Math.PI;
      if (dl < -Math.PI) dl += 2 * Math.PI;
      sum += dl * (2 + Math.sin(a.lat * RAD) + Math.sin(b.lat * RAD));
    }
    const area = Math.abs(sum) * radiusKm * radiusKm / 2;
    // The smaller of the two pieces the path cuts the sphere into.
    return Math.min(area, 4 * Math.PI * radiusKm * radiusKm - area);
  }

  /* The area enclosed by a closed path across a disc, in km². */
  function discAreaKm2(points, radiusKm) {
    if (points.length < 3) return 0;
    const flat = points.map(p => discPlane(p, radiusKm));
    let sum = 0;
    for (let i = 0; i < flat.length; i += 1) {
      const a = flat[i];
      const b = flat[(i + 1) % flat.length];
      sum += a.x * b.y - b.x * a.y;
    }
    return Math.abs(sum) / 2;
  }

  /* The length of a path straight across a disc, in km. */
  function discPathKm(points, radiusKm) {
    let km = 0;
    for (let i = 1; i < points.length; i += 1) {
      const a = discPlane(points[i - 1], radiusKm);
      const b = discPlane(points[i], radiusKm);
      km += Math.hypot(b.x - a.x, b.y - a.y);
    }
    return km;
  }

  /* Points along the straight line from a to b on a disc. */
  function discLine(a, b, radiusKm, steps = 24) {
    const p = discPlane(a, radiusKm);
    const q = discPlane(b, radiusKm);
    const out = [];
    for (let k = 1; k <= steps; k += 1) {
      const f = k / steps;
      out.push(discPoint(p.x + (q.x - p.x) * f, p.y + (q.y - p.y) * f, radiusKm));
    }
    return out;
  }

  /* `viewer`: current() (the open map), view() (project, unproject),
     redraw(), stage(). */
  function create({ doc, win, viewer }) {
    const el = id => doc.getElementById(id);
    const measure = { on: false, points: [], area: false, card: null, nodes: {} };

    function radiusKm() {
      return Number(viewer.current()?.info?.frame?.radius_km) || 6371;
    }

    function onDisc() {
      return Boolean(viewer.current()?.info?.disc);
    }

    /* A flat world's, a ring's or a torus's sheet (map-geometry.js
       groundSheet): straight km across it, no sphere. Null on a globe or a
       disc. */
    function sheet() {
      return globalThis.AtlasMapGeometry?.groundSheet?.() || null;
    }

    /* The points as drawn and measured: back to the first with Area on. */
    function route() {
      return measure.area && measure.points.length >= 3 ? [...measure.points, measure.points[0]] : measure.points;
    }

    function lengthKm() {
      const flat = sheet();
      if (flat) return globalThis.AtlasMapGeometry.groundPathKm(route(), flat);
      return onDisc() ? discPathKm(route(), radiusKm()) : pathKm(route(), radiusKm());
    }

    function areaKm2() {
      if (!measure.area || measure.points.length < 3) return 0;
      const flat = sheet();
      if (flat) return globalThis.AtlasMapGeometry.groundAreaKm2(measure.points, flat) || 0;
      return onDisc() ? discAreaKm2(measure.points, radiusKm()) : sphereAreaKm2(measure.points, radiusKm());
    }

    function areaText(km2) {
      return win.AtlasUnits?.format?.('area-km2', km2, { digits: km2 < 10 ? 1 : 0 })
        || `${localeNumber(Math.round(km2))} km²`;
    }

    function distanceText(km) {
      return win.AtlasUnits?.format?.('distance-km', km, { digits: km < 10 ? 2 : km < 100 ? 1 : 0 })
        || `${decimalText(km.toFixed(km < 10 ? 2 : km < 100 ? 1 : 0))} km`;
    }

    function build() {
      if (measure.card) return measure.card;
      const stage = viewer.stage();
      if (!stage) return null;
      const make = (tag, className, attrs = {}) => {
        const node = doc.createElement(tag);
        if (className) node.className = className;
        Object.entries(attrs).forEach(([key, value]) => {
          if (key === 'text') node.textContent = value; else node.setAttribute(key, value);
        });
        return node;
      };
      const card = make('div', 'continent-measure', { id: 'continent-measure', role: 'group',
        'aria-label': t('Measure distance'), hidden: '' });
      // One × in the header like every other map tool window (owner,
      // 20 Dec): the World map's Measure closes the same way.
      const head = make('div', 'continent-measure-head');
      measure.nodes.title = make('strong', null, { text: t('Measure') });
      measure.nodes.done = make('button', 'icon-btn continent-measure-close', { type: 'button',
        'data-panel-close': '', 'aria-label': t('Close measuring'), title: t('Put the measuring tool away'),
        text: '×' });
      head.append(measure.nodes.title, measure.nodes.done);
      measure.nodes.total = make('span', 'continent-measure-total', { id: 'continent-measure-total', role: 'status',
        'aria-live': 'polite' });
      measure.nodes.area = make('button', 'map-grid-mode', { type: 'button', text: t('Area'),
        'aria-pressed': 'false', title: t('Close the path to its first point and measure the area inside it') });
      // On a disc the ground under the line and what a tower sees are read
      // on the disc's own map (measure-tools.js; world/terrain_profile.py,
      // world/viewshed.py), flat, in km from the hub.
      measure.nodes.profile = make('button', 'map-grid-mode', { type: 'button', text: t('Profile'),
        title: t('The height, rock and water under the line') });
      // The block diagram reads the world's own cells under the line on
      // any continent or region map (world/cutaway.py); Area cuts a box.
      measure.nodes.cutaway = make('button', 'map-grid-mode', { type: 'button', text: t('Cutaway'),
        title: t('A block diagram of the rock, plates and water under this measurement') });
      measure.nodes.sight = make('button', 'map-grid-mode', { type: 'button', text: t('Viewshed'),
        title: t('What a tower on the first point sees across the disc') });
      measure.nodes.note = make('span', 'continent-measure-note', { id: 'continent-measure-note', role: 'status',
        'aria-live': 'polite' });
      measure.nodes.undo = make('button', 'map-grid-mode', { type: 'button', text: t('Undo') });
      measure.nodes.clear = make('button', 'map-grid-mode', { type: 'button', text: t('Clear') });
      card.append(head, measure.nodes.total, measure.nodes.area, measure.nodes.profile,
        measure.nodes.cutaway, measure.nodes.sight, measure.nodes.undo, measure.nodes.clear, measure.nodes.note);
      measure.nodes.profile.addEventListener('click', () => instruments()?.run('profile', item()));
      measure.nodes.cutaway.addEventListener('click', () => instruments()?.run('cutaway', item()));
      measure.nodes.sight.addEventListener('click', () => instruments()?.run('sight', item()));
      measure.nodes.area.addEventListener('click', () => {
        measure.area = !measure.area;
        sync();
      });
      measure.nodes.undo.addEventListener('click', () => {
        measure.points.pop();
        measure.tools?.hideReadings();
        sync();
      });
      measure.nodes.clear.addEventListener('click', () => {
        measure.points = [];
        measure.tools?.hideReadings();
        sync();
      });
      measure.nodes.done.addEventListener('click', () => setOn(false));
      stage.appendChild(card);
      measure.card = card;
      return card;
    }

    /* Measure's instruments (measure-tools.js) for this map: the line as
       a measurement of its own, its readings said on the card. */
    function instruments() {
      if (!measure.tools && win.AtlasMeasureTools) {
        measure.tools = win.AtlasMeasureTools.create({
          document: doc, fetch: (...args) => win.fetch(...args),
          worldId: () => viewer.current()?.worldId || null,
          redraw: () => viewer.redraw(),
          status: text => { if (measure.nodes.note) measure.nodes.note.textContent = text; },
          formatDistance: distanceText, formatArea: areaText,
          formatHeight: metres => win.AtlasUnits?.format?.('length-m', metres, { digits: 0 })
            || `${localeNumber(Math.round(metres))} m`,
        });
      }
      return measure.tools;
    }

    function item() {
      return { id: 'disc-measure', name: '', closed: Boolean(measure.area) && measure.points.length > 2,
        points: route().map(point => ({ lat: point.lat, lon: point.lon })) };
    }

    /* The card stands above the map's dock and key, which hold the foot
       of the map (on a phone they cover most of its width). */
    function place() {
      const stage = viewer.stage();
      const hud = doc.querySelector('#map-viewport .map-hud');
      if (!measure.card || !stage) return;
      const box = stage.getBoundingClientRect();
      const floor = hud?.offsetParent ? Math.min(box.bottom, hud.getBoundingClientRect().top) : box.bottom;
      measure.card.style.bottom = `${Math.max(8, Math.round(box.bottom - floor + 8))}px`;
    }

    function sync() {
      if (!measure.card) return;
      measure.card.hidden = !measure.on;
      if (measure.on) place();
      const km = lengthKm();
      const km2 = areaKm2();
      measure.nodes.total.textContent = measure.points.length < 2
        ? t('Click the map to set points')
        : km2 > 0
          ? t('{area} inside {distance} round', { area: areaText(km2), distance: distanceText(km) })
          : t('{distance} over {count} points', { distance: distanceText(km), count: measure.points.length });
      measure.nodes.area.setAttribute('aria-pressed', String(measure.area));
      const disc = onDisc() && Boolean(win.AtlasMeasureTools);
      measure.nodes.profile.hidden = !disc;
      measure.nodes.sight.hidden = !disc;
      measure.nodes.cutaway.hidden = !win.AtlasCutawayBlock;
      measure.nodes.cutaway.disabled = measure.points.length < 2;
      measure.nodes.note.hidden = !disc;
      measure.nodes.profile.disabled = measure.points.length < 2;
      measure.nodes.sight.disabled = !measure.points.length;
      measure.nodes.undo.disabled = !measure.points.length;
      measure.nodes.clear.disabled = !measure.points.length;
      const stage = viewer.stage();
      if (measure.on) {
        stage?.setAttribute('data-measure', 'on');
        stage?.setAttribute('data-measure-km', km.toFixed(3));
        stage?.setAttribute('data-measure-km2', km2.toFixed(1));
      } else {
        stage?.removeAttribute('data-measure');
        stage?.removeAttribute('data-measure-km');
        stage?.removeAttribute('data-measure-km2');
      }
      el('btn-map-measure')?.setAttribute('aria-pressed', String(measure.on));
      viewer.redraw();
    }

    function setOn(on) {
      build();
      measure.on = Boolean(on) && Boolean(viewer.current());
      if (!measure.on) {
        measure.points = [];
        measure.tools?.clear();
      }
      sync();
    }

    /* A click on the map while measuring: a point there. True when it was
       taken (so the click reads nothing else). */
    function click(x, y) {
      if (!measure.on) return false;
      const place = viewer.view().unproject(x, y);
      if (!place || !Number.isFinite(place.lat) || !Number.isFinite(place.lon)) return true;
      if (measure.points.length < MAX_POINTS) measure.points.push({ lat: place.lat, lon: place.lon });
      sync();
      return true;
    }

    /* What a tower sees, drawn on the map under the line. */
    function paintSight(ctx, project) {
      const sight = measure.tools?.sightReading?.();
      if (!sight?.wedges?.length) return;
      ctx.save();
      ctx.fillStyle = 'rgba(102, 214, 160, 0.32)';
      ctx.beginPath();
      for (const wedge of sight.wedges) {
        const corners = wedge.map(([lat, lon]) => project(lon, lat));
        if (corners.some(at => !at)) continue;
        corners.forEach((at, i) => (i ? ctx.lineTo(at[0], at[1]) : ctx.moveTo(at[0], at[1])));
        ctx.closePath();
      }
      ctx.fill();
      ctx.restore();
    }

    function paintOver(ctx) {
      if (!measure.on || !measure.points.length) return;
      const { project } = viewer.view();
      paintSight(ctx, project);
      ctx.save();
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      const path = [];
      const points = route();
      const flat = sheet();
      points.forEach((point, i) => {
        const run = !i ? [point] : flat ? [point] : onDisc() ? discLine(points[i - 1], point, radiusKm())
          : greatCircle(points[i - 1], point);
        for (const at of run) path.push(project(at.lon, at.lat));
      });
      if (areaKm2() > 0 && path.every(Boolean)) {
        ctx.fillStyle = 'rgba(255, 214, 102, 0.16)';
        ctx.beginPath();
        path.forEach((at, i) => (i ? ctx.lineTo(at[0], at[1]) : ctx.moveTo(at[0], at[1])));
        ctx.closePath();
        ctx.fill();
      }
      for (const [ink, width] of [['rgba(8, 12, 20, 0.75)', 4.5], [INK, 2]]) {
        ctx.strokeStyle = ink;
        ctx.lineWidth = width;
        ctx.beginPath();
        let pen = false;
        for (const at of path) {
          if (!at) { pen = false; continue; }
          if (pen) ctx.lineTo(at[0], at[1]); else ctx.moveTo(at[0], at[1]);
          pen = true;
        }
        ctx.stroke();
      }
      ctx.fillStyle = INK;
      ctx.strokeStyle = 'rgba(8, 12, 20, 0.85)';
      ctx.lineWidth = 1.5;
      for (const point of measure.points) {
        const at = project(point.lon, point.lat);
        if (!at) continue;
        ctx.beginPath();
        ctx.arc(at[0], at[1], 4, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
      ctx.restore();
    }

    return {
      setOn, toggle: () => setOn(!measure.on), isOn: () => measure.on, click, paintOver,
      reset: () => {
        measure.on = false;
        measure.points = [];
        measure.tools?.clear();
        if (measure.card) measure.card.hidden = true;
        viewer.stage()?.removeAttribute('data-measure');
        viewer.stage()?.removeAttribute('data-measure-km');
      },
      totalKm: () => lengthKm(),
      areaKm2: () => areaKm2(),
      setArea: on => { measure.area = Boolean(on); sync(); },
    };
  }

  return Object.freeze({ create, arcKm, pathKm, greatCircle, discPathKm, sphereAreaKm2, discAreaKm2 });
}));
