/*
 * CartoVox Travel: the way drawn by hand.
 *
 * In place of a route found between two towns the author draws one on the
 * journey map: a click sets a point, a drag draws freehand, and any point can
 * be dragged after. Nothing snaps. The line is kept in longitude and latitude
 * and read by the server exactly as drawn (world/travel_drawn.py); between two
 * points it is straight on the map's own degrees, the short way round where
 * the map wraps. travel.js owns the map, its zoom and the solving.
 */
(function (root, factory) {
  'use strict';
  const reduce = typeof module !== 'undefined' && module.exports
    ? require('./svg-islands.js').reduce : (...given) => root.AtlasSvgIslands.reduce(...given);
  const api = Object.freeze(factory(reduce));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTravelDraw = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (reduce) {
  'use strict';

  /* Points a line may carry (world/travel_drawn.py MAX_POINTS). */
  const MAX_POINTS = 400;
  /* Screen pixels: a press that moves less is a click; a point this near is
     the one meant; dots shown stand at least so far apart. */
  const CLICK_PX = 4;
  const REACH_PX = 10;
  const APART_PX = 14;
  /* The degrees between a drawn line's points as it is shown, so another
     projection bends it as it bends the ground. */
  const STEP_DEG = 1.5;
  const UNDO_STEPS = 200;

  const short = (step, period) => step - period * Math.round(step / period);

  /** The drawn points with the points between them, and both sides of a seam
      where the line crosses one, as [longitude, latitude]. */
  function linePoints(points, { wraps = true, wrapsY = false } = {}) {
    const out = [];
    points.forEach(([lon, lat], index) => {
      if (!index) { out.push([lon, lat]); return; }
      const [lon0, lat0] = points[index - 1];
      const dx = wraps ? short(lon - lon0, 360) : lon - lon0;
      const dy = wrapsY ? short(lat - lat0, 180) : lat - lat0;
      const stops = new Set();
      const count = Math.max(1, Math.ceil(Math.max(Math.abs(dx), Math.abs(dy)) / STEP_DEG));
      for (let i = 1; i < count; i += 1) stops.add(i / count);
      const seams = [];
      const seam = (from, step, half, across) => {
        const edge = step > 0 ? half : -half;
        const at = step ? (edge - from) / step : 2;
        if (at > 0 && at < 1) { seams.push({ at, across, edge }); stops.add(at); }
      };
      if (wraps) seam(lon0, dx, 180, 'lon');
      if (wrapsY) seam(lat0, dy, 90, 'lat');
      for (const at of [...stops].sort((a, b) => a - b)) {
        const x = lon0 + dx * at;
        const y = lat0 + dy * at;
        const here = seams.filter(row => row.at === at);
        const passed = seams.filter(row => row.at < at);
        const fold = (axis, value, period) => {
          const crossed = passed.find(row => row.across === axis);
          return crossed ? value - Math.sign(crossed.edge) * period : value;
        };
        const point = [fold('lon', x, 360), fold('lat', y, 180)];
        out.push(point);
        for (const row of here) {
          const beyond = out.at(-1).slice();
          beyond[row.across === 'lon' ? 0 : 1] = -row.edge;
          out.push(beyond);
        }
      }
      out.push([lon, lat]);
    });
    return out;
  }

  /** A freehand trail ([x, y, lon, lat], pixels first) thinned to its shape
      and to at most ``room`` points. */
  function thinTrail(trail, room) {
    let tolerance = 1;
    let kept = reduce(trail, tolerance);
    while (kept.length > room && tolerance < 1e5) {
      tolerance *= 1.5;
      kept = reduce(trail, tolerance);
    }
    return kept.slice(0, Math.max(0, room));
  }

  /* ``ctx``: toScreen([lon, lat]) and fromScreen(x, y) between degrees and
     window pixels (null off the map), and changed(what), told of every edit:
     'shape' while the line is being drawn or moved, 'line' once it is. */
  function create(ctx) {
    let points = [];
    let past = [];
    let drawing = false;
    let gesture = null;
    let pointer = null;
    let full = false;

    const remember = (line, finished = false) => {
      past.push({ line, finished });
      if (past.length > UNDO_STEPS) past.shift();
    };
    const near = (a, b, reach) => Boolean(a && b) && Math.hypot(a[0] - b[0], a[1] - b[1]) <= reach;

    /* The points shown as dots: all of a clicked line's, and of a freehand
       one those far enough apart on screen to be taken hold of. */
    function handles() {
      const shown = [];
      points.forEach((point, index) => {
        const at = ctx.toScreen(point);
        if (!at) return;
        const last = index === points.length - 1;
        if (!last && shown.some(row => near(row.at, at, APART_PX))) return;
        while (last && shown.length > 1 && near(shown.at(-1).at, at, APART_PX)) shown.pop();
        shown.push({ index, at });
      });
      return shown;
    }

    function handleAt(x, y) {
      let best = null;
      for (const row of handles()) {
        const away = Math.hypot(row.at[0] - x, row.at[1] - y);
        if (away <= REACH_PX && (!best || away < best.away)) best = { ...row, away };
      }
      return best;
    }

    function down(event) {
      if (event.button !== 0 || event.shiftKey) return false;
      const { clientX: x, clientY: y } = event;
      const held = handleAt(x, y);
      // While the line is drawn a drag from its end draws on from there; any
      // other point, and the end of a finished line, is moved.
      const onEnd = Boolean(held && drawing && held.index === points.length - 1);
      if (held && !onEnd) {
        gesture = { kind: 'move', index: held.index, start: [x, y], before: points.slice(), moved: false };
        return true;
      }
      if (!drawing) return false;
      const at = ctx.fromScreen(x, y);
      gesture = { kind: 'stroke', start: [x, y], before: points.slice(), moved: false, onEnd,
        trail: at ? [[x, y, ...at]] : [] };
      return true;
    }

    function move(event) {
      const { clientX: x, clientY: y } = event;
      pointer = [x, y];
      if (!gesture) {
        if (drawing && points.length) ctx.changed('shape');
        return false;
      }
      if (!gesture.moved && near(gesture.start, [x, y], CLICK_PX - 1)) return true;
      gesture.moved = true;
      const at = ctx.fromScreen(x, y);
      if (!at) return true;
      if (gesture.kind === 'move') {
        points = points.slice();
        points[gesture.index] = at;
      } else if (!gesture.trail.length || !near(gesture.trail.at(-1), [x, y], 1.5)) {
        gesture.trail.push([x, y, ...at]);
      }
      ctx.changed('shape');
      return true;
    }

    /* The first point of a stroke begun on the line's end is that end. */
    function joined(trail) {
      const last = points.length ? ctx.toScreen(points.at(-1)) : null;
      return near(last, trail[0], REACH_PX) ? trail.slice(1) : trail;
    }

    function up(event) {
      const done = gesture;
      gesture = null;
      if (!done) return false;
      if (event?.type === 'pointercancel') {
        points = done.before;
        ctx.changed('shape');
        return true;
      }
      if (done.kind === 'move') {
        if (!done.moved) return true;
        remember(done.before);
        ctx.changed('line');
        return true;
      }
      // A press on the line's end without moving it ends the line, so a
      // double click does.
      if (done.onEnd && !done.moved) {
        finish();
        return true;
      }
      const room = MAX_POINTS - points.length;
      full = room <= 0;
      const trail = done.moved ? joined(done.trail) : done.trail.slice(0, 1);
      const added = (done.moved ? thinTrail(trail, room) : trail.slice(0, Math.max(0, room)))
        .map(row => [row[2], row[3]]);
      if (added.length) {
        remember(done.before);
        points = points.concat(added);
      }
      ctx.changed('line');
      return true;
    }

    function finish() {
      if (points.length < 2) return false;
      drawing = false;
      gesture = null;
      ctx.changed('line');
      return true;
    }

    function begin() { drawing = true; ctx.changed('shape'); }

    function undo() {
      if (!past.length) return false;
      const { finished, line } = past.pop();
      points = line;
      full = false;
      // A finished line cleared by mistake comes back finished.
      if (points.length < 2) drawing = true;
      else if (finished) drawing = false;
      ctx.changed('line');
      return true;
    }

    function clear() {
      if (!points.length) return false;
      remember(points, !drawing);
      points = [];
      full = false;
      drawing = true;
      ctx.changed('line');
      return true;
    }

    /* A line opened from elsewhere (a campaign's journey), or none. */
    function set(line, { finished = true } = {}) {
      points = (line || []).slice(0, MAX_POINTS).map(point => [Number(point[0]), Number(point[1])]);
      past = [];
      gesture = null;
      full = false;
      drawing = !(finished && points.length > 1);
    }

    /* What is on the map just now: the points, the stroke under the pointer
       and, between clicks, where the next point would take the line. */
    function draft() {
      const stroke = gesture?.kind === 'stroke' && gesture.moved
        ? joined(gesture.trail).map(row => [row[2], row[3]]) : [];
      const next = drawing && !gesture && points.length && pointer ? ctx.fromScreen(...pointer) : null;
      return { line: points.concat(stroke), lead: next ? [points.at(-1), next] : null,
        handles: gesture?.kind === 'stroke' && gesture.moved ? [] : handles() };
    }

    return Object.freeze({
      down, move, up, finish, begin, undo, clear, set, draft, handleAt,
      leave: () => { pointer = null; },
      points: () => points.map(point => point.slice()),
      drawing: () => drawing,
      busy: () => Boolean(gesture),
      full: () => full,
      canUndo: () => past.length > 0,
    });
  }

  return { create, linePoints, thinTrail, MAX_POINTS };
}));
