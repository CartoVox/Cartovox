/* CartoVox: several map files of one world, arranged and combined.

   A map scanned in quarters, or a continent drawn across four sheets, is
   several files of one world. This window lays them on one arrangement
   canvas: files that overlap place themselves (the server matches their
   shared detail, world/import_mosaic.py), and the rest are placed as a grid,
   by the latitude and longitude each one covers, or by hand -- dragged,
   turned and resized, with edges that snap and a nudge for the last pixel.
   "Combine" blends them into one picture that the ordinary import then
   reads, so the coastline check, the interview and "what is this import
   for" all work on it unchanged.

   A placement maps a file's own pixels into the arrangement plane:
     q = R(rotation) . diag(scale, scale * aspect) . p + (x, y)
   or a 3x3 `matrix` where a perspective correction was kept. The maths
   below is plain and exported, so node can check it against the server's.
*/
(function attachAtlasImportMosaic(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportMosaic = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function importMosaicModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

    // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
    const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
    const MAX_SECTIONS = 12;
    const IDENTITY = Object.freeze({ x: 0, y: 0, scale: 1, rotation: 0, aspect: 1 });
    // Colours that tell the files apart on the canvas and in the parts map
    // (world/import_mosaic.py PART_COLOURS, same order).
    const PART_COLOURS = ['#e66101', '#5e3c99', '#1b9e77', '#d95f02', '#7570b3', '#e7298a',
      '#66a61e', '#e6ab02', '#a6761d', '#1f78b4', '#b2df8a', '#fb9a99'];
    const HAND_METHODS = new Set(['hand', 'grid', 'coordinates']);

    /* ---- maths ---------------------------------------------------------- */

    function number(value, fallback) {
      const n = Number(value);
      return Number.isFinite(n) ? n : fallback;
    }

    function normaliseTransform(raw = {}) {
      const out = {
        x: number(raw.x, 0), y: number(raw.y, 0),
        scale: Math.min(1e3, Math.max(1e-3, number(raw.scale, 1))),
        rotation: number(raw.rotation, 0),
        aspect: Math.min(1e2, Math.max(1e-2, number(raw.aspect, 1))),
      };
      if (Array.isArray(raw.matrix) && raw.matrix.length === 3) out.matrix = raw.matrix.map(row => row.slice());
      return out;
    }

    /* The placement as a canvas matrix [a, b, c, d, e, f]:
       x' = a x + c y + e, y' = b x + d y + f. A kept perspective is drawn
       through its affine part; the combined picture uses it whole. */
    function transformMatrix(raw) {
      const t = normaliseTransform(raw);
      if (t.matrix) {
        const m = t.matrix;
        const w = number(m[2][2], 1) || 1;
        return [m[0][0] / w, m[1][0] / w, m[0][1] / w, m[1][1] / w, m[0][2] / w, m[1][2] / w];
      }
      const theta = t.rotation * Math.PI / 180;
      const c = Math.cos(theta);
      const s = Math.sin(theta);
      return [t.scale * c, t.scale * s, -t.scale * t.aspect * s, t.scale * t.aspect * c, t.x, t.y];
    }

    function applyMatrix(m, x, y) {
      return [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];
    }

    function multiply(p, q) {
      return [
        p[0] * q[0] + p[2] * q[1], p[1] * q[0] + p[3] * q[1],
        p[0] * q[2] + p[2] * q[3], p[1] * q[2] + p[3] * q[3],
        p[0] * q[4] + p[2] * q[5] + p[4], p[1] * q[4] + p[3] * q[5] + p[5],
      ];
    }

    function invertMatrix(m) {
      const det = m[0] * m[3] - m[1] * m[2];
      if (!det) return null;
      return [m[3] / det, -m[1] / det, -m[2] / det, m[0] / det,
        (m[2] * m[5] - m[3] * m[4]) / det, (m[1] * m[4] - m[0] * m[5]) / det];
    }

    function sectionCorners(section) {
      const m = transformMatrix(section.transform);
      const w = section.width;
      const h = section.height;
      return [[0, 0], [w, 0], [w, h], [0, h]].map(([x, y]) => applyMatrix(m, x, y));
    }

    function sectionBox(section) {
      const points = sectionCorners(section);
      const xs = points.map(p => p[0]);
      const ys = points.map(p => p[1]);
      return { left: Math.min(...xs), top: Math.min(...ys), right: Math.max(...xs), bottom: Math.max(...ys) };
    }

    function arrangementBounds(sections) {
      const boxes = sections.filter(s => s.width && s.height).map(sectionBox);
      if (!boxes.length) return { left: 0, top: 0, right: 1, bottom: 1 };
      return {
        left: Math.min(...boxes.map(b => b.left)), top: Math.min(...boxes.map(b => b.top)),
        right: Math.max(...boxes.map(b => b.right)), bottom: Math.max(...boxes.map(b => b.bottom)),
      };
    }

    /* Sections edge to edge in a grid, in the order they are listed.
       world/import_mosaic.py grid_arrangement is the same arithmetic. */
    function gridArrangement(sizes, rows, columns, order = 'rows', overlap = 0) {
      rows = Math.max(1, Math.round(number(rows, 1)));
      columns = Math.max(1, Math.round(number(columns, 1)));
      overlap = number(overlap, 0);
      const cells = sizes.map((_size, index) => {
        if (index >= rows * columns) return null;
        return order === 'columns'
          ? [index % rows, Math.floor(index / rows)]
          : [Math.floor(index / columns), index % columns];
      });
      const widths = new Array(columns).fill(0);
      const heights = new Array(rows).fill(0);
      sizes.forEach(([width, height], index) => {
        const cell = cells[index];
        if (!cell) return;
        widths[cell[1]] = Math.max(widths[cell[1]], width);
        heights[cell[0]] = Math.max(heights[cell[0]], height);
      });
      const sum = (list, count) => list.slice(0, count).reduce((a, b) => a + b, 0);
      return cells.map(cell => cell && {
        x: sum(widths, cell[1]) - cell[1] * overlap,
        y: sum(heights, cell[0]) - cell[0] * overlap,
        scale: 1, rotation: 0, aspect: 1,
      });
    }

    function normaliseBounds(raw) {
      if (!raw || typeof raw !== 'object') return null;
      const west = Number(raw.west);
      let east = Number(raw.east);
      const south = Number(raw.south);
      const north = Number(raw.north);
      if (![west, east, south, north].every(Number.isFinite)) return null;
      if (!(south >= -90 && north <= 90 && south < north)) return null;
      if (east <= west) east += 360;
      if (!(east - west > 0 && east - west <= 360)) return null;
      return { west, east, south, north };
    }

    /* Sections placed by the box of latitude and longitude each covers,
       equirectangular at the finest section's pixels per degree.
       world/import_mosaic.py coordinate_arrangement mirrors it. */
    function coordinateArrangement(sizes, bounds) {
      const boxes = bounds.map(normaliseBounds);
      const known = sizes.map((size, i) => [size, boxes[i]]).filter(([, box]) => box);
      if (!known.length) return { transforms: sizes.map(() => null), extent: null };
      const perDegree = Math.max(...known.map(([[w, h], b]) =>
        Math.max(w / (b.east - b.west), h / (b.north - b.south))));
      const west = Math.min(...known.map(([, b]) => b.west));
      const north = Math.max(...known.map(([, b]) => b.north));
      const transforms = sizes.map(([width, height], i) => {
        const box = boxes[i];
        if (!box) return null;
        const scale = (box.east - box.west) * perDegree / Math.max(width, 1);
        const tall = (box.north - box.south) * perDegree / Math.max(height, 1);
        return { x: (box.west - west) * perDegree, y: (north - box.north) * perDegree,
          scale, rotation: 0, aspect: tall / scale };
      });
      return {
        transforms,
        extent: { west, east: Math.max(...known.map(([, b]) => b.east)),
          south: Math.min(...known.map(([, b]) => b.south)), north },
        pixelsPerDegree: perDegree,
      };
    }

    /* Turn or resize a section about its own centre, which stays put. */
    function aboutCentre(section, change) {
      const t = normaliseTransform(section.transform);
      delete t.matrix;
      const before = applyMatrix(transformMatrix(section.transform), section.width / 2, section.height / 2);
      const next = { ...t, ...change(t) };
      const after = applyMatrix(transformMatrix(next), section.width / 2, section.height / 2);
      next.x += before[0] - after[0];
      next.y += before[1] - after[1];
      return next;
    }

    function rotateAbout(section, degrees) {
      return aboutCentre(section, t => ({ rotation: t.rotation + degrees }));
    }

    function scaleAbout(section, factor) {
      return aboutCentre(section, t => ({ scale: Math.min(1e3, Math.max(1e-3, t.scale * factor)) }));
    }

    /* How far to shift a moving box so one of its edges meets another
       section's edge, within `tolerance` plane units, on each axis. */
    function snapToEdges(moving, others, tolerance) {
      let bestX = null;
      let bestY = null;
      for (const other of others) {
        const overlapsY = moving.bottom > other.top - tolerance && moving.top < other.bottom + tolerance;
        const overlapsX = moving.right > other.left - tolerance && moving.left < other.right + tolerance;
        if (overlapsY) {
          for (const [d, at] of [[other.right - moving.left, other.right], [other.left - moving.right, other.left],
            [other.left - moving.left, other.left], [other.right - moving.right, other.right]]) {
            if (Math.abs(d) <= tolerance && (bestX === null || Math.abs(d) < Math.abs(bestX.d))) bestX = { d, at };
          }
        }
        if (overlapsX) {
          for (const [d, at] of [[other.bottom - moving.top, other.bottom], [other.top - moving.bottom, other.top],
            [other.top - moving.top, other.top], [other.bottom - moving.bottom, other.bottom]]) {
            if (Math.abs(d) <= tolerance && (bestY === null || Math.abs(d) < Math.abs(bestY.d))) bestY = { d, at };
          }
        }
      }
      return { dx: bestX ? bestX.d : 0, dy: bestY ? bestY.d : 0,
        snappedX: bestX !== null, snappedY: bestY !== null,
        atX: bestX ? bestX.at : null, atY: bestY ? bestY.at : null };
    }

    function fitView(bounds, width, height, pad = 24) {
      const w = Math.max(bounds.right - bounds.left, 1);
      const h = Math.max(bounds.bottom - bounds.top, 1);
      const scale = Math.max(1e-4, Math.min((width - 2 * pad) / w, (height - 2 * pad) / h));
      return { scale, x: (width - w * scale) / 2 - bounds.left * scale,
        y: (height - h * scale) / 2 - bounds.top * scale };
    }

    function pointInSection(section, x, y) {
      const inverse = invertMatrix(transformMatrix(section.transform));
      if (!inverse) return false;
      const [u, v] = applyMatrix(inverse, x, y);
      return u >= 0 && v >= 0 && u <= section.width && v <= section.height;
    }

    /* ---- the window ----------------------------------------------------- */

    function create(context = {}) {
      const doc = context.document || {};
      const view = context.window || globalThis;
      const fetch = context.fetch || (async () => ({ ok: false, json: async () => ({}) }));
      // Interface text in the reader's language (web/interface-language.js).
      const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const escapeHtml = context.escapeHtml || (value => String(value)
        .replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch]));
      const FileReaderClass = context.FileReader;
      const ImageClass = context.Image || view.Image;
      const maxBytes = () => Number(typeof context.maxSourceBytes === 'function'
        ? context.maxSourceBytes() : context.maxSourceBytes) || 24 * 1024 * 1024;
      const state = {
        open: false, sections: [], selected: -1, view: { scale: 1, x: 0, y: 0 },
        drag: null, snap: true, gaps: 'unknown', blend: 'feather', trim: true,
        pairs: null, summary: '', extent: null, busy: false, nextId: 1,
        guides: [],
      };
      const listeners = [];
      let initialized = false;
      let preparationSequence = 0;
      let preparing = false;
      let openingSequence = 0;
      let rendered = false;
      let frame = null;

      const node = id => doc.getElementById?.(id) || null;
      const modal = () => node('import-mosaic');
      const part = selector => modal()?.querySelector?.(selector) || null;

      function listen(target, name, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler, options);
        listeners.push(() => target.removeEventListener?.(name, handler, options));
      }

      function setStatus(text, tone = '') {
        const status = part('[data-mosaic-status]');
        if (!status) return;
        status.textContent = text;
        status.dataset.tone = tone;
      }

      function render() {
        const root = modal();
        if (!root || rendered) return;
        rendered = true;
        root.innerHTML = `
          <div class="modal-content import-mosaic-content">
            <div class="modal-head">
              <div>
                <span class="eyebrow" data-i18n="Existing map · several files">Existing map · several files</span>
                <h2 id="import-mosaic-title" data-i18n="Combine map sections">Combine map sections</h2>
                <small id="import-mosaic-meta" class="import-work-meta"></small>
              </div>
              <button type="button" class="close-modal" data-mosaic-close data-panel-close aria-label="Close map mosaic" data-i18n-attrs="aria-label">&times;</button>
            </div>
            <div class="import-mosaic-toolbar">
              <button type="button" class="btn btn-primary btn-sm" data-mosaic-auto
                      title="Places each file where it overlaps another" data-i18n="Place automatically" data-i18n-attrs="title">Place automatically</button>
              <details class="import-mosaic-grid" data-mosaic-grid>
                <summary class="btn btn-ghost btn-sm" data-i18n="Arrange as a grid">Arrange as a grid</summary>
                <div class="import-mosaic-grid-body">
                  <label data-i18n="Rows">Rows <input type="number" min="1" max="12" value="2" data-mosaic-grid-rows></label>
                  <label data-i18n="Columns">Columns <input type="number" min="1" max="12" value="2" data-mosaic-grid-columns></label>
                  <label data-i18n="Order">Order <select data-mosaic-grid-order>
                    <option value="rows" data-i18n="Across, then down">Across, then down</option>
                    <option value="columns" data-i18n="Down, then across">Down, then across</option>
                  </select></label>
                  <label title="Pixels each file shares with its neighbour" data-i18n-attrs="title"><span data-i18n="Overlap">Overlap</span> <input type="number" min="0" max="5000" value="0" data-mosaic-grid-overlap> px</label>
                  <button type="button" class="btn btn-ghost btn-sm" data-mosaic-grid-apply data-i18n="Arrange">Arrange</button>
                </div>
              </details>
              <button type="button" class="btn btn-ghost btn-sm" data-mosaic-coordinates disabled data-i18n="Place by latitude and longitude">Place by latitude and longitude</button>
              <label class="import-mosaic-check" data-i18n="Snap edges"><input type="checkbox" data-mosaic-snap checked> Snap edges</label>
              <span class="import-mosaic-zoom" role="group" aria-label="Zoom" data-i18n-attrs="aria-label">
                <button type="button" class="btn btn-ghost btn-sm" data-mosaic-zoom="out" aria-label="Zoom out" data-i18n-attrs="aria-label">&minus;</button>
                <button type="button" class="btn btn-ghost btn-sm" data-mosaic-zoom="fit" data-i18n="Fit">Fit</button>
                <button type="button" class="btn btn-ghost btn-sm" data-mosaic-zoom="in" aria-label="Zoom in" data-i18n-attrs="aria-label">+</button>
              </span>
              <label class="btn btn-ghost btn-sm import-mosaic-add" data-i18n="Add files…">Add files…
                <input type="file" multiple hidden data-mosaic-add
                       accept="image/png,image/jpeg,image/tiff,image/webp,image/bmp,image/gif"></label>
            </div>
            <div class="import-mosaic-body">
              <div class="import-mosaic-stage" data-mosaic-stage>
                <canvas data-mosaic-canvas tabindex="0" aria-label="Arrangement of the map files. Drag a file to move it; arrow keys nudge the selected file." data-i18n-attrs="aria-label"></canvas>
                <p class="import-mosaic-hint" data-i18n="Round handle turns · corner resizes · arrows nudge">Round handle turns · corner resizes · arrows nudge</p>
              </div>
              <aside class="import-mosaic-side">
                <p class="import-mosaic-status" data-mosaic-status role="status" aria-live="polite"></p>
                <ol class="import-mosaic-pairs" data-mosaic-pairs aria-label="Which files overlap" data-i18n-attrs="aria-label"></ol>
                <ul class="import-mosaic-list" data-mosaic-list aria-label="Map files" data-i18n-attrs="aria-label"></ul>
                <div class="import-mosaic-fields">
                  <button type="button" class="btn btn-ghost btn-sm" data-mosaic-stack="-1" data-i18n="Move file up">Move file up</button>
                  <button type="button" class="btn btn-ghost btn-sm" data-mosaic-stack="1" data-i18n="Move file down">Move file down</button>
                </div>
                <div class="import-mosaic-fine" data-mosaic-fine></div>
              </aside>
            </div>
            <div class="modal-foot import-mosaic-foot">
              <fieldset class="import-mosaic-choice">
                <legend data-i18n="Where no file reaches">Where no file reaches</legend>
                <label data-i18n="Generated with the world around it"><input type="radio" name="mosaic-gaps" value="unknown" checked data-mosaic-gaps>
                  Generated with the world around it</label>
                <label data-i18n="Sea"><input type="radio" name="mosaic-gaps" value="sea" data-mosaic-gaps> Sea</label>
              </fieldset>
              <fieldset class="import-mosaic-choice">
                <legend data-i18n="Where files overlap">Where files overlap</legend>
                <label data-i18n="Blend smoothly"><input type="radio" name="mosaic-blend" value="feather" checked data-mosaic-blend> Blend smoothly</label>
                <label data-i18n="Use list order (top file in front)"><input type="radio" name="mosaic-blend" value="stack" data-mosaic-blend> Use list order (top file in front)</label>
                <label data-i18n="Keep the sharper file"><input type="radio" name="mosaic-blend" value="best" data-mosaic-blend> Keep the sharper file</label>
              </fieldset>
              <label class="import-mosaic-check" data-i18n="Ignore margins and the table around paper"
                     title="A scan's plain black or white border, and the table or cloth around a photographed sheet of paper, become no part of the map" data-i18n-attrs="title">
                <input type="checkbox" data-mosaic-trim checked> Ignore margins and the table around paper</label>
              <span class="import-mosaic-foot-actions">
                <button type="button" class="btn btn-ghost" data-mosaic-cancel data-i18n="Cancel">Cancel</button>
                <button type="button" class="btn btn-primary" data-mosaic-build data-i18n="Combine and read the coastline">Combine and read the coastline</button>
              </span>
            </div>
          </div>`;
      }

      /* ---- sections ----------------------------------------------------- */

      function uploadStreamApi() {
        return context.uploadStream || globalThis.AtlasUploadStream || null;
      }

      function readFile(file) {
        return new Promise((resolve, reject) => {
          if (!FileReaderClass) { reject(new Error(uiText('The browser could not read that file'))); return; }
          const reader = new FileReaderClass();
          reader.onload = () => resolve(String(reader.result || ''));
          reader.onerror = () => reject(new Error(uiText('Could not read {name}', { name: file.name })));
          reader.readAsDataURL(file);
        });
      }

      function loadImage(src) {
        return new Promise(resolve => {
          if (!ImageClass) { resolve(null); return; }
          const image = new ImageClass();
          image.onload = () => resolve(image);
          image.onerror = () => resolve(null);
          image.src = src;
        });
      }

      function sectionRef(entry) {
        if (entry?.upload_id) return { name: entry.name, upload_id: entry.upload_id };
        return { name: entry.name, data_url: entry.data_url };
      }

      async function makeSection(entry) {
        const prepared = await post({ step: 'prepare', sections: [sectionRef(entry)] });
        const preview = prepared.sections?.[0];
        const fallbackSrc = entry.url || (entry.upload_id ? `/api/uploads/${encodeURIComponent(entry.upload_id)}/file` : entry.data_url);
        const image = await loadImage(preview?.preview_data_url || fallbackSrc);
        const width = number(preview?.width, 0) || image?.naturalWidth || 0;
        const height = number(preview?.height, 0) || image?.naturalHeight || 0;
        if (!image || !width || !height) throw new Error(uiText('{name} is not a picture this window can show', { name: entry.name }));
        return {
          id: state.nextId++, name: String(entry.name || 'section.png'),
          size: number(entry.size, (entry.data_url || '').length),
          ...(entry.upload_id ? { upload_id: entry.upload_id, url: entry.url || `/api/uploads/${encodeURIComponent(entry.upload_id)}/file` } : {}),
          ...(entry.data_url ? { data_url: entry.data_url } : {}),
          image, width, height, paper_sheet: preview?.paper_sheet || null,
          transform: normaliseTransform(entry.transform || IDENTITY),
          include: entry.include !== false, opacity: number(entry.opacity, 1),
          method: entry.placed_by || entry.method || 'new',
          bounds: normaliseBounds(entry.bounds) ? { ...entry.bounds } : null,
        };
      }

      /* New files sit to the right of everything already arranged. */
      function placeToTheRight(section) {
        const others = state.sections.filter(s => s !== section);
        if (!others.length) return;
        const box = arrangementBounds(others);
        const gap = 0.04 * Math.max(box.right - box.left, 1);
        section.transform = { ...IDENTITY, x: box.right + gap, y: box.top };
      }

      async function addFiles(files) {
        const opening = openingSequence;
        const list = Array.from(files || []).filter(Boolean);
        if (!list.length) return 0;
        const room = MAX_SECTIONS - state.sections.length;
        if (room <= 0) { setStatus(uiText('Combine at most {count} files at once.', { count: MAX_SECTIONS }), 'warn'); return 0; }
        const taking = list.slice(0, room);
        const total = state.sections.reduce((sum, s) => sum + s.size, 0)
          + taking.reduce((sum, f) => sum + (f.size || 0), 0);
        if (total > maxBytes()) {
          setStatus(uiText('Those files together are larger than the {size} MB an import can hold.', { size: Math.round(maxBytes() / 1048576) }), 'warn');
          return 0;
        }
        setStatus(taking.length === 1 ? uiText('Reading 1 file…') : uiText('Reading {count} files…', { count: taking.length }));
        const uploader = uploadStreamApi();
        let added = 0;
        for (const file of taking) {
          try {
            let entry;
            if (uploader?.uploadFile && typeof file.slice === 'function' && Number(file.size) > 0) {
              const uploaded = await uploader.uploadFile(file, {
                fetch,
                purpose: 'import_mosaic',
                onProgress: info => {
                  if (opening === openingSequence && state.open) setStatus(info.text);
                },
              });
              entry = { name: file.name, size: file.size, upload_id: uploaded.upload_id, url: uploaded.url };
            } else {
              const dataUrl = await readFile(file);
              entry = { name: file.name, size: file.size, data_url: dataUrl };
            }
            const section = await makeSection(entry);
            if (opening !== openingSequence || !state.open) return added;
            state.sections.push(section);
            placeToTheRight(section);
            added += 1;
          } catch (error) {
            if (opening !== openingSequence || !state.open) return added;
            setStatus(error.message || uiText('Could not read {name}', { name: file.name }), 'warn');
          }
        }
        if (list.length > room) setStatus(uiText('Only the first {count} files were added.', { count: MAX_SECTIONS }), 'warn');
        if (state.selected < 0 && state.sections.length) state.selected = 0;
        state.pairs = null;
        refresh({ fit: true });
        return added;
      }

      function payloadSections(withTransforms) {
        return state.sections.map(section => ({
          ...sectionRef(section),
          ...(withTransforms ? {
            transform: section.transform, include: section.include,
            ...(section.bounds ? { bounds: section.bounds } : {}),
          } : {}),
        }));
      }

      async function refreshPreparedSections(trim = state.trim) {
        state.trim = trim; state.pairs = null;
        const sequence = ++preparationSequence;
        preparing = true;
        syncStackControls();
        const sections = [...state.sections];
        const current = () => state.open && sequence === preparationSequence
          && state.trim === trim && sections.length === state.sections.length
          && sections.every((section, index) => state.sections[index]?.id === section.id);
        try {
          const prepared = await post({ step: 'prepare', sections: payloadSections(false) });
          if (!current()) return false;
          const images = await Promise.all(sections.map(async (section, index) => {
            const preview = prepared.sections?.[index];
            return preview ? loadImage(preview.preview_data_url) : section.image;
          }));
          if (!current()) return false;
          sections.forEach((section, index) => {
            section.image = images[index];
            section.paper_sheet = prepared.sections?.[index]?.paper_sheet || null;
          });
          refresh();
          return true;
        } catch (error) {
          if (current()) setStatus(error.message, 'warn');
          return false;
        } finally {
          if (sequence === preparationSequence) { preparing = false; syncStackControls(); }
        }
      }

      async function post(body) {
        const response = await fetch('/api/import-workshop/mosaic', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...body, trim_margins: state.trim }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || uiText('The server could not combine these files'));
        return data;
      }

      function setBusy(busy) {
        state.busy = busy;
        modal()?.setAttribute?.('aria-busy', busy ? 'true' : 'false');
        for (const selector of ['[data-mosaic-auto]', '[data-mosaic-build]', '[data-mosaic-grid-apply]']) {
          const control = part(selector);
          if (control) control.disabled = busy || !state.sections.length;
        }
        syncStackControls();
        syncCoordinates();
      }

      /* ---- automatic placement ------------------------------------------ */

      async function autoPlace() {
        if (state.busy || state.sections.length < 2) {
          if (state.sections.length < 2) setStatus(uiText('Add at least two files to place them against each other.'));
          return false;
        }
        setBusy(true);
        setStatus(uiText('Looking for where the files overlap…'));
        try {
          const data = await post({ step: 'match', sections: payloadSections(false) });
          applyMatch(data);
          return true;
        } catch (error) {
          setStatus(error.message, 'warn');
          return false;
        } finally {
          setBusy(false);
        }
      }

      function applyMatch(data) {
        const placements = Array.isArray(data.placements) ? data.placements : [];
        placements.forEach((placement, index) => {
          const section = state.sections[index];
          if (!section) return;
          if (placement.placed) {
            section.transform = normaliseTransform(placement.transform);
            section.method = placement.method || 'matched';
            section.perspective = placement.perspective || null;
          } else if (!HAND_METHODS.has(section.method)) {
            // Set out beside the placed ones, for the author to place.
            section.transform = normaliseTransform(placement.transform);
            section.method = 'unmatched';
          }
        });
        state.pairs = Array.isArray(data.pairs) ? data.pairs : [];
        state.summary = data.summary || '';
        state.extent = null;
        setStatus(state.summary, placements.every(p => p.placed) ? 'ok' : 'warn');
        refresh({ fit: true });
      }

      /* ---- arrangements by name ----------------------------------------- */

      function arrangeGrid() {
        if (!state.sections.length) return false;
        const rows = part('[data-mosaic-grid-rows]')?.value;
        const columns = part('[data-mosaic-grid-columns]')?.value;
        const order = part('[data-mosaic-grid-order]')?.value || 'rows';
        const overlap = part('[data-mosaic-grid-overlap]')?.value;
        const placed = gridArrangement(state.sections.map(s => [s.width, s.height]), rows, columns, order, overlap);
        let count = 0;
        placed.forEach((transform, index) => {
          if (!transform) return;
          state.sections[index].transform = transform;
          state.sections[index].method = 'grid';
          count += 1;
        });
        state.extent = null;
        const left = state.sections.length - count;
        const arranged = left
          ? (count === 1 ? uiText('Arranged 1 file as a grid; {left} did not fit in it and stay where they were.', { left })
            : uiText('Arranged {count} files as a grid; {left} did not fit in it and stay where they were.', { count, left }))
          : (count === 1 ? uiText('Arranged 1 file as a grid.') : uiText('Arranged {count} files as a grid.', { count }));
        setStatus(arranged, left ? 'warn' : 'ok');
        refresh({ fit: true });
        return true;
      }

      function syncCoordinates() {
        const control = part('[data-mosaic-coordinates]');
        if (control) control.disabled = state.busy || !state.sections.some(s => normaliseBounds(s.bounds));
      }

      function arrangeByCoordinates() {
        const placed = coordinateArrangement(state.sections.map(s => [s.width, s.height]),
          state.sections.map(s => s.bounds));
        let count = 0;
        placed.transforms.forEach((transform, index) => {
          if (!transform) return;
          state.sections[index].transform = transform;
          state.sections[index].method = 'coordinates';
          count += 1;
        });
        if (!count) {
          setStatus(uiText('Give at least one file its west, east, south and north edges first.'), 'warn');
          return false;
        }
        state.extent = placed.extent;
        const e = placed.extent;
        const edges = { count, west: decimalText(unsignedZero(e.west.toFixed(1))), east: decimalText(unsignedZero(e.east.toFixed(1))), south: decimalText(unsignedZero(e.south.toFixed(1))), north: decimalText(unsignedZero(e.north.toFixed(1))) };
        setStatus(count === 1
          ? uiText('Placed 1 file by latitude and longitude: {west}° to {east}° east, {south}° to {north}° north.', edges)
          : uiText('Placed {count} files by latitude and longitude: {west}° to {east}° east, {south}° to {north}° north.', edges), 'ok');
        refresh({ fit: true });
        return true;
      }

      /* ---- the canvas ---------------------------------------------------- */

      function canvas() { return part('[data-mosaic-canvas]'); }

      function resizeCanvas() {
        const surface = canvas();
        const stage = part('[data-mosaic-stage]');
        if (!surface || !stage) return null;
        const ratio = view.devicePixelRatio || 1;
        const width = Math.max(200, stage.clientWidth || 800);
        const height = Math.max(160, stage.clientHeight || 500);
        if (surface.width !== Math.round(width * ratio) || surface.height !== Math.round(height * ratio)) {
          surface.width = Math.round(width * ratio);
          surface.height = Math.round(height * ratio);
          surface.style.width = `${width}px`;
          surface.style.height = `${height}px`;
        }
        return { width, height, ratio };
      }

      function fit() {
        const size = resizeCanvas();
        if (!size) return;
        state.view = fitView(arrangementBounds(state.sections), size.width, size.height, 32);
      }

      function viewMatrix() {
        return [state.view.scale, 0, 0, state.view.scale, state.view.x, state.view.y];
      }

      function screenPoint(event) {
        const rect = canvas()?.getBoundingClientRect?.() || { left: 0, top: 0 };
        return [event.clientX - rect.left, event.clientY - rect.top];
      }

      function planePoint(screen) {
        return [(screen[0] - state.view.x) / state.view.scale, (screen[1] - state.view.y) / state.view.scale];
      }

      function handles(section) {
        const m = multiply(viewMatrix(), transformMatrix(section.transform));
        const points = [[0, 0], [section.width, 0], [section.width, section.height], [0, section.height]]
          .map(([x, y]) => applyMatrix(m, x, y));
        const topMid = applyMatrix(m, section.width / 2, 0);
        const centre = applyMatrix(m, section.width / 2, section.height / 2);
        const away = [topMid[0] - centre[0], topMid[1] - centre[1]];
        const length = Math.hypot(...away) || 1;
        const rotate = [topMid[0] + away[0] / length * 28, topMid[1] + away[1] / length * 28];
        return { corners: points, rotate, topMid, centre };
      }

      function draw() {
        const stamp = node('import-mosaic-meta');
        if (stamp && state.view) stamp.textContent = [state.sections[state.selected]?.name || state.sections[0]?.name,
          Math.round(state.view.scale * 100) + '%', uiText('Changes not saved yet')].filter(Boolean).join(' · ');
        frame = null;
        const surface = canvas();
        const size = resizeCanvas();
        if (!surface || !size || !surface.getContext) return;
        const ctx = surface.getContext('2d');
        if (!ctx) return;
        ctx.setTransform(size.ratio, 0, 0, size.ratio, 0, 0);
        ctx.clearRect(0, 0, size.width, size.height);
        const drawn = state.sections.map((section, index) => ({ section, index }))
          .filter(({ section }) => section.include);
        // Manual stacks use the same top-first list as the compositor.
        if (state.blend === 'stack') drawn.reverse();
        else drawn.sort((a, b) => (a.index === state.selected) - (b.index === state.selected));
        for (const { section } of drawn) {
          const m = multiply(viewMatrix(), transformMatrix(section.transform));
          ctx.save();
          ctx.setTransform(size.ratio * m[0], size.ratio * m[1], size.ratio * m[2], size.ratio * m[3],
            size.ratio * m[4], size.ratio * m[5]);
          ctx.globalAlpha = Math.min(1, Math.max(0.05, section.opacity));
          ctx.imageSmoothingQuality = 'high';
          if (section.image) ctx.drawImage(section.image, 0, 0, section.width, section.height);
          ctx.restore();
        }
        ctx.setTransform(size.ratio, 0, 0, size.ratio, 0, 0);
        state.sections.forEach((section, index) => {
          if (!section.include) return;
          const { corners, rotate, topMid, centre } = handles(section);
          const colour = PART_COLOURS[index % PART_COLOURS.length];
          const selected = index === state.selected;
          ctx.beginPath();
          corners.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
          ctx.closePath();
          ctx.lineWidth = selected ? 2.5 : 1.5;
          ctx.strokeStyle = colour;
          ctx.setLineDash(section.method === 'unmatched' || section.method === 'new' ? [7, 5] : []);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.font = '600 13px system-ui, sans-serif';
          const label = `${index + 1}`;
          ctx.fillStyle = 'rgba(12, 18, 28, .78)';
          ctx.beginPath();
          ctx.arc(centre[0], centre[1], 13, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = colour;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(label, centre[0], centre[1] + 0.5);
          if (!selected) return;
          ctx.strokeStyle = colour;
          ctx.beginPath();
          ctx.moveTo(topMid[0], topMid[1]);
          ctx.lineTo(rotate[0], rotate[1]);
          ctx.stroke();
          ctx.fillStyle = '#fff';
          for (const [x, y] of [...corners, rotate]) {
            ctx.beginPath();
            if (x === rotate[0] && y === rotate[1]) ctx.arc(x, y, 6, 0, Math.PI * 2);
            else ctx.rect(x - 5, y - 5, 10, 10);
            ctx.fill();
            ctx.stroke();
          }
        });
        // Where an edge snapped, for as long as the drag lasts.
        if (state.guides.length) {
          ctx.strokeStyle = '#ffd166';
          ctx.setLineDash([4, 4]);
          ctx.lineWidth = 1;
          for (const guide of state.guides) {
            ctx.beginPath();
            if (guide.axis === 'x') {
              const x = guide.at * state.view.scale + state.view.x;
              ctx.moveTo(x, 0); ctx.lineTo(x, size.height);
            } else {
              const y = guide.at * state.view.scale + state.view.y;
              ctx.moveTo(0, y); ctx.lineTo(size.width, y);
            }
            ctx.stroke();
          }
          ctx.setLineDash([]);
        }
      }

      function schedule() {
        if (frame !== null) return;
        const raf = view.requestAnimationFrame;
        frame = raf ? raf.call(view, draw) : setTimeout(draw, 16);
      }

      function hit(screen) {
        const selected = state.sections[state.selected];
        if (selected?.include) {
          const h = handles(selected);
          if (Math.hypot(screen[0] - h.rotate[0], screen[1] - h.rotate[1]) <= 10) return { index: state.selected, mode: 'rotate' };
          const corner = h.corners.findIndex(([x, y]) => Math.hypot(screen[0] - x, screen[1] - y) <= 9);
          if (corner >= 0) return { index: state.selected, mode: 'scale', corner };
        }
        const [px, py] = planePoint(screen);
        const order = state.sections.map((_s, i) => i).filter(i => state.sections[i].include);
        if (state.blend !== 'stack') order.sort((a, b) => (b === state.selected) - (a === state.selected) || b - a);
        const found = order.find(i => pointInSection(state.sections[i], px, py));
        return found === undefined ? { index: -1, mode: 'pan' } : { index: found, mode: 'move' };
      }

      function markHand(section) {
        if (section.transform.matrix) delete section.transform.matrix;
        section.perspective = null;
        section.method = 'hand';
        state.extent = null;
      }

      function onPointerDown(event) {
        if (event.button !== undefined && event.button !== 0) return;
        const screen = screenPoint(event);
        const target = hit(screen);
        canvas()?.focus?.({ preventScroll: true });
        if (target.index >= 0 && target.index !== state.selected) {
          state.selected = target.index;
          renderSide();
        }
        const section = state.sections[target.index];
        state.drag = {
          mode: target.mode, index: target.index, start: screen, plane: planePoint(screen),
          view: { ...state.view }, transform: section ? normaliseTransform(section.transform) : null,
          centre: section ? applyMatrix(transformMatrix(section.transform), section.width / 2, section.height / 2) : null,
          moved: false,
        };
        canvas()?.setPointerCapture?.(event.pointerId);
        event.preventDefault?.();
        schedule();
      }

      function onPointerMove(event) {
        const drag = state.drag;
        if (!drag) return;
        const screen = screenPoint(event);
        const plane = planePoint(screen);
        drag.moved = true;
        if (drag.mode === 'pan') {
          state.view = { ...drag.view, x: drag.view.x + screen[0] - drag.start[0], y: drag.view.y + screen[1] - drag.start[1] };
          schedule();
          return;
        }
        const section = state.sections[drag.index];
        if (!section) return;
        if (drag.mode === 'move') {
          const moved = { ...drag.transform, x: drag.transform.x + plane[0] - drag.plane[0],
            y: drag.transform.y + plane[1] - drag.plane[1] };
          section.transform = moved;
          state.guides = [];
          if (state.snap) {
            const others = state.sections.filter((s, i) => i !== drag.index && s.include).map(sectionBox);
            const box = sectionBox(section);
            const snap = snapToEdges(box, others, 10 / state.view.scale);
            section.transform = { ...moved, x: moved.x + snap.dx, y: moved.y + snap.dy };
            if (snap.snappedX) state.guides.push({ axis: 'x', at: snap.atX });
            if (snap.snappedY) state.guides.push({ axis: 'y', at: snap.atY });
          }
        } else if (drag.mode === 'rotate') {
          const [cx, cy] = drag.centre;
          const a0 = Math.atan2(drag.plane[1] - cy, drag.plane[0] - cx);
          const a1 = Math.atan2(plane[1] - cy, plane[0] - cx);
          let degrees = (a1 - a0) * 180 / Math.PI;
          if (event.shiftKey) degrees = Math.round((drag.transform.rotation + degrees) / 15) * 15 - drag.transform.rotation;
          section.transform = rotateAbout({ ...section, transform: drag.transform }, degrees);
        } else if (drag.mode === 'scale') {
          const [cx, cy] = drag.centre;
          const r0 = Math.hypot(drag.plane[0] - cx, drag.plane[1] - cy) || 1;
          const r1 = Math.hypot(plane[0] - cx, plane[1] - cy);
          section.transform = scaleAbout({ ...section, transform: drag.transform }, Math.max(0.02, r1 / r0));
        }
        markHand(section);
        renderFine();
        schedule();
      }

      function onPointerUp(event) {
        const drag = state.drag;
        state.drag = null;
        state.guides = [];
        canvas()?.releasePointerCapture?.(event.pointerId);
        if (drag && drag.moved && drag.index >= 0) renderSide();
        schedule();
      }

      function onWheel(event) {
        event.preventDefault?.();
        const screen = screenPoint(event);
        zoomAt(screen, Math.exp(-number(event.deltaY, 0) * 0.0015));
      }

      function zoomAt(screen, factor) {
        const scale = Math.min(50, Math.max(1e-4, state.view.scale * factor));
        const plane = planePoint(screen);
        state.view = { scale, x: screen[0] - plane[0] * scale, y: screen[1] - plane[1] * scale };
        schedule();
      }

      /* Keyboard: the finest control there is. */
      function nudge(dx = 0, dy = 0, turn = 0, grow = 1) {
        const section = state.sections[state.selected];
        if (!section) return false;
        if (dx || dy) section.transform = { ...normaliseTransform(section.transform), x: section.transform.x + dx, y: section.transform.y + dy };
        if (turn) section.transform = rotateAbout(section, turn);
        if (grow !== 1) section.transform = scaleAbout(section, grow);
        markHand(section);
        renderSide();
        schedule();
        return true;
      }

      function onKeyDown(event) {
        const step = event.shiftKey ? 10 : 1;
        const keys = {
          ArrowLeft: () => nudge(-step, 0), ArrowRight: () => nudge(step, 0),
          ArrowUp: () => nudge(0, -step), ArrowDown: () => nudge(0, step),
          '[': () => nudge(0, 0, -(event.shiftKey ? 1 : 0.1)), ']': () => nudge(0, 0, event.shiftKey ? 1 : 0.1),
          '{': () => nudge(0, 0, -1), '}': () => nudge(0, 0, 1),
          '+': () => nudge(0, 0, 0, event.shiftKey ? 1.01 : 1.001), '=': () => nudge(0, 0, 0, 1.001),
          '-': () => nudge(0, 0, 0, 1 / 1.001), _: () => nudge(0, 0, 0, 1 / 1.01),
        };
        const action = keys[event.key];
        if (!action) return;
        event.preventDefault?.();
        action();
      }

      /* ---- the side panel ------------------------------------------------ */

      const METHOD_LABELS = {
        anchor: 'anchor', matched: 'placed from overlap', unmatched: 'not placed yet',
        hand: 'placed by hand', grid: 'in the grid', coordinates: 'by latitude and longitude',
        new: 'not placed yet',
      };

      function renderPairs() {
        const list = part('[data-mosaic-pairs]');
        if (!list) return;
        const pairs = state.pairs || [];
        if (!pairs.length) { list.innerHTML = ''; return; }
        const ordered = [...pairs].sort((a, b) => (b.matched - a.matched) || (b.confidence - a.confidence));
        list.innerHTML = ordered.map(pair => {
          const names = `${pair.a + 1} ↔ ${pair.b + 1}`;
          return pair.matched
            ? `<li class="is-matched" data-mosaic-pair="${pair.a}-${pair.b}"><strong>${names}</strong> ${escapeHtml(uiText(
              'matched · {percent}% sure', { percent: Math.round(pair.confidence * 100) }))} <small>${escapeHtml(uiText(
              '({shared} shared details, {distance} px apart)', { shared: pair.inliers,
                distance: decimalText(Number(pair.residual_px ?? 0).toFixed(1)) }))}</small></li>`
            : `<li class="is-unmatched" data-mosaic-pair="${pair.a}-${pair.b}"><strong>${names}</strong> ${escapeHtml(uiText('not matched'))} <small>${
              escapeHtml(pair.reason || '')}</small></li>`;
        }).join('');
      }

      function renderList() {
        const list = part('[data-mosaic-list]');
        if (!list) return;
        list.innerHTML = state.sections.map((section, index) => `
          <li class="import-mosaic-item${index === state.selected ? ' is-selected' : ''}" data-mosaic-item="${index}">
            <button type="button" class="import-mosaic-pick" data-mosaic-select="${index}"
                    aria-pressed="${index === state.selected}">
              <span class="import-mosaic-swatch" style="background:${PART_COLOURS[index % PART_COLOURS.length]}">${index + 1}</span>
              <span class="import-mosaic-name">${escapeHtml(section.name)}</span>
              <small data-mosaic-method="${escapeHtml(section.method)}">${escapeHtml(METHOD_LABELS[section.method]
                ? uiText(METHOD_LABELS[section.method]) : section.method)}${
                section.perspective ? ` ${escapeHtml(uiText('· perspective corrected'))}` : ''}</small>
            </button>
            <label class="import-mosaic-include" title="Include this file in the combined map" data-i18n-attrs="title" data-i18n="Use">
              <input type="checkbox" data-mosaic-include="${index}" ${section.include ? 'checked' : ''}> Use</label>
            <label class="import-mosaic-opacity" title="See through this file to judge an overlap" data-i18n-attrs="title">
              <span class="sr-only">${escapeHtml(uiText('Opacity of {name}', { name: section.name }))}</span>
              <input type="range" min="0.1" max="1" step="0.05" value="${section.opacity}" data-mosaic-opacity="${index}"></label>
          </li>`).join('');
      }

      function renderFine() {
        const box = part('[data-mosaic-fine]');
        if (!box) return;
        const section = state.sections[state.selected];
        if (!section) { box.innerHTML = ''; return; }
        const t = normaliseTransform(section.transform);
        const bounds = section.bounds || {};
        const step = (value, min) => globalThis.AtlasFormatting?.decimalStep(value, min) ?? 'any';
        const value = v => (Number.isFinite(Number(v)) ? String(v) : '');
        // Rebuilt only when the section changes; during a drag the values
        // are written into the existing fields so focus is never lost.
        if (box.dataset.section === String(section.id) && box.querySelector?.('[data-mosaic-field="x"]')) {
          const write = (field, v) => {
            const input = box.querySelector(`[data-mosaic-field="${field}"]`);
            if (input && doc.activeElement !== input) {
              input.value = v;
              input.step = globalThis.AtlasFormatting?.decimalStep(v, input.min) ?? 'any';
            }
          };
          write('x', t.x);
          write('y', t.y);
          write('scale', t.scale * 100);
          write('rotation', t.rotation);
          return;
        }
        box.dataset.section = String(section.id);
        box.innerHTML = `
          <h4>${escapeHtml(section.name)} <small>${section.width} × ${section.height} px</small></h4>
          <div class="import-mosaic-fields">
            <label data-i18n="Across">Across <input type="number" step="${step(t.x)}" value="${t.x}" data-mosaic-field="x"></label>
            <label data-i18n="Down">Down <input type="number" step="${step(t.y)}" value="${t.y}" data-mosaic-field="y"></label>
            <label data-i18n="Size %">Size % <input type="number" step="${step(t.scale * 100, 0.1)}" min="0.1" value="${t.scale * 100}" data-mosaic-field="scale"></label>
            <label data-i18n="Turn °">Turn ° <input type="number" step="${step(t.rotation)}" value="${t.rotation}" data-mosaic-field="rotation"></label>
          </div>
          <div class="import-mosaic-nudges" role="group" aria-label="${escapeHtml(uiText('Nudge {name}', { name: section.name }))}">
            <button type="button" class="btn btn-ghost btn-sm" data-mosaic-nudge="left" title="Left 1 px (Shift: 10)" data-i18n-attrs="title">←</button>
            <button type="button" class="btn btn-ghost btn-sm" data-mosaic-nudge="up" title="Up 1 px (Shift: 10)" data-i18n-attrs="title">↑</button>
            <button type="button" class="btn btn-ghost btn-sm" data-mosaic-nudge="down" title="Down 1 px (Shift: 10)" data-i18n-attrs="title">↓</button>
            <button type="button" class="btn btn-ghost btn-sm" data-mosaic-nudge="right" title="Right 1 px (Shift: 10)" data-i18n-attrs="title">→</button>
            <button type="button" class="btn btn-ghost btn-sm" data-mosaic-nudge="ccw" title="Turn back 0.1° (Shift: 1°)" data-i18n-attrs="title">⟲</button>
            <button type="button" class="btn btn-ghost btn-sm" data-mosaic-nudge="cw" title="Turn on 0.1° (Shift: 1°)" data-i18n-attrs="title">⟳</button>
            <button type="button" class="btn btn-ghost btn-sm" data-mosaic-nudge="smaller" title="0.1% smaller (Shift: 1%)" data-i18n-attrs="title">−</button>
            <button type="button" class="btn btn-ghost btn-sm" data-mosaic-nudge="larger" title="0.1% larger (Shift: 1%)" data-i18n-attrs="title">+</button>
          </div>
          <details class="import-mosaic-extent" ${section.bounds ? 'open' : ''}>
            <summary data-i18n="Where this file lies (optional)">Where this file lies (optional)</summary>
            <p class="side-note" data-i18n="Its edges in degrees, if the map says them. Files with edges can be placed by latitude and longitude.">Its edges in degrees, if the map says them. Files with edges can be placed by latitude and longitude.</p>
            <div class="import-mosaic-fields">
              <label data-i18n="West">West <input type="number" step="0.001" min="-180" max="360" value="${value(bounds.west)}" data-mosaic-bound="west"></label>
              <label data-i18n="East">East <input type="number" step="0.001" min="-180" max="360" value="${value(bounds.east)}" data-mosaic-bound="east"></label>
              <label data-i18n="South">South <input type="number" step="0.001" min="-90" max="90" value="${value(bounds.south)}" data-mosaic-bound="south"></label>
              <label data-i18n="North">North <input type="number" step="0.001" min="-90" max="90" value="${value(bounds.north)}" data-mosaic-bound="north"></label>
            </div>
          </details>
          <button type="button" class="text-btn" data-mosaic-remove data-i18n="Remove this file">Remove this file</button>`;
      }

      function syncStackControls() {
        for (const step of [-1, 1]) {
          const button = part(`[data-mosaic-stack="${step}"]`);
          const next = state.selected + step;
          if (button) button.disabled = state.busy || preparing || state.selected < 0 || next < 0 || next >= state.sections.length;
        }
      }

      function moveSelectedFile(step) {
        const from = state.selected, to = from + step;
        if (state.busy || preparing || from < 0 || to < 0 || to >= state.sections.length) return;
        [state.sections[from], state.sections[to]] = [state.sections[to], state.sections[from]];
        const remap = index => index === from ? to : index === to ? from : index;
        for (const pair of state.pairs || []) {
          pair.a = remap(pair.a);
          pair.b = remap(pair.b);
        }
        state.selected = to;
        state.blend = 'stack';
        part('[data-mosaic-blend][value="stack"]').checked = true;
        refresh();
      }

      function renderSide() {
        syncStackControls();
        renderList();
        renderPairs();
        renderFine();
        syncCoordinates();
        const build = part('[data-mosaic-build]');
        if (build) build.disabled = state.busy || !state.sections.some(s => s.include);
        const auto = part('[data-mosaic-auto]');
        if (auto) auto.disabled = state.busy || state.sections.length < 2;
      }

      function refresh(options = {}) {
        renderSide();
        if (options.fit) fit();
        schedule();
      }

      /* ---- combining ------------------------------------------------------ */

      async function build() {
        if (state.busy) return false;
        const included = state.sections.filter(s => s.include);
        if (!included.length) { setStatus(uiText('Include at least one file.'), 'warn'); return false; }
        const waiting = included.filter(s => s.method === 'unmatched' || s.method === 'new');
        if (waiting.length && included.length > 1) {
          const names = waiting.map(s => s.name).join(', ');
          setStatus(waiting.length === 1
            ? uiText('{names} is not placed yet: drag it into place, arrange a grid, or leave it out.', { names })
            : uiText('{names} are not placed yet: drag them into place, arrange a grid, or leave them out.', { names }), 'warn');
          return false;
        }
        setBusy(true);
        setStatus(uiText('Combining the files into one map…'));
        try {
          const data = await post({
            step: 'build', sections: payloadSections(true), gaps: state.gaps, blend: state.blend,
            ...(state.pairs ? { pairs: state.pairs } : {}),
            ...(state.extent ? { extent: state.extent } : {}),
          });
          const result = {
            name: data.name || 'combined-map.png', size: data.size,
            ...(data.upload_id ? { upload_id: data.upload_id, url: data.url } : {}),
            ...(data.data_url ? { data_url: data.data_url } : {}),
            owners_data_url: data.owners_data_url,
            mosaic: {
              ...data.arrangement,
              options: { gaps: state.gaps, blend: state.blend, trim_margins: state.trim },
              extent: state.extent || data.arrangement?.extent || null,
              // The files themselves, so the arrangement can be opened again.
              sections: state.sections.map((section, index) => ({
                name: section.name, size: section.size,
                ...(section.upload_id ? { upload_id: section.upload_id, url: section.url } : {}),
                ...(section.data_url ? { data_url: section.data_url } : {}),
                width: section.width, height: section.height,
                transform: normaliseTransform(section.transform), include: section.include,
                opacity: section.opacity, placed_by: section.method,
                ...(section.bounds ? { bounds: section.bounds } : {}),
                ...(data.arrangement?.sections?.find(p => p.index === index)
                  ? { share: data.arrangement.sections.find(p => p.index === index).share } : {}),
              })),
              pairs: state.pairs || data.arrangement?.pairs || null,
            },
          };
          close();
          context.onApply?.(result);
          return result;
        } catch (error) {
          setStatus(error.message, 'warn');
          return false;
        } finally {
          setBusy(false);
        }
      }

      /* ---- open and close ------------------------------------------------- */

      async function open(options = {}) {
        const opening = ++openingSequence;
        preparationSequence++;
        preparing = false;
        init();
        render();
        const root = modal();
        if (!root) return false;
        bindWindow();
        state.sections = [];
        state.selected = -1;
        state.pairs = null;
        state.extent = null;
        state.summary = '';
        const previous = options.arrangement || null;
        state.gaps = previous?.options?.gaps || previous?.gaps || 'unknown';
        state.blend = previous?.options?.blend || previous?.blend || 'feather';
        state.trim = (previous?.options?.trim_margins ?? previous?.trim_margins) !== false;
        syncChoices();
        root.classList.remove('hidden');
        state.open = true;
        setStatus('');
        renderSide();
        if (previous?.sections?.length) {
          for (const entry of previous.sections) {
            if (!entry?.upload_id && !entry?.data_url) continue;
            try {
              const section = await makeSection(entry);
              if (opening !== openingSequence || !state.open) return false;
              state.sections.push(section);
            } catch (error) {
              if (opening !== openingSequence || !state.open) return false;
              setStatus(error.message, 'warn');
            }
          }
          state.pairs = Array.isArray(previous.pairs) ? previous.pairs : null;
          state.extent = previous.extent || null;
          state.selected = state.sections.length ? 0 : -1;
          setStatus(uiText('Your arrangement, as it was combined.'));
          refresh({ fit: true });
        } else if (options.files) {
          const added = await addFiles(options.files);
          if (opening !== openingSequence || !state.open) return false;
          if (added >= 2 && options.autoPlace !== false) await autoPlace();
        } else {
          refresh({ fit: true });
          setStatus(uiText('Add the files that make up your map.'));
        }
        if (opening !== openingSequence || !state.open) return false;
        canvas()?.focus?.({ preventScroll: true });
        return true;
      }

      function close() {
        openingSequence++;
        preparationSequence++;
        modal()?.classList.add('hidden');
        state.open = false;
        state.drag = null;
        return true;
      }

      function syncChoices() {
        const root = modal();
        root?.querySelectorAll?.('[data-mosaic-gaps]').forEach(input => { input.checked = input.value === state.gaps; });
        root?.querySelectorAll?.('[data-mosaic-blend]').forEach(input => { input.checked = input.value === state.blend; });
        const trim = part('[data-mosaic-trim]');
        if (trim) trim.checked = state.trim;
        const snap = part('[data-mosaic-snap]');
        if (snap) snap.checked = state.snap;
      }

      let windowBound = false;

      function bindWindow() {
        if (windowBound) return;
        const root = modal();
        const surface = canvas();
        if (!root || !surface) return;
        windowBound = true;
        listen(surface, 'pointerdown', onPointerDown);
        listen(surface, 'pointermove', onPointerMove);
        listen(surface, 'pointerup', onPointerUp);
        listen(surface, 'pointercancel', onPointerUp);
        listen(surface, 'wheel', onWheel, { passive: false });
        listen(surface, 'keydown', onKeyDown);
        listen(view, 'resize', () => { if (state.open) schedule(); });
        listen(root, 'keydown', event => {
          if (event.key === 'Escape' && state.open && !state.busy) { event.preventDefault?.(); close(); }
        });
        listen(root, 'click', event => {
          const target = event.target;
          if (target.closest?.('[data-mosaic-close], [data-mosaic-cancel]')) { close(); return; }
          if (target.closest?.('[data-mosaic-auto]')) { autoPlace(); return; }
          if (target.closest?.('[data-mosaic-grid-apply]')) {
            arrangeGrid();
            const details = part('[data-mosaic-grid]');
            if (details) details.open = false;
            return;
          }
          if (target.closest?.('[data-mosaic-coordinates]')) { arrangeByCoordinates(); return; }
          if (target.closest?.('[data-mosaic-build]')) { build(); return; }
          const zoom = target.closest?.('[data-mosaic-zoom]');
          if (zoom) {
            const size = resizeCanvas();
            const mode = zoom.dataset.mosaicZoom;
            if (mode === 'fit') { fit(); schedule(); } else if (size) zoomAt([size.width / 2, size.height / 2], mode === 'in' ? 1.25 : 0.8);
            return;
          }
          const select = target.closest?.('[data-mosaic-select]');
          if (select) {
            state.selected = Number(select.dataset.mosaicSelect);
            renderSide();
            schedule();
            return;
          }
          const stack = target.closest?.('[data-mosaic-stack]');
          if (stack) { moveSelectedFile(Number(stack.dataset.mosaicStack)); return; }
          const push = target.closest?.('[data-mosaic-nudge]');
          if (push) {
            const s = event.shiftKey ? 10 : 1;
            const turn = event.shiftKey ? 1 : 0.1;
            const grow = event.shiftKey ? 1.01 : 1.001;
            ({
              left: () => nudge(-s, 0), right: () => nudge(s, 0), up: () => nudge(0, -s), down: () => nudge(0, s),
              ccw: () => nudge(0, 0, -turn), cw: () => nudge(0, 0, turn),
              smaller: () => nudge(0, 0, 0, 1 / grow), larger: () => nudge(0, 0, 0, grow),
            })[push.dataset.mosaicNudge]?.();
            return;
          }
          if (target.closest?.('[data-mosaic-remove]')) {
            state.sections.splice(state.selected, 1);
            state.selected = Math.min(state.selected, state.sections.length - 1);
            state.pairs = null;
            refresh({ fit: true });
          }
        });
        listen(root, 'input', event => {
          const target = event.target;
          if (target.dataset?.mosaicOpacity !== undefined) {
            const section = state.sections[Number(target.dataset.mosaicOpacity)];
            if (section) { section.opacity = Number(target.value); schedule(); }
          }
        });
        listen(root, 'change', event => {
          const target = event.target;
          const data = target.dataset || {};
          if (data.mosaicAdd !== undefined) {
            const files = Array.from(target.files || []);
            target.value = '';
            addFiles(files);
            return;
          }
          if (data.mosaicInclude !== undefined) {
            const section = state.sections[Number(data.mosaicInclude)];
            if (section) section.include = target.checked;
            refresh();
            return;
          }
          if (data.mosaicField !== undefined) {
            const section = state.sections[state.selected];
            if (!section) return;
            const n = Number(target.value);
            if (!Number.isFinite(n)) return;
            const field = data.mosaicField;
            if (field === 'x' || field === 'y') section.transform = { ...normaliseTransform(section.transform), [field]: n };
            if (field === 'scale' && n > 0) section.transform = scaleAbout(section, n / 100 / section.transform.scale);
            if (field === 'rotation') section.transform = rotateAbout(section, n - section.transform.rotation);
            markHand(section);
            renderSide();
            schedule();
            return;
          }
          if (data.mosaicBound !== undefined) {
            const section = state.sections[state.selected];
            if (!section) return;
            const box = part('[data-mosaic-fine]');
            const read = key => box?.querySelector?.(`[data-mosaic-bound="${key}"]`)?.value;
            const entry = { west: read('west'), east: read('east'), south: read('south'), north: read('north') };
            section.bounds = normaliseBounds(entry) ? {
              west: Number(entry.west), east: Number(entry.east), south: Number(entry.south), north: Number(entry.north),
            } : null;
            syncCoordinates();
            return;
          }
          if (data.mosaicGaps !== undefined) state.gaps = target.value === 'sea' ? 'sea' : 'unknown';
          if (data.mosaicBlend !== undefined) { state.blend = target.value; schedule(); }
          if (data.mosaicTrim !== undefined) refreshPreparedSections(target.checked);
          if (data.mosaicSnap !== undefined) state.snap = target.checked;
        });
      }

      /* The doors: a button beside the file picker, several files chosen in
         the picker itself, or several dropped on it. */
      function init() {
        if (initialized) return true;
        initialized = true;
        const button = node('btn-import-mosaic');
        const input = node('terrain-mosaic-files');
        listen(button, 'click', () => {
          if (input) { input.value = ''; input.click?.(); } else open();
        });
        listen(input, 'change', () => {
          const files = Array.from(input.files || []);
          input.value = '';
          if (files.length) open({ files });
        });
        return true;
      }

      function dispose() {
        openingSequence++;
        preparationSequence++;
        listeners.splice(0).forEach(remove => remove());
        initialized = false;
        windowBound = false;
      }

      return Object.freeze({
        init, dispose, open, close, autoPlace, arrangeGrid, arrangeByCoordinates, build, addFiles,
        refreshPreparedSections,
        get sections() { return state.sections; },
        get pairs() { return state.pairs; },
        get isOpen() { return state.open; },
        select(index) { state.selected = index; renderSide(); schedule(); },
        nudge,
      });
    }

    return {
      create, normaliseTransform, transformMatrix, applyMatrix, multiply, invertMatrix,
      sectionCorners, sectionBox, arrangementBounds, gridArrangement, normaliseBounds,
      coordinateArrangement, rotateAbout, scaleAbout, snapToEdges, fitView, pointInSection,
      PART_COLOURS, MAX_SECTIONS,
    };
  }));
