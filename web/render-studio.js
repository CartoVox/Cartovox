/* CartoVox layered whole-world render controller. */
(function attachAtlasRenderStudio(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderStudio = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function renderStudioModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    // Render Studio's own words in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const setWorkbenchOpen = context.setWorkbenchOpen || (() => {});
      const selectMapView = context.selectMapView || (() => {});
      const mapDetailSelect = context.mapDetailSelect || null;
      const objectUrl = context.URL
        || (typeof URL !== 'undefined' ? URL : null);
      const startInterval = context.setInterval || setInterval;
      const stopInterval = context.clearInterval || clearInterval;
      const startTimer = context.setTimeout || setTimeout;
      const stopTimer = context.clearTimeout || clearTimeout;
      // Work the author starts and then waits on says so on the control that
      // started it, or dims the lines the answer will fill. Guarded: the unit
      // tests run this module without a window.
      const trackWork = (task, options) => Helpers.trackWork(task, options, doc);
      const historyTools = typeof module !== 'undefined' && module.exports
        ? require('./render-command-history.js') : globalThis.AtlasRenderCommandHistory;
      const studio = {
        catalog: null,
        base: 'full',
        resolution: '4k',
        layers: null,
        detail: 0,
        textures: {},
        polling: null,
        previewUrl: null,
        renders: new Map(),
        appearance: null,
        layerOrder: null,
      };
      let recipes;
      const commandHistory = historyTools?.create({
        limit: 40,
        apply(value, editorContext) {
          recipes?.restoreHistory(value, editorContext);
          const resolution = doc.getElementById?.('render-resolution');
          if (resolution) resolution.value = studio.resolution;
          renderTextures();
        },
      });
      recipes = globalThis.AtlasRenderRecipes?.create({
        document: doc, studio, state, changed: () => { renderTextures(); refreshPlanSoon(); },
        storage: context.storage, URL: objectUrl,
        Blob: context.Blob || globalThis.Blob, request,
        durable: Boolean(globalThis.AtlasMapDocuments),
        sceneOnly: Boolean(context.sceneOnly),
        requestConfirmation: context.requestConfirmation, settings: payload,
        history: commandHistory, previewSettings: value => runPreview(value, 'look'),
        previewBlob: value => requestPreviewBlob(value),
        renderSettings: value => startBundle(value),
        refreshPlan: () => refreshPlan(),
        // A piece of furniture dragged on the preview redraws the picture it
        // was dragged on, wherever that picture is shown.
        // A live preview follows the edit by itself (syncPlanControls).
        redrawPreview: () => (live?.active() ? null : runPreview(null, doc.getElementById?.('render-preview-img')
          ?.closest?.('#render-art-direction-preview') ? 'look' : 'export')),
      });
      /* The history is kept between sessions per map document, and belongs
         to the revision the server last acknowledged: it is written after
         each save and handed back only to that revision. */
      const keptHistory = globalThis.AtlasPersistentUndo?.store?.() || null;
      const ownerLabel = context.sceneOnly ? 'scene' : 'world';
      const keptHistoryKey = where => `render-studio:${ownerLabel}:${where.world}:${where.id}`;
      let keptHistoryNotice = '';
      function keepHistory(where) {
        if (!keptHistory || !commandHistory?.entries) return;
        // Taken now, while it matches the revision just saved.
        const stacks = commandHistory.entries();
        keptHistory.later(keptHistoryKey(where), () => {
          if (!stacks.undo.length && !stacks.redo.length) return null;
          return {
            description: {editor: 'render-studio', scope: ownerLabel, world: where.world,
              document: where.id, base: String(where.revision)},
            stacks, limits: {steps: 40},
          };
        }, 300);
      }
      async function restoreKeptHistory(where) {
        if (!keptHistory || !commandHistory?.load) return;
        const kept = await keptHistory.take(keptHistoryKey(where), String(where.revision));
        // Only onto the same revision, still open, with nothing done since.
        const now = documents?.current?.();
        const state = commandHistory.state();
        if (!now || now.world !== where.world || now.id !== where.id || now.revision !== where.revision
            || state.undoCount || state.redoCount) return;
        if (kept.status === 'stale') {
          keptHistoryNotice = 'Undo steps from an earlier session were set aside: this map was changed elsewhere since they were kept.';
          renderHistory();
          keptHistoryNotice = '';
          return;
        }
        if (kept.status !== 'ok') return;
        commandHistory.load(kept);
      }
      const stopHearingClears = keptHistory?.onCleared(detail => {
        const now = documents?.current?.();
        if (!now || (detail.world && detail.world !== now.world)) return;
        commandHistory?.reset();
      });
      const documents = globalThis.AtlasMapDocuments?.create({
        ownerLabel,
        dragging: () => recipes?.dragging?.(),
        saved: keepHistory,
        opened: where => { restoreKeptHistory(where); },
        document: doc, window: context.window || globalThis, fetch: request,
        worldId: () => state.activeWorldId, snapshot: payload, packSettings,
        confirm: context.requestConfirmation || (async () => false),
        apply(settings) {
          recipes?.loadDocument(settings);
          renderTextures();
          const resolution = doc.getElementById?.('render-resolution');
          if (resolution) resolution.value = studio.resolution;
          refreshPlan();
        },
        textures(textures) { studio.textures = textures; renderTextures(); },
      });
      const ownedListeners = [];
      let initialized = false;
      let catalogPromise = null;
      let planVersion = 0;
      // The plan request in flight, by world and body (fetchPlan).
      let planFlight = null;
      let previewVersion = 0;
      let pendingPicture = null;
      /* The live preview (web/render-live-preview.js): once a preview is
         drawn, colour, opacity, blend and visibility edits are painted in the
         browser from the layers in hand, and other edits redraw the layers
         once the author pauses. */
      const liveTools = typeof module !== 'undefined' && module.exports
        ? null : globalThis.AtlasRenderLivePreview;
      const live = liveTools?.create({
        settings: () => previewSettings(payload()),
        worldId: () => state.activeWorldId,
        setTimeout: startTimer, clearTimeout: stopTimer,
        async fetchLayers(body) {
          const response = await request(
            `/api/worlds/${encodeURIComponent(state.activeWorldId)}/render-studio/preview-layers`,
            { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
          if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.error || t('the preview could not be drawn'));
          }
          return response.arrayBuffer();
        },
        show: frame => {
          const image = doc.getElementById?.('render-preview-img');
          if (!image) return;
          image.dataset.livePaintMs = frame.ms.toFixed(1);
          const load = () => {
            showPreviewBlob(new Blob([frame.png()], { type: 'image/png' }));
            image.classList.remove('hidden');
          };
          if (!paintOverPreview(image, frame)) { load(); return; }
          // The picture follows once a frame has shown the canvas; only the newest.
          pendingPicture = load;
          const nextFrame = globalThis.requestAnimationFrame || (step => startTimer(step, 0));
          nextFrame(() => startTimer(() => {
            const picture = pendingPicture;
            pendingPicture = null;
            picture?.();
          }, 0));
        },
        // painted, waiting (for the author to pause) or drawing (on the server).
        state: name => {
          const image = doc.getElementById?.('render-preview-img');
          if (image) image.dataset.liveState = name;
        },
        // Only while the server is drawing.
        busy: task => trackWork(task, {
          control: doc.getElementById?.('btn-render-preview'), working: t('Drawing…'),
          region: [doc.getElementById?.('render-preview-img')], notice: false,
        }),
        failed: error => {
          const progress = doc.getElementById?.('render-progress');
          if (progress) progress.textContent = error.message;
        },
      }) || null;
      // Where the preview stood before the larger preview borrowed it.
      let previewHome = null;
      // The author closed the full stage: until Render Studio is opened
      // again, the preview stays in the panel.
      let stageDismissed = false;
      let stageOpenedAutomatically = false;
      let renderVersion = 0;
      let listVersion = 0;
      let pollVersion = 0;
      let openVersion = 0;
      let historyUnsubscribe = null;
      let detailBefore = null;
      let stopTaskLayout = null;
      const obliqueTools = typeof module !== 'undefined' && module.exports
        ? require('./render-oblique.js') : globalThis.AtlasRenderOblique;
      const obliqueCamera = obliqueTools?.create({document: doc, state, fetch: request,
        URL: objectUrl, showOnMap: showOblique});

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function currentWorld(version, expectedVersion, worldId) {
        return initialized && version === expectedVersion
          && state.activeWorldId === worldId;
      }

      function record(label, before) {
        commandHistory?.record(label, before, payload());
      }

      /* What the status line says after an undo, a redo or a jump. */
      const LAST_STEP = {undid: 'Undid {step}.', redid: 'Redid {step}.',
        back: 'Went back to before {step}.', forward: 'Went forward to after {step}.'};

      function renderHistory(value = commandHistory?.state()) {
        if (!value) return;
        const undo = doc.getElementById?.('btn-object-undo');
        const redo = doc.getElementById?.('btn-object-redo');
        /* The label stays one word, so the buttons beside it never move as
           the history changes; which step it takes back is in the tooltip
           and the accessible name. */
        // Steps are recorded in English words; each is said in the
        // interface language wherever it is shown.
        if (undo) {
          undo.disabled = !value.undoCount;
          undo.textContent = t('Undo');
          const step = t(value.undoLabel || '');
          undo.setAttribute?.('aria-label', value.undoLabel ? t('Undo {step}', {step}) : t('Nothing to undo'));
          undo.title = value.undoLabel ? t('Undo {step} (Ctrl/Command+Z)', {step}) : t('No document edit to undo');
        }
        if (redo) {
          redo.disabled = !value.redoCount;
          redo.textContent = t('Redo');
          const step = t(value.redoLabel || '');
          redo.setAttribute?.('aria-label', value.redoLabel ? t('Redo {step}', {step}) : t('Nothing to redo'));
          redo.title = value.redoLabel ? t('Redo {step} (Ctrl/Command+Shift+Z)', {step}) : t('No document edit to redo');
        }
        const status = doc.getElementById?.('render-command-history-status');
        // The Undo button names the next step; the line only reports what
        // just happened or was restored.
        const said = value.lastStep ? t(LAST_STEP[value.lastStep.kind], {step: t(value.lastStep.label)}) : '';
        if (status) status.textContent = said || value.lastAction || keptHistoryNotice || '';
        renderHistorySteps(value);
      }

      /* The History list: where the composition started, every step since,
         and the undone steps still waiting to be redone. Choosing one goes
         straight there. */
      function renderHistorySteps(value) {
        const list = doc.getElementById?.('render-history-list');
        if (!list || !doc.createElement) return;
        const done = value.undoLabels || [], waiting = value.redoLabels || [];
        // Steps are recorded in lower case to read inside "Undo …"; a list
        // of them starts each with a capital.
        const named = label => { const said = t(label); return said.charAt(0).toUpperCase() + said.slice(1); };
        const rows = [t('Where this session began'), ...done.map(named), ...waiting.map(named)];
        // A nudge often changes just the current step. Keep the buttons
        // (and keyboard focus) in place instead of remounting the history.
        while (list.childElementCount > rows.length) list.lastElementChild.remove();
        rows.forEach((label, index) => {
          let item = list.children[index];
          if (!item) {
            item = doc.createElement('li');
            const button = doc.createElement('button');
            button.type = 'button';
            button.className = 'btn btn-ghost btn-sm';
            button.dataset.historyStep = String(index);
            item.append(button);
            list.append(item);
          }
          const button = item.firstElementChild;
          if (button.textContent !== label) button.textContent = label;
          if (index === done.length) button.setAttribute('aria-current', 'step');
          else button.removeAttribute('aria-current');
          item.classList.toggle('render-history-undone', index > done.length);
        });
      }

      /* A copy of the appearance that shares its strings (artwork is
         megabytes of text) and takes the objects from the decoration editor,
         which keeps one copy of each object for as long as it is unchanged:
         a crowded sheet is copied for every edit, its objects are not. */
      function appearanceCopy() {
        if (!historyTools?.copy) return JSON.parse(JSON.stringify(studio.appearance));
        const objects = recipes?.objectCopies?.(), result = {};
        for (const [key, value] of Object.entries(studio.appearance)) {
          if (value === undefined) continue;
          result[key] = key === 'objects' && objects ? objects : historyTools.copy(value);
        }
        return result;
      }

      function packSettings(settings) {
        return globalThis.AtlasRenderObjects?.packSettings?.(settings, studio.catalog?.object_defaults) ?? settings;
      }

      /* A request letters the sheet's own words (Legend, Scale true at...)
         in the reader's interface language. It is not a setting of the
         composition, so it stays out of payload(), which recipes and the
         undo history keep. */
      function lettered(settings) {
        const language = globalThis.AtlasInterfaceLanguage?.language?.() || 'en';
        return {...packSettings(settings), language};
      }

      function previewSettings(settings) {
        const value = lettered(settings);
        const map = doc.getElementById?.('map-viewport')?.getBoundingClientRect?.();
        if (context.sceneOnly || !map?.width) return value;
        const panel = doc.getElementById?.('render-studio')?.getBoundingClientRect?.();
        const available = Math.max(280, map.right - Math.max(map.left, (panel?.right || 0) + 8));
        const density = doc.defaultView?.devicePixelRatio || 1;
        // Round up to a small bucket so a single CSS pixel of movement does
        // not discard a whole set of layers. Swatches keep their own size.
        const output = studio.catalog?.resolutions?.find(row => row.id === settings.resolution)?.width
          || Number(settings.resolution) || 4096;
        return {...value, width: Math.min(output, 4096, Math.max(1024, 64 * Math.ceil(available * density / 64)))};
      }

      function payload() {
        return {
          resolution: studio.resolution,
          base: studio.base,
          layers: studio.layers === null ? null : [...studio.layers],
          detail: studio.detail,
          textures: Object.fromEntries(Object.entries(studio.textures).map(
            ([slot, value]) => [slot, { ...value }])),
          ...(studio.appearance ? {appearance: appearanceCopy()} : {}),
          ...(studio.layerOrder ? {layer_order: [...studio.layerOrder]} : {}),
        };
      }

      async function loadCatalog() {
        if (studio.catalog) return studio.catalog;
        if (catalogPromise) return catalogPromise;
        catalogPromise = (async () => {
          const response = await request('/api/render-studio');
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || t('Render Studio could not load'));
          }
          studio.catalog = data;
          return data;
        })();
        try {
          return await catalogPromise;
        } finally {
          catalogPromise = null;
        }
      }

      function baseDefaults(baseId) {
        const base = (studio.catalog?.bases || []).find(
          entry => entry.id === baseId);
        return base ? [...base.layers] : [];
      }

      function renderControls() {
        const catalog = studio.catalog;
        if (!catalog) return;

        const resolution = doc.getElementById?.('render-resolution');
        if (resolution && !resolution.options.length) {
          catalog.resolutions.forEach((entry) => {
            const option = doc.createElement('option');
            option.value = entry.id;
            option.textContent = t(entry.label);
            resolution.appendChild(option);
          });
        }
        if (resolution) resolution.value = studio.resolution;

        const base = doc.getElementById?.('render-base');
        if (base && !base.options.length) {
          catalog.bases.forEach((entry) => {
            const option = doc.createElement('option');
            option.value = entry.id;
            option.textContent = entry.label;
            base.appendChild(option);
          });
        }
        if (base) base.value = studio.base;
        const chosenBase = catalog.bases.find(entry => entry.id === studio.base);
        const baseNote = doc.getElementById?.('render-base-note');
        if (baseNote) baseNote.textContent = chosenBase ? chosenBase.note : '';

        if (studio.layers === null) studio.layers = baseDefaults(studio.base);
        const host = doc.getElementById?.('render-layers');
        if (host) {
          host.innerHTML = '';
          catalog.layers.forEach((layer) => {
            const label = doc.createElement('label');
            label.className = 'render-layer';
            label.title = layer.note;
            const box = doc.createElement('input');
            box.type = 'checkbox';
            box.value = layer.id;
            box.checked = studio.layers.includes(layer.id);
            box.dataset.renderLayer = layer.id;
            label.appendChild(box);
            label.appendChild(doc.createTextNode(` ${layer.label}`));
            host.appendChild(label);
          });
        }
        renderTextures();
        recipes?.render();
        documents?.open();
      }

      function handleLayerChange(event) {
        const box = event.target.closest?.('[data-render-layer]');
        if (!box || !studio.catalog || studio.layers === null) return;
        const before = payload();
        const selected = new Set(studio.layers);
        if (box.checked) selected.add(box.dataset.renderLayer);
        else selected.delete(box.dataset.renderLayer);
        studio.layers = studio.catalog.layers.map(entry => entry.id)
          .filter(id => selected.has(id));
        record(box.checked ? 'show export layer' : 'hide export layer', before);
        if (!recipes) refreshPlan();
      }

      function renderTextures() {
        const host = doc.getElementById?.('render-textures');
        const catalog = studio.catalog;
        if (!host || !catalog) return;
        host.innerHTML = '';
        if (!catalog.textures.length && !Object.keys(studio.textures).length) {
          const note = doc.createElement('p');
          note.className = 'side-note';
          note.textContent = t('No textures yet. Drop PNG or JPEG tiles into {folder} and they appear here.',
            { folder: catalog.textures_dir });
          host.appendChild(note);
          return;
        }
        catalog.texture_slots.forEach((slot) => {
          const row = doc.createElement('div');
          row.className = 'render-texture-row';
          const label = doc.createElement('label');
          label.textContent = slot;
          const choose = doc.createElement('select');
          choose.dataset.renderTextureSlot = slot;
          const none = doc.createElement('option');
          none.value = '';
          none.textContent = t('none');
          choose.appendChild(none);
          catalog.textures.forEach((texture) => {
            const option = doc.createElement('option');
            option.value = texture.name;
            option.textContent =
              `${texture.name} (${texture.width}×${texture.height})`;
            choose.appendChild(option);
          });
          const savedName = studio.textures[slot]?.name;
          if (savedName && !catalog.textures.some(texture => texture.name === savedName)) {
            const option = doc.createElement('option');
            option.value = savedName; option.textContent = t('Saved project texture');
            choose.appendChild(option);
          }
          choose.value = studio.textures[slot]?.name || '';
          const strength = doc.createElement('input');
          strength.type = 'range';
          strength.min = '0';
          strength.max = '1';
          strength.step = '0.05';
          strength.value = String(studio.textures[slot]?.strength ?? 0.5);
          strength.title = t('How much of the texture replaces the fill colour');
          strength.dataset.renderTextureStrength = slot;
          const readout = doc.createElement('output');
          readout.className = 'render-texture-strength';
          readout.dataset.renderTextureReadout = slot;
          showTextureStrength(slot, choose, strength, readout);
          row.append(label, choose, strength, readout);
          host.appendChild(row);
        });
      }

      function textureControls(slot) {
        const host = doc.getElementById?.('render-textures');
        if (!host) return {};
        const bySlot = selector => Array.from(host.querySelectorAll(selector))
          .find(control => Object.values(control.dataset).includes(slot));
        return {
          choose: bySlot('[data-render-texture-slot]'),
          strength: bySlot('[data-render-texture-strength]'),
          readout: bySlot('[data-render-texture-readout]'),
        };
      }

      function showTextureStrength(slot, choose, strength, readout) {
        if (!choose || !strength || !readout) return;
        readout.textContent = choose.value
          ? t('{percent}% texture', {percent: Math.round(Number(strength.value) * 100)})
          : '—';
      }

      function applyTexture(slot) {
        const { choose, strength, readout } = textureControls(slot);
        if (!choose || !strength) return;
        if (!choose.value) delete studio.textures[slot];
        else {
          studio.textures[slot] = {
            name: choose.value,
            strength: Number(strength.value),
            scale: 1,
          };
        }
        showTextureStrength(slot, choose, strength, readout);
        refreshPlan();
      }

      function handleTextureInput(event) {
        const strength = event.target.closest?.('[data-render-texture-strength]');
        if (!strength) return;
        const slot = strength.dataset.renderTextureStrength;
        const { choose, readout } = textureControls(slot);
        showTextureStrength(slot, choose, strength, readout);
      }

      function handleTextureChange(event) {
        const choose = event.target.closest?.('[data-render-texture-slot]');
        const strength = event.target.closest?.('[data-render-texture-strength]');
        const slot = choose?.dataset.renderTextureSlot
          || strength?.dataset.renderTextureStrength;
        if (slot) {
          const before = payload();
          applyTexture(slot);
          record('change map texture', before);
        }
      }

      /* An edit asks for a new plan once the author pauses: the request
         carries the whole composition, which on a crowded sheet is megabytes
         to copy and send, so a burst of nudges sends it once, not per nudge.
         The saved document and the labels still follow every edit. */
      let planTimer = null;
      function refreshPlanSoon() {
        syncPlanControls();
        if (planTimer) stopTimer(planTimer);
        planTimer = startTimer(function whenStill() {
          planTimer = null;
          if (!initialized) return;
          // A second drag can start before the previous edit's timer fires.
          // Don't send a whole composition, or its tentative positions, mid-drag.
          if (recipes?.dragging?.()) planTimer = startTimer(whenStill, 200);
          else fetchPlan();
        }, 200);
      }
      async function refreshPlan() {
        if (planTimer) { stopTimer(planTimer); planTimer = null; }
        syncPlanControls();
        return fetchPlan();
      }
      function syncPlanControls() {
        const scene = studio.appearance?.scene?.space === 'local' || studio.layers?.some(id => id === 'scene' || id === 'scene_grid');
        const resolution = doc.getElementById?.('render-resolution');
        if (resolution && studio.catalog) for (const option of resolution.options) {
          const entry = studio.catalog.resolutions.find(item => item.id === option.value);
          if (entry) option.textContent = scene && !entry.print ? t('{size} long edge', {size: entry.id.toUpperCase()}) : t(entry.label);
        }
        recipes?.persist();
        documents?.changed();
        // A live preview keeps up with the edit; any other goes stale and
        // hides. One out of sight (behind another task, or a dismissed scene
        // preview) is not redrawn on the server for every edit.
        const image = doc.getElementById?.('render-preview-img');
        if (live?.active()) {
          // A layout read after every edit forces the whole scene to reflow.
          const inSight = !image?.classList.contains('hidden') && Boolean(image?.getClientRects?.().length);
          if (live.update({ redraw: inSight }) !== 'inactive') return;
        }
        if (recipes) image?.classList.add('hidden');
      }
      async function fetchPlan() {
        const honesty = doc.getElementById?.('render-honesty');
        const warnings = doc.getElementById?.('render-warnings');
        const estimate = doc.getElementById?.('render-estimate');
        const outputSummary = doc.getElementById?.('render-output-summary');
        const worldId = state.activeWorldId;
        if (!worldId) {
          if (honesty) {
            honesty.textContent = t('Open a world to see what a render would know.');
          }
          if (outputSummary) {
            outputSummary.textContent =
              t('Open a world and choose settings to see exactly what will be created.');
          }
          return;
        }
        const version = ++planVersion;
        try {
          // Opening Render Studio asked for the same plan twice at once, and
          // each costs the server most of a second: the same request still
          // in flight is waited for rather than sent again.
          const body = JSON.stringify(lettered(payload()));
          const key = `${worldId}\n${body}`;
          let flight = planFlight?.key === key ? planFlight : null;
          if (!flight) {
            flight = { key, answer: (async () => {
              const answer = await request(
                `/api/worlds/${encodeURIComponent(worldId)}/render-studio/plan`,
                { method: 'POST', headers: { 'Content-Type': 'application/json' }, body });
              return { response: answer, plan: await answer.json() };
            })() };
            planFlight = flight;
            const settled = flight;
            settled.answer.then(() => {}, () => {}).then(() => { if (planFlight === settled) planFlight = null; });
          }
          const { response, plan } = await trackWork(() => flight.answer,
            { region: [honesty, estimate, outputSummary], notice: false });
          if (!response.ok) {
            throw new Error(t('That combination is refused: {reason}.', { reason: plan.error
              || t('this render is not possible') }));
          }
          if (!currentWorld(version, planVersion, worldId)) return;
          recipes?.setLabelCatalog?.(plan.label_editor);
          recipes?.setLandmarkCatalog?.(plan.landmark_editor);
          recipes?.setDivisionCatalog?.(plan.division_editor);
          recipes?.setCaptionExtents?.(plan.caption_extents);
          recipes?.setFurnitureExtents?.(plan.furniture_extents);
          if (honesty) honesty.textContent = plan.honesty.statement;
          if (estimate) {
            const megabytes = plan.uncompressed_bytes / 1e6;
            const count = plan.layers.length;
            const layers = count === 1 ? t('1 layer') : t('{count} layers', { count });
            const tiles = plan.tiles === 1 ? t('1 tile') : t('{count} tiles', { count: plan.tiles });
            const output = t('{layers}, {tiles}, up to {size} MB before compression',
              { layers, tiles, size: megabytes.toFixed(0) });
            const forecast = plan.cost;
            const costText = globalThis.AtlasJobCosts?.text(forecast, forecast?.fits === false ? 'error' : 'text');
            estimate.textContent = [output, costText].filter(Boolean).join(' · ');
          }
          if (outputSummary) {
            const width = plan.resolution.width;
            const height = plan.resolution.height;
            const count = plan.layers.length;
            const scope = plan.layers.some(layer => ['scene', 'scene_grid'].includes(layer.id)) ? 'scene' : 'whole-world';
            const values = { count, width, height };
            const whole = scope === 'whole-world';
            outputSummary.textContent = plan.writes_single_images
              ? (count === 1
                ? (whole ? t('Current output: one viewable {width} × {height} whole-world composition and 1 separate full-size editable PNG layer. Every checked layer uses those dimensions.', values)
                  : t('Current output: one viewable {width} × {height} scene composition and 1 separate full-size editable PNG layer. Every checked layer uses those dimensions.', values))
                : (whole ? t('Current output: one viewable {width} × {height} whole-world composition and {count} separate full-size editable PNG layers. Every checked layer uses those dimensions.', values)
                  : t('Current output: one viewable {width} × {height} scene composition and {count} separate full-size editable PNG layers. Every checked layer uses those dimensions.', values)))
              : (count === 1
                ? (whole ? t('Current output: 1 editable {width} × {height} whole-world layer tile set. This size has no single flattened PNG; compose or inspect the tiles from the downloaded bundle.', values)
                  : t('Current output: 1 editable {width} × {height} scene layer tile set. This size has no single flattened PNG; compose or inspect the tiles from the downloaded bundle.', values))
                : (whole ? t('Current output: {count} editable {width} × {height} whole-world layer tile sets. This size has no single flattened PNG; compose or inspect the tiles from the downloaded bundle.', values)
                  : t('Current output: {count} editable {width} × {height} scene layer tile sets. This size has no single flattened PNG; compose or inspect the tiles from the downloaded bundle.', values)));
          }
          if (warnings) {
            warnings.innerHTML = '';
            (plan.caption_notes || []).forEach(text => warnings.appendChild(note(text, 'warn')));
            if (plan.single_image_note) {
              warnings.appendChild(note(plan.single_image_note, 'info'));
            }
            plan.layers.forEach((layer) => {
              if (!layer.available) {
                // A layer with no reason given is still said to be blank,
                // without a dash leading nowhere.
                warnings.appendChild(note(layer.reason
                  ? t('{layer} will be blank — {reason}.', { layer: layer.label, reason: t(layer.reason) })
                  : t('{layer} will be blank.', { layer: layer.label }), 'warn'));
              } else if (layer.source) {
                warnings.appendChild(note(
                  `${layer.label}: ${layer.source}.`, 'info'));
              }
            });
          }
          const badge = doc.getElementById?.('render-studio-badge');
          if (badge) {
            badge.textContent = `${plan.resolution.width}×${plan.resolution.height}`;
          }
        } catch (error) {
          if (!currentWorld(version, planVersion, worldId)) return;
          if (honesty) honesty.textContent = error.message;
          if (warnings) warnings.innerHTML = '';
          if (outputSummary) {
            outputSummary.textContent =
              t('The current settings do not produce a render. Adjust the refused option above.');
          }
        }
      }

      function note(text, kind) {
        const line = doc.createElement('p');
        line.className = `render-note render-note-${kind}`;
        line.textContent = text;
        return line;
      }

      /* The full stage: the same picture, moved onto the map's own stage
         beside the panel, so the sheet being composed is the canvas and the
         panel's controls stay in reach; the furniture frames
         (render-recipes.js) follow it there. Render Studio opens on it. */
      function previewStageOpen() {
        const stage = doc.getElementById?.('render-preview-stage');
        return Boolean(stage && !stage.hidden);
      }

      function previewStageRoom() {
        const win = doc.defaultView;
        const panel = doc.getElementById('render-studio')?.getBoundingClientRect?.();
        const map = doc.getElementById('map-viewport')?.getBoundingClientRect?.();
        if (!win || !map?.width) return null;
        // Panels lie over the map (map-panel-move.js), docked or floating:
        // the stage takes the room beside the panel, or above or below a
        // panel docked to the top or bottom edge.
        const dock = doc.getElementById('render-studio')?.dataset?.panelDock;
        let left = map.left, right = map.right, top = map.top;
        const hud = doc.querySelector?.('#map-viewport > .map-dock-layout')?.getBoundingClientRect();
        let bottom = hud?.height ? Math.min(map.bottom, hud.top - 8) : map.bottom;
        if (panel?.width) {
          if (dock === 'top') top = Math.max(top, panel.bottom + 8);
          else if (dock === 'bottom') bottom = Math.min(bottom, panel.top - 8);
          else if (panel.left - left > right - panel.right) right = Math.min(right, panel.left - 8);
          else left = Math.max(left, panel.right + 8);
        }
        return {win, map, left, right, top, bottom,
          beside: win.innerWidth > 620 && right - left >= 280 && bottom - top >= 200};
      }

      /* Keep a wide stage beside the controls. On a compact sheet only an
         explicit Larger preview takes over the map's full width. */
      function placePreviewStage() {
        const stage = doc.getElementById?.('render-preview-stage');
        if (!stage || stage.hidden) return;
        if (stage.dataset?.panelDock) {
          for (const inset of ['left','top','right','bottom']) stage.style.removeProperty(inset);
          return;
        }
        const room = previewStageRoom();
        if (!room) return;
        const {win, map, left, right, top: roomTop, bottom, beside} = room;
        if (!beside && stageOpenedAutomatically) {
          closePreviewStage(false);
          return;
        }
        if (!beside && doc.getElementById('render-studio')?.dataset?.panelDock) {
          // A requested preview stays open even when a floating editor takes
          // the middle of the stage. Give the preview an edge of its own.
          stage.classList.add('preview-needs-dock');
        }
        stage.classList.toggle('is-overlay-stage', !beside);
        // Beside the panel the sheet starts under the World map's task rail
        // when the rail reaches over it: laid from the map's top it hid the
        // rail's right half (Find places, Chronicle) mid-button.
        const rail = doc.getElementById('world-task-rail')?.getBoundingClientRect?.();
        const stageLeft = beside ? left : map.left;
        const floor = beside ? roomTop : map.top;
        const top = rail?.height && rail.right > stageLeft && rail.bottom > floor
          ? rail.bottom + 8 : floor;
        Object.assign(stage.style, {
          left: `${Math.round(stageLeft)}px`, top: `${Math.round(top)}px`,
          right: `${Math.max(0, Math.round(win.innerWidth - (beside ? right : map.right)))}px`,
          bottom: `${Math.max(0, Math.round(win.innerHeight - bottom))}px`,
        });
      }

      /* The sheet as large as the stage holds it, enlarged as well as
         reduced: a 1,024 px preview on a 2560 screen was a postcard in an
         empty room. Sized in pixels, not letterboxed by object-fit, so the
         furniture frames and the live canvas laid over it still match the
         picture's box. */
      function fitStageImage() {
        const stage = doc.getElementById?.('render-preview-stage');
        const body = doc.getElementById?.('render-preview-stage-body');
        const image = doc.getElementById?.('render-preview-img');
        if (!stage || stage.hidden || !body || !image || image.parentElement !== body) return;
        const win = doc.defaultView;
        const style = win?.getComputedStyle?.(body);
        const room = body.getBoundingClientRect?.();
        if (!style || !room?.width || !image.naturalWidth || !image.naturalHeight) return;
        const width = room.width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
        const height = room.height - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
        const scale = Math.min(width / image.naturalWidth, height / image.naturalHeight);
        if (!(scale > 0)) return;
        const readout = doc.getElementById('render-preview-scale');
        if (readout) readout.textContent = Math.round(scale * 100) + '%';
        image.style.width = `${Math.floor(image.naturalWidth * scale)}px`;
        image.style.height = `${Math.floor(image.naturalHeight * scale)}px`;
        recipes?.refreshFurnitureHandles?.();
      }

      function openPreviewStage(focus = true) {
        const stage = doc.getElementById?.('render-preview-stage');
        const body = doc.getElementById?.('render-preview-stage-body');
        const image = doc.getElementById?.('render-preview-img');
        if (!stage || !body || !image || image.classList.contains('hidden')) return;
        if (!focus && !previewStageRoom()?.beside) return;
        stageOpenedAutomatically = !focus;
        previewHome = image.parentElement;
        stage.classList.add('is-full-stage');
        stage.hidden = false;
        stageDismissed = false;
        placePreviewStage();
        body.append(image);
        fitStageImage();
        recipes?.refreshFurnitureHandles?.();
        // Opened by the studio itself, the focus stays in the panel.
        if (focus) doc.getElementById('btn-render-preview-stage-close')?.focus();
      }

      function closePreviewStage(focus = true) {
        const stage = doc.getElementById?.('render-preview-stage');
        const image = doc.getElementById?.('render-preview-img');
        if (!stage || stage.hidden) return;
        comparePreview(false);
        stage.hidden = true;
        stage.classList.remove('preview-needs-dock');
        if (image?.style) { image.style.width = ''; image.style.height = ''; }
        const home = previewHome?.isConnected ? previewHome
          : doc.getElementById('render-preview-dock') || doc.getElementById('render-task-view-export');
        if (image && home) home.prepend(image);
        const active = doc.querySelector?.('#render-studio [data-render-task][aria-selected="true"]');
        if (active) selectTask(active.dataset.renderTask);
        recipes?.refreshFurnitureHandles?.();
        if (focus) doc.getElementById('btn-render-preview-large')?.focus();
      }

      function revokePreview() {
        if (studio.previewUrl && objectUrl?.revokeObjectURL) {
          objectUrl.revokeObjectURL(studio.previewUrl);
        }
        studio.previewUrl = null;
      }

      async function requestPreviewBlob(settingsOverride) {
        const worldId = state.activeWorldId;
        if (!worldId) throw new Error(t('Open a map before drawing a showcase preview.'));
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/render-studio/preview`,
          { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(previewSettings(settingsOverride || payload())) });
        if (!response.ok) {
          const data = await response.json().catch(() => ({}));
          throw new Error(data.error || t('the preview could not be drawn'));
        }
        return response.blob();
      }

      // Keep one previous frame for this world. The comparison never loads a
      // recipe, changes the object selection or replaces the live preview.
      let currentFrame, previousFrame, frameWorld, comparisonUrl;
      function comparePreview(show) {
        const before = doc.getElementById?.('render-preview-before');
        const control = doc.getElementById?.('render-compare');
        if (!control || !before || context.sceneOnly) return;
        if (comparisonUrl) {
          before.removeAttribute('src');
          objectUrl.revokeObjectURL(comparisonUrl);
          comparisonUrl = null;
        }
        control.hidden = !previousFrame;
        before.hidden = !(show && previousFrame && frameWorld === state.activeWorldId);
        control.setAttribute('aria-pressed', String(!before.hidden));
        if (!before.hidden) {
          comparisonUrl = objectUrl.createObjectURL(previousFrame);
          before.src = comparisonUrl;
        }
      }

      function showPreviewBlob(blob) {
        const image = doc.getElementById?.('render-preview-img');
        if (!image) return;
        revokePreview();
        const url = objectUrl.createObjectURL(blob);
        if (!context.sceneOnly) {
          previousFrame = frameWorld === state.activeWorldId ? currentFrame : null;
          currentFrame = blob;
          frameWorld = state.activeWorldId;
          comparePreview(false);
        }
        studio.previewUrl = url;
        image.dataset.objectUrl = url;
        image.src = url;
      }

      /* A new sheet takes the picture a moment to load, longer than the
         tweak took to compose; the tweak is painted straight onto a canvas
         over the picture meanwhile, and the canvas goes once it has loaded. */
      function paintOverPreview(image, frame) {
        if (context.sceneOnly || image.classList.contains('hidden') || !image.offsetWidth
            || typeof ImageData === 'undefined') return false;
        let canvas = doc.getElementById('render-preview-live');
        if (!canvas) {
          canvas = doc.createElement('canvas');
          canvas.id = 'render-preview-live';
          canvas.className = 'render-preview-live';
          canvas.setAttribute('aria-hidden', 'true');
        }
        if (canvas.previousElementSibling !== image) image.after(canvas);
        image.parentElement.classList.add('render-preview-host');
        canvas.width = frame.width;
        canvas.height = frame.height;
        Object.assign(canvas.style, {
          left: `${image.offsetLeft + image.clientLeft}px`, top: `${image.offsetTop + image.clientTop}px`,
          width: `${image.clientWidth}px`, height: `${image.clientHeight}px`});
        const pixels = new Uint8ClampedArray(frame.pixels.buffer, frame.pixels.byteOffset, frame.pixels.length);
        canvas.getContext('2d').putImageData(new ImageData(pixels, frame.width, frame.height), 0, 0);
        canvas.hidden = false;
        // The old sheet must not show through the new one's clear parts.
        image.style.visibility = 'hidden';
        const caughtUp = () => {
          if (image.src !== studio.previewUrl) return;
          canvas.hidden = true;
          image.style.visibility = '';
        };
        image.addEventListener('load', caughtUp, { once: true });
        image.addEventListener('error', caughtUp, { once: true });
        return true;
      }

      async function runPreview(settingsOverride = null, destination = 'export') {
        const button = doc.getElementById?.('btn-render-preview');
        const image = doc.getElementById?.('render-preview-img');
        const progress = doc.getElementById?.('render-progress');
        const worldId = state.activeWorldId;
        if (!worldId || !image || !button) return;
        const version = ++previewVersion;
        const editorSettings = JSON.stringify(payload());
        const requestedSettings = JSON.stringify(settingsOverride || payload());
        // The editor's own composition is drawn live; another one (an art
        // direction being tried) is one picture from the server.
        const drawLive = Boolean(live) && !settingsOverride;
        if (!drawLive) live?.reset();
        try {
          const drawn = await trackWork(
            () => (drawLive ? live.open() : requestPreviewBlob(JSON.parse(requestedSettings))), {
              control: button, working: t('Drawing…'),
              notice: { title: t('Still drawing the preview'),
                        detail: t('A preview with many layers takes a while to compose. Nothing is written until you create a bundle.') },
            });
          // A live preview has already followed any edit made meanwhile.
          if (!currentWorld(version, previewVersion, worldId) || !drawn
              || (!drawLive && JSON.stringify(payload()) !== editorSettings)) return false;
          if (!drawLive) showPreviewBlob(drawn);
          image.classList.remove('hidden');
          doc.getElementById?.('btn-render-preview-large')?.classList.remove('hidden');
          if (!context.sceneOnly && previewStageOpen()) {
            // The larger preview keeps the picture it is showing.
            doc.getElementById('render-preview-stage-body')?.append(image);
          } else if (!context.sceneOnly && destination) {
            const target = doc.getElementById(destination === 'look' ? 'render-art-direction-preview' : 'render-task-view-export');
            if (target) target.prepend(image.closest?.('.render-preview-dock') || image);
          }
          if (destination) selectTask(destination);
          return true;
        } catch (error) {
          if (currentWorld(version, previewVersion, worldId) && progress) {
            progress.textContent = error.message;
          }
          return false;
        }
      }

      /* A bundle takes seconds to minutes. The button used to stay live the
         whole time, so a second press started a second render of the same
         settings, or answered with a refusal that replaced the progress line
         of the one already running. It is held from the press until the job
         finishes, fails or the world changes. */
      function bundleBusy(busy) {
        const button = doc.getElementById?.('btn-render-bundle');
        if (!button) return;
        button.disabled = Boolean(busy);
        if (busy) button.setAttribute?.('aria-busy', 'true');
        else button.removeAttribute?.('aria-busy');
      }

      async function startBundle(settingsOverride = null) {
        const progress = doc.getElementById?.('render-progress');
        const worldId = state.activeWorldId;
        if (!worldId || !progress) return;
        const version = ++renderVersion;
        progress.textContent = t('Starting…');
        bundleBusy(true);
        try {
          // The button shows the start of the job; the progress line carries
          // the rest, and bundleBusy keeps the button held until it ends.
          const { response, data } = await trackWork(async () => {
            const settings = lettered(settingsOverride || payload());
            const send = (asked, fetch = request) => fetch(`/api/worlds/${encodeURIComponent(worldId)}/render-studio/render`, {
              method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(asked),
            });
            const costs = globalThis.AtlasJobCosts;
            const answer = await (settingsOverride && costs
              ? costs.send(request, send, settings, said => { progress.textContent = said; })
              : send(settings));
            return { response: answer, data: await answer.json() };
          }, { control: doc.getElementById?.('btn-render-bundle'), working: t('Starting…'), notice: false });
          if (!response.ok) {
            throw new Error(globalThis.AtlasJobCosts?.text(data.cost, 'error') || data.error || t('the render could not start'));
          }
          if (!currentWorld(version, renderVersion, worldId)) return;
          pollJob(worldId);
          return data;
        } catch (error) {
          bundleBusy(false);
          if (currentWorld(version, renderVersion, worldId)) {
            progress.textContent = error.message;
          }
          if (settingsOverride) throw error;
        }
      }

      function stopPolling() {
        pollVersion += 1;
        if (studio.polling) stopInterval(studio.polling);
        studio.polling = null;
      }

      function pollJob(worldId = state.activeWorldId) {
        const progress = doc.getElementById?.('render-progress');
        if (!worldId || !progress) return;
        stopPolling();
        const version = pollVersion;
        studio.polling = startInterval(async () => {
          if (!currentWorld(version, pollVersion, worldId)) {
            stopPolling();
            bundleBusy(false);
            return;
          }
          try {
            const response = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/render-studio/job`);
            const job = await response.json();
            if (!currentWorld(version, pollVersion, worldId)) return;
            const step = (globalThis.AtlasInterfaceLanguage?.say?.(job.i18n?.current_step, job.current_step) ?? job.current_step);
            if (job.status === 'running' || job.status === 'queued') {
              progress.textContent = job.status === 'queued'
                ? t('Queued — {step}', {step})
                : `${job.progress}% — ${step}`;
              return;
            }
            stopPolling();
            bundleBusy(false);
            progress.textContent = job.status === 'completed'
              ? t('{step}. Saved with this world, in the list below.', {step})
              : (job.error || t('The render failed.'));
            // The bundle's own download where the author is already looking,
            // rather than a folder name (renders/full-4096px-<hash>) inside a
            // world folder they cannot open from the app.
            if (job.status === 'completed' && job.name && doc.createElement) {
              const download = doc.createElement('a');
              download.className = 'btn btn-ghost btn-sm';
              download.textContent = t('Download .zip');
              download.href = `/api/worlds/${encodeURIComponent(worldId)}`
                + `/render-studio/download?name=${encodeURIComponent(job.name)}`;
              if (context.url) download.href = context.url(download.getAttribute('href') || download.href);
              download.download = '';
              progress.append(' ', download);
            }
            const renders = await loadList(worldId);
            if (job.status === 'completed') {
              const finished = renders.find(entry => entry.name === job.name);
              if (finished?.viewable) viewOutput(finished);
            }
          } catch (error) {
            if (!currentWorld(version, pollVersion, worldId)) return;
            stopPolling();
            bundleBusy(false);
            progress.textContent = error.message;
          }
        }, 700);
      }

      async function loadList(expectedWorldId = state.activeWorldId) {
        const host = doc.getElementById?.('render-list');
        const worldId = expectedWorldId;
        if (!host || !worldId || state.activeWorldId !== worldId) return [];
        const version = ++listVersion;
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/render-studio/renders`);
            return { response: answer, data: await answer.json() };
          }, { region: host, notice: false });
          if (!response.ok) {
            throw new Error(data.error || t('saved renders could not be read'));
          }
          if (!currentWorld(version, listVersion, worldId)) return [];
          host.innerHTML = '';
          const renders = data.renders || [];
          recipes?.setShowcaseRenders?.(renders);
          studio.renders = new Map(renders.map(entry => [entry.name, entry]));
          renders.forEach((entry) => {
            const row = doc.createElement('div');
            row.className = 'render-list-row';
            const label = doc.createElement('div');
            const strong = doc.createElement('strong');
            strong.textContent = bundleTitle(entry);
            strong.title = entry.name;
            label.appendChild(strong);
            const small = doc.createElement('small');
            small.textContent = t('{count} layers · {size} MB', {count: entry.layers.length, size: decimalText((entry.bytes / 1e6).toFixed(1))})
              + (entry.tiled ? ' · ' + t('tiled') : '');
            if (entry.showcase_review) {
              const brief = studio.catalog?.showcase_briefs?.find(
                item => item.id === entry.showcase_review.brief);
              small.textContent += ' · ' + t('Reviewed {brief}', {brief: brief?.label ? t(brief.label) : entry.showcase_review.brief})
                + ' · ' + (entry.showcase_review.verdict === 'ready' ? t('ready') : t('needs work'));
            }
            label.appendChild(doc.createElement('br'));
            label.appendChild(small);
            const download = doc.createElement('a');
            download.className = 'btn btn-ghost btn-sm';
            download.textContent = t('Download .zip');
            download.href = `/api/worlds/${encodeURIComponent(worldId)}`
              + `/render-studio/download?name=${encodeURIComponent(entry.name)}`;
            if (context.url) download.href = context.url(download.getAttribute('href') || download.href);
            // A download, not a page: the desktop window saves it through its
            // own save dialog, under the name the server gives it.
            download.download = '';
            const actions = doc.createElement('div');
            actions.className = 'render-list-actions';
            if (entry.viewable) {
              const view = doc.createElement('button');
              view.type = 'button';
              view.className = 'btn btn-primary btn-sm';
              view.textContent = t('View');
              view.dataset.renderView = entry.name;
              actions.appendChild(view);
            }
            if (entry.tiltable) {
              const tilt = doc.createElement('button');
              tilt.type = 'button';
              tilt.className = 'btn btn-ghost btn-sm';
              tilt.textContent = t('Tilted view');
              tilt.title = t('Adjust the tilt, relief height and side shading of this artwork.');
              tilt.setAttribute('aria-haspopup', 'dialog');
              tilt.setAttribute('aria-controls', 'oblique-dialog');
              tilt.dataset.renderOblique = entry.name;
              actions.appendChild(tilt);
            }
            actions.appendChild(download);
            if (entry.viewable) {
              // Every layer of the sheet in one Photoshop document, written
              // when asked for: a tiled 16K render has no whole layers.
              const layered = doc.createElement('a');
              layered.className = 'btn btn-ghost btn-sm';
              layered.textContent = t('Download .psd');
              layered.title = t('Layered Photoshop file (.psd): every layer of this render with its name, opacity and blend mode, and the finished sheet.');
              layered.href = `/api/worlds/${encodeURIComponent(worldId)}`
                + `/render-studio/psd?name=${encodeURIComponent(entry.name)}`;
              if (context.url) layered.href = context.url(layered.getAttribute('href') || layered.href);
              layered.download = '';
              layered.dataset.renderPsd = entry.name;
              actions.appendChild(layered);
            }
            row.append(label, actions);
            host.appendChild(row);
          });
          if (!renders.length) {
            // An empty list used to be an empty box, which read the same as a
            // list that had failed to load.
            const empty = doc.createElement('div');
            empty.className = 'empty-state';
            const note = doc.createElement('p');
            // Scene Studio lists a scene's own bundles, not a world's.
            note.textContent = context.sceneOnly ? t('No render bundles for this scene yet.')
              : t('No render bundles for this world yet.');
            empty.appendChild(note);
            host.appendChild(empty);
          }
          return renders;
        } catch (error) {
          if (currentWorld(version, listVersion, worldId)) {
            host.textContent = error.message;
          }
          return [];
        }
      }

      function handleListClick(event) {
        const tilt = event.target.closest?.('[data-render-oblique]');
        if (tilt) {
          const tilted = studio.renders.get(tilt.dataset.renderOblique);
          if (tilted) obliqueCamera?.open({ ...tilted, title: bundleTitle(tilted) }, tilt);
          return;
        }
        const button = event.target.closest?.('[data-render-view]');
        const entry = button && studio.renders.get(button.dataset.renderView);
        if (entry) viewOutput(entry);
      }

      function showOblique(entry, report, worldId) {
        // Its own catalog entry rather than a variant of the plan sheet: they
        // are not the same picture, and only one of them has a scale.
        const url = `/api/worlds/${encodeURIComponent(worldId)}`
          + `/render-studio/oblique?name=${encodeURIComponent(entry.name)}`
          + `&t=${Date.now()}`;
        const viewId = `render_studio_oblique:${entry.name}`;
        const view = {
          id: viewId,
          group: 'cartography',
          title: t('{title} · tilted view', { title: viewTitle(entry) }),
          description: [report.statement, ...(report.notes || [])].join(' '),
          kind: 'render',
          layout: 'world-map',
          coordinates: null,
          inspectable: false,
          available: true,
          url,
          original_url: url,
          download_name: `${entry.name}_oblique.png`,
          original_download_name: `${entry.name}_oblique.png`,
          resolution: {
            selector: false,
            mode: 'render_studio_oblique',
            source_dimensions: report.size || null,
            note: 'An oblique picture of the finished sheet. Nothing on it is '
              + 'measurable off the page.',
            honesty: { notice: report.statement,
                       simulation: entry.simulation || {} },
          },
        };
        state.mapCatalog ||= [];
        const index = state.mapCatalog.findIndex(item => item.id === viewId);
        if (index >= 0) state.mapCatalog[index] = view;
        else state.mapCatalog.push(view);
        setWorkbenchOpen(null, false);
        selectMapView(viewId);
      }

      /* A bundle as a reader names it, its style and size ("Full colour ·
         1K"): its file name is a hash ("full-1024px-f1d5…") and was the
         only name the list and the tilted view showed. */
      function bundleTitle(entry) {
        const base = (studio.catalog?.bases || [])
          .find(item => item.id === entry.base)?.label
          || entry.base || 'Custom';
        const width = Math.max(Number(entry.resolution?.width || 0), Number(entry.resolution?.height || 0));
        const size = width >= 1024 ? `${Math.round(width / 1024)}K` : `${width}px`;
        return `${t(base)} · ${size}`;
      }

      function viewTitle(entry) {
        return `Render Studio · ${bundleTitle(entry)}`;
      }

      function viewOutput(entry) {
        if (context.viewOutput) return context.viewOutput(entry);
        if (!state.activeWorldId || !entry?.name || !entry.viewable) return;
        const encodedWorld = encodeURIComponent(state.activeWorldId);
        const encodedName = encodeURIComponent(entry.name);
        const url =
          `/api/worlds/${encodedWorld}/render-studio/view?name=${encodedName}`;
        const viewId = `render_studio:${entry.name}`;
        const simulation = entry.simulation || {};
        const view = {
          id: viewId,
          group: 'cartography',
          title: viewTitle(entry),
          description: entry.statement
            || 'A finished Render Studio composition.',
          kind: 'render',
          layout: entry.coordinates?.space === 'local' || entry.layers?.some(id => id === 'scene' || id === 'scene_grid')
            ? 'scene-sheet' : 'world-map',
          coordinates: entry.coordinates || null,
          inspectable: false,
          available: true,
          url,
          original_url: url,
          download_name: `${entry.name}.png`,
          original_download_name: `${entry.name}.png`,
          resolution: {
            selector: false,
            mode: 'render_studio_composite',
            source_dimensions: entry.resolution || null,
            simulation_dimensions: {
              width: simulation.columns,
              height: simulation.rows,
            },
            km_per_cell: simulation.km_per_cell,
            note: 'This is already the finished Render Studio drawing.',
            honesty: { notice: entry.statement, simulation },
          },
        };
        state.mapCatalog ||= [];
        const index = state.mapCatalog.findIndex(item => item.id === viewId);
        if (index >= 0) state.mapCatalog[index] = view;
        else state.mapCatalog.push(view);
        setWorkbenchOpen(null, false);
        selectMapView(viewId);
      }

      async function open() {
        const version = ++openVersion;
        const previewAtOpen = previewVersion;
        try {
          await loadCatalog();
          if (!initialized || version !== openVersion) return;
          renderControls();
          await documents?.open();
          await refreshPlan();
          if (!initialized || version !== openVersion) return;
          // The sheet is drawn and laid on the stage as the studio opens:
          // every change after this repaints the canvas it is made on.
          if (!context.sceneOnly && state.activeWorldId && !stageDismissed
              && previewVersion === previewAtOpen) {
            // Drawn where it is, so the panel stays on the task it opened on.
            const drawn = await runPreview(null, null);
            if (drawn && initialized && version === openVersion
                && doc.getElementById?.('render-studio')?.open) openPreviewStage(false);
          }
          await loadList();
        } catch (error) {
          const progress = doc.getElementById?.('render-progress');
          if (progress && initialized && version === openVersion) {
            progress.textContent = error.message;
          }
        }
      }

      function render() {
        renderControls();
      }

      /* A language switch says the studio again: its controls and saved
         renders are drawn with t() and kept the language they were drawn
         in, and so did the title of a render shown on the map. The
         listener captures, so it runs before the map's own (map-catalog.js
         sayActiveMapNames, on the same window) reads that title. */
      const RENDER_VIEW = 'render_studio:';
      function sayAgain() {
        (state.mapCatalog || []).forEach(view => {
          const entry = String(view?.id || '').startsWith(RENDER_VIEW)
            ? studio.renders?.get?.(view.id.slice(RENDER_VIEW.length)) : null;
          if (entry) view.title = viewTitle(entry);
        });
        const panel = doc.getElementById?.('render-studio');
        if (!panel?.open || !studio.catalog) return;
        renderControls();
        void loadList().catch(() => []);
      }

      //: The tasks whose changes the composed preview shows.
      const PREVIEW_TASKS = new Set(['look', 'layers', 'export']);

      /* The preview in a dock that stays at the top of its task while the
         controls under it scroll: editing a layer low in the list scrolled
         the picture out of sight (fresh-eyes walk, Delta V16). Its head
         folds it away, and carries Larger preview to every task. The live
         canvas and the furniture handles sit over the picture inside it. */
      function previewDock(image) {
        const dock = doc.createElement('div');
        dock.id = 'render-preview-dock';
        dock.className = 'render-preview-dock';
        const head = doc.createElement('div');
        head.className = 'render-preview-dock-head';
        const title = doc.createElement('span');
        title.textContent = t('Preview');
        title.dataset.i18n = 'Preview';
        const fold = doc.createElement('button');
        fold.type = 'button';
        fold.id = 'btn-render-preview-fold';
        fold.className = 'btn btn-ghost btn-sm';
        fold.setAttribute('aria-controls', 'render-preview-img');
        head.append(title, fold);
        // The dock shows only with a picture in it, so the button no longer
        // waits on a drawn preview to unhide it.
        const larger = doc.getElementById('btn-render-preview-large');
        if (larger) {
          larger.classList.remove('hidden');
          head.append(larger);
        }
        dock.append(head, image);
        showPreviewFold(false, dock, fold);
        return dock;
      }

      function showPreviewFold(folded, dock, fold) {
        dock.classList.toggle('is-folded', folded);
        fold.setAttribute('aria-expanded', String(!folded));
        fold.textContent = folded ? t('Show') : t('Hide');
        fold.title = folded ? t('Show the preview above the controls')
          : t('Fold the preview away to give the controls the room');
      }

      function togglePreviewFold() {
        const dock = doc.getElementById?.('render-preview-dock');
        const fold = doc.getElementById?.('btn-render-preview-fold');
        if (!dock || !fold) return;
        const folded = !dock.classList.contains('is-folded');
        showPreviewFold(folded, dock, fold);
        // A live preview is not redrawn while out of sight; catch it up.
        if (!folded && live?.active()) live.update({ redraw: true });
      }

      function selectTask(name, focus = false) {
        const panel = doc.getElementById?.('render-studio');
        const tabs = panel?.querySelectorAll?.('[data-render-task]');
        if (!tabs?.length) return;
        for (const tab of tabs) {
          const active = tab.dataset.renderTask === name;
          tab.setAttribute('aria-selected', String(active));
          tab.tabIndex = active ? 0 : -1;
          if (active && focus) tab.focus();
        }
        for (const view of panel.querySelectorAll('[data-render-task-view]')) {
          view.hidden = view.dataset.renderTaskView !== name;
        }
        /* The preview goes with the tabs whose changes it shows: kept under
           Export, a colour or a coast style changed under Layers painted a
           picture nobody could see (fresh-eyes walk, Delta V16). */
        const preview = doc.getElementById?.('render-preview-img');
        const dock = preview?.closest?.('.render-preview-dock') || preview;
        const home = panel.querySelector(`[data-render-task-view="${name}"]`);
        // Only from one task's top to another's: the larger preview and an
        // art direction being tried keep the picture they show.
        const room = name === 'artwork' ? previewStageRoom() : null;
        const showsPreview = PREVIEW_TASKS.has(name) || (room && !room.beside);
        if (dock && home && showsPreview && dock.parentElement !== home
            && dock.parentElement?.matches?.('[data-render-task-view]')) {
          const canvas = doc.getElementById?.('render-preview-live');
          home.prepend(dock);
          if (canvas && dock === preview) preview.after(canvas);
        }
      }

      function setupTasks(panel) {
        // Scene Studio already supplies its own canvas and contextual tasks.
        if (context.sceneOnly || !doc.createElement || !panel.querySelector) return;
        const fieldset = doc.getElementById('render-composition-controls');
        const body = panel.querySelector('.render-studio-body');
        if (!fieldset || !body) return;
        let nav = panel.querySelector('.render-task-tabs');
        if (!nav) {
          panel.classList.add('render-task-workspace');
          nav = doc.createElement('div');
          nav.className = 'render-task-tabs';
          nav.setAttribute('role', 'tablist');
          nav.setAttribute('aria-label', t('Render Studio tasks'));
          body.insertBefore(nav, fieldset);
          const original = [...fieldset.children];
          const views = {};
          for (const [name, label] of [['look', 'Look'], ['layers', 'Layers'], ['artwork', 'Artwork'], ['export', 'Export']]) {
            const tab = doc.createElement('button');
            tab.type = 'button'; tab.id = `render-task-${name}`;
            tab.dataset.renderTask = name; tab.textContent = t(label); tab.dataset.i18n = label;
            tab.setAttribute('role', 'tab');
            tab.setAttribute('aria-controls', `render-task-view-${name}`);
            nav.append(tab);
            const view = doc.createElement('section');
            view.id = `render-task-view-${name}`; view.dataset.renderTaskView = name;
            view.className = 'render-task-view'; view.tabIndex = 0;
            view.setAttribute('role', 'tabpanel');
            view.setAttribute('aria-labelledby', tab.id);
            views[name] = view; fieldset.append(view);
          }
          let task = 'look';
          // A heading is read by its message, not its words, which may
          // already be in the reader's language.
          const heading = child => child.dataset?.i18n || child.textContent;
          for (const child of original) {
            if (child.matches('h5') && heading(child).includes('Included export layers')) task = 'layers';
            if (child.matches('.render-object-editor')) task = 'artwork';
            if (child.matches('h5') && heading(child).includes('Textures')) task = 'look';
            if (child.id === 'render-warnings') task = 'export';
            if (child.querySelector('#btn-render-preview')) {
              child.classList.add('render-task-actions'); fieldset.append(child);
            } else if (child.id === 'render-honesty') {
              const details = doc.createElement('details');
              details.className = 'render-resolution-details';
              const summary = doc.createElement('summary'); summary.dataset.i18n = 'Render and simulation resolution'; summary.textContent = t('Render and simulation resolution');
              details.append(summary, child); views.export.append(details);
            } else {
              views[task].append(child);
            }
          }
          const estimate = doc.getElementById('render-estimate');
          if (estimate) views.export.prepend(estimate);
          const preview = doc.getElementById('render-preview-img');
          if (preview) views.export.prepend(previewDock(preview));
          const documents = body.querySelector('.map-document-controls');
          if (documents) {
            const details = doc.createElement('details'); details.className = 'render-document-details';
            const summary = doc.createElement('summary'); summary.dataset.i18n = 'Map document & saved versions'; summary.textContent = t('Map document & saved versions');
            documents.before(details); details.append(summary, documents);
            // Undo, Redo and Save end nearly every task, so they stay in sight
            // between the documents and the tabs rather than behind the
            // disclosure (opened on a phone, it left the task ~30px of room).
            // Scene Studio keeps them in its document bar for the same reason.
            const history = documents.querySelector('.render-command-history');
            const save = doc.getElementById('btn-map-document-save');
            if (history) {
              history.classList.add('render-task-commands');
              if (save) history.querySelector('.btn-row')?.append(save);
              details.after(history);
            }
          }
          // Keep render actions outside the scrolling options. On short
          // windows the document/history/task chrome can exceed the room
          // left for a tab; its minimum height must not clip the footer.
          const scroll = doc.createElement('div');
          scroll.className = 'render-task-scroll';
          const actions = fieldset.querySelector('.render-task-actions');
          for (const child of [...body.children]) scroll.append(child);
          body.append(scroll);
          if (actions) body.append(actions);
          selectTask('look');
        }
        const edit = doc.getElementById('edit-artwork');
        if (edit) {
          edit.disabled = false;
          listen(edit, 'click', () => selectTask('artwork', true));
        }
        for (const tab of nav.querySelectorAll('button')) {
          listen(tab, 'click', () => selectTask(tab.dataset.renderTask));
          listen(tab, 'keydown', event => {
            const tabs = [...nav.querySelectorAll('button')];
            let index = tabs.indexOf(tab);
            if (event.key === 'ArrowRight') index = (index + 1) % tabs.length;
            else if (event.key === 'ArrowLeft') index = (index + tabs.length - 1) % tabs.length;
            else if (event.key === 'Home') index = 0;
            else if (event.key === 'End') index = tabs.length - 1;
            else return;
            event.preventDefault(); selectTask(tabs[index].dataset.renderTask, true);
          });
        }
        // <details> creates an anonymous content box in WebViews. Anchor the
        // body below the measured heading instead of relying on flex there.
        const win = doc.defaultView;
        const measure = () => {
          const height = [...panel.children]
            .filter(child => child.matches('summary, .world-tool-ledge'))
            .reduce((sum, child) => sum + child.getBoundingClientRect().height, 0);
          panel.style.setProperty('--render-task-head', `${height}px`);
        };
        if (win?.ResizeObserver && win?.MutationObserver) {
          const resize = new win.ResizeObserver(measure);
          const observe = () => {
            for (const child of panel.children) if (child.matches('summary, .world-tool-ledge')) resize.observe(child);
            measure();
          };
          const mutation = new win.MutationObserver(observe);
          mutation.observe(panel, {childList: true}); observe();
          stopTaskLayout = () => { resize.disconnect(); mutation.disconnect(); };
        }
      }

      function init() {
        if (initialized) return controller;
        const panel = doc.getElementById?.('render-studio');
        if (!panel) return controller;
        initialized = true;
        obliqueCamera?.init();
        setupTasks(panel);
        listen(doc.defaultView, 'atlas:interface-language-changed', sayAgain, { capture: true });
        // Scene Studio already awaits open() for each document. A second
        // open from the details toggle would supersede that promise and
        // mark the desk ready before the saved composition had arrived.
        if (!context.sceneOnly) listen(panel, 'toggle', () => {
          if (panel.open) open();
          // Render Studio closing takes its stage with it.
          else { closePreviewStage(false); stageDismissed = false; }
        });
        const refitStage = () => { placePreviewStage(); fitStageImage(); };
        listen(doc, 'atlas:map-panels-placed', refitStage);
        listen(doc.defaultView, 'resize', () => {
          refitStage();
          if (previewStageOpen() && live?.active()) live.update({sizeOnly: true});
        });
        // A new sheet (another size, a regional window) refits the stage.
        listen(doc.getElementById?.('render-preview-img'), 'load', fitStageImage);
        listen(doc.getElementById?.('render-resolution'), 'change', event => {
          const before = payload();
          studio.resolution = event.target.value;
          refreshPlan();
          record('change output size', before);
        });
        listen(doc.getElementById?.('render-base'), 'change', event => {
          const before = payload();
          studio.base = event.target.value;
          studio.layers = baseDefaults(studio.base);
          renderControls();
          if (recipes) recipes.update();
          else refreshPlan();
          record('change starting style', before);
        });
        const detail = doc.getElementById?.('render-detail');
        listen(detail, 'input', () => {
          if (detailBefore === null) detailBefore = payload();
          studio.detail = Number(detail.value);
          const output = doc.getElementById?.('render-detail-val');
          if (output) {
            output.textContent = studio.detail > 0
              ? t('{value} — invented grain', {value: decimalText(studio.detail.toFixed(2))})
              : t('off');
          }
        });
        listen(detail, 'change', () => {
          const before = detailBefore || payload();
          detailBefore = null;
          refreshPlan();
          record('change decorative detail', before);
        });
        listen(doc.getElementById?.('btn-render-preview'), 'click', () => runPreview());
        listen(doc.getElementById?.('btn-render-preview-large'), 'click', () => openPreviewStage());
        listen(doc.getElementById?.('btn-render-preview-fold'), 'click', togglePreviewFold);
        listen(doc.getElementById?.('render-compare'), 'click', event => {
          comparePreview(event.currentTarget.getAttribute('aria-pressed') !== 'true');
        });
        listen(doc.getElementById?.('btn-render-preview-stage-close'), 'click', () => {
          stageDismissed = true;
          closePreviewStage();
        });
        listen(doc.getElementById?.('btn-render-bundle'), 'click', () => startBundle());
        listen(doc.getElementById?.('btn-render-map-detail'), 'click', () => {
          setWorkbenchOpen(null, false);
          mapDetailSelect?.focus();
        });
        listen(doc.getElementById?.('render-layers'), 'change', handleLayerChange);
        const textures = doc.getElementById?.('render-textures');
        listen(textures, 'input', handleTextureInput);
        listen(textures, 'change', handleTextureChange);
        listen(doc.getElementById?.('render-list'), 'click', handleListClick);
        listen(doc.getElementById?.('btn-object-undo'), 'click', () => commandHistory?.undo());
        listen(doc.getElementById?.('render-history-list'), 'click', event => {
          const step = event.target.closest?.('[data-history-step]');
          if (step) commandHistory?.jump(Number(step.dataset.historyStep));
        });
        listen(doc.getElementById?.('btn-object-redo'), 'click', () => commandHistory?.redo());
        listen(panel, 'keydown', event => {
          if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
          if (event.target?.matches?.('input, textarea, [contenteditable="true"]')) return;
          const key = event.key.toLowerCase();
          const redo = key === 'y' || (key === 'z' && event.shiftKey);
          if (key !== 'z' && key !== 'y') return;
          event.preventDefault();
          if (redo) commandHistory?.redo(); else commandHistory?.undo();
        });
        historyUnsubscribe = commandHistory?.subscribe(renderHistory) || null;
        recipes?.init();
        documents?.init();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        obliqueCamera?.dispose();
        stopTaskLayout?.(); stopTaskLayout = null;
        stopHearingClears?.();
        planVersion += 1;
        previewVersion += 1;
        renderVersion += 1;
        listVersion += 1;
        openVersion += 1;
        if (planTimer) { stopTimer(planTimer); planTimer = null; }
        live?.reset();
        doc.getElementById?.('render-preview-live')?.remove();
        const shown = doc.getElementById?.('render-preview-img');
        if (shown?.style) shown.style.visibility = '';
        stopPolling();
        revokePreview();
        currentFrame = previousFrame = frameWorld = null;
        comparePreview(false);
        recipes?.dispose();
        documents?.dispose();
        historyUnsubscribe?.();
        historyUnsubscribe = null;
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
        baseDefaults,
        renderControls,
        renderTextures,
        refreshPlan,
        note,
        preview: runPreview,
        start: startBundle,
        poll: pollJob,
        loadList,
        viewTitle,
        viewOutput,
        open,
        flush: () => documents?.flush() || Promise.resolve(true),
        history: commandHistory,
        siteSvg: () => recipes?.siteSvg() || '',
        timeOfDay: name => recipes?.timeOfDay?.(name) || false,
        timeOfDayNow: () => recipes?.timeOfDayNow?.() || 'custom',
        lightFires: () => recipes?.lightFires?.() || false,
        generateSite: site => recipes?.generateSite(site),
        generateCave: kind => recipes?.generateCave?.(kind) || false,
        selectObject: id => recipes?.selectObject?.(id) || false,
        moveObject: (id, dx, dy) => recipes?.moveObject?.(id, dx, dy) || false,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
