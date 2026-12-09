/* CartoVox Coast Lab: what the sea did to a world's coasts, and a try of
   other coast settings.

   One panel on the World map (world/coast_lab.py behind it). "What
   happened" reads GET /api/worlds/{id}/coast-lab, exact from what the world
   saved: the counts before and after, what changed and which steps the
   world was built before. The depth view is a picture of a window of the
   world (GET .../coast-lab/image): shaded sea depth with its contours, the
   shore before dashed and after solid, and a change or landform overlay; a
   click on it asks for the cross-section across the nearest shore
   (GET .../coast-lab/section), drawn here as an SVG. The sea-level slider
   lowers the sea to a glacial lowstand; nothing is re-simulated.

   "Try settings" runs the same wear again at another strength and fjord
   depth (POST .../coast-lab/try, approximate, nothing written), and
   "Apply to this world" is the Climate Lab's apply: say what it does and how
   long it takes, ask, then hand the whole rebuild to the build window. */
(function attachAtlasCoastLab(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCoastLab = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function coastLabModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    const trackWork = (task, options) => Helpers.trackWork(task, options);
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // A rebuild-across-generators notice (world/build_stamp.py), said from
    // the messages saved beside its English.
    // The change's name ("Climate: global rainfall +10%"), said from the
    // message the server sent beside it.
    const changeName = data => globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.label, data.label) ?? data.label;
    const generatorLine = notice => {
      const said = globalThis.AtlasInterfaceLanguage?.sayAll?.(notice) ?? notice;
      return `${said.title}. ${said.detail || ''}`;
    };

    const ZOOMS = Object.freeze([1, 2, 4, 8, 16]);
    const LANDFORM_LABELS = Object.freeze({
      fjord: () => t('Fjord'),
      ria: () => t('Drowned valley or estuary'),
      lagoon: () => t('Lagoon'),
      barrier: () => t('Barrier or spit'),
      platform: () => t('Wave-cut platform'),
      cliff: () => t('Cliff'),
      fjord_coast: () => t('Fjord coast, fjords narrower than a cell'),
      cape: () => t('Cape'),
      bay: () => t('Bay'),
    });
    const DIRECTIONS = Object.freeze({
      north: () => t('From inland out to sea, toward the north.'),
      'north-east': () => t('From inland out to sea, toward the north-east.'),
      east: () => t('From inland out to sea, toward the east.'),
      'south-east': () => t('From inland out to sea, toward the south-east.'),
      south: () => t('From inland out to sea, toward the south.'),
      'south-west': () => t('From inland out to sea, toward the south-west.'),
      west: () => t('From inland out to sea, toward the west.'),
      'north-west': () => t('From inland out to sea, toward the north-west.'),
    });
    /* Why a step's change cannot be shown, by its state (world/coast_lab.py). */
    const MISSING_SOURCES = Object.freeze({
      wear: 'wave wear', fjords: 'fjord depths', forms: 'drowned valleys and estuaries',
      deposits: 'coastal deposition',
    });
    const FJORD_UNAVAILABLE = Object.freeze({
      missing: () => t('Fjord depth is unavailable for this world.'),
      off: () => t('Fjords were off for this world, so there are no troughs to try.'),
      none: () => t('No outlet glacier reached this world’s sea, so no fjord depth cuts one here.'),
    });

    /* Where the cross-section runs on a disc (world/coast_lab.py
       _disc_heading): toward its hub, its rim or round it. */
    const DISC_DIRECTIONS = Object.freeze({
      hub: () => t('From inland out to sea, toward the hub.'),
      rim: () => t('From inland out to sea, toward the rim.'),
      round: () => t('From inland out to sea, round the disc.'),
    });
    // The depth view's reach past a disc's rim (world/disc_worlds.py FRAME_PAST_RIM).
    const DISC_PAST_RIM = 1.06;

    /* A disc's plane (web/continent-maps.js discPlane): the hidden globe's
       cap laid flat round its pole, km right of the hub and toward the top. */
    function discForward(disc, lat, lon) {
      const rho = 2 * Number(disc.globe_radius_km) * Math.sin((90 - Number(lat)) * Math.PI / 360);
      const turn = Number(lon) * Math.PI / 180;
      return { x: rho * Math.sin(turn), y: -rho * Math.cos(turn) };
    }

    function discInverse(disc, x, y) {
      const rho = Math.hypot(x, y);
      const arc = 2 * Math.asin(Math.min(1, rho / (2 * Number(disc.globe_radius_km))));
      return { lat: 90 - arc * 180 / Math.PI, lon: rho > 1e-9 ? Math.atan2(x, -y) * 180 / Math.PI : 0 };
    }

    /* The window a zoom shows around a centre: equirectangular, the whole
       world at zoom 1, kept inside the poles. On a disc world (`disc` its
       record) a square of the disc's own plane, the whole disc at zoom 1. */
    function windowFor(zoom, centre = { lat: 0, lon: 0 }, disc = null) {
      const level = ZOOMS.includes(zoom) ? zoom : 1;
      if (disc?.globe_radius_km) {
        const whole = 2 * Number(disc.rim_km) * DISC_PAST_RIM;
        const span = whole / level;
        const at = level === 1 ? { x: 0, y: 0 } : discForward(disc, centre.lat, centre.lon);
        const reach = (whole - span) / 2;
        const clamp = value => Math.max(-reach, Math.min(reach, value));
        return { x_km: clamp(at.x), y_km: clamp(at.y), span_km: span, disc };
      }
      const spanLon = 360 / level;
      const spanLat = 180 / level;
      if (level === 1) return { west: -180, south: -90, span_lon: 360, span_lat: 180 };
      const south = Math.min(90 - spanLat, Math.max(-90, Number(centre.lat) - spanLat / 2));
      let west = Number(centre.lon) - spanLon / 2;
      west = ((west + 180) % 360 + 360) % 360 - 180;
      return { west, south, span_lon: spanLon, span_lat: spanLat };
    }

    /* The longitude and latitude under a point of the depth view, from where
       it falls in the picture (0..1 across, 0..1 down). */
    function pointAt(view, fx, fy) {
      if (view.span_km) {
        return discInverse(view.disc, view.x_km + (fx - 0.5) * view.span_km, view.y_km + (0.5 - fy) * view.span_km);
      }
      const lon = view.west + fx * view.span_lon;
      return {
        lat: view.south + view.span_lat - fy * view.span_lat,
        lon: ((lon + 180) % 360 + 360) % 360 - 180,
      };
    }

    /* Where a place falls in the picture (0..1), or null outside it. */
    function placeIn(view, lat, lon) {
      if (view.span_km) {
        const at = discForward(view.disc, lat, lon);
        const fx = (at.x - view.x_km) / view.span_km + 0.5;
        const fy = 0.5 - (at.y - view.y_km) / view.span_km;
        return fx < 0 || fx > 1 || fy < 0 || fy > 1 ? null : { fx, fy };
      }
      let dx = ((lon - view.west) % 360 + 360) % 360;
      const fx = dx / view.span_lon;
      const fy = (view.south + view.span_lat - lat) / view.span_lat;
      if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return null;
      return { fx, fy };
    }

    /* The cross-section as an SVG: before dashed, after solid, the sea and
       its tidal range, and the stretches the line crosses a platform, a
       cliff or a fjord. Coordinates in a 320 x 150 box. */
    function sectionSvg(section, { escapeHtml, displayUnit }) {
      const xs = section.distance_km || [];
      const before = section.before_m || [];
      const after = section.after_m || [];
      if (xs.length < 2) return '';
      const level = Number(section.sea_level_m) || 0;
      const tide = Number(section.tidal_range_m) || 0;
      const values = [...before, ...after, level - tide / 2, level + tide / 2];
      let low = Math.max(-1500, Math.min(...values));
      let high = Math.min(3000, Math.max(...values));
      const pad = Math.max(20, (high - low) * 0.12);
      low -= pad; high += pad;
      const W = 320; const H = 160; const left = 6; const right = W - 6; const top = 16; const bottom = H - 30;
      const x = km => left + (km - xs[0]) / (xs[xs.length - 1] - xs[0]) * (right - left);
      const y = m => top + (high - Math.max(low, Math.min(high, m))) / (high - low) * (bottom - top);
      const line = series => series.map((m, i) => `${i ? 'L' : 'M'}${x(xs[i]).toFixed(1)},${y(m).toFixed(1)}`).join('');
      const sea = `M${x(xs[0]).toFixed(1)},${y(level).toFixed(1)}`
        + after.map((m, i) => `L${x(xs[i]).toFixed(1)},${y(Math.min(m, level)).toFixed(1)}`).join('')
        + `L${x(xs[xs.length - 1]).toFixed(1)},${y(level).toFixed(1)}Z`;
      const marks = (section.marks || []).map(mark => {
        const from = x(mark.from_km); const to = Math.max(x(mark.to_km), from + 2);
        const label = LANDFORM_LABELS[mark.kind]?.() || mark.kind;
        return `<rect class="coast-section-mark coast-section-mark-${escapeHtml(mark.kind)}" x="${from.toFixed(1)}" y="${top}"`
          + ` width="${(to - from).toFixed(1)}" height="${bottom - top}"><title>${escapeHtml(label)}</title></rect>`;
      }).join('');
      const band = tide > 0
        ? `<rect class="coast-section-tide" x="${left}" y="${y(level + tide / 2).toFixed(1)}" width="${right - left}"`
          + ` height="${Math.max(1, y(level - tide / 2) - y(level + tide / 2)).toFixed(1)}"/>` : '';
      const shore = x(0).toFixed(1);
      return `<svg class="coast-section-svg" viewBox="0 0 ${W} ${H}" role="img"`
        + ` aria-label="${escapeHtml(t('Cross-section of the coast'))}">`
        + marks
        + `<path class="coast-section-sea" d="${sea}"/>${band}`
        + `<line class="coast-section-level" x1="${left}" x2="${right}" y1="${y(level).toFixed(1)}" y2="${y(level).toFixed(1)}"/>`
        + `<line class="coast-section-shore" x1="${shore}" x2="${shore}" y1="${top}" y2="${bottom}"/>`
        + `<path class="coast-section-before" d="${line(before)}"/>`
        + `<path class="coast-section-after" d="${line(after)}"/>`
        + `<text class="coast-section-axis" x="${left}" y="${H - 3}">${escapeHtml(t('Inland'))}</text>`
        + `<text class="coast-section-axis" x="${right}" y="${H - 3}" text-anchor="end">${escapeHtml(t('Sea'))}</text>`
        + `<text class="coast-section-axis" x="${left}" y="${top - 5}">${escapeHtml(displayUnit('length-m', Math.round(high)))}</text>`
        + `<text class="coast-section-axis" x="${left}" y="${bottom + 12}">${escapeHtml(displayUnit('length-m', Math.round(low)))}</text>`
        + '</svg>';
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const displayUnit = context.displayUnit || ((_kind, value) => String(value ?? ''));
      const requestConfirmation = context.requestConfirmation || (async () => false);
      // Adopts the started rebuild into the build window and the dock
      // (generation-runner.js attach), as the Climate Lab's apply does.
      const startJob = context.startJob || (() => false);
      const coast = {
        worldId: null, summary: null, tried: null, mode: 'saved', overlay: 'change',
        seaLevel: 0, zoom: 1, centre: { lat: 0, lon: 0 }, settings: null, divisor: null,
        section: null, view: null,
      };
      const ownedListeners = [];
      let initialized = false;
      let loadVersion = 0;
      let tryVersion = 0;
      let triedCurrent = false;
      let sectionVersion = 0;
      // A cross-section dragged along the coast: where the pointer is, the
      // one asked for while another is on its way, and whether the press
      // that just ended was a drag (its click is not asked again).
      let probe = null;
      let following = false;
      let followNext = null;
      let pressed = false;
      let pressHandled = false;
      let applyVersion = 0;
      let imageTimer = null;

      const el = id => doc.getElementById?.(id);

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function currentWorld(version, expected, worldId) {
        return initialized && version === expected && state.activeWorldId === worldId;
      }

      /* The world's disc, when it is a built disc world. */
      function worldDisc() {
        const record = state.activeWorldData?.region_world;
        return record?.built && record.disc?.globe_radius_km
          && state.activeWorldData?.id === state.activeWorldId ? record.disc : null;
      }

      function setStatus(text) {
        const status = el('coast-lab-status');
        if (status) status.textContent = text || '';
      }

      function base() {
        return `/api/worlds/${encodeURIComponent(state.activeWorldId || '')}/coast-lab`;
      }

      /* The query every view of the lab shares: saved or tried, sea level. */
      function viewQuery() {
        const tried = coast.mode === 'try' && coast.tried;
        const query = new URLSearchParams({ mode: tried ? 'try' : 'saved', sea_level: String(coast.seaLevel) });
        if (tried) {
          Object.entries(tried.settings).forEach(([key, value]) => query.set(key, String(value)));
          if (tried.resolution?.divisor) query.set('divisor', String(tried.resolution.divisor));
        }
        return query;
      }

      async function load() {
        const worldId = state.activeWorldId;
        if (!worldId) return null;
        const version = ++loadVersion;
        if (coast.worldId !== worldId) reset(worldId);
        setStatus(t('Reading the coasts…'));
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(base());
            return { response: answer, data: await answer.json() };
          }, { region: el('coast-lab-body'), notice: { title: t('Still reading the coasts'),
            detail: t('The coasts before and after the sea shaped them are being counted.') } });
          if (!response.ok) throw new Error(data.error || t('the coasts could not be read'));
          if (!currentWorld(version, loadVersion, worldId)) return null;
          const unavailable = Helpers.notOnFlatWorld(data);
          el('coast-lab-body')?.classList.toggle('is-unavailable', Boolean(unavailable));
          if (unavailable) {
            reset(worldId);
            setStatus(unavailable);
            return null;
          }
          coast.summary = data;
          if (!coast.settings) {
            coast.settings = {};
            (data.controls || []).forEach(control => { coast.settings[control.id] = control.value; });
          }
          if (!coast.divisor) coast.divisor = data.default_divisor;
          setStatus('');
          render();
          return data;
        } catch (error) {
          if (currentWorld(version, loadVersion, worldId)) setStatus(error.message);
          return null;
        }
      }

      function reset(worldId) {
        Object.assign(coast, { worldId, summary: null, tried: null, mode: 'saved', settings: null,
          divisor: null, section: null, zoom: 1, centre: worldDisc() ? { lat: 90, lon: 0 } : { lat: 0, lon: 0 } });
        const section = el('coast-lab-section');
        if (section) {
          section.innerHTML = `<p class="side-note">${escapeHtml(
            t('Click a coast in the depth view to see its ground before and after.'))}</p>`;
        }
        showApply(false);
      }

      function render() {
        if (!coast.summary) return;
        renderModes();
        renderSources();
        renderControls();
        renderLegend();
        renderScale();
        renderCounts();
        renderChange();
        refreshImage();
      }

      function renderModes() {
        doc.querySelectorAll?.('[data-coast-mode]').forEach(button => {
          button.setAttribute('aria-pressed', String(button.dataset.coastMode === coast.mode));
        });
        el('coast-lab-try')?.classList.toggle('hidden', coast.mode !== 'try');
        const overlay = el('coast-lab-overlay');
        if (overlay) overlay.value = coast.overlay;
        const level = el('coast-lab-sea-level');
        if (level) level.value = String(coast.seaLevel);
        showSeaLevel();
      }

      function renderSources() {
        const host = el('coast-lab-sources');
        if (!host) return;
        const data = coast.summary;
        const sources = data.sources || [];
        const missing = sources.filter(source => source.state === 'missing' && MISSING_SOURCES[source.id]);
        const notes = [];
        if (missing.length) {
          const names = missing.map(source => t(MISSING_SOURCES[source.id]));
          const list = new Intl.ListFormat(doc.documentElement?.lang || 'en').format(names);
          notes.push(t('This world was built before these coast records were saved: {records}.', { records: list }));
          if (missing.some(source => source.id === 'wear')) notes.push(t('The coast before wave wear cannot be shown.'));
        }
        if (sources.some(source => source.id === 'wear' && source.state === 'off')) {
          notes.push(t('Wave wear was off for this world.'));
        }
        if (data.held === 'everywhere') {
          notes.unshift(t('This world’s coast was imported or drawn, so the sea does not wear it.'));
        }
        host.textContent = notes.join(' ');
        host.classList.toggle('hidden', !notes.length);
      }

      function controlNote(control) {
        if (control.id === 'wear') {
          return t('A stage of wear, not years: 0.6 cuts a soft cape back about 80 km, and the passes are how many cells deep the sea cuts.');
        }
        return FJORD_UNAVAILABLE[control.unavailable]?.()
          || t('How far below the sea outlet glaciers cut their troughs. The try cuts this world’s own troughs deeper or shallower; the ice is not run again.');
      }

      function controlValue(control, value) {
        if (control.id === 'fjord_depth') return displayUnit('length-m', Number(value));
        const passes = coast.tried?.report?.wear?.passes;
        const shown = decimalText(Number(value).toFixed(2));
        return passes != null && coast.tried?.settings?.wear === Number(value)
          ? t('{value}, {passes} passes', { value: shown, passes }) : shown;
      }

      function renderControls() {
        const host = el('coast-lab-controls');
        if (!host || !coast.summary) return;
        host.innerHTML = '';
        (coast.summary.controls || []).forEach(control => {
          const block = doc.createElement('div');
          block.className = 'coast-lab-control';
          const head = doc.createElement('label');
          head.className = 'coast-lab-control-head';
          const name = doc.createElement('span');
          name.textContent = control.id === 'wear' ? t('Wave wear') : t('Fjord depth');
          const output = doc.createElement('output');
          output.dataset.coastValue = control.id;
          head.append(name, output);
          const slider = doc.createElement('input');
          slider.type = 'range';
          slider.id = `coast-lab-control-${control.id}`;
          head.htmlFor = slider.id;
          slider.min = String(control.min);
          slider.max = String(control.max);
          slider.step = String(control.step);
          slider.value = String(coast.settings?.[control.id] ?? control.value);
          slider.dataset.coastControl = control.id;
          slider.disabled = control.preview === false;
          output.textContent = controlValue(control, slider.value);
          const note = doc.createElement('p');
          note.className = 'side-note';
          note.textContent = controlNote(control);
          block.append(head, slider, note);
          host.appendChild(block);
        });
        const divisor = el('coast-lab-divisor');
        if (divisor) {
          divisor.innerHTML = '';
          (coast.summary.divisors || []).forEach(number => {
            const option = doc.createElement('option');
            option.value = String(number);
            option.textContent = number === 1 ? t('The world’s own grid')
              : number === 2 ? t('Half as fine (faster)') : t('A quarter as fine (fastest)');
            divisor.appendChild(option);
          });
          divisor.value = String(coast.divisor || coast.summary.default_divisor);
        }
      }

      function renderLegend() {
        const host = el('coast-lab-legend');
        if (!host || !coast.summary) return;
        const rows = [];
        if (coast.overlay === 'landforms') {
          const legend = (coast.mode === 'try' && coast.tried?.landforms) || coast.summary.landforms || [];
          legend.filter(row => row.cells > 0).forEach(row => {
            rows.push({ rgb: row.rgb, label: LANDFORM_LABELS[row.id]?.() || row.id, count: row.cells });
          });
        } else if (coast.overlay === 'change') {
          const inks = coast.summary.inks || {};
          rows.push({ rgb: inks.remove, label: t('Ground the sea took') });
          rows.push({ rgb: inks.add, label: t('Ground raised as a cliff or built') });
        }
        host.innerHTML = '';
        const lines = [{ swatch: 'before', label: t('Shore before the sea, dashed') },
          { swatch: 'after', label: t('Shore after, solid') }, ...rows];
        lines.forEach(row => {
          const item = doc.createElement('span');
          item.className = 'coast-lab-key';
          const swatch = doc.createElement('i');
          swatch.className = `coast-lab-swatch${row.swatch ? ` coast-lab-swatch-${row.swatch}` : ''}`;
          if (row.rgb) swatch.style.background = `rgb(${row.rgb.join(',')})`;
          const label = doc.createElement('span');
          label.textContent = row.count ? `${row.label} · ${row.count}` : row.label;
          item.append(swatch, label);
          host.appendChild(item);
        });
      }

      function renderScale() {
        const host = el('coast-lab-scale');
        const resolution = coast.summary?.resolution;
        if (!host || !resolution) return;
        host.textContent = t('At {distance} per cell, single fjords and cays are drawn in closer maps.',
          { distance: displayUnit('distance-km', resolution.km_per_cell, 1) });
      }

      function figure(key, value) {
        if (value == null) return '—';
        if (key === 'shoreline_km') return displayUnit('distance-km', value);
        if (key === 'land_share') return `${decimalText((value * 100).toFixed(2))}%`;
        if (key === 'box_dimension') return decimalText(Number(value).toFixed(3));
        return String(value);
      }

      function renderCounts() {
        const host = el('coast-lab-counts');
        const data = coast.summary?.counts;
        if (!host || !data) return;
        const tried = coast.mode === 'try' ? coast.tried?.counts?.after : null;
        // A disc world's coast as built on the disc's own map
        // (world/coast_lab.py disc_counts), beside its globe's.
        const discMap = coast.summary?.disc_map?.counts || null;
        // The same try worked on the disc's own map (world/coast_lab.py
        // disc_try_counts).
        const discTried = tried ? coast.tried?.disc_map?.counts || null : null;
        const rows = [
          ['shoreline_km', t('Shoreline')], ['box_dimension', t('Coast roughness')],
          ['capes', t('Capes')], ['bays', t('Bays')], ['islets', t('Islets')],
          ['fjord_cells', t('Fjord cells')], ['land_share', t('Land')]];
        host.innerHTML = `<thead><tr><th scope="col"></th><th scope="col">${escapeHtml(t('Before'))}</th>`
          + `<th scope="col">${escapeHtml(t('As built'))}</th>`
          + (tried ? `<th scope="col">${escapeHtml(t('Tried'))}</th>` : '')
          + (discMap ? `<th scope="col">${escapeHtml(t('On the disc’s map'))}</th>` : '')
          + (discTried ? `<th scope="col">${escapeHtml(t('Tried on the disc’s map'))}</th>` : '') + '</tr></thead><tbody>'
          + rows.map(([key, label]) => `<tr><th scope="row">${escapeHtml(label)}</th>`
            + `<td>${escapeHtml(figure(key, data.before[key]))}</td><td>${escapeHtml(figure(key, data.after[key]))}</td>`
            + (tried ? `<td>${escapeHtml(figure(key, tried[key]))}</td>` : '')
            + (discMap ? `<td>${escapeHtml(figure(key, discMap[key]))}</td>` : '')
            + (discTried ? `<td>${escapeHtml(figure(key, discTried[key]))}</td>` : '') + '</tr>').join('')
          + '</tbody>';
        const note = el('coast-lab-counts-note');
        if (!note) return;
        const resolution = coast.tried?.resolution;
        const parts = [t('Coast roughness is the box-counting dimension of the shore: 1 is a smooth line, higher is more ragged.'),
          // Earth's yardstick: Richardson's and Mandelbrot's measured coasts.
          t('On Earth, South Africa’s smooth coast measures about 1.02, Britain’s west coast about 1.25 and Norway’s fjords about 1.5.')];
        if (discMap) {
          parts.push(t('On the disc’s map is the coast as built, measured inside the rim on the disc’s own map at {fine} per cell. Before and As built are its hidden globe’s at {coarse} per cell, where the sea’s work is simulated: a finer map draws a longer, more ragged shore with more capes, bays and islets.', {
            fine: displayUnit('distance-km', coast.summary.disc_map.km_per_cell, 1),
            coarse: displayUnit('distance-km', coast.summary.resolution?.km_per_cell, 1) }));
        }
        if (tried) {
          parts.push(t('Tried is approximate: the same wear on the ground before the sea, which the rivers and your sculpting have already moved.'));
          parts.push(t('Saved drowned valleys and coastal deposits stay fixed; applying settings simulates them again in the whole rebuild.'));
          if (discTried) {
            parts.push(t('Tried on the disc’s map is the same try worked on the disc’s own ground and coast, at {fine} per cell, measured inside the rim.', {
              fine: displayUnit('distance-km', coast.tried.disc_map.km_per_cell, 1) }));
          }
          if (resolution?.divisor > 1) {
            parts.push(t('Tried on a {columns} × {rows} grid, {divisor} times coarser than the world: the sea cuts in coarser steps.',
              { columns: resolution.columns, rows: resolution.rows, divisor: resolution.divisor }));
          }
        }
        note.textContent = parts.join(' ');
      }

      function renderChange() {
        const host = el('coast-lab-change');
        const change = (coast.mode === 'try' ? coast.tried?.counts?.change : null) || coast.summary?.counts?.change;
        if (!host || !change) return;
        const lines = [];
        if (change.cells_cut || change.cliff_cells) {
          lines.push(t('The sea cut back {cells} shore cells ({area}) and raised {cliffs} cliffs up to {height}.', {
            cells: change.cells_cut, area: displayUnit('area-km2', change.land_taken_km2),
            cliffs: change.cliff_cells, height: displayUnit('length-m', change.tallest_cliff_m) }));
        }
        if (change.fjord_cells) {
          lines.push(t('{cells} fjord cells cut below the sea, the deepest {depth}.', {
            cells: change.fjord_cells, depth: displayUnit('length-m', change.deepest_fjord_m) }));
        }
        if (!lines.length) lines.push(t('The sea did not change these coasts.'));
        host.textContent = lines.join(' ');
      }

      function showSeaLevel() {
        const output = el('coast-lab-sea-level-value');
        if (!output) return;
        output.textContent = coast.seaLevel === 0 ? t('Today')
          : t('{depth} lower', { depth: displayUnit('length-m', Math.abs(coast.seaLevel)) });
      }

      /* The picture of the window, as wide as the panel draws it. */
      function refreshImage() {
        const image = el('coast-lab-depth');
        if (!image || !state.activeWorldId || !coast.summary) return;
        coast.view = windowFor(coast.zoom, coast.centre, worldDisc());
        const ratio = Math.min(2, win.devicePixelRatio || 1);
        const width = Math.max(240, Math.min(1600, Math.round((image.clientWidth || 360) * ratio)));
        const query = viewQuery();
        query.set('overlay', coast.overlay);
        query.set('width', String(width));
        Object.entries(coast.view).forEach(([key, value]) => { if (key !== 'disc') query.set(key, String(value)); });
        image.src = `${base()}/image?${query.toString()}`;
        drawSectionLine();
      }

      function scheduleImage() {
        if (imageTimer) (win.clearTimeout || clearTimeout)(imageTimer);
        imageTimer = (win.setTimeout || setTimeout)(() => { imageTimer = null; refreshImage(); }, 180);
      }

      function drawSectionLine() {
        const marker = el('coast-lab-marker');
        const section = coast.section;
        // While the line is dragged (or moved by the keys) it stands under
        // the pointer, turned as the last cross-section ran, until the
        // shore there is found.
        const at = probe || (section ? section.shore : null);
        const place = at && coast.view ? placeIn(coast.view, at.lat, at.lon) : null;
        if (!marker) return;
        marker.classList.toggle('hidden', !place);
        if (!place) return;
        marker.style.left = `${(place.fx * 100).toFixed(2)}%`;
        marker.style.top = `${(place.fy * 100).toFixed(2)}%`;
        // On a disc the line's bearing is the map's, not the globe's.
        const bearing = !section ? 90 : section.disc ? section.disc.bearing_deg : section.bearing_deg;
        marker.style.transform = `translate(-50%, -50%) rotate(${Number(bearing) - 90}deg)`;
      }

      async function showSection(lat, lon) {
        const worldId = state.activeWorldId;
        const host = el('coast-lab-section');
        if (!worldId || !host) return;
        const version = ++sectionVersion;
        const query = viewQuery();
        query.set('lat', String(lat));
        query.set('lon', String(lon));
        try {
          const response = await request(`${base()}/section?${query.toString()}`);
          const data = await response.json();
          if (!currentWorld(version, sectionVersion, worldId)) return;
          if (!response.ok) {
            host.innerHTML = `<p class="side-note">${escapeHtml(data.reason === 'no_coast'
              ? t('No coast near that point. Click nearer the shore.') : (data.error || t('the cross-section could not be drawn')))}</p>`;
            return;
          }
          coast.section = data;
          const moved = Number(data.shore_moved_km) || 0;
          const words = [(data.disc ? DISC_DIRECTIONS[data.disc.toward] : DIRECTIONS[data.toward])?.() || ''];
          words.push(moved > 0 ? t('The shore here moved {distance} inland.', { distance: displayUnit('distance-km', moved) })
            : moved < 0 ? t('The shore here moved {distance} out to sea.', { distance: displayUnit('distance-km', -moved) })
              : t('The shore here did not move.'));
          if (data.tidal_range_m) {
            words.push(t('Tidal range {range}.', { range: displayUnit('length-m', data.tidal_range_m, 1) }));
          }
          host.innerHTML = sectionSvg(data, { escapeHtml, displayUnit })
            + `<p class="side-note">${escapeHtml(words.filter(Boolean).join(' '))}</p>`;
          drawSectionLine();
        } catch (error) {
          if (currentWorld(version, sectionVersion, worldId)) {
            host.innerHTML = `<p class="side-note">${escapeHtml(error.message)}</p>`;
          }
        }
      }

      /* The place under the pointer in the depth view, or null. */
      function pointerPlace(event) {
        const image = el('coast-lab-depth');
        if (!image || !coast.view) return null;
        const rect = image.getBoundingClientRect();
        if (!rect.width || !rect.height) return null;
        const fx = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
        const fy = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));
        return pointAt(coast.view, fx, fy);
      }

      /* The cross-section at `point`, the line moved there at once: asked
         one at a time, the newest place waiting while one is on its way,
         so a drag shows the coast under the pointer without a queue. */
      async function followSection(point) {
        probe = point;
        coast.centre = point;
        drawSectionLine();
        if (following) { followNext = point; return; }
        following = true;
        try {
          await showSection(point.lat, point.lon);
        } finally {
          following = false;
        }
        const next = followNext;
        followNext = null;
        if (next) followSection(next);
        else { probe = null; drawSectionLine(); }
      }

      function onImageClick(event) {
        // A press already answered on the pointer's way down is not asked again.
        if (pressHandled) { pressHandled = false; return; }
        const point = pointerPlace(event);
        if (!point) return;
        coast.centre = point;
        showSection(point.lat, point.lon);
      }

      /* Pressed and dragged: the line follows the pointer along the coast. */
      function onImagePointerDown(event) {
        if (event.button !== 0) return;
        const point = pointerPlace(event);
        if (!point) return;
        pressed = true;
        pressHandled = true;
        event.target.setPointerCapture?.(event.pointerId);
        event.preventDefault();
        followSection(point);
      }

      function onImagePointerMove(event) {
        if (!pressed) return;
        const point = pointerPlace(event);
        if (point) followSection(point);
      }

      function onImagePointerUp() {
        pressed = false;
      }

      /* The arrow keys move the line across the view (Shift: further),
         Enter or Space asks for the cross-section where it stands. */
      function onImageKey(event) {
        if (!coast.view) return;
        const steps = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        const from = coast.section?.shore || coast.centre || pointAt(coast.view, 0.5, 0.5);
        const at = placeIn(coast.view, from.lat, from.lon) || { fx: 0.5, fy: 0.5 };
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          followSection(pointAt(coast.view, at.fx, at.fy));
          return;
        }
        const step = steps[event.key];
        if (!step) return;
        event.preventDefault();
        const share = event.shiftKey ? 0.1 : 0.02;
        const fx = Math.min(1, Math.max(0, at.fx + step[0] * share));
        const fy = Math.min(1, Math.max(0, at.fy + step[1] * share));
        followSection(pointAt(coast.view, fx, fy));
      }

      function zoomBy(step) {
        const at = ZOOMS.indexOf(coast.zoom);
        const next = ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, at + step))];
        if (next === coast.zoom) return;
        if (coast.section && step > 0) coast.centre = { lat: coast.section.shore.lat, lon: coast.section.shore.lon };
        coast.zoom = next;
        refreshImage();
      }

      async function runTry() {
        const worldId = state.activeWorldId;
        const button = el('btn-coast-lab-try');
        if (!worldId || !coast.settings) return;
        const version = ++tryVersion;
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(`${base()}/try`, { method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ settings: coast.settings, divisor: coast.divisor }) });
            return { response: answer, data: await answer.json() };
          }, { control: button, working: t('Trying…'), notice: { title: t('Still trying the coast'),
            detail: t('The sea is wearing the coasts again at these settings.') } });
          if (!response.ok) throw new Error(data.error || t('the try could not run'));
          if (!currentWorld(version, tryVersion, worldId)) return;
          coast.tried = data;
          triedCurrent = true;
          coast.mode = 'try';
          showApply(Boolean(triedChanges()));
          setStatus(t('Nothing has been changed. This is a preview.'));
          render();
          if (coast.section) showSection(coast.section.shore.lat, coast.section.shore.lon);
        } catch (error) {
          if (currentWorld(version, tryVersion, worldId)) setStatus(error.message);
        }
      }

      function onControlInput(event) {
        const slider = event.target.closest?.('[data-coast-control]');
        if (!slider || !coast.settings) return;
        coast.settings[slider.dataset.coastControl] = Number(slider.value);
        const control = (coast.summary?.controls || []).find(row => row.id === slider.dataset.coastControl);
        const output = doc.querySelector?.(`[data-coast-value="${slider.dataset.coastControl}"]`);
        if (output && control) output.textContent = controlValue(control, slider.value);
        invalidateTry();
      }

      function invalidateTry() {
        tryVersion += 1;
        triedCurrent = false;
        showApply(false);
      }

      function setMode(mode) {
        if (mode !== 'saved' && mode !== 'try') return;
        if (mode === 'saved') tryVersion += 1;
        coast.mode = mode;
        showApply(Boolean(triedChanges()));
        if (mode === 'try' && !coast.tried) {
          render();
          runTry();
          return;
        }
        render();
        if (coast.section) showSection(coast.section.shore.lat, coast.section.shore.lon);
      }

      function showApply(visible) {
        el('btn-coast-lab-apply')?.classList.toggle('hidden', !visible);
      }

      /* The tried settings that differ from the world's own. */
      function triedChanges() {
        const tried = coast.tried;
        if (!tried || !triedCurrent || coast.mode !== 'try') return null;
        const changes = {};
        Object.entries(tried.settings || {}).forEach(([key, value]) => {
          if (Number(value) !== Number(tried.world_settings?.[key])) changes[key] = value;
        });
        return Object.keys(changes).length ? changes : null;
      }

      async function apply() {
        const worldId = state.activeWorldId;
        const changes = triedChanges();
        const button = el('btn-coast-lab-apply');
        if (!worldId || !changes) { showApply(false); return; }
        const version = ++applyVersion;
        const trial = tryVersion;
        const post = body => request(`${base()}/apply`, { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        setStatus('');
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await post({ settings: changes, preview: true });
            return { response: answer, data: await answer.json() };
          }, { control: button, working: t('Checking…'), notice: false });
          if (!response.ok) throw new Error(data.error || t('the rebuild could not be planned'));
          if (!currentWorld(version, applyVersion, worldId) || trial !== tryVersion) return;
          const description = [
            `${changeName(data)}.`,
            t('The whole world is simulated again with these coast settings. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
            // The rebuild's estimate, in the reader's language (its i18n sidecar).
            globalThis.AtlasInterfaceLanguage?.say?.(data.estimate?.i18n?.text, data.estimate?.text || '')
              ?? (data.estimate?.text || ''),
            data.generator?.title ? generatorLine(data.generator) : '',
          ].filter(Boolean).join(' ');
          if (!await requestConfirmation({
            eyebrow: t('Coast Lab'),
            title: t('Apply these coast settings and rebuild the world?'),
            description,
            confirmLabel: t('Apply and rebuild'),
          })) return;
          if (!currentWorld(version, applyVersion, worldId) || trial !== tryVersion) return;
          const started = await post({ settings: changes });
          const result = await started.json();
          if (!started.ok) throw new Error(result.error || t('the rebuild could not start'));
          if (!currentWorld(version, applyVersion, worldId)) return;
          showApply(false);
          // The rebuilt world's own settings are the tried ones: the next
          // open reads it afresh and starts from what happened.
          Object.assign(coast, { tried: null, mode: 'saved', settings: null });
          setStatus(t('Rebuilding: {label}.', { label: changeName(result) }));
          startJob(worldId, { kind: 'coast', startText: changeName(result),
            subtitle: t('Coast Lab · whole rebuild'),
            doneText: t('{label}. A restore point is in this world’s history.', { label: changeName(result) }) });
        } catch (error) {
          if (currentWorld(version, applyVersion, worldId)) setStatus(error.message);
        }
      }

      function close() {
        el('coast-lab-panel')?.classList.add('hidden');
        el('btn-coast-lab')?.setAttribute('aria-pressed', 'false');
      }

      function init() {
        if (initialized) return controller;
        const panel = el('coast-lab-panel');
        const toggle = el('btn-coast-lab');
        if (!panel || !toggle) return controller;
        initialized = true;
        listen(toggle, 'click', () => {
          const opening = panel.classList.contains('hidden');
          panel.classList.toggle('hidden', !opening);
          toggle.setAttribute('aria-pressed', String(opening));
          // Read again on every open: a rebuild may have changed the coasts
          // (the server keeps the read while the saved world is unchanged).
          if (opening) load();
        });
        listen(el('btn-close-coast-lab'), 'click', close);
        listen(panel, 'click', event => {
          const mode = event.target.closest?.('[data-coast-mode]');
          if (mode) setMode(mode.dataset.coastMode);
          const zoom = event.target.closest?.('[data-coast-zoom]');
          if (zoom) {
            if (zoom.dataset.coastZoom === 'world') { coast.zoom = 1; refreshImage(); }
            else zoomBy(zoom.dataset.coastZoom === 'in' ? 1 : -1);
          }
        });
        listen(el('coast-lab-depth'), 'click', onImageClick);
        listen(el('coast-lab-depth'), 'pointerdown', onImagePointerDown);
        listen(el('coast-lab-depth'), 'pointermove', onImagePointerMove);
        listen(el('coast-lab-depth'), 'pointerup', onImagePointerUp);
        listen(el('coast-lab-depth'), 'pointercancel', onImagePointerUp);
        listen(el('coast-lab-depth'), 'keydown', onImageKey);
        // A picture is not dragged out of the panel as a file.
        listen(el('coast-lab-depth'), 'dragstart', event => event.preventDefault());
        listen(el('coast-lab-depth'), 'error', () => {
          if (!coast.summary || el('coast-lab-panel')?.classList.contains('hidden')) return;
          setStatus(t('The depth view could not load. Change a setting to try again.'));
        });
        listen(el('coast-lab-overlay'), 'change', event => {
          coast.overlay = event.target.value;
          renderLegend();
          refreshImage();
        });
        listen(el('coast-lab-sea-level'), 'input', event => {
          coast.seaLevel = Number(event.target.value) || 0;
          showSeaLevel();
          scheduleImage();
        });
        listen(el('coast-lab-sea-level'), 'change', () => {
          if (coast.section) showSection(coast.section.shore.lat, coast.section.shore.lon);
        });
        listen(el('coast-lab-controls'), 'input', onControlInput);
        listen(el('coast-lab-divisor'), 'change', event => {
          coast.divisor = Number(event.target.value);
          invalidateTry();
        });
        listen(el('btn-coast-lab-try'), 'click', runTry);
        listen(el('btn-coast-lab-apply'), 'click', apply);
        /* The map swallows pointer events for panning; keep the panel's own. */
        ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
          listen(panel, type, event => event.stopPropagation());
        });
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        loadVersion += 1; tryVersion += 1; sectionVersion += 1; applyVersion += 1;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init, dispose, load, render, close, apply,
        try: runTry,
        section: showSection,
        setMode,
        state: () => ({ mode: coast.mode, overlay: coast.overlay, seaLevel: coast.seaLevel,
          zoom: coast.zoom, settings: coast.settings ? { ...coast.settings } : null,
          tried: Boolean(coast.tried) }),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, windowFor, pointAt, placeIn, sectionSvg, ZOOMS };
  }));
