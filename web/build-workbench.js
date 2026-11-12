/* CartoVox — work on a world while it is still being built.

   A build shows its relief a few seconds in and its biomes a little later
   (world/live_preview.py), long before the world is saved. The frames used to
   be something to look at while waiting; this makes them somewhere to work.
   Beside each frame the build writes the numbers it was drawn from, and this
   workbench, opened from the build window, lets the author:

   * stage terrain edits over the relief -- the very ground a rebuild applies
     sculpt edits to -- drawn live by the Sculptor's own engine
     (sculpt-engine.js / sculpt-live.js), and story pins beside them;
   * read any cell's height, and its climate and biome once those exist, and
     measure distances along the surface;
   * read a partial account of the planet from the stages that exist.

   What it never does is touch the running build. Staged edits are a queue in
   the browser (staged-edits.js); when the world is saved they are offered to
   the Sculptor as ordinary pending edits, where the usual review and Apply &
   re-simulate take over. A cancelled or failed build keeps the queue for the
   next one. What is not possible yet -- towns, realms, features, names and
   lore -- is listed with the reason, never shown as a control that fails.

   The build window hears of each poll through the `cartovox:build-status`
   event generation-runner.js dispatches; this module owns everything else. */
(function attachAtlasBuildWorkbench(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBuildWorkbench = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function buildWorkbench(root) {
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-GB's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-GB', given)))(value, options, 'en-GB');
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // The workbench's words in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  'use strict';

  const TYPED = Object.freeze({
    '<f4': Float32Array, '<i2': Int16Array, '<u2': Uint16Array,
    '|u1': Uint8Array, '<u1': Uint8Array,
  });

  /** Parse a packed live field (world/live_preview.py `pack_fields`). */
  function decodeLiveField(buffer) {
    const bytes = new Uint8Array(buffer);
    const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
    if (magic !== 'CVLF') throw new Error(t('The build handed back a field in an unknown format'));
    const length = new DataView(buffer).getUint32(4, true);
    const header = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + length)));
    const start = 8 + length;
    const arrays = {};
    for (const row of header.arrays || []) {
      const Type = TYPED[row.dtype];
      if (!Type) continue;
      // A copy, so every view starts on its own boundary whatever the header
      // length was.
      arrays[row.name] = new Type(buffer.slice(start + row.offset, start + row.offset + row.bytes));
    }
    return { header, arrays };
  }

  /* The sculpt tools a workbench offers, as the Sculptor's own records
     (sculpt-preview.js `operationForTool`), so a staged edit is exactly the
     edit the Sculptor would have written. */
  const TERRAIN_TOOLS = Object.freeze({
    raise: { tool: 'mountain', label: 'raise' },
    lower: { tool: 'basin', label: 'basin' },
    plateau: { tool: 'plateau', label: 'plateau' },
    ridge: { tool: 'ridge', label: 'ridge' },
    island: { tool: 'land', label: 'island' },
  });

  function greatCircleKm(radiusKm, a, b) {
    const rad = Math.PI / 180;
    const p1 = a.lat * rad; const p2 = b.lat * rad;
    const dp = p2 - p1; const dl = (b.lon - a.lon) * rad;
    const h = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    return 2 * radiusKm * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  function place(lat, lon) {
    return `${decimalText(Math.abs(lat).toFixed(1))}°${lat >= 0 ? 'N' : 'S'} `
      + `${decimalText(Math.abs(lon).toFixed(1))}°${lon >= 0 ? 'E' : 'W'}`;
  }

  function metres(value) {
    return `${localeNumber(Math.round(value), { signDisplay: 'negative' })} m`;
  }

  function percent(value) {
    return `${decimalText((value * 100).toFixed(value < 0.1 ? 1 : 0))}%`;
  }

  /* A reading of the stages that exist: the parts of the Planet Advisor's
     questions that can already be answered, and nothing more. Areas are
     weighted by the cosine of latitude, as the grid's cells are. */
  function knownSoFar(relief, biomes) {
    const rows = [];
    if (relief) {
      const { width: w, height: h } = relief.header;
      const elevation = relief.arrays.elevation;
      let total = 0; let land = 0; let high = 0; let north = 0;
      let top = -Infinity; let bottom = Infinity;
      for (let r = 0; r < h; r += 1) {
        const weight = Math.cos((90 - (r + 0.5) * 180 / h) * Math.PI / 180);
        for (let c = 0; c < w; c += 1) {
          const value = elevation[r * w + c];
          total += weight;
          if (value > top) top = value;
          if (value < bottom) bottom = value;
          if (value >= 0) {
            land += weight;
            if (value > 2000) high += weight;
            if (r < h / 2) north += weight;
          }
        }
      }
      rows.push(['Land', `${percent(land / total)} of the surface`]);
      rows.push(['Highest ground', metres(top)]);
      rows.push(['Deepest sea floor', metres(bottom)]);
      if (land > 0) {
        // Generated worlds carry 14–22% of their land above 2 km; past about
        // a third, the ground above the shore freezes (the measure that
        // explained an imported world that came back mostly ice).
        const share = high / land;
        rows.push(['Land above 2,000 m', `${percent(share)} (generated worlds run 14–22%`
          + `${share > 1 / 3 ? '; past a third, most ground above the shore freezes' : ''})`]);
        rows.push(['Land in the north', percent(north / land)]);
      }
    }
    if (biomes) {
      const { width: w, height: h } = biomes.header;
      const keys = biomes.header.biome_keys || [];
      const names = biomes.header.biome_names || [];
      const water = new Set(['ocean', 'shelf', 'reef']);
      const ids = biomes.arrays.biome_id;
      const temp = biomes.arrays.temperature_c;
      const scale = biomes.header.scales?.temperature_c || 0.1;
      const area = new Map();
      let land = 0; let warmth = 0;
      for (let r = 0; r < h; r += 1) {
        const weight = Math.cos((90 - (r + 0.5) * 180 / h) * Math.PI / 180);
        for (let c = 0; c < w; c += 1) {
          const i = r * w + c;
          if (water.has(keys[ids[i]])) continue;
          land += weight;
          warmth += weight * temp[i] * scale;
          area.set(ids[i], (area.get(ids[i]) || 0) + weight);
        }
      }
      if (land > 0) {
        rows.push(['Mean land temperature', `${decimalText(unsignedZero((warmth / land).toFixed(1)))} °C`]);
        const top = [...area.entries()].sort((a, b) => b[1] - a[1]).slice(0, 4);
        rows.push(['Most of the land is', top.map(([id, value]) =>
          `${names[id] || 'unclassified'} ${percent(value / land)}`).join(', ')]);
      }
    }
    return rows;
  }

  function create(context = {}) {
    const doc = context.document || root.document;
    const win = context.window || root;
    const storage = context.storage || win.localStorage;
    const staged = win.AtlasStagedEdits;
    const preview = () => win.AtlasSculptPreview;
    const request = context.fetch || ((...args) => win.fetch(...args));
    const queue = staged.createQueue({
      storage,
      prepare: (bucket, value) => preview()?.prepareOperation?.(bucket, value) || value,
    });

    const state = {
      worldId: null, kind: null, status: null, currentStep: '',
      stages: new Set(), fields: {}, frames: {},
      relief: null, biomes: null, loading: null, error: null, failed: new Set(),
      open: false, tool: 'inspect', view: 'terrain', measureFrom: null,
      measureTo: null, readout: '', live: null,
    };
    /* What each list was last drawn from. The build polls every second, and
       a list rebuilt that often would take the keyboard focus (and a click
       in flight) with it. */
    const drawn = { queue: null, availability: null, known: null };

    function node(id) { return doc.getElementById(id); }

    function engaged() {
      return Boolean(state.worldId) && (state.kind === 'generation' || state.stages.size > 0);
    }

    function running() {
      return state.status === 'running' || state.status === 'queued';
    }

    /* ----- the build, as the runner reports it ---------------------------- */

    function onStatus(event) {
      const detail = event?.detail || {};
      if (!detail.worldId) return;
      const frameStages = Object.keys(detail.frame?.fields || {});
      // Only a new world's build brings frames. A rebuild -- including the
      // one that applies these very edits -- polls through the same runner
      // for the same world, and is not this workbench's business.
      if (detail.kind && detail.kind !== 'generation' && !frameStages.length) return;
      if (detail.worldId !== state.worldId) resetBuild(detail.worldId);
      state.kind = detail.kind || state.kind;
      state.status = detail.status || state.status;
      state.currentStep = detail.currentStep || state.currentStep;
      for (const stage of frameStages) {
        state.stages.add(stage);
        state.fields[stage] = detail.frame.fields[stage];
      }
      if (detail.frame?.stage && detail.frame.file) {
        state.frames[detail.frame.stage] = detail.frame.file;
      }
      follow();
      state.failed.clear();
      if (state.open) ensureFields();
      render();
    }

    /* The staged queue follows the build on screen. A running build takes
       the edits a cancelled or failed build left (the release promise); a
       finished build keeps its own, which are offered for that world and no
       other. */
    function follow() {
      if (running()) {
        queue.bind({ world_id: state.worldId });
        settleUnknown();
      } else if (['completed', 'failed', 'cancelled'].includes(state.status)) {
        queue.settle(state.worldId, state.status);
      }
    }

    /* A queue whose build ended while no page was watching does not know
       how it ended, so it is neither carried nor dropped until the server
       says. Asked once per build per page. */
    const asked = new Set();
    function settleUnknown() {
      for (const worldId of queue.unsettled()) {
        if (asked.has(worldId)) continue;
        asked.add(worldId);
        (async () => {
          try {
            const response = await request(
              `/api/generate/status?world_id=${encodeURIComponent(worldId)}`);
            if (!response.ok) return;
            const data = await response.json();
            if (!['completed', 'failed', 'cancelled'].includes(data?.status)) return;
            const showing = state.worldId;
            queue.settle(worldId, data.status);
            // Back to the build on screen, taking the queue if it was left.
            if (running() && showing) queue.bind({ world_id: showing });
            else if (showing) queue.settle(showing, state.status);
            syncLive();
            render();
          } catch (_) {
            // Unknown stays unknown: the edits are kept, not carried.
          }
        })();
      }
    }

    function resetBuild(worldId) {
      drawn.queue = drawn.availability = drawn.known = null;
      state.worldId = worldId;
      state.kind = null;
      state.status = null;
      state.stages = new Set();
      state.fields = {};
      state.frames = {};
      state.relief = null;
      state.biomes = null;
      state.loading = null;
      state.error = null;
      state.failed = new Set();
      state.measureFrom = null;
      state.measureTo = null;
      state.live?.unload?.();
      state.live = null;
    }

    /* ----- the fields ------------------------------------------------------- */

    async function fetchField(stage) {
      const path = state.fields[stage];
      const id = encodeURIComponent(state.worldId);
      const response = await request(`/api/worlds/${id}/file/${path}`);
      if (!response.ok) {
        throw new Error(state.status === 'running'
          ? t('The build did not hand over its field. Try again in a moment.')
          : t('The build has ended, and its working fields went with it.'));
      }
      return decodeLiveField(await response.arrayBuffer());
    }

    /* Fetched only once the author opens the workbench: a build nobody works
       on costs the browser nothing. */
    function ensureFields() {
      // Once the build has ended its fields are gone: asking would only
      // produce a missing file.
      if (state.loading || !state.worldId || !running()) return state.loading;
      const wanted = ['relief', 'biomes'].filter(stage =>
        state.fields[stage] && !state[stage] && !state.failed.has(stage));
      if (!wanted.length) return null;
      const worldId = state.worldId;
      state.loading = (async () => {
        for (const stage of wanted) {
          try {
            const field = await fetchField(stage);
            if (worldId !== state.worldId) return;
            state[stage] = field;
            if (stage === 'relief') adoptRelief(field);
            state.error = null;
          } catch (error) {
            // Not asked again until the next poll, so a missing file is one
            // request a second at most rather than a loop.
            if (worldId === state.worldId) {
              state.error = error.message;
              state.failed.add(stage);
            }
          }
        }
      })().finally(() => {
        if (worldId === state.worldId) {
          state.loading = null;
          render();
          // A stage may have arrived while this one loaded.
          if (state.open) ensureFields();
        }
      });
      return state.loading;
    }

    function adoptRelief(field) {
      const Live = win.AtlasSculptLive?.LiveSculpt;
      const canvas = node('build-workbench-canvas');
      if (!Live || !canvas) return;
      const live = new Live({ canvas, projection: () => null, onChange: () => {} });
      live.adopt({ ...field.header, protections: [], active_revision: 'building' },
        Float64Array.from(field.arrays.elevation));
      live.setView(state.view === 'terrain' ? 'terrain' : 'change');
      live.layout({ width: field.header.width, height: field.header.height });
      state.live = live;
      syncLive();
    }

    function syncLive() {
      if (!state.live) return;
      state.live.setOperations(queue.list()
        .filter(edit => edit.bucket === 'elevation_nudges')
        .map(edit => edit.value));
      state.live.scheduleRender();
    }

    /* ----- the sheet -------------------------------------------------------- */

    function pointAt(event) {
      const sheet = node('build-workbench-sheet');
      const rect = sheet.getBoundingClientRect();
      const fx = (event.clientX - rect.left) / rect.width;
      const fy = (event.clientY - rect.top) / rect.height;
      if (!(fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1)) return null;
      return {
        lat: Math.round((90 - fy * 180) * 100) / 100,
        lon: Math.round((-180 + fx * 360) * 100) / 100,
      };
    }

    function cellIndex(header, lat, lon) {
      const row = Math.min(header.height - 1, Math.max(0, Math.floor((90 - lat) / 180 * header.height)));
      const col = ((Math.floor((lon + 180) / 360 * header.width) % header.width) + header.width) % header.width;
      return row * header.width + col;
    }

    function describeCell(point) {
      const parts = [place(point.lat, point.lon)];
      if (state.live?.ready) {
        const base = state.live.savedHeightAt(point.lat, point.lon);
        const now = state.live.heightAt(point.lat, point.lon);
        parts.push(t('{height} as the plates left it', { height: metres(base) })
          + (Math.abs(now - base) > 0.5 ? ` (${t('{height} with your staged edits', { height: metres(now) })})` : ''));
        parts.push(now >= 0 ? t('land') : t('sea'));
      }
      if (state.biomes) {
        const { header, arrays } = state.biomes;
        const i = cellIndex(header, point.lat, point.lon);
        const name = header.biome_names?.[arrays.biome_id[i]];
        if (name) parts.push(name);
        parts.push(t('{value} °C mean', { value: decimalText(unsignedZero((arrays.temperature_c[i] * (header.scales?.temperature_c || 0.1)).toFixed(1))) }));
        parts.push(t('{value} mm of rain a year', { value: localeNumber(Math.round(arrays.precipitation_mm[i])) }));
      }
      return parts.join(' · ');
    }

    function onPointerMove(event) {
      if (!state.relief) return;
      const point = pointAt(event);
      if (!point) return;
      const readout = node('build-workbench-readout');
      if (readout && state.tool !== 'measure') readout.textContent = describeCell(point);
    }

    function onSheetClick(event) {
      const point = pointAt(event);
      if (!point || !state.relief) return;
      const readout = node('build-workbench-readout');
      if (state.tool === 'inspect') {
        if (readout) readout.textContent = describeCell(point);
        return;
      }
      if (state.tool === 'measure') {
        if (!state.measureFrom || state.measureTo) {
          state.measureFrom = point;
          state.measureTo = null;
          if (readout) readout.textContent = t('From {place} — click where to measure to.', { place: place(point.lat, point.lon) });
        } else {
          state.measureTo = point;
          const km = greatCircleKm(state.relief.header.radius_km, state.measureFrom, point);
          if (readout) {
            readout.textContent = t('{from} to {to}: {distance} km along the surface.', {
              from: place(state.measureFrom.lat, state.measureFrom.lon), to: place(point.lat, point.lon),
              distance: localeNumber(Math.round(km)) });
          }
        }
        renderMarks();
        return;
      }
      if (!running()) {
        if (readout) readout.textContent = t('The build is over; nothing more can be staged here.');
        return;
      }
      stage(point);
    }

    function stage(point) {
      const readout = node('build-workbench-readout');
      try {
        let edit;
        if (state.tool === 'pin') {
          const name = String(node('build-workbench-pin-name')?.value || '').trim()
            || 'Unnamed landmark';
          edit = queue.add('custom_pois', {
            name, kind: 'Landmark', description: '', lat: point.lat, lon: point.lon,
          }, { stage: 'relief', label: 'story pin' });
        } else {
          const spec = TERRAIN_TOOLS[state.tool];
          const radius = Number(node('build-workbench-radius')?.value || 300);
          const height = Number(node('build-workbench-height')?.value || 1200);
          const bearing = Number(node('build-workbench-bearing')?.value || 0);
          const record = preview()?.operationForTool?.(spec.tool, radius, height, bearing);
          if (!record) throw new Error(t('The Sculptor’s tools have not loaded yet.'));
          const label = record.label || spec.label;
          delete record.label;
          edit = queue.add('elevation_nudges', { ...record, lat: point.lat, lon: point.lon },
            { stage: 'relief', label });
        }
        if (readout) readout.textContent = t('Staged: {edit}. The build is not changed.', { edit: staged.describe(edit) });
      } catch (error) {
        if (readout) readout.textContent = error.message;
      }
      syncLive();
      render();
    }

    function renderMarks() {
      const svg = node('build-workbench-marks');
      if (!svg) return;
      const planet = state.relief?.header?.radius_km || 6371;
      const degPerKm = 180 / (Math.PI * planet);
      const marks = queue.list().map(edit => {
        const x = edit.value.lon + 180;
        const y = 90 - edit.value.lat;
        if (edit.bucket === 'custom_pois') {
          return `<g class="build-workbench-pin"><path d="M${x} ${y - 2.4}l1.6 2.4-1.6 2.4-1.6-2.4z"></path>`
            + `<text x="${x + 2.4}" y="${y + 1}">${String(edit.value.name).replace(/[&<>"]/g, '')}</text></g>`;
        }
        const ry = Math.max(0.6, Number(edit.value.radius_km) * degPerKm);
        const rx = Math.min(60, ry / Math.max(0.2, Math.cos(edit.value.lat * Math.PI / 180)));
        return `<ellipse class="build-workbench-edit" cx="${x}" cy="${y}" rx="${rx.toFixed(2)}" ry="${ry.toFixed(2)}"></ellipse>`;
      });
      if (state.measureFrom) {
        const a = state.measureFrom; const b = state.measureTo || a;
        marks.push(`<line class="build-workbench-measure" x1="${a.lon + 180}" y1="${90 - a.lat}" `
          + `x2="${b.lon + 180}" y2="${90 - b.lat}"></line>`);
      }
      svg.innerHTML = marks.join('');
    }

    /* ----- the panel -------------------------------------------------------- */

    function statusLine() {
      if (!state.worldId) return t('No world is being built.');
      if (state.status === 'completed') {
        return t('The world is saved. Staged edits can now be applied through the Sculptor’s review.');
      }
      if (state.status === 'failed') {
        return t('The build failed. Your staged edits are kept for the next build.');
      }
      if (state.status === 'cancelled') {
        return t('The build was cancelled. Your staged edits are kept for the next build.');
      }
      if (state.error) return state.error;
      if (state.status === 'queued') {
        return t('Waiting to build. Shaping opens once the build reaches the terrain.');
      }
      if (!state.stages.has('relief')) {
        return t('Nothing to work on yet: the plates are still moving. The tools open when the land appears.');
      }
      if (state.loading && !state.relief) return t('Loading the relief…');
      return state.stages.has('biomes')
        ? t('Climate and biomes are solved. Towns, names and maps are still being made; the build is not changed by anything here.')
        : t('The land and relief exist. Climate, rivers and biomes are being solved; the build is not changed by anything here.');
    }

    function renderAvailability() {
      const list = node('build-workbench-availability');
      if (!list) return;
      const stages = [...state.stages].filter(stage => state[stage] || state.status === 'completed');
      const key = `${stages.join(',')}|${state.status}`;
      if (drawn.availability === key) return;
      drawn.availability = key;
      list.innerHTML = '';
      for (const row of staged.availability(stages, state.status || 'running')) {
        const item = doc.createElement('li');
        item.className = `build-workbench-can ${row.ready ? 'is-ready' : 'is-not-yet'}`;
        item.dataset.can = row.key;
        const title = doc.createElement('strong');
        title.textContent = row.ready ? t('Now · {title}', { title: row.title }) : t('Not yet · {title}', { title: row.title });
        const text = doc.createElement('span');
        text.textContent = row.text;
        item.append(title, text);
        list.appendChild(item);
      }
    }

    function renderQueue() {
      const list = node('build-workbench-staged');
      const plan = queue.plan();
      const key = queue.list().map(edit => edit.value.id).join(',');
      if (drawn.queue === key) return;
      drawn.queue = key;
      const note = node('build-workbench-plan');
      if (note) note.textContent = plan.text;
      if (list) {
        list.innerHTML = '';
        for (const edit of queue.list()) {
          const item = doc.createElement('li');
          item.dataset.stagedId = edit.value.id;
          const text = doc.createElement('span');
          text.textContent = staged.describe(edit);
          const remove = doc.createElement('button');
          remove.type = 'button';
          remove.className = 'btn btn-ghost btn-sm';
          remove.textContent = t('Remove');
          remove.setAttribute('aria-label', t('Remove {item}', { item: staged.describe(edit) }));
          remove.addEventListener('click', () => {
            queue.remove(edit.value.id);
            syncLive();
            render();
          });
          item.append(text, remove);
          list.appendChild(item);
        }
      }
      const clear = node('btn-build-workbench-clear');
      if (clear) clear.hidden = !plan.total;
    }

    function renderKnown() {
      const host = node('build-workbench-known');
      if (!host) return;
      const key = `${Boolean(state.relief)}|${Boolean(state.biomes)}|${state.worldId}`;
      if (drawn.known === key) return;
      drawn.known = key;
      const rows = knownSoFar(state.relief, state.biomes);
      host.innerHTML = '';
      if (!rows.length) {
        const empty = doc.createElement('p');
        empty.className = 'side-note';
        empty.textContent = t('Nothing is known yet: the first reading comes with the relief.');
        host.appendChild(empty);
        return;
      }
      const list = doc.createElement('dl');
      for (const [term, value] of rows) {
        const dt = doc.createElement('dt'); dt.textContent = term;
        const dd = doc.createElement('dd'); dd.textContent = value;
        list.append(dt, dd);
      }
      host.appendChild(list);
    }

    function renderSheet() {
      const under = node('build-workbench-under');
      const frame = state.view === 'biomes' ? state.frames.biomes
        : state.view === 'change' ? state.frames.relief : null;
      if (under) {
        if (frame && state.worldId) {
          const src = `/api/worlds/${encodeURIComponent(state.worldId)}/file/${frame}`;
          if (under.dataset.src !== src) {
            under.dataset.src = src;
            under.src = src;
          }
          under.hidden = false;
        } else {
          under.hidden = true;
        }
      }
      node('build-workbench-sheet')?.classList.toggle('is-waiting', !state.relief);
      const biomesOption = node('build-workbench-view')?.querySelector('option[value="biomes"]');
      if (biomesOption) biomesOption.disabled = !state.frames.biomes;
      renderMarks();
    }

    function renderTools() {
      const workable = Boolean(state.relief) && running();
      for (const button of doc.querySelectorAll('[data-workbench-tool]')) {
        const tool = button.dataset.workbenchTool;
        const staging = tool !== 'inspect' && tool !== 'measure';
        button.disabled = staging ? !workable : !state.relief;
        button.setAttribute('aria-pressed', String(state.tool === tool));
      }
      const terrain = Boolean(TERRAIN_TOOLS[state.tool]);
      node('build-workbench-terrain-controls')?.toggleAttribute('hidden', !terrain);
      node('build-workbench-bearing-row')?.toggleAttribute('hidden', state.tool !== 'ridge');
      node('build-workbench-pin-row')?.toggleAttribute('hidden', state.tool !== 'pin');
      const radius = node('build-workbench-radius');
      const radiusOut = node('build-workbench-radius-value');
      if (radius && radiusOut) radiusOut.textContent = `${radius.value} km`;
      const height = node('build-workbench-height');
      const heightOut = node('build-workbench-height-value');
      if (height && heightOut) heightOut.textContent = `${height.value} m`;
    }

    /* The build window and the dock say what is live, in one line each. */
    function renderBuildWindow() {
      const count = queue.count();
      const button = node('btn-build-workbench');
      if (button) {
        // A queued build has no terrain to shape and no tools to open.
        const show = engaged() && running() && state.status !== 'queued';
        button.classList.toggle('hidden', !show);
        button.hidden = !show;
      }
      const apply = node('btn-apply-staged-edits');
      // Offered only for the world whose own build the edits were staged over.
      const offer = state.status === 'completed' && count > 0 && engaged()
        && queue.belongsTo(state.worldId);
      for (const control of [apply, node('btn-build-workbench-apply')]) {
        if (!control) continue;
        control.classList.toggle('hidden', !offer);
        control.hidden = !offer;
        control.textContent = count === 1 ? t('Apply your 1 staged edit') : t('Apply your {count} staged edits', { count });
      }
      const lines = [node('generation-live-work'), node('dock-live-work')];
      let text = '';
      if (engaged()) {
        if (state.status === 'queued') {
          text = count
            ? t('Shaping opens once the build reaches the terrain · {count} edits kept from an earlier build.', { count })
            : t('Shaping opens once the build reaches the terrain.');
        } else if (running()) {
          text = state.stages.has('relief')
            ? (!count ? t('Terrain is ready to shape while the rest builds.')
              : count === 1 ? t('Terrain is ready to shape while the rest builds · 1 edit staged, applied after the world is saved.')
                : t('Terrain is ready to shape while the rest builds · {count} edits staged, applied after the world is saved.', { count }))
            : (!count ? t('Nothing to shape yet — the plates are still moving.')
              : count === 1 ? t('Nothing to shape yet — the plates are still moving · 1 edit kept from an earlier build.')
                : t('Nothing to shape yet — the plates are still moving · {count} edits kept from an earlier build.', { count }));
        } else if (count && state.status === 'completed') {
          text = count === 1 ? t('1 staged edit is waiting. Applying opens them in the Sculptor for review.')
            : t('{count} staged edits are waiting. Applying opens them in the Sculptor for review.', { count });
        } else if (count) {
          text = count === 1 ? t('1 staged edit is kept for the next build.')
            : t('{count} staged edits are kept for the next build.', { count });
        }
      }
      for (const line of lines) {
        if (!line) continue;
        line.textContent = text;
        line.classList.toggle('hidden', !text);
      }
    }

    function render() {
      renderBuildWindow();
      if (!state.open) return;
      const status = node('build-workbench-status');
      if (status) status.textContent = statusLine();
      renderTools();
      renderQueue();
      renderAvailability();
      renderKnown();
      renderSheet();
      node('build-workbench')?.setAttribute('data-build-status', state.status || 'idle');
    }

    /* ----- opening, closing, applying -------------------------------------- */

    function open() {
      const dialog = node('build-workbench');
      if (!dialog) return false;
      state.open = true;
      drawn.queue = drawn.availability = drawn.known = null;
      // The build window steps aside rather than stacking under this one;
      // "Back to progress" brings it back exactly as it was.
      node('generation-modal')?.classList.add('hidden');
      dialog.classList.remove('hidden');
      ensureFields();
      render();
      node('btn-close-build-workbench')?.focus?.();
      return true;
    }

    function close() {
      state.open = false;
      node('build-workbench')?.classList.add('hidden');
      node('generation-modal')?.classList.remove('hidden');
      renderBuildWindow();
    }

    function raiseSculptor() {
      if (node('editor-toolbar')?.open) return;
      const button = node('btn-open-sculptor');
      if (!button) return;
      // Sculpt terrain is on the dock; Focus puts it away with the panels.
      if (node('btn-focus-map')?.getAttribute?.('aria-pressed') === 'true') {
        node('btn-focus-map').click();
      }
      button.click();
    }

    /* The staged edits become the Sculptor's pending edits, where the author
       reviews them and chooses Review & re-simulate -- the same path as any
       edit made on the saved world. Nothing is re-simulated from here. */
    async function apply() {
      const worldId = state.worldId;
      const bridge = win.AtlasEditorBridge;
      if (!worldId || state.status !== 'completed' || !queue.count() || !bridge) return false;
      if (!queue.belongsTo(worldId)) return false;
      const control = node('build-workbench')?.classList.contains('hidden')
        ? node('btn-apply-staged-edits') : node('btn-build-workbench-apply');
      const work = async () => {
        if (bridge.state?.activeWorldId !== worldId) await bridge.reloadWorld(worldId);
        const editor = win.mapEditor;
        if (!editor || editor.currentWorldId !== worldId) {
          throw new Error(t('The saved world did not open, so the edits are still staged.'));
        }
        node('build-workbench')?.classList.add('hidden');
        node('generation-modal')?.classList.add('hidden');
        state.open = false;
        win.switchTab?.('studio');
        raiseSculptor();
        // The queue of the world just opened, whatever the build window shows now.
        queue.settle(worldId, 'completed');
        const edits = queue.take();
        for (const edit of edits) editor.recordOperation(edit.bucket, edit.value);
        editor.syncPreviewOverlay?.();
        const plan = staged.plan(edits);
        bridge.notify?.('completed',
          edits.length === 1 ? t('1 staged edit is now pending in the Sculptor')
            : t('{count} staged edits are now pending in the Sculptor', { count: edits.length }),
          plan.path === 'resume'
            ? t('Review them, then choose {review}: pins alone resume from the saved simulation.', {review: t('Review & re-simulate')})
            : t('Review them, then choose {review} to rebuild the world with them.', {review: t('Review & re-simulate')}));
        return edits.length;
      };
      try {
        const tracker = win.AtlasInteractionState?.track;
        return typeof tracker === 'function'
          ? await tracker(doc, work, { control, working: t('Opening…'),
            notice: { title: t('Opening the saved world'), detail: t('Your staged edits go to the Sculptor once it is open.') } })
          : await work();
      } catch (error) {
        const readout = node('build-workbench-readout');
        if (readout) readout.textContent = error.message;
        bridge.notify?.('failed', t('The staged edits were not applied'), error.message,
          t('They are still staged; try again from the build window.'));
        return false;
      } finally {
        render();
      }
    }

    function setTool(tool) {
      state.tool = tool;
      state.measureFrom = null;
      state.measureTo = null;
      render();
    }

    function setView(view) {
      state.view = ['terrain', 'change', 'biomes'].includes(view) ? view : 'terrain';
      state.live?.setView(state.view === 'terrain' ? 'terrain' : 'change');
      state.live?.scheduleRender();
      render();
    }

    /* The world built here took its name as a folder when its build ended
       (world/world_move.py): the queue staged over it goes with it. */
    function onWorldMoved(event) {
      const { from, to } = event?.detail || {};
      if (!from || !to) return;
      queue.rename?.(from, to);
      if (state.worldId === from) state.worldId = to;
      render();
    }

    function init() {
      doc.addEventListener('cartovox:build-status', onStatus);
      doc.addEventListener('cartovox:world-moved', onWorldMoved);
      node('btn-build-workbench')?.addEventListener('click', open);
      node('btn-close-build-workbench')?.addEventListener('click', close);
      node('btn-build-workbench-back')?.addEventListener('click', close);
      node('btn-build-workbench-apply')?.addEventListener('click', apply);
      node('btn-apply-staged-edits')?.addEventListener('click', apply);
      node('btn-build-workbench-clear')?.addEventListener('click', () => {
        queue.clear();
        syncLive();
        render();
      });
      node('build-workbench')?.addEventListener('keydown', event => {
        if (event.key === 'Escape') { event.stopPropagation(); close(); }
      });
      for (const button of doc.querySelectorAll('[data-workbench-tool]')) {
        button.addEventListener('click', () => setTool(button.dataset.workbenchTool));
      }
      node('build-workbench-view')?.addEventListener('change', event => setView(event.target.value));
      for (const id of ['build-workbench-radius', 'build-workbench-height', 'build-workbench-bearing']) {
        node(id)?.addEventListener('input', renderTools);
      }
      const sheet = node('build-workbench-sheet');
      sheet?.addEventListener('click', onSheetClick);
      sheet?.addEventListener('pointermove', onPointerMove);
      render();
      return controller;
    }

    const controller = Object.freeze({
      init, open, close, apply, setTool, setView, stage,
      queue, state, knownSoFar: () => knownSoFar(state.relief, state.biomes),
      ready: () => Boolean(state.live?.ready),
    });
    return controller;
  }

  return { create, decodeLiveField, knownSoFar, greatCircleKm, TERRAIN_TOOLS };
}));

/* Wired once the page (and the Sculptor's modules) have loaded. */
if (typeof window !== 'undefined' && typeof document !== 'undefined'
    && window.AtlasStagedEdits) {
  const startBuildWorkbench = () => {
    if (window.buildWorkbench) return;
    window.buildWorkbench = window.AtlasBuildWorkbench.create().init();
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startBuildWorkbench, { once: true });
  } else {
    startBuildWorkbench();
  }
}
