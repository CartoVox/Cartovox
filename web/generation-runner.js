/* CartoVox generation start, progress, logs, and terminal-state ownership. */
(function attachAtlasGenerationRunner(root, factory) {
  'use strict';
  const presentation = typeof module !== 'undefined' && module.exports
    ? require('./job-presentation.js') : root.AtlasJobPresentation;
  const api = Object.freeze(factory(presentation));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGenerationRunner = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createGenerationRunnerModule(presentation) {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    // The finish says the tier the world was built at, which the job reports.
    const READY_WITHOUT_ATLAS = Object.freeze({
      sketch: 'Sketch world ready — maps, dossier, and lore vault are saved. Create the publication atlas later without re-running the simulation.',
      quick: 'Quick world ready — maps, dossier, and lore vault are saved. Create the publication atlas later without re-running the simulation.',
      full: 'Full world ready — maps, dossier, and lore vault are saved. Create the publication atlas later without re-running the simulation.',
    });
    const PLATES_LATER = Object.freeze({
      sketch: 'Sketch world ready — publication plates can be created later from this saved world.',
      quick: 'Quick world ready — publication plates can be created later from this saved world.',
      full: 'Full world ready — publication plates can be created later from this saved world.',
    });

    // The import as the generator receives it. confirmed_inputs is the
    // review's client-only comparison snapshot and repeats the entire source
    // data URL; the server reads the confirmed interpretation, not this cache.
    function terrainGenerationUpload(upload) {
      if (!upload || typeof upload !== 'object') return upload;
      const {confirmed_inputs, ...payload} = upload;
      return payload;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || globalThis.window || {};
      const AbortControllerType = context.AbortController || globalThis.AbortController;
      const state = context.state || {};
      const elements = context.elements || {};
      const request = context.fetch;
      const sessionStorage = context.sessionStorage;
      const interactionState = context.interactionState;
      const duration = context.formatDuration || (seconds => `${seconds}s`);
      const setIntervalFn = context.setInterval || setInterval;
      const clearIntervalFn = context.clearInterval || clearInterval;
      const logError = context.logError || (() => {});
      let initialized = false;
      let namingPending = false;
      let operationVersion = 0;
      let pollVersion = 0;
      let activeTimers = { tick: null, poll: null };
      let activePollRequest = null;
      const drawingHolds = new Set();

      function changesOpenWorld(kind) {
        // A large map writes only its file: the open map keeps drawing and
        // is not opened again when it is done.
        return !presentation.describe({ kind }).sheets
          && !['atlas_pdf', 'animation_export', 'large_map_export'].includes(kind);
      }

      function holdDrawing(worldId) {
        if (!initialized || !worldId || state.activeWorldId !== worldId) return () => {};
        const resume = context.pauseMapDrawing?.();
        if (typeof resume !== 'function') return () => {};
        const hold = { worldId, release() {
          if (!drawingHolds.delete(hold)) return;
          resume();
        } };
        drawingHolds.add(hold);
        return hold.release;
      }

      function releaseDrawingAfterWorldSwitch() {
        for (const hold of drawingHolds) {
          if (hold.worldId !== state.activeWorldId) hold.release();
        }
      }

      function abortPendingPoll() {
        activePollRequest?.abort();
      }

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function formatDuration(seconds) {
        return duration(seconds);
      }

      /* A frame of the world as it is being built. The same stage can be
         reported by several polls, so the image is only re-fetched when the
         file it points at actually changes. */
      let shownPreview = '';

      function showLivePreview(worldId, frame) {
        const figure = node('generation-preview');
        if (!figure) return;
        if (!frame || !frame.file || !worldId) return;
        const key = `${worldId}:${frame.file}`;
        if (key === shownPreview) return;
        shownPreview = key;
        // Every frame is provisional (world/live_preview.py): the caption
        // says what it shows, that it is provisional and how far it has come.
        const picture = presentation.livePicture(frame);
        const image = node('generation-preview-image');
        if (image) {
          /* One template literal, not two joined: the endpoint contract reads
             these literally, and a split path normalises to a route that does
             not exist. */
          const id = encodeURIComponent(worldId);
          image.src = `/api/worlds/${id}/file/${frame.file}?frame=${Date.now()}`;
          image.alt = picture.alt;
        }
        const label = node('generation-preview-label');
        if (label) label.textContent = picture.label;
        const tag = node('generation-preview-tag');
        if (tag) tag.textContent = picture.tag;
        const note = node('generation-preview-note');
        if (note) note.textContent = picture.note;
        figure.classList.remove('hidden');
      }

      /* Each poll, told to whoever else is watching the build. The workbench
         (build-workbench.js) lets an author stage edits over the stages that
         already exist; it needs every frame and the moment the build ends,
         and has no business inside this poll. A listener that throws cannot
         reach it either. */
      function announceStatus(worldId, kind, data) {
        const Event = context.CustomEvent || globalThis.CustomEvent;
        if (typeof doc.dispatchEvent !== 'function' || typeof Event !== 'function') return;
        try {
          doc.dispatchEvent(new Event('cartovox:build-status', {
            detail: {
              worldId, kind, status: data.status, progress: data.progress,
              currentStep: data.current_step || '', frame: data.live_preview || null,
            },
          }));
        } catch (error) {
          logError('Build status listener failed:', error);
        }
      }

      /* A build that ends while the window is behind another says so through
         the operating system (the web Notification API). The desktop app has
         no such bridge -- pywebview offers none and its WebKit view has no
         Notification -- and its window title already shows the build's
         percentage and a tick, so it is left alone there. Permission is
         asked once, when a build is started, and never again after a no. */
      const tr = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const notifications = () => (win.pywebview ? null : (context.Notification || win.Notification || null));

      function askToNotify() {
        const Notice = notifications();
        if (!Notice || Notice.permission !== 'default') return;
        try {
          Promise.resolve(Notice.requestPermission?.()).catch(() => {});
        } catch (_error) { /* an older browser's callback form: nothing to do */ }
      }

      function notifyBuildEnd(finished, worldId, detail) {
        const Notice = notifications();
        if (!Notice || Notice.permission !== 'granted') return null;
        // Only when the author is looking elsewhere.
        if (!doc.hidden && doc.hasFocus?.() !== false) return null;
        const world = (state.savedWorlds || []).find(row => row?.id === worldId);
        const title = world?.name
          ? tr(finished ? '{name} is ready' : '{name} stopped building', { name: world.name })
          : tr(finished ? 'The world is ready' : 'The build stopped');
        try {
          const notice = new Notice(title, { body: String(detail || ''), tag: 'cartovox-build' });
          notice.onclick = () => {
            win.focus?.();
            notice.close?.();
          };
          return notice;
        } catch (error) {
          logError('Build notification failed:', error);
          return null;
        }
      }

      function hideLivePreview() {
        shownPreview = '';
        node('generation-preview')?.classList.add('hidden');
      }

      function presentJob(job) {
        const copy = presentation.describe(job);
        if (copy.sheets) context.setGenerationRecipeNote?.(null);
        const title = node('modal-title');
        if (title) title.textContent = copy.title;
        if (elements.generationModal) {
          elements.generationModal.dataset.jobKind = job.kind || 'generation';
          elements.generationModal.dataset.jobDestination = copy.destination;
          elements.generationModal.dataset.jobWorldId = job.world_id || '';
          // A finished large map's file: Details' Download saves it.
          elements.generationModal.dataset.jobFileUrl = copy.file?.url || '';
          elements.generationModal.dataset.jobFileName = copy.file?.name || '';
        }
        if (elements.btnViewGeneratedWorld) {
          elements.btnViewGeneratedWorld.textContent = copy.openLabel;
        }
        // A finished card restored after reload has no active transcript
        // poll. Its Details dialog must still describe the saved result.
        if (copy.sheets && job.status === 'completed') {
          if (elements.generationStepText) elements.generationStepText.textContent = copy.completed;
          if (elements.generationClock) {
            elements.generationClock.textContent = t('finished in {time}', { time: formatDuration(job.elapsed || 0) });
          }
          if (elements.generationProgressBar) {
            elements.generationProgressBar.style.width = '100%';
            elements.generationProgressBar.classList.remove('working');
            elements.generationProgressBar.classList.remove('failed');
          }
          if (elements.generationModal) elements.generationModal.dataset.interactionState = 'completed';
          elements.btnViewGeneratedWorld?.classList?.remove('hidden');
          setCancellationAvailable(false);
        }
        return copy;
      }

      function logAtEnd(term) {
        return term.scrollTop + term.clientHeight >= term.scrollHeight - 24;
      }

      /* The finish redraws the window round the log (the picture, the
         closing line, "Open the map"), which can leave a log that was
         following its last line short of it; it is followed again once
         the window has settled. */
      function keepLogAtEnd(pinned) {
        const term = elements.generationLogTerminal;
        if (!term || !pinned) return;
        term.scrollTop = term.scrollHeight;
        win.requestAnimationFrame?.(() => { term.scrollTop = term.scrollHeight; });
      }

      function appendLogLines(lines) {
        if (!lines?.length || !elements.generationLogTerminal) return;
        const term = elements.generationLogTerminal;
        const pinned = logAtEnd(term);
        const fragment = doc.createDocumentFragment();
        lines.forEach(line => {
          const row = doc.createElement('div');
          row.className = 'log-line';
          row.textContent = line;
          fragment.appendChild(row);
        });
        term.appendChild(fragment);
        if (pinned) term.scrollTop = term.scrollHeight;
      }

      /* A queued run says what it waits behind, how long it has waited and
         where to see that work, in place of a clock frozen at "elapsed 0s".
         ``queue`` is presentation.queueText's answer, or null once it runs. */
      function setQueue(queue) {
        const line = elements.generationQueue || doc.getElementById?.('generation-queue');
        const text = elements.generationQueueText || doc.getElementById?.('generation-queue-text');
        const show = elements.btnGenerationQueueShow || doc.getElementById?.('btn-generation-queue-show');
        line?.classList?.toggle('hidden', !queue);
        if (!queue) return;
        if (elements.generationStepText) elements.generationStepText.textContent = queue.step;
        if (elements.generationClock) {
          elements.generationClock.textContent = presentation.queueText(
            { status: 'queued', queue: { waited: queue.waited } }, formatDuration).clock;
        }
        if (text) text.textContent = queue.note;
        if (show) {
          show.hidden = !queue.link;
          if (queue.link) show.dataset.queueShow = queue.link.target;
        }
      }

      // The time left as the job states it: ``estimate`` is {eta, range,
      // confidence}, the band and confidence as world/progress.py sends them.
      function setClock(percent, elapsed, eta, estimate = {}) {
        const parts = [
          `${Math.round(percent)}%`,
          t('elapsed {time}', { time: formatDuration(elapsed) }),
          ...presentation.timeLeft({
            eta, progress: percent, eta_range: estimate.range,
            eta_confidence: estimate.confidence,
          }, formatDuration, interactionState?.estimateConfidence),
        ];
        if (elements.generationClock) {
          elements.generationClock.textContent = parts.join('  ·  ');
        }
      }

      // "Worker active 3s ago · using 7.9 GB · 6.1 GB free of 32 GB" — and a
      // warning when free memory has run out (every step is then many times
      // slower) or when the run has said nothing for minutes.

      function formatGigabytes(bytes) {
        const value = Number(bytes || 0) / 1e9;
        return `${value >= 10 ? value.toFixed(0) : decimalText(value.toFixed(1))} GB`;
      }

      function describeHealth(worker) {
        if (!worker || typeof worker !== 'object') return null;
        const idle = Math.max(0, Number(worker.idle_seconds || 0));
        const rss = Number(worker.rss_bytes || 0);
        const app = Number(worker.app_bytes || 0);
        const build = Number(worker.worker_bytes || 0);
        const windowBytes = worker.window_bytes === null || worker.window_bytes === undefined
          ? null : Number(worker.window_bytes);
        const available = Number(worker.available_bytes || 0);
        const total = Number(worker.total_bytes || 0);
        const parts = [
          idle < 5 ? 'Worker active now'
            : `Worker last reported ${formatDuration(Math.round(idle))} ago`,
        ];
        // The whole app as the system's monitor counts it, the build's share
        // beside it; the worker alone was half of what Task Manager showed.
        // Freed memory the build keeps for reuse (Windows) is said as such:
        // it is handed back when the machine runs short.
        const parked = Number(worker.parked_bytes || 0);
        const kept = parked >= 0.5e9 ? `, ${formatGigabytes(parked)} of it kept for reuse` : '';
        if (app > 0 && windowBytes !== null) {
          parts.push(`CartoVox using ${formatGigabytes(app)} (build ${formatGigabytes(build)}${kept}, `
            + `window ${formatGigabytes(windowBytes)})`);
        } else if (build > 0) parts.push(`using ${formatGigabytes(build)}${kept}`);
        else if (rss > 0) parts.push(`using ${formatGigabytes(rss)}`);
        if (total > 0) {
          parts.push(`${formatGigabytes(available)} free of ${formatGigabytes(total)}`);
        }
        const warning = presentation.workerWarning(worker);
        return { text: parts.join(' · ') + (warning ? `. ${warning}` : ''), warning: Boolean(warning) };
      }

      function setHealth(worker, running = true) {
        const line = node('generation-health');
        if (!line) return;
        const health = running ? describeHealth(worker) : null;
        if (!health) {
          line.classList?.add('hidden');
          line.textContent = '';
          line.classList?.remove('is-warning');
          return;
        }
        line.textContent = health.text;
        line.classList?.toggle('is-warning', health.warning);
        line.classList?.remove('hidden');
      }

      function setCancellationAvailable(available, atlasPhase = false) {
        const button = elements.btnCancelGeneration;
        if (available && elements.generationModal) {
          elements.generationModal.dataset.interactionState = 'loading';
        }
        node('btn-work-elsewhere')?.classList?.toggle('hidden', !available);
        const note = node('generation-operation-note');
        if (note) {
          note.textContent = available
            ? atlasPhase
              ? t('Stop saves the plates drawn so far; the rest can follow later.')
              : t('Cancel stops after the current safe simulation unit.')
            : '';
        }
        if (!button) return;
        button.classList?.toggle('hidden', !available);
        button.hidden = !available;
        interactionState?.setDisabled?.(
          button, !available,
          'Cancellation becomes available after a run starts.');
        button.setAttribute?.('aria-hidden', available ? 'false' : 'true');
        button.textContent = atlasPhase ? t('Stop after this plate') : t('Cancel run');
      }

      function clearTimers(timers = activeTimers) {
        if (timers.tick !== null) clearIntervalFn(timers.tick);
        if (timers.poll !== null) clearIntervalFn(timers.poll);
        if (timers === activeTimers) {
          activeTimers = { tick: null, poll: null };
        }
      }

      function invalidatePoll() {
        pollVersion += 1;
        abortPendingPoll();
        activePollRequest = null;
        clearTimers();
      }

      function resetStartFailure(error) {
        presentJob({ kind: 'generation', status: 'failed' });
        state.isGenerating = false;
        state.activeJobId = null;
        state.cancelWhenStarted = false;
        setCancellationAvailable(false);
        elements.generationProgressBar?.classList?.remove('working');
        elements.generationProgressBar?.classList?.add('failed');
        if (elements.generationModal) {
          elements.generationModal.dataset.interactionState = 'failed';
        }
        if (elements.generationStepText) {
          elements.generationStepText.textContent =
            t('Could not start the run: {error}. No world was replaced; your recipe remains available.', { error: error.message });
        }
        context.setGenerationRecipeNote?.(state.rememberedRecipe);
      }

      async function refreshArchive() {
        try {
          await context.loadArchive?.();
        } catch (error) {
          // A finished run stays finished even if the Library refresh needs a
          // later retry. Do not turn a terminal job back into a spinning one.
          logError('Failed to refresh Library after generation:', error);
        }
      }

      function invokeHook(hook, data, label) {
        try {
          hook?.(data);
        } catch (error) {
          logError(`Generation ${label} hook failed:`, error);
        }
      }

      /* A map whose coastline has not been confirmed cannot be generated
         from, and an author who wanted an ordinary world had no way to say
         so: Generate jumped to Advanced settings, landed on the settings
         sheet instead of the review panel it was pointing at, and left the
         map attached. Ask instead. Removing it returns true and the run
         continues; keeping it leaves the author where they pressed, beside
         the row that names the map and the button that opens its review. */
      async function resolveUncheckedImport() {
        const upload = state.terrainImportUpload;
        const name = upload?.name || t('The imported map');
        const remove = await context.requestConfirmation?.({
          eyebrow: 'Foundation map',
          title: 'Remove the map and generate an ordinary world?',
          description: t('{name} is still attached to Create, and its coastline has not been confirmed, so no world can be built on it yet. Remove it to generate from your current settings alone, or keep it and check the coastline first.', { name }),
          confirmLabel: 'Remove map and generate',
        });
        if (remove) {
          context.clearTerrainImport?.();
          return true;
        }
        // Kept. Answering "no" to a question is not a request to be moved to
        // another workspace, so point at the foundation row standing above
        // the button they pressed; Review map is the next step from there.
        const status = node('terrain-heightfield-status');
        if (status) {
          status.textContent = t('Check the coastline preview and choose “Use this coastline” before generating — or remove the map.');
        }
        // Straight to the confirmation this is waiting for. It used to
        // scroll to the foundation row and focus its "Review map" button,
        // which only pointed at the panel below; reviewImportMap lands on
        // the control that clears the block.
        context.reviewImportMap?.();
        return false;
      }

      async function start(seed, preset, options = {}) {
        if (!initialized || namingPending) return false;
        if (state.isGenerating) {
          elements.generationModal?.classList?.remove('hidden');
          return false;
        }
        // Placing the map or adding a guide reads it again without losing
        // its confirmation; a build pressed meanwhile waits for that reading.
        if (state.terrainImportUpload?.confirm_pending) await context.importSettled?.();
        if (state.terrainImportUpload
            && !state.terrainImportUpload.interpretation?.confirmed
            && !await resolveUncheckedImport()) {
          return false;
        }
        // Remembered inputs from an earlier session are asked about once.
        if (context.confirmRemembered && !await context.confirmRemembered()) return false;
        if (!initialized || state.isGenerating) return false;
        askToNotify();

        const imported = state.terrainImportUpload;
        // The Build step's "Name this world"; blank keeps the generated name.
        const typedName = String(node('create-world-name')?.value || '')
          .split(/\s+/).filter(Boolean).join(' ').slice(0, 120);
        // A world made from a Deep Time era is named in that era's own review
        // (geologic-history.js), blank for a generated name: Create's field
        // belongs to the build Create starts, and held the last world's name.
        const chosenName = typeof options.worldName === 'string'
          ? options.worldName.split(/\s+/).filter(Boolean).join(' ').slice(0, 120) : null;
        if (imported && context.requestTextInput) {
          namingPending = true;
          let answer;
          try {
            answer = await context.requestTextInput({
              title: 'Name your world',
              description: 'Give your map a name. Leave it blank for a generated name.',
              initial: typedName || imported.world_name || imported.drawn?.world_name || '',
              confirmLabel: 'Build world',
            });
          } finally { namingPending = false; }
          if (answer === null || !initialized || imported !== state.terrainImportUpload) return false;
          imported.world_name = String(answer || '').trim().slice(0, 120);
        }

        const version = ++operationVersion;
        state.isGenerating = true;
        state.cancelWhenStarted = false;
        const normalizedSeed = context.seedValue?.(seed);
        seed = normalizedSeed === null || normalizedSeed === undefined
          ? 60613 : normalizedSeed;
        preset = String(preset || state.activePreset || 'balanced');
        state.activeSeed = seed;
        if (elements.headerSeedInput) {
          elements.headerSeedInput.value = String(seed);
        }
        context.syncPresetUI?.(preset);

        // The brief, the Advanced changes, the planet and the tectonic
        // drawing: the same inputs, from the same function, that the
        // candidate search and every preview are drawn from, so the world
        // built is the one its card showed. The server composes them.
        const inputs = context.generationInputs?.() || {};
        const overrides = inputs.overrides || {};
        const overrideCount = Object.keys(overrides).length;
        const candidate = context.chosenCandidate?.(seed) || null;
        const discoveryBox = node('collection-discover');
        const discovering = Boolean(discoveryBox?.checked && !imported
          && !options.foundationHistoryId && !candidate);
        // Switching from Discover to an import, kept era or chosen candidate
        // must not randomize that foundation's seed or leave a rejected build.
        if (discoveryBox && !discovering) discoveryBox.checked = false;
        state.rememberedRecipe = context.rememberGenerationRecipe?.(preset)
          || null;
        context.setGenerationRecipeNote?.(null);
        const atlasNode = node('header-atlas');
        const atlas = atlasNode ? Boolean(atlasNode.checked) : true;
        const atlasOptions = context.collectAtlasOptions?.() || {};
        const tier = (() => {
          const chosen = doc?.querySelector?.(
            'input[name="header-tier"]:checked');
          return ['sketch', 'quick', 'full'].includes(chosen?.value)
            ? chosen.value : 'full';
        })();

        hideLivePreview();
        elements.generationModal?.classList?.remove('hidden');
        presentJob({ kind: 'generation', status: 'running' });
        if (elements.generationModal) {
          elements.generationModal.dataset.interactionState = 'loading';
        }
        if (elements.generationProgressBar) {
          elements.generationProgressBar.style.width = '0%';
          elements.generationProgressBar.classList.add('working');
          elements.generationProgressBar.classList.remove('failed');
        }
        if (elements.generationStepText) {
          elements.generationStepText.textContent = t('Starting the simulation…');
        }
        if (elements.generationSubtitle) {
          elements.generationSubtitle.textContent =
            `${t('Seed {seed}', { seed })} · ${preset}`
            + (options.foundationHistoryId ? ` · ${t('selected deep-time era')}` : '')
            + (overrideCount
              ? ` · ${overrideCount === 1 ? t('1 custom setting') : t('{count} custom settings', { count: overrideCount })}`
              : ` · ${t('preset defaults')}`)
            + (tier === 'full' ? '' : ` · ${tier}`)
            + (atlas ? ` · ${t('{quality} atlas', { quality: atlasOptions.quality })}` : '');
        }
        if (elements.generationClock) {
          elements.generationClock.textContent = `0%  ·  ${t('elapsed {time}', { time: '0s' })}`;
        }
        setHealth(null, false);
        if (elements.generationLogTerminal) {
          elements.generationLogTerminal.innerHTML = '';
        }
        elements.btnViewGeneratedWorld?.classList?.add('hidden');
        setCancellationAvailable(true);

        try {
          // Generation itself is the first use of the live World workbench.
          // Load it before status events so staging is offered from the start.
          await context.prepareWorld?.();
          if (!initialized || version !== operationVersion) return false;
          const response = await request('/api/generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: (Helpers?.jsonRequestBody || JSON.stringify)({
              seed,
              ...(discovering ? { discover_card: true } : {}),
              preset,
              atlas,
              atlas_options: atlasOptions,
              tier,
              memory_profile: node('header-memory-profile')?.value || 'standard',
              brief: inputs.brief ?? null,
              overrides,
              planet_profile: inputs.planet_profile ?? null,
              tectonic_intent: inputs.tectonic_intent ?? null,
              foundation_history_id: options.foundationHistoryId || null,
              terrain_import: terrainGenerationUpload(state.terrainImportUpload),
              ...(imported?.world_name ? { name: imported.world_name }
                : !imported && chosenName !== null ? (chosenName ? { name: chosenName } : {})
                  : !imported && typedName ? { name: typedName } : {}),
              nation_brief: context.nationBriefPayload?.(),
              ...(candidate ? { candidate } : {}),
            }),
          });
          const data = await response.json();
          if (!initialized || version !== operationVersion) return false;
          if (!response.ok) {
            throw new Error(data.error || t('generation request failed'));
          }
          if (Number.isInteger(data.seed) && elements.headerSeedInput) elements.headerSeedInput.value = String(data.seed);
          state.activeJobId = data.world_id || null;
          if (state.cancelWhenStarted && state.activeJobId) {
            // Cancel was pressed while the request was still in flight.
            state.cancelWhenStarted = false;
            request('/api/generate/cancel', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ world_id: state.activeJobId, mode: 'run' }),
            }).catch(error => logError('Held cancellation failed:', error));
          }
          poll(data.world_id || seed, {
            doneText: atlas
              ? 'World generated — maps, illustrated atlas, dossier, and lore vault are ready.'
              : READY_WITHOUT_ATLAS[tier] || READY_WITHOUT_ATLAS.full,
          });
          return data;
        } catch (error) {
          if (!initialized || version !== operationVersion) return false;
          logError('Failed to start generation:', error);
          resetStartFailure(error);
          return false;
        }
      }

      /* Adopt a job that another first-party route has already started.

         The example-world route owns its fixed recipe and cost disclosure,
         so it cannot use `start()` without duplicating that contract in the
         browser. Once the server accepts it, however, it is an ordinary
         generation job: the same modal, dock, cancellation, reload recovery,
         logs and terminal-state handling must own it. */
      function attach(worldId, options = {}) {
        if (!initialized || !worldId) return false;
        if (state.isGenerating && state.activeJobId
            && state.activeJobId !== worldId) {
          return false;
        }

        operationVersion += 1;
        state.isGenerating = true;
        state.activeJobId = worldId;
        const kind = options.kind || 'generation';
        const stepText = options.startText || t('Starting the simulation…');

        hideLivePreview();
        elements.generationModal?.classList?.remove('hidden');
        presentJob({ kind, status: 'running', world_id: worldId });
        if (elements.generationModal) {
          elements.generationModal.dataset.interactionState = 'loading';
        }
        if (elements.generationProgressBar) {
          elements.generationProgressBar.style.width = '0%';
          elements.generationProgressBar.classList.add('working');
          elements.generationProgressBar.classList.remove('failed');
        }
        if (elements.generationStepText) {
          elements.generationStepText.textContent = stepText;
        }
        if (elements.generationSubtitle) {
          elements.generationSubtitle.textContent = options.subtitle
            || t('Generation job {id}', { id: worldId });
        }
        if (elements.generationClock) {
          elements.generationClock.textContent = `0%  ·  ${t('elapsed {time}', { time: '0s' })}`;
        }
        setHealth(null, false);
        if (elements.generationLogTerminal) {
          elements.generationLogTerminal.innerHTML = '';
        }
        elements.btnViewGeneratedWorld?.classList?.add('hidden');
        setCancellationAvailable(true);

        context.resetDockDismissal?.();
        context.showDock?.({
          kind,
          world_id: worldId,
          status: 'running',
          progress: 0,
          current_step: stepText,
          elapsed: 0,
          eta: null,
        });
        return poll(worldId, { ...options, kind });
      }

      function poll(worldId, options = {}) {
        if (!initialized) return false;
        invalidatePoll();
        releaseDrawingAfterWorldSwitch();
        if (changesOpenWorld(options.kind || 'generation')
            && ![...drawingHolds].some(hold => hold.worldId === worldId)) holdDrawing(worldId);
        const ownedDrawing = [...drawingHolds].filter(hold => hold.worldId === worldId);
        const releaseDrawing = () => ownedDrawing.forEach(hold => hold.release());
        const token = pollVersion;
        state.isGenerating = true;
        state.activeJobId = worldId;
        context.resetDockDismissal?.();
        try {
          if (sessionStorage?.setItem) {
            sessionStorage.setItem('cartovox.lastJob', String(worldId));
          }
        } catch (_) {
          // The notice is a convenience; private browsing may reject storage.
        }
        let seen = 0;
        let elapsed = 0;
        let eta = null;
        // The preflight's band for the time left and how sure the figure is,
        // as the job last reported them (see setClock).
        let estimate = { range: null, confidence: null };
        let percent = 0;
        // A queued run's wait, apart from its processing time (queueText).
        let queued = null;
        let inFlight = false;
        let kind = options.kind || 'generation';
        // Where the build's world went when its folder took its name; told once.
        let movedTo = null;
        presentJob({ kind, status: 'running', world_id: worldId });
        const timers = { tick: null, poll: null };

        const current = () => initialized && token === pollVersion;
        const stop = () => {
          clearTimers(timers);
          if (activeTimers === timers) {
            activeTimers = { tick: null, poll: null };
          }
        };

        timers.tick = setIntervalFn(() => {
          if (!current()) return;
          releaseDrawingAfterWorldSwitch();
          if (queued) {
            queued.waited += 1;
            setQueue(queued);
            return;
          }
          elapsed += 1;
          if (eta !== null && eta > 0) eta = Math.max(0, eta - 1);
          if (estimate.range) {
            estimate = { ...estimate, range: estimate.range.map(value => Math.max(0, value - 1)) };
          }
          setClock(percent, elapsed, eta, estimate);
        }, 1000);

        timers.poll = setIntervalFn(async () => {
          if (!current() || inFlight) return;
          inFlight = true;
          // Navigation cancels this page's read, never the server-owned job.
          // A blocked navigation can retry with a fresh signal next interval.
          const pending = new AbortControllerType();
          activePollRequest = pending;
          const currentRequest = () => current() && !pending.signal.aborted;
          try {
            // Reload recovery can attach before World has ever been opened.
            if (context.prepareWorld) {
              await context.prepareWorld();
              if (!currentRequest()) return;
            }
            const response = await request(
              `/api/generate/status?world_id=${encodeURIComponent(worldId)}`
                + `&since=${seen}`, { signal: pending.signal });
            const data = await response.json();
            if (activePollRequest === pending) activePollRequest = null;
            if (!currentRequest()) return;
            if (!response.ok) throw new Error(data.error || t('Could not read job status'));
            kind = data.kind || kind;
            if (changesOpenWorld(kind)) {
              // Reload recovery can attach before the open world loads.
              if (!ownedDrawing.some(hold => drawingHolds.has(hold))
                  && state.activeWorldId === worldId) {
                holdDrawing(worldId);
                ownedDrawing.push(...[...drawingHolds].filter(hold => hold.worldId === worldId));
              }
            } else releaseDrawing();
            const copy = presentJob({ ...data, kind });

            // Once "Stop after this plate" has been asked for, the same
            // button is Cancel run again: the rest of the build (dossier,
            // lore, styles) still runs after the last plate, and a tester
            // who pressed stop and watched it carry on read that as the
            // cancel being ignored.
            const atlasStop = Boolean(data.atlas_phase)
              && !data.skip_remaining_atlas;
            setCancellationAvailable(
              Boolean(data.cancellable
                && (data.status === 'running' || data.status === 'queued')),
              atlasStop);
            state.generationAtlasPhase = atlasStop;

            const followingLog = elements.generationLogTerminal
              ? logAtEnd(elements.generationLogTerminal) : false;
            if (data.log_from === seen && data.logs) {
              appendLogLines(data.logs);
              seen = data.log_total;
            } else if (data.logs && data.log_total !== undefined) {
              if (elements.generationLogTerminal) {
                elements.generationLogTerminal.innerHTML = '';
              }
              appendLogLines(data.logs);
              seen = data.log_total;
            }

            if (typeof data.progress === 'number') {
              percent = data.progress;
              if (elements.generationProgressBar) {
                elements.generationProgressBar.style.width = `${percent}%`;
              }
            }
            if (data.current_step && elements.generationStepText) {
              elements.generationStepText.textContent = presentation.stepText(data);
            }
            queued = presentation.queueText(data, formatDuration);
            setQueue(queued);
            // A new world's folder takes its name when its first build ends
            // (world/world_move.py); the job then reports the new id. What
            // this page keeps by the build's id (edits staged while it built,
            // the remembered job) moves with it before the world opens.
            const reportedId = data.moved_from === worldId && typeof data.world_id === 'string'
              && data.world_id ? data.world_id : worldId;
            if (reportedId !== worldId && movedTo !== reportedId) {
              movedTo = reportedId;
              win.AtlasWorldFolder?.moved?.(worldId, reportedId, { firstBuild: true });
            }
            // A cancelled or failed build's folder goes to the Trash, and its
            // last frame with it: asking for it then is only a 404.
            if (data.status !== 'cancelled' && data.status !== 'failed') {
              showLivePreview(worldId, data.live_preview);
            }
            announceStatus(reportedId, kind, data);
            if (typeof data.elapsed === 'number') elapsed = data.elapsed;
            eta = typeof data.eta === 'number' ? data.eta : null;
            estimate = {
              range: Array.isArray(data.eta_range) ? data.eta_range.map(Number) : null,
              confidence: data.eta_confidence || null,
            };
            if (!queued) setClock(percent, elapsed, eta, estimate);
            setHealth(data.worker, data.status === 'running');
            context.showDock?.({
              kind,
              // A disc world's map job says "Disc map ready", not "Region
              // map ready ... later from Tools › Continents & regions"
              // (job-presentation.js reads the subject the server sets).
              ...(data.subject ? { subject: data.subject } : {}),
              outputs: data.outputs,
              world_id: reportedId,
              status: data.status,
              progress: percent,
              current_step: data.current_step,
              elapsed,
              eta,
              eta_range: estimate.range,
              eta_confidence: estimate.confidence,
              error: data.error,
              ...(data.queue ? { queue: data.queue } : {}),
              // The dock, Create's Build step and the World tab show the
              // same provisional picture (generation-jobs.js).
              ...(data.live_preview ? { live_preview: data.live_preview } : {}),
            });

            if (data.status === 'completed') {
              stop();
              setCancellationAvailable(false);
              state.generationAtlasPhase = false;
              if (elements.generationProgressBar) {
                elements.generationProgressBar.style.width = '100%';
                elements.generationProgressBar.classList.remove('working');
              }
              if (elements.generationModal) {
                elements.generationModal.dataset.interactionState = 'completed';
              }
              const atlasRender = data.outputs?.atlas_render || {};
              const resolutionUpgrade = data.outputs?.resolution_upgrade || null;
              const deferred = Number(atlasRender.deferred?.length || 0);
              // A caller may word the finish from what the job reports it did.
              const doneText = typeof options.doneText === 'function'
                ? options.doneText(data) : options.doneText;
              if (elements.generationStepText) {
                elements.generationStepText.textContent = resolutionUpgrade
                  ? t(doneText || 'Full-resolution simulation ready.')
                  : copy.sheets || copy.file ? copy.completed
                  : atlasRender.available_later
                    ? t(PLATES_LATER[data.outputs?.tier] || PLATES_LATER.full)
                    : deferred
                      ? (deferred === 1
                        ? t('World generated — 1 atlas plate deferred for later.')
                        : t('World generated — {count} atlas plates deferred for later.', { count: deferred }))
                      : t(doneText
                        || 'Simulation completed — requested outputs are ready.');
              }
              if (elements.generationClock) {
                elements.generationClock.textContent =
                  t('finished in {time}', { time: formatDuration(elapsed) });
              }
              elements.btnViewGeneratedWorld?.classList?.remove('hidden');
              /* The last picture's caption said the maps and story were
                 "still being written" under "World ready" (fresh-eyes walk,
                 Delta V16): once the build ends it is the finished map. */
              if (!node('generation-preview')?.classList?.contains('hidden')) {
                const tag = node('generation-preview-tag');
                if (tag) tag.textContent = t('Finished');
                const note = node('generation-preview-note');
                if (note) note.textContent = t('The world is built. Open the map to see every layer.');
              }
              context.setGenerationRecipeNote?.(copy.sheets ? null : state.rememberedRecipe);
              keepLogAtEnd(followingLog);

              await refreshArchive();
              notifyBuildEnd(true, data.world_id || worldId, elements.generationStepText?.textContent);
              if (!currentRequest()) return;
              invokeHook(options.onComplete, data, 'completion');
              const finishedId = data.world_id || worldId;
              // A rebuilt open world resumes drawing only after its fresh
              // catalogue is loaded, including when the progress modal closes.
              try {
                if (!copy.sheets && kind !== 'large_map_export' && finishedId
                    && (!elements.generationModal?.classList?.contains('hidden')
                      || state.activeWorldId === finishedId)) {
                  await context.loadWorldIntoStudio?.(finishedId, {
                    restoreTab: state.activeWorldId !== finishedId,
                  });
                }
              } catch (error) {
                logError('Generation world-open hook failed:', error);
              } finally {
                releaseDrawing();
                if (current()) {
                  state.isGenerating = false;
                  state.activeJobId = null;
                }
              }
            } else if (data.status === 'failed') {
              stop();
              state.isGenerating = false;
              state.activeJobId = null;
              setCancellationAvailable(false);
              state.generationAtlasPhase = false;
              elements.generationProgressBar?.classList?.remove('working');
              elements.generationProgressBar?.classList?.add('failed');
              if (elements.generationModal) {
                elements.generationModal.dataset.interactionState = 'failed';
              }
              if (elements.generationStepText) {
                elements.generationStepText.textContent =
                  t('{title}: {error}. {recovery}', { title: copy.title,
                    error: data.error || t('Unknown error'), recovery: copy.recovery });
              }
              if (elements.generationClock) {
                elements.generationClock.textContent =
                  t('stopped after {time}', { time: formatDuration(elapsed) });
              }
              context.setGenerationRecipeNote?.(copy.sheets ? null : state.rememberedRecipe);
              notifyBuildEnd(false, worldId, data.error || '');
              invokeHook(options.onFailure, data, 'failure');
              releaseDrawing();
            } else if (data.status === 'cancelled') {
              stop();
              state.isGenerating = false;
              state.activeJobId = null;
              setCancellationAvailable(false);
              state.generationAtlasPhase = false;
              elements.generationProgressBar?.classList?.remove('working');
              if (elements.generationModal) {
                elements.generationModal.dataset.interactionState = 'deferred';
              }
              if (elements.generationStepText) {
                elements.generationStepText.textContent =
                  data.current_step ? presentation.stepText(data) : t('Run cancelled safely.');
              }
              if (elements.generationClock) {
                elements.generationClock.textContent =
                  t('cancelled after {time}', { time: formatDuration(elapsed) });
              }
              context.setGenerationRecipeNote?.(copy.sheets ? null : state.rememberedRecipe);
              await refreshArchive();
              if (!currentRequest()) return;
              invokeHook(options.onCancel, data, 'cancellation');
              releaseDrawing();
            }
          } catch (error) {
            if (!currentRequest()) return;
            logError('Poll error:', error);
            if (elements.generationModal) {
              elements.generationModal.dataset.interactionState = 'retrying';
            }
            if (elements.generationStepText) {
              elements.generationStepText.textContent =
                t('Lost contact with the studio server — the run may still be going. Retrying…');
            }
          } finally {
            if (activePollRequest === pending) activePollRequest = null;
            inFlight = false;
          }
        }, 1000);
        activeTimers = timers;
        return true;
      }

      /* The bar's width is written from several places — this runner, the
         atlas browser, the sculpt rebuild — and a width is invisible to a
         screen reader. Its track carries the progressbar role, and this keeps
         the value a screen reader hears equal to the width on screen. An
         empty width is an indeterminate bar, so the value is withdrawn. */
      let progressObserver = null;
      function syncProgressValue() {
        const bar = elements.generationProgressBar;
        const track = bar?.parentElement;
        if (!track) return;
        const width = parseFloat(bar.style?.width);
        if (Number.isFinite(width)) {
          track.setAttribute('aria-valuenow',
            String(Math.round(Math.max(0, Math.min(100, width)))));
        } else {
          track.removeAttribute('aria-valuenow');
        }
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        win.addEventListener?.('beforeunload', abortPendingPoll);
        win.addEventListener?.('pagehide', abortPendingPoll);
        const bar = elements.generationProgressBar;
        if (bar && !progressObserver && typeof MutationObserver === 'function') {
          progressObserver = new MutationObserver(syncProgressValue);
          progressObserver.observe(bar, { attributes: true, attributeFilter: ['style'] });
          syncProgressValue();
        }
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        win.removeEventListener?.('beforeunload', abortPendingPoll);
        win.removeEventListener?.('pagehide', abortPendingPoll);
        operationVersion += 1;
        invalidatePoll();
        for (const hold of drawingHolds) hold.release();
        progressObserver?.disconnect();
        progressObserver = null;
      }

      const controller = Object.freeze({
        init,
        dispose,
        formatDuration,
        appendLogLines,
        setClock,
        setHealth,
        describeHealth,
        setCancellationAvailable,
        presentJob,
        start,
        attach,
        poll,
        holdDrawing,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, terrainGenerationUpload };
  }));
