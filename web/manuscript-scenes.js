/* Manuscript scenes: the chapter as a sequence of scenes.

   A scene starts at a marker the editor draws as an ornament; the text
   before the first marker is Scene 1. Titles, point of view, place, time
   and summary live in the manifest keyed by the marker id, so the prose
   stays plain Markdown. This module keeps the Chapter panel's scene list
   and form, follows the caret from scene to scene, moves scenes through
   the server (a text rewrite kept in history), draws the book Outline
   view, and lends the binder its per-chapter scene rows. */
(function attachAtlasManuscriptScenes(root, factory) {
  const isNode = typeof module === 'object' && module.exports;
  const text = isNode ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const world = isNode ? require('./manuscript-world.js') : root.AtlasManuscriptWorld;
  const api = factory(text, world);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptScenes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptScenesModule(Text, World) {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const { chapterScenes, nextSceneId, sceneLabel, formatWords, STATUS_LABELS, bookParts, partLine } = Text;
  // The interface's words where a catalogue is loaded: a Part divider's
  // "Part II" and the scene panel read in the app's language.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const SCENE_FIELDS = Object.freeze(['title', 'pov', 'plotlines', 'characters', 'location', 'when', 'summary', 'day', 'hour', 'year', 'history_branch', 'travel_mode', 'travel_profile', 'travel_party_size', 'travel_season', 'chronology', 'journey_from_id', 'journey_exception']);
  const JOURNEY_DEFAULTS = Object.freeze({ travel_profile: 'balanced', travel_party_size: 4, travel_season: '', history_branch:'canon' });
  const searchWorld = World && World.searchWorld ? World.searchWorld : () => [];
  const CONTEXT_DEBOUNCE_MS = 400;
  const PLACE_LIMIT = 8;
  // Beyond this many chapters the binder lists only the open chapter's scenes.
  const BINDER_SCENES_MAX_CHAPTERS = 12;
  const DETAILS_DEBOUNCE_MS = 700;
  const SELECTION_DEBOUNCE_MS = 150;

  function create(ctx) {
    const { view, editor, ids, hub, deps, el, listen, setHtml } = ctx;
    const trackWork = (task, options) => Helpers.trackWork(task, options);
    const { escapeHtml, announceInteraction, schedule, cancel, focusMap } = deps;
    const api = (...args) => hub.api(...args);
    const manuscriptUrl = (...args) => hub.manuscriptUrl(...args);
    const loadGazetteer = (...args) => hub.loadGazetteer(...args);
    const loadLinkTargets = (...args) => hub.loadLinkTargets(...args);

    const runCommand = (...args) => hub.runCommand(...args);
    const currentBook = (...args) => hub.currentBook(...args);
    const flush = (...args) => hub.flush(...args);
    const openChapter = (...args) => hub.openChapter(...args);
    const setSideTab = (...args) => hub.setSideTab(...args);
    const render = (...args) => hub.render(...args);
    const renderChapters = (...args) => hub.renderChapters(...args);
    const renderReadState = (...args) => hub.renderReadState(...args);

    view.sceneId = null;
    view.outlineOpen = false;
    view.outlineMode = 'chapters';
    view.sceneStatus = '';

    let selectionTimer = null;
    let detailsTimer = null;
    let detailsPromise = null;
    let dirtyScene = null;
    let dirtyDetails = null;
    // The last details the server refused, so they are not sent again unchanged.
    let refusedDetails = '';
    // The picked place for the selected scene, and the world card behind it.
    let chosen = { sceneId: null, id: '', name: '' };
    let placeRows = [];
    let contextTimer = null;
    let contextSequence = 0;
    let context = { key: '', data: null, error: '', busy: false };

    // ------------------------------------------------------------------
    // What the chapter holds
    // ------------------------------------------------------------------

    // One shared empty list, so an unscened chapter still matches the
    // memo in chapterScenes rather than splitting the text again.
    const NO_SCENES = Object.freeze([]);

    function metadata() {
      return Array.isArray(view.chapter?.scenes) ? view.chapter.scenes : NO_SCENES;
    }

    function scenes() {
      if (!view.chapter) return [];
      return chapterScenes(view.text, metadata());
    }

    function sceneById(id) {
      return scenes().find(scene => scene.id === id) || null;
    }

    function selectedScene() {
      const rows = scenes();
      return rows.find(scene => scene.id === view.sceneId) || rows[caretIndex(rows)] || null;
    }

    function caretIndex(rows) {
      const index = editor.surface?.currentSceneIndex?.();
      return Number.isFinite(index) ? Math.max(0, Math.min(rows.length - 1, index)) : 0;
    }

    /* The label the editor draws on a marker. A pane names its own slot, so
       the chapter beside reads its own scene titles, not the active one's. */
    function sceneLabelFor(id, slot = null) {
      const rows = slot
        ? (slot.chapter ? chapterScenes(slot.text, Array.isArray(slot.chapter.scenes) ? slot.chapter.scenes : NO_SCENES) : [])
        : scenes();
      const index = rows.findIndex(scene => scene.id === id);
      if (index < 0) return t('Scene');
      return sceneLabel(rows[index], index);
    }

    function nextId() {
      return nextSceneId(view.text, metadata());
    }

    // ------------------------------------------------------------------
    // Following the caret
    // ------------------------------------------------------------------

    function onSelectionChange() {
      if (selectionTimer) cancel(selectionTimer);
      selectionTimer = schedule(() => {
        selectionTimer = null;
        followCaret();
        hub.renderSelectionWords?.();
      }, SELECTION_DEBOUNCE_MS);
    }

    function followCaret() {
      if (!view.chapter || dirtyScene) return;
      const rows = scenes();
      const scene = rows[caretIndex(rows)];
      const next = scene ? scene.id : null;
      if (next === view.sceneId) { renderPosition(); return; }
      view.sceneId = next;
      renderScenes();
    }

    function selectScene(id, { reveal = false, jump = true } = {}) {
      const rows = scenes();
      const index = rows.findIndex(scene => scene.id === id);
      if (index < 0) return null;
      view.sceneId = id;
      if (reveal) setSideTab('plan');
      if (jump) editor.surface?.goToScene?.(index);
      renderScenes();
      hub.rememberSelection?.();
      return rows[index];
    }

    function jumpToScene(index) {
      const rows = scenes();
      const scene = rows[Number(index)];
      if (!scene) return false;
      view.sceneId = scene.id;
      editor.surface?.goToScene?.(Number(index));
      renderScenes();
      return true;
    }

    // ------------------------------------------------------------------
    // New scene, move scene
    // ------------------------------------------------------------------

    function newScene() {
      if (!view.chapter || !editor.surface) return null;
      const id = nextId();
      editor.surface.insertSceneBreak(id);
      view.sceneId = id;
      renderScenes();
      const title = el(ids.sceneTitle);
      if (title && typeof title.focus === 'function') title.focus();
      return sceneById(id);
    }

    async function moveScene(id, direction) {
      if (!view.chapter) return null;
      if (!await flush()) return null;
      const bookId = view.bookId;
      const chapterId = view.chapter.chapter;
      const result = await runCommand({
        action: 'move_scene', book: bookId, chapter: chapterId, scene: id,
        direction: Number(direction), base_version: view.version,
      });
      const moved = result?.moved;
      if (!moved || view.bookId !== bookId || view.chapter?.chapter !== chapterId) return null;
      // The server rewrote the file; adopt its text as the saved copy.
      view.text = moved.markdown;
      view.savedText = moved.markdown;
      view.version = moved.version || view.version;
      view.chapter.scenes = moved.scenes || [];
      view.chapter.updated_at = moved.updated_at || view.chapter.updated_at;
      if (Array.isArray(moved.history)) view.chapter.history = moved.history;
      editor.text = moved.markdown;
      editor.surface?.setText(moved.markdown);
      hub.writeDraft();
      hub.setStatus('saved');
      const rows = scenes();
      const moving = rows.find(scene => scene.id === id) || rows.find(scene => scene.id === view.sceneId);
      view.sceneId = moving ? moving.id : null;
      render();
      if (moving) editor.surface?.goToScene?.(moving.index);
      return moved;
    }

    function sceneControl(field) {
      const name = field.replace(/_([a-z])/g, (_all, letter) => letter.toUpperCase());
      return el(ids[`scene${name[0].toUpperCase()}${name.slice(1)}`]);
    }

    async function loadJourneyPlaces() {
      await loadGazetteer();
      const worldId = view.worldId;
      const result = await api(`/api/worlds/${encodeURIComponent(worldId)}/travel/places`);
      if (worldId !== view.worldId) return;
      if (result.ok) view.historyBranches = result.body.history_branches;
      historyChoices();
      const control = sceneControl('journey_from_id');
      if (!control) return;
      const chosenId = dirtyDetails?.journey_from_id ?? selectedScene()?.journey_from_id ?? '';
      const entries = view.gazetteer?.entries || [];
      const rows = entries.filter(row => row.kind === 'cities');
      control.innerHTML = '<option value="" data-i18n="Preceding place of this viewpoint">Preceding place of this viewpoint</option>'
        + rows.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join('')
        + (chosenId && !rows.some(row => row.id === chosenId) ? `<option value="${escapeHtml(chosenId)}" data-i18n="Previous place unavailable">Previous place unavailable</option>` : '');
      control.value = chosenId;
    }

    function historyChoices() {
      const control = sceneControl('history_branch');
      if (!control) return;
      const selected = dirtyDetails?.history_branch ?? selectedScene()?.history_branch ?? 'canon';
      const rows = [...(view.historyBranches || [{id:'canon',title:t('Canon')}])];
      if (!rows.some(row => row.id === selected)) rows.push({id:selected,title:t('Unavailable history ({branch})', { branch: selected })});
      control.innerHTML = rows.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.title)}</option>`).join('');
      control.value = selected;
    }

    // ------------------------------------------------------------------
    // Scene details
    // ------------------------------------------------------------------

    function detailsFromForm() {
      const details = {};
      for (const field of SCENE_FIELDS) { const control = sceneControl(field); if (control) details[field] = String(control.value || ''); }
      // A typed name that no longer matches the picked entry drops the id.
      details.location_id = details.location === chosen.name ? chosen.id : '';
      return details;
    }

    // ------------------------------------------------------------------
    // Place picker: gazetteer entries by name
    // ------------------------------------------------------------------

    function renderPlaceResults() {
      const list = el(ids.scenePlaceResults);
      if (!list) return;
      if (!placeRows.length) { setHtml(list, ''); list.classList?.add?.('hidden'); return; }
      setHtml(list, placeRows.map(row =>
        `<li><button type="button" role="option" data-place-id="${escapeHtml(row.gazetteerId || '')}" data-place-name="${escapeHtml(row.title)}">${escapeHtml(row.title)}<span>${escapeHtml(row.kindLabel || row.kind || '')}</span></button></li>`).join(''));
      list.classList?.remove?.('hidden');
    }

    async function searchPlaces(query) {
      const needle = String(query || '').trim();
      if (needle.length < 2) { placeRows = []; renderPlaceResults(); return; }
      await Promise.all([loadGazetteer(), loadLinkTargets()]);
      const rows = searchWorld(view.gazetteer, view.linkTargets, needle, '', PLACE_LIMIT).filter(row => row.gazetteerId);
      placeRows = rows.map(row => ({ title: row.title, gazetteerId: row.gazetteerId, kind: row.kind, kindLabel: row.kindLabel || row.label }));
      renderPlaceResults();
    }

    function pickPlace(id, name) {
      const scene = selectedScene();
      if (!scene) return;
      chosen = { sceneId: scene.id, id: String(id || ''), name: String(name || '') };
      const input = el(ids.sceneLocation);
      if (input) input.value = chosen.name;
      placeRows = [];
      renderPlaceResults();
      scheduleDetailsSave();
      scheduleContext();
    }

    // ------------------------------------------------------------------
    // The world beside the scene
    // ------------------------------------------------------------------

    function contextParams() {
      const scene = selectedScene();
      const details = dirtyScene === scene?.id && dirtyDetails ? { ...scene, ...dirtyDetails } : scene;
      if (!scene || !details?.location_id) return null;
      return { location: details.location_id, book: view.bookId, chapter: view.chapter.chapter, scene: scene.id,
        day: details.day ?? '', hour: details.hour ?? '', year: details.year ?? '',
        pov: details.pov || '', mode: details.travel_mode || '', chronology: details.chronology || '',
        profile: details.travel_profile ?? 'balanced', party_size: details.travel_party_size ?? 4,
        season: details.travel_season ?? '',
        history_branch: details.history_branch || 'canon',
        journey_from: details.journey_from_id || '', journey_exception: details.journey_exception || '' };
    }

    function scheduleContext() {
      if (contextTimer) cancel(contextTimer);
      contextTimer = schedule(() => { contextTimer = null; loadContext(); }, CONTEXT_DEBOUNCE_MS);
    }

    async function loadContext() {
      const params = contextParams();
      const key = params ? JSON.stringify(params) : '';
      if (!key) { context = { key: '', data: null, error: '', busy: false }; renderContext(); return null; }
      if (context.key === key && (context.data || context.busy)) return context.data;
      const sequence = ++contextSequence;
      context = { key, data: null, error: '', busy: true };
      renderContext();
      let result;
      try {
        result = await api(manuscriptUrl(view.worldId, '/scene-context', params));
      } catch (error) {
        result = { ok: false, body: { error: error.message } };
      }
      if (sequence !== contextSequence) return null;
      context = result.ok ? { key, data: result.body, error: '', busy: false }
        : { key, data: null, error: result.body?.error || t('The world could not answer.'), busy: false };
      renderContext();
      return context.data;
    }

    function fact(label, value) {
      return value === null || value === undefined || value === '' ? ''
        : `<div class="ms-world-fact"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`;
    }

    /* Where am I: the relief map around the scene's place, the place
       marked, the place the journey came from joined to it, and a small
       whole-world inset with the view's frame. Equirectangular, as the
       book's paths map draws it (manuscript-world.js). */
    const WHERE_SPAN = 240;
    function whereMap(data) {
      const entry = data.entry;
      if (entry?.lat === null || entry?.lat === undefined || entry?.lon === null || entry?.lon === undefined) return '';
      const xy = place => [(Number(place.lon) + 180) / 360 * 1000, (90 - Number(place.lat)) / 180 * 500];
      const [x, y] = xy(entry);
      const from = data.travel?.from?.lat !== undefined && data.travel?.from?.lat !== null ? data.travel.from : null;
      const [fx, fy] = from ? xy(from) : [x, y];
      // The view holds both places when the journey is not too long.
      const span = Math.min(1000, Math.max(WHERE_SPAN, Math.abs(fx - x) * 1.4, Math.abs(fy - y) * 2.8));
      const left = Math.max(0, Math.min(1000 - span, (x + fx) / 2 - span / 2));
      const top = Math.max(0, Math.min(500 - span / 2, (y + fy) / 2 - span / 4));
      const image = `/api/worlds/${encodeURIComponent(view.worldId)}/file/01_relief.png?projection=equirectangular&caption=0`;
      const mark = span / 60;
      // The way as the author drew it, a new stroke where it crosses the map's side.
      const drawn = (data.travel?.drawn?.points || []).map(([lon, lat]) => xy({ lon, lat }));
      const way = drawn.length ? drawn.map(([px, py], index) => `${index && Math.abs(px - drawn[index - 1][0]) < 500 ? 'L' : 'M'}${px.toFixed(1)} ${py.toFixed(1)}`).join('')
        : `M${fx.toFixed(1)} ${fy.toFixed(1)}L${x.toFixed(1)} ${y.toFixed(1)}`;
      const journey = from ? `<path class="ms-where-journey" d="${way}" stroke-width="${(mark / 3).toFixed(2)}" stroke-dasharray="${mark.toFixed(1)} ${(mark / 1.5).toFixed(1)}"/>
        <circle class="ms-where-from" cx="${fx.toFixed(1)}" cy="${fy.toFixed(1)}" r="${(mark * 0.7).toFixed(2)}"><title>${escapeHtml(from.name)}</title></circle>` : '';
      return `<figure class="ms-where" aria-label="Where the scene is" data-i18n-attrs="aria-label">
        <svg viewBox="${left.toFixed(1)} ${top.toFixed(1)} ${span.toFixed(1)} ${(span / 2).toFixed(1)}" preserveAspectRatio="xMidYMid slice" role="img" aria-label="${escapeHtml(entry.name)}">
          <image href="${image}" x="0" y="0" width="1000" height="500" preserveAspectRatio="none"/>
          ${journey}<circle class="ms-where-here" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${mark.toFixed(2)}" stroke-width="${(mark / 3).toFixed(2)}"><title>${escapeHtml(entry.name)}</title></circle>
        </svg>
        <svg class="ms-where-world" viewBox="0 0 1000 500" preserveAspectRatio="none" aria-hidden="true">
          <image href="${image}" x="0" y="0" width="1000" height="500" preserveAspectRatio="none"/>
          <rect class="ms-where-frame" x="${left.toFixed(1)}" y="${top.toFixed(1)}" width="${span.toFixed(1)}" height="${(span / 2).toFixed(1)}"/>
        </svg>
      </figure>`;
    }

    function renderContext() {
      const box = el(ids.sceneWorld);
      if (!box) return;
      const scene = selectedScene();
      if (!scene || !contextParams()) {
        setHtml(box, scene ? '<p class="ms-world-note" data-i18n="Give the scene a place to see its weather and daylight.">Give the scene a place to see its weather and daylight.</p>' : '');
        return;
      }
      if (context.busy) { setHtml(box, '<p class="ms-world-note" data-i18n="Asking the world…">Asking the world…</p>'); return; }
      if (context.error) { setHtml(box, `<p class="ms-world-note is-error">${escapeHtml(context.error)} <button type="button" class="btn btn-ghost btn-sm" data-world-refresh data-i18n="Retry">Retry</button></p>`); return; }
      const data = context.data;
      if (!data) { setHtml(box, ''); return; }
      const parts = [];
      const historyControl = sceneControl('history_branch');
      if (historyControl) {
        const selected = dirtyDetails?.history_branch ?? scene.history_branch ?? 'canon';
        const choices = [...(data.history_branches || [{id:'canon',title:t('Canon')}])];
        if (!choices.some(row => row.id === selected)) choices.push({id:selected,title:t('Unavailable history ({branch})', { branch: selected })});
        historyControl.innerHTML = choices.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.id === 'canon' ? t(row.title) : row.title)}</option>`).join('');
        historyControl.value = selected;
      }
      parts.push(`<div class="ms-world-head"><strong>${escapeHtml(data.entry.name)}</strong><span>${escapeHtml(data.entry.kind_label || '')}</span>
        <span class="ms-world-tools">
          <button type="button" class="btn btn-ghost btn-sm" data-world-open="${escapeHtml(data.entry.id)}" data-i18n="Dossier">Dossier</button>
          ${data.entry.lat !== null && typeof focusMap === 'function' ? `<button type="button" class="btn btn-ghost btn-sm" data-world-map="${escapeHtml(data.entry.id)}" data-i18n="Map">Map</button>` : ''}
          ${data.entry.lat !== null && view.chapter ? `<button type="button" class="btn btn-ghost btn-sm" data-world-figure="${escapeHtml(data.entry.id)}" title="Crop the relief map around this place and place it in the chapter" data-i18n="Insert map" data-i18n-attrs="title">Insert map</button>` : ''}
        </span></div>`);
      parts.push(whereMap(data));
      if (data.date) {
        parts.push(`<div class="ms-world-group"><h5 data-i18n="Date">Date</h5>${fact(t('Day'), data.date.label)}${fact(t('Season here'), data.date.local_season)}${fact(t('Moon'), data.date.moon)}</div>`);
      }
      if (data.history?.year !== null && data.history?.year !== undefined) {
        const h = data.history;
        parts.push(`<div class="ms-world-group" data-scene-history><h5>${escapeHtml(t('History · {branch}', { branch: h.branch_title }))}</h5>${fact(t('Year'), h.year)}${fact(t('State'), h.status)}${fact(t('Settlement'), h.place?.presence)}${fact(t('Borders'), h.politics)}${fact(t('Routes'), h.transport)}<p class="ms-world-note">${escapeHtml(h.note)}</p><p class="ms-world-note">${escapeHtml(h.physical_basis)}</p></div>`);
      }
      if (data.daylight) {
        parts.push(`<div class="ms-world-group"><h5 data-i18n="Daylight">Daylight</h5>${fact(t('Sunrise'), data.daylight.sunrise)}${fact(t('Sunset'), data.daylight.sunset)}${fact(t('Hours of light'), data.daylight.hours)}${fact(t('At this hour'), data.daylight.hour_word)}${fact(t('Note'), data.daylight.note)}</div>`);
      }
      if (data.weather) {
        const next = (data.weather.next || []).map(row => `<li>${escapeHtml(t('Day {day}: {sky}, {water}, {temperature}', { day: row.day, sky: row.sky, water: row.water, temperature: Units.format('temperature-c', row.temperature_c) }))}</li>`).join('');
        parts.push(`<div class="ms-world-group"><h5 data-i18n="Weather">Weather</h5>${fact(t('Sky'), `${data.weather.sky}, ${data.weather.water}`)}${fact(t('Temperature'), Units.format('temperature-c', data.weather.temperature_c))}${fact(t('Wind'), t('{wind} from the {direction}', { wind: data.weather.wind, direction: data.weather.wind_from }))}
          ${(data.weather.storms || []).map(storm => fact(t('Storm'), t('{storm} {km} km away, winds {wind} m/s', { storm: storm.name || storm.kind, km: storm.distance_km, wind: storm.wind }))).join('')}
          ${next ? `<ul class="ms-world-next">${next}</ul>` : ''}${data.weather.source === 'seasons' ? '<p class="ms-world-note" data-i18n="From the four saved seasons, not day by day.">From the four saved seasons, not day by day.</p>' : ''}</div>`);
      }
      if (data.place && (data.place.facts || []).length) {
        parts.push(`<div class="ms-world-group"><h5 data-i18n="The place">The place</h5>${data.place.facts.map(row => fact(row.label, row.value)).join('')}</div>`);
      }
      if (data.people) {
        const facts = data.people.facts || {};
        const lexicon = (data.people.lexicon || []).map(row => `<span class="ms-scene-chip" title="${escapeHtml(row.meaning)}">${escapeHtml(row.form)}</span>`).join('');
        parts.push(`<div class="ms-world-group"><h5 data-i18n="People">People</h5>${fact(t('Realm'), facts.Realm)}${fact(t('Culture'), facts.Culture)}${fact(t('Tongue'), facts.Tongue)}${lexicon ? `<div class="ms-world-lexicon">${lexicon}</div>` : ''}</div>`);
      }
      if (data.journey_note) parts.push(`<p class="ms-world-note">${escapeHtml(data.journey_note)}</p>`);
      if (data.travel) {
        const drawn = data.travel.drawn;
        const assumed = drawn ? deps.assumedLines?.({ drawn }) || [] : [];
        const legs = (data.travel.estimates || []).map(row => t('{label}: {days} days', { label: row.label, days: row.days })).join(' · ');
        // A journey into a later year, each year's leg on its own roads and borders.
        const years = (data.travel.year_legs || []).length > 1
          ? data.travel.year_legs.map(row => t('{label}: {days} days', { label: row.year, days: row.travel_days })).join(' · ') : '';
        parts.push(`<div class="ms-world-group"><h5>${escapeHtml(t('From {place}', { place: data.travel.from.name }))}</h5>${fact(t('Distance'), drawn ? `${Units.format('distance-km', data.travel.distance_km)}, ${t('drawn by hand')}` : t('{km} km to the {bearing}', { km: data.travel.distance_km, bearing: data.travel.bearing }))}${fact(t('Travel'), legs || data.travel.reason)}${fact(t('By year'), years)}${fact(t('Route assumptions'), data.travel.grid_note)}${fact(t('Assumed along your line'), assumed.join(' '))}
          ${data.travel.elapsed_days !== undefined ? fact(t('Days between scenes'), data.travel.elapsed_days) : ''}
          ${data.travel.too_far ? '<p class="ms-world-note is-error" data-i18n="Not enough days pass between the scenes for this journey.">Not enough days pass between the scenes for this journey.</p>' : ''}</div>`);
      }
      if (data.travel?.route && typeof deps.showRoute === 'function') parts.push('<button type="button" class="btn btn-ghost btn-sm" data-world-route data-i18n="Show the route">Show the route</button>');
      parts.push('<button type="button" class="btn btn-ghost btn-sm" data-world-refresh data-i18n="Refresh context">Refresh context</button>');
      if ((data.prose || []).length) {
        parts.push(`<div class="ms-world-group"><h5 data-i18n="Insert as prose">Insert as prose</h5><ul class="ms-world-prose">${data.prose.map((line, index) =>
          `<li><span>${escapeHtml(line)}</span><button type="button" class="btn btn-ghost btn-sm" data-world-insert="${index}" title="Insert this sentence at the cursor" data-i18n="Insert" data-i18n-attrs="title">Insert</button></li>`).join('')}</ul></div>`);
      }
      setHtml(box, parts.join(''));
    }

    async function insertSceneMap(entryId, control = null) {
      if (!view.chapter) return null;
      let result;
      try {
        result = await trackWork(() => api(manuscriptUrl(view.worldId, '/scene-map', { location: entryId, km: 400 })), {
          control, notice: { title: t('Still cropping the map'),
                             detail: t('The map around this place is being drawn and saved into the world.') },
        });
      } catch (error) {
        result = { ok: false, body: { error: error.message } };
      }
      if (!result.ok) {
        announceInteraction('failed', t('Map not made'), result.body?.error || t('The map could not be cropped.'));
        return null;
      }
      hub.insertFigure?.(result.body.path, result.body.caption);
      announceInteraction('completed', t('Map placed'), t('{caption} is in the chapter and saved under {path}.', { caption: result.body.caption, path: result.body.path }));
      return result.body;
    }

    /* A figure for the whole chapter: its journey from place to place, its
       days on the world's year, or its weather scene by scene. Drawn from the
       scenes' own Place and Day. */
    async function insertChapterFigure(kind) {
      if (!view.chapter) return null;
      // Each figure's own sentences, so every language words them whole.
      const words = {
        journey: { still: t('Still drawing the journey figure'), failed: t('Journey figure not made'), placed: t('Journey figure placed') },
        calendar: { still: t('Still drawing the calendar strip'), failed: t('Calendar strip not made'), placed: t('Calendar strip placed') },
        weather: { still: t('Still drawing the weather table'), failed: t('Weather table not made'), placed: t('Weather table placed') },
      }[kind] || { still: t('Still drawing the figure'), failed: t('Figure not made'), placed: t('Figure placed') };
      // The scenes' Place and Day may still be waiting to save.
      await flushSceneDetails();
      if (!await hub.flush?.()) return null;
      let result;
      try {
        result = await trackWork(() => api(manuscriptUrl(view.worldId, '/chapter-figure',
          { kind, book: view.bookId, chapter: view.chapter.chapter })), {
          control: el({ journey: ids.journeyFigure, calendar: ids.calendarFigure, weather: ids.weatherFigure }[kind]),
          working: t('Drawing…'),
          notice: { title: words.still,
                    detail: t('The figure is drawn from the scenes\' places and days and saved into the world.') },
        });
      } catch (error) {
        result = { ok: false, body: { error: error.message } };
      }
      if (!result.ok) {
        announceInteraction('failed', words.failed, result.body?.error || t('The figure could not be drawn.'));
        return null;
      }
      hub.insertFigure?.(result.body.path, result.body.caption);
      announceInteraction('completed', words.placed, t('{caption}. Saved under {path}.', { caption: result.body.caption, path: result.body.path }));
      return result.body;
    }

    function scheduleDetailsSave() {
      const scene = selectedScene();
      if (!scene) return;
      dirtyScene = scene.id;
      dirtyDetails = detailsFromForm();
      view.sceneStatus = t('Unsaved scene details');
      renderSceneStatus();
      if (detailsTimer) cancel(detailsTimer);
      detailsTimer = schedule(() => {
        detailsTimer = null;
        saveSceneDetails();
      }, DETAILS_DEBOUNCE_MS);
    }

    async function saveSceneDetails() {
      if (!view.chapter || !dirtyScene) return null;
      if (detailsPromise) return detailsPromise;
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      const sceneId = dirtyScene;
      const details = dirtyDetails;
      const bookId = view.bookId;
      const chapterId = view.chapter.chapter;
      view.sceneStatus = t('Saving scene…');
      renderSceneStatus();
      detailsPromise = (async () => {
        const result = await runCommand({ action: 'set_scene', book: bookId, chapter: chapterId, scene: sceneId, details });
        const stillOpen = view.chapter && view.bookId === bookId && view.chapter.chapter === chapterId;
        if (!result) {
          // Refused (a day past the world's year): asked again only once the
          // author changes something, not on a loop of identical requests.
          refusedDetails = JSON.stringify(details);
          if (stillOpen) { view.sceneStatus = t('Scene not saved'); renderSceneStatus(); }
          return null;
        }
        if (stillOpen) {
          const row = (result.book?.chapters || []).find(item => item.file === chapterId);
          if (row) view.chapter.scenes = row.scenes || [];
          if (dirtyScene === sceneId && JSON.stringify(dirtyDetails) === JSON.stringify(details)) {
            dirtyScene = null;
            dirtyDetails = null;
            view.sceneStatus = t('Scene saved');
          }
          editor.surface?.refreshScenes?.();
          renderScenes();
          renderChapters();
          scheduleContext();
        }
        return result;
      })();
      try {
        return await detailsPromise;
      } finally {
        detailsPromise = null;
        if (dirtyScene && !detailsTimer && JSON.stringify(dirtyDetails) !== refusedDetails) {
          detailsTimer = schedule(() => { detailsTimer = null; saveSceneDetails(); }, 0);
        }
      }
    }

    async function flushSceneDetails() {
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      if (detailsPromise) await detailsPromise;
      if (dirtyScene) await saveSceneDetails();
      return !dirtyScene;
    }

    function cancelSceneDetails() {
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      if (contextTimer) { cancel(contextTimer); contextTimer = null; }
      dirtyScene = null;
      dirtyDetails = null;
      view.sceneId = null;
      view.sceneStatus = '';
      chosen = { sceneId: null, id: '', name: '' };
      context = { key: '', data: null, error: '', busy: false };
      placeRows = [];
    }

    // ------------------------------------------------------------------
    // Rendering: the Chapter panel list and form, the status position
    // ------------------------------------------------------------------

    function chip(label, value) {
      return value ? `<span class="ms-scene-chip" title="${escapeHtml(label)}">${escapeHtml(value)}</span>` : '';
    }

    // Born and died years from the character pages, for the ages beside a
    // scene's people (world/manuscript/links.py lifelines). Read once a
    // world, and again when the gazetteer is: a new character page reloads it.
    let lifelines = { key: null, people: null };
    function loadLifelines() {
      const worldId = view.worldId;
      const key = worldId ? [worldId, view.gazetteer] : null;
      if (!key || (lifelines.key && lifelines.key[0] === key[0] && lifelines.key[1] === key[1])) return;
      lifelines = { key, people: null };
      Promise.resolve(api(manuscriptUrl(worldId, '/lifelines'))).then(result => {
        if (lifelines.key !== key) return;
        const people = new Map();
        for (const person of (result?.ok && result.body?.people) || []) {
          for (const name of [person.id, person.name, ...(person.aliases || [])]) {
            const folded = String(name || '').trim().toLocaleLowerCase();
            if (folded && !people.has(folded)) people.set(folded, person);
          }
        }
        lifelines.people = people;
        if (people.size) renderScenes();
      }).catch(() => {});
    }

    /* "Mira, aged 34 · Tomas, aged 12": each of the scene's people whose
       page gives a birth year, at the scene's Year. Nobody past their death. */
    function sceneAges(scene) {
      loadLifelines();
      const year = Number(scene?.year);
      if (!lifelines.people?.size || scene?.year === null || scene?.year === undefined || scene?.year === '' || !Number.isFinite(year)) return '';
      const names = [...new Set([scene.pov, ...(scene.characters || [])].map(name => String(name || '').trim()).filter(Boolean))];
      return names.map(name => {
        const person = lifelines.people.get(name.toLocaleLowerCase());
        const at = Math.floor(year);
        if (!person || !Number.isInteger(person.born) || at < person.born || (Number.isInteger(person.died) && at > person.died)) return '';
        return t('{name}, aged {age}', { name, age: at - person.born });
      }).filter(Boolean).join(' · ');
    }

    function renderSceneStatus() {
      const status = el(ids.sceneSave);
      if (status) status.textContent = view.sceneStatus || '';
    }

    function renderPosition() {
      const position = el(ids.scenePosition);
      if (!position) return;
      const rows = scenes();
      if (!view.chapter || rows.length < 2) { position.textContent = ''; return; }
      const index = rows.findIndex(scene => scene.id === view.sceneId);
      position.textContent = index >= 0 ? t('Scene {number} of {count}', { number: index + 1, count: rows.length })
        : t('{count} scenes', { count: rows.length });
    }

    function renderScenes() {
      const list = el(ids.scenesList);
      const rows = scenes();
      const selected = selectedScene();
      if (selected && view.sceneId !== selected.id) view.sceneId = selected.id;
      if (list) {
        setHtml(list, rows.length ? rows.map((scene, index) =>
          `<li class="ms-scene-row${scene.id === view.sceneId ? ' active' : ''}">
            <button type="button" class="manuscript-scene" data-scene-jump="${index}" aria-current="${scene.id === view.sceneId ? 'true' : 'false'}">
              <strong>${escapeHtml(sceneLabel(scene, index))}</strong>
              <span>${escapeHtml(formatWords(scene.words))}${scene.pov ? ` · ${escapeHtml(scene.pov)}` : ''}${scene.location ? ` · ${escapeHtml(scene.location)}` : ''}</span>
              ${sceneAges(scene) ? `<span class="ms-scene-ages">${escapeHtml(sceneAges(scene))}</span>` : ''}
            </button>
            <span class="ms-scene-tools">
              <button type="button" class="btn btn-ghost btn-sm" data-scene-move="-1" data-scene-id="${escapeHtml(scene.id)}" title="Move this scene up"${index === 0 ? ' disabled' : ''} data-i18n-attrs="title">▲</button>
              <button type="button" class="btn btn-ghost btn-sm" data-scene-move="1" data-scene-id="${escapeHtml(scene.id)}" title="Move this scene down"${index === rows.length - 1 ? ' disabled' : ''} data-i18n-attrs="title">▼</button>
            </span>
          </li>`).join('')
          : '<li class="manuscript-scene-empty" data-i18n="One scene so far.">One scene so far.</li>');
      }
      const form = el(ids.sceneForm);
      if (form) form.classList?.toggle?.('hidden', !selected);
      const heading = el(ids.sceneHeading);
      if (heading) heading.textContent = selected ? `${sceneLabel(selected, selected.index)} · ${formatWords(selected.words)}` : t('Scene');
      const chronicle = el('manuscript-scene-chronicle');
      if (chronicle) chronicle.hidden = !selected?.chronicle_event_id;
      if (selected && dirtyScene !== selected.id) {
        historyChoices();
        for (const field of SCENE_FIELDS) {
          const control = sceneControl(field);
          const supplied = selected[field] ?? JOURNEY_DEFAULTS[field] ?? '';
          const value = Array.isArray(supplied) ? supplied.join(', ') : supplied;
          if (control && String(control.value ?? '') !== String(value)) control.value = value;
        }
        if (chosen.sceneId !== selected.id) {
          chosen = { sceneId: selected.id, id: selected.location_id || '', name: selected.location_id ? (selected.location || '') : '' };
          placeRows = [];
          renderPlaceResults();
          loadJourneyPlaces();
          scheduleContext();
        }
      }
      renderContext();
      hub.renderScenePlanning?.(selected);
      Text.applySceneCalendar?.(sceneControl('day'), sceneControl('hour'), view.manuscript?.calendar);
      for (const field of SCENE_FIELDS) {
        const control = sceneControl(field);
        if (control) control.disabled = !selected;
      }
      renderSceneTags(selected);
      const add = el(ids.newScene);
      if (add) add.disabled = !view.chapter;
      for (const id of [ids.journeyFigure, ids.calendarFigure]) {
        const button = el(id);
        if (button) button.disabled = !view.chapter;
      }
      renderSceneStatus();
      renderPosition();
    }

    /* The scene's author tags (world/author_tags.py): the same tag store
       every other named thing uses, keyed by the scene's own id. Loaded the
       first time a scene is selected; saving is immediate, as a toggled
       checkbox is on any other page. */
    let tagsAsked = '';
    function renderSceneTags(selected) {
      const host = el('manuscript-scene-tags');
      if (!host) return;
      const clear = () => { if (typeof host.replaceChildren === 'function') host.replaceChildren(); else host.innerHTML = ''; };
      if (!selected || !view.bookId || !view.chapter) { clear(); return; }
      const target = `scene:${view.bookId}:${view.chapter.chapter}:${selected.id}`;
      const domain = deps.authorTags?.();
      const picker = globalThis.AtlasAuthorTags?.picker;
      if (!domain || !picker) {
        if (tagsAsked === target) return;
        tagsAsked = target;
        host.textContent = t('Reading the tags…');
        Promise.resolve(deps.ensureTags?.()).catch(() => {}).then(() => {
          // A harness without the tags script leaves the panel empty rather
          // than asking for it again and again.
          if (!globalThis.AtlasAuthorTags?.picker) { host.textContent = ''; return; }
          tagsAsked = '';
          // Only the picker is drawn again: a whole render here rebuilt
          // every panel, closing the folds the author had open and taking
          // focus from where Review had just put it.
          if (view.sceneId === selected.id) renderSceneTags(selected);
        });
        return;
      }
      const tags = domain.current();
      const chosen = tags.filter(tag => (tag.uses || []).some(use => use.open?.type === 'chapter'
        && (!use.open.ring_id || use.open.ring_id === domain.cached()?.activeRingId)
        && use.open.book === view.bookId && use.open.chapter === view.chapter.chapter
        && use.open.scene === selected.id)).map(tag => tag.name);
      const control = picker(deps.document, {
        tags, selected: chosen,
        onOpenTags: () => deps.openTag?.(''),
        onChange: async names => {
          const ids = names.map(name => (tags.find(tag => String(tag.name).toLowerCase() === String(name).toLowerCase()) || {}).id)
            .filter(Boolean);
          try { await domain.assign(target, ids); }
          catch (error) { announceInteraction('failed', t('Tags not saved.'), error.message || ''); }
        },
      });
      if (typeof host.replaceChildren === 'function') host.replaceChildren(control.element);
      else host.innerHTML = '';
    }

    /* Scene rows under a chapter in the binder: live for the open chapter,
       from the manifest summary for the rest. A long book lists only the
       open chapter's scenes: forty chapters of three scenes each made a
       list of 160 rows to scroll past to reach a chapter. */
    function chapterScenesHtml(row, active) {
      const rows = active ? scenes() : (Array.isArray(row.scenes) ? row.scenes : []);
      if (!active && (rows.length < 2 || (currentBook()?.chapters?.length || 0) > BINDER_SCENES_MAX_CHAPTERS)) return '';
      if (!rows.length) return '';
      return `<ol class="manuscript-chapter-scenes">${rows.map((scene, index) =>
        `<li><button type="button" class="manuscript-chapter-scene${active && scene.id === view.sceneId ? ' active' : ''}" data-scene-jump="${index}" data-scene-chapter="${escapeHtml(row.file)}">${escapeHtml(sceneLabel(scene, index))} <span>${escapeHtml(formatWords(scene.words))}</span></button></li>`).join('')}</ol>`;
    }

    // ------------------------------------------------------------------
    // Outline view
    // ------------------------------------------------------------------

    function renderOutlineState() {
      const box = el(ids.outline);
      const toggle = el(ids.outlineToggle);
      if (box) box.classList?.toggle?.('hidden', !view.outlineOpen);
      if (box?.dataset) box.dataset.outlineMode = view.outlineMode;
      for (const mode of ['chapters', 'plotlines', 'timeline', 'corkboard', 'threads', 'ratings', 'arcs']) {
        el(ids[`outline${mode[0].toUpperCase()}${mode.slice(1)}`])?.setAttribute?.('aria-pressed', String(view.outlineMode === mode));
      }
      const filters = el(ids.plotlineFilters);
      if (filters) filters.hidden = view.outlineMode !== 'plotlines';
      hub.renderOutlineFilters?.();
      el(ids.main)?.classList?.toggle?.('ms-outline-open', view.outlineOpen);
      el('manuscript-layout')?.classList?.toggle?.('ms-outline-open', view.outlineOpen);
      if (toggle) {
        toggle.setAttribute?.('aria-pressed', view.outlineOpen ? 'true' : 'false');
        toggle.classList?.toggle?.('active', view.outlineOpen);
        toggle.disabled = !currentBook();
      }
      renderReadState();
    }

    function renderOutline() {
      if (view.outlineMode === 'plotlines') { hub.renderPlotlines?.(); return; }
      if (view.outlineMode === 'timeline') { hub.renderTimeline?.(); return; }
      if (view.outlineMode === 'corkboard') { hub.renderCorkboard?.(); return; }
      if (view.outlineMode === 'threads') { hub.renderThreads?.(); return; }
      if (view.outlineMode === 'ratings') { hub.renderRatings?.(); return; }
      if (view.outlineMode === 'arcs') { hub.renderArcs?.(); return; }
      const body = el(ids.outlineBody);
      const info = el(ids.outlineInfo);
      const book = currentBook();
      if (!body) return;
      if (!book) { body.innerHTML = '<p class="ms-insights-empty" data-i18n="Open a book to outline it.">Open a book to outline it.</p>'; return; }
      let sceneCount = 0;
      let shownCount = 0;
      // The Outline's filter or saved collection (manuscript-planning.js):
      // a chapter with no scene left to show is left out while it is on.
      const filtered = Boolean(hub.outlineFiltering?.());
      const parts = bookParts(book.chapters, t);
      const cards = book.chapters.map((row, chapterIndex) => {
        // A Part's divider stands above the chapter that opens it, even
        // when a filter leaves that chapter out.
        const divider = parts[chapterIndex]
          ? `<h3 class="ms-outline-part" data-outline-part="${escapeHtml(row.file)}">${escapeHtml(partLine(parts[chapterIndex]))}</h3>` : '';
        const active = view.chapter?.chapter === row.file;
        const all = (active ? scenes() : (Array.isArray(row.scenes) ? row.scenes : []))
          .map((scene, index) => ({ scene, index }));
        sceneCount += all.length;
        const kept = filtered ? all.filter(({ scene }) => hub.outlineMatches(scene, row)) : all;
        shownCount += kept.length;
        if (filtered && !kept.length) return divider;
        const words = active ? Text.wordCount(view.text) : row.words;
        // A card's summary is written on the card itself, as on an index
        // card; the button above it still opens the scene.
        const sceneCards = kept.map(({ scene, index }) => `
          <li class="ms-outline-scene${active && scene.id === view.sceneId ? ' active' : ''}" data-outline-card="${escapeHtml(scene.id)}" data-outline-file="${escapeHtml(row.file)}" data-colour="${escapeHtml(hub.colourOf?.(scene.colour) || '')}">
            <button type="button" class="ms-outline-scene-open" data-outline-chapter="${escapeHtml(row.file)}" data-outline-scene="${index}" draggable="true" title="Open the scene, or drag the card to move it (Alt and an arrow key move it too)" aria-keyshortcuts="Alt+ArrowLeft Alt+ArrowRight" data-i18n-attrs="title">
              <strong>${escapeHtml(sceneLabel(scene, index))}</strong>
              <span class="ms-outline-meta">${chip(t('Point of view'), scene.pov)}${chip(t('Place'), scene.location)}${chip(t('When'), scene.when)}${chip(t('Ages'), sceneAges(scene))}${hub.sceneFieldChips?.(scene) || ''}<span class="ms-scene-chip ms-scene-words">${escapeHtml(formatWords(scene.words))}</span></span>
            </button>
            <textarea class="ms-outline-note" rows="3" maxlength="4000" data-outline-summary="${escapeHtml(scene.id)}" data-outline-file="${escapeHtml(row.file)}" aria-label="Summary" placeholder="What happens, in a line or two" data-i18n-attrs="aria-label placeholder">${escapeHtml(scene.summary || '')}</textarea>
          </li>`).join('');
        return `${divider}<section class="ms-outline-chapter${active ? ' active' : ''}" data-outline-section="${escapeHtml(row.file)}" data-colour="${escapeHtml(hub.colourOf?.(row.colour) || '')}">
          <header>
            <button type="button" class="ms-outline-chapter-open" data-outline-chapter="${escapeHtml(row.file)}" draggable="true" title="Open the chapter, or drag it to move it (Alt and an arrow key move it too)" aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown" data-i18n-attrs="title">
              <span class="manuscript-chapter-index">${chapterIndex + 1}</span>
              <strong>${escapeHtml(row.title)}</strong>
            </button>
            <span class="ms-outline-chapter-meta" data-status="${escapeHtml(row.status)}">${escapeHtml(t(STATUS_LABELS[row.status] || row.status || ''))} · ${escapeHtml(formatWords(words))}${row.pov ? ` · ${escapeHtml(row.pov)}` : ''}</span>
          </header>
          <textarea class="ms-outline-note ms-outline-synopsis" rows="2" maxlength="4000" data-outline-synopsis="${escapeHtml(row.file)}" aria-label="Synopsis" placeholder="What changes in this chapter?" data-i18n-attrs="aria-label placeholder">${escapeHtml(row.synopsis || '')}</textarea>
          <ol class="ms-outline-scenes">${sceneCards || '<li class="ms-outline-empty" data-i18n="No text yet.">No text yet.</li>'}</ol>
        </section>`;
      });
      body.innerHTML = cards.join('') || (filtered
        ? '<p class="ms-insights-empty" data-i18n="No scenes match this filter.">No scenes match this filter.</p>'
        : '<p class="ms-insights-empty" data-i18n="No chapters yet.">No chapters yet.</p>');
      if (info) {
        const chapters = book.chapters.length === 1 ? t('1 chapter') : t('{count} chapters', { count: book.chapters.length });
        const shown = filtered ? t('{shown} of {count} scenes', { shown: shownCount, count: sceneCount })
          : (sceneCount === 1 ? t('1 scene') : t('{count} scenes', { count: sceneCount }));
        info.textContent = `${book.title} · ${chapters} · ${shown}`;
      }
    }

    async function setOutlineOpen(flag) {
      if (flag && !await flush()) return false;
      if (flag && view.reading) await hub.setReading(false);
      if (flag && view.insightsOpen) await hub.setInsightsOpen(false);
      if (flag && view.diffOpen) { view.diffOpen = false; hub.renderDiffState?.(); }
      view.outlineOpen = Boolean(flag);
      renderOutlineState();
      if (view.outlineOpen) renderOutline();
      return true;
    }

    async function setOutlineMode(mode) {
      if (!['chapters', 'plotlines', 'timeline', 'corkboard', 'threads', 'ratings', 'arcs'].includes(mode) || !await flush()) return false;
      view.outlineMode = mode;
      return setOutlineOpen(true);
    }

    /* A card's summary or synopsis saves when the author leaves it. The
       open chapter adopts the saved details, so the Plan tab shows the same
       words without waiting for a reload. */
    async function saveOutlineNote(field) {
      const bookId = view.bookId;
      const value = String(field?.value ?? '');
      if (!bookId || field?.dataset?.savedValue === value) return null;
      const sceneId = field.dataset.outlineSummary;
      const file = sceneId ? field.dataset.outlineFile : field.dataset.outlineSynopsis;
      if (!file) return null;
      const result = await runCommand(sceneId
        ? { action: 'set_scene', book: bookId, chapter: file, scene: sceneId, details: { summary: value } }
        : { action: 'set_details', book: bookId, chapter: file, details: { synopsis: value } });
      if (!result) return null;
      field.dataset.savedValue = value;
      if (view.chapter?.chapter === file && view.bookId === bookId) {
        const row = (result.book?.chapters || []).find(item => item.file === file);
        if (row) {
          view.chapter.scenes = row.scenes || view.chapter.scenes;
          if (!sceneId) view.chapter.synopsis = row.synopsis;
        }
        renderScenes();
        hub.renderPlan?.();
      }
      return result;
    }

    /* A story structure's beats become empty outline chapters at the end of
       the book, each with a synopsis of what the beat asks (Plottr's and
       World Anvil's beat sheets). Asked first, since it adds chapters. */
    async function addStructure(structure) {
      const book = currentBook();
      if (!book || !structure) return null;
      el('manuscript-structure-menu')?.removeAttribute?.('open');
      const confirmed = await deps.requestConfirmation?.({
        eyebrow: t('Add a structure'),
        title: t('Add these beats as outline chapters?'),
        description: t('Each beat becomes an empty chapter at the end of the book, in the Outline status, with a synopsis saying what it asks of the story. Rename, move or delete them freely.'),
        confirmLabel: t('Add chapters'),
      });
      if (!confirmed || !await flush()) return null;
      const result = await runCommand({ action: 'add_structure', book: book.id, structure });
      if (result && view.outlineOpen) renderOutline();
      return result;
    }

    // ------------------------------------------------------------------
    // Dragging on the Outline
    // ------------------------------------------------------------------

    /* A chapter's header drags the chapter; a card's head drags the scene,
       to another place in its chapter or into another chapter. Their own
       drag types, never text/plain, so nothing lands in the prose. */
    const OUTLINE_CHAPTER_TYPE = 'application/x-cartovox-outline-chapter';
    const OUTLINE_SCENE_TYPE = 'application/x-cartovox-outline-scene';
    let carried = null;

    function clearOutlineDrop() {
      const body = el(ids.outlineBody);
      body?.querySelectorAll?.('[data-outline-drop]').forEach(node => { delete node.dataset.outlineDrop; });
      body?.querySelectorAll?.('.is-dragging').forEach(node => node.classList.remove('is-dragging'));
    }

    /* Where a drop would land: before or after a scene card (by the side of
       the card the pointer is on, the cards running in rows), at the end of
       a chapter for a scene dropped on the chapter itself, or before or
       after a chapter for a chapter. */
    function outlineDropAt(event) {
      if (!carried) return null;
      const section = event?.target?.closest?.('[data-outline-section]');
      if (!section) return null;
      if (carried.kind === 'chapter') {
        const box = section.getBoundingClientRect?.();
        const place = box && event.clientY > box.top + box.height / 2 ? 'after' : 'before';
        return { node: section, place, file: section.dataset.outlineSection };
      }
      const card = event.target.closest('[data-outline-card]');
      if (card) {
        const box = card.getBoundingClientRect?.();
        const place = box && event.clientX > box.left + box.width / 2 ? 'after' : 'before';
        return { node: card, place, file: card.dataset.outlineFile, scene: card.dataset.outlineCard };
      }
      return { node: section, place: 'end', file: section.dataset.outlineSection };
    }

    function onOutlineDragStart(event) {
      const handle = event?.target?.closest?.('[draggable="true"]');
      if (!handle || !event.dataTransfer) return;
      const card = handle.closest('[data-outline-card]');
      carried = card
        ? { kind: 'scene', file: card.dataset.outlineFile, scene: card.dataset.outlineCard }
        : { kind: 'chapter', file: handle.dataset.outlineChapter };
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData(card ? OUTLINE_SCENE_TYPE : OUTLINE_CHAPTER_TYPE, carried.scene || carried.file);
      (card || handle.closest('[data-outline-section]'))?.classList.add('is-dragging');
    }

    function onOutlineDragOver(event) {
      const drop = outlineDropAt(event);
      if (!drop) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
      if (drop.node.dataset.outlineDrop === drop.place) return;
      el(ids.outlineBody)?.querySelectorAll?.('[data-outline-drop]').forEach(node => {
        if (node !== drop.node) delete node.dataset.outlineDrop;
      });
      drop.node.dataset.outlineDrop = drop.place;
    }

    /* The scene id a scene dropped `place` of `target` goes before in
       `file` ('' for the chapter's end), or null when it would not move. */
    function sceneDropBefore(file, target, place, moving) {
      const row = currentBook()?.chapters?.find(item => item.file === file);
      const rows = view.chapter?.chapter === file ? scenes() : (Array.isArray(row?.scenes) ? row.scenes : []);
      const at = rows.findIndex(scene => scene.id === target);
      const before = place === 'before' ? target : (rows[at + 1]?.id || '');
      if (file === moving.file && (target === moving.scene || before === moving.scene)) return null;
      return before;
    }

    async function onOutlineDrop(event) {
      const drop = outlineDropAt(event);
      const moving = carried;
      clearOutlineDrop();
      carried = null;
      if (!drop || !moving) return null;
      event.preventDefault();
      if (moving.kind === 'chapter') {
        const result = await hub.moveChapterTo?.(moving.file, drop.file, drop.place);
        if (result && view.outlineOpen) renderOutline();
        return result;
      }
      const before = drop.scene ? sceneDropBefore(drop.file, drop.scene, drop.place, moving) : '';
      if (before === null) return null;
      return placeScene(moving.file, moving.scene, drop.file, before);
    }

    /* The keyboard's drag and drop: Alt and an arrow key moves the focused
       chapter, or scene card, one place earlier or later. A scene at either
       end of its chapter steps into the chapter beside it. Focus stays on
       what moved. */
    const OUTLINE_STEPS = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 };

    function chapterScenesOf(file) {
      const row = currentBook()?.chapters?.find(item => item.file === file);
      return view.chapter?.chapter === file ? scenes() : (Array.isArray(row?.scenes) ? row.scenes : []);
    }

    const cssEscape = value => globalThis.CSS?.escape?.(value) ?? String(value).replace(/["\\]/g, '\\$&');

    function refocusOutline(selector) {
      el(ids.outlineBody)?.querySelector?.(selector)?.focus?.();
    }

    async function onOutlineKey(event) {
      const step = OUTLINE_STEPS[event.key];
      if (!step || !event.altKey || event.ctrlKey || event.metaKey) return;
      const handle = event.target?.closest?.('[draggable="true"]');
      const chapters = currentBook()?.chapters || [];
      if (!handle || !chapters.length) return;
      event.preventDefault();
      const card = handle.closest('[data-outline-card]');
      if (!card) {
        const file = handle.dataset.outlineChapter;
        const at = chapters.findIndex(row => row.file === file);
        const target = chapters[at + step];
        if (!target) return;
        const result = await hub.moveChapterTo?.(file, target.file, step < 0 ? 'before' : 'after');
        if (result && view.outlineOpen) renderOutline();
        refocusOutline(`.ms-outline-chapter-open[data-outline-chapter="${cssEscape(file)}"]`);
        return;
      }
      const file = card.dataset.outlineFile, sceneId = card.dataset.outlineCard;
      const rows = chapterScenesOf(file);
      const at = rows.findIndex(scene => scene.id === sceneId);
      let toFile = file, before = null;
      if (step < 0 && at > 0) before = rows[at - 1].id;
      else if (step > 0 && at < rows.length - 1) before = rows[at + 2]?.id || '';
      else {
        // Over the chapter's edge: to the end of the one before, or the
        // start of the one after.
        const next = chapters[chapters.findIndex(row => row.file === file) + step];
        if (!next) return;
        toFile = next.file;
        before = step < 0 ? '' : (chapterScenesOf(next.file)[0]?.id || '');
      }
      const placed = await placeScene(file, sceneId, toFile, before);
      if (placed) refocusOutline(`[data-outline-card="${cssEscape(sceneId)}"] .ms-outline-scene-open`);
    }

    /* Move a scene before another (or to the end of a chapter), in its own
       chapter or another. The open chapter is saved first and the server's
       rewrite adopted as its saved copy, as for the scene arrows. */
    async function placeScene(file, sceneId, toFile, before = '') {
      const bookId = view.bookId;
      if (!bookId || !file || !sceneId || !await flush()) return null;
      const versions = {};
      if (view.chapter?.chapter) versions[view.chapter.chapter] = view.version;
      const result = await runCommand({
        action: 'place_scene', book: bookId, chapter: file, scene: sceneId,
        to_chapter: toFile || file, before, versions,
      });
      const placed = result?.placed;
      if (!placed || view.bookId !== bookId) return null;
      const open = placed.chapters.find(row => row.chapter === view.chapter?.chapter);
      if (open) {
        view.text = open.markdown;
        view.savedText = open.markdown;
        view.version = open.version || view.version;
        view.chapter.scenes = open.scenes || [];
        view.chapter.updated_at = open.updated_at || view.chapter.updated_at;
        if (Array.isArray(open.history)) view.chapter.history = open.history;
        editor.text = open.markdown;
        editor.surface?.setText(open.markdown);
        hub.writeDraft();
        hub.setStatus('saved');
      }
      render();
      if (view.outlineOpen) renderOutline();
      announceInteraction?.('completed', t('Scene moved'), t('Now in {chapter}.', { chapter: currentBook()?.chapters?.find(row => row.file === placed.to_chapter)?.title || placed.to_chapter }));
      return placed;
    }

    async function openOutlineTarget(file, sceneIndex, noteId = '') {
      const bookId = view.bookId;
      if (!bookId || !file) return;
      await setOutlineOpen(false);
      if (view.chapter?.chapter !== file) {
        const opened = await openChapter(bookId, file);
        if (!opened) return;
      }
      if (sceneIndex !== undefined && sceneIndex !== null && sceneIndex !== '') jumpToScene(Number(sceneIndex));
      // A thread's mark (the Threads lane) selects its words.
      if (noteId) editor.surface?.selectNote?.(noteId);
    }

    // ------------------------------------------------------------------
    // Wiring
    // ------------------------------------------------------------------

    function bind() {
      const travelMode = sceneControl('travel_mode');
      if (travelMode) travelMode.innerHTML = '<option value="" data-i18n="Choose a mode to measure it">Choose a mode to measure it</option>'
        + Text.SCENE_TRAVEL_OPTIONS;
      listen(el(ids.newScene), 'click', () => { newScene(); });
      listen(el('manuscript-scene-chronicle-open'), 'click', async () => {
        const selected = selectedScene();
        if (!selected?.chronicle_event_id || !await flush()) return;
        try { await deps.openChronicleEvent?.(selected.chronicle_event_id, selected.chronicle_event_branch || selected.history_branch || 'canon'); }
        catch (error) { announceInteraction('unavailable', t('Chronicle event unavailable'), error.message); }
      });
      listen(el('manuscript-scene-chronicle-unlink'), 'click', async () => {
        const selected = selectedScene();
        if (!selected?.chronicle_event_id || !await flush()) return;
        dirtyScene = selected.id;
        dirtyDetails = {chronicle_event_id: ''};
        await saveSceneDetails();
      });
      listen(el(ids.journeyFigure), 'click', () => { insertChapterFigure('journey'); });
      listen(el(ids.calendarFigure), 'click', () => { insertChapterFigure('calendar'); });
      listen(el(ids.weatherFigure), 'click', () => { insertChapterFigure('weather'); });
      listen(el(ids.scenesList), 'click', event => {
        const move = event?.target?.closest?.('[data-scene-move]');
        if (move && !move.disabled) { moveScene(move.dataset.sceneId, Number(move.dataset.sceneMove)); return; }
        const jump = event?.target?.closest?.('[data-scene-jump]');
        if (jump) jumpToScene(Number(jump.dataset.sceneJump));
      });
      for (const field of SCENE_FIELDS) {
        listen(sceneControl(field), 'input', () => {
          scheduleDetailsSave();
          if (['day', 'hour', 'year', 'history_branch', 'pov', 'travel_mode', 'travel_profile', 'travel_party_size', 'travel_season', 'chronology', 'journey_from_id', 'journey_exception'].includes(field)) scheduleContext();
        });
      }
      listen(el(ids.sceneLocation), 'input', event => { searchPlaces(event?.target?.value); });
      listen(el(ids.sceneLocation), 'blur', () => { schedule(() => { placeRows = []; renderPlaceResults(); }, 200); });
      listen(el(ids.scenePlaceResults), 'mousedown', event => {
        const button = event?.target?.closest?.('[data-place-id]');
        if (!button) return;
        event.preventDefault?.();
        pickPlace(button.dataset.placeId, button.dataset.placeName);
      });
      listen(el(ids.sceneWorld), 'click', async event => {
        if (event?.target?.closest?.('[data-world-refresh]')) { context.key = ''; await loadContext(); return; }
        if (event?.target?.closest?.('[data-world-route]')) {
          if (!await flush()) return;
          await loadContext();
          if (context.data?.travel?.route && typeof deps.showRoute === 'function') await deps.showRoute(context.data.travel.route);
          return;
        }
        const open = event?.target?.closest?.('[data-world-open]');
        if (open) { hub.openGazetteerEntry?.(open.dataset.worldOpen, { reveal: true }); return; }
        const map = event?.target?.closest?.('[data-world-map]');
        if (map && context.data?.entry && typeof focusMap === 'function') { focusMap(context.data.entry.lat, context.data.entry.lon); return; }
        const figure = event?.target?.closest?.('[data-world-figure]');
        if (figure) { insertSceneMap(figure.dataset.worldFigure, figure); return; }
        const insert = event?.target?.closest?.('[data-world-insert]');
        if (insert && context.data) {
          const line = context.data.prose[Number(insert.dataset.worldInsert)];
          if (line) editor.surface?.insertText?.(line + ' ');
        }
      });
      listen(el(ids.outlineToggle), 'click', () => { setOutlineOpen(!view.outlineOpen); });
      listen(el(ids.outlineClose), 'click', () => { setOutlineOpen(false); });
      listen(el(ids.outlineChapters), 'click', () => { setOutlineMode('chapters'); });
      listen(el(ids.outlinePlotlines), 'click', () => { setOutlineMode('plotlines'); });
      listen(el(ids.outlineTimeline), 'click', () => { setOutlineMode('timeline'); });
      listen(el(ids.outlineCorkboard), 'click', () => { setOutlineMode('corkboard'); });
      listen(el(ids.outlineThreads), 'click', () => { setOutlineMode('threads'); });
      listen(el(ids.outlineRatings), 'click', () => { setOutlineMode('ratings'); });
      listen(el(ids.outlineArcs), 'click', () => { setOutlineMode('arcs'); });
      listen(el('manuscript-structure-menu'), 'click', event => {
        const choice = event?.target?.closest?.('[data-structure]');
        if (choice) addStructure(choice.dataset.structure);
      });
      listen(el(ids.outlineBody), 'focusin', event => {
        const field = event?.target;
        if (field?.classList?.contains?.('ms-outline-note') && field.dataset.savedValue === undefined) {
          field.dataset.savedValue = field.value;
        }
      });
      listen(el(ids.outlineBody), 'focusout', event => {
        if (event?.target?.classList?.contains?.('ms-outline-note')) saveOutlineNote(event.target);
      });
      listen(el(ids.outlineBody), 'dragstart', onOutlineDragStart);
      listen(el(ids.outlineBody), 'dragover', onOutlineDragOver);
      listen(el(ids.outlineBody), 'drop', event => { onOutlineDrop(event); });
      listen(el(ids.outlineBody), 'dragend', () => { clearOutlineDrop(); carried = null; });
      listen(el(ids.outlineBody), 'keydown', event => { onOutlineKey(event); });
      listen(el(ids.outlineBody), 'click', event => {
        const mark = event?.target?.closest?.('[data-thread-note]');
        if (mark) { openOutlineTarget(mark.dataset.outlineChapter, null, mark.dataset.threadNote); return; }
        const scene = event?.target?.closest?.('[data-outline-scene]');
        if (scene) { openOutlineTarget(scene.dataset.outlineChapter, scene.dataset.outlineScene); return; }
        const chapter = event?.target?.closest?.('[data-outline-chapter]');
        if (chapter) openOutlineTarget(chapter.dataset.outlineChapter);
      });
    }

    function dispose() {
      if (selectionTimer) { cancel(selectionTimer); selectionTimer = null; }
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      if (contextTimer) { cancel(contextTimer); contextTimer = null; }
    }

    const scenesApi = {
      scenes, selectedScene, sceneLabelFor, nextSceneId: nextId,
      onSelectionChange, selectScene, jumpToScene, newScene, moveScene,
      sceneDetailsPending: () => Boolean(dirtyScene || detailsPromise),
      saveSceneDetails, flushSceneDetails, cancelSceneDetails,
      renderScenes, renderPosition, chapterScenesHtml,
      renderOutline, renderOutlineState, setOutlineOpen, setOutlineMode, openOutlineTarget, saveOutlineNote, addStructure, placeScene,
      loadSceneContext: loadContext, sceneContext: () => context.data, pickPlace, insertSceneMap, insertChapterFigure,
      bindScenes: bind, disposeScenes: dispose,
    };
    Object.assign(hub, scenesApi);
    return scenesApi;
  }

  return Object.freeze({ create, SCENE_FIELDS });
}));
