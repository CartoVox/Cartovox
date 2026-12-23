/* CartoVox Nations: every nation on the map, in one panel.

   A tester: "can we get a way to easily edit/create nations on our maps?
   I'm finding it rather hard right now sadly." The pieces existed -- rename
   in the Compendium, remove and one-band frontier moves in Sculpt's Select,
   the realm roster in Create, traced borders in Sculpt's Realm tool -- but in
   six places, and nothing listed the nations themselves.

   This panel lists every nation, generated or the author's, and does the
   common things from the list:

   * Instant, no rebuild: rename a nation or its capital (the canonical
     rename every other surface uses), give it a colour (one lore edit every
     realm picture reads, world/nations.py), describe it (the Lore editor's
     realm quick edit, opened on it).
   * Waiting for one rebuild of the peoples: add a nation (click its capital,
     name it, optionally draw its border -- the realm roster), paint ground
     to a nation or to the wilderness (a brush or a lasso, previewed on the
     map as it is drawn), remove one, merge one into another. These are the
     Sculptor's own pending edits, so its list, undo and review apply, and
     one button applies them all; the terrain, climate and rivers are kept.

   The map tint is drawn here from the saved realm grid (GET .../nations/
   field), warped to the sheet's projection when one is active, so selecting
   a nation or painting ground answers at once. */
