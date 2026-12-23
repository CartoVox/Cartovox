/* CartoVox authored tectonic plan, map editor, preflight and audit controller. */
(function attachAtlasTectonicDirector(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTectonicDirector = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function tectonicDirectorModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps the device's own, as toLocaleString() wrote it.
    const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
    const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
    // The plate map's words in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\|[a-z][a-z0-9-]*$/, '').replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    const APPLIED_STORE = 'cartovox.tectonicIntent';
    const DRAFT_STORE = 'cartovox.tectonicIntentDraft';
    const MAP_RECT = { left: 0, top: 0, width: 1000, height: 500 };
    const MAP_TOOLS = new Set([
      'select', 'plate', 'craton', 'motion', 'margin', 'delete',
    ]);

    function emptyDocument() {
      return { name: '', plates: [], cratons: [], margins: [], hotspots: [] };
    }

    function cloneDocument(value) {
      const source = value && typeof value === 'object' ? value : {};
      const rows = key => Array.isArray(source[key])
        ? JSON.parse(JSON.stringify(source[key])) : [];
      return {
        name: String(source.name || ''),
        plates: rows('plates'),
        cratons: rows('cratons'),
        margins: rows('margins'),
        hotspots: rows('hotspots'),
        // Which plate map the regions below came from (its file's hash),
        // so a different map starts its regions afresh.
        ...(source.guide_key ? { guide_key: String(source.guide_key) } : {}),
      };
    }

    /* A region of an imported plate map, as a plate of the plan: the map
       draws it, the plan gives it a name and a motion. */
    function isGuidePlate(plate) {
      return Number.isInteger(plate?.guide_region);
    }

    function guidePlateId(region) {
      return `plate-map-${region + 1}`;
    }

    /* The plate map's regions the build moves: a bearing, a speed or a
       margin given; a name alone moves nothing. */
    function movingGuidePlates(plates, margins) {
      const numeric = value => value !== null && value !== undefined && value !== ''
        && Number.isFinite(Number(value));
      const named = new Set(margins.flatMap(margin => [margin.first, margin.second]));
      return new Set(plates.filter(plate => isGuidePlate(plate) && (named.has(plate.id)
        || numeric(plate.drift_bearing_deg) || numeric(plate.speed_cm_yr)
        || (numeric(plate.speed_scale) && Number(plate.speed_scale) !== 1))).map(plate => plate.id));
    }

    /* A relative speed against the generator's own middle plate speed
       (0.6 to 3.2 degrees per Myr, about 21 cm/yr on an Earth-sized
       world), so a speed in cm/yr and a speed scale compare. */
    const SCALE_CM_YR = 21;

    /* The plan with the plate map's regions as its plates. The same map
       keeps the names and motions given to its regions; another map, or
       none, drops them, with every margin that named them. */
    function adoptGuide(document, guide) {
      const regions = guide?.regions || [];
      const same = Boolean(guide) && (!document.guide_key || document.guide_key === guide.key);
      const kept = new Map(same ? document.plates.filter(isGuidePlate)
        .map(plate => [plate.guide_region, plate]) : []);
      const plates = regions.map(region => {
        const before = kept.get(region.id) || {};
        return { ...before, id: guidePlateId(region.id),
          name: before.name || `Plate ${region.id + 1}`,
          lat: region.lat, lon: region.lon, guide_region: region.id };
      });
      document.plates = [...plates, ...document.plates.filter(plate => !isGuidePlate(plate))];
      const ids = new Set(document.plates.map(plate => plate.id));
      document.margins = document.margins.filter(
        margin => ids.has(margin.first) && ids.has(margin.second));
      if (guide) document.guide_key = guide.key;
      else delete document.guide_key;
      return document;
    }

    /* What two regions' motions do along the edge they share, point by
       point: the solver's own rule, a rigid rotation about the pole that
       carries each region's seed along its bearing. */
    const RADIANS = Math.PI / 180;
    function unit(lat, lon) {
      return [Math.cos(lat * RADIANS) * Math.cos(lon * RADIANS),
        Math.cos(lat * RADIANS) * Math.sin(lon * RADIANS), Math.sin(lat * RADIANS)];
    }
    function cross(a, b) {
      return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    }
    function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
    function along(lat, lon, bearing) {
      const east = [-Math.sin(lon * RADIANS), Math.cos(lon * RADIANS), 0];
      const north = [-Math.sin(lat * RADIANS) * Math.cos(lon * RADIANS),
        -Math.sin(lat * RADIANS) * Math.sin(lon * RADIANS), Math.cos(lat * RADIANS)];
      const b = bearing * RADIANS;
      return north.map((value, index) => value * Math.cos(b) + east[index] * Math.sin(b));
    }
    function rotation(plate, bearing, speed) {
      const seed = unit(plate.lat, plate.lon);
      const pole = cross(seed, along(plate.lat, plate.lon, bearing));
      const size = Math.hypot(...pole) || 1;
      return pole.map(value => value / size * speed);
    }

    /* 'converge', 'diverge', 'transform', or null where either side's
       motion is still simulated. Within 45 degrees of straight across the
       edge it closes or opens; otherwise the two slide past. */
    function edgeMotion(first, second, point) {
      if (!first || !second) return null;
      const where = unit(point[0], point[1]);
      const relative = cross(first, where).map((value, index) => value - cross(second, where)[index]);
      const across = along(point[0], point[1], point[2]);
      const normal = dot(relative, across);
      const sideways = dot(relative, cross(where, across));
      if (Math.hypot(normal, sideways) < 1e-9) return null;
      if (Math.abs(normal) >= Math.abs(sideways)) return normal > 0 ? 'converge' : 'diverge';
      return 'transform';
    }

    function finite(value) {
      return value !== null && value !== undefined && value !== ''
        && Number.isFinite(Number(value));
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const request = context.fetch;
      const storage = context.storage || {
        getItem: () => null,
        setItem: () => {},
      };
      const geometry = context.mapGeometry || null;
      const escapeHtml = context.escapeHtml || (value => String(value));
      const renderNote = context.renderNote || ((text, kind) => {
        const node = doc.createElement?.('p') || { textContent: '' };
        node.className = `render-note render-note-${kind}`;
        node.textContent = text;
        return node;
      });
      const MouseEventCtor = context.MouseEvent || win.MouseEvent;
      const now = context.now || (() => Date.now());
      const random = context.random || (() => Math.random());
      const ownedListeners = [];
      const renderedListeners = [];
      const director = {
        catalog: null,
        doc: emptyDocument(),
        applied: emptyDocument(),
        undo: [],
        mapTool: 'select',
        selected: null,
        selectedPlates: new Set(),
        // What the author has typed into Batch edit. Ticking a plate redraws
        // the stage, so the fields read from here rather than starting blank.
        batchValues: { continental: '', drift_bearing_deg: '', speed_scale: '' },
        marginStart: null,
        drag: null,
        suppressMapClick: false,
        preflight: null,
        activeStage: null,
        // The imported plate map, when Import has one: its regions, the
        // edges they share and its picture (setGuide).
        guide: null,
      };
      let initialized = false;
      let catalogPromise = null;
      let catalogVersion = 0;
      let checkVersion = 0;
      let auditVersion = 0;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function listenRendered(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        renderedListeners.push({ target, type, handler, options });
      }

      function clearRenderedListeners() {
        while (renderedListeners.length) {
          const listener = renderedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      function loadStoredDocument() {
        try {
          const saved = JSON.parse(storage.getItem(APPLIED_STORE) || 'null');
          const draft = JSON.parse(storage.getItem(DRAFT_STORE) || 'null');
          director.applied = cloneDocument(saved || emptyDocument());
          director.doc = cloneDocument(draft || director.applied);
        } catch (error) {
          director.applied = emptyDocument();
          director.doc = emptyDocument();
        }
        director.undo = [];
        director.selected = null;
        director.selectedPlates.clear();
      }

      function documentsMatch() {
        return JSON.stringify(director.doc) === JSON.stringify(director.applied);
      }

      function pruneSelection() {
        const ids = new Set(director.doc.plates.map(plate => plate.id));
        director.selectedPlates.forEach(id => {
          if (!ids.has(id)) director.selectedPlates.delete(id);
        });
        if (director.selected && !entry(director.selected.kind, director.selected.id)) {
          director.selected = null;
        }
      }

      function pendingChanges() {
        const parts = [];
        for (const kind of ['plates', 'cratons', 'margins', 'hotspots']) {
          const before = new Map(director.applied[kind].map(item => [item.id, item]));
          const after = new Map(director.doc[kind].map(item => [item.id, item]));
          const added = [...after.keys()].filter(id => !before.has(id)).length;
          const removed = [...before.keys()].filter(id => !after.has(id)).length;
          const edited = [...after].filter(([id, item]) => before.has(id)
            && JSON.stringify(item) !== JSON.stringify(before.get(id))).length;
          // Each count said whole, so every language words its own plural.
          const words = {
            plates: { added: [t('1 plate added'), t('{count} plates added', { count: added })],
              edited: [t('1 plate edited'), t('{count} plates edited', { count: edited })],
              removed: [t('1 plate removed'), t('{count} plates removed', { count: removed })] },
            cratons: { added: [t('1 shield added'), t('{count} shields added', { count: added })],
              edited: [t('1 shield edited'), t('{count} shields edited', { count: edited })],
              removed: [t('1 shield removed'), t('{count} shields removed', { count: removed })] },
            margins: { added: [t('1 margin added'), t('{count} margins added', { count: added })],
              edited: [t('1 margin edited'), t('{count} margins edited', { count: edited })],
              removed: [t('1 margin removed'), t('{count} margins removed', { count: removed })] },
            hotspots: { added: [t('1 hotspot added'), t('{count} hotspots added', { count: added })],
              edited: [t('1 hotspot edited'), t('{count} hotspots edited', { count: edited })],
              removed: [t('1 hotspot removed'), t('{count} hotspots removed', { count: removed })] },
          }[kind];
          for (const [count, action] of [[added, 'added'], [edited, 'edited'], [removed, 'removed']]) {
            if (count) parts.push(words[action][count === 1 ? 0 : 1]);
          }
        }
        if (director.doc.name !== director.applied.name) parts.push(t('plan renamed'));
        return parts;
      }

      function selectPlate(id, selected = true) {
        if (!entry('plates', id)) return;
        if (selected) director.selectedPlates.add(id);
        else director.selectedPlates.delete(id);
        render();
      }

      function batchEditPlates(values = {}) {
        pruneSelection();
        const patch = {};
        if (values.continental === true || values.continental === false
            || values.continental === 'auto') patch.continental = values.continental;
        for (const [key, min, max] of [
          ['drift_bearing_deg', 0, 359], ['speed_scale', 0.1, 4],
        ]) {
          if (values[key] === undefined || values[key] === '') continue;
          if (!finite(values[key]) || Number(values[key]) < min || Number(values[key]) > max) {
            return { ok: false, message: key === 'speed_scale'
              ? t('Speed must be between {min} and {max}.', { min, max })
              : t('Bearing must be between {min} and {max}.', { min, max }) };
          }
          patch[key] = Number(values[key]);
        }
        if (!director.selectedPlates.size || !Object.keys(patch).length) {
          return { ok: false, message: t('Select plates and choose at least one change.') };
        }
        const before = snapshot();
        director.doc.plates.filter(plate => director.selectedPlates.has(plate.id))
          .forEach(plate => Object.entries(patch).forEach(([key, value]) => {
            if (value === 'auto') delete plate[key];
            else plate[key] = value;
          }));
        const changed = JSON.stringify(before) !== JSON.stringify(director.doc);
        commit(before, { message: t('Updated {count} selected plates in the unapplied draft. Check, then use this plan.', { count: director.selectedPlates.size }) });
        return { ok: true, changed };
      }

      function saveDraft() {
        try {
          storage.setItem(DRAFT_STORE, JSON.stringify(director.doc));
        } catch (error) { /* private mode; this session still remains editable */ }
      }

      function saveApplied() {
        try {
          storage.setItem(APPLIED_STORE, JSON.stringify(director.applied));
          storage.setItem(DRAFT_STORE, JSON.stringify(director.doc));
        } catch (error) { /* private mode; this session still remains editable */ }
      }

      function documentForServer(source = director.doc) {
        const placed = rows => rows.filter(
          row => finite(row.lat) && finite(row.lon));
        let plates = placed(source.plates);
        let cratons = placed(source.cratons);
        let margins = source.margins
          .filter(margin => margin.first && margin.second && margin.kind);
        if (director.guide) {
          // The map draws its plates: only its regions go, and only those
          // given a motion, a margin or a name of their own (the saved
          // world's plate legend reads it). None given is no plan at all,
          // so a map left to the simulation is built exactly as before.
          const guided = new Set(plates.filter(isGuidePlate).map(plate => plate.id));
          margins = margins.filter(margin => guided.has(margin.first) && guided.has(margin.second));
          const moving = movingGuidePlates(plates, margins);
          plates = plates.filter(plate => isGuidePlate(plate) && (moving.has(plate.id)
            || (plate.name && plate.name !== `Plate ${plate.guide_region + 1}`)));
          cratons = [];
        } else {
          // Regions of a map that is no longer attached are not seeds.
          plates = plates.filter(plate => !isGuidePlate(plate));
          const kept = new Set(plates.map(plate => plate.id));
          margins = margins.filter(margin => kept.has(margin.first) && kept.has(margin.second));
        }
        return {
          name: source.name || '',
          cratons,
          plates,
          hotspots: placed(source.hotspots),
          margins: margins.map(margin => ({
            id: margin.id,
            name: margin.name || '',
            between: [margin.first, margin.second],
            kind: margin.kind,
          })),
        };
      }

      /* Import reports its plate map here (or null when it has none). The
         regions become the plan's plates at once, in the draft and the
         applied plan alike: adopting the map is not an edit to apply, and
         with no motion given the plan asks nothing of the build. */
      function setGuide(guide) {
        const next = guide && Array.isArray(guide.regions) && guide.regions.length
          ? { key: String(guide.key || guide.filename || ''), filename: String(guide.filename || ''),
            regions: guide.regions, edges: Array.isArray(guide.edges) ? guide.edges : [],
            picture: String(guide.picture || '') }
          : null;
        const had = director.guide;
        // Adopted into the stored plan, never over it.
        if (!initialized) loadStoredDocument();
        director.guide = next;
        if (!next && !had && !director.doc.plates.some(isGuidePlate)
            && !director.applied.plates.some(isGuidePlate)) return payload();
        adoptGuide(director.doc, next);
        adoptGuide(director.applied, next);
        director.undo = [];
        pruneSelection();
        invalidateCheck();
        saveApplied();
        if (initialized && director.catalog) render();
        return payload();
      }

      /* A motion arrow drawn on Import's plate page: a region's bearing and
         speed in cm/yr, or null to leave it simulated. Taken into the draft
         and the applied plan at once, as the map itself is. */
      function setGuideMotion(region, motion) {
        if (!director.guide) return null;
        [director.doc, director.applied].forEach((source) => {
          const plate = source.plates.find(row => isGuidePlate(row) && row.guide_region === region);
          if (!plate) return;
          if (motion) {
            plate.drift_bearing_deg = Math.round(Number(motion.bearing_deg) * 10) / 10;
            plate.speed_cm_yr = Math.round(Number(motion.speed_cm_yr) * 10) / 10;
            delete plate.speed_scale;
          } else {
            delete plate.drift_bearing_deg;
            delete plate.speed_cm_yr;
          }
        });
        invalidateCheck();
        saveApplied();
        if (initialized && director.catalog) render();
        return payload();
      }

      /* The arrows given so far, by region id. */
      function guideMotions() {
        const out = new Map();
        director.applied.plates.filter(isGuidePlate).forEach((plate) => {
          if (finite(plate.drift_bearing_deg) && finite(plate.speed_cm_yr)) {
            out.set(plate.guide_region, { bearing_deg: Number(plate.drift_bearing_deg),
              speed_cm_yr: Number(plate.speed_cm_yr) });
          }
        });
        return out;
      }

      function payloadFor(source) {
        const value = documentForServer(source);
        return value.plates.length || value.cratons.length || value.hotspots.length
          ? value : null;
      }

      function payload() {
        return payloadFor(director.applied);
      }

      const trackWork = (task, options) => Helpers.trackWork(task, options);

      async function loadCatalog() {
        if (director.catalog) return director.catalog;
        if (catalogPromise) return catalogPromise;
        const version = ++catalogVersion;
        catalogPromise = (async () => {
          const response = await request('/api/tectonic-director');
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || t('Tectonic Director could not load'));
          }
          if (version === catalogVersion) director.catalog = data;
          return data;
        })();
        try {
          return await catalogPromise;
        } finally {
          catalogPromise = null;
        }
      }

      function snapshot() {
        return cloneDocument(director.doc);
      }

      function invalidateCheck() {
        checkVersion += 1;
        director.preflight = null;
        const problems = doc.getElementById?.('director-problems');
        if (problems) problems.innerHTML = '';
        updateStages();
      }

      function problemSubjects(kind) {
        const ids = new Set();
        (director.preflight?.problems || []).forEach(problem => {
          (problem.subjects || []).forEach(subject => {
            if (subject.kind === kind) ids.add(subject.id);
          });
        });
        return ids;
      }

      function setMapStatus(message) {
        const status = doc.getElementById?.('director-map-status');
        if (status) status.textContent = t(message);
      }

      function updateDraftUI(message = '') {
        const dirty = !documentsMatch();
        doc.getElementById?.('director-panel')?.classList?.toggle('is-dirty', dirty);
        const undo = doc.getElementById?.('btn-director-undo');
        const reset = doc.getElementById?.('btn-director-reset');
        const apply = doc.getElementById?.('btn-director-apply');
        const clear = doc.getElementById?.('btn-director-clear');
        if (undo) undo.disabled = !director.undo.length;
        if (reset) reset.disabled = !dirty;
        if (apply) apply.disabled = !dirty;
        if (clear) clear.disabled = !payloadFor(director.doc);
        const status = doc.getElementById?.('director-apply-state');
        if (status) {
          status.textContent = t(message || (dirty
            ? 'Unapplied draft — generation still uses the last applied tectonic plan.'
            : 'Draft matches the applied tectonic plan.'));
        }
        const summary = doc.getElementById?.('director-pending-changes');
        if (summary) {
          const changes = pendingChanges();
          summary.textContent = changes.length
            ? t('Pending: {changes}. Check, then use this plan.', { changes: changes.join(' · ') })
            : t('No pending tectonic changes.');
        }
      }

      function commit(before, options = {}) {
        if (JSON.stringify(before) === JSON.stringify(director.doc)) return;
        director.undo.push(cloneDocument(before));
        pruneSelection();
        if (director.undo.length > (globalThis.AtlasUndoDepth?.steps?.(50) ?? 50)) director.undo.shift();
        invalidateCheck();
        saveDraft();
        if (options.render !== false) render();
        else {
          count();
          renderMap();
        }
        updateDraftUI(options.message
          || 'Draft changed; run Check before building, then apply it.');
      }

      function undo() {
        const prior = director.undo.pop();
        if (!prior) return;
        director.doc = cloneDocument(prior);
        pruneSelection();
        invalidateCheck();
        saveDraft();
        render();
        updateDraftUI('Undid the last tectonic draft edit.');
      }

      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        Helpers.confirmThen(context.requestConfirmation, options, action);
      }

      function resetDraft() {
        if (documentsMatch()) return;
        director.undo.push(snapshot());
        director.doc = cloneDocument(director.applied);
        invalidateCheck();
        director.selected = null;
        director.selectedPlates.clear();
        director.marginStart = null;
        saveDraft();
        render();
        updateDraftUI('Draft reset to the last applied tectonic plan.');
      }

      function clearDraft() {
        const before = snapshot();
        director.doc = emptyDocument();
        director.selectedPlates.clear();
        director.selected = null;
        director.marginStart = null;
        commit(before, {
          message: 'Cleared the draft; the last applied plan still controls generation.',
        });
        const problems = doc.getElementById?.('director-problems');
        if (problems) problems.innerHTML = '';
      }

      function clearAll() {
        director.doc = emptyDocument();
        director.applied = emptyDocument();
        director.undo = [];
        director.selected = null;
        director.selectedPlates.clear();
        director.marginStart = null;
        invalidateCheck();
        saveApplied();
        render();
        updateDraftUI(
          'Tectonic draft and applied plan returned to generated defaults.');
        return true;
      }

      function reload() {
        loadStoredDocument();
        invalidateCheck();
        if (initialized) render();
        return payload();
      }

      function plateOptions() {
        return [{ value: '', label: '—' }].concat(
          director.doc.plates.map(plate => ({
            value: plate.id,
            label: plate.name || plate.id,
          })));
      }

      const fields = {
        cratons: [
          { key: 'name', label: 'Shield name', placeholder: 'shield name' },
          { key: 'lat', label: 'Latitude', type: 'number', min: -90, max: 90,
            step: 0.1, placeholder: 'lat' },
          { key: 'lon', label: 'Longitude', type: 'number', min: -180, max: 180,
            step: 0.1, placeholder: 'lon' },
          { key: 'radius_km', label: 'Relative radius', type: 'number', min: 150,
            max: 6000, step: 50, placeholder: 'radius km' },
        ],
        plates: [
          { key: 'name', label: 'Plate name', placeholder: 'plate name' },
          { key: 'lat', label: 'Latitude', type: 'number', min: -90, max: 90,
            step: 0.1, placeholder: 'lat' },
          { key: 'lon', label: 'Longitude', type: 'number', min: -180, max: 180,
            step: 0.1, placeholder: 'lon' },
        ],
        margins: [
          { key: 'name', label: 'Margin name', placeholder: 'margin name' },
          { key: 'first', label: 'First plate', options: plateOptions },
          { key: 'second', label: 'Second plate', options: plateOptions },
          { key: 'kind', label: 'Margin kind', options: () =>
            (director.catalog?.margin_kinds || []).map(entry => ({
              value: entry.id, label: entry.label,
            })) },
        ],
        hotspots: [
          { key: 'name', label: 'Plume name', placeholder: 'plume name' },
          { key: 'lat', label: 'Latitude', type: 'number', min: -90, max: 90,
            step: 0.1, placeholder: 'lat' },
          { key: 'lon', label: 'Longitude', type: 'number', min: -180, max: 180,
            step: 0.1, placeholder: 'lon' },
          { key: 'chain_length', label: 'Track links', type: 'number', min: 1,
            max: 24, placeholder: 'links' },
        ],
        motion: [
          { key: 'name', label: 'Plate name', placeholder: 'plate name' },
          { key: 'drift_bearing_deg', type: 'number', min: 0, max: 359,
            label: 'Drift bearing in degrees', placeholder: 'bearing°' },
          { key: 'speed_scale', type: 'number', step: 0.1, min: 0.1, max: 4,
            label: 'Speed multiplier', placeholder: 'speed ×' },
        ],
      };

      function row(kind, entry, index, rowFields) {
        const card = doc.createElement('div');
        card.className = 'director-row';
        card.dataset.directorKind = kind;
        card.dataset.directorId = entry.id;
        card.classList.toggle('has-conflict', problemSubjects(kind).has(entry.id));
        if (kind === 'plates') {
          const label = doc.createElement('label');
          label.className = 'director-plate-selection';
          const checkbox = doc.createElement('input');
          checkbox.type = 'checkbox';
          checkbox.checked = director.selectedPlates.has(entry.id);
          checkbox.setAttribute('aria-label', t('Select {name} for batch editing', { name: entry.name || entry.id }));
          checkbox.dataset.directorPlateSelect = entry.id;
          listenRendered(checkbox, 'change', () => {
            const checked = checkbox.checked;
            selectPlate(entry.id, checked);
            const stage = director.activeStage || 'plates';
            Array.from(doc.getElementById?.(`director-stage-${stage}`)
              ?.querySelectorAll?.('[data-director-plate-select]') || [])
              .find(node => node.dataset.directorPlateSelect === entry.id)?.focus?.();
          });
          label.appendChild(checkbox);
          const text = doc.createElement('span');
          text.textContent = t('Select');
          label.appendChild(text);
          card.appendChild(label);
          const region = isGuidePlate(entry)
            ? director.guide?.regions?.find(row => row.id === entry.guide_region) : null;
          if (region?.colour?.length === 3) {
            // The region's own colour on the author's plate map.
            const swatch = doc.createElement('span');
            swatch.className = 'director-plate-swatch';
            swatch.setAttribute('aria-hidden', 'true');
            swatch.style?.setProperty?.('--plate-colour', `rgb(${region.colour.map(Number).join(', ')})`);
            card.appendChild(swatch);
          }
        }
        rowFields.forEach((field) => {
          let control;
          if (field.options) {
            control = doc.createElement('select');
            field.options().forEach((option) => {
              const node = doc.createElement('option');
              node.value = option.value;
              node.textContent = option.label;
              control.appendChild(node);
            });
            control.value = entry[field.key] ?? '';
          } else {
            control = doc.createElement('input');
            control.type = field.type || 'text';
            if (field.type === 'number') {
              if (field.min !== undefined) control.min = String(field.min);
              if (field.max !== undefined) control.max = String(field.max);
              if (field.step !== undefined) control.step = String(field.step);
            }
            control.placeholder = t(field.placeholder || field.key);
            control.value = entry[field.key] ?? '';
            if (isGuidePlate(entry) && (field.key === 'lat' || field.key === 'lon')) {
              // Where the region's own ground puts its seed.
              control.disabled = true;
            }
            if (isGuidePlate(entry) && field.key === 'drift_bearing_deg') {
              control.placeholder = t('simulated');
            }
          }
          const fieldLabel = t(field.label || field.placeholder || field.key);
          control.title = fieldLabel;
          control.setAttribute(
            'aria-label', `${entry.name || entry.id || kind} — ${fieldLabel}`);
          listenRendered(control, 'change', () => {
            const before = snapshot();
            const raw = control.value;
            if (raw === '') delete entry[field.key];
            else entry[field.key] = field.type === 'number' ? Number(raw) : raw;
            commit(before);
          });
          card.appendChild(control);
        });
        if (isGuidePlate(entry)) return card;
        const remove = doc.createElement('button');
        remove.type = 'button';
        remove.className = 'icon-btn';
        remove.textContent = '×';
        remove.title = t('Remove {name}', { name: entry.name || entry.id });
        remove.setAttribute('aria-label', remove.title);
        listenRendered(remove, 'click', () => {
          const touching = kind === 'plates'
            ? director.doc.margins.filter(margin => margin.first === entry.id || margin.second === entry.id).length : 0;
          confirmThen({
            eyebrow: 'Tectonic Director',
            title: t('Remove {name}?', { name: entry.name || entry.id }),
            description: touching
              ? (touching === 1
                ? t('The 1 margin touching this plate go with it. Undo brings them back.')
                : t('The {count} margins touching this plate go with it. Undo brings them back.', { count: touching }))
              : t('Undo brings it back.'),
            confirmLabel: 'Remove',
          }, () => {
            const before = snapshot();
            director.doc[kind].splice(index, 1);
            if (kind === 'plates') {
              director.doc.margins = director.doc.margins.filter(
                margin => margin.first !== entry.id && margin.second !== entry.id);
            }
            commit(before);
          });
        });
        card.appendChild(remove);
        return card;
      }

      function newId(kind) {
        return `${kind.slice(0, -1)}-${now().toString(36)}-`
          + Math.floor(random() * 1e4).toString(36);
      }

      function entry(kind, id) {
        return (director.doc[kind] || []).find(item => item.id === id) || null;
      }

      function mapPoint(event) {
        const svg = doc.getElementById?.('director-map');
        if (!svg || !geometry) return null;
        return geometry.pointToLatLon(
          svg.getBoundingClientRect(), event.clientX, event.clientY,
          { clamp: true });
      }

      function projected(point) {
        return geometry.latLonToPoint(
          MAP_RECT, Number(point.lat), Number(point.lon));
      }

      function geoLines(points, className, attributes = '') {
        return geometry.greatCircleSegments(points).map(segment => {
          const value = segment.map(point => {
            const target = projected(point);
            return `${target.x.toFixed(2)},${target.y.toFixed(2)}`;
          }).join(' ');
          return `<polyline class="${className}" ${attributes} points="${value}"></polyline>`;
        }).join('');
      }

      function graticuleMarkup() {
        const lines = [];
        for (let longitude = -150; longitude <= 150; longitude += 30) {
          const x = (longitude + 180) / 360 * 1000;
          lines.push(`<line class="director-graticule" x1="${x}" y1="0" x2="${x}" y2="500"></line>`);
        }
        for (let latitude = -60; latitude <= 60; latitude += 30) {
          const y = (90 - latitude) / 180 * 500;
          const extra = latitude === 0 ? ' director-equator' : '';
          lines.push(`<line class="director-graticule${extra}" x1="0" y1="${y}" x2="1000" y2="${y}"></line>`);
        }
        return lines.join('')
          + '<text class="director-map-label" x="12" y="28">90°N</text>'
          + '<text class="director-map-label" x="12" y="488">90°S</text>';
      }

      function marginMarkup() {
        const conflicts = problemSubjects('margins');
        return director.doc.margins.map(margin => {
          const first = entry('plates', margin.first);
          const second = entry('plates', margin.second);
          if (!first || !second || !finite(first.lat) || !finite(first.lon)
              || !finite(second.lat) || !finite(second.lon)) return '';
          const id = escapeHtml(margin.id);
          const kindClass = margin.kind === 'diverge' ? ' is-diverge'
            : margin.kind === 'transform' ? ' is-transform' : '';
          const conflictClass = conflicts.has(margin.id) ? ' has-conflict' : '';
          const attributes = `data-director-kind="margins" data-director-id="${id}"`;
          return geoLines([first, second], 'director-margin-hit', attributes)
            + geoLines([first, second],
              `director-margin-line${kindClass}${conflictClass}`, attributes);
        }).join('');
      }

      function resolvedPlate(id) {
        return (director.preflight?.intent?.plates || []).find(
          plate => plate.id === id) || null;
      }

      function motionMarkup() {
        if (director.mapTool !== 'motion'
            || director.selected?.kind !== 'plates') return '';
        const plate = entry('plates', director.selected.id);
        if (!plate) return '';
        const resolved = resolvedPlate(plate.id);
        const bearing = finite(plate.drift_bearing_deg)
          ? Number(plate.drift_bearing_deg)
          : finite(resolved?.drift_bearing_deg)
            ? Number(resolved.drift_bearing_deg) : 90;
        const speed = Math.max(0.1, Math.min(4,
          finite(plate.speed_scale) ? Number(plate.speed_scale) : 1));
        const end = geometry.destinationPoint(plate, bearing, speed * 12);
        const target = projected(end);
        const line = geoLines([plate, end], 'director-motion-line');
        return line
          + `<circle class="director-motion-handle" data-director-handle="${escapeHtml(plate.id)}" `
          + `cx="${target.x.toFixed(2)}" cy="${target.y.toFixed(2)}" r="11">`
          + `<title>${escapeHtml(t('{bearing}° · {speed}× speed', { bearing: bearing.toFixed(0), speed: decimalText(speed.toFixed(1)) }))}</title></circle>`;
      }

      function seedMarkup(kind, item, index) {
        if (!finite(item.lat) || !finite(item.lon)) return '';
        const target = projected(item);
        const selected = (director.selected?.kind === kind
          && director.selected.id === item.id)
          || (kind === 'plates' && director.selectedPlates.has(item.id));
        const marginStart = kind === 'plates' && director.marginStart === item.id;
        const conflict = problemSubjects(kind).has(item.id);
        const region = kind === 'plates' && isGuidePlate(item)
          ? director.guide?.regions?.find(row => row.id === item.guide_region) : null;
        // With a plate map attached, a free seed or a shield is not used.
        const setAside = Boolean(director.guide) && !region;
        const classes = [
          'director-seed', kind === 'cratons' ? 'is-craton' : 'is-plate',
          region ? 'is-guide' : '', setAside ? 'is-set-aside' : '',
          selected ? 'is-selected' : '', marginStart ? 'is-margin-start' : '',
          conflict ? 'has-conflict' : '',
        ].filter(Boolean).join(' ');
        const label = item.name
          || (kind === 'plates' ? `Plate ${index + 1}` : `Shield ${index + 1}`);
        const colour = region?.colour?.length === 3
          ? ` style="--plate-colour: rgb(${region.colour.map(Number).join(', ')})"` : '';
        const shape = kind === 'cratons'
          ? '<path class="director-seed-shape" d="M0 -13 L13 0 L0 13 L-13 0 Z"></path>'
          : `<circle class="director-seed-shape" r="13"${colour}></circle>`;
        return `<g class="${classes}" data-director-kind="${kind}" `
          + `data-director-id="${escapeHtml(item.id)}" tabindex="0" role="button" `
          + `aria-pressed="${String(selected)}" `
          + `aria-label="${escapeHtml(label)}, ${decimalText(unsignedZero(Number(item.lat).toFixed(1)))} degrees latitude, `
          + `${decimalText(unsignedZero(Number(item.lon).toFixed(1)))} degrees longitude" `
          + `transform="translate(${target.x.toFixed(2)} ${target.y.toFixed(2)})">`
          + `${shape}<text x="18" y="-15">${escapeHtml(label)}</text></g>`;
      }

      function mapInstruction(tool = director.mapTool) {
        if (tool === 'plate') return 'Click the canvas to add a plate seed.';
        if (tool === 'craton') {
          return 'Click the canvas to add an ancient shield nucleus.';
        }
        if (tool === 'motion') {
          return director.selected?.kind === 'plates'
            ? 'Drag the gold handle to set this plate’s bearing and relative speed.'
            : 'Select a plate seed, then drag its bearing and speed handle.';
        }
        if (tool === 'margin') {
          return director.marginStart
            ? 'Choose the second plate for this margin.'
            : 'Choose the first plate, then the second.';
        }
        if (tool === 'delete') {
          return 'Choose a seed or margin to delete from the draft.';
        }
        return 'Select plate checkboxes for batch edits. Shift-click a plate marker to add or remove it from the selection.';
      }

      /* Each region's rotation as the build will hold it: its own bearing,
         or the one Check resolved from its margins; null while simulated. */
      function regionRotation(plate) {
        if (!plate) return null;
        const bearing = finite(plate.drift_bearing_deg) ? Number(plate.drift_bearing_deg)
          : finite(resolvedPlate(plate.id)?.drift_bearing_deg)
            ? Number(resolvedPlate(plate.id).drift_bearing_deg) : null;
        if (bearing === null || !finite(plate.lat) || !finite(plate.lon)) return null;
        const speed = finite(plate.speed_cm_yr) ? Number(plate.speed_cm_yr)
          : (finite(plate.speed_scale) ? Number(plate.speed_scale) : 1) * SCALE_CM_YR;
        return rotation(plate, bearing, speed);
      }

      /* The edges the map's regions share, each point marked with what the
         two motions do there; grey where either is still simulated. */
      function guideEdges() {
        if (!director.guide) return [];
        const plates = new Map(director.doc.plates.filter(isGuidePlate)
          .map(plate => [plate.guide_region, plate]));
        return director.guide.edges.map((edge) => {
          const [first, second] = edge.between.map(id => plates.get(id));
          const motions = [regionRotation(first), regionRotation(second)];
          const points = (edge.points || []).map(point => ({
            point, motion: edgeMotion(motions[0], motions[1], point) }));
          const counts = { converge: 0, diverge: 0, transform: 0 };
          points.forEach(({ motion }) => { if (motion) counts[motion] += 1; });
          const known = counts.converge + counts.diverge + counts.transform;
          const main = known ? Object.keys(counts).reduce(
            (best, key) => (counts[key] > counts[best] ? key : best), 'converge') : null;
          return { edge, first, second, points, main,
            share: known ? counts[main] / known : 0 };
        });
      }

      function guideMarkup() {
        if (!director.guide) return '';
        const picture = director.guide.picture
          ? `<image class="director-guide-picture" href="${escapeHtml(director.guide.picture)}" `
            + 'x="0" y="0" width="1000" height="500" preserveAspectRatio="none"></image>' : '';
        const marks = guideEdges().flatMap(({ points }) => points.map(({ point, motion }) => {
          const target = projected({ lat: point[0], lon: point[1] });
          return `<circle class="director-edge-mark is-${motion || 'simulated'}" `
            + `cx="${target.x.toFixed(1)}" cy="${target.y.toFixed(1)}" r="4"></circle>`;
        })).join('');
        return picture + marks;
      }

      function renderMap() {
        renderGuide();
        const svg = doc.getElementById?.('director-map');
        if (!svg || !geometry) return;
        const plates = director.doc.plates.map(
          (item, index) => seedMarkup('plates', item, index)).join('');
        const cratons = director.doc.cratons.map(
          (item, index) => seedMarkup('cratons', item, index)).join('');
        svg.innerHTML = guideMarkup() + graticuleMarkup() + marginMarkup() + motionMarkup()
          + plates + cratons;
        const conflictCount = (director.preflight?.problems || []).length;
        const canvasValues = { plates: director.doc.plates.length,
          cratons: director.doc.cratons.length, margins: director.doc.margins.length,
          conflicts: conflictCount };
        svg.setAttribute('aria-label', conflictCount
          ? t('Tectonic coordinate canvas with {plates} plate seeds, {cratons} craton nuclei and {margins} margins; {conflicts} checked conflicts', canvasValues)
          : t('Tectonic coordinate canvas with {plates} plate seeds, {cratons} craton nuclei and {margins} margins', canvasValues));
        Array.from(doc.querySelectorAll?.('[data-director-map-tool]') || [])
          .forEach(button => {
            button.setAttribute('aria-pressed', String(button.dataset.directorMapTool === director.mapTool));
            button.dataset.tip = t(mapInstruction(button.dataset.directorMapTool));
          });
        setMapStatus(conflictCount
          ? (conflictCount === 1
            ? t('1 checked conflict highlighted. {instruction}', { instruction: t(mapInstruction()) })
            : t('{count} checked conflicts highlighted. {instruction}', { count: conflictCount, instruction: t(mapInstruction()) }))
          : mapInstruction());
      }

      const EDGE_WORDS = {
        converge: '{first} and {second} converge along {share}% of their {km} km edge.',
        diverge: '{first} and {second} pull apart along {share}% of their {km} km edge.',
        transform: '{first} and {second} slide past each other along {share}% of their {km} km edge.',
      };

      /* The plate map, said in words beside the map: where its plates come
         from, what is set aside, and what each shared edge does with the
         motions given so far. */
      function renderGuide() {
        const host = doc.getElementById?.('director-guide');
        if (!host) return;
        const guide = director.guide;
        host.hidden = !guide;
        if (!guide) {
          host.innerHTML = '';
          return;
        }
        const aside = director.doc.plates.filter(plate => !isGuidePlate(plate)).length
          + director.doc.cratons.length;
        const edges = guideEdges();
        const read = edges.filter(row => row.main);
        const waiting = edges.length - read.length;
        const unchecked = director.doc.margins.length && !director.preflight;
        host.innerHTML = `
          <p><strong>${escapeHtml(t('Plates from your plate map'))}</strong> ${escapeHtml(t(
            '{file}: {count} regions. Each region is one plate. Give one a drift bearing and speed under Motion, or join two with a margin; a region with neither keeps a simulated motion.',
            { file: guide.filename, count: guide.regions.length }))}</p>
          ${aside ? `<p class="director-guide-aside">${escapeHtml(aside === 1
            ? t('1 free plate seed or ancient shield is set aside while the plate map is in use.')
            : t('{count} free plate seeds and ancient shields are set aside while the plate map is in use.', { count: aside }))}</p>` : ''}
          <p class="director-edge-legend" aria-hidden="true">${['converge', 'diverge', 'transform', 'simulated']
            .map(kind => `<span class="director-edge-key is-${kind}">${escapeHtml(t({
              converge: 'Converging', diverge: 'Pulling apart', transform: 'Sliding past',
              simulated: 'Simulated' }[kind]))}</span>`).join('')}</p>
          ${read.length ? `<ul class="director-edge-list">${read.map(row => `<li class="is-${row.main}">${escapeHtml(t(
            EDGE_WORDS[row.main], { first: row.first?.name || '', second: row.second?.name || '',
              share: Math.round(row.share * 100), km: deviceNumber(Number(row.edge.length_km || 0)) }))}</li>`).join('')}</ul>` : ''}
          ${waiting ? `<p class="director-guide-waiting">${escapeHtml(waiting === 1
            ? t('1 shared edge waits on a simulated motion.')
            : t('{count} shared edges wait on a simulated motion.', { count: waiting }))}</p>` : ''}
          ${unchecked ? `<p class="director-guide-waiting">${escapeHtml(t('Check before building to preview the margins you set.'))}</p>` : ''}`;
      }

      function selectMapTool(tool) {
        if (!MAP_TOOLS.has(tool)) return;
        director.mapTool = tool;
        director.marginStart = null;
        if (tool !== 'motion' && director.selected?.kind === 'margins') {
          director.selected = null;
        }
        renderMap();
      }

      function removeMapEntry(kind, id) {
        if (!['plates', 'cratons', 'margins'].includes(kind)) return;
        if (kind === 'plates' && isGuidePlate(entry('plates', id))) {
          setMapStatus(t('A region of your plate map stays a plate. Clear its bearing to leave its motion simulated.'));
          return;
        }
        const before = snapshot();
        director.doc[kind] = director.doc[kind].filter(item => item.id !== id);
        if (kind === 'plates') {
          director.doc.margins = director.doc.margins.filter(
            margin => margin.first !== id && margin.second !== id);
        }
        director.selected = null;
        director.marginStart = null;
        commit(before, { message: 'Removed the selected tectonic draft item.' });
      }

      function addMapSeed(kind, point) {
        const before = snapshot();
        const collection = kind === 'plate' ? 'plates' : 'cratons';
        const number = director.doc[collection].length + 1;
        const item = {
          id: newId(collection),
          name: `${kind === 'plate' ? 'Plate' : 'Shield'} ${number}`,
          lat: Number(point.lat.toFixed(2)),
          lon: Number(point.lon.toFixed(2)),
        };
        if (collection === 'cratons') item.radius_km = 1400;
        director.doc[collection].push(item);
        director.selected = { kind: collection, id: item.id };
        commit(before, { message: t('Added {name} to the unapplied draft.', { name: item.name }) });
      }

      function addMapMargin(plateId) {
        if (!director.marginStart) {
          director.marginStart = plateId;
          director.selected = { kind: 'plates', id: plateId };
          renderMap();
          return;
        }
        if (director.marginStart === plateId) {
          setMapStatus('Choose a different second plate for the margin.');
          return;
        }
        const kind = doc.getElementById?.('director-map-margin-kind')?.value
          || 'converge';
        const duplicate = director.doc.margins.find(margin => margin.kind === kind
          && new Set([margin.first, margin.second]).size === 2
          && [margin.first, margin.second].includes(director.marginStart)
          && [margin.first, margin.second].includes(plateId));
        if (duplicate) {
          director.selected = { kind: 'margins', id: duplicate.id };
          director.marginStart = null;
          renderMap();
          setMapStatus('That pair already has this margin kind.');
          return;
        }
        const before = snapshot();
        const first = entry('plates', director.marginStart);
        const second = entry('plates', plateId);
        const margin = {
          id: newId('margins'),
          name: `${first?.name || director.marginStart} — ${second?.name || plateId}`,
          first: director.marginStart,
          second: plateId,
          kind,
        };
        director.doc.margins.push(margin);
        director.marginStart = null;
        director.selected = { kind: 'margins', id: margin.id };
        commit(before, { message: 'Added a plate margin to the unapplied draft.' });
      }

      function handleMapClick(event) {
        if (director.suppressMapClick) {
          director.suppressMapClick = false;
          return;
        }
        const target = event.target.closest?.('[data-director-kind]');
        const kind = target?.dataset.directorKind;
        const id = target?.dataset.directorId;
        if (director.mapTool === 'plate' || director.mapTool === 'craton') {
          if (director.guide) {
            setMapStatus(t('Your plate map draws the plates. Give its regions motions or margins instead.'));
            return;
          }
          const point = mapPoint(event);
          if (point) addMapSeed(director.mapTool, point);
          return;
        }
        if (director.mapTool === 'delete') {
          if (kind && id) removeMapEntry(kind, id);
          return;
        }
        if (director.mapTool === 'margin') {
          if (kind === 'plates' && id) addMapMargin(id);
          else setMapStatus(
            'Margins connect two plate seeds; choose a plate marker.');
          return;
        }
        if (['plates', 'cratons', 'margins'].includes(kind)) {
          if (kind === 'plates' && (event.shiftKey || event.ctrlKey || event.metaKey)) {
            selectPlate(id, !director.selectedPlates.has(id));
            return;
          }
          director.selected = { kind, id };
        } else director.selected = null;
        renderMap();
      }

      function handleMapPointerDown(event) {
        if (event.shiftKey || event.ctrlKey || event.metaKey) return;
        const svg = doc.getElementById?.('director-map');
        const handle = event.target.closest?.('[data-director-handle]');
        const target = event.target.closest?.('[data-director-kind]');
        if (handle && director.mapTool === 'motion') {
          director.drag = {
            type: 'motion', kind: 'plates', id: handle.dataset.directorHandle,
            before: snapshot(), pointerId: event.pointerId, changed: false,
          };
        } else if (director.mapTool === 'select'
            && ['plates', 'cratons'].includes(target?.dataset.directorKind)) {
          director.selected = {
            kind: target.dataset.directorKind,
            id: target.dataset.directorId,
          };
          // A region's seed is where its own ground puts it; it does not move.
          if (isGuidePlate(entry('plates', target.dataset.directorId))) {
            renderMap();
            return;
          }
          director.drag = {
            type: 'seed', kind: target.dataset.directorKind,
            id: target.dataset.directorId, before: snapshot(),
            pointerId: event.pointerId, changed: false,
          };
        } else return;
        svg?.setPointerCapture?.(event.pointerId);
        event.preventDefault();
      }

      function handleMapPointerMove(event) {
        const drag = director.drag;
        if (!drag || drag.pointerId !== event.pointerId) return;
        const point = mapPoint(event);
        const item = entry(drag.kind, drag.id);
        if (!point || !item) return;
        if (drag.type === 'seed') {
          item.lat = Number(point.lat.toFixed(2));
          item.lon = Number(point.lon.toFixed(2));
        } else {
          const bearing = geometry.initialBearingDegrees(item, point);
          const angleDegrees = geometry.centralAngleRadians(item, point)
            * 180 / Math.PI;
          item.drift_bearing_deg = Number(bearing.toFixed(1));
          item.speed_scale = Number(Math.max(
            0.1, Math.min(4, angleDegrees / 12)).toFixed(2));
          // The handle's speed is relative; an arrow's cm/yr would win over it.
          delete item.speed_cm_yr;
        }
        drag.changed = true;
        renderMap();
      }

      function handleMapPointerUp(event) {
        const svg = doc.getElementById?.('director-map');
        const drag = director.drag;
        if (!drag || drag.pointerId !== event.pointerId) return;
        try {
          svg?.releasePointerCapture?.(event.pointerId);
        } catch (error) { /* the browser may already have released it */ }
        director.drag = null;
        if (!drag.changed) return;
        director.suppressMapClick = true;
        commit(drag.before, {
          message: drag.type === 'motion'
            ? 'Updated plate bearing and speed in the unapplied draft.'
            : 'Moved a tectonic seed in the unapplied draft.',
        });
      }

      function handleMapPointerCancel(event) {
        if (director.drag?.pointerId !== event.pointerId) return;
        if (director.drag.changed) {
          director.doc = cloneDocument(director.drag.before);
        }
        director.drag = null;
        render();
      }

      function handleMapKeydown(event) {
        const target = event.target.closest?.('[data-director-kind]');
        if ((event.key === 'Enter' || event.key === ' ') && target) {
          event.preventDefault();
          if (MouseEventCtor) {
            target.dispatchEvent(new MouseEventCtor('click', { bubbles: true,
              shiftKey: event.shiftKey, ctrlKey: event.ctrlKey, metaKey: event.metaKey }));
            Array.from(doc.getElementById?.('director-map')
              ?.querySelectorAll?.('[data-director-kind]') || []).find(node =>
              node.dataset.directorKind === target.dataset.directorKind
              && node.dataset.directorId === target.dataset.directorId)?.focus?.();
          }
          return;
        }
        if (event.key === 'Escape') {
          director.selected = null;
          director.selectedPlates.clear();
          director.marginStart = null;
          render();
          return;
        }
        if ((event.key === 'Delete' || event.key === 'Backspace')
            && director.selected) {
          event.preventDefault();
          removeMapEntry(director.selected.kind, director.selected.id);
        }
      }

      // These are collapsible controls, not a second sequence of steps.
      // Keep the row mounted while switching so keyboard focus stays put.
      function updateStages() {
        const host = doc.getElementById?.('director-stages');
        for (const button of host?.querySelectorAll?.('[data-director-stage]') || []) {
          button.setAttribute('aria-expanded', String(
            director.activeStage === button.dataset.directorStage));
        }
        for (const panel of host?.querySelectorAll?.('[data-director-stage-panel]') || []) {
          panel.hidden = director.activeStage !== panel.dataset.directorStagePanel;
        }
        const problems = doc.getElementById?.('director-problems');
        if (problems) {
          problems.hidden = director.activeStage !== 'audit';
          if (!director.preflight && !problems.textContent) {
            problems.textContent = t('Not checked.');
          }
        }
        const badge = doc.getElementById?.('director-conflict-count');
        if (badge) {
          const count = director.preflight?.problems?.length || 0;
          badge.textContent = String(count);
          badge.hidden = count === 0;
        }
      }

      function openStage(id) {
        director.activeStage = id;
        updateStages();
      }

      function renderBatchControls(block) {
        const group = doc.createElement('fieldset');
        group.className = 'director-batch';
        const legend = doc.createElement('legend');
        legend.textContent = t('Batch edit · {count} plates selected', { count: director.selectedPlates.size });
        group.appendChild(legend);
        const actions = doc.createElement('div');
        actions.className = 'director-batch-actions';
        for (const [label, select] of [['Select all plates', true], ['Clear selection', false]]) {
          const button = doc.createElement('button');
          button.type = 'button';
          button.className = 'btn btn-ghost btn-sm';
          button.textContent = t(label);
          listenRendered(button, 'click', () => {
            director.selectedPlates = new Set(select ? director.doc.plates.map(plate => plate.id) : []);
            render();
          });
          actions.appendChild(button);
        }
        group.appendChild(actions);
        const controls = {};
        for (const [key, title, options] of [
          // A plate map's crust is its coastline's: land is continental.
          ...(director.guide ? [] : [['continental', 'Crust', [['', 'Keep existing crust'], ['true', 'Continental'], ['false', 'Oceanic'], ['auto', 'Generated crust']]]]),
          ['drift_bearing_deg', 'Bearing (0–359°)', null],
          ['speed_scale', 'Speed (0.1–4×)', null],
        ]) {
          const label = doc.createElement('label');
          const text = doc.createElement('span');
          text.textContent = t(title);
          label.appendChild(text);
          const input = doc.createElement(options ? 'select' : 'input');
          input.dataset.directorBatchField = key;
          input.setAttribute('aria-label', t('Batch {setting}', { setting: t(title) }));
          if (options) {
            for (const [value, text] of options) {
              const option = doc.createElement('option');
              option.value = value;
              option.textContent = t(text);
              input.appendChild(option);
            }
          } else {
            input.type = 'number';
            input.placeholder = t('Keep existing');
            input.min = key === 'speed_scale' ? '0.1' : '0';
            input.max = key === 'speed_scale' ? '4' : '359';
            input.step = '0.1';
          }
          input.value = director.batchValues[key] ?? '';
          listenRendered(input, options ? 'change' : 'input', () => { director.batchValues[key] = input.value; });
          controls[key] = input;
          label.appendChild(input);
          group.appendChild(label);
        }
        const status = doc.createElement('p');
        status.className = 'side-note';
        status.setAttribute('role', 'status');
        status.textContent = t('Blank fields keep each plate’s value. Changes stay in the draft until you check and use this plan.');
        const apply = doc.createElement('button');
        apply.type = 'button';
        apply.className = 'btn btn-ghost btn-sm';
        apply.textContent = t('Change selected plates');
        apply.dataset.disabledHint = 'Select one or more plates on the map first.';
        apply.disabled = !director.selectedPlates.size;
        listenRendered(apply, 'click', () => {
          const values = Object.fromEntries(Object.entries(controls).map(([key, input]) => [key, input.value]));
          if (!values.continental) delete values.continental;
          else if (values.continental !== 'auto') values.continental = values.continental === 'true';
          const result = batchEditPlates(values);
          if (!result.ok) status.textContent = result.message;
        });
        group.append(apply, status);
        block.appendChild(group);
      }

      function render() {
        const host = doc.getElementById?.('director-stages');
        const catalog = director.catalog;
        if (!host || !catalog) return;
        pruneSelection();
        clearRenderedListeners();
        host.innerHTML = '';
        const navigation = doc.createElement('div');
        navigation.className = 'director-stage-nav';
        navigation.setAttribute('role', 'group');
        navigation.setAttribute('aria-label', t('Tectonic settings'));
        host.appendChild(navigation);
        const pending = doc.createElement('p');
        pending.id = 'director-pending-changes';
        pending.className = 'director-pending-changes';
        pending.setAttribute('role', 'status');
        host.appendChild(pending);
        // "Plates" and "Motion" alone are the atlas plates and animation;
        // these tabs name their tectonic meaning.
        const labels = { cratons: 'Shields', plates: 'Plates|tectonic', margins: 'Margins',
          hotspots: 'Hotspots', motion: 'Motion|tectonic', audit: 'Conflicts' };
        catalog.stages.forEach((stage) => {
          const toggle = doc.createElement('button');
          toggle.type = 'button';
          toggle.className = 'director-stage-toggle';
          toggle.id = `director-stage-toggle-${stage.id}`;
          toggle.dataset.directorStage = stage.id;
          if (stage.what) toggle.dataset.tip = t(stage.what);
          toggle.textContent = t(labels[stage.id] || stage.label);
          toggle.setAttribute('aria-controls', `director-stage-${stage.id}${
            stage.id === 'audit' ? ' director-problems' : ''}`);
          listenRendered(toggle, 'click', () => openStage(
            director.activeStage === stage.id ? null : stage.id));
          if (stage.id === 'audit') {
            const badge = doc.createElement('span');
            badge.id = 'director-conflict-count';
            badge.className = 'director-conflict-count';
            badge.hidden = true;
            toggle.appendChild(badge);
          }
          navigation.appendChild(toggle);
          const block = doc.createElement('section');
          block.className = 'director-stage';
          block.id = `director-stage-${stage.id}`;
          block.dataset.directorStagePanel = stage.id;
          block.setAttribute('aria-labelledby', toggle.id);
          const head = doc.createElement('h5');
          head.textContent = stage.label;
          // The stage's limit is the one thing its controls cannot say, so
          // it is the stage's hover note; what the stage does is its label.
          const limit = doc.createElement('p');
          limit.className = 'side-note director-limit';
          limit.textContent = stage.honest_limit;
          block.append(head, limit);

          if (stage.id === 'audit') {
            host.appendChild(block);
            return;
          }

          const kind = stage.id === 'motion' ? 'plates' : stage.id;
          if (kind === 'plates') renderBatchControls(block);
          const rows = doc.createElement('div');
          rows.className = 'director-rows';
          director.doc[kind].forEach((item, index) => {
            rows.appendChild(row(
              kind, item, index, fields[stage.id === 'motion' ? 'motion' : kind]));
          });
          block.appendChild(rows);

          if (stage.id === 'motion') {
            if (!director.doc.plates.length) {
              const empty = doc.createElement('p');
              empty.className = 'side-note';
              empty.textContent = t('Place a plate seed first.');
              block.appendChild(empty);
            }
          } else if (!(director.guide && (kind === 'plates' || kind === 'cratons'))) {
            // A plate map draws every plate; nothing is added beside it.
            const add = doc.createElement('button');
            add.type = 'button';
            add.className = 'btn btn-ghost btn-sm';
            add.textContent = {
              plates: t('Add plate'), cratons: t('Add shield'), margins: t('Add margin'), hotspots: t('Add hotspot'),
            }[kind] || t('Add {item}', { item: stage.label.toLowerCase().replace(/s$/, '') });
            listenRendered(add, 'click', () => {
              const before = snapshot();
              director.doc[kind].push({ id: newId(kind) });
              commit(before);
            });
            block.appendChild(add);
          }
          host.appendChild(block);
        });

        const note = doc.getElementById?.('director-note');
        if (note) note.textContent = catalog.note ? t(catalog.note) : '';
        updateStages();
        count();
        renderMap();
        updateDraftUI();
      }

      function count() {
        const label = doc.getElementById?.('director-count');
        if (!label) return;
        const parts = [];
        const many = (number, one, more) => (number === 1 ? one : more);
        if (director.doc.cratons.length && !director.guide) {
          const count = director.doc.cratons.length;
          parts.push(many(count, t('1 shield'), t('{count} shields', { count })));
        }
        if (director.guide) {
          // Moved first: the brief index reads this line's first number.
          parts.push(t('{moving} of {count} plate map regions given a motion', {
            moving: movingGuidePlates(director.doc.plates, documentForServer().margins
              .map(margin => ({ first: margin.between[0], second: margin.between[1] }))).size,
            count: director.guide.regions.length }));
        } else if (director.doc.plates.length) {
          const count = director.doc.plates.length;
          parts.push(many(count, t('1 plate'), t('{count} plates', { count })));
        }
        if (director.doc.margins.length) {
          const count = director.doc.margins.length;
          parts.push(many(count, t('1 margin'), t('{count} margins', { count })));
        }
        if (director.doc.hotspots.length) {
          const count = director.doc.hotspots.length;
          parts.push(many(count, t('1 hotspot'), t('{count} hotspots', { count })));
        }
        label.textContent = parts.length ? parts.join(' · ') : t('nothing pinned');
      }

      /* The button that asked for the check carries the spinner while the
         problems host says so: Check, or Apply when it checks first. */
      let checkAskedBy = null;
      async function check(source = director.doc) {
        const control = checkAskedBy || doc.getElementById?.('btn-director-check') || null;
        checkAskedBy = null;
        const host = doc.getElementById?.('director-problems');
        if (!host) return null;
        openStage('audit');
        const checkedDraft = cloneDocument(source);
        const version = ++checkVersion;
        host.textContent = t('Checking…');
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request('/api/tectonic-director/preflight', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                tectonic_intent: documentForServer(checkedDraft),
                // A plate map has as many plates as regions.
                n_plates: director.guide ? director.guide.regions.length : Number(
                  doc.getElementById?.('cfg-n_plates')?.value) || 0,
                n_cratons: Number(
                  doc.getElementById?.('cfg-n_cratons')?.value) || 0,
                n_hotspots: Number(
                  doc.getElementById?.('cfg-n_hotspots')?.value) || 0,
              }),
            });
            return { response: answer, data: await answer.json() };
          }, { control, working: control?.id === 'btn-director-apply' ? 'Applying…' : 'Checking…',
            notice: { title: 'Still checking the tectonic draft',
              detail: 'Every plate and margin is read against the others before the answer shows.' } });
          if (!response.ok) {
            throw new Error(data.error || t('that intent could not be read'));
          }
          if (!initialized || version !== checkVersion) return null;
          if (JSON.stringify(checkedDraft) !== JSON.stringify(director.doc)) {
            invalidateCheck();
            render();
            host.textContent = t('The draft changed while it was being checked. Check the current draft again.');
            return null;
          }
          director.preflight = data;
          render();
          host.innerHTML = '';
          if (data.empty) {
            host.appendChild(renderNote(director.guide
              ? 'No region of your plate map has a motion yet, so every plate keeps a simulated motion.'
              : 'Nothing is pinned, so this world will be generated normally.',
            'info'));
            return data;
          }
          const skipped = data.intent?.skipped_records || 0;
          if (skipped) {
            host.appendChild(renderNote(
              `${skipped} record${skipped === 1 ? '' : 's'} could not be read and `
              + 'will be ignored.', 'warn'));
          }
          if (!data.problems.length) {
            host.appendChild(renderNote(
              'Nothing here contradicts anything else. Whether the world agrees '
              + 'is checked after it is built.', 'info'));
          }
          data.problems.forEach((problem) => {
            host.appendChild(renderNote(
              problem.message + (problem.remedy ? ` ${problem.remedy}` : ''),
              problem.severity === 'impossible' ? 'warn' : 'info'));
          });
          return data;
        } catch (error) {
          if (!initialized || version !== checkVersion) return null;
          invalidateCheck();
          render();
          host.textContent = error.message;
          return null;
        }
      }

      async function apply() {
        const candidate = snapshot();
        checkAskedBy = doc.getElementById?.('btn-director-apply') || null;
        const data = await check(candidate);
        if (!data || JSON.stringify(candidate) !== JSON.stringify(director.doc)) {
          return null;
        }
        director.applied = candidate;
        director.undo = [];
        saveApplied();
        render();
        const problemCount = data.problems.length;
        updateDraftUI(problemCount
          ? (problemCount === 1
            ? t('Applied to the generation plan with 1 checked conflict highlighted.')
            : t('Applied to the generation plan with {count} checked conflicts highlighted.', { count: problemCount }))
          : 'Applied to the generation plan.');
        return data;
      }

      /* A normalised intent (from a world recipe or a saved world) becomes
         the applied document: no draft, no undo, already part of the brief. */
      function replace(intent) {
        const source = intent && typeof intent === 'object' ? intent : null;
        const document = emptyDocument();
        if (source) {
          const copyRows = (rows, keys) => (Array.isArray(rows) ? rows : [])
            .filter(row => row && typeof row === 'object')
            .map((row) => {
              const out = {};
              keys.forEach((key) => {
                if (row[key] !== undefined && row[key] !== null) out[key] = row[key];
              });
              return out;
            });
          document.name = String(source.name || '');
          document.plates = copyRows(source.plates, [
            'id', 'name', 'lat', 'lon', 'continental', 'drift_bearing_deg',
            'speed_scale', 'locked', 'guide_region']);
          // A bearing the server derived from margins is not the author's;
          // keep only bearings that were set by hand.
          (Array.isArray(source.plates) ? source.plates : []).forEach((raw, index) => {
            if (raw && !raw.bearing_is_authored && document.plates[index]) {
              delete document.plates[index].drift_bearing_deg;
            }
          });
          document.cratons = copyRows(source.cratons, [
            'id', 'name', 'lat', 'lon', 'radius_km', 'locked']);
          document.hotspots = copyRows(source.hotspots, [
            'id', 'name', 'lat', 'lon', 'chain_length']);
          document.margins = (Array.isArray(source.margins) ? source.margins : [])
            .filter(margin => margin && Array.isArray(margin.between)
              && margin.between.length === 2 && margin.kind)
            .map(margin => ({
              id: margin.id, name: margin.name || '',
              first: String(margin.between[0]), second: String(margin.between[1]),
              kind: String(margin.kind),
            }));
        }
        // A recipe's regions keep the motions it gave them on this map; with
        // the map not read yet, they wait for it (setGuide).
        if (director.guide) adoptGuide(document, director.guide);
        director.doc = cloneDocument(document);
        director.applied = cloneDocument(document);
        director.undo = [];
        director.selected = null;
        director.selectedPlates.clear();
        invalidateCheck();
        saveApplied();
        if (initialized) {
          render();
          updateDraftUI(source
            ? 'Loaded from a world recipe and applied to the generation plan.'
            : 'Draft matches the applied plan.');
        }
        return payload();
      }

      async function loadAudit() {
        const panel = doc.getElementById?.('director-audit-panel');
        const toggle = doc.getElementById?.('btn-director-audit');
        const summary = doc.getElementById?.('director-audit-summary');
        const host = doc.getElementById?.('director-audit-findings');
        const worldId = state.activeWorldId;
        if (!panel || !worldId || !summary || !host) return null;
        const version = ++auditVersion;
        panel.classList.remove('hidden');
        toggle?.setAttribute('aria-expanded', 'true');
        summary.textContent = t('Reading the finished world…');
        host.innerHTML = '';
        const overview = doc.getElementById?.('director-world-tectonics');
        if (overview) overview.innerHTML = '';
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/tectonic-director/audit`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('the audit failed'));
          if (!initialized || version !== auditVersion
              || state.activeWorldId !== worldId) return null;
          const unavailable = Helpers.notOnFlatWorld(data);
          if (unavailable) {
            summary.textContent = unavailable;
            return null;
          }
          /* A world built without a plate plan has nothing to check against;
             say what the panel shows instead, in the reader's language. */
          summary.textContent = data.directed === false
            ? t('No plate plan was set for this world, so there is nothing to check. These are the plates it grew.')
            : data.summary;
          renderSavedTectonics(data.tectonics, worldId);
          (data.findings || []).forEach((finding) => {
            const item = doc.createElement('div');
            item.className = `verdict verdict-${finding.verdict}`;
            const tag = doc.createElement('span');
            tag.className = 'verdict-tag';
            tag.textContent = finding.verdict;
            const body = doc.createElement('span');
            body.innerHTML = `<strong>${escapeHtml(finding.subject)}</strong> — `
              + escapeHtml(finding.message);
            if (finding.remedy) {
              const remedy = doc.createElement('em');
              remedy.className = 'verdict-remedy';
              remedy.textContent = finding.remedy;
              body.appendChild(remedy);
            }
            item.append(tag, body);
            host.appendChild(item);
          });
          return data;
        } catch (error) {
          if (initialized && version === auditVersion
              && state.activeWorldId === worldId) {
            summary.textContent = error.message;
          }
          return null;
        }
      }

      /* What each kind of plate boundary does to the ground, in plain words
         with an Earth example (Worldbuilding Pasta's tectonics primer
         teaches the boundary families this way). Keyed by the saved
         boundary type (world/tectonics.BOUNDARY_NAMES). */
      const BOUNDARY_GUIDE = Object.freeze({
        'continental collision': {
          name: 'Continents colliding',
          builds: 'Two continents crush together and pile up the highest, widest ranges, with few volcanoes.',
          earth: 'the Himalaya, the Alps',
        },
        'oceanic subduction': {
          name: 'Ocean sinking under a continent',
          builds: 'Sea floor dives under the land: a deep trench offshore, then a line of volcanoes and a coastal range.',
          earth: 'the Andes, the Cascades',
        },
        'intra-oceanic arc': {
          name: 'Ocean sinking under ocean',
          builds: 'One sea floor dives under another: a trench and a curving chain of volcanic islands that can grow into land.',
          earth: 'Japan, the Aleutians, the Mariana Islands',
        },
        'continental rift': {
          name: 'A continent pulling apart',
          builds: 'The land stretches and sinks into a long valley with lakes and scattered volcanoes; in time the sea may flood in.',
          earth: 'the East African Rift, the Red Sea',
        },
        'spreading ridge': {
          name: 'Sea floor spreading',
          builds: 'New sea floor wells up along an undersea mountain chain; it rarely reaches the surface.',
          earth: 'the Mid-Atlantic Ridge, Iceland',
        },
        'transform fault': {
          name: 'Plates sliding past',
          builds: 'Plates grind sideways: earthquakes, long straight valleys and offset rivers, but little height.',
          earth: 'the San Andreas Fault, the Alpine Fault',
        },
      });

      /* How the plates were made, in a sentence an author can read; the
         model's own terms stay one click away under "Model details". Both
         fold under their heading: open, they made the panel taller than
         half a laptop window at the largest text (panel contract). */
      function plainScope(scope) {
        if (String(scope.kind || '').includes('deep-time')) {
          return t('These plates come from the Deep Time history you chose: the continents drifted, collided and split over hundreds of millions of years, and the era you picked was refined into this world.');
        }
        if (String(scope.boundary_basis || '').startsWith('Author-supplied')) {
          return t('These plates are the ones you drew or imported. CartoVox moves each about its own pole, finds where neighbours meet, pull apart or slide past, and shapes the ground along each line.');
        }
        return t('These plates are caught in one moment, moving as Earth’s do today: CartoVox turns each about its own pole, finds where neighbours meet, pull apart or slide past, and raises or lowers the ground along each line. It does not replay their history.');
      }

      function boundaryRow(row, number) {
        const guide = BOUNDARY_GUIDE[row.type];
        const speed = Number(row.median_relative_speed_cm_per_year);
        const facts = [
          finite(row.approx_length_km) ? t('about {length} km', { length: number(row.approx_length_km) }) : '',
          finite(row.median_relative_speed_cm_per_year)
            ? t('moving about {speed} cm a year', {
              speed: deviceNumber(speed, { maximumFractionDigits: 1 }) }) : '',
        ].filter(Boolean).join(' · ');
        return `<li class="director-boundary"><strong>${escapeHtml(guide ? t(guide.name) : row.type)}</strong>${
          guide ? ` <span class="director-boundary-type">(${escapeHtml(t(row.type))})</span>` : ''}${
          facts ? `<span class="director-boundary-facts">${escapeHtml(facts)}</span>` : ''}${
          guide ? `<span class="director-boundary-builds">${escapeHtml(t(guide.builds))} ${escapeHtml(
            t('On Earth: {places}.', { places: t(guide.earth) }))}</span>` : ''}</li>`;
      }

      function renderSavedTectonics(saved, worldId) {
        const host = doc.getElementById?.('director-world-tectonics');
        if (!host || !saved) return;
        const number = value => finite(value) ? deviceNumber(Number(value)) : 'Not saved';
        const plates = saved.plates || [];
        const boundaries = (saved.boundaries || []).filter(row => row.cells > 0);
        const scope = saved.model_scope || {};
        const settings = saved.settings || {};
        // On a disc its hidden globe's plates are read on the disc: the map
        // laid flat round the hub. A flat sheet names kilometres from the middle.
        const maps = globalThis.AtlasContinentMaps;
        const disc = maps?.instance?.disc?.();
        const pole = row => {
          const shaped = globalThis.AtlasMapGeometry?.shapedPointText?.({
            lat: Number(row.latitude_deg), lon: Number(row.longitude_deg),
          });
          if (shaped) return t('Euler pole {where}', { where: shaped });
          return `Euler pole ${number(row.latitude_deg)}° latitude,
                ${number(row.longitude_deg)}° longitude`;
        };
        host.innerHTML = `
          ${saved.map_available ? `<img class="director-world-map"
            src="/api/worlds/${encodeURIComponent(worldId)}/file/04_tectonics.png"
            alt="${escapeHtml(t('Saved tectonic plate map for this world'))}">` : ''}
          ${saved.map_available ? `<button type="button" class="btn btn-ghost btn-sm"
            data-director-saved-map>${escapeHtml(t('Show tectonic plates on map'))}</button>` : ''}
          ${saved.available && saved.source === 'provenance' ? ''
            : `<p>${escapeHtml(saved.available
              ? t('Read from saved plate and boundary fields; motion details were not saved.')
              : t('This world has no saved tectonic records.'))}</p>`}
          ${saved.disc_map ? `<p>${escapeHtml(t(
            'Plate sizes and crust are read inside the rim on the disc’s own map, at {distance} per cell; {count} more plates of the hidden globe lie wholly past the rim.',
            { distance: `${number(saved.disc_map.km_per_cell)} km`,
              count: number(saved.disc_map.plates_past_rim) }))}</p>` : ''}
          ${scope.kind ? `<details class="director-plate-origin">
            <summary>${escapeHtml(t('How these plates were made'))}</summary>
            <p>${escapeHtml(plainScope(scope))}</p>
            <details class="director-model-details"><summary>${escapeHtml(t('Model details'))}</summary>
              <p>${escapeHtml(scope.kind)}</p>
              ${scope.boundary_basis ? `<p>${escapeHtml(scope.boundary_basis)}</p>` : ''}
              ${scope.relief_basis ? `<p>${escapeHtml(scope.relief_basis)}</p>` : ''}
            </details>
          </details>` : ''}
          ${boundaries.length ? `<h4>${escapeHtml(t('Where the plates meet'))}</h4>
            <p class="director-boundary-lead">${escapeHtml(t('Each kind of meeting shapes the ground its own way. Earth’s plates move 2 to 10 centimetres a year, about as fast as fingernails grow.'))}</p>
            <ul class="director-boundaries">${boundaries.map(row => boundaryRow(row, number)).join('')}</ul>` : ''}
          ${plates.length ? `<details class="director-plate-motions"><summary>${escapeHtml(t('Plate motions and crust ({count})', { count: plates.length }))}</summary>
            <ul>${plates.map(plate => `<li><strong>${escapeHtml(t('Plate {id}', { id: plate.id }))}</strong>${
              finite(plate.area_mkm2) ? ` · ${escapeHtml(t('{area} million km²', { area: number(plate.area_mkm2) }))}` : ''}${
              finite(plate.continental_crust_share)
                ? ` · ${escapeHtml(t('{share}% continental crust', { share: number(Math.round(plate.continental_crust_share * 100)) }))}` : ''}${
              finite(plate.angular_speed_deg_per_myr)
                ? ` · ${number(plate.angular_speed_deg_per_myr)}°/Myr` : ''}${
              plate.euler_pole ? ` · ${escapeHtml(pole(plate.euler_pole))}` : ''}</li>`).join('')}</ul></details>` : ''}
          <dl class="director-world-facts">
            ${plates.length ? `<div><dt>${escapeHtml(t('Plates|tectonic'))}</dt><dd>${plates.length}</dd></div>` : ''}
            ${[['seed', 'Seed'], ['n_plates', 'Plates asked for'],
              ['n_cratons', 'Old continental cores asked for'], ['n_hotspots', 'Hotspots asked for']]
              .filter(([key]) => finite(settings[key])).map(([key, label]) =>
                // A seed is a name for the world, typed back as it reads:
                // never grouped ("4,242" is not the seed 4242).
                `<div><dt>${escapeHtml(t(label))}</dt><dd>${key === 'seed' ? escapeHtml(String(settings[key])) : number(settings[key])}</dd></div>`).join('')}
          </dl>`;
        if (String(scope.kind || '').includes('deep-time')) {
          // Only a saved history can be replayed. Reuse the build record's
          // door, which opens at the era chosen as the world's foundation.
          const version = auditVersion;
          request(`/api/worlds/${encodeURIComponent(worldId)}/build-record`).then(async response => {
            if (!response.ok) return;
            const record = await response.json();
            if (version !== auditVersion || worldId !== state.activeWorldId || !record.geologic_history_id) return;
            const link = doc.createElement('button');
            link.type = 'button';
            link.className = 'btn btn-ghost btn-sm';
            link.dataset.uiAction = 'open-geologic-history';
            link.dataset.historyId = record.geologic_history_id;
            link.dataset.tip = 'Replays the plates that made this world, era by era; the Time strip on the map scrubs the same frames over it.';
            link.textContent = t('Open its Deep Time history');
            link.addEventListener('click', closeAudit);
            host.querySelector('.director-plate-motions')?.before(link);
          }).catch(() => { /* The audit can still be read without its history. */ });
        }
        const picture = host.querySelector?.('.director-world-map');
        if (picture && disc?.globe_radius_km && maps.discPicture) {
          picture.hidden = true;
          // The plate map itself, edge to edge, laid flat round the hub.
          maps.discPicture(`/api/worlds/${encodeURIComponent(worldId)}/dynamic-map?view=tectonics&projection=equirectangular`,
            disc, 320).then((url) => {
            picture.src = url;
            picture.alt = t('Saved tectonic plate map of this disc');
            picture.hidden = false;
          }).catch(() => { picture.hidden = false; });
        }
        // This node is replaced on every load; its handler has the same lifetime.
        host.querySelector?.('[data-director-saved-map]')?.addEventListener('click', () => {
          if (state.activeWorldId === worldId) {
            closeAudit();
            // A disc's own map shows its plates as its Tectonic plates view.
            if (disc) maps.instance.setView?.('plates');
            else context.selectMapView?.('tectonics');
          }
        });
      }

      function closeAudit() {
        auditVersion += 1;
        doc.getElementById?.('director-audit-panel')?.classList.add('hidden');
        doc.getElementById?.('btn-director-audit')
          ?.setAttribute('aria-expanded', 'false');
      }

      function init() {
        if (initialized) return controller;
        const panel = doc.getElementById?.('director-panel');
        const auditButton = doc.getElementById?.('btn-director-audit');
        if (!panel && !auditButton) return controller;
        initialized = true;
        loadStoredDocument();
        if (panel) {
          listen(panel, 'toggle', () => {
            if (panel.open) {
              loadCatalog().then(() => {
                if (initialized) render();
              }).catch(error => setMapStatus(error.message));
            }
          });
          listen(doc.getElementById?.('btn-director-check'), 'click', () => check());
          listen(doc.getElementById?.('btn-director-undo'), 'click', undo);
          listen(doc.getElementById?.('btn-director-reset'), 'click', () => {
            if (documentsMatch()) return;
            confirmThen({
              eyebrow: 'Tectonic Director',
              title: 'Reset the draft to the last applied plan?',
              description: 'Every change since it was applied goes. Undo brings the draft back.',
              confirmLabel: 'Reset draft',
            }, resetDraft);
          });
          listen(doc.getElementById?.('btn-director-clear'), 'click', () => confirmThen({
            eyebrow: 'Tectonic Director',
            title: 'Clear the tectonic draft?',
            description: 'Every plate and margin in the draft goes; the last applied plan still controls generation. Undo brings the draft back.',
            confirmLabel: 'Clear draft',
          }, clearDraft));
          listen(doc.getElementById?.('btn-director-apply'), 'click', apply);
          Array.from(doc.querySelectorAll?.('[data-director-map-tool]') || [])
            .forEach(button => listen(button, 'click', () =>
              selectMapTool(button.dataset.directorMapTool)));
          listen(doc.getElementById?.('director-map-margin-kind'),
            'change', renderMap);
          const map = doc.getElementById?.('director-map');
          listen(map, 'click', handleMapClick);
          listen(map, 'pointerdown', handleMapPointerDown);
          listen(map, 'pointermove', handleMapPointerMove);
          listen(map, 'pointerup', handleMapPointerUp);
          listen(map, 'pointercancel', handleMapPointerCancel);
          listen(map, 'keydown', handleMapKeydown);
          loadCatalog().then(() => {
            if (initialized) render();
          }).catch(error => setMapStatus(error.message));
        }
        listen(auditButton, 'click', loadAudit);
        listen(doc.getElementById?.('btn-close-director-audit'),
          'click', closeAudit);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        catalogVersion += 1;
        checkVersion += 1;
        auditVersion += 1;
        catalogPromise = null;
        director.drag = null;
        director.suppressMapClick = false;
        clearRenderedListeners();
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        render,
        dispose,
        payload,
        load: loadCatalog,
        document: documentForServer,
        check,
        apply,
        replace,
        audit: loadAudit,
        closeAudit,
        undo,
        selectPlate,
        batchEditPlates,
        pendingChanges,
        setGuide,
        setGuideMotion,
        guideMotions,
        guide: () => director.guide,
        // How many of the plate map's regions the applied plan moves.
        guideMotionCount: () => (director.guide
          ? movingGuidePlates(director.applied.plates, director.applied.margins).size : 0),
        selectedPlateIds: () => [...director.selectedPlates],
        reset: resetDraft,
        clear: clearDraft,
        clearAll,
        reload,
        renderMap,
        selectMapTool,
        removeMapEntry,
        addMapSeed,
        addMapMargin,
        handleMapClick,
        handleMapPointerDown,
        handleMapPointerMove,
        handleMapPointerUp,
        snapshot,
        state: () => cloneDocument(director.doc),
        applied: () => cloneDocument(director.applied),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, emptyDocument, cloneDocument };
  }));
