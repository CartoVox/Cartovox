/* The constellation editor in Sky & planet (web/sky-observatory.js): move,
   add and delete stars, draw and erase the lines of the figures, name and
   colour them, with Undo and Redo, then save the author's sky
   (world/sky_constellations.py). The chart is a planisphere of this year's
   sky, a pole at the centre, as the printed star charts draw it
   (world/star_chart.py); places are kept in the catalogue's own frame. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSkyConstellationEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english) ?? english;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  //: How far past the equator a hemisphere's chart reaches, as printed.
  const REACH_DEG = 120;
  const HISTORY_LIMIT = 200;
  const LINE_INK = '#548694';
  const STAR_INK = '#e3eafa';
  const DEG = Math.PI / 180;

  /* Where each figure's name goes on the chart: beside the middle of its
     stars, clear of every name already placed. The chosen figure goes first,
     then the brightest; a name pushed away from its stars gets a leader line
     back to them, and a name with no free place nearby is left off (the
     chosen figure's name is always drawn). ``items`` carry the figure's
     middle (x, y), the name's measured width and a rank (lower goes first);
     ``taken`` are boxes already in use, such as the pole's label. */
  function placeLabels(items, size, bounds, taken = []) {
    const boxes = taken.slice();
    const placed = [];
    const height = size + 2;
    const clear = box => box.x0 >= bounds.x0 && box.x1 <= bounds.x1 && box.y0 >= bounds.y0 && box.y1 <= bounds.y1
      && !boxes.some(other => box.x0 < other.x1 && other.x0 < box.x1 && box.y0 < other.y1 && other.y0 < box.y1);
    const sides = [[0, 1], [0, -1], [1, 0], [-1, 0], [1, 1], [-1, 1], [1, -1], [-1, -1]];
    for (const item of items.slice().sort((a, b) => a.rank - b.rank)) {
      const width = item.width + 4;
      let found = null;
      for (const reach of [1, 2, 3, 4]) {
        const gap = reach * (size * 0.5 + 3);
        for (const [dx, dy] of sides) {
          const x = item.x + dx * (width / 2 + gap);
          const y = item.y + dy * (height / 2 + gap);
          const box = {x0: x - width / 2, x1: x + width / 2, y0: y - height / 2, y1: y + height / 2};
          if (clear(box)) {
            found = {x, y, box, reach};
            break;
          }
        }
        if (found) break;
      }
      if (!found && item.keep) {
        const y = item.y + height / 2 + size * 0.5 + 3;
        found = {x: item.x, y, box: {x0: item.x - width / 2, x1: item.x + width / 2, y0: y - height / 2, y1: y + height / 2}, reach: 1};
      }
      if (!found) continue;
      boxes.push(found.box);
      const label = {id: item.id, name: item.name, x: found.x, y: found.y, leader: null, from: {x: item.x, y: item.y}};
      if (found.reach > 1) {
        // The leader runs from the figure's middle to the nearest point of the name's box.
        label.leader = {
          x: Math.max(found.box.x0, Math.min(found.box.x1, item.x)),
          y: Math.max(found.box.y0, Math.min(found.box.y1, item.y)),
        };
      }
      placed.push(label);
    }
    return placed;
  }

  /* A star's catalogue place as a unit vector, and back. */
  function toVector(ra, dec) {
    return [Math.cos(dec * DEG) * Math.cos(ra * DEG), Math.cos(dec * DEG) * Math.sin(ra * DEG), Math.sin(dec * DEG)];
  }
  function toRaDec(v) {
    const ra = ((Math.atan2(v[1], v[0]) / DEG) % 360 + 360) % 360;
    return [ra, Math.asin(Math.max(-1, Math.min(1, v[2]))) / DEG];
  }
  /* The catalogue's frame turned into this year's sky by the wobble: row i
     of ``frame`` is where the catalogue's axis i stands now. */
  function forward(frame, v) {
    return [0, 1, 2].map(j => v[0] * frame[0][j] + v[1] * frame[1][j] + v[2] * frame[2][j]);
  }
  function backward(frame, v) {
    return frame.map(row => row[0] * v[0] + row[1] * v[1] + row[2] * v[2]);
  }
  /* A place in this year's sky on the planisphere of one hemisphere: its
     distance from the pole in degrees and its turn, as world/star_chart.py
     _project lays it out (y up). */
  function project(ra, dec, north) {
    const distance = north ? 90 - dec : 90 + dec;
    const turn = (north ? ra : -ra) * DEG;
    return {x: distance * Math.cos(turn), y: distance * Math.sin(turn), distance};
  }
  function unproject(x, y, north) {
    const far = Math.min(REACH_DEG, Math.hypot(x, y));
    const turn = Math.atan2(y, x) / DEG;
    const ra = ((north ? turn : -turn) % 360 + 360) % 360;
    return [ra, north ? 90 - far : far - 90];
  }
  const clone = value => JSON.parse(JSON.stringify(value));
  const sameRef = (a, b) => a === b;
  const lineHas = (edge, id) => sameRef(edge[0], id) || sameRef(edge[1], id);

  function create(context = {}) {
    const doc = context.document;
    const win = context.window || doc?.defaultView;
    const request = context.fetch;
    let host = null;
    let canvas = null;
    let loaded = null;
    let sky = null;
    let saved = '';
    let past = [];
    let future = [];
    let tool = 'move';
    let north = true;
    let selectedStar = null;
    let selectedFigure = null;
    let selectedLine = null;
    let pending = null;
    let pointer = null;
    let drag = null;
    let nudged = null;
    let newMagnitude = 3;
    let closeArmed = false;
    let loadVersion = 0;
    let worldId = null;
    let resizeObserver = null;
    const listeners = [];

    const node = id => doc?.getElementById(id);
    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push([target, type, handler, options]);
    }
    function status(text) {
      const el = node('sky-cons-status');
      if (el) el.textContent = text;
    }

    /* --- The edited sky and its history ------------------------------- */
    const snapshot = () => JSON.stringify(sky);
    const dirty = () => Boolean(sky) && snapshot() !== saved;
    const starById = id => sky?.stars.find(star => sameRef(star.id, id)) || null;
    const figureById = id => sky?.figures.find(figure => figure.id === id) || null;
    function starName(id) {
      const star = starById(id);
      if (star?.name) return star.name;
      return typeof id === 'number' ? t('Star {id}', {id}) : t('Your star {id}', {id});
    }
    function change(mutate) {
      const before = snapshot();
      mutate();
      if (snapshot() === before) return;
      past.push(before);
      if (past.length > (globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT) ?? HISTORY_LIMIT)) past.shift();
      future = [];
      nudged = null;
      closeArmed = false;
      render();
    }
    function restore(text) {
      sky = JSON.parse(text);
      if (selectedStar !== null && !starById(selectedStar)) selectedStar = null;
      if (selectedFigure !== null && !figureById(selectedFigure)) selectedFigure = null;
      selectedLine = null;
      pending = null;
      nudged = null;
      render();
    }
    function undo() {
      if (!past.length) return;
      future.push(snapshot());
      restore(past.pop());
      status(t('Undone'));
    }
    function redo() {
      if (!future.length) return;
      past.push(snapshot());
      restore(future.pop());
      status(t('Redone'));
    }
    function freshId(prefix, taken) {
      let n = 1;
      while (taken.has(`${prefix}${n}`)) n += 1;
      return `${prefix}${n}`;
    }

    /* --- Editing ------------------------------------------------------- */
    function currentFigure() {
      return figureById(selectedFigure);
    }
    function newFigure() {
      const limit = loaded?.limits?.figures ?? 64;
      if (sky.figures.length >= limit) {
        status(t('Keep at most {count} constellations', {count: limit}));
        return null;
      }
      const id = freshId('c', new Set(sky.figures.map(figure => figure.id)));
      const figure = {id, name: t('Constellation {number}', {number: sky.figures.length + 1}), edges: []};
      sky.figures.push(figure);
      selectedFigure = id;
      return figure;
    }
    function addStar(ra, dec) {
      const limit = loaded?.limits?.added_stars ?? 600;
      if (sky.stars.filter(star => typeof star.id === 'string').length >= limit) {
        status(t('Add at most {count} stars of your own', {count: limit}));
        return;
      }
      change(() => {
        const id = freshId('s', new Set(sky.stars.map(star => String(star.id))));
        sky.stars.push({id, ra_deg: round(ra), dec_deg: round(dec), magnitude: newMagnitude});
        selectedStar = id;
        selectedLine = null;
      });
      status(t('Star added'));
    }
    function deleteStar(id) {
      if (id === null || !starById(id)) return;
      change(() => {
        sky.stars = sky.stars.filter(star => !sameRef(star.id, id));
        for (const figure of sky.figures) figure.edges = figure.edges.filter(edge => !lineHas(edge, id));
        if (sameRef(pending, id)) pending = null;
        selectedStar = null;
        selectedLine = null;
      });
      status(t('Star deleted'));
    }
    function join(a, b) {
      if (sameRef(a, b)) return;
      const owner = sky.figures.find(figure => figure.edges.some(edge => lineHas(edge, a) && lineHas(edge, b)));
      if (owner) {
        selectedFigure = owner.id;
        render();
        return;
      }
      const limit = loaded?.limits?.lines ?? 240;
      if (currentFigure() && currentFigure().edges.length >= limit) {
        status(t('A constellation has at most {count} lines', {count: limit}));
        return;
      }
      change(() => {
        const figure = currentFigure() || newFigure();
        if (figure) figure.edges.push([a, b]);
      });
      status(t('Line drawn'));
    }
    function deleteLine(figureId, index) {
      change(() => {
        const figure = figureById(figureId);
        if (figure) figure.edges.splice(index, 1);
        selectedLine = null;
      });
      status(t('Line deleted'));
    }
    function moveStar(id, ra, dec) {
      const star = starById(id);
      if (!star) return;
      star.ra_deg = round(ra);
      star.dec_deg = round(dec);
    }
    function resetFigure(id) {
      const figure = figureById(id);
      const source = loaded?.generated?.figures?.find(row => row.from === figure?.from);
      if (!figure || figure.from === undefined || !source) return;
      change(() => {
        // The generated figure's stars come back if the author deleted them.
        for (const edge of source.edges) {
          for (const ref of edge) {
            if (!starById(ref)) {
              const star = loaded.generated.stars.find(row => sameRef(row.id, ref));
              if (star) sky.stars.push(clone(star));
            }
          }
        }
        const index = sky.figures.indexOf(figure);
        sky.figures[index] = clone(source);
        selectedFigure = source.id;
        selectedLine = null;
      });
      status(t('Constellation reset to the generated one'));
    }
    function resetAll() {
      change(() => {
        sky = {stars: clone(loaded.generated.stars), figures: clone(loaded.generated.figures)};
        selectedStar = null;
        selectedFigure = null;
        selectedLine = null;
        pending = null;
      });
      status(t('The sky is the generated one again; Save to keep it.'));
    }
    const round = value => Math.round(Number(value) * 1e6) / 1e6;

    /* --- The chart ----------------------------------------------------- */
    function geometry() {
      const box = canvas.getBoundingClientRect();
      const width = box.width || 1;
      const height = box.height || 1;
      const radius = Math.max(1, Math.min(width, height) / 2 - 18);
      return {box, width, height, cx: width / 2, cy: height / 2, scale: radius / REACH_DEG, radius};
    }
    /* Where a star stands on the chart now, or null off this hemisphere. */
    function place(star, g) {
      const now = toRaDec(forward(loaded.frame, toVector(star.ra_deg, star.dec_deg)));
      const p = project(now[0], now[1], north);
      if (p.distance > REACH_DEG) return null;
      return {x: g.cx + p.x * g.scale, y: g.cy - p.y * g.scale};
    }
    /* The catalogue place under a point of the chart. */
    function placeAt(x, y, g) {
      const now = unproject((x - g.cx) / g.scale, (g.cy - y) / g.scale, north);
      return toRaDec(backward(loaded.frame, toVector(now[0], now[1])));
    }
    const dotSize = magnitude => Math.max(1.1, 4.4 - Number(magnitude) * 0.55);
    function starAt(x, y, g) {
      let best = null;
      for (const star of sky.stars) {
        const at = place(star, g);
        if (!at) continue;
        const reach = Math.max(8, dotSize(star.magnitude) + 4);
        const far = Math.hypot(at.x - x, at.y - y);
        if (far <= reach && (!best || far < best.far)) best = {star, far};
      }
      return best?.star || null;
    }
    function lineAt(x, y, g) {
      const stars = new Map(sky.stars.map(star => [star.id, place(star, g)]));
      let best = null;
      for (const figure of sky.figures) {
        figure.edges.forEach((edge, index) => {
          const a = stars.get(edge[0]);
          const b = stars.get(edge[1]);
          if (!a || !b) return;
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const k = Math.max(0, Math.min(1, ((x - a.x) * dx + (y - a.y) * dy) / ((dx * dx + dy * dy) || 1)));
          const far = Math.hypot(a.x + k * dx - x, a.y + k * dy - y);
          if (far <= 5 && (!best || far < best.far)) best = {figure: figure.id, index, far};
        });
      }
      return best;
    }
    function draw() {
      if (!canvas || !sky || !loaded) return;
      const g = geometry();
      const ratio = Math.min(win.devicePixelRatio || 1, 2);
      canvas.width = Math.round(g.width * ratio);
      canvas.height = Math.round(g.height * ratio);
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, g.width, g.height);
      ctx.fillStyle = '#0d1526';
      ctx.beginPath();
      ctx.arc(g.cx, g.cy, g.radius, 0, 2 * Math.PI);
      ctx.fill();
      // Declination every 30 degrees, the equator a little stronger.
      for (const ring of [30, 60, 90]) {
        ctx.strokeStyle = ring === 90 ? '#3d4d6e' : '#24314c';
        ctx.lineWidth = ring === 90 ? 1 : 0.6;
        ctx.beginPath();
        ctx.arc(g.cx, g.cy, ring * g.scale, 0, 2 * Math.PI);
        ctx.stroke();
      }
      const at = new Map(sky.stars.map(star => [star.id, place(star, g)]));
      for (const figure of sky.figures) {
        const chosen = figure.id === selectedFigure;
        figure.edges.forEach((edge, index) => {
          const a = at.get(edge[0]);
          const b = at.get(edge[1]);
          if (!a || !b) return;
          const picked = selectedLine && selectedLine.figure === figure.id && selectedLine.index === index;
          ctx.strokeStyle = picked ? '#ffd27a' : (figure.colour || LINE_INK);
          ctx.globalAlpha = chosen || picked ? 1 : 0.75;
          ctx.lineWidth = picked ? 3 : chosen ? 2 : 1;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();
        });
      }
      ctx.globalAlpha = 1;
      // The line being drawn follows the pointer from its first star.
      const start = pending !== null ? at.get(pending) : null;
      if (start && pointer) {
        ctx.save();
        ctx.setLineDash?.([4, 3]);
        ctx.strokeStyle = '#ffd27a';
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(start.x, start.y);
        ctx.lineTo(pointer.x, pointer.y);
        ctx.stroke();
        ctx.restore();
      }
      for (const star of sky.stars) {
        const p = at.get(star.id);
        if (!p) continue;
        ctx.fillStyle = star.colour || STAR_INK;
        ctx.beginPath();
        ctx.arc(p.x, p.y, dotSize(star.magnitude), 0, 2 * Math.PI);
        ctx.fill();
        if (typeof star.id === 'string') {
          // The author's own stars wear a faint ring.
          ctx.strokeStyle = '#9fc3ea';
          ctx.lineWidth = 0.8;
          ctx.beginPath();
          ctx.arc(p.x, p.y, dotSize(star.magnitude) + 2.5, 0, 2 * Math.PI);
          ctx.stroke();
        }
      }
      for (const id of [selectedStar, pending]) {
        const p = id !== null ? at.get(id) : null;
        if (!p) continue;
        ctx.strokeStyle = '#ffd27a';
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.arc(p.x, p.y, dotSize(starById(id).magnitude) + 5, 0, 2 * Math.PI);
        ctx.stroke();
      }
      const font = Math.max(12, parseFloat(win.getComputedStyle?.(canvas)?.fontSize) || 12);
      ctx.font = `${font}px sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      const pole = north ? t('North celestial pole') : t('South celestial pole');
      const poleWidth = ctx.measureText(pole).width;
      const poleBox = {x0: g.cx - poleWidth / 2, x1: g.cx + poleWidth / 2, y0: g.cy - 8 - font, y1: g.cy - 8 + 2};
      const magnitudes = new Map(sky.stars.map(star => [star.id, Number(star.magnitude)]));
      const named = [];
      for (const figure of sky.figures) {
        const points = [...new Set(figure.edges.flat())].map(id => [id, at.get(id)]).filter(([, p]) => p);
        if (!points.length) continue;
        const brightest = Math.min(...points.map(([id]) => magnitudes.get(id) ?? 6));
        named.push({
          id: figure.id,
          name: figure.name,
          x: points.reduce((sum, [, p]) => sum + p.x, 0) / points.length,
          y: points.reduce((sum, [, p]) => sum + p.y, 0) / points.length,
          width: ctx.measureText(figure.name).width,
          rank: figure.id === selectedFigure ? -Infinity : brightest,
          keep: figure.id === selectedFigure,
        });
      }
      const bounds = {x0: 0, y0: 0, x1: g.width, y1: g.height};
      for (const label of placeLabels(named, font, bounds, [poleBox])) {
        const chosen = label.id === selectedFigure;
        if (label.leader) {
          ctx.strokeStyle = chosen ? '#ffd27a' : '#94b3c6';
          ctx.globalAlpha = 0.6;
          ctx.lineWidth = 0.7;
          ctx.beginPath();
          ctx.moveTo(label.from.x, label.from.y);
          ctx.lineTo(label.leader.x, label.leader.y);
          ctx.stroke();
          ctx.globalAlpha = 1;
        }
        // A halo of the sky's own ink keeps a name readable over lines and stars.
        ctx.strokeStyle = '#0d1526';
        ctx.lineWidth = 3;
        ctx.lineJoin = 'round';
        ctx.strokeText(label.name, label.x, label.y);
        ctx.fillStyle = chosen ? '#ffd27a' : '#94b3c6';
        ctx.fillText(label.name, label.x, label.y);
      }
      ctx.fillStyle = '#d4dce8';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(pole, g.cx, g.cy - 8);
    }

    /* --- The side panel ------------------------------------------------ */
    function starPanel() {
      const star = starById(selectedStar);
      const holder = node('sky-cons-star');
      if (!holder) return;
      if (!star) {
        holder.innerHTML = `<p class="sky-hint">${escape(t('Choose a star on the chart to move it, change its brightness or delete it.'))}</p>`;
        return;
      }
      const own = Boolean(star.colour);
      holder.innerHTML = `<strong>${escape(starName(star.id))}</strong>
        <div class="sky-fields">
          <label><span>${escape(t('Brightness (magnitude)'))}</span><input id="sky-cons-magnitude" type="number" step="0.001" min="${loaded.limits.magnitude[0]}" max="${loaded.limits.magnitude[1]}" value="${escape(star.magnitude)}"></label>
          <label class="sky-cons-check"><input id="sky-cons-star-own-colour" type="checkbox" ${own ? 'checked' : ''}><span>${escape(t('Own colour'))}</span></label>
          <label><span>${escape(t('Star colour'))}</span><input id="sky-cons-star-colour" type="color" value="${escape(star.colour || '#e3eafa')}" ${own ? '' : 'disabled'}></label>
        </div>
        <p class="sky-hint">${escape(t('Smaller numbers are brighter: 0 is among the brightest, 6 is the faintest seen.'))}</p>
        <button type="button" class="btn btn-ghost btn-sm" id="sky-cons-delete-star">${escape(t('Delete star'))}</button>`;
    }
    function figurePanel() {
      const holder = node('sky-cons-figure-panel');
      if (!holder) return;
      const figure = currentFigure();
      const options = sky.figures.map(row => `<option value="${escape(row.id)}" ${row.id === selectedFigure ? 'selected' : ''}>${escape(row.name)}</option>`).join('');
      let body = `<label class="sky-field"><span>${escape(t('Constellation'))}</span><select id="sky-cons-figure">
          <option value="" ${figure ? '' : 'selected'}>${escape(t('None chosen'))}</option>${options}</select></label>
        <button type="button" class="btn btn-ghost btn-sm" id="sky-cons-new-figure">${escape(t('New constellation'))}</button>`;
      if (figure) {
        const own = Boolean(figure.colour);
        const lines = figure.edges.map((edge, index) => `<li><span>${escape(t('{first} to {second}', {first: starName(edge[0]), second: starName(edge[1])}))}</span>
          <button type="button" class="btn btn-ghost btn-sm" data-sky-cons-line="${index}" aria-label="${escape(t('Delete the line from {first} to {second}', {first: starName(edge[0]), second: starName(edge[1])}))}">${escape(t('Delete'))}</button></li>`).join('');
        body += `<div class="sky-fields">
            <label><span>${escape(t('Name'))}</span><input id="sky-cons-name" type="text" maxlength="80" value="${escape(figure.name)}"></label>
            <label class="sky-cons-check"><input id="sky-cons-own-colour" type="checkbox" ${own ? 'checked' : ''}><span>${escape(t('Own colour'))}</span></label>
            <label><span>${escape(t('Line colour'))}</span><input id="sky-cons-colour" type="color" value="${escape(figure.colour || LINE_INK)}" ${own ? '' : 'disabled'}></label>
          </div>
          <div class="sky-cons-actions">
            ${figure.from !== undefined ? `<button type="button" class="btn btn-ghost btn-sm" id="sky-cons-reset-figure">${escape(t('Reset to generated'))}</button>` : ''}
            <button type="button" class="btn btn-ghost btn-sm" id="sky-cons-delete-figure">${escape(t('Delete constellation'))}</button>
          </div>
          <h4>${escape(t('Lines'))}</h4>
          ${lines ? `<ul class="sky-cons-lines">${lines}</ul>` : `<p class="sky-hint">${escape(t('No lines yet: choose Draw lines, then click one star and another.'))}</p>`}
          ${lorePanel(figure)}`;
      }
      holder.innerHTML = body;
    }
    /* A figure's lore (world/sky_constellations.py clean_lore): its story,
       who tells it, the names the peoples give it (the name each culture's
       tongue made shown faintly), its season and what it belongs to. */
    const SEASON_WORDS = {spring: 'spring', summer: 'summer', autumn: 'autumn', winter: 'winter'};
    function lorePanel(figure) {
      const options = loaded?.lore || {};
      const lore = figure.lore || {};
      const made = options.figures?.[figure.id] || {};
      const cultures = options.cultures || [];
      const pick = (rows, chosen, label) => rows.map(row => `<option value="${escape(row.id)}" ${chosen.includes(row.id) ? 'selected' : ''}>${escape(label(row))}</option>`).join('');
      const madeSeason = made.season ? t('As the sky has it ({season})', {season: t(SEASON_WORDS[made.season])}) : t('As the sky has it');
      const names = cultures.map(culture => `<label><span>${escape(culture.name)}</span>
          <input type="text" maxlength="80" data-sky-cons-culture-name="${escape(culture.id)}" value="${escape(lore.names?.[culture.id] || '')}" placeholder="${escape(made.names?.[culture.id] || '')}"></label>`).join('');
      return `<details class="sky-cons-lore" ${lore.story || lore.culture ? 'open' : ''}><summary>${escape(t('Its lore'))}</summary>
          <label class="sky-field"><span>${escape(t('Its story'))}</span><textarea id="sky-cons-story" rows="5" maxlength="${loaded?.limits?.story ?? 4000}">${escape(lore.story || '')}</textarea></label>
          <div class="sky-fields sky-cons-lore-picks">
            <label><span>${escape(t('Who tells it'))}</span><select id="sky-cons-teller"><option value="">${escape(t('Nobody in particular'))}</option>${pick(cultures, [lore.culture || ''], row => row.name)}</select></label>
            <label><span>${escape(t('Rides highest in'))}</span><select id="sky-cons-season"><option value="">${escape(madeSeason)}</option>${(options.seasons || Object.keys(SEASON_WORDS)).map(key => `<option value="${key}" ${lore.season === key ? 'selected' : ''}>${escape(t(SEASON_WORDS[key] || key))}</option>`).join('')}</select></label>
          </div>
          ${names ? `<h4>${escape(t('Names among the peoples'))}</h4><div class="sky-fields">${names}</div>` : ''}
          ${options.faiths?.length ? `<label class="sky-field"><span>${escape(t('Faiths it belongs to'))}</span><select id="sky-cons-faiths" multiple size="4">${pick(options.faiths, lore.faiths || [], row => row.name)}</select></label>` : ''}
          ${options.events?.length ? `<label class="sky-field"><span>${escape(t('Its part in the Chronicle'))}</span><select id="sky-cons-events" multiple size="4">${pick(options.events, lore.events || [], row => row.title)}</select></label>` : ''}
        </details>`;
    }
    function setLore(figure, key, value) {
      change(() => {
        const lore = {...(figure.lore || {})};
        const empty = Array.isArray(value) ? !value.length : !value;
        if (empty) delete lore[key];
        else lore[key] = value;
        if (Object.keys(lore).length) figure.lore = lore;
        else delete figure.lore;
      });
    }
    function toolbar() {
      for (const button of host.querySelectorAll('[data-sky-cons-tool]')) {
        button.setAttribute('aria-pressed', String(button.dataset.skyConsTool === tool));
      }
      for (const button of host.querySelectorAll('[data-sky-cons-hemisphere]')) {
        button.setAttribute('aria-pressed', String((button.dataset.skyConsHemisphere === 'north') === north));
      }
      node('sky-cons-undo').disabled = !past.length;
      node('sky-cons-redo').disabled = !future.length;
      node('sky-cons-save').disabled = !dirty();
      const hint = {
        move: 'Drag a star to move it. Click a line to choose its constellation.',
        add: 'Click the sky to add a star with the brightness below.',
        lines: 'Click a star, then another, to join them in the chosen constellation. Click a line to delete it.',
      }[tool];
      node('sky-cons-tool-hint').textContent = t(hint);
    }
    /* Before the author has changed anything: what the editor is for and
       where to start. The sky as the world made it is the editor's own
       `generated` copy; any edit, even one undone and saved, is not. */
    function untouched() {
      const made = loaded?.generated;
      return Boolean(made && sky) && JSON.stringify({stars: made.stars, figures: made.figures}) === snapshot();
    }
    function firstPanel() {
      const holder = node('sky-cons-first');
      if (!holder) return;
      const fresh = untouched();
      if (holder.hidden === !fresh && holder.childElementCount === Number(fresh)) return;
      holder.hidden = !fresh;
      holder.innerHTML = fresh ? `<div class="panel-empty"><strong>${escape(t('No constellations edited yet'))}</strong>
          <p>${escape(t('This is the sky the world made. Drag a star to move it, choose Draw lines and click two stars to join them, or choose New constellation to start a figure of your own.'))}</p></div>` : '';
    }
    function render() {
      if (!host || !sky) return;
      toolbar();
      firstPanel();
      starPanel();
      figurePanel();
      draw();
    }

    /* --- Pointer and keys ---------------------------------------------- */
    function local(event) {
      const box = canvas.getBoundingClientRect();
      return {x: event.clientX - box.left, y: event.clientY - box.top};
    }
    function pointerDown(event) {
      if (!sky || event.button > 0) return;
      canvas.focus?.({preventScroll: true});
      const g = geometry();
      const p = local(event);
      const star = starAt(p.x, p.y, g);
      const line = star ? null : lineAt(p.x, p.y, g);
      nudged = null;
      if (tool === 'lines') {
        if (star) {
          if (pending !== null && !sameRef(pending, star.id)) join(pending, star.id);
          pending = sameRef(pending, star.id) ? null : star.id;
          selectedStar = star.id;
        } else if (line) {
          deleteLine(line.figure, line.index);
        } else {
          pending = null;
        }
        render();
        return;
      }
      if (tool === 'add' && !star) {
        if (Math.hypot(p.x - g.cx, p.y - g.cy) > g.radius) return;
        const [ra, dec] = placeAt(p.x, p.y, g);
        addStar(ra, dec);
        return;
      }
      if (star) {
        selectedStar = star.id;
        selectedLine = null;
        drag = {id: star.id, before: snapshot(), moved: false};
        canvas.setPointerCapture?.(event.pointerId);
      } else if (line) {
        selectedFigure = line.figure;
        selectedLine = line;
      } else {
        selectedStar = null;
        selectedLine = null;
      }
      render();
    }
    function pointerMove(event) {
      if (!sky) return;
      pointer = local(event);
      if (drag) {
        const [ra, dec] = placeAt(pointer.x, pointer.y, geometry());
        moveStar(drag.id, ra, dec);
        drag.moved = true;
        draw();
      } else if (pending !== null) {
        draw();
      }
    }
    function pointerUp() {
      if (!drag) return;
      const finished = drag;
      drag = null;
      if (finished.moved && snapshot() !== finished.before) {
        past.push(finished.before);
        if (past.length > (globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT) ?? HISTORY_LIMIT)) past.shift();
        future = [];
        status(t('Star moved'));
      }
      render();
    }
    /* The stars on this hemisphere, brightest first, for [ and ]. */
    function stepStar(by) {
      const g = geometry();
      const shown = sky.stars.filter(star => place(star, g)).sort((a, b) => a.magnitude - b.magnitude);
      if (!shown.length) return;
      const at = shown.findIndex(star => sameRef(star.id, selectedStar));
      const next = shown[((at < 0 ? (by > 0 ? -1 : 0) : at) + by + shown.length) % shown.length];
      selectedStar = next.id;
      selectedLine = null;
      render();
      status(t('{name}, brightness {magnitude}', {name: starName(next.id), magnitude: next.magnitude}));
    }
    function nudge(dx, dy) {
      const star = starById(selectedStar);
      if (!star) return;
      const g = geometry();
      const at = place(star, g);
      if (!at) {
        status(t('This star is on the other half of the sky; show that half to move it.'));
        return;
      }
      const before = snapshot();
      const [ra, dec] = placeAt(at.x + dx, at.y + dy, g);
      moveStar(star.id, ra, dec);
      // Held arrow keys make one step of Undo, not one for every press.
      if (!sameRef(nudged, star.id)) {
        past.push(before);
        if (past.length > (globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT) ?? HISTORY_LIMIT)) past.shift();
        future = [];
        nudged = star.id;
      }
      render();
    }
    function canvasKey(event) {
      if (!sky) return;
      const step = event.shiftKey ? 12 : 2;
      const arrows = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]};
      if (arrows[event.key] && selectedStar !== null) {
        event.preventDefault();
        nudge(...arrows[event.key]);
        return;
      }
      if (event.key === 'Delete' || event.key === 'Backspace') {
        event.preventDefault();
        if (selectedLine) deleteLine(selectedLine.figure, selectedLine.index);
        else deleteStar(selectedStar);
        return;
      }
      if (event.key === ']' || event.key === '[') {
        event.preventDefault();
        stepStar(event.key === ']' ? 1 : -1);
        return;
      }
      if ((event.key === 'Enter' || event.key === ' ') && tool === 'lines' && selectedStar !== null) {
        event.preventDefault();
        if (pending !== null && !sameRef(pending, selectedStar)) {
          join(pending, selectedStar);
          pending = selectedStar;
        } else {
          pending = sameRef(pending, selectedStar) ? null : selectedStar;
        }
        render();
        status(pending !== null ? t('Line from {name}: choose the next star and press Enter', {name: starName(pending)}) : '');
        return;
      }
      if (event.key === 'Escape' && (pending !== null || selectedLine)) {
        // The line being drawn lets go; the window stays open.
        event.preventDefault();
        event.stopPropagation();
        pending = null;
        selectedLine = null;
        render();
      }
    }
    function editorKey(event) {
      const mod = event.metaKey || event.ctrlKey;
      if (!mod || event.target?.matches?.('input[type="text"], input[type="number"]')) return;
      const key = event.key.toLowerCase();
      if (key === 'z' && !event.shiftKey) {
        event.preventDefault();
        undo();
      } else if ((key === 'z' && event.shiftKey) || key === 'y') {
        event.preventDefault();
        redo();
      }
    }

    /* --- The panel's controls ------------------------------------------ */
    function sideChange(event) {
      const target = event.target;
      const star = starById(selectedStar);
      const figure = currentFigure();
      if (target.id === 'sky-cons-magnitude' && star) {
        const [low, high] = loaded.limits.magnitude;
        const value = Number(target.value);
        if (!Number.isFinite(value)) return;
        change(() => { star.magnitude = Math.max(low, Math.min(high, Math.round(value * 100) / 100)); });
        newMagnitude = star.magnitude;
      } else if (target.id === 'sky-cons-star-own-colour' && star) {
        change(() => {
          if (target.checked) star.colour = node('sky-cons-star-colour').value;
          else delete star.colour;
        });
      } else if (target.id === 'sky-cons-star-colour' && star) {
        change(() => { star.colour = target.value; });
      } else if (target.id === 'sky-cons-figure') {
        selectedFigure = target.value || null;
        selectedLine = null;
        render();
      } else if (target.id === 'sky-cons-name' && figure) {
        const name = target.value.trim();
        if (!name) {
          target.value = figure.name;
          status(t('Give a constellation a name of 1 to 80 characters'));
          return;
        }
        change(() => { figure.name = name.slice(0, 80); });
      } else if (target.id === 'sky-cons-own-colour' && figure) {
        change(() => {
          if (target.checked) figure.colour = node('sky-cons-colour').value;
          else delete figure.colour;
        });
      } else if (target.id === 'sky-cons-colour' && figure) {
        change(() => { figure.colour = target.value; });
      } else if (target.id === 'sky-cons-story' && figure) {
        setLore(figure, 'story', target.value.trim());
      } else if (target.id === 'sky-cons-teller' && figure) {
        setLore(figure, 'culture', target.value);
      } else if (target.id === 'sky-cons-season' && figure) {
        setLore(figure, 'season', target.value);
      } else if ((target.id === 'sky-cons-faiths' || target.id === 'sky-cons-events') && figure) {
        setLore(figure, target.id === 'sky-cons-faiths' ? 'faiths' : 'events',
          [...target.selectedOptions].map(option => option.value));
      } else if (target.dataset.skyConsCultureName && figure) {
        const names = {...(figure.lore?.names || {})};
        const name = target.value.trim().slice(0, 80);
        if (name) names[target.dataset.skyConsCultureName] = name;
        else delete names[target.dataset.skyConsCultureName];
        setLore(figure, 'names', Object.keys(names).length ? names : null);
      } else if (target.id === 'sky-cons-new-magnitude') {
        const value = Number(target.value);
        if (Number.isFinite(value)) newMagnitude = Math.max(loaded.limits.magnitude[0], Math.min(loaded.limits.magnitude[1], value));
      }
    }
    function sideClick(event) {
      const button = event.target.closest?.('button');
      if (!button || !sky) return;
      if (button.id === 'sky-cons-delete-star') deleteStar(selectedStar);
      else if (button.id === 'sky-cons-new-figure') {
        change(() => { newFigure(); });
        tool = 'lines';
        render();
        node('sky-cons-name')?.focus();
      } else if (button.id === 'sky-cons-delete-figure') {
        const id = selectedFigure;
        change(() => {
          sky.figures = sky.figures.filter(figure => figure.id !== id);
          selectedFigure = null;
          selectedLine = null;
        });
        status(t('Constellation deleted'));
      } else if (button.id === 'sky-cons-reset-figure') resetFigure(selectedFigure);
      else if (button.dataset.skyConsLine !== undefined) deleteLine(selectedFigure, Number(button.dataset.skyConsLine));
    }

    /* --- Loading and saving -------------------------------------------- */
    function adopt(body) {
      loaded = body;
      sky = {stars: clone(body.stars), figures: clone(body.figures)};
      saved = snapshot();
      if (selectedStar !== null && !starById(selectedStar)) selectedStar = null;
      if (selectedFigure !== null && !figureById(selectedFigure)) selectedFigure = null;
      selectedLine = null;
      pending = null;
      const kept = node('sky-cons-kept');
      if (kept) {
        kept.hidden = !body.kept?.length;
        kept.textContent = body.kept?.length
          ? t('{count} of your stars stand where generated stars used to be; they are yours now.', {count: body.kept.length}) : '';
      }
    }
    async function load() {
      const id = context.worldId?.();
      if (!id) return;
      const token = ++loadVersion;
      worldId = id;
      status(t('Loading…'));
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(id)}/observatory/constellations`);
        const body = await response.json();
        if (token !== loadVersion) return;
        if (!response.ok) throw Error(say(body.i18n?.error, body.error) || t('Could not load the sky'));
        past = [];
        future = [];
        adopt(body);
        handoutCultures();
        render();
        status('');
      } catch (error) {
        if (token === loadVersion) status(error.message);
      }
    }
    async function save() {
      if (!sky || !loaded || !worldId) return;
      const button = node('sky-cons-save');
      button.disabled = true;
      status(t('Saving…'));
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/observatory/constellations`, {
          method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({revision: loaded.revision, sky})});
        const body = await response.json();
        if (!response.ok) throw Error(say(body.i18n?.error, body.error) || t('Could not save the sky'));
        adopt(body);
        render();
        status(t('Saved'));
        context.onSaved?.(body.revision);
      } catch (error) {
        status(error.message);
        toolbar();
      }
    }

    /* --- The handout ---------------------------------------------------- */
    function handoutCultures() {
      const select = node('sky-cons-handout-culture');
      if (!select) return;
      const chosen = select.value;
      select.innerHTML = `<option value="">${escape(t('The names on the sky'))}</option>${(loaded?.lore?.cultures || [])
        .map(row => `<option value="${escape(row.id)}" ${row.id === chosen ? 'selected' : ''}>${escape(row.name)}</option>`).join('')}`;
    }
    /* Both skies with the saved constellations, named as one culture says
       them, and their stories on the back (world/star_chart.py handout). */
    async function handout(format) {
      if (!worldId) return;
      await globalThis.AtlasHelpers?.warnUndrawableScripts?.(worldId, {}, request, doc);
      const lang = globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
      const params = new URLSearchParams({kind: 'handout', format, lang, style: 'print',
        stories: node('sky-cons-handout-stories')?.checked ? '1' : '0'});
      const culture = node('sky-cons-handout-culture')?.value;
      if (culture) params.set('culture', culture);
      status(t('Drawing the star chart…'));
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/star-chart?${params}`);
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw Error(say(body.i18n?.error, body.error) || t('The star chart could not be drawn'));
        }
        const blob = await response.blob();
        const url = win.URL.createObjectURL(blob);
        const link = doc.createElement('a');
        link.href = url;
        link.download = `star-chart-handout.${format}`;
        link.click();
        win.setTimeout(() => win.URL.revokeObjectURL(url), 1000);
        status(t('Star chart downloaded.'));
      } catch (error) {
        status(error.message);
      }
    }

    /* --- Opening and closing ------------------------------------------- */
    function build() {
      host.innerHTML = `<div class="sky-cons-head">
          <h3 id="sky-cons-title">${escape(t('Edit constellations'))}</h3>
          <p class="sky-hint">${escape(t('Your stars and lines are kept with the world, and every star chart and night sky draws them.'))}</p>
        </div>
        <div class="sky-cons-body">
          <div class="sky-cons-stage">
            <div class="sky-cons-tools" role="toolbar" aria-label="${escape(t('Constellation tools'))}">
              <button type="button" class="btn btn-ghost btn-sm" data-sky-cons-tool="move" aria-pressed="true">${escape(t('Move stars'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sky-cons-tool="add" aria-pressed="false">${escape(t('Add star'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sky-cons-tool="lines" aria-pressed="false">${escape(t('Draw lines'))}</button>
              <span class="sky-cons-gap" aria-hidden="true"></span>
              <button type="button" class="btn btn-ghost btn-sm" data-sky-cons-hemisphere="north" aria-pressed="true">${escape(t('Northern sky'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sky-cons-hemisphere="south" aria-pressed="false">${escape(t('Southern sky'))}</button>
              <span class="sky-cons-gap" aria-hidden="true"></span>
              <button type="button" class="btn btn-ghost btn-sm" id="sky-cons-undo" disabled>${escape(t('Undo'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" id="sky-cons-redo" disabled>${escape(t('Redo'))}</button>
            </div>
            <p id="sky-cons-tool-hint" class="sky-hint"></p>
            <div class="sky-cons-chart"><canvas id="sky-cons-canvas" tabindex="0" role="application" aria-label="${escape(t('Star chart for editing constellations'))}" aria-describedby="sky-cons-keys"></canvas></div>
            <p id="sky-cons-keys" class="sky-hint">${escape(t('Keys: [ and ] choose a star, arrow keys move it (Shift for larger steps), Delete removes it or the chosen line, Enter joins stars while drawing lines.'))}</p>
          </div>
          <div class="sky-cons-side">
            <div id="sky-cons-first" hidden></div>
            <section id="sky-cons-star" class="sky-cons-section" aria-label="${escape(t('Chosen star'))}"></section>
            <label class="sky-field"><span>${escape(t('Brightness of new stars (magnitude)'))}</span><input id="sky-cons-new-magnitude" type="number" step="0.001" value="${escape(newMagnitude)}"></label>
            <section id="sky-cons-figure-panel" class="sky-cons-section" aria-label="${escape(t('Constellations'))}"></section>
            <p id="sky-cons-kept" class="side-note" hidden></p>
            <button type="button" class="btn btn-ghost btn-sm" id="sky-cons-reset-all">${escape(t('Reset all to generated'))}</button>
            <section class="sky-cons-section sky-cons-handout" aria-labelledby="sky-cons-handout-title">
              <h4 id="sky-cons-handout-title">${escape(t('Star chart handout'))}</h4>
              <label class="sky-field"><span>${escape(t('Names as they are said by'))}</span><select id="sky-cons-handout-culture"></select></label>
              <label class="sky-cons-check"><input id="sky-cons-handout-stories" type="checkbox" checked><span>${escape(t('Stories on the back'))}</span></label>
              <div class="sky-cons-actions">
                <button type="button" class="btn btn-ghost btn-sm" data-sky-cons-handout="pdf">${escape(t('Handout (PDF)'))}</button>
                <button type="button" class="btn btn-ghost btn-sm" data-sky-cons-handout="png">${escape(t('Handout (PNG)'))}</button>
              </div>
              <p class="sky-hint">${escape(t('The saved sky is drawn; save first to include your changes.'))}</p>
            </section>
          </div>
        </div>
        <div class="sky-cons-foot">
          <p id="sky-cons-status" role="status" aria-live="polite"></p>
          <button type="button" class="btn btn-ghost" id="sky-cons-close">${escape(t('Close editor'))}</button>
          <button type="button" class="btn btn-primary" id="sky-cons-save" disabled>${escape(t('Save constellations'))}</button>
        </div>`;
      canvas = node('sky-cons-canvas');
      listen(canvas, 'pointerdown', pointerDown);
      listen(canvas, 'pointermove', pointerMove);
      listen(canvas, 'pointerup', pointerUp);
      listen(canvas, 'pointercancel', pointerUp);
      listen(canvas, 'pointerleave', () => { pointer = null; if (pending !== null) draw(); });
      listen(canvas, 'keydown', canvasKey);
      listen(host, 'keydown', editorKey);
      listen(host, 'change', sideChange);
      listen(host, 'click', event => {
        const button = event.target.closest?.('button');
        if (!button) return;
        if (button.dataset.skyConsTool) {
          tool = button.dataset.skyConsTool;
          pending = null;
          render();
        } else if (button.dataset.skyConsHemisphere) {
          north = button.dataset.skyConsHemisphere === 'north';
          render();
        } else if (button.id === 'sky-cons-undo') undo();
        else if (button.id === 'sky-cons-redo') redo();
        else if (button.id === 'sky-cons-save') save();
        else if (button.id === 'sky-cons-close') requestClose();
        else if (button.id === 'sky-cons-reset-all') resetAll();
        else if (button.dataset.skyConsHandout) handout(button.dataset.skyConsHandout);
        else sideClick(event);
      });
      if (win.ResizeObserver) {
        resizeObserver = new win.ResizeObserver(() => { if (isOpen()) draw(); });
        resizeObserver.observe(canvas.parentElement);
      }
    }
    function isOpen() {
      return Boolean(host && !host.hidden);
    }
    function open(target) {
      host = target;
      if (!host) return;
      if (!host.dataset.skyConsBuilt) {
        build();
        host.dataset.skyConsBuilt = 'true';
      }
      host.hidden = false;
      closeArmed = false;
      tool = 'move';
      selectedStar = null;
      selectedFigure = null;
      selectedLine = null;
      pending = null;
      loaded = null;
      sky = null;
      load();
      win.requestAnimationFrame?.(() => canvas?.focus?.({preventScroll: true}));
    }
    /* Close, or say first that the edits are not saved: a second Close lets them go. */
    function requestClose() {
      if (dirty() && !closeArmed) {
        closeArmed = true;
        status(t('Your sky edits are not saved. Save them, or press Close editor again to let them go.'));
        return false;
      }
      close();
      return true;
    }
    function close() {
      if (!host) return;
      loadVersion += 1;
      host.hidden = true;
      sky = null;
      loaded = null;
      past = [];
      future = [];
      context.onClose?.();
    }
    function dispose() {
      close();
      resizeObserver?.disconnect();
      resizeObserver = null;
      while (listeners.length) {
        const [target, type, handler, options] = listeners.pop();
        target.removeEventListener(type, handler, options);
      }
      if (host) {
        host.innerHTML = '';
        delete host.dataset.skyConsBuilt;
      }
      host = null;
      canvas = null;
    }
    return Object.freeze({open, close, requestClose, isOpen, dispose, isDirty: dirty});
  }
  return {create, project, unproject, forward, backward, toVector, toRaDec, placeLabels};
}));