(function attachAtlasNations(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasNations = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function nationsModule(root) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-GB's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-GB', given)))(value, options, 'en-GB');
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  const FIELD_MAGIC = 'CVNF';
  const WILDERNESS = 'wilderness';
  /* Ground a removed nation lets go of: its neighbours or the wilderness
     take it in the rebuild, which only the rebuild can say. */
  const RELEASED = -3;
  const WILD_RGB = Object.freeze([118, 122, 108]);
  const RELEASED_RGB = Object.freeze([150, 150, 150]);
  const MIN_BRUSH_KM = 25;
  const MAX_BRUSH_KM = 1500;
  const DEFAULT_BRUSH_KM = 250;
  const MAX_STROKE_POINTS = 1400;
  const MAX_BORDER_POINTS = 400;
  /* How a nation claims ground (world/nation_brief.REALM_POWERS), and what
     each is while the server has not said. */
  const POWER_KEYS = Object.freeze(['strength', 'naval_reach', 'natural_borders']);
  const POWER_RANGES = Object.freeze({
    strength: [1, 0.25, 4], naval_reach: [1, 0, 4], natural_borders: [1, 0.25, 4],
  });
  const POWER_STEP = 0.25;
  /* A slider settles this long before the preview is grown again. */
  const PREVIEW_DELAY_MS = 300;
  const t = (key, values = {}) => root?.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  /* The canvas's first realm colours, offered to a new nation in turn. */
  const NEW_COLOURS = Object.freeze([
    '#d9a441', '#5f8fcf', '#c4665a', '#6aa86b', '#9a72c4', '#d98a3d',
    '#4fa8a0', '#c46a92',
  ]);

  function escape(value) {
    return String(value ?? '').replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]);
  }

  function hexToRgb(hex) {
    const match = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(String(hex || '').trim());
    return match ? [1, 2, 3].map(index => Number.parseInt(match[index], 16)) : null;
  }

  /** The packed realm grid (world/nations.field_payload). */
  function parseField(buffer) {
    const bytes = new Uint8Array(buffer);
    const magic = String.fromCharCode(...bytes.subarray(0, 4));
    if (magic !== FIELD_MAGIC) throw new Error(t('The realm map could not be read.'));
    const view = new DataView(buffer);
    const length = view.getUint32(4, true);
    const header = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + length)));
    const size = header.width * header.height;
    const start = 8 + length;
    const realmBytes = bytes.slice(start, start + size * 2);
    const realm = new Int16Array(realmBytes.buffer, realmBytes.byteOffset, size);
    const land = bytes.slice(start + size * 2, start + size * 3);
    if (land.length !== size) throw new Error(t('The realm map is incomplete.'));
    return {
      width: header.width, height: header.height,
      radiusKm: Number(header.radius_km) || 6371,
      activeRevision: String(header.active_revision || 'legacy'),
      realm, land,
      // A preview of claimed ground (world/nation_preview.py) says what it measured.
      preview: header.preview || null,
    };
  }

  function shareText(share) {
    const percent = Number(share) * 100;
    if (!Number.isFinite(percent) || percent <= 0) return t('no land yet');
    if (percent < 1) return t('under 1% of the land');
    return t('{percent}% of the land', { percent: Math.round(percent) });
  }

  /** Kilometres as the author reads them: "1,400 km". The app's unit
      setting is honoured where the units module is loaded. */
  function kmText(km) {
    const value = Math.max(0, Math.round(Number(km) || 0));
    const units = root?.AtlasUnits?.format?.('distance-km', value, { digits: 0 });
    return units || `${localeNumber(value)} km`;
  }

  function durationText(seconds) {
    const value = Number(seconds);
    if (!Number.isFinite(value) || value <= 0) return '';
    return value >= 90 ? t('about {minutes} min', { minutes: Math.round(value / 60) })
      : t('about {seconds} s', { seconds: Math.round(value) });
  }

  /** Is a pending edit one of the peoples' (the rebuild starts at them)? */
  function peoplesEdit(bucket, operation) {
    if (bucket === 'custom_pois') return true;
    if (bucket !== 'feature_removals') return false;
    return ['civilization', 'settlement', 'fantasy'].includes(operation?.domain);
  }

  /** A pending edit the Nations panel made or understands. */
  function isNationEdit(operation) {
    return operation?.domain === 'settlement' && operation?.feature_type === 'realm';
  }

  /** The words on the apply button and the line under it. */
  function applyText({ nationEdits = 0, waiting = 0, otherEdits = 0, peoplesOnly = true, price = null,
    tongues = 0, namesPrice = null } = {}) {
    const count = nationEdits + waiting + otherEdits + tongues;
    if (!count) {
      return { label: t('Nothing to apply yet'), note: '' };
    }
    const changes = count === 1 ? t('1 change') : t('{count} changes', { count });
    const rebuildWorld = t('Apply {changes} and rebuild the world', { changes });
    if (tongues && count === tongues) {
      // Only languages changed: the names are drawn again, nothing else.
      const about = durationText(namesPrice?.seconds);
      if (namesPrice && namesPrice.starts_at && namesPrice.starts_at !== 'names') {
        const why = { reason: namesPrice.reason || t('it was not kept'), about };
        return {
          label: rebuildWorld,
          note: about ? t('This world kept no saved simulation ({reason}), so the whole world is simulated again, {about}.', why)
            : t('This world kept no saved simulation ({reason}), so the whole world is simulated again.', why),
        };
      }
      return {
        label: about ? t('Apply {changes}: draw the names again, {about}', { changes, about })
          : t('Apply {changes}: draw the names again', { changes }),
        note: t('Only names move: the ground, climate, rivers, borders and towns stay exactly as they are, and the names you chose stay yours.'),
      };
    }
    if (!peoplesOnly) {
      return {
        label: rebuildWorld,
        note: t('Terrain edits are waiting in Sculpt, so the whole world is simulated again.'),
      };
    }
    const about = durationText(price?.seconds);
    if (price && price.starts_at && price.starts_at !== 'peoples') {
      const why = { reason: price.reason || t('it was not kept'), about };
      return {
        label: rebuildWorld,
        note: about ? t('This world kept no saved ground ({reason}), so the whole world is simulated again, {about}.', why)
          : t('This world kept no saved ground ({reason}), so the whole world is simulated again.', why),
      };
    }
    const others = !otherEdits ? ''
      : otherEdits === 1 ? ` ${t('Your 1 other Sculpt edit is applied with them.')}`
        : ` ${t('Your {count} other Sculpt edits are applied with them.', { count: otherEdits })}`;
    return {
      label: about ? t('Apply {changes}: rebuild the peoples, {about}', { changes, about })
        : t('Apply {changes}: rebuild the peoples', { changes }),
      note: t('Terrain, climate and rivers stay exactly as they are.') + others,
    };
  }

  /** Great-circle kilometres between two places on a planet. */
  function distanceKm(a, b, radiusKm) {
    const rad = Math.PI / 180;
    const cos = Math.sin(a.lat * rad) * Math.sin(b.lat * rad)
      + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.cos((b.lon - a.lon) * rad);
    return Math.acos(Math.max(-1, Math.min(1, cos))) * radiusKm;
  }

  /** The founding capital a new one would stand too near, if any: founding
      capitals keep ``spacingKm`` apart, so the nearer of the two gives way. */
  function crowdedBy(point, nations, spacingKm, radiusKm) {
    if (!(spacingKm > 0)) return null;
    let nearest = null;
    for (const nation of nations || []) {
      const seat = nation.founding_seat || nation.capital;
      if (!nation.founding || !Number.isFinite(seat?.lat)) continue;
      const km = distanceKm(point, seat, radiusKm);
      if (km < spacingKm && (!nearest || km < nearest.km)) nearest = { nation, km };
    }
    return nearest;
  }

  function cellOf(lat, lon, width, height) {
    const row = Math.max(0, Math.min(height - 1, Math.floor((90 - Number(lat)) / 180 * height)));
    const wrapped = ((Number(lon) + 180) % 360 + 360) % 360;
    const column = Math.max(0, Math.min(width - 1, Math.floor(wrapped / 360 * width)));
    return row * width + column;
  }

  /** Decode a saved footprint (world/terrain_footprint.py: row spans). */
  function footprintCells(footprint, width, height) {
    const out = [];
    if (!footprint || footprint.encoding === undefined || !Array.isArray(footprint.spans)) return out;
    if (footprint.width !== width || footprint.height !== height) return out;
    for (const [row, start, end] of footprint.spans) {
      for (let column = start; column < end; column += 1) out.push(row * width + column);
    }
    return out;
  }

  /** The cells a painted edit covers, before land and capitals: the
      Sculptor's own stroke and lasso arithmetic (sculpt-engine.js), which
      world/sculpt_stroke.py mirrors cell for cell. */
  function territoryCells(engine, grid, operation) {
    if (operation.fill === 'footprint') {
      return footprintCells(operation.footprint, grid.w, grid.h);
    }
    if (!engine) return [];
    const weights = new Float64Array(grid.size);
    const params = engine.strokeParams({
      tool: 'raise', path: operation.path || [], fill: operation.fill === 'polygon' ? 'polygon' : 'line',
      radius_km: operation.radius_km, hardness: 1,
    });
    engine.strokeWeights(grid, params, weights);
    const out = [];
    for (let index = 0; index < weights.length; index += 1) {
      if (weights[index] > 0) out.push(index);
    }
    return out;
  }

  /** The realm grid as the waiting edits would leave it, as far as the
      browser can know: painted and merged ground goes to its nation, a
      removed nation's ground is marked released. */
  function previewField(field, nations, operations, cellsFor) {
    const preview = Int16Array.from(field.realm);
    const changed = new Uint8Array(preview.length);
    const seats = new Map();
    for (const nation of nations || []) {
      if (Number.isFinite(nation?.capital?.lat) && Number.isFinite(nation?.capital?.lon)) {
        seats.set(nation.value, cellOf(nation.capital.lat, nation.capital.lon, field.width, field.height));
      }
    }
    for (const operation of operations || []) {
      if (!isNationEdit(operation) || operation.enabled === false) continue;
      if (operation.action === 'remove') {
        const value = Number(operation.realm_id);
        for (let index = 0; index < preview.length; index += 1) {
          if (field.land[index] && preview[index] === value) {
            preview[index] = RELEASED;
            changed[index] = 1;
          }
        }
        continue;
      }
      if (operation.action === 'make_capital') {
        seats.set(operation.realm_id, cellOf(operation.lat, operation.lon, field.width, field.height));
        continue;
      }
      if (operation.action !== 'assign') continue;
      const target = operation.target === WILDERNESS ? -1 : Number(operation.target_realm_id);
      if (!Number.isFinite(target)) continue;
      const protectedCells = new Set([...seats.entries()]
        .filter(([value]) => value !== target).map(([, cell]) => cell));
      for (const index of cellsFor(operation)) {
        if (!field.land[index] || protectedCells.has(index) || preview[index] === target) continue;
        preview[index] = target;
        changed[index] = 1;
      }
    }
    return { preview, changed, seats };
  }

  /** RGBA pixels for the map tint: the chosen nation, and every cell a
      waiting edit changes, strongest at the chosen nation's frontier. */
  function tintPixels(field, preview, changed, { selected = null, colours = new Map() } = {}) {
    const { width, height, land } = field;
    const out = new Uint8ClampedArray(width * height * 4);
    const colourOf = value => (value === -1 ? WILD_RGB : value === RELEASED ? RELEASED_RGB
      : colours.get(value) || WILD_RGB);
    for (let row = 0; row < height; row += 1) {
      for (let column = 0; column < width; column += 1) {
        const index = row * width + column;
        if (!land[index]) continue;
        const owner = preview[index];
        let alpha = 0;
        if (changed[index]) alpha = 215;
        else if (selected !== null && owner === selected) alpha = 140;
        if (!alpha) continue;
        if (selected !== null && owner === selected) {
          // The frontier is drawn solid, so the shape reads at any zoom.
          const east = row * width + ((column + 1) % width);
          const west = row * width + ((column - 1 + width) % width);
          const north = row > 0 ? index - width : index;
          const south = row < height - 1 ? index + width : index;
          if ([east, west, north, south].some(other => land[other] && preview[other] !== owner)) alpha = 245;
        }
        const [red, green, blue] = colourOf(owner);
        const at = index * 4;
        out[at] = red; out[at + 1] = green; out[at + 2] = blue; out[at + 3] = alpha;
      }
    }
    return out;
  }

  /** A traced outline thinned to at most ``limit`` points. */
  function thin(points, limit) {
    if (points.length <= limit) return points.slice();
    const step = points.length / limit;
    const out = [];
    for (let index = 0; index < limit; index += 1) out.push(points[Math.floor(index * step)]);
    return out;
  }

  function defaultPowers(ranges = POWER_RANGES) {
    return Object.fromEntries(POWER_KEYS.map(key => [key, Number((ranges[key] || POWER_RANGES[key])[0])]));
  }

  /** A claim parameter as the slider's label reads it: "×1.5", or "none"
      for a nation that claims nothing across the sea. */
  function powerText(key, value) {
    const number = Number(value);
    if (key === 'naval_reach' && number <= 0) return t('none');
    return `×${Number.isFinite(number) ? Number(number.toFixed(2)) : 1}`;
  }

  function samePowers(a, b) {
    return POWER_KEYS.every(key => Number(a?.[key] ?? 1) === Number(b?.[key] ?? 1));
  }

  function create(context = {}) {
    const doc = context.document || root.document;
    const win = context.window || root;
    const state = context.state || {};
    // Calls read as transport.fetch so the endpoint contract sees each one.
    const transport = { fetch: context.fetch || ((...args) => win.fetch(...args)) };
    const announce = context.announce || (() => {});
    const editor = () => win.mapEditor || null;
    const engine = () => win.AtlasSculptEngine || null;
    const geometry = () => win.AtlasMapGeometry || null;
    const projection = () => win.AtlasOverlayProjection || null;
    const node = id => doc.getElementById?.(id) || null;

    const ui = {
      world: null, revision: null, data: null, field: null, grid: null,
      loading: false, error: '', selected: null, filter: '',
      mode: null, busy: false, status: '',
      paint: { target: null, radiusKm: DEFAULT_BRUSH_KM, shape: 'brush' },
      stroke: null, adding: null, swallowClickUntil: 0,
      undo: [],
      // The claim parameters being tried on a roster nation, and the
      // ground they would give it (POST .../nations/preview).
      powers: null, preview: null, previewNote: '',
    };
    let previewTimer = 0;
    let previewVersion = 0;
    const cellCache = new Map();
    let initialized = false;
    let version = 0;
    let frame = 0;
    let watch = 0;
    const listeners = [];

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push([target, type, handler, options]);
    }

    function panel() { return node('nations-panel'); }
    function body() { return node('nations-body'); }
    function isOpen() { return Boolean(panel() && !panel().classList.contains('hidden')); }
    function worldId() { return state.activeWorldId || null; }
    function revision() { return String(state.activeWorldData?.active_revision || 'legacy'); }

    function setStatus(text) {
      ui.status = String(text || '');
      const line = node('nations-status');
      if (line) line.textContent = ui.status;
    }

    /* ---- the world's nations ------------------------------------------- */

    async function load({ force = false } = {}) {
      const id = worldId();
      if (!id) {
        ui.world = null; ui.data = null; ui.field = null; ui.grid = null;
        render();
        return;
      }
      if (!force && ui.world === id && ui.revision === revision() && ui.data) return;
      const mine = ++version;
      ui.loading = true;
      ui.error = '';
      render();
      try {
        const [listing, packed] = await Promise.all([
          transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nations`).then(async response => {
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || t('The nations could not be read.'));
            return data;
          }),
          transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nations/field`).then(async response => {
            if (!response.ok) throw new Error(t('The realm map could not be read.'));
            return response.arrayBuffer();
          }),
        ]);
        if (mine !== version || worldId() !== id) return;
        // A preview grown on another revision or world is no longer this map's.
        if (ui.world !== id || ui.revision !== revision()) {
          clearPreview();
          ui.powers = null;
        }
        ui.world = id;
        ui.revision = revision();
        ui.data = listing;
        ui.field = parseField(packed);
        const make = engine()?.createGrid;
        ui.grid = make ? make(ui.field.width, ui.field.height, ui.field.radiusKm) : null;
        cellCache.clear();
        if (ui.selected !== null && !listing.nations.some(row => row.value === ui.selected)) ui.selected = null;
        if (ui.selected !== null && !ui.powers && !ui.adding) startPowers(nation(ui.selected));
        if (ui.paint.target !== WILDERNESS
            && !listing.nations.some(row => row.value === ui.paint.target)) {
          ui.paint.target = listing.nations[0]?.value ?? WILDERNESS;
        }
      } catch (error) {
        if (mine !== version) return;
        ui.error = error.message || t('The nations could not be read.');
      } finally {
        if (mine === version) {
          ui.loading = false;
          render();
        }
      }
    }

    function nations() { return ui.data?.nations || []; }
    function nation(value) { return nations().find(row => row.value === Number(value)) || null; }

    /* ---- the Sculptor's pending edits ---------------------------------- */

    function pending() {
      const rows = editor()?.pendingEdits || {};
      return ['elevation_nudges', 'feature_removals', 'custom_pois', 'region_briefs']
        .flatMap(bucket => (rows[bucket] || []).map((operation, index) => ({ bucket, index, operation })));
    }

    function nationPending() {
      return pending().filter(row => row.bucket === 'feature_removals' && isNationEdit(row.operation));
    }

    /* The waiting nation edits as the author made them: a merge is two
       records (a removal and the ground it gives) but one change. */
    function nationGroups() {
      const groups = new Map();
      for (const row of nationPending()) {
        const key = row.operation.nation_edit || row.operation.id;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(row);
      }
      return groups;
    }

    function cellsFor(operation) {
      const key = operation.id || JSON.stringify([operation.path, operation.radius_km, operation.fill]);
      if (!cellCache.has(key)) cellCache.set(key, territoryCells(engine(), ui.grid, operation));
      return cellCache.get(key);
    }

    function costSummary() {
      const all = pending();
      const mine = all.filter(row => row.bucket === 'feature_removals' && isNationEdit(row.operation));
      const others = all.filter(row => !(row.bucket === 'feature_removals' && isNationEdit(row.operation)));
      return {
        nationEdits: mine.length ? nationGroups().size : 0,
        waiting: (ui.data?.waiting || []).length + powersPending().length,
        otherEdits: others.length + (editor()?.appliedChangeCount?.() || 0),
        peoplesOnly: others.every(row => peoplesEdit(row.bucket, row.operation))
          && !(editor()?.appliedChangeCount?.() || 0),
        price: ui.data?.price || null,
        tongues: tonguesPending().length,
        namesPrice: ui.data?.names_price || null,
      };
    }

    async function stage(body, done) {
      const id = worldId();
      const ed = editor();
      if (!id || !ed) return null;
      ui.busy = true;
      render();
      try {
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nation-operation`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...body, active_revision: revision() }),
        });
        const data = await response.json();
        if (!response.ok) {
          const message = data.i18n?.error;
          throw new Error(message ? t(message.key, message.values) : data.error || t('That edit could not be prepared.'));
        }
        if (worldId() !== id) return null;
        const group = `nations_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
        for (const operation of data.operations || []) {
          ed.recordOperation('feature_removals', { ...operation, nation_edit: group });
        }
        setStatus(body.action === 'make_capital' ? t('Capital change staged.')
          : data.summary?.statement || t('Staged.'));
        done?.(data);
        return data;
      } catch (error) {
        setStatus(error.message);
        announce('failed', t('Nations'), error.message);
        return null;
      } finally {
        ui.busy = false;
        render();
      }
    }

    function makeCapital(value, settlement) {
      if (ui.busy || !settlement) return null;
      return stage({ action: 'make_capital', nation: value, settlement });
    }

    function undoStaged(group) {
      const ed = editor();
      if (!ed) return;
      const rows = nationPending().filter(row => (row.operation.nation_edit || row.operation.id) === group)
        .sort((a, b) => b.index - a.index);
      for (const row of rows) ed.removePendingOperation('feature_removals', row.index);
      setStatus(rows.length ? t('Taken off the list. Undo in Sculpt brings it back.') : '');
      render();
    }

    function discardStaged() {
      const ed = editor();
      if (!ed) return;
      const rows = nationPending().sort((a, b) => b.index - a.index);
      for (const row of rows) ed.removePendingOperation('feature_removals', row.index);
      setStatus(!rows.length ? '' : rows.length === 1 ? t('Discarded 1 waiting nation edit.')
        : t('Discarded {count} waiting nation edits.', { count: rows.length }));
      render();
    }

    /* ---- instant edits -------------------------------------------------- */

    async function rename(value, which) {
      const row = nation(value);
      if (!row || !context.rename) return;
      const capital = which === 'capital';
      if (capital && !row.capital?.id) {
        setStatus(t("{name}'s capital has no name of its own to change.", { name: row.name }));
        return;
      }
      const chosen = await context.rename(capital ? row.capital.id : row.entity_id,
        capital ? row.capital.name : row.name);
      if (chosen) {
        setStatus(capital ? t("{name}'s capital is now {chosen} everywhere.", { name: row.name, chosen })
          : t('{name} is now {chosen} everywhere.', { name: row.name, chosen }));
        await load({ force: true });
      }
    }

    async function recolour(value, colour, { remember = true } = {}) {
      const row = nation(value);
      const id = worldId();
      if (!row || !id) return;
      const before = row.author_colour || null;
      try {
        // A colour is a lore edit, so it names the lore revision the list was
        // read at. A colour another window gave this nation meanwhile is not
        // painted over; an edit elsewhere in the lore is no reason to refuse,
        // so the colour is sent again with the newer revision.
        let revision = ui.data?.lore_revision;
        let data = null;
        for (let tries = 0; tries < 3 && !data; tries += 1) {
          const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nation-colour`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ value: row.value, colour, revision }),
          });
          const answer = await response.json();
          if (response.status === 409 && answer.conflict) {
            if ((answer.conflict.author_colour || null) !== before) {
              setStatus(t("{name}'s colour was changed in another window. The list shows it now; choose again to replace it.", { name: row.name }));
              announce('failed', t('Nation colour'), t("{name}'s colour was changed in another window.", { name: row.name }));
              load({ force: true });
              return;
            }
            revision = answer.conflict.revision;
            continue;
          }
          if (!response.ok) throw new Error(answer.error || t('The colour could not be saved.'));
          data = answer;
        }
        if (!data) throw new Error(t('The lore kept changing in another window. Try the colour again.'));
        if (ui.data) ui.data.lore_revision = data.revision;
        if (remember) ui.undo.push({ value: row.value, colour: before, name: row.name });
        row.colour = data.colour;
        row.author_colour = data.author_colour;
        row.colour_source = data.author_colour ? 'author' : 'palette';
        setStatus(colour ? t('{name} is drawn in its new colour on every realm map.', { name: row.name })
          : t('{name} has its map colour back.', { name: row.name }));
        render();
        context.refreshRealmMaps?.();
        // A read already on its way began before the colour was saved; this
        // one supersedes it, so the list cannot fall back to the old colour.
        load({ force: true });
      } catch (error) {
        setStatus(error.message);
        announce('failed', t('Nation colour'), error.message);
      }
    }

    function undoInstant() {
      const last = ui.undo.pop();
      if (!last) return;
      recolour(last.value, last.colour, { remember: false });
    }

    /* ---- how a nation claims ground, and its preview ---------------------- */

    function powerRanges() { return ui.data?.power_ranges || POWER_RANGES; }

    /* The nations whose saved claim parameters the last build has not grown
       yet: each waits for the rebuild of the peoples. */
    function powersPending() { return nations().filter(row => row.powers_pending); }

    function startPowers(row) {
      clearPreview();
      // A traced border holds what it encloses, however strong the nation.
      ui.powers = row?.powers && row.origin !== 'drawn'
        ? { value: row.value, key: row.key, rosterId: row.roster_id, values: { ...row.powers } } : null;
    }

    /* What the preview grows: a nation being added, else a nation's
       parameters as the sliders have them -- a roster nation's by its roster
       id, a generated one's by its realm id. */
    function previewBody() {
      if (ui.adding && (ui.mode === 'add-form' || ui.mode === 'border')) {
        // A nation with a border holds the land inside it, which the map
        // already shows; nothing grows.
        if (ui.adding.border) return null;
        return { adding: { lat: ui.adding.lat, lon: ui.adding.lon, ...(ui.adding.powers || {}) } };
      }
      if (ui.powers) {
        return { powers: { [ui.powers.rosterId || ui.powers.key]: { ...ui.powers.values } } };
      }
      return null;
    }

    function setPreviewNote(text) {
      ui.previewNote = String(text || '');
      const line = node('nations-preview-note');
      if (line) line.textContent = ui.previewNote;
    }

    function clearPreview() {
      if (previewTimer) { win.clearTimeout(previewTimer); previewTimer = 0; }
      previewVersion += 1;
      ui.preview = null;
      ui.previewNote = '';
      scheduleOverlay();
    }

    function schedulePreview() {
      if (previewTimer) win.clearTimeout(previewTimer);
      setPreviewNote(t('Growing the preview…'));
      previewTimer = win.setTimeout(() => { previewTimer = 0; runPreview(); }, PREVIEW_DELAY_MS);
    }

    /* The realm flood alone, on the saved world (world/nation_preview.py):
       no rebuild, so it is quick and it is approximate. */
    async function runPreview() {
      const id = worldId();
      const body = previewBody();
      if (!id || !body || !ui.field) { clearPreview(); return; }
      const mine = ++previewVersion;
      try {
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nations/preview`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...body, active_revision: revision() }),
        });
        if (!response.ok) {
          const data = await response.json().catch(() => ({}));
          throw new Error(data.error || t('The preview could not be grown.'));
        }
        const grown = parseField(await response.arrayBuffer());
        if (mine !== previewVersion || worldId() !== id) return;
        if (grown.width !== ui.field.width || grown.height !== ui.field.height) {
          throw new Error(t('The preview could not be grown.'));
        }
        const summary = grown.preview || {};
        const value = body.adding ? Number(summary.new_value) : ui.powers?.value;
        ui.preview = { realm: grown.realm, summary, value };
        const share = summary.shares?.[String(value)] ?? 0;
        const before = body.adding ? null : (summary.saved_shares?.[String(value)] ?? 0);
        const name = body.adding ? (ui.adding?.name || t('The new nation')) : (nation(value)?.name || '');
        const held = before === null
          ? t('Preview: {name} would hold {share}.', { name, share: shareText(share) })
          : t('Preview: {name} would hold {share}; it holds {before} now.',
            { name, share: shareText(share), before: shareText(before) });
        setPreviewNote(`${held} ${summary.coarsened
          ? t('Approximate and drawn coarser on a world this large: the rebuild also places the towns and the other nations again.')
          : t('Approximate: the rebuild also places the towns and the other nations again.')}`);
      } catch (error) {
        if (mine !== previewVersion) return;
        ui.preview = null;
        setPreviewNote(error.message || t('The preview could not be grown.'));
      }
      scheduleOverlay();
    }

    /* A generated nation's claim is a lore edit on its realm
       (PATCH .../nation-powers): it stays the nation it is, with its own
       capital, name and number, rather than joining the roster. Like a
       colour it names the lore revision the list was read at. */
    async function saveRealmPowers(row, values) {
      const id = worldId();
      let revision = ui.data?.lore_revision;
      for (let tries = 0; tries < 3; tries += 1) {
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nation-powers`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ value: row.value, powers: values, revision }),
        });
        const answer = await response.json();
        if (response.status === 409 && answer.conflict) {
          if (!samePowers(answer.conflict.powers || {}, row.powers)) {
            throw new Error(t('{name}’s claim was changed in another window. The list shows it now.', { name: row.name }));
          }
          revision = answer.conflict.revision;
          continue;
        }
        if (!response.ok) throw new Error(answer.error || t('The claim could not be saved.'));
        if (ui.data) ui.data.lore_revision = answer.revision;
        return answer;
      }
      throw new Error(t('The lore kept changing in another window. Try again.'));
    }

    /* The sliders' values go on the roster (a roster nation) or on the
       realm (a generated one); the rebuild of the peoples grows the nation
       with them. */
    async function savePowers(values = ui.powers?.values, row = nation(ui.powers?.value)) {
      if (!row?.powers || !values) return;
      ui.busy = true;
      render();
      try {
        if (row.roster_id) {
          await saveRoster(roster => {
            roster.realms = roster.realms.map(realm => (String(realm.id) === String(row.roster_id)
              ? { ...realm, ...values } : realm));
          });
        } else {
          await saveRealmPowers(row, values);
        }
        clearPreview();
        ui.powers = null;
        setStatus(t('{name} claims ground this way after the rebuild of the peoples.', { name: row.name }));
        await load({ force: true });
        if (ui.selected === row.value) startPowers(nation(row.value));
      } catch (error) {
        setStatus(error.message);
        announce('failed', t('Nations'), error.message);
      } finally {
        ui.busy = false;
        render();
      }
    }

    function powerLabel(key) {
      return {
        strength: t('Strength'), naval_reach: t('Naval reach'), natural_borders: t('Natural borders'),
      }[key];
    }

    function powerSlider(key, value, scope) {
      const [, low, high] = powerRanges()[key] || POWER_RANGES[key];
      const label = powerLabel(key);
      const note = {
        strength: t('How much ground it claims against its neighbours: at 2 its writ runs twice as far.'),
        naval_reach: t('How far across the sea it claims islands and coasts. At 0 it claims nothing overseas.'),
        natural_borders: t('How firmly high mountains, great rivers and deserts stop it. Above 1 it stops at them.'),
      }[key];
      const id = `nations-power-${scope}-${key}`;
      return `<div class="nations-power">
          <label for="${id}"><span>${escape(label)}</span>
            <output for="${id}">${escape(powerText(key, value))}</output></label>
          <input id="${id}" type="range" min="${low}" max="${high}" step="${POWER_STEP}" value="${Number(value)}" data-nations-field="power" data-power="${key}" data-scope="${scope}">
          <p class="side-note">${escape(note)}</p></div>`;
    }

    function powersMarkup(values, scope, { saved = null } = {}) {
      const changed = saved && !samePowers(values, saved);
      return `<div class="nations-powers" role="group" aria-label="How it claims ground" data-i18n-attrs="aria-label">
          <p class="nations-row-group" data-i18n="How it claims ground">How it claims ground</p>
          ${POWER_KEYS.map(key => powerSlider(key, values[key], scope)).join('')}
          <p class="side-note nations-preview-note" id="nations-preview-note" aria-live="polite">${escape(ui.previewNote)}</p>
          ${saved ? `<div class="nations-row-buttons">
            <button type="button" class="btn btn-ghost btn-sm" data-nations-action="save-powers"${changed && !ui.busy ? '' : ' disabled'} data-i18n="Keep these for the rebuild">Keep these for the rebuild</button>
            <button type="button" class="btn btn-ghost btn-sm" data-nations-action="reset-powers"${changed ? '' : ' disabled'} data-i18n="Back to as saved">Back to as saved</button>
          </div>` : ''}</div>`;
    }

    /* ---- adding a nation (the realm roster) ---------------------------- */

    /* The roster is saved whole, naming the revision it was read at. When
       another window saved it first the server answers 409 with its roster,
       and this one change (one nation added or let go) is made to that. */
    async function saveRoster(mutate) {
      const id = worldId();
      const current = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nation-brief`);
      let held = await current.json();
      if (!current.ok) throw new Error(held.error || t('The realm roster could not be read.'));
      for (let tries = 0; tries < 3; tries += 1) {
        const roster = { ...(held.brief || {}), realms: [...((held.brief || {}).realms || [])] };
        mutate(roster);
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nation-brief`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ brief: roster, revision: held.revision }),
        });
        const saved = await response.json();
        if (response.status === 409 && saved.conflict) { held = saved.conflict; continue; }
        if (!response.ok) throw new Error(saved.error || t('The nation could not be saved.'));
        return saved;
      }
      throw new Error(t('The realm roster kept changing in another window. Try again.'));
    }

    function startAdd() {
      endMode();
      ui.mode = 'add';
      ui.adding = null;
      setStatus(t('Click the map where the new nation’s capital stands.'));
      render();
    }

    function placeCapital(point) {
      const field = ui.field;
      if (!field) return;
      if (!field.land[cellOf(point.lat, point.lon, field.width, field.height)]) {
        setStatus(t('That spot is sea. Click on land for the capital.'));
        return;
      }
      const used = new Set(nations().map(row => row.colour));
      const lat = Number(point.lat.toFixed(4));
      const lon = Number(point.lon.toFixed(4));
      const crowded = crowdedBy({ lat, lon }, nations(), Number(ui.data?.capital_spacing_km),
        field.radiusKm);
      ui.adding = {
        lat, lon, name: '', capital: '',
        colour: NEW_COLOURS.find(colour => !used.has(colour)) || NEW_COLOURS[0],
        border: null, powers: defaultPowers(powerRanges()),
        crowded: crowded ? { name: crowded.nation.name, capital: crowded.nation.capital?.name || '',
          km: Math.round(crowded.km) } : null,
      };
      ui.mode = 'add-form';
      setStatus(crowded
        ? t('This is {distance} from the capital of {name}. Read the note before adding it.', { distance: kmText(crowded.km), name: crowded.nation.name })
        : t('Name the nation, then add it. A border is optional.'));
      ui.powers = null;
      render();
      node('nations-new-name')?.focus?.();
      // The ground it would claim, before anything is saved.
      schedulePreview();
    }

    function readAddForm() {
      if (!ui.adding) return;
      ui.adding.name = String(node('nations-new-name')?.value || '').trim();
      ui.adding.capital = String(node('nations-new-capital')?.value || '').trim();
      ui.adding.colour = String(node('nations-new-colour')?.value || ui.adding.colour);
    }

    async function saveNew() {
      readAddForm();
      const adding = ui.adding;
      if (!adding) return;
      if (!adding.name) {
        setStatus(t('Give the nation a name first.'));
        node('nations-new-name')?.focus?.();
        return;
      }
      const taken = new Set([...nations().map(row => row.name.toLowerCase()),
        ...(ui.data?.waiting || []).map(row => String(row.name).toLowerCase())]);
      if (taken.has(adding.name.toLowerCase())) {
        setStatus(t('There is already a nation called {name}.', { name: adding.name }));
        return;
      }
      const realm = {
        name: adding.name, capital: adding.capital, colour: adding.colour,
        homeland: { lat: adding.lat, lon: adding.lon, pinned: true, radius_km: 400 },
      };
      // How it claims ground, when it is not the world's own way.
      if (!adding.border && adding.powers && !samePowers(adding.powers, defaultPowers(powerRanges()))) {
        Object.assign(realm, adding.powers);
      }
      if (adding.border?.length >= 3) {
        realm.border = adding.border;
        const lats = adding.border.map(point => point[1]);
        const lons = adding.border.map(point => point[0]);
        const span = Math.max(Math.max(...lats) - Math.min(...lats), Math.max(...lons) - Math.min(...lons));
        realm.homeland.radius_km = Math.max(150, Math.min(3000, Math.round(span * Math.PI * (ui.field?.radiusKm || 6371) / 360)));
      }
      ui.busy = true;
      render();
      try {
        await saveRoster(roster => {
          roster.realms = roster.realms.filter(row =>
            String(row.name || '').toLowerCase() !== adding.name.toLowerCase());
          roster.realms.push(realm);
        });
        ui.mode = null;
        ui.adding = null;
        clearPreview();
        setStatus(t('{name} waits for the rebuild of the peoples, which founds it where you clicked.', { name: realm.name }));
        await load({ force: true });
      } catch (error) {
        setStatus(error.message);
        announce('failed', t('Add a nation'), error.message);
      } finally {
        ui.busy = false;
        render();
      }
    }

    async function removeWaiting(name) {
      ui.busy = true;
      render();
      try {
        await saveRoster(roster => {
          roster.realms = roster.realms.filter(row =>
            String(row.name || '').toLowerCase() !== String(name).toLowerCase());
        });
        setStatus(t('{name} is no longer waiting to be founded.', { name }));
        await load({ force: true });
      } catch (error) {
        setStatus(error.message);
      } finally {
        ui.busy = false;
        render();
      }
    }

    /* ---- painting ground ------------------------------------------------ */

    function startPaint(value = null) {
      endMode();
      // The nation asked for, else the one chosen in the list.
      if (value !== null && value !== undefined) ui.paint.target = value === WILDERNESS ? WILDERNESS : Number(value);
      else if (ui.selected !== null) ui.paint.target = ui.selected;
      if (ui.paint.target === null || ui.paint.target === undefined) {
        ui.paint.target = nations()[0]?.value ?? WILDERNESS;
      }
      ui.mode = 'paint';
      if (ui.paint.target !== WILDERNESS) ui.selected = ui.paint.target;
      setStatus(t('Drag on the map to paint. Capitals keep their own ground, and the sea is never painted.'));
      render();
    }

    function startBorder() {
      readAddForm();
      ui.mode = 'border';
      setStatus(t('Drag round the new nation’s land; let go to finish the border.'));
      render();
    }

    function endMode() {
      ui.stroke = null;
      if (ui.mode === 'border') {
        ui.mode = ui.adding ? 'add-form' : null;
      } else {
        if (ui.adding) clearPreview();
        ui.mode = null;
        ui.adding = null;
      }
      hideCursor();
      scheduleOverlay();
    }

    function mapPoint(event) {
      const img = node('active-map-img');
      const geo = geometry();
      if (!img || !geo) return null;
      const rect = geo.geoRectForImage(img, context.currentGeoFrame?.() || null);
      return geo.pointToLatLon(rect, event.clientX, event.clientY, { slack: 1 });
    }

    function beginStroke(event, point) {
      const target = ui.mode === 'border' ? 'border' : ui.paint.target;
      ui.stroke = {
        target, shape: ui.mode === 'border' ? 'lasso' : ui.paint.shape,
        points: [{ lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) }],
        weights: ui.grid ? new Float64Array(ui.grid.size) : null,
        last: { x: event.clientX, y: event.clientY },
      };
      growStroke();
    }

    function extendStroke(event, point) {
      const stroke = ui.stroke;
      if (!stroke || stroke.points.length >= MAX_STROKE_POINTS) return;
      if (Math.hypot(event.clientX - stroke.last.x, event.clientY - stroke.last.y) < 3) return;
      stroke.last = { x: event.clientX, y: event.clientY };
      stroke.points.push({ lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) });
      growStroke();
    }

    /* The brush's cells, one new segment at a time; a lasso is filled when
       its outline has three corners. */
    function growStroke() {
      const stroke = ui.stroke;
      const sculpt = engine();
      if (!stroke || !sculpt || !ui.grid || !stroke.weights) return;
      if (stroke.shape === 'lasso') {
        stroke.weights.fill(0);
        if (stroke.points.length >= 3) {
          sculpt.strokeWeights(ui.grid, sculpt.strokeParams({ tool: 'raise', path: stroke.points, fill: 'polygon' }),
            stroke.weights);
        }
      } else {
        const params = sculpt.strokeParams({
          tool: 'raise', path: stroke.points, radius_km: ui.paint.radiusKm, hardness: 1,
        });
        sculpt.strokeWeights(ui.grid, params, stroke.weights, Math.max(0, stroke.points.length - 2));
      }
      scheduleOverlay();
    }

    async function finishStroke() {
      const stroke = ui.stroke;
      ui.stroke = null;
      if (!stroke) return;
      if (stroke.target === 'border') {
        if (stroke.points.length < 3) {
          setStatus(t('Drag further round the land to draw a border.'));
          scheduleOverlay();
          return;
        }
        const border = thin(stroke.points, MAX_BORDER_POINTS)
          .map(point => [Number(point.lon.toFixed(4)), Number(point.lat.toFixed(4))]);
        const inside = geometry()?.pointInPolygon
          ? geometry().pointInPolygon({ lat: ui.adding.lat, lon: ui.adding.lon },
            border.map(([lon, lat]) => ({ lat, lon })))
          : true;
        if (!inside) {
          setStatus(t('The capital has to stand inside the border. Draw it round the capital’s spot.'));
          ui.mode = 'add-form';
          render();
          scheduleOverlay();
          return;
        }
        ui.adding.border = border;
        clearPreview();
        ui.mode = 'add-form';
        setStatus(t('Border drawn with {count} points. Add the nation when it is named.', { count: border.length }));
        render();
        scheduleOverlay();
        return;
      }
      const points = thin(stroke.points, MAX_STROKE_POINTS);
      if (stroke.shape === 'lasso' && points.length < 3) {
        setStatus(t('Drag further round the ground to draw a lasso.'));
        scheduleOverlay();
        return;
      }
      await stage({
        action: 'assign', target: stroke.target, fill: stroke.shape === 'lasso' ? 'polygon' : 'line',
        path: points, ...(stroke.shape === 'lasso' ? {} : { radius_km: ui.paint.radiusKm }),
      });
      scheduleOverlay();
    }

    /* ---- the map -------------------------------------------------------- */

    function wantsMap() {
      return ui.mode === 'paint' || ui.mode === 'add' || ui.mode === 'border';
    }

    const closerMap = () => {
      const maps = win.AtlasContinentMaps?.instance;
      return maps?.isOpen() ? maps : null;
    };

    function startMapPress(event, point) {
      if (!isOpen() || !wantsMap() || event.button !== 0 || !point) return false;
      if (ui.mode === 'add') {
        // The click that ends this press placed a capital; it must not also
        // open the cell inspector, which would put this panel away.
        ui.swallowClickUntil = Date.now() + 1000;
        placeCapital(point);
      } else {
        beginStroke(event, point);
      }
      return true;
    }

    function onPointerDown(event) {
      if (closerMap() || !event.target?.closest?.('#map-container')) return;
      if (!startMapPress(event, mapPoint(event))) return;
      event.preventDefault();
      event.stopPropagation();
      if (ui.stroke) event.target.setPointerCapture?.(event.pointerId);
    }

    function onPointerMove(event) {
      if (closerMap() || !isOpen() || !wantsMap()) return;
      const point = mapPoint(event);
      if (ui.stroke && point) {
        extendStroke(event, point);
        event.preventDefault();
      }
      if (ui.mode === 'paint' && ui.paint.shape === 'brush') drawCursor(point);
    }

    function onPointerUp(event) {
      if (!ui.stroke) return;
      event.preventDefault();
      finishStroke();
    }

    function onClickCapture(event) {
      const swallowed = Date.now() < (ui.swallowClickUntil || 0);
      ui.swallowClickUntil = 0;
      if (closerMap() || !isOpen() || !(wantsMap() || swallowed)) return;
      if (!event.target?.closest?.('#map-container')) return;
      event.preventDefault();
      event.stopPropagation();
    }

    function onKey(event) {
      if (event.key !== 'Escape' || !isOpen() || !(wantsMap() || ui.mode === 'add-form')) return;
      if (event.target?.closest?.('input, textarea, select') && ui.mode === 'add-form') return;
      event.preventDefault();
      event.stopPropagation();
      endMode();
      setStatus('');
      render();
    }

    function colourMap() {
      const out = new Map();
      for (const row of nations()) {
        const rgb = hexToRgb(row.colour);
        if (rgb) out.set(row.value, rgb);
      }
      return out;
    }

    function overlayPixels() {
      const field = ui.field;
      if (!field) return null;
      // A claim preview replaces the saved grid underneath, and every cell
      // it gives to another owner is drawn as changed.
      const grown = ui.preview?.realm?.length === field.realm.length ? ui.preview : null;
      const { preview, changed, seats } = previewField(grown ? { ...field, realm: grown.realm } : field,
        nations(), nationPending().map(row => row.operation), cellsFor);
      if (grown) {
        for (let index = 0; index < changed.length; index += 1) {
          if (field.land[index] && grown.realm[index] !== field.realm[index]) changed[index] = 1;
        }
      }
      const stroke = ui.stroke;
      if (stroke?.weights && stroke.target !== 'border') {
        const target = stroke.target === WILDERNESS ? -1 : Number(stroke.target);
        const protectedCells = new Set([...seats].filter(([value]) => value !== target).map(([, cell]) => cell));
        for (let index = 0; index < stroke.weights.length; index += 1) {
          if (stroke.weights[index] > 0 && field.land[index] && !protectedCells.has(index)
              && preview[index] !== target) {
            preview[index] = target;
            changed[index] = 1;
          }
        }
      }
      const colours = colourMap();
      let selected = ui.selected;
      if (grown && Number.isFinite(grown.value)) {
        selected = grown.value;
        // A nation being added is drawn in the colour it was given.
        const rgb = ui.adding && grown.value === grown.summary?.new_value ? hexToRgb(ui.adding.colour) : null;
        if (rgb) colours.set(grown.value, rgb);
      }
      const pixels = tintPixels(field, preview, changed, { selected, colours });
      // The nations waiting to be founded: their borders and capitals.
      for (const waiting of ui.data?.waiting || []) {
        const rgb = hexToRgb(waiting.colour) || WILD_RGB;
        const cells = waiting.border_points?.length >= 3 && ui.grid
          ? territoryCells(engine(), ui.grid, { fill: 'polygon',
            path: waiting.border_points.map(([lon, lat]) => ({ lat, lon })) }) : [];
        for (const index of cells) {
          if (!field.land[index]) continue;
          const at = index * 4;
          pixels[at] = rgb[0]; pixels[at + 1] = rgb[1]; pixels[at + 2] = rgb[2]; pixels[at + 3] = 170;
        }
        if (Number.isFinite(waiting.lat) && Number.isFinite(waiting.lon)) {
          const at = cellOf(waiting.lat, waiting.lon, field.width, field.height) * 4;
          pixels[at] = 255; pixels[at + 1] = 255; pixels[at + 2] = 255; pixels[at + 3] = 255;
        }
      }
      // A border being drawn for a new nation, and its capital.
      const adding = ui.adding;
      if (adding) {
        const rgb = hexToRgb(adding.colour) || WILD_RGB;
        const mark = cells => {
          for (const index of cells) {
            const at = index * 4;
            pixels[at] = rgb[0]; pixels[at + 1] = rgb[1]; pixels[at + 2] = rgb[2]; pixels[at + 3] = 200;
          }
        };
        if (adding.border && ui.grid) {
          mark(territoryCells(engine(), ui.grid, {
            fill: 'polygon', path: adding.border.map(([lon, lat]) => ({ lat, lon })) }));
        }
        if (stroke?.target === 'border' && stroke.weights) {
          const drawn = [];
          for (let index = 0; index < stroke.weights.length; index += 1) {
            if (stroke.weights[index] > 0) drawn.push(index);
          }
          mark(drawn);
        }
        const cell = cellOf(adding.lat, adding.lon, field.width, field.height);
        const at = cell * 4;
        pixels[at] = 255; pixels[at + 1] = 255; pixels[at + 2] = 255; pixels[at + 3] = 255;
      }
      return pixels;
    }

    function scheduleOverlay() {
      if (frame) return;
      const raf = win.requestAnimationFrame || (fn => win.setTimeout(fn, 16));
      frame = raf(() => {
        frame = 0;
        syncOverlay();
      });
    }

    /* The tint, laid over the sheet like the Sculptor's overlays: in
       degrees on the Stretched sheet, warped to any other projection. */
    function drawCloserOverlay(maps, show) {
      const stage = node('continent-stage');
      const takingInput = isOpen() && wantsMap();
      stage?.classList.toggle('continent-nations-editing', takingInput);
      const pixels = show ? overlayPixels() : null;
      const canvas = pixels && maps.projectGlobePicture({
        width: ui.field.width, height: ui.field.height, data: pixels,
      });
      if (!canvas && !takingInput) {
        maps.setToolLayer('nations', null);
        return;
      }
      maps.setToolLayer('nations', {
        framePicture: canvas ? { canvas } : null,
        pointer: takingInput ? {
          down: ({ event, place }) => startMapPress(event, place),
          move: ({ event, place }) => {
            if (!ui.stroke || !place) return false;
            extendStroke(event, place);
            return true;
          },
          up: ({ event }) => { onPointerUp(event); return true; },
        } : null,
      });
    }

    function syncOverlay() {
      const canvas = node('nations-map-overlay');
      const img = node('active-map-img');
      if (!canvas || !img) return;
      const show = isOpen() && ui.field && ui.world === worldId()
        && (ui.selected !== null || ui.stroke || ui.adding || ui.preview || nationPending().length
          || (ui.data?.waiting || []).length);
      const maps = closerMap();
      if (maps) {
        canvas.classList.add('hidden');
        drawCloserOverlay(maps, show);
        return;
      }
      node('continent-stage')?.classList.remove('continent-nations-editing');
      if (!show) {
        canvas.classList.add('hidden');
        return;
      }
      const plate = geometry()?.geoRectInLayout?.(img, context.currentGeoFrame?.() || null);
      if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
      const field = ui.field;
      const pixels = overlayPixels();
      if (!pixels) return;
      const lens = projection();
      let width = field.width;
      let height = field.height;
      let data = pixels;
      if (lens?.lensKey?.()) {
        width = Math.max(64, Math.min(2048, field.width * 2));
        height = Math.max(32, Math.round(width * plate.height / plate.width));
        data = lens.warpPixels({ data: pixels, width: field.width, height: field.height }, width, height);
      }
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      const paint = canvas.getContext('2d');
      const image = paint.createImageData(width, height);
      image.data.set(data);
      paint.putImageData(image, 0, 0);
      canvas.style.left = `${plate.left}px`;
      canvas.style.top = `${plate.top}px`;
      canvas.style.width = `${plate.width}px`;
      canvas.style.height = `${plate.height}px`;
      canvas.classList.remove('hidden');
    }

    function hideCursor() {
      ui.cursorAt = null;
      node('nations-brush-cursor')?.classList.add('hidden');
    }

    /* The brush's reach on the ground, drawn where the pointer is: its
       size on the ground, a thin ring at any zoom. Laid out at its size on
       screen as the Sculptor's brush is (map-geometry.js fitPlateOverlay),
       so its line is screen pixels wide; laid out at the plate's size, the
       zoom once made it a band as wide as a town. */
    function drawCursor(point) {
      const svg = node('nations-brush-cursor');
      const img = node('active-map-img');
      if (!svg || !img || !point || !ui.field) { hideCursor(); return; }
      ui.cursorAt = point;
      const plate = geometry()?.geoRectInLayout?.(img, context.currentGeoFrame?.() || null);
      const fraction = geometry()?.latLonToFraction?.(point.lat, point.lon);
      if (!plate || !fraction) { hideCursor(); return; }
      const degrees = ui.paint.radiusKm / (Math.PI * ui.field.radiusKm / 180);
      const stretch = projection()?.lensKey?.() ? 1 : 1 / Math.max(0.15, Math.cos(point.lat * Math.PI / 180));
      const rx = degrees * stretch * plate.width / 360;
      const ry = degrees * plate.height / 180;
      geometry().fitPlateOverlay?.(svg, plate, state.mapZoom || 1);
      svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(2)} ${plate.height.toFixed(2)}`);
      svg.innerHTML = `<ellipse cx="${(fraction.x * plate.width).toFixed(2)}" cy="${(fraction.y * plate.height).toFixed(2)}" rx="${rx.toFixed(2)}" ry="${ry.toFixed(2)}"></ellipse>`;
      svg.classList.remove('hidden');
    }

    /* ---- apply ---------------------------------------------------------- */

    async function apply() {
      const id = worldId();
      const ed = editor();
      if (!id || ui.busy) return;
      const cost = costSummary();
      if (cost.nationEdits + cost.otherEdits > 0 && ed) {
        // The Sculptor's own review, rebuild and clean-up: the same Apply as
        // its pending list, so nothing here can drift from it.
        endMode();
        await ed.applyAndResimulate();
        return;
      }
      if (!cost.waiting && cost.tongues) {
        await applyTongues();
        return;
      }
      if (!cost.waiting) return;
      ui.busy = true;
      render();
      const release = context.holdWorldDrawing?.(id);
      let followed = false;
      try {
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/civilisation`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ found_drawn: true }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('The rebuild could not start.'));
        setStatus(t('Founding the new nations: the peoples are rebuilt, the terrain is kept.'));
        followed = await context.followJob?.(id) === true;
      } catch (error) {
        setStatus(error.message);
        announce('failed', t('Nations'), error.message);
      } finally {
        if (!followed) release?.();
        ui.busy = false;
        render();
      }
    }

    /* ---- the language a nation speaks (world/realm_tongues.py) ---------- */

    /* The nations whose chosen language the names have not taken in yet:
       each waits for the names to be drawn again. */
    function tonguesPending() { return nations().filter(row => row.tongue_pending); }

    function tongueLabel(id) {
      if (!id) return '';
      return (ui.data?.tongues || []).find(row => row.id === id)?.label || id;
    }

    function shareLabel(id) {
      return t((ui.data?.tongue_shares || []).find(row => row.id === id)?.label || 'A region of it');
    }

    /* What a nation speaks, as a sentence. */
    function speaksText(family, also, share) {
      if (!family) return t('Its land chooses its language.');
      if (!also) return t('Speaks {tongue}.', { tongue: tongueLabel(family) });
      return t('Speaks {tongue}; {second} in {share}.', {
        tongue: tongueLabel(family), second: tongueLabel(also),
        share: shareLabel(share).toLowerCase(),
      });
    }

    function sameTongue(a, b) {
      const norm = row => (row && row.family
        ? JSON.stringify([row.family, row.also || null, row.also ? (row.share || 'region') : null]) : 'null');
      return norm(a) === norm(b);
    }

    /* A language is a lore edit on the nation (PATCH .../nation-tongue),
       named by the lore revision the list was read at, as a colour is. */
    async function saveTongue(row, tongue) {
      const id = worldId();
      if (!row || !id) return;
      ui.busy = true;
      render();
      try {
        let revision = ui.data?.lore_revision;
        let data = null;
        for (let tries = 0; tries < 3 && !data; tries += 1) {
          const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nation-tongue`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ value: row.value, tongue, revision }),
          });
          const answer = await response.json();
          if (response.status === 409 && answer.conflict) {
            if (!sameTongue(answer.conflict.tongue || null, row.tongue || null)) {
              throw new Error(t('{name}’s language was changed in another window. The list shows it now.', { name: row.name }));
            }
            revision = answer.conflict.revision;
            continue;
          }
          if (!response.ok) throw new Error(answer.error || t('The language could not be saved.'));
          data = answer;
        }
        if (!data) throw new Error(t('The lore kept changing in another window. Try again.'));
        if (ui.data) ui.data.lore_revision = data.revision;
        const waiting = (data.pending || []).includes(row.key);
        setStatus(waiting
          ? t('{name} is renamed in its language when the names are drawn again. Apply to do it now.', { name: row.name })
          : t('{name} speaks as it did; nothing waits.', { name: row.name }));
        await load({ force: true });
      } catch (error) {
        setStatus(error.message);
        announce('failed', t('Nation language'), error.message);
      } finally {
        ui.busy = false;
        render();
      }
    }

    /* The three choices of the selected nation's language block. */
    function readTongue(value) {
      const host = panel();
      const pick = field => host?.querySelector?.(`[data-nations-field="${field}"][data-nation="${value}"]`)?.value || '';
      const row = nation(value);
      const also = pick('tongue-also');
      const family = pick('tongue') || (also ? row?.speaks : '');
      if (!family) return null;
      return { family, also: also && also !== family ? also : null, share: pick('tongue-share') || 'region' };
    }

    /* Only languages wait: draw the names again (POST .../nation-tongues). */
    async function applyTongues() {
      const id = worldId();
      if (!id || ui.busy) return;
      ui.busy = true;
      render();
      const release = context.holdWorldDrawing?.(id);
      let followed = false;
      try {
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/nation-tongues`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('The names could not be drawn again.'));
        setStatus(t('Drawing the names again in each nation’s language: the ground and the borders are kept.'));
        followed = await context.followJob?.(id) === true;
      } catch (error) {
        setStatus(error.message);
        announce('failed', t('Nations'), error.message);
      } finally {
        if (!followed) release?.();
        ui.busy = false;
        render();
      }
    }

    function tongueOptions(selected, { blank, exclude = null } = {}) {
      const rows = (ui.data?.tongues || []).filter(row => row.id !== exclude);
      return `<option value=""${selected ? '' : ' selected'}>${escape(blank)}</option>`
        + rows.map(row => `<option value="${escape(row.id)}"${row.id === selected ? ' selected' : ''}>${escape(row.label)}${row.custom ? ` (${escape(t('your tongue'))})` : ''}</option>`).join('');
    }

    function tongueMarkup(row) {
      if (!(ui.data?.tongues || []).length) return '';
      const chosen = row.tongue || null;
      const family = chosen?.family || '';
      const also = chosen?.also || '';
      const share = chosen?.share || 'region';
      const now = speaksText(row.speaks, row.speaks_also, row.speaks_also_share);
      const shares = (ui.data?.tongue_shares || []).map(item => `<option value="${escape(item.id)}"${item.id === share ? ' selected' : ''}>${escape(t(item.label))}</option>`).join('');
      return `<div class="nations-language" role="group" aria-label="${escape(t('Language of {name}', { name: row.name }))}">
          <p class="nations-row-group" data-i18n="Language">Language</p>
          <p class="side-note">${escape(now)}${row.tongue_pending ? ` ${escape(t('After the names are drawn again: {wanted}', { wanted: speaksText(family || row.speaks, also, share) }))}` : ''}</p>
          <label>${escape(t('Speaks'))}
            <select data-tip="Choose a language spoken in this nation." data-nations-field="tongue" data-nation="${row.value}" aria-label="${escape(t('Language {name} speaks', { name: row.name }))}"${ui.busy ? ' disabled' : ''}>${tongueOptions(family, { blank: row.speaks_label && !row.tongue_built ? t('As its land gives it ({tongue})', { tongue: row.speaks_label }) : t('As its land gives it') })}</select>
          </label>
          <label>${escape(t('Also spoken'))}
            <select data-tip="Choose a language spoken in this nation." data-nations-field="tongue-also" data-nation="${row.value}" aria-label="${escape(t('Second language of {name}', { name: row.name }))}"${ui.busy ? ' disabled' : ''}>${tongueOptions(also, { blank: t('No second language'), exclude: family || row.speaks })}</select>
          </label>
          <label>${escape(t('Where the second language is spoken'))}
            <select data-nations-field="tongue-share" data-nation="${row.value}"${also && !ui.busy ? '' : ' disabled'}>${shares}</select>
          </label>
          <p class="side-note" data-i18n="Its own name, its people and every place inside its borders are named in its language; a second language takes the stretch of its ground nearest where that language is otherwise spoken.">Its own name, its people and every place inside its borders are named in its language; a second language takes the stretch of its ground nearest where that language is otherwise spoken.</p>
        </div>`;
    }

    /* ---- rendering ------------------------------------------------------ */

    function swatch(colour) {
      return `<span class="nations-swatch" style="background:${escape(colour)}" aria-hidden="true"></span>`;
    }

    function explainer() {
      return `<p class="nations-explainer" data-i18n="Click a nation to rename, remove or merge it. Names and colours change at once. New nations, painted ground, removals and merges wait under Waiting for the rebuild until you press its Apply button.">Click a nation to rename, remove or merge it. Names and colours change at once.
        New nations, painted ground, removals and merges wait under Waiting for the rebuild until you press its Apply button.</p>
        <details class="nations-why"><summary data-i18n="Why do some edits wait?">Why do some edits wait?</summary>
          <p data-i18n="A nation is the ground its capital’s people reach, so CartoVox grows every nation again from its capital, with its roads, towns, names and lore. That is a rebuild of the peoples only: the terrain, climate and rivers are kept from the last build.">A nation is the ground its capital’s people reach, so CartoVox grows every nation again
          from its capital, with its roads, towns, names and lore. That is a rebuild of the peoples only:
          the terrain, climate and rivers are kept from the last build.</p></details>${settingNote()}`;
    }

    /* A world whose realm borders or peoples are switched off grows no
       nation, whatever is added or painted: say so, and where to change it. */
    function settingNote() {
      const setting = state.activeWorldData?.realms_setting;
      if (!setting || setting.available === false) return '';
      const off = setting.civilisation === 'none'
        ? t('This world has no peoples at all, so no nation is founded.')
        : setting.build_realms === false
          ? t('Realm borders are off for this world, so no nation holds ground.') : '';
      if (!off) return '';
      return `<p class="nations-warning" role="note">${escape(off)}
        <button type="button" class="btn btn-ghost btn-sm" data-tip="Open the settings that determine whether this world generates peoples and realm borders." data-nations-action="realms" data-i18n="Change in Realms &amp; settlements">Change in Realms &amp; settlements</button></p>`;
    }

    function targetOptions(selected) {
      return nations().map(row => `<option value="${row.value}"${row.value === selected ? ' selected' : ''}>${escape(row.name)}</option>`).join('')
        + `<option value="${WILDERNESS}"${selected === WILDERNESS ? ' selected' : ''} data-i18n="Wilderness (no nation)">Wilderness (no nation)</option>`;
    }

    function modeMarkup() {
      if (ui.mode === 'add') {
        return `<div class="nations-mode" role="group" aria-label="Adding a nation" data-i18n-attrs="aria-label">
          <p data-i18n="Click the map where the new nation’s capital stands.">Click the map where the new nation’s capital stands.</p>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Return to the nation list without founding a nation." data-nations-action="cancel" data-i18n="Cancel">Cancel</button></div>`;
      }
      if (ui.mode === 'add-form' || ui.mode === 'border') {
        const adding = ui.adding || {};
        const drawing = ui.mode === 'border';
        return `<div class="nations-mode nations-new" role="group" aria-label="New nation" data-i18n-attrs="aria-label">
          <p class="nations-new-where">${escape(t('Capital at {place}', { place: `${decimalText(Math.abs(adding.lat).toFixed(1))}°${adding.lat >= 0 ? 'N' : 'S'}, ${decimalText(Math.abs(adding.lon).toFixed(1))}°${adding.lon >= 0 ? 'E' : 'W'}` }))}</p>
          <label data-i18n="Nation name">Nation name <input id="nations-new-name" type="text" maxlength="120" value="${escape(adding.name)}" autocomplete="off"></label>
          <label data-i18n="Capital name">Capital name <input id="nations-new-capital" type="text" maxlength="120" value="${escape(adding.capital)}" placeholder="Let the world name it" autocomplete="off" data-i18n-attrs="placeholder"></label>
          <label class="nations-colour-field" data-i18n="Colour">Colour <input id="nations-new-colour" type="color" value="${escape(adding.colour)}"></label>
          <p class="side-note">${escape(drawing ? t('Drag round its land on the map; let go to finish.')
            : adding.border ? t('Border drawn with {count} points. It holds exactly the land inside it.', { count: adding.border.length })
              : t('With no border it grows from its capital, like the world’s own nations.'))}</p>
          ${adding.border ? '' : powersMarkup(adding.powers || defaultPowers(powerRanges()), 'new')}
          ${adding.crowded ? `<p class="nations-warning" role="note">${escape(t('{capital}, capital of {name}, is {distance} away. Founding capitals stand at least {spacing} apart, so the new nation would take {name}’s place. Cancel and click further away to keep both.', {
            capital: adding.crowded.capital || t('The capital'), name: adding.crowded.name,
            distance: kmText(adding.crowded.km), spacing: kmText(ui.data?.capital_spacing_km) }))}</p>`
            : '<p class="side-note" data-i18n="A nation you add is one more nation: the world’s own nations keep their places, unless a capital stands too close to the new one.">A nation you add is one more nation: the world’s own nations keep their places, unless a capital stands too close to the new one.</p>'}
          <div class="nations-row-buttons">
            <button type="button" class="btn btn-ghost btn-sm" data-tip="${escape(drawing ? t('Stop tracing the border and return to the nation form.') : t('Draw the boundary that will contain the new nation.'))}" data-nations-action="${drawing ? 'cancel-border' : 'border'}">${escape(drawing ? t('Stop drawing') : adding.border ? t('Draw the border again') : t('Draw its border'))}</button>
            ${adding.border && !drawing ? '<button type="button" class="btn btn-ghost btn-sm" data-tip="Remove the drafted border so the nation can grow from its capital." data-nations-action="clear-border" data-i18n="Clear the border">Clear the border</button>' : ''}
            <button type="button" class="btn btn-primary btn-sm" data-tip="Add this proposed nation to the waiting edits for the rebuild." data-nations-action="save-new"${ui.busy || drawing ? ' disabled' : ''} data-i18n="Add the nation">Add the nation</button>
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Return to the nation list without founding a nation." data-nations-action="cancel" data-i18n="Cancel">Cancel</button>
          </div></div>`;
      }
      if (ui.mode === 'paint') {
        const target = ui.paint.target;
        return `<div class="nations-mode nations-paint" role="group" aria-label="Painting ground" data-i18n-attrs="aria-label">
          <label data-i18n="Give ground to">Give ground to <select id="nations-paint-target" data-tip="Choose who receives the ground you paint next." data-nations-field="target">${targetOptions(target)}</select></label>
          <div class="nations-shape" role="radiogroup" aria-label="How to paint" data-i18n-attrs="aria-label">
            <button type="button" class="btn btn-ghost btn-sm" role="radio" aria-checked="${ui.paint.shape === 'brush'}" data-nations-action="shape" data-tip="Paint territory along the path of the brush." data-shape="brush" data-i18n="Brush">Brush</button>
            <button type="button" class="btn btn-ghost btn-sm" role="radio" aria-checked="${ui.paint.shape === 'lasso'}" data-nations-action="shape" data-tip="Outline the territory to assign with a closed loop." data-shape="lasso" data-i18n="Lasso">Lasso</button>
          </div>
          ${ui.paint.shape === 'brush' ? `<label class="nations-brush" data-i18n="Brush size">Brush size
            <input id="nations-brush-size" type="range" min="${MIN_BRUSH_KM}" max="${MAX_BRUSH_KM}" step="25" value="${ui.paint.radiusKm}" data-nations-field="radius">
            <output for="nations-brush-size">${escape(kmText(ui.paint.radiusKm))}</output></label>`
            : '<p class="side-note" data-i18n="Drag round the ground; everything inside goes to the nation.">Drag round the ground; everything inside goes to the nation.</p>'}
          <p class="side-note" data-i18n="Drag on the map. Capitals keep their own ground and the sea is never painted.">Drag on the map. Capitals keep their own ground and the sea is never painted.</p>
          <button type="button" class="btn btn-primary btn-sm" data-tip="Finish painting and return to the nation list." data-nations-action="cancel" data-i18n="Done painting">Done painting</button></div>`;
      }
      return '';
    }

    function rowMarkup(row) {
      const selected = row.value === ui.selected;
      const settlements = selected ? (row.settlements || []).filter(place => place.id !== row.capital?.id) : [];
      const capital = row.capital?.name ? t('Capital {name}', { name: row.capital.name }) : t('No capital named');
      const merges = nations().filter(other => other.value !== row.value)
        .map(other => `<option value="${other.value}">${escape(other.name)}</option>`).join('');
      return `<li class="nations-row${selected ? ' is-selected' : ''}" data-nation="${row.value}">
        <button type="button" class="nations-row-main" data-tip="${escape(t(selected ? 'Fold the options for {name}.' : 'Show the options for {name}.', {name: row.name}))}" data-nations-action="select" data-nation="${row.value}" aria-expanded="${selected}">
          ${swatch(row.colour)}
          <span class="nations-name"><strong>${escape(row.name)}</strong><small>${escape(capital)} · ${escape(shareText(row.share))}</small></span>
          <span class="nations-origin is-${escape(row.origin)}">${escape(t(row.origin_label))}</span>
        </button>
        ${selected ? `<div class="nations-row-actions">
          <div class="nations-row-buttons">
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Centre the map on this nation’s capital." data-nations-action="show" data-nation="${row.value}" data-i18n="Show on the map">Show on the map</button>
            ${globalThis.AtlasRealmDashboard ? `<button type="button" class="btn btn-ghost btn-sm" data-tip="Open the realm dashboard to read this nation’s figures and relationships." data-nations-action="dashboard" data-nation="${row.value}" data-i18n="Dashboard">Dashboard</button>` : ''}
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Choose the name this nation will use on the map and in its records." data-nations-action="rename" data-nation="${row.value}" data-i18n="Rename">Rename</button>
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Choose a new name for this nation’s capital city." data-nations-action="rename-capital" data-nation="${row.value}"${row.capital?.id ? '' : ' disabled'} data-i18n="Rename the capital">Rename the capital</button>
            <label class="nations-colour-field" data-i18n="Colour">Colour <input type="color" value="${escape(row.colour)}" data-tip="Choose the colour used to draw this nation on the map." data-nations-field="colour" data-nation="${row.value}" aria-label="${escape(t('Colour of {name}', { name: row.name }))}"></label>
            ${row.author_colour ? `<button type="button" class="btn btn-ghost btn-sm" data-tip="Restore this nation’s original map colour." data-nations-action="reset-colour" data-nation="${row.value}" data-i18n="Map colour">Map colour</button>` : ''}
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Edit the lore entry for this nation." data-nations-action="describe" data-nation="${row.value}" data-i18n="Describe">Describe</button>
          </div>
          <p class="nations-row-group" data-i18n="Waits for the rebuild">Waits for the rebuild</p>
          <div class="nations-row-buttons">
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Mark the land this nation should control when the edits are applied." data-nations-action="paint" data-nation="${row.value}" data-i18n="Paint its ground">Paint its ground</button>
            ${merges ? `<label class="nations-merge" data-i18n="Merge into">Merge into <select data-tip="Choose the nation that will receive this nation’s territory." data-nations-field="merge" data-nation="${row.value}">${merges}</select></label>
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Queue a merger into the selected nation for review before rebuilding." data-nations-action="merge" data-nation="${row.value}"${ui.busy ? ' disabled' : ''} data-i18n="Merge">Merge</button>` : ''}
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Queue this nation for removal when you apply the waiting edits." data-nations-action="remove" data-nation="${row.value}"${ui.busy ? ' disabled' : ''} data-i18n="Remove">Remove</button>
          </div>
          ${settlements.length ? `<div class="nations-row-buttons">
            <label data-i18n="Settlement">Settlement
              <select data-nations-field="capital-destination" data-nation="${row.value}">
                ${settlements.map(place => `<option value="${escape(place.id)}">${escape(place.name)}</option>`).join('')}
              </select>
            </label>
            <button type="button" class="btn btn-ghost btn-sm" data-nations-action="make-capital" data-nation="${row.value}"${ui.busy ? ' disabled' : ''} data-i18n="Make capital">Make capital</button>
          </div>` : ''}
          ${tongueMarkup(row)}
          ${row.powers && ui.powers?.value === row.value
            ? powersMarkup(ui.powers.values, 'row', { saved: row.powers }) : ''}
          </div>` : ''}
      </li>`;
    }

    function stagedLabel(operation) {
      if (operation.action === 'make_capital') {
        return t('Make {name} the capital', { name: operation.feature_name });
      }
      return operation.feature_action_label || (operation.action === 'remove'
        ? t('Remove {name}', { name: operation.feature_name || t('a nation') }) : t('Nation edit'));
    }

    function stagedMarkup() {
      const waiting = ui.data?.waiting || [];
      const items = [...nationGroups().entries()].map(([key, members]) => {
        // A merge is named and measured by the ground it gives.
        const lead = members.find(row => row.operation.action === 'assign') || members[0];
        const label = stagedLabel(lead.operation);
        const cells = Number(lead.operation.feature_changed_cells) || 0;
        return `<li><span>${escape(label)}<small>${escape(cells ? (cells === 1 ? t('1 cell') : t('{count} cells', { count: cells })) : t('whole nation'))}</small></span>
          <button type="button" class="btn btn-ghost btn-sm" data-nations-action="undo" data-group="${escape(key)}" data-i18n="Undo">Undo</button></li>`;
      });
      const founded = waiting.map(row => `<li><span>${swatch(row.colour || '#999999')}${escape(t('Found {name}', { name: row.name }))}
          <small>${escape(row.capital ? t('capital {name}', { name: row.capital }) : t('capital named by the world'))}${row.border ? ` · ${escape(t('with its border'))}` : ''}</small></span>
          <button type="button" class="btn btn-ghost btn-sm" data-nations-action="remove-waiting" data-name="${escape(row.name)}" data-i18n="Remove">Remove</button></li>`);
      // A roster nation whose new claim parameters the rebuild has not grown.
      founded.push(...powersPending().map(row => `<li><span>${swatch(row.colour)}${escape(t('Grow {name} with its new claim', { name: row.name }))}
          <small>${escape(POWER_KEYS.map(key => `${powerLabel(key)} ${powerText(key, row.powers[key])}`).join(' · '))}</small></span>
          <button type="button" class="btn btn-ghost btn-sm" data-nations-action="undo-powers" data-nation="${row.value}" data-i18n="Undo">Undo</button></li>`));
      // A nation whose new language the names have not taken in.
      founded.push(...tonguesPending().map(row => `<li><span>${swatch(row.colour)}${escape(t('Rename {name} in its language', { name: row.name }))}
          <small>${escape(speaksText(row.tongue?.family || row.speaks, row.tongue?.also, row.tongue?.share))}</small></span>
          <button type="button" class="btn btn-ghost btn-sm" data-nations-action="undo-tongue" data-nation="${row.value}" data-i18n="Undo">Undo</button></li>`));
      if (!items.length && !founded.length) {
        return '<p class="side-note nations-empty" data-i18n="No nation edits are waiting; the edits below are other Sculpt changes.">No nation edits are waiting; the edits below are other Sculpt changes.</p>';
      }
      return `<ol class="nations-staged" aria-label="Waiting for the rebuild" data-i18n-attrs="aria-label">${founded.join('')}${items.join('')}</ol>`;
    }

    function applyMarkup() {
      const cost = costSummary();
      const words = applyText(cost);
      const total = cost.nationEdits + cost.waiting + cost.otherEdits + cost.tongues;
      return `<div class="nations-apply">
        <button type="button" class="btn btn-primary nations-apply-button" data-nations-action="apply"${total && !ui.busy ? '' : ' disabled'}>${escape(words.label)}</button>
        ${words.note ? `<p class="side-note">${escape(words.note)}</p>` : ''}
        ${cost.nationEdits ? '<button type="button" class="btn btn-ghost btn-sm" data-nations-action="discard" data-i18n="Discard the waiting edits">Discard the waiting edits</button>' : ''}
      </div>`;
    }

    /* What waits for the rebuild, and the one button that applies it,
       above the list so a long list never hides it. */
    function waitingMarkup() {
      const cost = costSummary();
      if (!cost.nationEdits && !cost.waiting && !cost.otherEdits && !cost.tongues) return '';
      return `<section class="nations-section nations-waiting" aria-label="Waiting for the rebuild" data-i18n-attrs="aria-label">
          <h4 data-i18n="Waiting for the rebuild">Waiting for the rebuild</h4>${stagedMarkup()}${applyMarkup()}</section>`;
    }

    function listMarkup() {
      const filter = ui.filter.trim().toLowerCase();
      const rows = [...nations()].sort((a, b) => b.share - a.share || a.value - b.value)
        .filter(row => !filter || row.name.toLowerCase().includes(filter)
          || String(row.capital?.name || '').toLowerCase().includes(filter));
      const search = nations().length > 8
        ? `<input type="search" class="nations-filter" data-nations-field="filter" value="${escape(ui.filter)}" placeholder="Find a nation or capital" aria-label="Find a nation" data-i18n-attrs="placeholder aria-label">` : '';
      if (!nations().length) {
        return `<p class="side-note nations-empty" data-i18n="This world has no nations yet. Add one: click where its capital stands and name it.">This world has no nations yet. Add one: click where its capital stands and name it.</p>`;
      }
      return `${search}<ul class="nations-list" aria-label="Nations on this world" data-i18n-attrs="aria-label">${rows.map(rowMarkup).join('')}</ul>
        ${rows.length ? '' : '<p class="side-note" data-i18n="No nation or capital matches that.">No nation or capital matches that.</p>'}
        <p class="side-note nations-wild">${swatch('#767a6c')}${escape(t('Wilderness · {share}', { share: shareText(ui.data?.wilderness?.share) }))}</p>`;
    }

    /* The panel is redrawn whole on every change; the keyboard keeps its
       place through it (shared-helpers.js keepFocus). */
    function render() {
      const host = body();
      if (!host) return;
      const keep = globalThis.AtlasHelpers?.keepFocus;
      if (keep) keep(host, () => draw(host));
      else draw(host);
    }

    function draw(host) {
      // What is typed into a new nation's form survives a redraw.
      if (ui.adding && node('nations-new-name')) readAddForm();
      if (!worldId()) {
        host.innerHTML = '<p class="side-note nations-empty" data-i18n="Open a saved world to see and edit its nations.">Open a saved world to see and edit its nations.</p>';
        syncButtons();
        return;
      }
      if (ui.error && !ui.data) {
        host.innerHTML = `<p class="side-note nations-empty">${escape(ui.error)}</p>
          <button type="button" class="btn btn-ghost btn-sm" data-nations-action="reload" data-i18n="Try again">Try again</button>`;
        syncButtons();
        return;
      }
      if (!ui.data) {
        host.innerHTML = '<p class="side-note nations-empty" data-i18n="Reading this world’s nations…">Reading this world’s nations…</p>';
        syncButtons();
        return;
      }
      host.innerHTML = `${explainer()}
        ${modeMarkup()}
        ${waitingMarkup()}
        <section class="nations-section" aria-label="Nations" data-i18n-attrs="aria-label">${listMarkup()}</section>
        <div class="nations-tools">
          <button type="button" class="btn btn-primary btn-sm" data-tip="Choose a name, colour and territory for a new nation." data-nations-action="add"${ui.busy ? ' disabled' : ''} data-i18n="Add a nation">Add a nation</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Mark the land this nation should control when the edits are applied." data-nations-action="paint"${nations().length ? '' : ' disabled'} data-i18n="Paint ground">Paint ground</button>
          ${ui.undo.length ? '<button type="button" class="btn btn-ghost btn-sm" data-nations-action="undo-colour" data-i18n="Undo colour">Undo colour</button>' : ''}
        </div>`;
      syncButtons();
      scheduleOverlay();
    }

    function syncButtons() {
      const button = node('btn-nations');
      button?.setAttribute?.('aria-pressed', String(isOpen()));
      const line = node('nations-status');
      if (line && line.textContent !== ui.status) line.textContent = ui.status;
    }

    /* ---- events --------------------------------------------------------- */

    function onClick(event) {
      const control = event.target?.closest?.('[data-nations-action]');
      if (!control || !panel()?.contains(control) || control.disabled) return;
      const action = control.dataset.nationsAction;
      const value = control.dataset.nation === undefined ? null : Number(control.dataset.nation);
      if (action === 'select') {
        ui.selected = ui.selected === value ? null : value;
        startPowers(ui.selected === null ? null : nation(ui.selected));
        render();
      } else if (action === 'rename') rename(value, 'nation');
      else if (action === 'rename-capital') rename(value, 'capital');
      else if (action === 'make-capital') {
        const destination = body()?.querySelector('[data-nations-field="capital-destination"]');
        makeCapital(value, destination?.value);
      } else if (action === 'reset-colour') recolour(value, null);
      else if (action === 'undo-colour') undoInstant();
      else if (action === 'describe') {
        const row = nation(value);
        if (row) context.describe?.(row.lore_id);
      } else if (action === 'show') {
        const row = nation(value);
        if (row?.capital?.lat !== null && row?.capital?.lat !== undefined) {
          context.focusMap?.(row.capital.lat, row.capital.lon, row.name);
        }
      } else if (action === 'dashboard') {
        const row = nation(value);
        if (row) {
          globalThis.AtlasRealmDashboard?.open({
            document: doc, fetch: transport.fetch, worldId: worldId(), realm: row.key || `C${row.value + 1}`, name: row.name,
          });
        }
      } else if (action === 'paint') startPaint(value);
      else if (action === 'shape') {
        ui.paint.shape = control.dataset.shape === 'lasso' ? 'lasso' : 'brush';
        hideCursor();
        render();
      } else if (action === 'add') startAdd();
      else if (action === 'border') startBorder();
      else if (action === 'cancel-border') { ui.mode = 'add-form'; ui.stroke = null; render(); }
      else if (action === 'clear-border') { readAddForm(); ui.adding.border = null; render(); schedulePreview(); }
      else if (action === 'save-powers') savePowers();
      else if (action === 'reset-powers') { startPowers(nation(ui.powers?.value)); render(); }
      else if (action === 'undo-powers') {
        const row = nation(value);
        if (row?.powers_built) savePowers({ ...row.powers_built }, row);
      }
      else if (action === 'undo-tongue') {
        const row = nation(value);
        if (row) saveTongue(row, row.tongue_built || null);
      }
      else if (action === 'save-new') saveNew();
      else if (action === 'cancel') { endMode(); setStatus(''); render(); }
      else if (action === 'merge') {
        const select = panel().querySelector(`[data-nations-field="merge"][data-nation="${value}"]`);
        const into = Number(select?.value);
        const from = nation(value);
        const to = nation(into);
        if (from && to) stage({ action: 'merge', nation: from.value, into: to.value });
      } else if (action === 'remove') {
        if (nation(value)) stage({ action: 'remove', nation: value });
      } else if (action === 'undo') undoStaged(control.dataset.group);
      else if (action === 'discard') discardStaged();
      else if (action === 'remove-waiting') removeWaiting(control.dataset.name);
      else if (action === 'apply') apply();
      else if (action === 'reload') load({ force: true });
      else if (action === 'realms') win.AtlasEditorBridge?.realms?.reveal?.();
    }

    function onInput(event) {
      const field = event.target?.dataset?.nationsField;
      if (!field || !panel()?.contains(event.target)) return;
      if (field === 'radius') {
        ui.paint.radiusKm = Math.max(MIN_BRUSH_KM, Math.min(MAX_BRUSH_KM, Number(event.target.value) || DEFAULT_BRUSH_KM));
        const output = event.target.parentElement?.querySelector?.('output');
        if (output) output.textContent = kmText(ui.paint.radiusKm);
      } else if (field === 'filter') {
        ui.filter = String(event.target.value || '');
        render();
      } else if (field === 'power') {
        // Moved in place, so the slider keeps the pointer; the preview
        // follows once it settles.
        const key = event.target.dataset.power;
        if (!POWER_KEYS.includes(key)) return;
        const [, low, high] = powerRanges()[key] || POWER_RANGES[key];
        const number = Math.max(low, Math.min(high, Number(event.target.value)));
        const values = event.target.dataset.scope === 'new' ? ui.adding?.powers : ui.powers?.values;
        if (!values || !Number.isFinite(number)) return;
        values[key] = number;
        const output = event.target.parentElement?.querySelector?.('output');
        if (output) output.textContent = powerText(key, number);
        if (event.target.dataset.scope !== 'new') {
          const saved = nation(ui.powers?.value)?.powers;
          const changed = saved && !samePowers(values, saved);
          panel()?.querySelectorAll?.('[data-nations-action="save-powers"], [data-nations-action="reset-powers"]')
            .forEach(button => { button.disabled = !changed || (button.dataset.nationsAction === 'save-powers' && ui.busy); });
        }
        schedulePreview();
      }
    }

    function onChange(event) {
      const field = event.target?.dataset?.nationsField;
      if (!field || !panel()?.contains(event.target)) return;
      if (field === 'target') {
        ui.paint.target = event.target.value === WILDERNESS ? WILDERNESS : Number(event.target.value);
        if (ui.paint.target !== WILDERNESS) ui.selected = ui.paint.target;
        render();
      } else if (field === 'colour') {
        recolour(Number(event.target.dataset.nation), event.target.value);
      } else if (field === 'tongue' || field === 'tongue-also' || field === 'tongue-share') {
        const row = nation(Number(event.target.dataset.nation));
        const wanted = row ? readTongue(row.value) : null;
        if (row && !sameTongue(wanted, row.tongue || null)) saveTongue(row, wanted);
      }
    }

    function open() {
      const host = panel();
      if (!host) return;
      context.claimPanel?.('nations-panel');
      host.classList.remove('hidden');
      syncButtons();
      render();
      load();
      if (!watch) {
        // A rebuild, a restore or another world: read the nations again.
        watch = win.setInterval(() => {
          if (!isOpen()) return;
          if (ui.world !== worldId() || (ui.data && ui.revision !== revision())) load({ force: true });
        }, 1200);
      }
    }

    function close() {
      endMode();
      panel()?.classList.add('hidden');
      if (watch) { win.clearInterval(watch); watch = 0; }
      syncButtons();
      scheduleOverlay();
    }

    function toggle() {
      if (isOpen()) close(); else open();
    }

    function init() {
      if (initialized) return controller;
      const host = panel();
      if (!host) return controller;
      initialized = true;
      listen(node('btn-nations'), 'click', toggle);
      listen(node('btn-close-nations'), 'click', close);
      listen(host, 'click', onClick);
      listen(host, 'input', onInput);
      listen(host, 'change', onChange);
      listen(host, 'keydown', event => {
        if (event.key === 'Enter' && ui.mode === 'add-form'
            && event.target?.closest?.('#nations-new-name, #nations-new-capital')) {
          event.preventDefault();
          saveNew();
        }
      });
      // The map swallows presses for panning; the panel keeps its own.
      ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
        listen(host, type, event => event.stopPropagation());
      });
      const container = node('map-container');
      listen(container, 'pointerdown', onPointerDown, true);
      listen(container, 'click', onClickCapture, true);
      listen(win, 'pointermove', onPointerMove);
      listen(win, 'pointerup', onPointerUp);
      listen(win, 'pointercancel', onPointerUp);
      listen(doc, 'keydown', onKey, true);
      listen(doc, 'cartovox:pending-edits', () => { if (isOpen()) render(); });
      listen(doc, 'cartovox:map-turned', scheduleOverlay);
      listen(doc, 'cartovox:own-map', () => {
        hideCursor();
        if (wantsMap()) endMode();
        scheduleOverlay();
      });
      // A zoom refits the brush ring to the screen where it stands.
      listen(doc, 'cartovox:map-moved', () => { if (ui.cursorAt) drawCursor(ui.cursorAt); });
      listen(win, 'resize', scheduleOverlay);
      listen(node('active-map-img'), 'load', scheduleOverlay);
      return controller;
    }

    function dispose() {
      for (const [target, type, handler, options] of listeners.splice(0)) {
        target.removeEventListener?.(type, handler, options);
      }
      if (watch) { win.clearInterval(watch); watch = 0; }
      initialized = false;
    }

    const controller = {
      init, dispose, open, close, toggle, render, load, sync: scheduleOverlay,
      startAdd, startPaint, makeCapital, apply, isOpen,
      // A new nation with its capital at a place: the map click, without the map.
      addAt: (lat, lon) => { startAdd(); placeCapital({ lat: Number(lat), lon: Number(lon) }); },
      select: value => {
        ui.selected = value === null ? null : Number(value);
        startPowers(ui.selected === null ? null : nation(ui.selected));
        render();
      },
      state: () => ({ ...ui, field: undefined, grid: undefined }),
    };
    return controller;
  }

  return {
    create, parseField, shareText, durationText, applyText, peoplesEdit, isNationEdit,
    distanceKm, crowdedBy, kmText,
    previewField, tintPixels, hexToRgb, cellOf, footprintCells, territoryCells, thin,
    powerText, samePowers, defaultPowers,
    WILDERNESS, RELEASED, POWER_KEYS,
  };
}));
