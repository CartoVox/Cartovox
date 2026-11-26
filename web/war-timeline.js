/* The war animator's clock and its picture: where everything in a war
   stands on a day, and one frame of it drawn on a canvas.

   The server reads a war for playing (world/campaign_war.py plan): each
   unit's legs between its dated places, routed along the world's roads and
   sea lanes, with the day each sets out and arrives; the battles with their
   losses; each side's troop strength as the battles take it; and a date for
   every day. This module answers "where, on day d" from that reading --

   * a unit on a leg is the share of the way along its route that the share
     of the leg's travel days gone says, and waits where it arrived;
   * a frontline drawn on several days morphs from one line to the next,
     both resampled to the same number of points along their length;
   * a siege, a supply line, a blockade or a territory change holds from
     its first day until its last;
   * a battle flashes at its place on its day, and the ticker drops by its
     losses --

   and draws it: the map cropped to the war's theatre, the shapes, the
   units as counters with their strength, the battles, the date bar with the
   war's progress, the strength ticker, the legend and a title card. The
   same drawing plays on the panel's stage and is sent frame by frame to the
   export (web/campaign-war.js, world/animation_exports.py), so what plays is
   what is written. */
(function attachWarTimeline(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWarTimeline = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function warTimelineModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say?.(sidecar, english) ?? english;
  const count = value => (globalThis.AtlasFormatting?.localeString
    ?? (number => number.toLocaleString('en')))(Math.round(Number(value) || 0), {}, 'en');

  /* How long a battle's clash plays, in days either side of its day, and how
     long a mark of it stays on the map after. */
  const CLASH_DAYS = 2;
  const SCAR_DAYS = 30;
  /* The share of an export the title card holds, at most this many seconds. */
  const TITLE_SECONDS = 3;
  /* A frontline's lines are compared at this many points at most. */
  const MORPH_POINTS = 120;
  /* The theatre is the war's marks and this much room round them, never
     narrower than this share of the map. */
  const THEATRE_PAD = 0.18;
  const THEATRE_MIN = 0.08;

  // ------------------------------------------------------------ geometry

  /* The shorter way round from one longitude to the next. */
  function unwrap(previous, lon) {
    let value = lon;
    while (value - previous > 180) value -= 360;
    while (value - previous < -180) value += 360;
    return value;
  }

  /* A line's points with their longitudes made continuous across the
     antimeridian, and each point's distance from the first (in degrees of
     arc, the cosine of latitude shrinking the east-west ones). */
  function measured(path) {
    const points = [], lengths = [0];
    for (const [lon, lat] of path || []) {
      const x = points.length ? unwrap(points[points.length - 1][0], Number(lon)) : Number(lon);
      if (points.length) {
        const [px, py] = points[points.length - 1];
        const k = Math.cos((py + Number(lat)) / 2 * Math.PI / 180);
        lengths.push(lengths[lengths.length - 1] + Math.hypot((x - px) * k, Number(lat) - py));
      }
      points.push([x, Number(lat)]);
    }
    return {points, lengths, total: lengths[lengths.length - 1] || 0};
  }

  const wrapLon = lon => ((lon + 180) % 360 + 360) % 360 - 180;

  /* The point `fraction` of the way along a line, by length. */
  function pointAlong(path, fraction) {
    const line = path && path.points ? path : measured(path);
    const {points, lengths, total} = line;
    if (!points.length) return null;
    if (points.length === 1 || total <= 0) return [wrapLon(points[0][0]), points[0][1]];
    const want = Math.max(0, Math.min(1, fraction)) * total;
    let index = 1;
    while (index < lengths.length - 1 && lengths[index] < want) index += 1;
    const span = lengths[index] - lengths[index - 1] || 1;
    const k = (want - lengths[index - 1]) / span;
    const [ax, ay] = points[index - 1], [bx, by] = points[index];
    return [wrapLon(ax + (bx - ax) * k), ay + (by - ay) * k];
  }

  /* The part of a line from its start to `fraction` of its length. */
  function lineUpTo(path, fraction) {
    const line = measured(path);
    const want = Math.max(0, Math.min(1, fraction)) * line.total;
    const out = [];
    for (let index = 0; index < line.points.length; index += 1) {
      if (line.lengths[index] <= want) out.push([wrapLon(line.points[index][0]), line.points[index][1]]);
      else break;
    }
    const end = pointAlong(line, fraction);
    if (end) out.push(end);
    return out;
  }

  /* A line resampled to `n` points evenly along its length. */
  function resample(path, n) {
    const line = measured(path);
    if (!line.points.length) return [];
    const out = [];
    for (let index = 0; index < n; index += 1) out.push(pointAlong(line, n === 1 ? 0 : index / (n - 1)));
    return out;
  }

  // ------------------------------------------------------------ the clock

  /* A unit on a day: where it stands, whether it is on the move and which
     way, and the leg it is on; null before its first dated place. */
  function unitAt(unit, day) {
    const frames = unit?.keyframes || [];
    if (!frames.length || day < frames[0].day) return null;
    const legs = unit.legs || [];
    for (let index = 0; index < legs.length; index += 1) {
      const leg = legs[index];
      if (day < leg.depart_day) {
        return {lon: leg.from.lon, lat: leg.from.lat, moving: false, leg: index, fraction: 0};
      }
      if (day < leg.arrive_day) {
        const span = leg.arrive_day - leg.depart_day;
        const fraction = span > 0 ? (day - leg.depart_day) / span : 1;
        const [lon, lat] = pointAlong(leg.path, fraction);
        return {lon, lat, moving: true, leg: index, fraction};
      }
    }
    const last = frames[frames.length - 1];
    return {lon: last.lon, lat: last.lat, moving: false, leg: legs.length - 1, fraction: 1};
  }

  /* The people a unit has on a day: its strength less every battle's
     losses on it by then. */
  function unitStrength(plan, unit, day) {
    let value = Number(unit.strength) || 0;
    for (const battle of plan?.battles || []) {
      if (battle.day <= day) value -= Number(battle.losses?.[unit.id] || 0);
    }
    return Math.max(0, value);
  }

  /* A frontline's line on a day: the dated line before it moved towards the
     next by the share of the days between them gone; null before the first
     day and after its last. */
  function frontlineAt(shape, day) {
    const versions = shape?.versions || [];
    if (!versions.length || day < versions[0].day) return null;
    if (shape.until_day != null && day > shape.until_day) return null;
    const next = versions.findIndex(version => version.day > day);
    if (next === -1) return versions[versions.length - 1].points.map(point => point.slice());
    const a = versions[next - 1], b = versions[next];
    const k = (day - a.day) / Math.max(1e-9, b.day - a.day);
    const n = Math.min(MORPH_POINTS, Math.max(2, a.points.length, b.points.length) * 4);
    const from = resample(a.points, n), to = resample(b.points, n);
    return from.map(([ax, ay], index) => {
      const [bx, by] = to[index];
      return [wrapLon(ax + (unwrap(ax, bx) - ax) * k), ay + (by - ay) * k];
    });
  }

  /* A shape that holds from one day until another, on a day. */
  function holds(shape, day) {
    return day >= shape.from_day && (shape.until_day == null || day <= shape.until_day);
  }

  /* The days a siege has lasted on a day (its first day is day 1). */
  function siegeDays(shape, day) {
    return Math.max(1, Math.floor(day - shape.from_day) + 1);
  }

  /* How much of a battle's clash shows on a day: 1 at its height, falling
     to 0 two days either side; and whether its mark stays after. */
  function clash(battle, day, days = CLASH_DAYS) {
    const distance = day - battle.day;
    // It flares up over the day before and dies away over `days` after.
    const strength = distance < 0 ? Math.max(0, 1 + distance / CLASH_DAYS) : Math.max(0, 1 - distance / days);
    return {strength, scar: distance > 0 && distance <= Math.max(SCAR_DAYS, days * 2), after: distance >= 0};
  }

  /* How many days either side of a battle its clash plays, so that it shows
     for at least half a second however fast the war is played. */
  function clashDays(daysPerSecond) {
    return Math.max(CLASH_DAYS, Number(daysPerSecond) * 0.5 || 0);
  }

  /* A side's troop strength on a day, from the plan's ticker. */
  function sideStrength(plan, sideId, day) {
    const row = (plan?.ticker || []).find(item => item.side_id === sideId);
    if (!row) return 0;
    let value = row.start;
    for (const step of row.steps) if (step.day <= day) value = step.strength;
    return value;
  }

  /* The date of a day, as the war's dates give it. */
  function dateAt(plan, day, field = 'long') {
    const dates = plan?.dates || [];
    if (!dates.length) return t('Day {day}', {day: Math.floor(day) + 1});
    let row = dates[0];
    for (const item of dates) {
      if (item.day <= day) row = item;
      else break;
    }
    return say(row.i18n?.[field], row[field] ?? row.label);
  }

  /* The day frame `index` of `frames` shows, after `titleFrames` held on
     the first day for the title card. */
  function frameDay(plan, index, frames, titleFrames = 0) {
    const play = Math.max(1, frames - titleFrames);
    const at = Math.max(0, index - titleFrames);
    const share = play === 1 ? 1 : at / (play - 1);
    return plan.start_day + (plan.end_day - plan.start_day) * Math.min(1, share);
  }

  function titleFrameCount(frames, fps, on) {
    if (!on) return 0;
    return Math.min(Math.round(TITLE_SECONDS * fps), Math.floor(frames * 0.2));
  }

  // ------------------------------------------------------------ the view

  /* Every place the war marks, for its theatre. */
  function marks(plan) {
    const out = [];
    for (const unit of plan?.units || []) {
      for (const frame of unit.keyframes || []) out.push([frame.lon, frame.lat]);
      for (const leg of unit.legs || []) out.push(...leg.path);
    }
    for (const shape of plan?.shapes || []) {
      if (shape.kind === 'frontline') shape.versions.forEach(version => out.push(...version.points));
      else if (shape.kind === 'siege') out.push([shape.place.lon, shape.place.lat]);
      else if (shape.kind === 'supply') out.push(...(shape.path || []));
      else out.push(...(shape.points || []));
    }
    for (const battle of plan?.battles || []) out.push([battle.lon, battle.lat]);
    return out;
  }

  /* The part of the 1000 x 500 plate a frame shows: the war's theatre with
     room round it, at the frame's shape, inside the plate; the whole plate
     when `whole` or the war marks nothing yet. `pixel` is the base image's
     width over height in plate units (2 for an ordinary world picture). */
  function theatre(plan, project, aspect, {whole = false, pixel = 1} = {}) {
    const plateAspect = aspect / pixel;
    const fit = (x, y, w, h) => {
      if (w / h < plateAspect) w = h * plateAspect; else h = w / plateAspect;
      if (w > 1000) { w = 1000; h = w / plateAspect; }
      if (h > 500) { h = 500; w = h * plateAspect; }
      return {x: Math.max(0, Math.min(1000 - w, x)), y: Math.max(0, Math.min(500 - h, y)), w, h};
    };
    const points = whole ? [] : marks(plan).map(([lon, lat]) => project(lon, lat)).filter(Boolean);
    if (!points.length) {
      const h = Math.min(500, 1000 / plateAspect), w = h * plateAspect;
      return {x: (1000 - w) / 2, y: (500 - h) / 2, w, h};
    }
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const {x, y} of points) {
      x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
    }
    const pad = Math.max(x1 - x0, y1 - y0) * THEATRE_PAD + 4;
    let w = Math.max(x1 - x0 + 2 * pad, 1000 * THEATRE_MIN), h = Math.max(y1 - y0 + 2 * pad, 500 * THEATRE_MIN);
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    if (w / h < plateAspect) w = h * plateAspect; else h = w / plateAspect;
    return fit(cx - w / 2, cy - h / 2, w, h);
  }

  // ------------------------------------------------------------ drawing

  const INK = '#f4efe3', SHADE = 'rgba(12, 14, 20, 0.72)', PAPER = '#1b1e26';

  function alpha(colour, a) {
    const hex = String(colour || '#888888').replace('#', '');
    const n = parseInt(hex.length === 3 ? hex.split('').map(c => c + c).join('') : hex.slice(0, 6), 16) || 0;
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
  }

  function shortCount(value) {
    const n = Math.round(Number(value) || 0);
    if (n >= 1e6) return t('{count}M', {count: (n / 1e6).toFixed(n >= 1e7 ? 0 : 1)});
    if (n >= 1e4) return t('{count}k', {count: Math.round(n / 1e3)});
    if (n >= 1e3) return t('{count}k', {count: (n / 1e3).toFixed(1)});
    return count(n);
  }

  /* A projector from lon/lat to the frame's pixels through the plate. */
  function pixels(project, crop, width, height) {
    return (lon, lat) => {
      const point = project(lon, lat);
      if (!point) return null;
      return [(point.x - crop.x) / crop.w * width, (point.y - crop.y) / crop.h * height];
    };
  }

  function strokeLine(ctx, at, path) {
    let started = false;
    ctx.beginPath();
    for (const [lon, lat] of path) {
      const p = at(lon, lat);
      if (!p) continue;
      if (started) ctx.lineTo(p[0], p[1]); else { ctx.moveTo(p[0], p[1]); started = true; }
    }
    return started;
  }

  function label(ctx, text, x, y, {size = 16, colour = INK, align = 'center', weight = 600, halo = true} = {}) {
    ctx.font = `${weight} ${size}px "Archivo", "Helvetica Neue", Arial, sans-serif`;
    ctx.textAlign = align;
    ctx.textBaseline = 'middle';
    if (halo) {
      ctx.lineWidth = Math.max(3, size / 4);
      ctx.strokeStyle = SHADE;
      ctx.lineJoin = 'round';
      ctx.strokeText(text, x, y);
    }
    ctx.fillStyle = colour;
    ctx.fillText(text, x, y);
  }

  function arrowHead(ctx, from, to, size, colour) {
    const angle = Math.atan2(to[1] - from[1], to[0] - from[0]);
    ctx.beginPath();
    ctx.moveTo(to[0] + Math.cos(angle) * size, to[1] + Math.sin(angle) * size);
    ctx.lineTo(to[0] + Math.cos(angle + 2.5) * size, to[1] + Math.sin(angle + 2.5) * size);
    ctx.lineTo(to[0] + Math.cos(angle - 2.5) * size, to[1] + Math.sin(angle - 2.5) * size);
    ctx.closePath();
    ctx.fillStyle = colour;
    ctx.fill();
  }

  /* A unit's counter: its side's colour, the NATO crossed box for an army
     or a hull for a fleet, its strength beneath. */
  function counter(ctx, x, y, unit, colour, people, scale) {
    const w = 34 * scale, h = 22 * scale;
    ctx.fillStyle = colour;
    ctx.strokeStyle = INK;
    ctx.lineWidth = 2 * scale;
    ctx.beginPath();
    ctx.rect(x - w / 2, y - h / 2, w, h);
    ctx.fill();
    ctx.stroke();
    ctx.beginPath();
    if (unit.kind === 'fleet') {
      ctx.moveTo(x - w * 0.32, y - h * 0.05);
      ctx.lineTo(x + w * 0.32, y - h * 0.05);
      ctx.lineTo(x + w * 0.2, y + h * 0.28);
      ctx.lineTo(x - w * 0.2, y + h * 0.28);
      ctx.closePath();
      ctx.moveTo(x, y - h * 0.05);
      ctx.lineTo(x, y - h * 0.36);
    } else {
      ctx.moveTo(x - w / 2, y - h / 2); ctx.lineTo(x + w / 2, y + h / 2);
      ctx.moveTo(x + w / 2, y - h / 2); ctx.lineTo(x - w / 2, y + h / 2);
    }
    ctx.stroke();
    label(ctx, shortCount(people), x, y + h / 2 + 11 * scale, {size: 13 * scale});
  }

  function drawTerritory(ctx, at, shape, colour, scale) {
    if (!strokeLine(ctx, at, shape.points)) return;
    ctx.closePath();
    ctx.fillStyle = alpha(colour, 0.34);
    ctx.fill();
    ctx.setLineDash([6 * scale, 4 * scale]);
    ctx.strokeStyle = alpha(colour, 0.95);
    ctx.lineWidth = 2 * scale;
    ctx.stroke();
    ctx.setLineDash([]);
  }

  function drawFrontline(ctx, at, points, colour, scale, shape) {
    if (!strokeLine(ctx, at, points)) return;
    ctx.strokeStyle = SHADE;
    ctx.lineWidth = 7 * scale;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.stroke();
    ctx.strokeStyle = colour;
    ctx.lineWidth = 4 * scale;
    ctx.stroke();
    // Teeth on the line's side, as a front is drawn on a campaign map.
    const drawn = points.map(([lon, lat]) => at(lon, lat)).filter(Boolean);
    ctx.fillStyle = colour;
    for (let index = 1; index < drawn.length; index += 3) {
      const [ax, ay] = drawn[index - 1], [bx, by] = drawn[index];
      const len = Math.hypot(bx - ax, by - ay) || 1;
      const nx = -(by - ay) / len, ny = (bx - ax) / len;
      const mx = (ax + bx) / 2, my = (ay + by) / 2;
      ctx.beginPath();
      ctx.moveTo(mx - (bx - ax) / len * 4 * scale, my - (by - ay) / len * 4 * scale);
      ctx.lineTo(mx + nx * 7 * scale, my + ny * 7 * scale);
      ctx.lineTo(mx + (bx - ax) / len * 4 * scale, my + (by - ay) / len * 4 * scale);
      ctx.fill();
    }
    if (shape.label && drawn.length) {
      const [x, y] = drawn[Math.floor(drawn.length / 2)];
      label(ctx, shape.label, x, y - 16 * scale, {size: 13 * scale, colour});
    }
  }

  function drawSupply(ctx, at, shape, colour, scale, day) {
    if (!strokeLine(ctx, at, shape.path || [])) return;
    ctx.strokeStyle = alpha(colour, 0.9);
    ctx.lineWidth = 2.5 * scale;
    ctx.setLineDash([9 * scale, 7 * scale]);
    // The dashes march toward the front as the days pass.
    ctx.lineDashOffset = -day * 16 * scale;
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.lineDashOffset = 0;
  }

  function drawBlockade(ctx, at, shape, colour, scale) {
    const a = at(...shape.points[0]), b = at(...shape.points[1]);
    if (!a || !b) return;
    const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const bulge = len * 0.3;
    const cx = mx - (b[1] - a[1]) / len * bulge, cy = my + (b[0] - a[0]) / len * bulge;
    ctx.beginPath();
    ctx.moveTo(a[0], a[1]);
    ctx.quadraticCurveTo(cx, cy, b[0], b[1]);
    ctx.strokeStyle = SHADE;
    ctx.lineWidth = 7 * scale;
    ctx.stroke();
    ctx.strokeStyle = colour;
    ctx.lineWidth = 3.5 * scale;
    ctx.setLineDash([3 * scale, 6 * scale]);
    ctx.stroke();
    ctx.setLineDash([]);
    // Ships along the arc.
    for (let k = 0.15; k < 0.9; k += 0.175) {
      const x = (1 - k) * (1 - k) * a[0] + 2 * (1 - k) * k * cx + k * k * b[0];
      const y = (1 - k) * (1 - k) * a[1] + 2 * (1 - k) * k * cy + k * k * b[1];
      ctx.beginPath();
      ctx.moveTo(x - 6 * scale, y - 2 * scale);
      ctx.lineTo(x + 6 * scale, y - 2 * scale);
      ctx.lineTo(x + 3 * scale, y + 3 * scale);
      ctx.lineTo(x - 3 * scale, y + 3 * scale);
      ctx.closePath();
      ctx.fillStyle = colour;
      ctx.fill();
    }
    label(ctx, shape.label || t('Blockade'), cx, cy + 14 * scale, {size: 12 * scale, colour});
  }

  function drawSiege(ctx, at, shape, colour, scale, day) {
    const p = at(shape.place.lon, shape.place.lat);
    if (!p) return;
    const r = 22 * scale;
    ctx.save();
    ctx.translate(p[0], p[1]);
    ctx.rotate(day * 0.35);
    ctx.beginPath();
    ctx.arc(0, 0, r, 0, Math.PI * 2);
    ctx.strokeStyle = SHADE;
    ctx.lineWidth = 7 * scale;
    ctx.stroke();
    ctx.strokeStyle = colour;
    ctx.lineWidth = 4 * scale;
    ctx.setLineDash([7 * scale, 5 * scale]);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.restore();
    const place = shape.place.name || t('the town');
    label(ctx, t('Siege of {place}', {place}), p[0], p[1] - r - 14 * scale, {size: 13 * scale});
    label(ctx, t('Day {day} of the siege', {day: siegeDays(shape, day)}), p[0], p[1] + r + 13 * scale,
      {size: 12 * scale, colour});
  }

  function drawBattle(ctx, at, battle, plan, scale, day, days) {
    const p = at(battle.lon, battle.lat);
    if (!p) return;
    const {strength, scar, after} = clash(battle, day, days);
    if (!strength && !after) return;
    // A battle long past keeps a faint mark where it was fought.
    ctx.save();
    if (!strength && !scar) ctx.globalAlpha = 0.55;
    const sideColour = id => plan.sides.find(side => side.id === id)?.colour || INK;
    if (strength > 0) {
      for (let ring = 0; ring < 3; ring += 1) {
        const phase = ((day - battle.day) * 2 + ring / 3) % 1;
        const radius = (14 + 50 * ((phase + 1) % 1)) * scale;
        ctx.beginPath();
        ctx.arc(p[0], p[1], radius, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(255, 214, 120, ${0.65 * strength * (1 - ((phase + 1) % 1))})`;
        ctx.lineWidth = 3 * scale;
        ctx.stroke();
      }
    }
    // Crossed swords.
    const s = 12 * scale;
    ctx.strokeStyle = INK;
    ctx.lineWidth = 3 * scale;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(p[0] - s, p[1] - s); ctx.lineTo(p[0] + s, p[1] + s);
    ctx.moveTo(p[0] + s, p[1] - s); ctx.lineTo(p[0] - s, p[1] + s);
    ctx.stroke();
    if (strength > 0.15 || scar) {
      const title = say(battle.i18n?.title, battle.title);
      label(ctx, title, p[0], p[1] - 30 * scale, {size: 15 * scale});
      if (after) {
        let y = p[1] + 28 * scale;
        for (const side of battle.sides) {
          if (!side.lost) continue;
          const name = plan.sides.find(row => row.id === side.war_side)?.name || side.name;
          label(ctx, t('{side} loses {count}', {side: name, count: count(side.lost)}), p[0], y,
            {size: 13 * scale, colour: sideColour(side.war_side)});
          y += 17 * scale;
        }
      }
    }
    ctx.restore();
  }

  function drawUnits(ctx, at, plan, scale, day) {
    // Units standing together are set side by side, not on top of each other.
    const taken = [];
    for (const unit of plan.units || []) {
      const where = unitAt(unit, day);
      if (!where) continue;
      const people = unitStrength(plan, unit, day);
      if (!people && unit.strength) continue;
      const colour = plan.sides.find(side => side.id === unit.side_id)?.colour || '#888888';
      const leg = unit.legs?.[where.leg];
      if (where.moving && leg) {
        // The way gone this leg, solid, with the way ahead faint.
        if (strokeLine(ctx, at, leg.path)) {
          ctx.strokeStyle = alpha(colour, 0.3);
          ctx.lineWidth = 3 * scale;
          ctx.setLineDash([4 * scale, 5 * scale]);
          ctx.stroke();
          ctx.setLineDash([]);
        }
        const gone = lineUpTo(leg.path, where.fraction);
        if (strokeLine(ctx, at, gone)) {
          ctx.strokeStyle = SHADE;
          ctx.lineWidth = 9 * scale;
          ctx.lineCap = 'round';
          ctx.lineJoin = 'round';
          ctx.stroke();
          ctx.strokeStyle = colour;
          ctx.lineWidth = 6 * scale;
          ctx.stroke();
          const drawn = gone.map(([lon, lat]) => at(lon, lat)).filter(Boolean);
          if (drawn.length >= 2) arrowHead(ctx, drawn[drawn.length - 2], drawn[drawn.length - 1], 13 * scale, colour);
        }
      }
      const p = at(where.lon, where.lat);
      if (!p) continue;
      let x = p[0];
      const y = p[1] - (where.moving ? 22 * scale : 0);
      while (taken.some(([tx, ty]) => Math.abs(tx - x) < 40 * scale && Math.abs(ty - y) < 30 * scale)) x += 44 * scale;
      taken.push([x, y]);
      counter(ctx, x, y, unit, colour, people, scale);
      label(ctx, unit.name, x, y - 21 * scale, {size: 12 * scale, weight: 500});
    }
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function drawDateBar(ctx, plan, width, height, scale, day) {
    const barH = 64 * scale;
    ctx.fillStyle = SHADE;
    ctx.fillRect(0, height - barH, width, barH);
    label(ctx, dateAt(plan, day), 24 * scale, height - barH / 2 - 6 * scale,
      {size: 24 * scale, align: 'left', weight: 700, halo: false});
    const x0 = width * 0.52, x1 = width - 24 * scale, y = height - barH / 2;
    const span = Math.max(1, plan.end_day - plan.start_day);
    const share = Math.max(0, Math.min(1, (day - plan.start_day) / span));
    ctx.fillStyle = 'rgba(244, 239, 227, 0.25)';
    ctx.fillRect(x0, y - 3 * scale, x1 - x0, 6 * scale);
    ctx.fillStyle = INK;
    ctx.fillRect(x0, y - 3 * scale, (x1 - x0) * share, 6 * scale);
    for (const battle of plan.battles || []) {
      const bx = x0 + (x1 - x0) * Math.max(0, Math.min(1, (battle.day - plan.start_day) / span));
      ctx.beginPath();
      ctx.arc(bx, y, 6 * scale, 0, Math.PI * 2);
      ctx.fillStyle = battle.day <= day ? '#ffd678' : 'rgba(255, 214, 120, 0.45)';
      ctx.fill();
    }
    label(ctx, dateAt(plan, plan.start_day, 'label'), x0, y + 17 * scale, {size: 11 * scale, align: 'left', halo: false});
    label(ctx, dateAt(plan, plan.end_day, 'label'), x1, y + 17 * scale, {size: 11 * scale, align: 'right', halo: false});
    return barH;
  }

  function drawTicker(ctx, plan, width, scale, day) {
    const rows = plan.sides || [];
    if (!rows.length) return;
    const rowH = 30 * scale, w = 300 * scale, x = width - w - 20 * scale, y = 20 * scale;
    ctx.fillStyle = SHADE;
    roundRect(ctx, x, y, w, rowH * rows.length + 34 * scale, 8 * scale);
    ctx.fill();
    label(ctx, t('Troop strength'), x + 14 * scale, y + 17 * scale, {size: 13 * scale, align: 'left', halo: false, weight: 700});
    rows.forEach((side, index) => {
      const ry = y + 34 * scale + index * rowH + rowH / 2;
      ctx.fillStyle = side.colour;
      ctx.fillRect(x + 14 * scale, ry - 8 * scale, 16 * scale, 16 * scale);
      label(ctx, side.name, x + 40 * scale, ry, {size: 15 * scale, align: 'left', halo: false});
      const now = sideStrength(plan, side.id, day);
      // A loss within the last two days shows beside the number.
      const before = sideStrength(plan, side.id, day - 2);
      label(ctx, count(now), x + w - 14 * scale, ry, {size: 16 * scale, align: 'right', weight: 700, halo: false});
      if (before > now) {
        label(ctx, `−${count(before - now)}`, x + w - 110 * scale, ry,
          {size: 12 * scale, align: 'right', colour: '#ff9a8a', halo: false});
      }
    });
  }

  function drawLegend(ctx, plan, height, scale, barH) {
    const kinds = new Set((plan.shapes || []).map(shape => shape.kind));
    const items = [];
    if ((plan.units || []).some(unit => unit.kind === 'army')) items.push(['army', t('Army')]);
    if ((plan.units || []).some(unit => unit.kind === 'fleet')) items.push(['fleet', t('Fleet')]);
    if (kinds.has('frontline')) items.push(['frontline', t('Frontline')]);
    if (kinds.has('supply')) items.push(['supply', t('Supply line')]);
    if (kinds.has('blockade')) items.push(['blockade', t('Blockade')]);
    if (kinds.has('siege')) items.push(['siege', t('Siege')]);
    if (kinds.has('territory')) items.push(['territory', t('Territory')]);
    if ((plan.battles || []).length) items.push(['battle', t('Battle')]);
    if (!items.length) return;
    const rowH = 22 * scale, w = 190 * scale, x = 20 * scale;
    const h = rowH * items.length + 16 * scale, y = height - barH - h - 16 * scale;
    ctx.fillStyle = SHADE;
    roundRect(ctx, x, y, w, h, 8 * scale);
    ctx.fill();
    items.forEach(([kind, text], index) => {
      const cy = y + 8 * scale + rowH * index + rowH / 2, cx = x + 22 * scale;
      ctx.strokeStyle = INK;
      ctx.fillStyle = INK;
      ctx.lineWidth = 2 * scale;
      ctx.beginPath();
      if (kind === 'army' || kind === 'fleet') {
        ctx.rect(cx - 10 * scale, cy - 6 * scale, 20 * scale, 12 * scale);
        if (kind === 'army') {
          ctx.moveTo(cx - 10 * scale, cy - 6 * scale); ctx.lineTo(cx + 10 * scale, cy + 6 * scale);
          ctx.moveTo(cx + 10 * scale, cy - 6 * scale); ctx.lineTo(cx - 10 * scale, cy + 6 * scale);
        } else {
          ctx.moveTo(cx - 6 * scale, cy); ctx.lineTo(cx + 6 * scale, cy);
        }
        ctx.stroke();
      } else if (kind === 'supply' || kind === 'blockade') {
        ctx.setLineDash([4 * scale, 3 * scale]);
        ctx.moveTo(cx - 12 * scale, cy); ctx.lineTo(cx + 12 * scale, cy);
        ctx.stroke();
        ctx.setLineDash([]);
      } else if (kind === 'siege') {
        ctx.arc(cx, cy, 7 * scale, 0, Math.PI * 2);
        ctx.stroke();
      } else if (kind === 'territory') {
        ctx.fillStyle = 'rgba(244, 239, 227, 0.4)';
        ctx.fillRect(cx - 10 * scale, cy - 7 * scale, 20 * scale, 14 * scale);
      } else if (kind === 'battle') {
        ctx.moveTo(cx - 7 * scale, cy - 7 * scale); ctx.lineTo(cx + 7 * scale, cy + 7 * scale);
        ctx.moveTo(cx + 7 * scale, cy - 7 * scale); ctx.lineTo(cx - 7 * scale, cy + 7 * scale);
        ctx.stroke();
      } else {
        ctx.lineWidth = 4 * scale;
        ctx.moveTo(cx - 12 * scale, cy); ctx.lineTo(cx + 12 * scale, cy);
        ctx.stroke();
      }
      label(ctx, text, x + 44 * scale, cy, {size: 13 * scale, align: 'left', halo: false, weight: 500});
    });
  }

  function drawTitleCard(ctx, plan, width, height, scale, fade) {
    ctx.fillStyle = `rgba(12, 14, 20, ${0.62 * fade})`;
    ctx.fillRect(0, 0, width, height);
    ctx.globalAlpha = fade;
    label(ctx, plan.title || '', width / 2, height / 2 - 26 * scale, {size: 56 * scale, weight: 800});
    if (plan.subtitle) label(ctx, plan.subtitle, width / 2, height / 2 + 30 * scale, {size: 24 * scale, weight: 500});
    label(ctx, `${dateAt(plan, plan.start_day)} – ${dateAt(plan, plan.end_day)}`, width / 2, height / 2 + 72 * scale,
      {size: 18 * scale, weight: 500});
    ctx.globalAlpha = 1;
  }

  /* One frame: `image` the campaign map's picture (any drawable), `project`
     lon/lat to the 1000 x 500 plate, `crop` the part of the plate shown.
     `title` from 0 (none) to 1 (the title card fully over the map). */
  function drawFrame(ctx, {plan, day, image, project, crop, width, height, title = 0, overlays = true,
    battleDays = CLASH_DAYS}) {
    // A 720p frame (a GIF) writes its words a little larger than in proportion.
    // The panel's small stage keeps its words legible too.
    const scale = Math.max(height / 1080, Math.min(1, height / 720) * 0.8, 0.42);
    ctx.save();
    ctx.fillStyle = PAPER;
    ctx.fillRect(0, 0, width, height);
    const iw = image?.naturalWidth || image?.width || 0, ih = image?.naturalHeight || image?.height || 0;
    if (iw && ih) {
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(image, crop.x / 1000 * iw, crop.y / 500 * ih, crop.w / 1000 * iw, crop.h / 500 * ih,
        0, 0, width, height);
    }
    const at = pixels(project, crop, width, height);
    for (const shape of plan.shapes || []) {
      const colour = shape.colour || plan.sides.find(side => side.id === shape.side_id)?.colour || INK;
      if (shape.kind === 'territory' && holds(shape, day)) drawTerritory(ctx, at, shape, colour, scale);
    }
    for (const shape of plan.shapes || []) {
      const colour = plan.sides.find(side => side.id === shape.side_id)?.colour || INK;
      if (shape.kind === 'supply' && holds(shape, day)) drawSupply(ctx, at, shape, colour, scale, day);
      else if (shape.kind === 'frontline') {
        const line = frontlineAt(shape, day);
        if (line) drawFrontline(ctx, at, line, colour, scale, shape);
      } else if (shape.kind === 'blockade' && holds(shape, day)) drawBlockade(ctx, at, shape, colour, scale);
      else if (shape.kind === 'siege' && holds(shape, day)) drawSiege(ctx, at, shape, colour, scale, day);
    }
    drawUnits(ctx, at, plan, scale, day);
    for (const battle of plan.battles || []) drawBattle(ctx, at, battle, plan, scale, day, battleDays);
    if (overlays) {
      const barH = drawDateBar(ctx, plan, width, height, scale, day);
      drawTicker(ctx, plan, width, scale, day);
      drawLegend(ctx, plan, height, scale, barH);
    }
    if (title > 0) drawTitleCard(ctx, plan, width, height, scale, Math.min(1, title));
    ctx.restore();
  }

  /* The title card's weight on export frame `index`: full, then fading
     over its last half second into the war. */
  function titleWeight(index, titleFrames, fps) {
    if (index >= titleFrames) return 0;
    const fadeFrames = Math.max(1, Math.round(fps / 2));
    return Math.min(1, (titleFrames - index) / fadeFrames);
  }

  return {measured, pointAlong, lineUpTo, resample, unitAt, unitStrength, frontlineAt, holds, siegeDays,
    clash, clashDays, sideStrength, dateAt, frameDay, titleFrameCount, titleWeight, marks, theatre, drawFrame,
    shortCount, CLASH_DAYS, SCAR_DAYS};
}));
