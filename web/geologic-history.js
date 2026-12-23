/* CartoVox Deep Time workflow and starting-crust authoring controller. */
(function attachAtlasGeologicHistory(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGeologicHistory = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function geologicHistoryModule() {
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
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* One colour per painted plate, readable over white crust and dark sea
       at the overlay's opacity. Plates past the list wrap round it. */
    const PLATE_COLOURS = [
      [230, 25, 75], [60, 180, 75], [255, 225, 25], [67, 99, 216],
      [245, 130, 49], [145, 30, 180], [66, 212, 244], [240, 50, 230],
      [191, 239, 69], [250, 190, 212], [70, 153, 144], [220, 190, 255],
      [154, 99, 36], [255, 250, 200], [128, 0, 0], [170, 255, 195],
      [128, 128, 0], [255, 216, 177], [0, 0, 117], [169, 169, 169],
      [255, 105, 180], [0, 128, 255], [210, 180, 140], [124, 252, 0],
    ];
    const PLATE_SCALE = 2;
    const CONTINUATIONS = Object.freeze([
      [100, 'btn-continue-history'], [200, 'btn-continue-history-200'], [400, 'btn-continue-history-400'],
    ]);
    const STEP_MYR = 5;
    const SNAPSHOT_MYR = 20;

    function estimateRunSeconds(height, duration) {
      // Reference runs at heights 120 and 180 kept 71 eras in 1,400 million
      // years. Scale simulation by steps and saving by the number of eras.
      const scale = (height / 120) ** 1.5;
      return Math.ceil(scale * (.1 * Math.ceil(duration / STEP_MYR)
        + .08 * (1 + Math.ceil(duration / SNAPSHOT_MYR))));
    }

    /* The scheduled phase an era is saved under (world/geologic_history.py
       cycle_phase), as it opens a sentence. */
    const PHASE_WORDS = Object.freeze({
      'assembled supercontinent': 'Assembled supercontinent', breakup: 'Breakup',
      dispersal: 'Dispersal', reassembly: 'Reassembly',
    });
    /* Each boundary event as playback says it inside its sentence. */
    const EVENT_IN_SENTENCE = Object.freeze({
      seafloor_spreading: 'seafloor spreading at {count} cells',
      continental_rifting: 'continental rifting at {count} cells',
      opened_rift: 'opened rifts at {count} cells',
      subduction: 'subduction at {count} cells',
      island_arc: 'island-arc volcanism at {count} cells',
      hotspot_volcanism: 'hotspot volcanism at {count} cells',
      juvenile_crust: 'new continental crust at {count} cells',
      continental_collision: 'continental collision at {count} cells',
      continental_escape: 'crust squeezed sideways at {count} cells',
      terrane_suture: 'terrane sutures at {count} cells',
    });

    const HISTORY_STAGES = Object.freeze({
      assembled: { label: 'Assembled supercontinent',
        criterion: 'at least 75% of dry land in the largest landmass' },
      breakup: { label: 'Breaking apart',
        criterion: 'at least two landmasses, a fall of at least 3 percentage points in the largest share since the preceding saved era, and recorded continental rifting or opened rifts' },
      dispersed: { label: 'Dispersed continents',
        criterion: 'at least three landmasses with no more than 55% of dry land in the largest' },
    });

    /* Search measured map geography, never the scheduled phase labels. The
       saved land counts already exclude raster crumbs. These are explicit
       authoring criteria, not a claim that the cycle reached a named phase. */
    function findHistoryStage(history, target) {
      const stage = HISTORY_STAGES[target];
      if (!stage) return { index: null, message: 'Choose a geological stage to find.' };
      const snapshots = Array.isArray(history?.snapshots) ? history.snapshots : [];
      const measured = snapshot => {
        const metrics = snapshot?.metrics || {};
        const share = metrics.largest_land_component_share;
        const bodies = metrics.land_components;
        return typeof share === 'number' && Number.isFinite(share)
          && share > 0 && share <= 1 && Number.isInteger(bodies) && bodies >= 1
          && typeof snapshot?.age_myr === 'number' && Number.isFinite(snapshot.age_myr)
          ? { share, bodies } : null;
      };
      let found = null;
      let measuredCount = 0;
      snapshots.forEach((snapshot, index) => {
        const current = measured(snapshot);
        if (!current) return;
        measuredCount += 1;
        let matches = false;
        if (target === 'assembled') matches = current.share >= 0.75;
        if (target === 'dispersed') matches = current.bodies >= 3 && current.share <= 0.55;
        if (target === 'breakup' && index > 0) {
          const previous = measured(snapshots[index - 1]);
          const events = snapshot.events_since_previous_snapshot || {};
          const rifting = [events.continental_rifting, events.opened_rift]
            .some(value => typeof value === 'number' && Number.isFinite(value) && value > 0);
          matches = !!previous && snapshot.age_myr > snapshots[index - 1].age_myr
            && current.bodies >= 2 && previous.share - current.share >= 0.03 - 1e-9
            && rifting;
        }
        if (matches && (found === null || snapshot.age_myr > snapshots[found].age_myr)) {
          found = index;
        }
      });
      if (found === null) return { index: null,
        message: measuredCount
          ? `No saved era matches ${stage.label.toLowerCase()}: ${stage.criterion}. Try another stage or inspect the timeline. Only saved eras were searched.`
          : 'No saved era has the landmass measurements needed for this search. Run a new history or inspect the timeline manually.' };
      const snapshot = snapshots[found];
      const metrics = measured(snapshot);
      return { index: found,
        message: t('Latest matching saved era: {age} million years. {stage}: {count} landmasses; {share}% of dry land in the largest. Criterion: {criterion}. Preview only; use Keep this era as foundation to choose it.', {
          age: Math.round(snapshot.age_myr), stage: t(stage.label), count: metrics.bodies,
          share: Math.round(metrics.share * 100), criterion: t(stage.criterion),
        }) };
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const editor = context.editor;
      const request = context.fetch;
      const displayUnit = context.displayUnit || ((_kind, value) => String(value));
      const fixed = context.fixed || ((value, digits, suffix = '') =>
        `${decimalText(unsignedZero(Number(value || 0).toFixed(digits)))}${suffix}`);
      const triggerFullGeneration = context.triggerFullGeneration || (() => {});
      const ImageClass = context.Image;
      const setIntervalFn = context.setInterval || win.setInterval?.bind(win);
      const clearIntervalFn = context.clearInterval || win.clearInterval?.bind(win);
      const setTimeoutFn = context.setTimeout || win.setTimeout?.bind(win);
      const clearTimeoutFn = context.clearTimeout || win.clearTimeout?.bind(win);
      const warn = context.warn || (() => {});
      let stopJobPolling = () => {};
      let restoreHistoryJob = async () => false;
      let refreshRunState = () => {};
      // Words this module writes itself, in the reader's language
      // (web/interface-language.js), or the English they are keyed by.
      const say = (key, values = {}) => win.AtlasInterfaceLanguage?.t?.(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

      /* Deep Time shows three things at once, each named for what it is:
         the run the controls set up, the history the viewer shows, and the
         world an era would make. A history's own identity, as its config
         says it: the duration without the look-ahead, as the controls set it. */
      function detailName(height) {
        return Number(height) >= 180 ? say('Detailed') : say('Standard');
      }
      function viewedIdentity(history) {
        const cfg = history?.config || {};
        const ahead = Math.round(Number(cfg.lookahead_myr || 0));
        return {
          seed: cfg.seed ?? '?',
          duration: Math.round(Number(cfg.duration_myr || 0)) - ahead,
          ahead,
          detail: detailName(cfg.height),
        };
      }
      const ownedListeners = [];
      const Animations = typeof module !== 'undefined' && module.exports
        ? require('./animation-exports.js') : globalThis.AtlasAnimationExports;
      const animation = Animations.create({document: doc, window: win, fetch: request,
        id: 'history-animation-export', source: () => ({
          kind: 'deep-time',
          history_id: state.activeGeologicHistory?.id || '',
          view: doc.getElementById?.('history-animation-export-view')?.value || 'climate',
          event_captions: Boolean(state.activeGeologicHistory?.timeline_events?.length
            && doc.getElementById?.('history-animation-export-captions')?.checked),
          language: globalThis.__atlasInterfaceLanguage?.language?.() || 'en',
        })});
      // The cycle chart, other views, plate motions, the ground probe and
      // the comparison divider (web/deep-time-viewer.js).
      const Viewer = typeof module !== 'undefined' && module.exports
        ? require('./deep-time-viewer.js') : globalThis.AtlasDeepTimeViewer;
      const viewer = Viewer?.create({document: doc, window: win, fetch: request, warn,
        frame: elements.historyFrame,
        seek: index => { stopHistoryPlayback(); renderGeologicSnapshot(index); },
        temperature: value => displayUnit('temperature-c', Number(value), 0, { fixed: true })}) || null;
      // Age my world: a history started from a built globe
      // (web/deep-time-age-world.js); it follows its job through this one.
      const AgeWorld = typeof module !== 'undefined' && module.exports
        ? require('./deep-time-age-world.js') : globalThis.AtlasDeepTimeAgeWorld;
      let followHistoryJob = () => {};
      const ageWorld = AgeWorld?.create({document: doc, window: win, state, fetch: request,
        follow: id => followHistoryJob(id), busy: () => historyRunning}) || null;
      let initialized = false;
      let historyRunning = false;
      let generatedRequest = 0;
      let generatedReloadTimer = null;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function historySnapshot() {
        const snapshots = state.activeGeologicHistory?.snapshots || [];
        return snapshots[state.activeGeologicSnapshot] || null;
      }

      function findStage(target) {
        stopHistoryPlayback();
        const result = findHistoryStage(state.activeGeologicHistory, target);
        if (result.index !== null) renderGeologicSnapshot(result.index);
        const status = doc.getElementById?.('history-stage-result');
        if (status) status.textContent = result.message;
        return result;
      }

      function formatHistoryMetric(value, kind) {
        const numeric = Number(value || 0);
        if (kind === 'percent') return `${Math.round(numeric * 100)}%`;
        if (kind === 'temperature') {
          return displayUnit('temperature-c', numeric, 1, { fixed: true });
        }
        return String(Math.round(numeric));
      }

      // The shared formatter writes a rounded zero without its sign.
      function formatOrbitMetric(value, digits, suffix = '') {
        return fixed(value, digits, suffix);
      }

      function syncPlayback() {
        const button = elements.historyPlayToggle;
        if (!button) return;
        const count = state.activeGeologicHistory?.snapshots?.length || 0;
        const playing = Boolean(state.historyPlaybackTimer);
        const finished = count > 1 && state.activeGeologicSnapshot === count - 1;
        button.textContent = say(playing ? '❚❚ Pause history'
          : finished ? 'Replay from the first era' : '▶ Play history');
        button.setAttribute('aria-pressed', String(playing));
      }

      function stopHistoryPlayback() {
        if (state.historyPlaybackTimer && clearIntervalFn) {
          clearIntervalFn(state.historyPlaybackTimer);
        }
        state.historyPlaybackTimer = null;
        syncPlayback();
      }

      function historyPlaybackStep() {
        const snapshots = state.activeGeologicHistory?.snapshots || [];
        if (!snapshots.length) return stopHistoryPlayback();
        let next = state.activeGeologicSnapshot + 1;
        if (next >= snapshots.length) {
          if (!elements.historyPlayLoop?.checked) return stopHistoryPlayback();
          next = 0;
        }
        renderGeologicSnapshot(next);
      }

      function startHistoryPlayback() {
        const snapshots = state.activeGeologicHistory?.snapshots || [];
        if (snapshots.length < 2 || !setIntervalFn) return;
        stopHistoryPlayback();
        if (state.activeGeologicSnapshot >= snapshots.length - 1) {
          renderGeologicSnapshot(0);
        }
        const interval = Math.max(
          160, Number(elements.historyPlaySpeed?.value || 900));
        state.historyPlaybackTimer = setIntervalFn(
          historyPlaybackStep, interval);
        syncPlayback();
      }

      function toggleHistoryPlayback() {
        if (state.historyPlaybackTimer) stopHistoryPlayback();
        else startHistoryPlayback();
      }

      const timelineEvents = win.AtlasDeepTimeEvents?.create({
        document: doc, say, listen, jump: index => {
          stopHistoryPlayback();
          renderGeologicSnapshot(index);
        },
      });

      function renderGeologicSnapshot(index) {
        const history = state.activeGeologicHistory;
        if (!history?.snapshots?.length) return;
        state.activeGeologicSnapshot = Math.max(0, Math.min(
          history.snapshots.length - 1, Number(index) || 0));
        const snapshot = history.snapshots[state.activeGeologicSnapshot];
        const metrics = snapshot.metrics || {};
        const orbit = metrics.orbital_state || {};
        elements.historyTimeline.value = String(state.activeGeologicSnapshot);
        syncPlayback();
        viewer?.render(history, state.activeGeologicSnapshot);
        timelineEvents?.render(history, state.activeGeologicSnapshot);
        elements.historyFrame.src = viewer?.frameUrl(snapshot) || snapshot.frame_url || '';
        doc.getElementById('history-age').textContent =
          say('{age} million years', { age: Math.round(snapshot.age_myr) });
        doc.getElementById('history-phase').textContent =
          snapshot.phase ? say(PHASE_WORDS[snapshot.phase] || snapshot.phase) : say('Geological era');
        const age = say('{age} million years', { age: Math.round(snapshot.age_myr) });
        doc.getElementById('history-timeline-age').textContent = age;
        const cost = doc.getElementById('history-epoch-cost');
        if (cost) cost.textContent = [age, say('Seed {seed}', { seed: history.config?.seed ?? '?' }),
          say('Uses the saved frame. Building a world runs a new simulation.')].join(' · ');
        elements.historyTimeline.setAttribute?.('aria-valuetext', say('{era}, {age}', {
          era: say('Era {index} of {count}', { index: state.activeGeologicSnapshot + 1, count: history.snapshots.length }),
          age,
        }));
        const relative = doc.getElementById('history-relative');
        if (relative) relative.textContent = relativeToPresent(history, snapshot);
        doc.getElementById('history-metrics').innerHTML = [
          // Landmasses, not crust fragments. The two differ — a drowned shelf
          // joins two masses of crust into one continent on the map, and a
          // surfaced arc splits one — and the frame beside these numbers is
          // drawing land, so these have to be counting the same thing.
          [say('Landmasses'), formatHistoryMetric(
            metrics.land_components ?? metrics.continental_components)],
          [say('Largest landmass'), formatHistoryMetric(
            metrics.largest_land_component_share
            ?? metrics.largest_continental_component_share, 'percent')],
          [say('Continental fragments'),
            formatHistoryMetric(metrics.continental_components)],
          [say('Dry land'), formatHistoryMetric(
            metrics.dry_land_fraction, 'percent')],
          [say('Mean land climate'), formatHistoryMetric(
            metrics.mean_land_temperature_c, 'temperature')],
          [say('Axial tilt'), formatOrbitMetric(orbit.obliquity_deg, 2, '°')],
          [say('Orbital eccentricity'), formatOrbitMetric(orbit.eccentricity, 4)],
          ...(metrics.glacial_epoch ? [
            [say('Climate'), metrics.glacial_epoch.state === 'icehouse'
              ? say('Ice age') : say('Greenhouse')],
          ] : []),
          ...(metrics.feedback_model && metrics.feedback_model !== 'legacy' ? [
            [say('Ice cover'), formatHistoryMetric(metrics.ice_area_fraction, 'percent')],
            [say('Sea level'), formatOrbitMetric(metrics.sea_level_m, 0, ' m')],
            [say('Exposed shelf'), formatHistoryMetric(
              metrics.shelf_exposed_fraction, 'percent')],
          ] : []),
        ].map(([label, value]) =>
          `<div class="history-metric"><span>${label}</span><strong>${value}</strong></div>`
        ).join('');

        const events = snapshot.events_since_previous_snapshot || {};
        const eventLabels = {
          seafloor_spreading: 'Seafloor spreading',
          continental_rifting: 'Continental rifting',
          opened_rift: 'Opened rifts',
          subduction: 'Subduction',
          island_arc: 'Island-arc volcanism',
          hotspot_volcanism: 'Hotspot volcanism',
          juvenile_crust: 'New continental crust',
          continental_collision: 'Continental collision',
          continental_escape: 'Crust squeezed sideways',
          terrane_suture: 'Terrane sutures',
        };
        doc.getElementById('history-events').innerHTML = Object.entries(
          eventLabels).map(([key, label]) => {
          const count = Number(events[key] || 0);
          return `<span class="history-event ${count ? 'is-active' : ''}">${say(label)} · ${deviceNumber(count)}</span>`;
        }).join('');
        const earlier = doc.getElementById?.('history-step-earlier');
        if (earlier) earlier.disabled = state.activeGeologicSnapshot <= 0;
        const later = doc.getElementById?.('history-step-later');
        if (later) later.disabled = state.activeGeologicSnapshot >= history.snapshots.length - 1;
        if (elements.historyPlayPosition) {
          elements.historyPlayPosition.textContent =
            say('Era {index} of {count}', { index: state.activeGeologicSnapshot + 1, count: history.snapshots.length });
        }
        if (elements.historyPlayNarration) {
          const activeEvents = Object.keys(eventLabels)
            .map(key => [key, Number(events[key] || 0)])
            .filter(([, count]) => count > 0)
            .sort((left, right) => right[1] - left[1]);
          // An ice age is said in the era's own words: which ice sheets.
          const iceAge = metrics.glacial_epoch?.summary
            ? ` ${metrics.glacial_epoch.summary}` : '';
          // The phase is stored lower case ("breakup"); it opens a sentence,
          // and each event is said as it reads inside one.
          const named = String(snapshot.phase || '');
          const phase = !named ? say('This era')
            : say(PHASE_WORDS[named] || named.charAt(0).toUpperCase() + named.slice(1));
          elements.historyPlayNarration.textContent = (activeEvents.length
            ? say('{phase}: {events}.', {phase, events: activeEvents.slice(0, 3).map(
              ([key, count]) => say(EVENT_IN_SENTENCE[key], {count: deviceNumber(count)})).join(', ')})
            : say('{phase}: no major boundary event was recorded since the previous frame.', {phase}))
            + iceAge;
        }

        const chosen = Number(history.selected_foundation?.selected_age_myr);
        const isSelected = Number.isFinite(chosen)
          && Math.abs(chosen - Number(snapshot.age_myr)) < 0.01;
        doc.getElementById('history-selected-badge').classList.toggle(
          'hidden', !isSelected);
        elements.btnSelectEra.textContent = isSelected
          ? say('This era is the foundation') : say('Use this epoch');
        elements.btnPromoteEra.disabled = !isSelected;
      }

      /* The clock runs from the first assembly; the reader stands in the
         kept era. Say where this frame is relative to that present, because
         "the future" is only visible as such once something is the present. */
      function relativeToPresent(history, snapshot) {
        const agedFrom = history?.aged_from?.world_name;
        if (agedFrom) {
          const after = Math.round(Number(snapshot.age_myr));
          return after ? t('{years} million years after {world} as built', { years: after, world: agedFrom })
            : t('{world} as built', { world: agedFrom });
        }
        const present = Number(history?.selected_foundation?.selected_age_myr);
        if (!Number.isFinite(present)) return '';
        const offset = Math.round(Number(snapshot.age_myr) - present);
        if (offset === 0) return say('The present · the era the world is built from');
        return say(offset < 0 ? '{years} million years before the present'
          : '{years} million years after the present', { years: Math.abs(offset) });
      }

      function historyLabel(row) {
        // The year only when it is not this one: the whole label has to fit
        // its list at laptop width (no text is ever cut off).
        const saved = row.modified_at ? new Date(Number(row.modified_at) * 1000) : null;
        const when = saved
          ? saved.toLocaleDateString(globalThis.AtlasInterfaceLanguage?.locale?.(), saved.getFullYear() === new Date().getFullYear()
            ? { month: 'short', day: 'numeric' }
            : { year: 'numeric', month: 'short', day: 'numeric' })
          : '';
        const ahead = Number(row.lookahead_myr || 0);
        return [
          say('Seed {seed}', { seed: row.seed ?? '?' }),
          say('{age} million years', { age: Math.round(Number(row.duration_myr || 0)) })
            + (ahead ? ` (${say('{years} million years ahead', { years: Math.round(ahead) })})` : ''),
          say('{count} eras', { count: row.snapshot_count ?? 0 }),
          row.painted_plates ? say('painted plates') : '',
          row.aged_from ? t('Aged from {world}', { world: row.aged_from }) : '',
          when,
        ].filter(Boolean).join(' · ');
      }

      const trackWork = (task, options) => Helpers.trackWork(task, options);

      /* Every history the library holds, newest first, in one select, so a
         history simulated last week is as easy to reopen as the last one.
         Until now only the newest came back, and only on the next launch. */
      async function refreshSavedHistories(activeId = state.activeGeologicHistory?.id, isCurrent = () => initialized) {
        let rows = [];
        try {
          const response = await request('/api/geologic-histories');
          const list = await response.json();
          rows = Array.isArray(list.histories) ? list.histories : [];
        } catch (error) {
          warn('Could not list geological histories:', error);
        }
        if (!isCurrent()) return rows;
        const select = doc.getElementById?.('history-saved');
        if (!select) return rows;
        select.innerHTML = rows.map(row =>
          `<option value="${row.id}" title="Open this saved run to inspect its maps and eras." data-i18n-attrs="title"${row.id === activeId ? ' selected' : ''}>${historyLabel(row)}</option>`
        ).join('');
        select.disabled = !rows.length;
        const field = select.closest?.('.history-saved-field');
        if (field?.classList) field.classList.toggle('hidden', !rows.length);
        return rows;
      }

      async function openSavedHistory(historyId, isCurrent = () => initialized, afterRun = false) {
        if (!historyId) return null;
        if (elements.historyRunStatus) {
          elements.historyRunStatus.textContent = t('Reopening that history…');
        }
        // The frames on show belong to the previous history until the new
        // one arrives; dim them rather than leave them looking current.
        const history = await trackWork(async () => {
          const response = await request(
            `/api/geologic-history/${encodeURIComponent(historyId)}`);
          if (!response.ok) {
            const error = new Error(t('That geological history is unavailable.'));
            error.historyUnavailable = response.status >= 400 && response.status < 500;
            throw error;
          }
          try { return await response.json(); }
          catch (error) { error.historyUnavailable = true; throw error; }
        }, { region: elements.historyResult, notice: { title: 'Still reopening the history',
          detail: 'Every era of the saved history is being read back.' } });
        if (!isCurrent()) return null;
        try {
          showGeologicHistory(history, afterRun && Boolean(history.continued_from || Number(history.config?.lookahead_myr) > 0));
        }
        catch (error) { error.historyUnavailable = true; throw error; }
        if (elements.historyRunStatus) {
          const config = history.config || {};
          elements.historyRunStatus.textContent =
            t('Reopened the {duration} million-year history of seed {seed}.', {
              duration: Math.round(Number(config.duration_myr || 0)), seed: config.seed ?? '?' });
        }
        await refreshSavedHistories(history.id, isCurrent);
        return history;
      }

      function setHistoryStageMode(authoring) {
        doc.getElementById('history-stage-eyebrow').textContent = authoring
          ? say('Crust workshop') : say('The history you’re viewing');
        doc.getElementById('history-stage-title').textContent = authoring
          ? say('Shape the starting world') : say('Inspect the consequences');
        // The saved-history list is the history on show, so its label says
        // so: never to be read as the run the controls beside it set up.
        const listLabel = doc.getElementById('history-saved-label');
        if (listLabel) {
          const key = state.activeGeologicHistory && !authoring
            ? 'The history you’re viewing' : 'Saved histories';
          listLabel.dataset.i18n = key;
          listLabel.textContent = say(key);
        }
        refreshRunState();
        // The title names the mode; the stage needs no sentence under it.
        const copy = doc.getElementById('history-stage-copy');
        if (copy) {
          copy.textContent = '';
          copy.hidden = true;
        }
      }

      function continuationBlockedReason(history, extra) {
        if (!history?.continuation?.available) return history?.continuation?.reason
          ? t(history.continuation.reason)
          : t('This history has no continuation checkpoint. Start a new cycle to enable continuation.');
        const cfg = history.config || {};
        const terminal = Number(history.continuation.terminal_age_myr);
        const step = Number(cfg.step_myr);
        const interval = Number(cfg.snapshot_interval_myr);
        if (![terminal, step, interval].every(Number.isFinite) || step <= 0 || interval <= 0) {
          return t('This history lacks the interval settings needed for continuation. Start a new cycle.');
        }
        if ((terminal + extra) / step > 400 || (terminal + extra) / interval > 80) {
          return t('Adding {years} million years would exceed 400 steps or 80 timeline intervals.', { years: extra });
        }
        if ([step, interval].some(value => Math.abs(extra / value - Math.round(extra / value)) > 1e-7)) {
          return t('Adding {years} million years does not fit this history’s whole step and snapshot intervals.', { years: extra });
        }
        return '';
      }

      function updateContinuationAvailability(history = state.activeGeologicHistory) {
        const setDisabled = win.AtlasInteractionState?.setDisabled;
        for (const [extra, id] of CONTINUATIONS) {
          const button = doc.getElementById(id);
          if (!button) continue;
          const reason = historyRunning ? t('Wait for the current geological cycle to finish.')
            : continuationBlockedReason(history, extra);
          if (setDisabled) setDisabled(button, Boolean(reason), reason);
          else {
            button.disabled = Boolean(reason);
            if (button.dataset) {
              if (reason) button.dataset.disabledReason = reason;
              else delete button.dataset.disabledReason;
            }
          }
        }
      }

      /* A moon of a giant planet (Planet & climate › Giant host): the
         settings its host's tide, light, day and tilt are worked from
         (world/exomoon.py deep_time_terms), or null for a planet. */
      const HOST_RUN_SETTINGS = Object.freeze([
        'host_mass_jupiter', 'host_radius_jupiter', 'host_internal_temperature_k',
        'host_obliquity_deg', 'exomoon_distance_km', 'exomoon_inclination_deg',
        'exomoon_eccentricity', 'exomoon_sub_host_lon_deg', 'radius_km', 'gravity',
        'star_mass_solar', 'orbital_eccentricity', 'stellar_irradiance_wm2', 'precession_year']);
      function giantHost() {
        const values = state.settingsValues || {};
        if (values.exomoon_enabled !== true) return null;
        return Object.fromEntries(HOST_RUN_SETTINGS
          .filter(name => values[name] != null && values[name] !== ''
            && Number.isFinite(Number(values[name])))
          .map(name => [name, Number(values[name])]));
      }

      /* The world's own orbit, which Deep Time's climate cycles follow
         (world/orbit.py deep_time_orbit_terms): its tilt and swing, its
         eccentricity and wobble, and whether its tilt wanders as Mars's. */
      const ORBIT_RUN_SETTINGS = Object.freeze([
        'axial_tilt_deg', 'orbital_eccentricity', 'precession_period_years',
        'apsidal_precession_period_years', 'obliquity_cycle_amplitude_deg',
        'obliquity_cycle_period_years']);
      function planetOrbit() {
        const values = state.settingsValues || {};
        const orbit = Object.fromEntries(ORBIT_RUN_SETTINGS
          .filter(name => values[name] != null && values[name] !== ''
            && Number.isFinite(Number(values[name])))
          .map(name => [name, Number(values[name])]));
        orbit.chaotic_obliquity = values.chaotic_obliquity === true;
        orbit.exomoon_enabled = values.exomoon_enabled === true;
        return orbit;
      }

      /* The orbit a history's climate cycles ran on, from its own saved
         config (world/orbit.py deep_time_orbit_reading), and whether the
         world's orbit has moved since: the Planet panel's summary reads the
         world's the same way. */
      const ORBIT_COMPARED = Object.freeze([
        'tilt_deg', 'eccentricity', 'seasons_cycle_years', 'tilt_swing_deg',
        'tilt_swing_years', 'chaotic']);
      let orbitVersion = 0;

      function figure(value, digits = 2) {
        const number = Number(value);
        if (!Number.isFinite(number)) return '?';
        return String(Math.round(number * 10 ** digits) / 10 ** digits);
      }

      function orbitWords(orbit) {
        const words = [t('A tilt of {tilt}°, between {low}° and {high}° over its cycles; eccentricity {eccentricity}; the closest approach coming round the seasons once every {years} years.', {
          tilt: figure(orbit.tilt_deg), low: figure(orbit.tilt_low_deg, 1), high: figure(orbit.tilt_high_deg, 1),
          eccentricity: figure(orbit.eccentricity, 4), years: deviceNumber(Math.round(Number(orbit.seasons_cycle_years))) })];
        if (!orbit.cycles) words.push(t('Its orbital cycles were off, so the tilt and orbit held still.'));
        else if (Number(orbit.tilt_swing_deg) > 0) {
          words.push(t('The tilt swung {swing}° either way every {years} years.', {
            swing: figure(orbit.tilt_swing_deg, 1), years: deviceNumber(Math.round(Number(orbit.tilt_swing_years))) }));
        }
        if (orbit.chaotic) words.push(t("Its tilt wandered chaotically, as Mars's does."));
        return words.join(' ');
      }

      function sameOrbit(ran, now) {
        return ORBIT_COMPARED.every(name => {
          if (typeof ran[name] === 'boolean' || typeof now[name] === 'boolean') return Boolean(ran[name]) === Boolean(now[name]);
          const a = Number(ran[name]);
          const b = Number(now[name]);
          return Math.abs(a - b) <= 1e-6 * Math.max(1, Math.abs(a), Math.abs(b));
        });
      }

      async function renderOrbitRun(history) {
        const box = doc.getElementById('history-orbit');
        const note = doc.getElementById('history-orbit-note');
        const differs = doc.getElementById('history-orbit-differs');
        const rerun = doc.getElementById('btn-history-rerun-orbit');
        if (!box || !note) return;
        const ran = history?.orbit_run;
        const version = ++orbitVersion;
        box.hidden = !ran;
        if (differs) differs.hidden = true;
        if (rerun) rerun.hidden = true;
        if (!ran) return;
        note.textContent = orbitWords(ran);
        // A moon's tilt is its host's, read by the host's own note.
        if (!state.settingsValues || state.settingsValues.exomoon_enabled === true) return;
        let now = null;
        try {
          const response = await request('/api/celestial-summary', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ values: state.settingsValues }),
          });
          if (response.ok) now = (await response.json())?.deep_time_orbit || null;
        } catch (_error) {
          now = null;
        }
        if (version !== orbitVersion || !now || sameOrbit(ran, now)) return;
        if (differs) {
          differs.textContent = t("Your world's orbit has changed since this history ran: {orbit}", { orbit: orbitWords(now) });
          differs.hidden = false;
        }
        if (rerun) rerun.hidden = false;
      }

      function showGeologicHistory(history, newest = false) {
        stopHistoryPlayback();
        state.activeGeologicHistory = history;
        const captions = doc.getElementById('history-animation-captions-row');
        if (captions) captions.hidden = !history.timeline_events?.length;
        animation.restore();
        updateContinuationAvailability(history);
        const continuationNote = doc.getElementById('history-continuation-note');
        if (continuationNote) {
          const available = CONTINUATIONS.some(([extra]) => !continuationBlockedReason(history, extra));
          continuationNote.textContent = available
            ? t('Start a new history from the final era. The original stays saved.')
            : continuationBlockedReason(history, CONTINUATIONS[0][0]);
        }
        const stageStatus = doc.getElementById('history-stage-result');
        if (stageStatus) stageStatus.textContent = '';
        setHistoryStageMode(false);
        const forcingNote = doc.getElementById('history-stage-copy');
        if (forcingNote && history.climate_forcing?.scope) {
          // Say which sun the history ran under when it differs from the
          // world's, or when it is the fixed star (its own kind of climate).
          const ranFixed = history.climate_forcing.illumination_mode === 'fixed';
          const worldFixed = state.settingsValues?.illumination_mode === 'fixed';
          forcingNote.textContent = ranFixed
            ? t('This history ran under a star that never moves: warmth spreads from the point beneath it, and ice gathers on the night side.')
            : t('This history ran under a rotating sun. Run it again to follow Permanent day/night.');
          forcingNote.hidden = !ranFixed && !worldFixed;
          // A moon of a giant planet: what its host gave the history, or
          // that it ran before the world had one.
          const ranHost = history.giant_host;
          if (ranHost) {
            forcingNote.textContent = t('This history ran as a moon of its giant host: its tide heats the moon by {heat} W/m² and keeps {plumes} more volcanic plumes alight, and its day of {hours} hours is the host’s.', {
              heat: decimalText(Number(ranHost.tidal_heating_wm2).toFixed(2)),
              plumes: Number(ranHost.tidal_plumes) || 0,
              hours: Math.round(Number(ranHost.day_length_hours)),
            });
            // The tide moves the orbit through the run (world/exomoon.py
            // tidal_recession); today's orbit is the present's.
            const drift = ranHost.orbit;
            if (drift?.eras?.length) {
              const today = drift.eras.find(row => Math.abs(Number(row.age_myr) - Number(drift.present_myr)) < 1e-6)
                || drift.eras[drift.eras.length - 1];
              const km = row => deviceNumber(Math.round(Number(row.distance_km)));
              forcingNote.textContent += ` ${t(drift.moving === 'outward'
                ? 'Its tide has pushed the orbit outward, from {start} km at the start to {today} km at the present.'
                : 'Its tide has drawn the orbit inward, from {start} km at the start to {today} km at the present.',
              { start: km(drift.eras[0]), today: km(today) })}`;
              if (Number.isFinite(Number(drift.at_roche_limit_myr))) {
                forcingNote.textContent += ` ${t('Before {age} million years the orbit would lie inside the Roche limit: the moon is younger than this history, which holds it at the limit until then.',
                  { age: Math.round(Number(drift.at_roche_limit_myr)) })}`;
              }
              // The tide's plumes follow its heat as the orbit drifts.
              const raised = [drift.eras[0], today].map(row => Number(row.plumes));
              if (raised.every(Number.isFinite) && raised[0] !== raised[1]) {
                forcingNote.textContent += ` ${t('Its tide kept {start} volcanic plumes alight at the start and keeps {today} at the present.',
                  { start: raised[0], today: raised[1] })}`;
              }
            }
            forcingNote.hidden = false;
          } else if (giantHost()) {
            forcingNote.textContent = t('This history ran before the world orbited a giant host. Run it again to follow the host’s tide, light and day.');
            forcingNote.hidden = false;
          }
        }
        renderOrbitRun(history);
        elements.historyEditorClosed.classList.add('hidden');
        elements.historyEmpty.classList.add('hidden');
        elements.historyResult.classList.remove('hidden');
        const snapshots = history.snapshots || [];
        elements.historyTimeline.max = String(Math.max(0, snapshots.length - 1));
        const selectedAge = Number(
          history.selected_foundation?.selected_age_myr);
        let selectedIndex = snapshots.length - 1;
        if (!newest && Number.isFinite(selectedAge)) {
          selectedIndex = snapshots.reduce((best, item, index) =>
            Math.abs(Number(item.age_myr) - selectedAge)
              < Math.abs(Number(snapshots[best].age_myr) - selectedAge)
              ? index : best, 0);
        }
        renderGeologicSnapshot(selectedIndex);
        const scale = doc.getElementById('history-grid-scale');
        if (scale) {
          const {radius_km: radius, height} = history.config || {};
          const valid = Number(radius) > 0 && Number(height) > 0;
          scale.hidden = !valid;
          if (valid) {
            const size = displayUnit('distance-km', Math.PI * radius / height, 0);
            scale.textContent = say('Tectonic grid cells are about {size} from north to south.', { size });
          }
        }
      }

      async function restoreLatestGeologicHistory() {
        if (!elements.historyResult) return;
        try {
          if (await restoreHistoryJob()) return;
          const rows = await refreshSavedHistories();
          const latest = rows[0];
          if (!latest) return;
          const response = await request(
            `/api/geologic-history/${encodeURIComponent(latest.id)}`);
          if (response.ok) {
            showGeologicHistory(await response.json());
            await refreshSavedHistories(latest.id);
          }
        } catch (error) {
          warn('Could not restore geological history:', error);
        }
      }

      function setupGeologicHistory() {
        const canvas = elements.historyMaskCanvas;
        if (!canvas) return;
        const drawingContext = canvas.getContext('2d', { alpha: false });
        const brushButton = doc.getElementById('history-brush');
        const outlineButton = doc.getElementById('history-outline');
        const fillButton = doc.getElementById('history-fill');
        const eraserButton = doc.getElementById('history-eraser');
        const platesButton = doc.getElementById('history-place-plates');
        const paintButton = doc.getElementById('history-paint-plates');
        const plateCanvas = doc.getElementById('history-plate-canvas');
        const plateTools = doc.getElementById('history-plate-tools');
        const plateSwatches = doc.getElementById('history-plate-swatches');
        const plateSpeed = doc.getElementById('history-plate-speed');
        const plateSpeedLabel = doc.getElementById('history-plate-speed-label');
        const plateFillButton = doc.getElementById('history-plate-fill');
        const clearAllButton = doc.getElementById('history-clear-all');
        const plateClearButton = doc.getElementById('history-plate-clear');
        const showPlatesButton = doc.getElementById('history-show-plates');
        const adoptPlatesButton = doc.getElementById('history-adopt-plates');
        const platesPainted = doc.getElementById('history-plates-painted');
        const plateLayer = doc.getElementById('history-plate-layer');
        const plateCount = doc.getElementById('history-plate-count');
        const brushSize = doc.getElementById('history-brush-size');
        const brushSizeValue = doc.getElementById('history-brush-size-value');
        const cursor = doc.getElementById('history-brush-cursor');
        const canvasShell = canvas.closest('.history-canvas-shell');
        const undoButton = doc.getElementById('history-undo');
        const redoButton = doc.getElementById('history-redo');
        const startSummary = doc.getElementById('history-start-summary');
        const landShare = doc.getElementById('history-land-share');
        const landmasses = doc.getElementById('history-landmasses');
        const maskGuidance = doc.getElementById('history-mask-guidance');
        const closeEditorButton = doc.getElementById(
          'btn-close-history-editor');
        const modeButtons = {
          land: brushButton,
          outline: outlineButton,
          fill: fillButton,
          ocean: eraserButton,
          plates: platesButton,
          paint: paintButton,
        };
        const undoStack = [];
        const redoStack = [];
        const maxUndoSteps = 12;
        let drawing = false;
        let mode = 'land';
        let lastPoint = null;
        let outlinePoints = [];
        let maskSource = 'empty';
        /* Plates the author placed: {x, y} on the canvas and a compass
           heading, or -1 to leave the motion to the breakup plan. */
        let plateHints = [];
        let plateDrag = null;
        let maskValid = false;
        let runningJob = null;
        let pollTimer = null;
        let pollVersion = 0;
        const storage = context.storage || win.localStorage;
        const JOB_KEY = 'cartovox.deepTimeJob.v1';
        const cancelButton = doc.getElementById('btn-cancel-history');
        const jobProgress = doc.getElementById('history-job-progress');
        const runFields = ['history-seed', 'history-duration', 'history-resolution', 'history-plates',
          'history-land-fraction', 'history-star-luminosity', 'history-orbital-distance',
          'history-milankovitch', 'history-tectonic-tempo', 'history-feedback-model'];
        let reconnectConfig = false;
        /* Options added so a reconnected run's own value can show; they go
           when the run ends, and the control returns to its default. */
        let jobOptions = [];
        const dropJobOptions = () => {
          for (const [node, option] of jobOptions) {
            const shown = node.value === option.value;
            option.remove?.();
            if (shown) {
              const fallback = Array.from(node.options || []).find(row => row.defaultSelected)
                || (node.options || [])[0];
              if (fallback) node.value = fallback.value;
            }
          }
          jobOptions = [];
        };
        const restoreJobInputs = (cfg, controls = {}) => {
          dropJobOptions();
          const values = {
            'history-seed': cfg.seed, 'history-duration': cfg.duration_myr - Number(cfg.lookahead_myr || 0),
            'history-resolution': cfg.height, 'history-plates': cfg.n_plates,
            'history-land-fraction': cfg.continental_fraction,
            'history-star-luminosity': cfg.star_luminosity_solar,
            'history-orbital-distance': cfg.orbital_distance_au,
            'history-feedback-model': cfg.feedback_model,
            'history-tectonic-tempo': controls.tectonic_tempo,
            'history-lookahead': Number(cfg.lookahead_myr || 0),
          };
          for (const [id, value] of Object.entries(values)) {
            const node = doc.getElementById(id);
            if (!node || value === undefined) continue;
            const text = String(value);
            if (node.tagName === 'SELECT' && !Array.from(node.options || []).some(option => option.value === text)
                && doc.createElement) {
              const option = doc.createElement('option'); option.value = text;
              option.textContent = t('{value} (running job)', { value: text }); node.appendChild(option);
              jobOptions.push([node, option]);
            }
            node.value = text;
          }
          const orbit = doc.getElementById('history-milankovitch');
          if (orbit) orbit.checked = Boolean(cfg.milankovitch_enabled);
          plateSpeeds = Object.fromEntries(cfg.plate_initial_speeds || []);
          renderPlateSpeed();
          doc.querySelectorAll?.('[data-lookahead]').forEach(button => {
            button.setAttribute('aria-checked', String(Number(button.dataset.lookahead) === Number(cfg.lookahead_myr || 0)));
          });
          // A generated outline restored from browser undo may belong to the
          // old controls. Recompute it for the captured run before unlocking.
          if (!state.historyMaskDirty) loadGeneratedMask();
        };
        const rememberJob = id => {
          try { if (id) storage?.setItem(JOB_KEY, id); else storage?.removeItem(JOB_KEY); }
          catch (_error) { /* The live job still runs if browser storage is unavailable. */ }
        };
        stopJobPolling = () => {
          pollVersion += 1;
          if (pollTimer && clearTimeoutFn) clearTimeoutFn(pollTimer);
          pollTimer = null;
        };
        const paintJob = job => {
          if (jobProgress) {
            jobProgress.hidden = false;
            jobProgress.max = 100;
            jobProgress.value = Number(job.progress || 0);
          }
          if (cancelButton) {
            cancelButton.hidden = !['running', 'queued'].includes(job.status);
            cancelButton.disabled = !job.cancellable || Boolean(job.cancel_requested);
            cancelButton.textContent = job.cancel_requested ? t('Stopping…') : t('Cancel cycle');
          }
          const left = timeLeft(job);
          elements.historyRunStatus.textContent = `${job.current_step ? (globalThis.AtlasInterfaceLanguage?.say?.(job.i18n?.current_step, job.current_step) ?? job.current_step) : t('Geological cycle')}${Number.isFinite(Number(job.progress)) ? ` · ${Math.round(Number(job.progress))}%` : ''}${left ? ` · ${left}` : ''}`;
        };
        /* A long cycle said how far it had got and never how long it had
           to go. The rate is measured from the first reading this page saw,
           so a reconnected run estimates from its own pace, not from zero;
           nothing is said until a few seconds of pace are in hand. */
        let pace = null;
        const timeLeft = job => {
          const progress = Number(job.progress);
          const now = Date.now();
          if (!['running', 'queued'].includes(job.status) || !Number.isFinite(progress)) {
            pace = null;
            return '';
          }
          if (!pace || pace.id !== runningJob || progress < pace.progress) {
            pace = { id: runningJob, progress, time: now };
            return '';
          }
          const done = progress - pace.progress;
          const elapsed = (now - pace.time) / 1000;
          if (elapsed < 4 || done < 2 || progress >= 99) return '';
          const seconds = elapsed * (100 - progress) / done;
          if (seconds < 60) return say('under a minute left');
          return say('about {minutes} min left', { minutes: Math.round(seconds / 60) });
        };
        const pollJob = async (id, version) => {
          try {
            const response = await request(`/api/geologic-history/${encodeURIComponent(id)}/job`);
            const job = await response.json();
            if (version !== pollVersion || !initialized) return;
            if (!response.ok) {
              if (response.status === 404) {
                job.status = 'failed';
                job.error = 'This geological job is no longer available. Start a new cycle.';
              } else throw new Error(job.error || t('Could not reconnect to the geological job'));
            }
            if (reconnectConfig && job.config) { restoreJobInputs(job.config, job.controls); reconnectConfig = false; }
            paintJob(job);
            if (job.status === 'completed') {
              try {
                await openSavedHistory(id, () => version === pollVersion && initialized, true);
              } catch (error) {
                if (!error.historyUnavailable) throw error;
                job.status = 'failed';
                job.error = 'The completed history is unavailable. Outputs were preserved; start a new cycle.';
              }
              if (version !== pollVersion || !initialized) return;
              if (job.status === 'completed') {
              const history = state.activeGeologicHistory;
              const cfg = history?.config || job.config || {};
              const kept = Number(history?.selected_foundation?.selected_age_myr);
              const keptNote = Number.isFinite(kept)
                ? ` ${t('Holding {age} million years as the foundation — scrub to any other era and keep that one instead.', { age: Math.round(kept) })}` : '';
              const agedFrom = history?.aged_from?.world_name;
              const paintedNote = agedFrom
                ? ` ${t('The first era is {world} as built; {world} itself is unchanged.', { world: agedFrom })}`
                : cfg.plate_mask
                ? ` ${t('The {count} plates you painted carried their outlines through the run.', { count: cfg.n_plates })}` : '';
              const aheadNote = history?.continued_from || Number(cfg.lookahead_myr) > 0
                ? ` ${t('Showing the newest era. Use Kept era to return to the foundation.')}` : '';
              elements.historyRunStatus.textContent = `${t('Recorded {count} eras across {years} million years.', {
                count: history?.snapshots?.length || 0, years: Math.round(cfg.duration_myr) })}${paintedNote}${keptNote}${aheadNote}`;
              }
            }
            if (job.status === 'cancelled' || job.status === 'failed') {
              const message = job.status === 'cancelled'
                ? t('Cycle cancelled. Incomplete outputs were removed; completed histories were kept.')
                : t('Cycle failed: {error}', { error: job.error || t('The local server stopped. Start a new cycle.') });
              const isCurrent = () => version === pollVersion && initialized;
              try {
                const saved = await refreshSavedHistories(undefined, isCurrent);
                if (isCurrent() && !state.activeGeologicHistory && saved[0]) await openSavedHistory(saved[0].id, isCurrent);
              } catch (error) {
                // Restoring an unrelated old history must not trap a terminal
                // job in the reconnect loop or keep its controls locked.
                warn('Could not restore an older geological history:', error);
              }
              if (version !== pollVersion || !initialized) return;
              elements.historyRunStatus.textContent = message;
            } else if (job.status !== 'completed') {
              if (setTimeoutFn) pollTimer = setTimeoutFn(() => pollJob(id, version), 600);
              return;
            }
            runningJob = null;
            rememberJob(null);
            dropJobOptions();
            historyRunning = false;
            setRunBusy(false);
            updateRunAvailability();
            if (cancelButton) cancelButton.hidden = true;
            // A finished, cancelled or failed cycle leaves no bar behind.
            if (jobProgress) jobProgress.hidden = true;
          } catch (error) {
            if (version !== pollVersion || !initialized) return;
            // A disconnected request never means that the worker stopped.
            elements.historyRunStatus.textContent = t('Connection interrupted; reconnecting to the cycle… {error}', { error: error.message });
            if (setTimeoutFn) pollTimer = setTimeoutFn(() => pollJob(id, version), 1800);
          }
        };
        const followJob = (id, reconnect = false) => {
          stopJobPolling();
          runningJob = id;
          reconnectConfig = reconnect;
          rememberJob(id);
          historyRunning = true;
          setRunBusy(true);
          updateRunAvailability();
          pollJob(id, pollVersion);
        };
        followHistoryJob = followJob;
        restoreHistoryJob = async () => {
          let id;
          try { id = storage?.getItem(JOB_KEY); } catch (_error) { return false; }
          if (!id || !/^history_[a-z0-9_]+$/i.test(id)) return false;
          followJob(id, true);
          return true;
        };
        listen(cancelButton, 'click', async () => {
          if (!runningJob || cancelButton.disabled) return;
          cancelButton.disabled = true;
          try {
            const response = await request(`/api/geologic-history/${encodeURIComponent(runningJob)}/cancel`,
              { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || t('The cycle could not be cancelled'));
            elements.historyRunStatus.textContent = t('Cancellation requested; finishing the current safe unit…');
          } catch (error) {
            elements.historyRunStatus.textContent = error.message;
            cancelButton.disabled = false;
          }
        });
        /* Plates the author painted: one byte per pixel of the plate layer,
           0 where nothing is painted, 1 upwards the plate's number as the
           swatches show it. Half the crust canvas's resolution, still finer
           than any run grid. `previewIds` is the generated mosaic laid
           under the drawing by Show plates; it is not sent anywhere. */
        const plateWidth = canvas.width / PLATE_SCALE;
        const plateHeight = canvas.height / PLATE_SCALE;
        let plateIds = new Uint8Array(plateWidth * plateHeight);
        let previewIds = null;
        let platePreviewRequest = 0;
        let currentPlate = 1;
        let plateSpeeds = {};
        let plateSpeedInvalid = false;
        let plateFill = false;
        let plateStroke = null;
        let plateAudit = { plates: [], split: [], pieces: {}, shares: {} };
        const plateContext = plateCanvas?.getContext?.('2d') || null;

        const paintOcean = () => {
          drawingContext.fillStyle = '#07111c';
          drawingContext.fillRect(0, 0, canvas.width, canvas.height);
        };
        paintOcean();

        const setMaskStatus = (label, source = maskSource) => {
          elements.historyMaskState.textContent = label == null ? label : t(String(label));
          if (startSummary) {
            startSummary.textContent = t(source === 'generated'
              ? 'Generated outline' : source === 'loading'
                ? 'Preparing outline' : source === 'empty'
                  ? 'No drawing yet' : 'Custom drawing');
          }
        };

        /* The drawing and its undo steps outlive the page
           (persistent-undo.js). The record holds the drawing itself, so its
           steps can never be laid over a different one; pixels are kept as
           the ones each step changed against the step after it. A drawing
           with no steps is not kept: before this, none was. */
        const undoTools = (typeof globalThis !== 'undefined'
          && globalThis.AtlasPersistentUndo) || null;
        const keptHistory = undoTools?.store?.() || null;
        const KEPT_HISTORY = 'deep-time:crust';
        const keptBase = `${canvas.width}x${canvas.height}`;
        const pixelsOf = image => new Uint32Array(
          image.data.buffer, image.data.byteOffset, image.data.byteLength / 4);
        const imageFrom = pixels => {
          const image = drawingContext.createImageData(canvas.width, canvas.height);
          image.data.set(new Uint8ClampedArray(
            pixels.buffer, pixels.byteOffset, pixels.byteLength));
          return image;
        };
        let keepSoon = () => {};
        let restoringDrawing = true;
        const updateUndoButtons = () => {
          undoButton.disabled = historyRunning || undoStack.length === 0;
          redoButton.disabled = historyRunning || redoStack.length === 0;
          keepSoon();
        };

        const captureDrawing = () => ({
          image: drawingContext.getImageData(
            0, 0, canvas.width, canvas.height),
          plates: plateIds.slice(),
          hints: plateHints.map(hint => ({ ...hint })),
          plateSpeeds: { ...plateSpeeds },
          dirty: state.historyMaskDirty,
          source: maskSource,
          label: elements.historyMaskState.textContent,
        });

        const pushUndo = () => {
          undoStack.push(captureDrawing());
          if (undoStack.length > maxUndoSteps) undoStack.shift();
          redoStack.length = 0;
          updateUndoButtons();
        };

        const currentBrushWidth = () =>
          Math.max(6, Number(brushSize.value || 32));
        const updateBrushReadout = () => {
          const width = currentBrushWidth();
          brushSizeValue.textContent = `${Math.round(width)} px`;
          const box = canvas.getBoundingClientRect();
          const shown = width * box.width / canvas.width;
          canvasShell.style.setProperty(
            '--history-brush-cursor-size', `${Math.max(5, shown)}px`);
        };

        /* Why the button cannot be pressed, said before it is disabled:
           interaction-state reads the reason off the control when the
           `disabled` attribute lands, and without one it falls back to a
           default written for a different moment. */
        const runBlockedReason = () => {
          if (historyRunning) return 'Simulating the cycle now. The button returns when the run finishes.';
          if (plateSpeedInvalid) return 'Use a starting angular speed from 0 to 2 degrees per million years, or leave it blank.';
          if (maskSource === 'loading') return 'The starting crust is still being prepared.';
          // Both ways on sit right under it; "draw" alone hid the outline
          // one press away.
          if (!maskValid) return 'It needs starting continents: use the generated outline or draw your own.';
          return plateProblem();
        };
        const updateRunAvailability = () => {
          if (clearAllButton) clearAllButton.disabled = historyRunning || maskSource === 'loading';
          const button = elements.btnRunHistory;
          const reason = runBlockedReason();
          // Through interaction-state where it is loaded, so the aria mirror
          // of `disabled` is cleared with it: the observer that keeps the two
          // in step only acts on a control whose reason is still present,
          // and deleting the reason first left the button aria-disabled for
          // good once it had been disabled once.
          const setDisabled = win.AtlasInteractionState?.setDisabled || null;
          if (setDisabled) {
            setDisabled(button, Boolean(reason), reason);
          } else {
            if (button.dataset) {
              if (reason) button.dataset.disabledReason = reason;
              else delete button.dataset.disabledReason;
            }
            button.disabled = Boolean(reason);
          }
          renderRunState(reason);
        };

        /* The run the controls set up, said above Simulate, and why it
           cannot start, said under it with the way to fix it. The reason
           used to live only in the disabled button's tooltip: with a saved
           history on show and nothing drawn, Simulate did nothing on a
           click and said nothing (R11, 24 October). */
        const runIdentity = doc.getElementById('history-run-identity');
        const runSummary = doc.getElementById('history-run-summary');
        const runEstimate = doc.getElementById('history-run-estimate');
        const runVersus = doc.getElementById('history-run-versus');
        const runBlocked = doc.getElementById('history-run-blocked');
        const runBlockedText = doc.getElementById('history-run-blocked-reason');
        const runFixes = doc.getElementById('history-run-fixes');
        const configuredRun = () => {
          const ahead = Math.round(Number(doc.getElementById('history-lookahead')?.value || 0));
          return {
            seed: String(doc.getElementById('history-seed')?.value || '60613'),
            duration: Math.round(Number(doc.getElementById('history-duration')?.value || 420)),
            ahead,
            height: Number(doc.getElementById('history-resolution')?.value || 180),
            detail: detailName(doc.getElementById('history-resolution')?.value || 180),
          };
        };
        const renderRunState = (reason = runBlockedReason()) => {
          // Create's shell moves Simulate and its status under the title;
          // these follow them there wherever they were when it did.
          const button = elements.btnRunHistory;
          if (runIdentity && button?.before && button.previousElementSibling !== runIdentity) {
            button.before(runIdentity);
          }
          const status = elements.historyRunStatus;
          if (runBlocked && status?.after && status.nextElementSibling !== runBlocked) {
            status.after(runBlocked);
          }
          const run = configuredRun();
          if (runSummary) {
            runSummary.textContent = run.ahead
              ? say('Seed {seed} · {duration} million years and {ahead} ahead · {detail} timeline', run)
              : say('Seed {seed} · {duration} million years · {detail} timeline', run);
          }
          if (runEstimate) {
            const seconds = estimateRunSeconds(run.height, run.duration + run.ahead);
            const time = seconds < 60
              ? say('{count} sec', { count: Math.ceil(seconds / 5) * 5 })
              : say('{count} min', { count: Math.round(seconds / 60) });
            runEstimate.textContent = say('About {time} on the reference computer, including saving the eras.', { time });
            if (run.duration >= 1000) {
              runEstimate.textContent += ' ' + say('Room for about two supercontinent cycles.');
            }
            // The Detailed archive approaches the 256 MiB checkpoint cap
            // around 33 saved eras, including the initial crust.
            if (run.height >= 180 && run.duration + run.ahead >= 32 * SNAPSHOT_MYR) {
              runEstimate.textContent += ' ' + say('For a long run you want to continue later, choose Standard detail. A long Detailed run may exceed the continuation checkpoint size.');
            }
          }
          const viewed = state.activeGeologicHistory;
          if (runVersus) {
            const shown = viewed ? viewedIdentity(viewed) : null;
            const same = shown && String(shown.seed) === run.seed && shown.duration === run.duration
              && shown.ahead === run.ahead && shown.detail === run.detail;
            runVersus.textContent = !shown || historyRunning ? ''
              : same
                ? say('The same settings as the history you’re viewing. Simulating makes a new history beside it.')
                : say('Not the history you’re viewing, which is seed {seed} · {duration} million years · {detail} timeline. Simulating makes a new history; that one stays saved.', shown);
            runVersus.hidden = !runVersus.textContent;
          }
          const blocked = Boolean(reason) && !historyRunning;
          if (runBlocked) runBlocked.hidden = !blocked;
          if (runBlockedText) {
            // Each reason is a sentence of its own (the button's disabled
            // reason too), so it follows a full stop, not a colon that left
            // "yet: It needs" mid-sentence.
            runBlockedText.textContent = blocked
              ? say('Simulate the cycle can’t start yet. {reason}', { reason: say(reason) }) : '';
          }
          // Nothing drawn is the one reason with two ways out, both one click.
          if (runFixes) runFixes.hidden = !(blocked && maskSource === 'empty' && !state.historyMaskDirty);
        };
        refreshRunState = () => renderRunState();
        /* The closed editor's card. While a cycle simulates it offers
           nothing to draw or run, and says when it will. */
        let startCardLand = 0;
        const renderStartCard = () => {
          const closedTitle = doc.getElementById('history-start-title');
          const closedCopy = doc.getElementById('history-start-copy');
          const closedAction = doc.getElementById('btn-open-history-editor-stage');
          const drawn = startCardLand > 0;
          if (closedTitle) closedTitle.textContent = drawn
            ? t('Your starting continents') : t('Every history begins with a shape');
          if (closedCopy) closedCopy.textContent = historyRunning
            ? t('Deep Time is simulating the cycle. You can draw again when it finishes.')
            : drawn
              ? t('Continue your drawing or simulate its journey through Deep Time.')
              : t('Draw your starting continents, then watch them drift, divide and collide.');
          if (closedAction) {
            closedAction.textContent = drawn ? t('Continue drawing') : t('Draw starting continents');
            closedAction.hidden = historyRunning;
          }
        };

        const runLabel = elements.btnRunHistory.textContent;
        const setRunBusy = busy => {
          const button = elements.btnRunHistory;
          button.classList.toggle('is-busy', busy);
          button.setAttribute('aria-busy', String(busy));
          button.textContent = busy ? t('Simulating…') : runLabel;
          for (const id of runFields) {
            const field = doc.getElementById(id);
            if (field) field.disabled = busy;
          }
          doc.querySelectorAll?.('[data-lookahead], .continent-sketch-tools button, .continent-sketch-tools input, #history-plate-tools button, #history-plate-tools input').forEach(field => {
            if (busy) {
              if (!field.dataset.historyBusy) field.dataset.historyBusy = field.disabled ? 'disabled' : 'enabled';
              field.disabled = true;
            } else if (field.dataset.historyBusy) {
              field.disabled = field.dataset.historyBusy === 'disabled';
              delete field.dataset.historyBusy;
            }
          });
          updateContinuationAvailability();
          renderStartCard();
          ageWorld?.update();
          canvas.setAttribute('aria-disabled', String(busy));
          if (!busy) { updateUndoButtons(); renderPlateSpeed(); }
          if (busy) elements.historyRunStatus.textContent = t('Submitting the geological cycle…');
        };

        /* --- painted plates --------------------------------------------- */
        const plateColour = plate =>
          PLATE_COLOURS[(Math.max(1, plate) - 1) % PLATE_COLOURS.length];
        const plateColourCss = plate => `rgb(${plateColour(plate).join(',')})`;
        const plateRadius = () => currentBrushWidth() / 2 / PLATE_SCALE;
        const paintedPlateCount = () => plateAudit.plates.length;
        const renderPlateSpeed = () => {
          plateSpeedInvalid = false;
          if (plateSpeedLabel) plateSpeedLabel.textContent = currentPlate
            ? t('Plate {plate} · starting speed (degrees per million years)', { plate: currentPlate }) : t('Select a painted plate');
          if (!plateSpeed) return;
          plateSpeed.setCustomValidity?.('');
          plateSpeed.value = plateSpeeds[currentPlate] === undefined
            ? '' : String(plateSpeeds[currentPlate]);
          plateSpeed.disabled = historyRunning || !currentPlate
            || !plateAudit.plates.includes(currentPlate);
        };
        const checkPlateSpeed = () => {
          if (!plateSpeed || !plateAudit.plates.includes(currentPlate)) return true;
          const text = String(plateSpeed.value).trim();
          const value = Number(text);
          plateSpeedInvalid = Boolean(plateSpeed.validity?.badInput
            || text && (!Number.isFinite(value) || value < 0 || value > 2));
          plateSpeed.setCustomValidity?.(plateSpeedInvalid
            ? t('Use a starting angular speed from 0 to 2 degrees per million years, or leave it blank.') : '');
          return !plateSpeedInvalid;
        };
        const commitPlateSpeed = () => {
          if (!checkPlateSpeed()) {
            plateSpeed.reportValidity?.();
            updateRunAvailability();
            return false;
          }
          if (!plateSpeed || !plateAudit.plates.includes(currentPlate)) return true;
          const text = String(plateSpeed.value).trim();
          const speed = text ? Number(text) : undefined;
          if (speed !== plateSpeeds[currentPlate]) {
            pushUndo();
            if (speed === undefined) delete plateSpeeds[currentPlate];
            else plateSpeeds[currentPlate] = speed;
            keepSoon();
          }
          updateRunAvailability();
          return true;
        };
        const plateSpeedPayload = () => plateAudit.plates
          .filter(plate => plateSpeeds[plate] !== undefined)
          .map(plate => ({ plate, speed_deg_myr: plateSpeeds[plate] }));
        const renderPlateLayer = () => {
          if (!plateContext) return;
          const image = plateContext.createImageData(plateWidth, plateHeight);
          const data = image.data;
          for (const [ids, alpha] of [[previewIds, 105], [plateIds, 185]]) {
            if (!ids) continue;
            for (let index = 0; index < ids.length; index += 1) {
              const plate = ids[index];
              if (!plate) continue;
              const [red, green, blue] = plateColour(plate);
              const offset = index * 4;
              data[offset] = red;
              data[offset + 1] = green;
              data[offset + 2] = blue;
              data[offset + 3] = alpha;
            }
          }
          plateContext.putImageData(image, 0, 0);
        };
        /* The check runs on the map sampled to the run's own grid, the way
           the server samples it, so a stroke that only joins two pieces at
           the drawing's resolution is caught here and not by the run. */
        const analysePlateDrawing = () => {
          if (!editor?.analysePlates) return;
          const height = Number(
            doc.getElementById('history-resolution')?.value || 180);
          const sampled = editor.samplePlates(
            plateIds, plateWidth, plateHeight, height * 2, height);
          const previous = plateAudit.plates;
          plateAudit = editor.analysePlates(sampled, height * 2, height);
          for (const plate of previous) {
            if (!plateAudit.plates.includes(plate)) delete plateSpeeds[plate];
          }
          renderPlateSpeed();
          if (platesPainted) {
            platesPainted.textContent = plateAudit.plates.length
              ? String(plateAudit.plates.length) : t('none');
          }
        };
        const plateProblem = () => {
          if (plateAudit.split.length) {
            const plate = plateAudit.split[0];
            return t('Plate {plate} is painted in {count} separate pieces. Join them with the brush, or erase all but one.', {
              plate, count: plateAudit.pieces[plate] });
          }
          if (plateAudit.plates.length === 1) {
            return t('Paint at least two plates, or clear the plates so the run seeds its own.');
          }
          return '';
        };
        const plateNote = () => {
          const count = paintedPlateCount();
          if (!count) return '';
          const headings = plateHints.some(hint => hint.heading >= 0)
            ? ` ${t('A placed plate lends its heading to the painted plate under it.')}` : '';
          return ` ${t('{count} plates painted: unpainted ground joins the nearest painted plate, and the run has these {count} plates whatever Major plates says.', { count })}${headings}`;
        };
        const plateDataUrl = () => {
          const offscreen = doc.createElement('canvas');
          offscreen.width = plateWidth;
          offscreen.height = plateHeight;
          const offscreenContext = offscreen.getContext('2d');
          const image = offscreenContext.createImageData(plateWidth, plateHeight);
          for (let index = 0; index < plateIds.length; index += 1) {
            image.data[index * 4] = plateIds[index];
            image.data[index * 4 + 3] = 255;
          }
          offscreenContext.putImageData(image, 0, 0);
          return offscreen.toDataURL('image/png');
        };
        const renderSwatches = () => {
          if (!plateSwatches) return;
          const limit = Math.min(PLATE_COLOURS.length, plateLimit());
          currentPlate = Math.min(currentPlate, limit);
          const swatch = (plate, label, extra = '') =>
            `<button type="button" class="history-plate-swatch${extra}" role="radio"`
            + ` data-plate="${plate}" aria-checked="${plate === currentPlate}"`
            + ` aria-label="${label}" title="${label}"`
            + ` style="--plate-colour:${plate ? plateColourCss(plate) : 'transparent'}">`
            + `${plate || '×'}</button>`;
          plateSwatches.innerHTML = [swatch(0, 'Unpaint', ' is-none')].concat(
            Array.from({ length: limit }, (_, index) =>
              swatch(index + 1, `Plate ${index + 1}`))).join('');
          renderPlateSpeed();
        };

        /* The card's picture of the drawing is the drawing's own mask, white
           land on near-black: read as a sea and a continent instead, in the
           colours of the blank canvas. The mask m (0 sea, 1 land) becomes
           m x land + (1 - m) x sea, on the GPU, so a stroke stays cheap. */
        const START_LAND = '#7b9a5a';
        const START_SEA = '#14365f';
        let seaMask;
        const tintStartPreview = (preview, context) => {
          const sea = seaMask ??= doc.createElement('canvas');
          if (sea.width !== preview.width) sea.width = preview.width;
          if (sea.height !== preview.height) sea.height = preview.height;
          const seaContext = sea.getContext?.('2d');
          if (!seaContext) return;
          seaContext.globalCompositeOperation = 'copy';
          seaContext.drawImage(preview, 0, 0);
          seaContext.globalCompositeOperation = 'difference';
          seaContext.fillStyle = '#ffffff';
          seaContext.fillRect(0, 0, sea.width, sea.height);
          seaContext.globalCompositeOperation = 'multiply';
          seaContext.fillStyle = START_SEA;
          seaContext.fillRect(0, 0, sea.width, sea.height);
          context.save();
          context.globalCompositeOperation = 'multiply';
          context.fillStyle = START_LAND;
          context.fillRect(0, 0, preview.width, preview.height);
          context.globalCompositeOperation = 'lighter';
          context.drawImage(sea, 0, 0);
          context.restore();
        };

        const analyseDrawing = (message = '') => {
          analysePlateDrawing();
          const preview = doc.getElementById('history-start-preview');
          if (preview?.getContext) {
            const previewContext = preview.getContext('2d');
            previewContext.imageSmoothingEnabled = true;
            previewContext.imageSmoothingQuality = 'high';
            previewContext.drawImage(canvas, 0, 0, preview.width, preview.height);
            tintStartPreview(preview, previewContext);
          }
          if (!editor) {
            maskValid = true;
            updateRunAvailability();
            return;
          }
          const auditCanvas = doc.createElement('canvas');
          auditCanvas.width = 240;
          auditCanvas.height = 120;
          const auditContext = auditCanvas.getContext('2d', { alpha: false });
          auditContext.imageSmoothingEnabled = false;
          auditContext.drawImage(
            canvas, 0, 0, auditCanvas.width, auditCanvas.height);
          const pixels = auditContext.getImageData(
            0, 0, auditCanvas.width, auditCanvas.height);
          const mask = editor.maskFromRgba(
            pixels.data, auditCanvas.width, auditCanvas.height);
          const audit = editor.analyseMask(
            mask, auditCanvas.width, auditCanvas.height);
          const fraction = audit.landFraction;
          if (preview) preview.hidden = fraction === 0;
          startCardLand = fraction;
          renderStartCard();
          // Clear, erasing every coast or a failed outline all leave bare
          // ocean; the summary must not call that a custom drawing.
          if (startSummary && fraction === 0 && maskSource !== 'loading') {
            startSummary.textContent = t('No drawing yet');
          }
          const target = Number(
            doc.getElementById('history-land-fraction').value || 0.36);
          const custom = maskSource !== 'generated';
          maskValid = fraction >= 0.03 && fraction <= 0.85;
          landShare.textContent = `${Math.round(fraction * 100)}%`;
          landmasses.textContent = audit.componentCount === 1
            ? t('1 connected') : t('{count} separate', { count: audit.componentCount });
          const problem = plateProblem();
          maskGuidance.classList.toggle(
            'is-warning', !maskValid || audit.componentCount !== 1
              || Boolean(problem));
          if (message) {
            maskGuidance.textContent = t(message);
          } else if (problem) {
            maskGuidance.textContent = problem;
          } else if (fraction < 0.03) {
            maskGuidance.textContent =
              t('Add more continental crust before simulating; the history model needs at least 3% land.');
          } else if (fraction > 0.85) {
            maskGuidance.textContent =
              t('Erase some crust before simulating; the plate cycle needs a connected world ocean.');
          } else if (custom && audit.componentCount > 1) {
            maskGuidance.textContent =
              t('This custom {share}% crust drawing overrides the {target}% generated target. {count} separate landmasses will evolve independently.', {
                share: Math.round(fraction * 100), target: Math.round(target * 100), count: audit.componentCount });
          } else if (custom) {
            maskGuidance.textContent =
              t('One connected custom landmass at {share}% crust; it overrides the {target}% generated target.', {
                share: Math.round(fraction * 100), target: Math.round(target * 100) });
          } else {
            maskGuidance.textContent = audit.componentCount === 1
              ? t('Generated outline: one connected supercontinent at {share}% crust.', { share: Math.round(fraction * 100) })
              : t('Generated outline: {count} generated landmasses at {share}% crust.', {
                count: audit.componentCount, share: Math.round(fraction * 100) });
          }
          if (!message && !problem) maskGuidance.textContent += plateNote();
          updateRunAvailability();
        };

        const markCustom = (label, message = '') => {
          state.historyMaskDirty = true;
          maskSource = 'custom';
          setMaskStatus(label, maskSource);
          analyseDrawing(message);
          keepSoon();
        };

        const restoreDrawing = snapshot => {
          drawingContext.putImageData(snapshot.image, 0, 0);
          if (snapshot.plates) {
            plateIds = snapshot.plates.slice();
            plateSpeeds = { ...(snapshot.plateSpeeds || {}) };
            // Restoring a removed plate must not prune its restored speed
            // against the audit of the drawing that was just undone.
            plateAudit = { plates: [], split: [], pieces: {}, shares: {} };
            renderPlateLayer();
          }
          plateHints = (snapshot.hints || []).map(({x, y, heading}) => ({
            x: Number(x), y: Number(y), heading: Number(heading),
          }));
          renderPlates();
          state.historyMaskDirty = snapshot.dirty;
          maskSource = snapshot.source;
          setMaskStatus(snapshot.label, maskSource);
          analyseDrawing();
        };

        const setMode = next => {
          mode = next;
          Object.entries(modeButtons).forEach(([key, button]) => {
            if (!button) return;
            const active = key === mode;
            button.classList.toggle('active', active);
            button.setAttribute('aria-pressed', String(active));
          });
          canvasShell.classList.toggle('is-fill-mode', mode === 'fill');
          canvasShell.classList.toggle('is-plates-mode', mode === 'plates');
          canvasShell.classList.toggle('is-paint-mode', mode === 'paint');
          plateTools?.classList?.toggle('hidden', mode !== 'paint');
        };

        const plateLimit = () => Math.max(3, Number(
          doc.getElementById('history-plates')?.value || 12));
        const headingOf = (from, to) => {
          const dx = to.x - from.x;
          const dy = to.y - from.y;
          if (Math.hypot(dx, dy) < 8) return -1;
          return ((Math.atan2(dx, -dy) * 180 / Math.PI) + 360) % 360;
        };
        const renderPlates = () => {
          if (plateCount) {
            plateCount.textContent = plateHints.length
              ? t('{count} of {total}', { count: plateHints.length, total: plateLimit() }) : t('none');
          }
          if (!plateLayer) return;
          plateLayer.innerHTML = plateHints.map((hint, index) => {
            let arrow = '';
            if (hint.heading >= 0) {
              const angle = hint.heading * Math.PI / 180;
              const x2 = hint.x + Math.sin(angle) * 46;
              const y2 = hint.y - Math.cos(angle) * 46;
              arrow = `<line x1="${hint.x}" y1="${hint.y}" x2="${x2}" y2="${y2}" class="plate-arrow"/>`
                + `<circle cx="${x2}" cy="${y2}" r="5" class="plate-arrow-head"/>`;
            }
            return `<g class="plate-hint">${arrow}<circle cx="${hint.x}" cy="${hint.y}" r="10" class="plate-seed"/>`
              + `<text x="${hint.x}" y="${hint.y + 4}" class="plate-label">${index + 1}</text></g>`;
          }).join('');
        };
        const plateAt = point => plateHints.findIndex(hint =>
          Math.hypot(hint.x - point.x, hint.y - point.y) < 16);
        const platePayload = () => plateHints.map(hint => ({
          lat: Math.round((90 - hint.y / canvas.height * 180) * 100) / 100,
          lon: Math.round((hint.x / canvas.width * 360 - 180) * 100) / 100,
          heading: hint.heading >= 0 ? Math.round(hint.heading * 10) / 10 : -1,
        }));
        listen(brushButton, 'click', () => setMode('land'));
        listen(outlineButton, 'click', () => setMode('outline'));
        listen(fillButton, 'click', () => setMode('fill'));
        listen(eraserButton, 'click', () => setMode('ocean'));
        listen(platesButton, 'click', () => setMode('plates'));
        listen(paintButton, 'click', () => setMode('paint'));

        const pointFromEvent = event => {
          const box = canvas.getBoundingClientRect();
          return {
            x: (event.clientX - box.left) * canvas.width / box.width,
            y: (event.clientY - box.top) * canvas.height / box.height,
          };
        };
        const moveBrushCursor = event => {
          const box = canvas.getBoundingClientRect();
          cursor.style.left = `${event.clientX - box.left}px`;
          cursor.style.top = `${event.clientY - box.top}px`;
        };
        const drawStroke = (from, to) => {
          const size = currentBrushWidth();
          drawingContext.strokeStyle = mode === 'ocean'
            ? '#07111c' : '#ffffff';
          drawingContext.fillStyle = drawingContext.strokeStyle;
          drawingContext.lineWidth = size;
          drawingContext.lineCap = 'round';
          drawingContext.lineJoin = 'round';
          [-canvas.width, 0, canvas.width].forEach(offset => {
            drawingContext.beginPath();
            drawingContext.moveTo(from.x + offset, from.y);
            drawingContext.lineTo(to.x + offset, to.y);
            drawingContext.stroke();
            drawingContext.beginPath();
            drawingContext.arc(
              to.x + offset, to.y, size / 2, 0, Math.PI * 2);
            drawingContext.fill();
          });
        };
        const fillOutline = points => {
          if (points.length < 3) return;
          drawingContext.fillStyle = '#ffffff';
          [-canvas.width, 0, canvas.width].forEach(offset => {
            drawingContext.beginPath();
            drawingContext.moveTo(
              points[0].x + offset, points[0].y);
            points.slice(1).forEach(point =>
              drawingContext.lineTo(point.x + offset, point.y));
            drawingContext.closePath();
            drawingContext.fill();
          });
        };
        listen(canvas, 'pointerdown', event => {
          if (historyRunning) return;
          canvas.focus({ preventScroll: true });
          moveBrushCursor(event);
          const point = pointFromEvent(event);
          if (mode === 'paint') {
            const at = { x: point.x / PLATE_SCALE, y: point.y / PLATE_SCALE };
            pushUndo();
            if (plateFill) {
              editor?.fillPlateRegion(
                plateIds, plateWidth, plateHeight, at.x, at.y, currentPlate);
              renderPlateLayer();
              analyseDrawing();
              return;
            }
            plateStroke = at;
            canvas.setPointerCapture(event.pointerId);
            editor?.stampPlateStroke(
              plateIds, plateWidth, plateHeight, at, at, plateRadius(),
              currentPlate);
            renderPlateLayer();
            return;
          }
          if (mode === 'plates') {
            const existing = plateAt(point);
            if (existing < 0 && plateHints.length >= plateLimit()) {
              analyseDrawing(t("Every one of the run's {count} plates is placed. Click a placed plate to remove it, or raise Major plates.", { count: plateLimit() }));
              return;
            }
            pushUndo();
            const index = existing >= 0 ? existing
              : plateHints.push({ x: point.x, y: point.y, heading: -1 }) - 1;
            plateDrag = { index, created: existing < 0, moved: false };
            canvas.setPointerCapture(event.pointerId);
            renderPlates();
            return;
          }
          if (mode === 'fill') {
            const image = drawingContext.getImageData(
              0, 0, canvas.width, canvas.height);
            const before = captureDrawing();
            const result = editor?.fillEnclosedRgba(
              image.data, canvas.width, canvas.height, point.x, point.y);
            if (result?.filled) {
              undoStack.push(before);
              if (undoStack.length > maxUndoSteps) undoStack.shift();
              redoStack.length = 0;
              drawingContext.putImageData(image, 0, 0);
              updateUndoButtons();
              markCustom(t('Filled custom landmass'));
            } else {
              analyseDrawing(result?.reason === 'land'
                ? 'That point is already land. Click a dark area inside a closed boundary.'
                : 'That ocean is open to a pole. Close the boundary first, then click inside it.');
            }
            return;
          }
          pushUndo();
          drawing = true;
          canvas.setPointerCapture(event.pointerId);
          lastPoint = point;
          outlinePoints = mode === 'outline' ? [point] : [];
          drawStroke(lastPoint, lastPoint);
        });
        listen(canvas, 'pointermove', event => {
          if (historyRunning) return;
          moveBrushCursor(event);
          if (plateStroke) {
            const point = pointFromEvent(event);
            const at = { x: point.x / PLATE_SCALE, y: point.y / PLATE_SCALE };
            editor?.stampPlateStroke(
              plateIds, plateWidth, plateHeight, plateStroke, at,
              plateRadius(), currentPlate);
            plateStroke = at;
            renderPlateLayer();
            return;
          }
          if (plateDrag) {
            const hint = plateHints[plateDrag.index];
            const heading = headingOf(hint, pointFromEvent(event));
            if (heading >= 0) {
              plateDrag.moved = true;
              hint.heading = heading;
              renderPlates();
            }
            return;
          }
          if (!drawing) return;
          const next = pointFromEvent(event);
          drawStroke(lastPoint, next);
          if (mode === 'outline') outlinePoints.push(next);
          lastPoint = next;
        });
        const stopDrawing = () => {
          if (plateStroke) {
            plateStroke = null;
            analyseDrawing();
            return;
          }
          if (plateDrag) {
            const { index, created, moved } = plateDrag;
            plateDrag = null;
            // A click on a placed plate, without a drag, takes it away.
            if (!created && !moved) plateHints.splice(index, 1);
            renderPlates();
            analyseDrawing(plateHints.length
              ? (paintedPlateCount()
                ? (plateHints.length === 1
                  ? t('1 plate placed. Under painted plates a placed plate only lends its heading to the plate it stands on.')
                  : t('{count} plates placed. Under painted plates a placed plate only lends its heading to the plate it stands on.', { count: plateHints.length }))
                : (plateHints.length === 1
                  ? t('1 plate placed. The rest are seeded as usual, and boundaries fall between neighbouring plates.')
                  : t('{count} plates placed. The rest are seeded as usual, and boundaries fall between neighbouring plates.', { count: plateHints.length })))
              : '');
            return;
          }
          if (!drawing) return;
          if (mode === 'outline') fillOutline(outlinePoints);
          const label = mode === 'outline' ? 'Custom outline filled'
            : mode === 'ocean' ? 'Custom crust erased'
              : 'Custom land painted';
          drawing = false;
          lastPoint = null;
          outlinePoints = [];
          markCustom(label);
        };
        listen(canvas, 'pointerup', stopDrawing);
        listen(canvas, 'pointercancel', stopDrawing);

        listen(brushSize, 'input', updateBrushReadout);
        listen(win, 'resize', updateBrushReadout);
        listen(undoButton, 'click', () => {
          if (!undoStack.length) return;
          redoStack.push(captureDrawing());
          restoreDrawing(undoStack.pop());
          updateUndoButtons();
        });
        listen(redoButton, 'click', () => {
          if (!redoStack.length) return;
          undoStack.push(captureDrawing());
          restoreDrawing(redoStack.pop());
          updateUndoButtons();
        });
        listen(canvas, 'keydown', event => {
          if (!(event.metaKey || event.ctrlKey)
              || event.key.toLowerCase() !== 'z') return;
          event.preventDefault();
          (event.shiftKey ? redoButton : undoButton).click();
        });

        function confirmThen(options, action) {
          Helpers.confirmThen(context.requestConfirmation, options, action);
        }
        listen(doc.getElementById('history-clear'), 'click', () => confirmThen({
          eyebrow: 'Deep time',
          title: 'Empty the custom drawing?',
          description: 'The whole outline returns to ocean. Undo brings the drawing back.',
          confirmLabel: 'Empty drawing',
        }, () => {
          pushUndo();
          paintOcean();
          markCustom(t('Empty custom drawing'));
        }));

        listen(clearAllButton, 'click', () => confirmThen({
          eyebrow: 'Deep time',
          title: 'Clear the entire drawing?',
          description: 'This clears the continents, painted plates and placed plate markers. Undo restores them together.',
          confirmLabel: 'Clear all',
        }, () => {
          if (historyRunning || maskSource === 'loading') return;
          pushUndo();
          paintOcean();
          plateIds.fill(0);
          plateSpeeds = {};
          plateHints = [];
          hidePlatePreview();
          renderPlates();
          markCustom(t('Empty custom drawing'));
        }));

        listen(plateSwatches, 'click', event => {
          const button = event.target?.closest?.('[data-plate]');
          if (!button) return;
          currentPlate = Number(button.dataset.plate) || 0;
          renderSwatches();
          updateRunAvailability();
        });
        listen(plateSpeed, 'change', () => {
          if (historyRunning || !plateAudit.plates.includes(currentPlate)) return;
          commitPlateSpeed();
        });
        listen(plateSpeed, 'input', () => {
          checkPlateSpeed();
          updateRunAvailability();
        });
        listen(doc.getElementById('history-plates'), 'change', renderSwatches);
        listen(plateFillButton, 'click', () => {
          plateFill = !plateFill;
          plateFillButton.setAttribute('aria-pressed', String(plateFill));
          plateFillButton.classList.toggle('active', plateFill);
        });
        listen(plateClearButton, 'click', () => confirmThen({
          eyebrow: 'Deep time',
          title: 'Clear the painted plates?',
          description: 'The crust drawing stays. Undo brings the plates back.',
          confirmLabel: 'Clear plates',
        }, () => {
          pushUndo();
          plateIds.fill(0);
          plateSpeeds = {};
          renderPlateLayer();
          analyseDrawing();
        }));
        /* The mosaic the run would lay, asked of the same settings and the
           same drawing, so what is shown under the brush is what a run
           without a painting would start from -- or, once plates are
           painted, which plate the unpainted ground joins. */
        const showPlateSettings = () => ({
          seed: Number(doc.getElementById('history-seed').value || 60613),
          height: Number(doc.getElementById('history-resolution').value || 180),
          n_plates: Number(doc.getElementById('history-plates').value || 12),
          continental_fraction: Number(
            doc.getElementById('history-land-fraction').value || 0.36),
          plate_hints: platePayload(),
          ...(state.historyMaskDirty
            ? { initial_mask: canvas.toDataURL('image/png') } : {}),
          ...(paintedPlateCount() ? { plate_mask: plateDataUrl(),
            ...(plateSpeedPayload().length ? { plate_initial_speeds: plateSpeedPayload() } : {}) } : {}),
        });
        const hidePlatePreview = () => {
          platePreviewRequest += 1;
          previewIds = null;
          showPlatesButton?.setAttribute('aria-pressed', 'false');
          showPlatesButton?.classList.remove('active');
          if (adoptPlatesButton) adoptPlatesButton.disabled = true;
          renderPlateLayer();
        };
        const loadPlatePreview = async requestId => {
          if (!commitPlateSpeed()) throw new Error(t('Correct the starting angular speed before showing plates.'));
          const response = await request('/api/geologic-history/initial-plates', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(showPlateSettings()),
          });
          const result = await response.json();
          if (requestId !== platePreviewRequest) return null;
          if (!response.ok) {
            throw new Error(result.error || t('the plates could not be laid'));
          }
          const decode = win.atob || globalThis.atob;
          const raw = decode(result.ids);
          const grid = new Uint8Array(raw.length);
          for (let index = 0; index < raw.length; index += 1) {
            grid[index] = raw.charCodeAt(index);
          }
          previewIds = editor.samplePlates(
            grid, result.width, result.height, plateWidth, plateHeight);
          renderPlateLayer();
          return result;
        };
        listen(showPlatesButton, 'click', async () => {
          if (showPlatesButton.getAttribute('aria-pressed') === 'true') {
            hidePlatePreview();
            analyseDrawing();
            return;
          }
          const requestId = ++platePreviewRequest;
          try {
            const result = await trackWork(() => loadPlatePreview(requestId), {
              control: showPlatesButton, working: 'Laying the plates…',
              notice: { title: 'Still laying the plates',
                detail: 'The mosaic a run would start from is being laid over the drawing.' } });
            if (!result || requestId !== platePreviewRequest) return;
            showPlatesButton.setAttribute('aria-pressed', 'true');
            showPlatesButton.classList.add('active');
            if (adoptPlatesButton) adoptPlatesButton.disabled = historyRunning;
            analyseDrawing(paintedPlateCount()
              ? t('Your {count} painted plates, with the unpainted ground joined to the nearest of them, as the run would start.', { count: paintedPlateCount() })
              : t('The {count} generated plates the run would start from are shown under the drawing. Paint over them, or paint your own.', { count: result.plate_count }));
          } catch (error) {
            if (requestId !== platePreviewRequest) return;
            analyseDrawing(t('Could not show the generated plates: {error}', { error: error.message }));
          }
        });
        listen(adoptPlatesButton, 'click', () => {
          if (!previewIds) return;
          pushUndo();
          plateIds = previewIds.slice();
          plateSpeeds = {};
          hidePlatePreview();
          analyseDrawing();
        });

        const loadGeneratedMask = ({ recordUndo = false } = {}) => {
          const requestId = ++generatedRequest;
          if (recordUndo && maskSource !== 'loading') pushUndo();
          maskSource = 'loading';
          maskValid = false;
          setMaskStatus('Loading generated outline…', maskSource);
          updateRunAvailability();
          const params = new URLSearchParams({
            seed: doc.getElementById('history-seed').value || '60613',
            height: doc.getElementById('history-resolution').value || '180',
            continental_fraction:
              doc.getElementById('history-land-fraction').value || '0.36',
          });
          const image = new ImageClass();
          image.onload = () => {
            if (requestId !== generatedRequest || !initialized) return;
            drawingContext.imageSmoothingEnabled = true;
            drawingContext.imageSmoothingQuality = 'high';
            drawingContext.drawImage(
              image, 0, 0, canvas.width, canvas.height);
            state.historyMaskDirty = false;
            maskSource = 'generated';
            setMaskStatus('Generated outline', maskSource);
            analyseDrawing();
            updateUndoButtons();
          };
          image.onerror = () => {
            if (requestId !== generatedRequest || !initialized) return;
            paintOcean();
            state.historyMaskDirty = false;
            maskSource = 'error';
            maskValid = false;
            setMaskStatus('Could not load generated outline', maskSource);
            analyseDrawing(
              'Could not preview the generated continent. Check the local server and try again.');
          };
          image.src = `/api/geologic-history/initial-continent?${params}`;
        };
        listen(doc.getElementById('history-generated'), 'click', () => {
          loadGeneratedMask({ recordUndo: true });
        });
        for (const id of [
          'history-seed', 'history-resolution', 'history-land-fraction',
        ]) {
          listen(doc.getElementById(id), 'change', () => {
            if (maskSource === 'generated' || maskSource === 'loading') {
              if (generatedReloadTimer && clearTimeoutFn) {
                clearTimeoutFn(generatedReloadTimer);
              }
              // Withdraw Run immediately, before the debounce starts its
              // image request; a click must not land during that transition.
              generatedRequest += 1;
              maskSource = 'loading';
              maskValid = false;
              setMaskStatus('Loading generated outline…', maskSource);
              updateRunAvailability();
              if (setTimeoutFn) {
                generatedReloadTimer = setTimeoutFn(
                  () => { generatedReloadTimer = null; loadGeneratedMask(); }, 180);
              } else loadGeneratedMask();
            } else {
              analyseDrawing();
            }
          });
        }

        // The look-ahead is a row of buttons over a hidden select; the
        // select keeps the value the Run payload reads.
        const lookaheadSelect = doc.getElementById('history-lookahead');
        const lookaheadButtons = [
          ...(doc.querySelectorAll?.('[data-lookahead]') || []),
        ];
        const showLookahead = value => {
          lookaheadButtons.forEach(button => {
            button.setAttribute('aria-checked',
              String(button.dataset.lookahead === String(value)));
          });
        };
        lookaheadButtons.forEach(button => {
          listen(button, 'click', () => {
            if (lookaheadSelect) lookaheadSelect.value = button.dataset.lookahead;
            showLookahead(button.dataset.lookahead);
          });
        });
        if (lookaheadSelect) showLookahead(lookaheadSelect.value || '0');

        const openHistoryEditor = () => {
          stopHistoryPlayback();
          setHistoryStageMode(true);
          elements.historyEditorClosed.classList.add('hidden');
          elements.historyResult.classList.add('hidden');
          elements.historyAuthoring.classList.remove('hidden');
          closeEditorButton.textContent = state.activeGeologicHistory
            ? t('Back to timeline') : t('Close editor');
          updateBrushReadout();
          elements.historyRunStatus.textContent = state.activeGeologicHistory
            ? t('The existing timeline is unchanged until you simulate again.')
            : '';
          elements.historyAuthoring.scrollIntoView({
            behavior: 'smooth', block: 'start',
          });
        };

        const closeHistoryEditor = () => {
          elements.historyAuthoring.classList.add('hidden');
          if (state.activeGeologicHistory) {
            setHistoryStageMode(false);
            elements.historyResult.classList.remove('hidden');
            elements.historyRunStatus.textContent =
              t('Unsimulated drawing changes stay in the editor.');
            elements.historyResult.scrollIntoView({
              behavior: 'smooth', block: 'start',
            });
          } else {
            setHistoryStageMode(true);
            elements.historyEditorClosed.classList.remove('hidden');
            elements.historyRunStatus.textContent = maskValid
              ? t('Your starting crust is ready to simulate.') : '';
            elements.historyEditorClosed.scrollIntoView({
              behavior: 'smooth', block: 'start',
            });
          }
        };

        // The two ways out of "nothing drawn yet", beside Simulate.
        listen(doc.getElementById('btn-history-run-generated'), 'click', () => {
          loadGeneratedMask({ recordUndo: true });
        });
        listen(doc.getElementById('btn-history-run-draw'), 'click', openHistoryEditor);
        // The run's line follows its controls as they are set (a select's
        // choice fires input too).
        for (const id of ['history-seed', 'history-duration', 'history-resolution', 'history-lookahead']) {
          listen(doc.getElementById(id), 'input', () => renderRunState());
        }
        lookaheadButtons.forEach(button => listen(button, 'click', () => renderRunState()));
        listen(doc.getElementById('btn-open-history-editor'),
          'click', openHistoryEditor);
        listen(doc.getElementById('btn-open-history-editor-stage'),
          'click', openHistoryEditor);
        listen(closeEditorButton, 'click', closeHistoryEditor);

        listen(doc.getElementById('history-saved'), 'change', async event => {
          try {
            await openSavedHistory(event.target.value);
          } catch (error) {
            elements.historyRunStatus.textContent = error.message;
          }
        });
        listen(elements.historyTimeline, 'input', event => {
          stopHistoryPlayback();
          renderGeologicSnapshot(event.target.value);
        });
        listen(doc.getElementById('btn-find-history-stage'), 'click', () => {
          findStage(doc.getElementById('history-stage-target')?.value);
        });
        listen(elements.historyPlayToggle, 'click', toggleHistoryPlayback);
        /* One era at a time, as GPlates steps its reconstruction time, and
           straight back to the era the world is built from. */
        const stepTo = target => {
          stopHistoryPlayback();
          renderGeologicSnapshot(target);
        };
        listen(doc.getElementById('history-step-earlier'), 'click',
          () => stepTo(state.activeGeologicSnapshot - 1));
        listen(doc.getElementById('history-step-later'), 'click',
          () => stepTo(state.activeGeologicSnapshot + 1));
        listen(doc.getElementById('history-step-kept'), 'click', () => {
          const snapshots = state.activeGeologicHistory?.snapshots || [];
          const kept = Number(state.activeGeologicHistory?.selected_foundation?.selected_age_myr);
          if (!snapshots.length || !Number.isFinite(kept)) return;
          stepTo(snapshots.reduce((best, row, index) =>
            Math.abs(Number(row.age_myr) - kept) < Math.abs(Number(snapshots[best].age_myr) - kept)
              ? index : best, 0));
        });
        listen(elements.historyPlaySpeed, 'change', () => {
          if (state.historyPlaybackTimer) startHistoryPlayback();
        });
        if (timelineEvents) {
          timelineEvents.init();
          listen(win, 'atlas:interface-language-changed', timelineEvents.relabel);
        }
        listen(doc, 'visibilitychange', () => {
          if (doc.hidden) stopHistoryPlayback();
        });
        listen(elements.btnEditHistoryFoundation, 'click', openHistoryEditor);
        function startCostedHistory(send, payload, costId) {
          const costs = win.AtlasJobCosts;
          return costs ? costs.send(request, send, payload,
            said => costs.display(doc.getElementById(costId), said)) : send(payload);
        }

        async function continueHistory(extra) {
          const history = state.activeGeologicHistory;
          if (historyRunning || continuationBlockedReason(history, extra)) return;
          historyRunning = true;
          setRunBusy(true);
          updateRunAvailability();
          try {
            const send = (asked, fetch = request) => fetch(`/api/geologic-history/${encodeURIComponent(history.id)}/continue`, {
              method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(asked),
            });
            const response = await startCostedHistory(send, { extra_myr: extra }, 'history-continuation-cost');
            const job = await response.json();
            if (job.cost?.fits === false) {
              win.AtlasJobCosts?.display(doc.getElementById('history-continuation-cost'),
                win.AtlasJobCosts?.text(job.cost, 'error') || job.error);
              return;
            }
            if (!response.ok) throw new Error(job.error || t('Could not continue this history'));
            if (!job.history_id || !job.job_url) throw new Error(t('The server did not return a continuation job'));
            followJob(job.history_id);
          } catch (error) {
            elements.historyRunStatus.textContent = t('Could not continue: {error}', { error: error.message });
          } finally {
            if (!runningJob) {
              historyRunning = false;
              setRunBusy(false);
              updateRunAvailability();
            }
          }
        }
        for (const [extra, id] of CONTINUATIONS) {
          listen(doc.getElementById(id), 'click', () => continueHistory(extra));
        }
        // A history that ran on another orbit runs again on the world's own,
        // with the controls as they stand.
        listen(doc.getElementById('btn-history-rerun-orbit'), 'click', () => {
          if (!elements.btnRunHistory?.disabled) elements.btnRunHistory?.click();
        });
        listen(elements.btnRunHistory, 'click', async () => {
          if (!commitPlateSpeed()) return;
          if (elements.btnRunHistory.disabled) return;
          historyRunning = true;
          updateRunAvailability();
          setRunBusy(true);
          const payload = {
            seed: Number(doc.getElementById('history-seed').value || 60613),
            height: Number(
              doc.getElementById('history-resolution').value || 180),
            duration_myr: Number(
              doc.getElementById('history-duration').value || 420),
            lookahead_myr: Number(
              doc.getElementById('history-lookahead')?.value || 0),
            step_myr: STEP_MYR,
            snapshot_interval_myr: SNAPSHOT_MYR,
            n_plates: Number(
              doc.getElementById('history-plates').value || 12),
            continental_fraction: Number(
              doc.getElementById('history-land-fraction').value || 0.36),
            illumination_mode: state.settingsValues?.illumination_mode || 'rotating',
            substellar_lat_deg: Number(state.settingsValues?.substellar_lat_deg) || 0,
            substellar_lon_deg: Number(state.settingsValues?.substellar_lon_deg) || 0,
            star_luminosity_solar: Number(
              doc.getElementById('history-star-luminosity').value || 1),
            orbital_distance_au: Number(
              doc.getElementById('history-orbital-distance').value || 1),
            milankovitch_enabled:
              doc.getElementById('history-milankovitch').checked,
            tectonic_tempo:
              doc.getElementById('history-tectonic-tempo').value || 'measured',
            feedback_model:
              doc.getElementById('history-feedback-model')?.value || 'ice_isostasy_v1',
            plate_hints: platePayload(),
          };
          payload.planet_orbit = planetOrbit();
          const host = giantHost();
          if (host) payload.giant_host = host;
          if (state.historyMaskDirty) {
            payload.initial_mask = canvas.toDataURL('image/png');
          }
          if (paintedPlateCount()) {
            payload.plate_mask = plateDataUrl();
            if (plateSpeedPayload().length) payload.plate_initial_speeds = plateSpeedPayload();
          }
          try {
            const send = (asked, fetch = request) => fetch('/api/geologic-history/run', {
              method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(asked),
            });
            const response = await startCostedHistory(send, payload, 'history-run-cost');
            const job = await response.json();
            if (!response.ok) {
              throw new Error(
                win.AtlasJobCosts?.text(job.cost, 'error') || job.error || t('deep-time simulation failed'));
            }
            if (!job.history_id || !job.job_url) throw new Error(t('The server did not return a geological job'));
            followJob(job.history_id);
            return;
          } catch (error) {
            elements.historyRunStatus.textContent =
              t('Could not run the cycle: {error}', { error: error.message });
          } finally {
            if (!runningJob) {
              historyRunning = false;
              setRunBusy(false);
              updateRunAvailability();
            }
          }
        });

        listen(elements.btnSelectEra, 'click', async () => {
          const snapshot = historySnapshot();
          const history = state.activeGeologicHistory;
          if (!snapshot || !history) return;
          try {
            const { response, result } = await trackWork(async () => {
              const answer = await request(
                `/api/geologic-history/${encodeURIComponent(history.id)}/select`,
                {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ age_myr: snapshot.age_myr }),
                });
              return { response: answer, result: await answer.json() };
            }, { control: elements.btnSelectEra, working: 'Keeping this era…',
              notice: { title: 'Still keeping this era',
                detail: 'The chosen era is being written as the foundation for the finished world.' } });
            if (!response.ok) {
              throw new Error(result.error || t('era selection failed'));
            }
            showGeologicHistory(result.history);
            elements.historyRunStatus.textContent =
              t('{age} million years is now the foundation for the finished world.', { age: Math.round(result.foundation.selected_age_myr) });
          } catch (error) {
            elements.historyRunStatus.textContent =
              t('Could not select that era: {error}', { error: error.message });
          } finally {
            elements.btnSelectEra.disabled = false;
          }
        });

        listen(elements.btnPromoteEra, 'click', async () => {
          const history = state.activeGeologicHistory;
          if (!history) return;
          const seed = Number(history.config?.seed || 60613);
          const review = await reviewWorldFromEra(history, seed);
          if (!review || state.activeGeologicHistory !== history) return;
          elements.headerSeedInput.value = String(seed);
          triggerFullGeneration(
            seed, elements.headerPresetSelect.value || 'balanced', {
              foundationHistoryId: history.id,
              worldName: review.name,
              generatedLore: review.generatedLore,
            });
        });

        /* The world an era would make, reviewed before it is built, as
           Create's Build step shows a world before it builds: its name --
           blank for a generated one, never the last world's -- and what it
           takes from this history and from Create. */
        const reviewWorldFromEra = async (history, seed) => {
          const confirm = context.requestConfirmation;
          if (typeof confirm !== 'function' || !doc.createElement) return { name: '' };
          const age = Math.round(Number(history.selected_foundation?.selected_age_myr || 0));
          const inputs = context.generationInputs?.() || {};
          const tierChoice = doc.querySelector?.('input[name="header-tier"]:checked')?.value;
          const tier = { sketch: 'Sketch', quick: 'Quick', full: 'Full' }[tierChoice] || 'Full';
          const atlas = doc.getElementById('header-atlas');
          const thesis = String(inputs.brief?.thesis || '').trim();
          // The brief's first sentence, whole: enough to know which brief it is.
          const opening = thesis.split(/(?<=[.!?])\s+/)[0];
          const changed = Object.keys(inputs.overrides || {}).length;

          const box = doc.createElement('div');
          box.id = 'history-world-review';
          box.className = 'history-world-review';
          const field = doc.createElement('label');
          field.className = 'field history-world-name';
          const caption = doc.createElement('span');
          caption.textContent = say('Name this world');
          const name = doc.createElement('input');
          name.id = 'history-world-name';
          name.type = 'text';
          name.maxLength = 120;
          name.autocomplete = 'off';
          name.placeholder = say('Leave blank for a generated name');
          field.append(caption, name);
          const heading = doc.createElement('strong');
          heading.textContent = say('What it takes with it');
          const list = doc.createElement('ul');
          list.className = 'history-world-inherits';
          const rows = [
            say('From this history: seed {seed} and the era at {age} million years, with its land, plates and climate cycle.', { seed, age }),
            say('World detail: {tier}', { tier: say(tier) }),
            atlas && !atlas.checked ? say('Without an illustrated atlas') : say('With an illustrated atlas'),
            opening ? say('Your brief: “{words}”', { words: opening })
              : say('No brief words: the era’s land and the preset settings decide the rest.'),
            changed ? say('Advanced settings you changed: {count}', { count: changed })
              : say('Advanced settings at their defaults'),
          ];
          for (const text of rows) {
            const item = doc.createElement('li');
            item.textContent = text;
            list.append(item);
          }
          const loreField = doc.createElement('label');
          loreField.className = 'field';
          const loreCaption = doc.createElement('span');
          loreCaption.textContent = say('Generated lore');
          const lore = doc.createElement('select');
          for (const [value, label] of [['suggestions', say('Suggest lore for me')], ['none', say('None: I bring my own')]]) {
            const option = doc.createElement('option');
            option.value = value;
            option.textContent = label;
            lore.append(option);
          }
          lore.value = inputs.overrides?.generated_lore || inputs.brief?.civilisation?.lore || 'suggestions';
          loreField.append(loreCaption, lore);
          const note = doc.createElement('small');
          note.textContent = say('Detail, atlas, brief and advanced settings come from Create. You can change generated lore for this world here.');
          box.append(field, heading, list, note, loreField);
          const pending = confirm({
            eyebrow: say('Deep Time'),
            title: say('The world you’re about to make'),
            description: say('A new world in the Library, made from seed {seed} at {age} million years. This history and your other worlds stay as they are.', { age, seed }),
            confirmLabel: say('Build this world'),
            content: box,
            wide: true,
          });
          // The name is what this dialog asks for first.
          name.focus?.();
          const answer = await pending;
          if (!answer) return null;
          return { generatedLore: lore.value, name: name.value.split(/\s+/).filter(Boolean).join(' ').slice(0, 120) };
        };

        keepSoon = () => {
          if (!keptHistory || !undoTools || restoringDrawing) return;
          keptHistory.later(KEPT_HISTORY, () => {
            // Mid-stroke the canvas holds half a stroke: wait for its end.
            if (drawing || plateStroke || plateDrag || maskSource === 'loading') {
              keepSoon();
              return undefined;
            }
            if (!undoStack.length && !redoStack.length) return null;
            const now = captureDrawing();
            const tip = {
              pixels: pixelsOf(now.image), plates: now.plates, plateSpeeds: now.plateSpeeds, hints: now.hints,
              dirty: now.dirty, source: now.source, label: now.label,
            };
            const encode = rows => {
              const pixels = undoTools.encodeChain(
                tip.pixels, rows.map(row => pixelsOf(row.image)));
              const plates = undoTools.encodeChain(
                tip.plates, rows.map(row => row.plates || null));
              return rows.map((row, index) => ({
                pixels: pixels[index], plates: plates[index], plateSpeeds: row.plateSpeeds, hints: row.hints,
                dirty: row.dirty, source: row.source, label: row.label,
              }));
            };
            return {
              description: { editor: 'deep-time', scope: 'app', base: keptBase },
              stacks: { undo: encode(undoStack), redo: encode(redoStack), extra: tip },
              limits: { steps: maxUndoSteps * 2 },
            };
          }, 600);
        };
        const restoreKeptDrawing = async () => {
          if (!keptHistory || !undoTools) return;
          const kept = await keptHistory.take(KEPT_HISTORY, keptBase);
          // Not over anything the author has drawn since the page opened.
          if (kept.status !== 'ok' || !kept.extra?.pixels || !initialized
              || undoStack.length || redoStack.length || drawing
              || maskSource === 'custom') return;
          try {
            const tip = kept.extra;
            const decode = rows => {
              const pixels = undoTools.decodeChain(tip.pixels, rows.map(row => row.pixels));
              const plates = undoTools.decodeChain(tip.plates, rows.map(row => row.plates));
              return rows.map((row, index) => ({
                image: imageFrom(pixels[index]), plates: plates[index], plateSpeeds: row.plateSpeeds, hints: row.hints,
                dirty: row.dirty, source: row.source, label: row.label,
              }));
            };
            const undo = decode(kept.undo);
            const redo = decode(kept.redo);
            // A generated outline still on its way must not land on top.
            generatedRequest += 1;
            restoreDrawing({
              image: imageFrom(tip.pixels), plates: tip.plates, plateSpeeds: tip.plateSpeeds, hints: tip.hints,
              dirty: tip.dirty, source: tip.source, label: tip.label,
            });
            undoStack.splice(0, undoStack.length, ...undo);
            redoStack.splice(0, redoStack.length, ...redo);
            updateUndoButtons();
          } catch (_error) {
            /* Leave the blank canvas available if a stored drawing is invalid. */
          }
        };
        keptHistory?.onCleared(() => {
          undoStack.length = 0;
          redoStack.length = 0;
          updateUndoButtons();
        });

        setMode('land');
        renderSwatches();
        renderPlateLayer();
        updateBrushReadout();
        updateUndoButtons();
        setMaskStatus('Blank canvas', 'empty');
        analyseDrawing();
        // Do not queue an empty record before take(): it flushes pending
        // writes and would erase the drawing we are about to restore.
        restoreKeptDrawing().catch(error => warn('Could not restore crust drawing:', error))
          .finally(() => {
            restoringDrawing = false;
            if (undoStack.length || redoStack.length) keepSoon();
          });
      }

      /* The history as a short illustrated booklet to print
         (world/history_booklet.py), on the paper chosen, in the reader's
         language; the link is made as it is followed. */
      function bookletHref() {
        const id = state.activeGeologicHistory?.id;
        if (!id) return '';
        const paper = doc.getElementById('history-booklet-paper')?.value === 'letter' ? 'letter' : 'a4';
        const language = win.__atlasInterfaceLanguage?.language?.() || 'en';
        return `/api/geologic-history/${encodeURIComponent(id)}/booklet?paper=${paper}`
          + `&lang=${encodeURIComponent(language)}`;
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        setupGeologicHistory();
        ageWorld?.init();
        animation.init();
        viewer?.init();
        listen(doc.getElementById?.('history-booklet-download'), 'click', event => {
          const href = bookletHref();
          if (!href) {
            event.preventDefault();
            return;
          }
          event.currentTarget.href = href;
          event.currentTarget.download = `history-${state.activeGeologicHistory.id}.pdf`;
        });
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        animation.dispose();
        ageWorld?.dispose();
        viewer?.dispose();
        stopJobPolling();
        generatedRequest += 1;
        if (generatedReloadTimer && clearTimeoutFn) {
          clearTimeoutFn(generatedReloadTimer);
        }
        generatedReloadTimer = null;
        stopHistoryPlayback();
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
        initialized = false;
      }

      const controller = Object.freeze({
        init,
        render: renderGeologicSnapshot,
        dispose,
        snapshot: historySnapshot,
        findStage,
        formatMetric: formatHistoryMetric,
        formatOrbitMetric,
        stopPlayback: stopHistoryPlayback,
        playbackStep: historyPlaybackStep,
        startPlayback: startHistoryPlayback,
        togglePlayback: toggleHistoryPlayback,
        setStageMode: setHistoryStageMode,
        show: showGeologicHistory,
        restore: restoreLatestGeologicHistory,
        open: openSavedHistory,
        refreshSaved: refreshSavedHistories,
        relativeToPresent,
        ageWorld: worldId => ageWorld?.reveal(worldId),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, findHistoryStage };
  }));
