/* CartoVox continent maps: the names on a continent map, drawn as vectors.

   The server places every name of a continent once for all zooms
   (world/continent_labels.py): a zoom range per label, collision-free at
   every zoom it shows at, the same anchor and side across zooms. This
   module asks for the names of the tiles on screen at the label zoom the
   screen is at (GET …/continents/{n}/labels?z=&x=&y=), and draws them:

   * curved names letter by letter along their river, range or valley;
   * spaced capitals for the continent, realms and regions;
   * water names on the water, a cape's beside its point on the sea side;
   * places beside their mark, sized by their class and rank.

   Between two label zooms the map is up to twice the size the names were
   set for. Points and areas keep their pixel size, so they only move apart;
   a curved name is set again along its own line at its own letter widths,
   so it neither stretches nor leaves its line. A tile still loading shows
   its parent's names, minus any that leave before this zoom, so names never
   blink out while the map moves. Glyph widths follow the server's own
   estimate (world/labels.text_advances), so what is drawn stays inside the
   boxes the placement kept clear.

   Loads with the World workspace, not at Library start. */
(function attachAtlasContinentLabels(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentLabels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentLabelsModule() {
  'use strict';
  const TILE_PX = 512;
  const MAX_ZOOM = 24;
  /* world/labels.py ADVANCE_EM and _NARROW: a glyph's advance in ems. */
  const ADVANCE_EM = Object.freeze({ lower: 0.52, upper: 0.68, space: 0.28, narrow: 0.26 });
  const NARROW = new Set("iljtf.,'’-:;!|");
  /* world/labels.py CAPITAL_EM: each capital's and figure's own advance. */
  const CAPITAL_EM = Object.freeze({
    A: 0.71, B: 0.59, C: 0.76, D: 0.81, E: 0.58, F: 0.54, G: 0.80,
    H: 0.81, I: 0.34, J: 0.32, K: 0.66, L: 0.56, M: 0.93, N: 0.84,
    O: 0.84, P: 0.58, Q: 0.84, R: 0.68, S: 0.48, T: 0.62, U: 0.79,
    V: 0.74, W: 0.98, X: 0.66, Y: 0.66, Z: 0.65, 'Æ': 0.90, 'Ø': 0.83,
    'Þ': 0.55, 0: 0.60, 1: 0.34, 2: 0.55, 3: 0.50, 4: 0.58, 5: 0.50,
    6: 0.56, 7: 0.50, 8: 0.55, 9: 0.56,
  });

  /* world/labels._capital_em: an accented capital takes its letter's width. */
  function capitalEm(ch) {
    if (Object.hasOwn(CAPITAL_EM, ch)) return CAPITAL_EM[ch];
    const base = Array.from(ch.normalize('NFD'))[0];
    return Object.hasOwn(CAPITAL_EM, base) ? CAPITAL_EM[base] : ADVANCE_EM.upper;
  }
  /* world/continent_labels.py MARK_PX: a place's mark, px across. */
  const MARK_PX = Object.freeze({ capital: 9, city: 7, town: 5, village: 4, hamlet: 3 });
  const DEFAULT_MARK_PX = 6;
  /* Kinds lettered on the water, in the water's ink. */
  const WATER_KINDS = new Set(['sea', 'bay', 'cove', 'strait', 'sound', 'river', 'tributary', 'lake']);
  const RELIEF_KINDS = new Set(['range', 'spur', 'peak', 'pass', 'plateau', 'valley', 'gorge']);
  const LIFE_KINDS = new Set(['forest', 'desert', 'dune_sea', 'heath', 'moor', 'marsh']);
  /* The drawn looks' inks (map colours, as the lore map's labels), and the
     halo they stand on. The Satellite look reads its own from the theme. */
  const INKS = Object.freeze({
    land: 'rgb(70, 54, 38)', relief: 'rgb(92, 58, 30)', life: 'rgb(42, 78, 40)',
    water: 'rgb(28, 78, 122)', peoples: 'rgb(102, 30, 48)', place: 'rgb(24, 26, 30)',
  });
  const HALO = 'rgba(250, 247, 238, 0.92)';
  const SERIF_CAPS = "Cinzel, Georgia, serif";
  const SERIF_ITALIC = "Newsreader, Georgia, serif";

  function isUpper(ch) {
    return (ch !== ch.toLowerCase() && ch === ch.toUpperCase()) || /\p{Nd}/u.test(ch);
  }

  /* Each glyph's advance (px) at `size` px with `tracking` ems after every
     glyph but the last: world/labels.text_advances, exactly. */
  function textAdvances(text, size, tracking = 0) {
    const chars = Array.from(String(text ?? ''));
    return chars.map((ch, index) => {
      let em;
      if (/\s/u.test(ch)) em = ADVANCE_EM.space;
      else if (NARROW.has(ch)) em = ADVANCE_EM.narrow;
      else if (isUpper(ch)) em = capitalEm(ch);
      else em = ADVANCE_EM.lower;
      const track = index < chars.length - 1 ? tracking : 0;
      return (em + track) * size;
    });
  }

  /* The advances of a straight name whose face is wider than the estimate:
     `measured` is the width it is really drawn at (px), when that is known.
     Without the room, its letters were pushed over one another. */
  function roomFor(advances, measured) {
    const width = advances.reduce((sum, value) => sum + value, 0);
    return width > 0 && measured > width ? advances.map(value => value * measured / width) : advances;
  }

  /* The label zoom a screen scale shows (`scale`: screen px per frame
     cell; `base`: px per cell at zoom 0, the whole frame in one tile). */
  function labelZoom(scale, base) {
    const ratio = Number(scale) / Number(base);
    if (!(ratio > 0) || !Number.isFinite(ratio)) return 0;
    return Math.max(0, Math.min(MAX_ZOOM, Math.floor(Math.log2(ratio) + 1e-9)));
  }

  /* Px per cell at a label zoom (world/continent_labels.cell_px). */
  function cellPx(frame, zoom) {
    return TILE_PX * 2 ** zoom / Math.max(frame.width, frame.height);
  }

  /* The label tiles at `zoom` covering frame cells x0..x1, y0..y1. */
  function tilesAt(frame, zoom, x0, y0, x1, y1) {
    const ppc = cellPx(frame, zoom);
    const columns = Math.max(1, Math.ceil(frame.width * ppc / TILE_PX));
    const rows = Math.max(1, Math.ceil(frame.height * ppc / TILE_PX));
    const span = TILE_PX / ppc;
    const c0 = Math.max(0, Math.floor(x0 / span));
    const c1 = Math.min(columns - 1, Math.floor(x1 / span));
    const r0 = Math.max(0, Math.floor(y0 / span));
    const r1 = Math.min(rows - 1, Math.floor(y1 / span));
    const out = [];
    for (let y = r0; y <= r1; y += 1) {
      for (let x = c0; x <= c1; x += 1) out.push({ zoom, x, y });
    }
    return out;
  }

  /* A curved name set again along the line through its glyphs' centres
     (`points`, screen px, as drawn at a larger scale), at its own advances,
     centred where it was and moved `shift` px along the line: each glyph's
     centre and angle (degrees, screen up positive, as the server gives
     them). */
  function relay(points, advances, shift = 0, extend = false) {
    if (points.length < 2) return points.map(([x, y]) => [x, y, 0]);
    const lengths = [0];
    for (let i = 1; i < points.length; i += 1) {
      lengths.push(lengths[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
    }
    const total = lengths[lengths.length - 1];
    const width = advances.reduce((sum, value) => sum + value, 0);
    // The glyph run's centre on the line: midway between its end glyphs.
    const first = advances[0] / 2;
    const last = advances[advances.length - 1] / 2;
    const span = width - first - last;
    // Moved no further than the line goes: letters past its end were piled
    // on one point there, or not drawn at all ("anatanbo Long Wate").
    const spare = Math.max(0, total - span) / 2;
    const moved = extend ? shift : Math.max(-spare, Math.min(spare, shift));
    let at = total / 2 - span / 2 + moved;
    const out = [];
    let segment = 1;
    for (let i = 0; i < advances.length; i += 1) {
      if (i > 0) at += (advances[i - 1] + advances[i]) / 2;
      const s = Math.max(0, Math.min(total, at));
      while (segment < lengths.length - 1 && lengths[segment] < s) segment += 1;
      const a = points[segment - 1];
      const b = points[segment];
      const piece = lengths[segment] - lengths[segment - 1] || 1;
      const f = ((extend ? at : s) - lengths[segment - 1]) / piece;
      const angle = Math.atan2(-(b[1] - a[1]), b[0] - a[0]) * 180 / Math.PI;
      out.push([a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, angle]);
    }
    return out;
  }

  /* How much of a curved name's own size fits the line through its glyphs'
     centres as drawn (`points`, screen px): 1 when the line holds the run
     from its first glyph's centre to its last at `advances`, less where the
     drawing has shortened the line. */
  const FIT_FLOOR = 0.7;
  function fitOnLine(points, advances) {
    if (points.length < 2 || advances.length < 2) return 1;
    let run = 0;
    for (let i = 1; i < points.length; i += 1) {
      run += Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]);
    }
    const span = advances.reduce((sum, value) => sum + value, 0)
      - advances[0] / 2 - advances[advances.length - 1] / 2;
    return span > 0 ? Math.min(1, run / span) : 1;
  }

  /* A text box round its anchor point; `align` as the server's
     (l/m/r across, t/m/s down). */
  function textBox(cx, cy, width, height, align) {
    const across = align[0];
    const down = align[1];
    const x0 = across === 'l' ? cx : across === 'r' ? cx - width : cx - width / 2;
    const y0 = down === 't' ? cy : down === 's' ? cy - height : cy - height / 2;
    return [x0, y0, x0 + width, y0 + height];
  }

  function overlap(a, b, pad = 0) {
    return !(a[2] + pad <= b[0] || a[0] - pad >= b[2] || a[3] + pad <= b[1] || a[1] - pad >= b[3]);
  }

  /* Where one label is drawn on screen. `view`: the frame, the screen
     scale (px per cell) and `toScreen(cellX, cellY)`. The label carries the
     zoom it was set at (`set_zoom`). Returns the glyphs to draw (each a
     character, its centre and its angle), its boxes (each glyph's, or its
     text's and its mark's) and its mark. */
  function geometry(label, view) {
    const frame = view.frame;
    const ppc = cellPx(frame, label.set_zoom);
    const stretch = view.scale / ppc;
    // Below zoom 0 the whole map is smaller than any zoom set it: the names
    // shrink with it, so they still never touch.
    const shrink = Math.min(1, stretch);
    const style = label.style || {};
    const nameScale = view.nameScale || 1;
    const size = Number(style.size_px || 10) * shrink * nameScale;
    const height = size * 1.25;
    const chars = Array.from(String(label.text || ''));
    // A curved name keeps to the line it was given; a straight one takes the
    // width its own face needs, where the caller can measure it.
    const straight = !(Array.isArray(label.glyphs) && label.glyphs.length);
    const advancesOf = text => {
      const estimated = textAdvances(text, size, Number(style.tracking_em || 0));
      return straight && view.measure ? roomFor(estimated, view.measure(label, text, size)) : estimated;
    };
    const advances = advancesOf(label.text);
    const width = advances.reduce((sum, value) => sum + value, 0);
    // `anchor`: the point on the ground the name keeps its pixels about
    // (its mark's or its place's); a curved name's is its middle.
    const out = { id: label.id, label, size, ppc, boxes: [], glyphs: [], mark: null, anchor: null };
    if (!straight) {
      const points = label.glyphs.map(g => view.toScreen(g[1] * frame.width, g[2] * frame.height));
      // The projection can draw a name's line shorter than the letters set
      // on it (towards a pole or the outline's edge): they crowded on one
      // another, and those past the line's ends were not drawn at all, as
      // "XENB" of Rixenbar (world sweep, 2026-12-11). The name is set
      // smaller to fit its line, and left off below FIT_FLOOR of its size.
      const fit = fitOnLine(points, advances);
      if (fit < FIT_FLOOR) return out;
      const sized = fit < 0.98 ? advances.map(value => value * fit) : advances;
      const glyphSize = fit < 0.98 ? size * fit : size;
      out.size = glyphSize;
      // The server sets a name `variant` of the way along its line's spare
      // length, in pixels at each zoom (world/continent_labels.layout): on
      // the ground its middle moves as the zoom does, by this much from
      // where the zoom it was set at put it, so it never jumps at the next.
      const along = Number.isFinite(label.variant) ? (0.5 - label.variant) * width * (1 - stretch) : 0;
      const placed = stretch > 1.02 || nameScale !== 1 || sized !== advances
        ? relay(points, sized, along * (sized === advances ? 1 : fit), nameScale !== 1)
        : label.glyphs.map((g, i) => [points[i][0], points[i][1], g[3]]);
      placed.forEach(([x, y, angle], i) => {
        const ch = chars[i] ?? '';
        out.glyphs.push({ ch, x, y, angle, advance: sized[i] });
        if (!/\s/u.test(ch)) {
          out.boxes.push([x - glyphSize * 0.45, y - glyphSize * 0.55, x + glyphSize * 0.45, y + glyphSize * 0.55]);
        }
      });
      return out;
    }
    let box;
    if (Array.isArray(label.offset_px)) {
      const [ax, ay] = view.toScreen(label.at[0] * frame.width, label.at[1] * frame.height);
      out.anchor = [ax, ay];
      const align = label.align || 'lm';
      const lines = Array.isArray(label.lines) && label.lines.length > 1 ? label.lines.map(String) : null;
      if (lines) {
        // A long place name on two lines beside its mark, ranged to it
        // (world/continent_labels.line_boxes).
        const rows = lines.map(advancesOf);
        const widths = rows.map(row => row.reduce((sum, value) => sum + value, 0));
        box = textBox(ax + label.offset_px[0] * shrink, ay + label.offset_px[1] * shrink,
          Math.max(...widths), height * lines.length, align);
        lines.forEach((line, index) => {
          const left = align[0] === 'l' ? box[0] : align[0] === 'r' ? box[2] - widths[index]
            : (box[0] + box[2] - widths[index]) / 2;
          const top = box[1] + index * height;
          out.boxes.push([left, top, left + widths[index], top + height]);
          let x = left;
          Array.from(line).forEach((ch, i) => {
            out.glyphs.push({ ch, x: x + rows[index][i] / 2, y: top + height / 2, angle: 0, advance: rows[index][i] });
            x += rows[index][i];
          });
        });
      } else {
        box = textBox(ax + label.offset_px[0] * shrink, ay + label.offset_px[1] * shrink, width, height, align);
      }
      if (label.mark) {
        const mark = (label.kind === 'place' ? MARK_PX[label.class] || DEFAULT_MARK_PX : DEFAULT_MARK_PX) * shrink;
        out.mark = { x: ax, y: ay, size: mark };
        out.boxes.push([ax - mark / 2, ay - mark / 2, ax + mark / 2, ay + mark / 2]);
      }
    } else {
      // An area's or the water's name: slid off its anchor by whole lines,
      // the same pixels at every zoom (`slide_px`), so it never jumps.
      if (Array.isArray(label.slide_px) && Array.isArray(label.at)) {
        const [ax, ay] = view.toScreen(label.at[0] * frame.width, label.at[1] * frame.height);
        out.anchor = [ax, ay];
        box = textBox(ax + label.slide_px[0] * shrink, ay + label.slide_px[1] * shrink, width, height, 'mm');
      } else {
        const px = label.box_px || [];
        const [sx, sy] = view.toScreen(((px[0] + px[2]) / 2) / ppc, ((px[1] + px[3]) / 2) / ppc);
        out.anchor = [sx, sy];
        box = textBox(sx, sy, width, height, 'mm');
      }
    }
    out.textBox = box;
    // A name on two lines has laid its glyphs and its lines' boxes already.
    if (out.glyphs.length) return out;
    out.boxes.unshift(box);
    let x = box[0];
    const y = (box[1] + box[3]) / 2;
    advances.forEach((advance, i) => {
      out.glyphs.push({ ch: chars[i] ?? '', x: x + advance / 2, y, angle: 0, advance });
      x += advance;
    });
    return out;
  }

  /* The scripts whose letters join, stack or reorder, and among them the
     ones read from right to left: drawn letter by letter they are other
     words, or none (world/large_map_draw.py ``shaped``). */
  const JOINED = /[\u0590-\u08ff\u0900-\u109f\u1780-\u18af\ufb1d-\ufdff\ufe70-\ufeff]/;
  const RIGHT_TO_LEFT = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]/;
  const MARK = /\p{M}/u;

  /* A name's glyphs with the letters that must be shaped together as one
     piece in their middle: a whole Arabic or Hebrew line, a Thai or Hindi
     word, an accent with its letter. Any other name comes back as it is. */
  function shapedGlyphs(glyphs) {
    const text = glyphs.map(glyph => glyph.ch).join('');
    if (!JOINED.test(text) && !MARK.test(text)) return glyphs;
    const whole = RIGHT_TO_LEFT.test(text);
    const groups = [];
    for (const glyph of glyphs) {
      const group = groups[groups.length - 1];
      const last = group?.[group.length - 1];
      const line = last && (glyph.angle || last.angle || Math.abs(glyph.y - last.y) < 0.01);
      if (line && (whole || MARK.test(glyph.ch) || (JOINED.test(glyph.ch) && JOINED.test(last.ch)))) group.push(glyph);
      else groups.push([glyph]);
    }
    return groups.map(group => {
      if (group.length === 1) return group[0];
      const first = group[0];
      const last = group[group.length - 1];
      const middle = group[group.length >> 1];
      const straight = group.every(glyph => !glyph.angle);
      return {
        ch: group.map(glyph => glyph.ch).join(''),
        x: straight ? (first.x - first.advance / 2 + last.x + last.advance / 2) / 2 : middle.x,
        y: straight ? first.y : middle.y, angle: middle.angle,
        advance: group.reduce((sum, glyph) => sum + glyph.advance, 0),
      };
    });
  }

  function namePlates(shape) {
    // Follow a curved name in short steps and keep place markers outside the plate.
    const boxes = Array.isArray(shape.label.lines) && shape.label.lines.length > 1
      ? shape.boxes.slice(0, shape.label.lines.length)
      : shape.textBox ? [shape.textBox]
        : shape.glyphs.map(glyph => [glyph.x - glyph.advance / 2, glyph.y - shape.size * 0.58,
          glyph.x + glyph.advance / 2, glyph.y + shape.size * 0.58]);
    return boxes.map(([left, top, right, bottom]) =>
      [left - 1, top - 1, right + 1, bottom + 1]);
  }

  /* The ink, the halo and the face a label is lettered in. */
  function letteringFor(label, look) {
    const style = label.style || {};
    const kind = label.kind;
    const group = kind === 'place' ? 'place'
      : kind === 'realm' || kind === 'division' ? 'peoples'
        : WATER_KINDS.has(kind) ? 'water'
          : RELIEF_KINDS.has(kind) ? 'relief'
            : LIFE_KINDS.has(kind) ? 'life' : 'land';
    const weight = style.bold ? 600 : 500;
    if (look.satellite) {
      return { ink: look.ink, halo: look.halo, family: look.sans, italic: false, weight, group };
    }
    let family = look.sans;
    if (style.upper) family = SERIF_CAPS;
    else if (style.italic) family = SERIF_ITALIC;
    return { ink: INKS[group], halo: HALO, family, italic: Boolean(style.italic), weight, group };
  }

  /* The labels of the tiles on screen, by label zoom: each tile asked for
     once, its parent's names standing in while it loads. */
  function createLayer({ fetchJson, onLoad }) {
    const tiles = new Map();
    let source = null;
    let zooms = null;
    let last = [];

    /* `subject`: a continent's number, or `{ region, level }` for a region
       map's own names (world/region_gazetteer.py). */
    function reset(worldId, subject) {
      tiles.clear();
      zooms = null;
      last = [];
      source = worldId ? { worldId, subject } : null;
    }

    function labelsUrl(asked, zoom, x, y) {
      const world = `/api/worlds/${encodeURIComponent(asked.worldId)}`;
      const subject = asked.subject;
      if (subject && typeof subject === 'object') {
        return `${world}/region-maps/${encodeURIComponent(subject.region)}/labels`
          + `?level=${encodeURIComponent(subject.level || 'standard')}&z=${zoom}&x=${x}&y=${y}`;
      }
      return `${world}/continents/${subject}/labels?z=${zoom}&x=${x}&y=${y}`;
    }

    function entry(zoom, x, y) {
      const key = `${zoom}|${x}|${y}`;
      let row = tiles.get(key);
      if (row) return row;
      row = { labels: null };
      tiles.set(key, row);
      const asked = source;
      const url = labelsUrl(asked, zoom, x, y);
      // A save can temporarily refuse a tile. Keep it pending (and its
      // parent labels visible) until one retry, unless the map has closed.
      const load = retry => fetchJson(url).then(({ ok, status, body }) => {
        if (source !== asked) return;
        if (status === 409 && retry) {
          setTimeout(() => { if (source === asked) load(false); }, 500);
          return;
        }
        if (ok && Array.isArray(body.zooms)) zooms = body.zooms;
        row.labels = ok ? (body.labels || []).map(label => ({ ...label, set_zoom: zoom })) : [];
        onLoad?.();
      }).catch(() => { row.labels = []; });
      load(true);
      return row;
    }

    /* The labels to draw at `zoom` over the cells on screen, and whether
       every tile of that zoom has come in. */
    function gather(frame, zoom, rect) {
      if (!source) return { labels: [], complete: true };
      const shown = new Map();
      let complete = true;
      const deepest = zooms ? zooms[1] : MAX_ZOOM;
      const at = Math.min(zoom, deepest);
      for (const tile of tilesAt(frame, zoom, rect.left, rect.top, rect.right, rect.bottom)) {
        let row = entry(tile.zoom, tile.x, tile.y);
        let depth = zoom;
        let { x, y } = tile;
        if (!row.labels) complete = false;
        // Still loading: its parents' names, those still shown at this zoom.
        while (!row.labels && depth > 0) {
          depth -= 1;
          x >>= 1;
          y >>= 1;
          row = tiles.get(`${depth}|${x}|${y}`) || { labels: null };
        }
        for (const label of row.labels || []) {
          if (depth !== zoom && !(label.min_zoom <= at && at <= label.max_zoom)) continue;
          if (!shown.has(label.id)) shown.set(label.id, label);
        }
      }
      return { labels: [...shown.values()], complete };
    }

    /* Draw the names; `options`: which to show, the look, the label chosen,
       and `collect` to lay them out without drawing them (stamps). */
    function paint(ctx, view, options = {}) {
      last = [];
      if (!source || options.hidden) return { complete: true, zoom: null };
      const zoom = labelZoom(view.scale, view.base);
      const { labels, complete } = gather(view.frame, zoom, view.rect);
      const kept = labels.filter(label => (label.kind === 'place' ? options.places !== false : true));
      // Lowest priority first, so the most important are drawn on top.
      kept.sort((a, b) => (a.priority - b.priority) || String(b.id).localeCompare(String(a.id)));
      const look = options.look || {};
      const styles = globalThis.AtlasMapNameStyle;
      const choice = styles?.style(look.names);
      const nameScale = (choice?.scale ?? 100) / 100;
      for (const label of kept) {
        const shape = geometry(label, { ...view, nameScale });
        if (shape.boxes.every(box => box[2] < -40 || box[0] > view.width + 40 || box[3] < -40 || box[1] > view.height + 40)) continue;
        const baseFace = letteringFor(label, look);
        shape.lettering = choice ? styles.lettering(baseFace, choice) : baseFace;
        shape.outline = choice ? styles.outline(choice) : 1;
        shape.background = choice ? styles.background(choice) : 0;
        shape.chosen = options.chosen === label.id;
        last.push(shape);
      }
      if (nameScale > 1) {
        const accepted = [];
        for (const shape of last.reverse()) {
          if (!accepted.some(other => shape.boxes.some(box => other.boxes.some(hit => overlap(box, hit, 2))))) {
            accepted.push(shape);
          }
        }
        last = accepted.reverse();
      }
      // Names that sit on the frame's edge move into the border margin.
      // The title cartouche is drawn by the map, not by a label.
      if (options.borderNames && view.toScreen && view.frame) {
        const [x0, y0] = view.toScreen(0, 0);
        const [x1, y1] = view.toScreen(view.frame.width, view.frame.height);
        const band = 36;
        for (const shape of last) {
          if (!shape.boxes.length) continue;
          const box = bounds(shape);
          const cx = (box[0] + box[2]) / 2;
          const cy = (box[1] + box[3]) / 2;
          let dx = 0;
          let dy = 0;
          if (cx < x0 + band) dx = (x0 - band) - cx;
          else if (cx > x1 - band) dx = (x1 + band) - cx;
          if (cy < y0 + band) dy = (y0 - band) - cy;
          else if (cy > y1 - band) dy = (y1 + band) - cy;
          if (dx || dy) shiftShape(shape, dx, dy);
        }
      }
      if (!options.collect) {
        for (const shape of last) draw(ctx, shape, shape.lettering, shape.chosen);
      }
      return { complete, zoom };
    }

    function draw(ctx, shape, lettering, chosen) {
      const { label, size } = shape;
      ctx.save();
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.strokeStyle = lettering.halo;
      ctx.fillStyle = lettering.ink;
      if (shape.background) {
        ctx.save();
        ctx.globalAlpha = shape.background;
        ctx.fillStyle = lettering.halo;
        // Fill all steps in one operation so adjoining glyphs share one opacity.
        ctx.beginPath();
        for (const [left, top, right, bottom] of namePlates(shape)) {
          ctx.rect(left, top, right - left, bottom - top);
        }
        ctx.fill();
        ctx.restore();
      }
      if (shape.mark) markPath(ctx, shape.mark, label, lettering);
      const font = `${lettering.italic ? 'italic ' : ''}${lettering.weight} ${size.toFixed(2)}px ${lettering.family}`;
      ctx.font = font;
      // Shrink the face where it runs wider than the estimate the placement
      // kept clear (a wide capital face), so letters stay in their slots.
      const plain = ctx.measureText(String(label.text || '')).width;
      const room = textAdvances(label.text, size, 0).reduce((sum, value) => sum + value, 0);
      if (plain > room * 1.02) ctx.font = `${lettering.italic ? 'italic ' : ''}${lettering.weight} ${(size * room / plain).toFixed(2)}px ${lettering.family}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineWidth = Math.max(2, size * 0.28) * shape.outline;
      for (const pass of (shape.outline ? ['stroke', 'fill'] : ['fill'])) {
        for (const glyph of shapedGlyphs(shape.glyphs)) {
          if (!glyph.ch.trim()) continue;
          if (glyph.angle) {
            ctx.save();
            ctx.translate(glyph.x, glyph.y);
            ctx.rotate(-glyph.angle * Math.PI / 180);
            if (pass === 'stroke') ctx.strokeText(glyph.ch, 0, 0); else ctx.fillText(glyph.ch, 0, 0);
            ctx.restore();
          } else if (pass === 'stroke') ctx.strokeText(glyph.ch, glyph.x, glyph.y);
          else ctx.fillText(glyph.ch, glyph.x, glyph.y);
        }
      }
      if (chosen) {
        const box = bounds(shape);
        ctx.strokeStyle = lettering.ink;
        ctx.lineWidth = 1.5;
        ctx.setLineDash([3, 2]);
        ctx.strokeRect(box[0] - 3, box[1] - 3, box[2] - box[0] + 6, box[3] - box[1] + 6);
      }
      ctx.restore();
    }

    function markPath(ctx, mark, label, lettering) {
      const r = mark.size / 2;
      const { x, y } = mark;
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      const kind = label.kind === 'place' ? label.class : label.kind;
      if (kind === 'peak') {
        ctx.moveTo(x, y - r);
        ctx.lineTo(x + r, y + r * 0.8);
        ctx.lineTo(x - r, y + r * 0.8);
        ctx.closePath();
      } else if (kind === 'pass') {
        ctx.moveTo(x - r, y - r);
        ctx.quadraticCurveTo(x - r * 0.2, y, x - r, y + r);
        ctx.moveTo(x + r, y - r);
        ctx.quadraticCurveTo(x + r * 0.2, y, x + r, y + r);
      } else if (kind === 'fort' || kind === 'ruin' || kind === 'built_island') {
        ctx.rect(x - r, y - r, r * 2, r * 2);
      } else if (kind === 'capital' || kind === 'city' || kind === 'town' || kind === 'island') {
        ctx.arc(x, y, r, 0, Math.PI * 2);
      } else {
        ctx.moveTo(x, y - r);
        ctx.lineTo(x + r, y);
        ctx.lineTo(x, y + r);
        ctx.lineTo(x - r, y);
        ctx.closePath();
      }
      ctx.stroke();
      const hollow = kind === 'pass' || kind === 'ruin';
      if (hollow) {
        ctx.save();
        ctx.strokeStyle = lettering.ink;
        ctx.lineWidth = 1.2;
        ctx.stroke();
        ctx.restore();
      } else {
        ctx.fill();
      }
      if (kind === 'capital') {
        ctx.save();
        ctx.fillStyle = lettering.halo;
        ctx.beginPath();
        ctx.arc(x, y, r * 0.42, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }

    /* The names last laid out, each as a stamp the map can letter once and
       set down at its own size wherever its anchor moves while the map does:
       its box with room for the halo (screen px), its anchor, the pixels a
       cell had at the zoom it was set at (below which it shrinks with the
       map), and how to letter it at those screen pixels. */
    function stamps() {
      return last.map(shape => {
        const box = bounds(shape);
        const pad = shape.size * 0.3 + 6;
        const anchor = shape.anchor || [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2];
        return {
          box: [box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad], anchor, ppc: shape.ppc,
          draw: ctx => draw(ctx, shape, shape.lettering, shape.chosen),
        };
      });
    }

    /* The label under a screen point, the most important first. */
    function hit(px, py, pad = 3) {
      for (let i = last.length - 1; i >= 0; i -= 1) {
        const shape = last[i];
        if (shape.boxes.some(box => px >= box[0] - pad && px <= box[2] + pad && py >= box[1] - pad && py <= box[3] + pad)) {
          return shape.label;
        }
      }
      return null;
    }

    /* What was last drawn: each label's id, kind and boxes (screen px). */
    function drawn() {
      return last.map(shape => ({
        id: shape.id, kind: shape.label.kind, class: shape.label.class,
        feature: shape.label.feature || null, place: shape.label.place || null,
        text: shape.label.text, boxes: shape.boxes.map(box => box.map(v => Math.round(v * 10) / 10)),
      }));
    }

    return Object.freeze({ reset, paint, hit, drawn, gather, stamps });
  }

  function shiftShape(shape, dx, dy) {
    for (const glyph of shape.glyphs) {
      glyph.x += dx;
      glyph.y += dy;
    }
    shape.boxes = shape.boxes.map(box => [box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy]);
    if (shape.mark) {
      shape.mark.x += dx;
      shape.mark.y += dy;
    }
    if (shape.anchor) {
      shape.anchor[0] += dx;
      shape.anchor[1] += dy;
    }
  }

  function bounds(shape) {
    return shape.boxes.reduce((acc, box) => [Math.min(acc[0], box[0]), Math.min(acc[1], box[1]),
      Math.max(acc[2], box[2]), Math.max(acc[3], box[3])], [Infinity, Infinity, -Infinity, -Infinity]);
  }

  return {
    TILE_PX, textAdvances, labelZoom, cellPx, tilesAt, relay, textBox, overlap, geometry,
    letteringFor, createLayer, bounds, namePlates, shapedGlyphs,
  };
}));
