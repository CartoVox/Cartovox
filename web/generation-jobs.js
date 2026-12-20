/*
 * CartoVox persistent generation-job presentation.
 *
 * The simulation request and transcript poller remain in the Create domain.
 * This controller owns the cross-workspace dock, reload reattachment, and the
 * exact controls that conflict with starting another build.
 */
(function (root, factory) {
  'use strict';
  const formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : root?.AtlasFormatting;
  const presentation = typeof module !== 'undefined' && module.exports
    ? require('./job-presentation.js') : root?.AtlasJobPresentation;
  const api = Object.freeze(factory(formatting, presentation));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGenerationJobs = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (formatting, presentation) {
  'use strict';

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const CONFLICTING_CONTROLS = Object.freeze([
    'btn-generate-full', 'btn-quick-preview',
  ]);
  /* How long a finished background atlas says "Atlas plates ready" before
     the quiet line fades away by itself, and how long the fade takes. It
     used to stay until dismissed, at the foot of every workspace. */
  const QUIET_DONE_MS = 6000;
  const QUIET_FADE_MS = 400;
  const REGION_DONE_MS = 12000;

  /* A finished closer map (a region's or a continent's) is offered on the
     map it was built from. Left standing in another workspace, its "Open
     the map" read as that page's own result: Create › Deep Time's opened
     the last continent built of the old world. */
  const CLOSER_MAPS = new Set(['region_map', 'continent_map']);
  function regionReady(job) {
    return CLOSER_MAPS.has(job?.kind) && job.subject !== 'disc' && job.status === 'completed';
  }

  function regionTab(tabId) {
    return tabId === 'studio' || tabId === 'region-project';
  }

  /* A finished job's file ({url, name}, job-presentation.js) saved through
     a plain link, so the file streams from the server however large it is
     and the desktop's own save handling decides where it goes. */
  function downloadFile(doc, file) {
    if (!doc?.createElement || !file?.url) return false;
    const link = doc.createElement('a');
    link.href = file.url;
    if (file.name) link.download = file.name;
    link.rel = 'noopener';
    link.hidden = true;
    (doc.body || doc.documentElement)?.appendChild?.(link);
    link.click();
    link.remove?.();
    return true;
  }

  function create(context = {}) {
    const doc = context.document;
    const body = context.body || doc?.body;
    const state = context.state || {};
    const request = context.fetch;
    const storage = context.sessionStorage;
    const interactionState = context.interactionState;
    const dock = {
      worldId: null,
      status: null,
      dismissed: false,
      destination: 'studio',
    };
    let initialized = false;
    let restoreToken = 0;
    let heightObserver = null;
    let activeTab = null;
    let dismissedRegionWorld = null;
    // An atlas line or finished region map clears itself after a short hold.
    let completionTimer = null;
    const setTimer = context.setTimeout || ((callback, delay) => setTimeout(callback, delay));
    const clearTimer = context.clearTimeout || (timer => clearTimeout(timer));

    function cancelCompletionClear() {
      if (completionTimer) clearTimer(completionTimer);
      completionTimer = null;
      elements().root?.classList?.remove('is-fading');
    }

    /* A finished background atlas says so briefly, then fades and goes, as
       if dismissed; a failure stays until the author has read it. */
    function clearFinishedLater(worldId, hold) {
      cancelCompletionClear();
      completionTimer = setTimer(() => {
        elements().root?.classList?.add('is-fading');
        completionTimer = setTimer(() => {
          completionTimer = null;
          if (dock.worldId !== worldId || dock.status !== 'completed') return;
          dock.dismissed = true;
          forget();
          hide();
        }, QUIET_FADE_MS);
      }, hold);
    }
    // The dock folds to one line (title, clock, bar) so a run that takes
    // twenty minutes does not hold the foot of the map: a tester found the
    // World map's corner and toolbar cut off under it. Kept for the session.
    const COLLAPSED_KEY = 'cartovox.jobDockCollapsed';

    function collapsed() {
      // Named sessionStorage so the storage-key contract can see the key.
      const sessionStorage = storage;
      try { return Boolean(sessionStorage) && sessionStorage.getItem(COLLAPSED_KEY) === 'true'; }
      catch (_error) { return false; }
    }

    function applyCollapsed(value) {
      const el = elements();
      el.root?.classList.toggle('is-collapsed', value);
      el.collapse?.setAttribute('aria-expanded', String(!value));
      el.collapse?.setAttribute('aria-label', value
        ? t('Show the progress details') : t('Fold the progress to one line'));
      syncHeight();
    }

    /* The page keeps exactly the dock's height free below it, whatever the
       dock is showing, so nothing a workspace puts at its foot sits under it. */
    function syncHeight() {
      const root = elements().root;
      if (!root || !body?.style) return;
      const height = root.classList?.contains?.('hidden') ? 0
        : Math.ceil(root.getBoundingClientRect?.().height || 0);
      if (height) body.style.setProperty('--generation-dock-h', `${height}px`);
      else body.style.removeProperty?.('--generation-dock-h');
    }

    function elements() {
      return {
        root: doc?.getElementById('generation-dock'),
        title: doc?.getElementById('dock-title'),
        step: doc?.getElementById('dock-step'),
        clock: doc?.getElementById('dock-clock'),
        bar: doc?.getElementById('dock-progress-bar'),
        spinner: doc?.getElementById('dock-spinner'),
        open: doc?.getElementById('btn-dock-open'),
        library: doc?.getElementById('btn-dock-library'),
        result: doc?.getElementById('btn-generation-library'),
        details: doc?.getElementById('btn-dock-details'),
        dismiss: doc?.getElementById('btn-dock-dismiss'),
        collapse: doc?.getElementById('btn-dock-collapse'),
        reassurance: doc?.getElementById('dock-reassurance'),
        workElsewhere: doc?.getElementById('btn-work-elsewhere'),
        queueShow: doc?.getElementById('btn-generation-queue-show'),
        preview: doc?.getElementById('dock-preview'),
        mapPreview: doc?.getElementById('map-build-preview'),
        mapPreviewClose: doc?.getElementById('btn-map-build-preview-close'),
      };
    }

    /* The provisional picture of the world being built (world/live_preview.py),
       shown small in the dock and, when the world being built is the one open,
       on the World tab's map. The image is asked for once per new frame:
       the job is polled several times a second and keeps its last frame.
       A frame is its file: the last stage (towns, roads and names) keeps the
       picture before it under its own caption (world/live_preview.py), and
       asking for that file again raced the end of a rebuild, which removes
       its pictures before the job reads as completed. */
    const picture = { key: '', src: '', closedFor: '' };

    function livePicture(job, running) {
      const view = running ? presentation.livePicture?.(job.live_preview) : null;
      if (!view || !job.world_id) return null;
      const key = `${job.world_id}:${view.file}`;
      if (key !== picture.key) {
        picture.key = key;
        // One template literal: the endpoint contract reads it literally.
        const id = encodeURIComponent(job.world_id);
        picture.src = `/api/worlds/${id}/file/${view.file}?frame=${Date.now()}`;
      }
      return { ...view, src: picture.src };
    }

    function paintPicture(figure, view) {
      if (!figure) return;
      figure.classList.toggle('hidden', !view);
      if (!view) return;
      const image = figure.querySelector?.('img');
      if (image && image.getAttribute?.('src') !== view.src) image.src = view.src;
      if (image) image.alt = view.alt;
      const set = (selector, text) => {
        const target = figure.querySelector?.(selector);
        if (target && target.textContent !== text) target.textContent = text;
      };
      set('[data-picture-label]', view.label);
      set('[data-picture-tag]', view.tag);
      set('[data-picture-note]', view.note);
    }

    function showPicture(job, view) {
      const el = elements();
      paintPicture(el.preview, view);
      // The World tab shows it only over the world being rebuilt, and only
      // until the author closes it for this build.
      const open = Boolean(view) && state.activeWorldId === job?.world_id
        && picture.closedFor !== `${job.world_id}:${job.kind || ''}`;
      paintPicture(el.mapPreview, open ? view : null);
    }

    function updateConflicts(running) {
      CONFLICTING_CONTROLS.forEach(id => {
        const control = doc?.getElementById(id);
        if (!control) return;
        interactionState?.setDisabled(
          control, Boolean(running),
          'CartoVox builds one world at a time; finish or cancel the current run.');
        control.classList.toggle('is-blocked-by-job', Boolean(running));
      });
    }

    function hide() {
      cancelCompletionClear();
      if (dock.status === 'completed' && regionReady(dock.job)) {
        dismissedRegionWorld = dock.worldId;
      }
      dock.worldId = null;
      dock.status = null;
      showPicture(null, null);
      elements().root?.classList.add('hidden');
      body?.classList.remove('has-generation-dock');
      body?.style?.removeProperty?.('--generation-dock-h');
      updateConflicts(false);
      context.onRender?.(null);
    }

    function tabShown(tabId) {
      activeTab = tabId;
      if (!regionTab(tabId) && dock.status === 'completed' && regionReady(dock.job)) {
        forget();
        hide();
      }
    }

    // A card from /api/generate/active and the live poller deliberately share
    // this shape, so render never needs a second job vocabulary.
    function render(job) {
      const el = elements();
      if (!el.root || !job) return;
      const doneRegion = regionReady(job);
      if (doneRegion && dismissedRegionWorld === job.world_id) return;
      if (doneRegion && activeTab && !regionTab(activeTab)) {
        dismissedRegionWorld = job.world_id;
        forget(job.world_id);
        if (dock.worldId === job.world_id && CLOSER_MAPS.has(dock.job?.kind)) hide();
        return;
      }
      if (dock.dismissed && dock.worldId === job.world_id
          && job.status !== 'running') return;
      if (dock.worldId !== job.world_id || dock.job?.kind !== job.kind) cancelCompletionClear();
      dock.worldId = job.world_id;
      dock.status = job.status;
      dock.job = job;
      // A queued job is waiting behind other high-memory work; it has not
      // started, but it is live and can still be cancelled.
      const queued = job.status === 'queued';
      const running = job.status === 'running' || queued;
      if (running && CLOSER_MAPS.has(job.kind)) {
        dismissedRegionWorld = null;
        dock.dismissed = false;
      }
      const copy = presentation.describe(job);
      context.presentJob?.(job);
      dock.destination = copy.destination;
      dock.file = job.status === 'completed' ? copy.file : null;
      el.root.dataset.jobKind = job.kind || ''; // continent-maps.js
      el.root.dataset.jobWorldId = job.world_id || '';
      el.root.dataset.jobWorldName = job.world_name || '';
      el.root.dataset.interactionState = running ? 'loading'
        : job.status === 'failed' ? 'failed'
          : job.status === 'cancelled' ? 'deferred' : 'completed';

      // Background atlas drawing is quiet: one line saying how far it has
      // got, never the two-line notice a build gets. It began on its own
      // when a world opened, and held the foot of every workspace (Create's
      // first-world buttons too) for a minute or two. A failed atlas still
      // says so in full; the step stays behind the line for Details.
      const quiet = copy.atlas && job.status !== 'failed';
      if ((!quiet && !doneRegion) || job.status !== 'completed') cancelCompletionClear();
      el.root.classList.remove('hidden');
      el.root.classList.toggle('is-quiet', quiet);
      el.root.classList.toggle('is-collapsed', !quiet && collapsed());
      el.root.classList.toggle('is-running', running);
      el.root.classList.toggle('is-failed', job.status === 'failed');
      el.root.classList.toggle('is-done', job.status === 'completed');
      body?.classList.add('has-generation-dock');
      body?.classList.toggle('quiet-generation', quiet);

      el.open.textContent = copy.openLabel;
      // A completed job may open a map, an atlas, a campaign or a file.
      // ui-hints translates these keys when the control is read.
      el.open.dataset.tip = copy.file ? 'Save a local copy of the linked file.'
        : copy.destination === 'atlas' ? 'Open this sheet in the atlas reader.'
        : copy.destination === 'campaign' ? 'Download the player atlas from the campaign.'
        : 'Open the finished world in the Map workspace.';
      el.details.dataset.tip = 'Show the build steps, elapsed time and any warnings.';
      el.dismiss.dataset.tip = job.status === 'completed' && !copy.file
        && !['atlas', 'campaign'].includes(copy.destination)
        ? 'Hide this completion message. Your world stays in the Library.'
        : 'Hide this message without deleting any saved work.';
      // A queued job says what it waits behind and how long, not "0%".
      const waiting = presentation.queueText?.(job, formatting.duration) || null;
      // A finished job's last step often repeats its title ("Continent map
      // ready" over "The continent map is ready"); say it once.
      const gist = text => String(text || '').toLowerCase()
        .replace(/\b(the|is|are|a|an)\b/g, '').replace(/[^\p{L}\p{N}]+/gu, '');
      const step = presentation.stepText(job);
      const lastStep = gist(step) === gist(copy.title) ? '' : step;
      // The quiet line is the step's own head ("Drawing the atlas plates ·
      // 7 of 24"), before the plate's name and stage that follow a dash.
      const head = String(step).split(' — ')[0].trim();
      const identity = copy.identity;
      if (el.library) el.library.hidden = !identity || job.status !== 'completed';
      el.title.textContent = identity || (quiet && running && !waiting && head ? head
        : quiet && job.status === 'completed' && copy.title === t('Atlas ready')
          ? t('Atlas plates ready') : copy.title);
      el.step.textContent = waiting ? waiting.step : running
        ? (step || t('Working…'))
        : (job.status === 'failed'
            ? (job.error || t('Unknown error'))
            : lastStep);

      const pct = Number(job.progress || 0);
      const shown = Math.max(0, Math.min(100, pct));
      el.bar.style.width = `${shown}%`;
      el.bar.parentElement?.setAttribute('aria-valuenow', String(Math.round(shown)));
      el.spinner.classList.toggle('hidden', !running);
      const view = livePicture(job, running);
      showPicture(job, view);

      const elapsed = Number(job.elapsed || 0);
      const left = presentation.timeLeft(
        job, formatting.duration, interactionState?.estimateConfidence);
      el.clock.textContent = waiting ? waiting.clock : quiet
        ? (running ? [`${Math.round(pct)}%`, ...left.slice(0, 1)].join(' · ') : '')
        : running
        ? [`${Math.round(pct)}%`,
          ...(elapsed ? [formatting.duration(elapsed)] : []),
          ...left].join(' · ')
        : (elapsed ? formatting.duration(elapsed) : '');

      el.open.classList.toggle('hidden', job.status !== 'completed');
      el.dismiss.classList.toggle('hidden', running);
      el.reassurance.classList.toggle(
        'hidden', quiet || (!running
          && !['completed', 'failed', 'cancelled'].includes(job.status)));
      // The whole step, plate and stage, on demand. ui-hints turns a title
      // into its tooltip and removes it, so the last one given is kept here.
      const tip = quiet && step ? step : '';
      if (el.title.parentElement && dock.tip !== tip) {
        dock.tip = tip;
        el.title.parentElement.title = tip;
      }
      // Someone working elsewhere watches this line, not the build window,
      // so a run that has gone quiet or is short of memory says so here too.
      const warning = running && job.status === 'running'
        ? presentation.workerWarning(job.worker, { dock: true })
        : '';
      el.reassurance.classList.toggle('is-warning', Boolean(warning));
      el.reassurance.textContent = warning
        ? warning
        : running
        ? t('Keeps running while you work elsewhere.')
        : job.status === 'completed'
          ? copy.sheets || copy.closer || copy.file ? copy.completed : t('Saved. Open it now, or later from the Library.')
          : job.status === 'failed'
            ? copy.recovery
            : t('Stopped at a safe point. Details shows any partial project kept.');
      // Background plate drawing holds no build back: the build starts and
      // the plates pause until it is done (job-presentation.js).
      updateConflicts(running && !presentation.yieldsToAuthor?.(job.kind));
      if ((quiet || doneRegion) && job.status === 'completed' && !completionTimer) {
        clearFinishedLater(job.world_id, doneRegion ? REGION_DONE_MS : QUIET_DONE_MS);
      }
      syncHeight();
      // What the dock says, for a surface that shows the same job in place
      // (Create's Build step); its buttons stay the dock's.
      context.onRender?.({
        state: el.root.dataset.interactionState,
        title: el.title.textContent,
        step: el.step.textContent,
        clock: el.clock.textContent,
        percent: shown,
        canOpen: job.status === 'completed',
        openLabel: copy.openLabel,
        preview: view,
      });
    }

    /* A finished job is shown again after a reload only while the session
       remembers it. Opening the world or dismissing the notice is the
       author saying they have seen it, so the memory goes with it. */
    function forget(worldId = dock.worldId) {
      try {
        if (storage?.getItem?.('cartovox.lastJob') === worldId || !worldId) {
          storage?.removeItem?.('cartovox.lastJob');
        }
      } catch (_error) {
        // Private browsing may refuse storage; the in-memory flag still holds.
      }
    }

    async function restore() {
      const token = ++restoreToken;
      try {
        const response = await request('/api/generate/active');
        if (!response.ok || token !== restoreToken) return;
        const data = await response.json();
        if (token !== restoreToken) return;
        // Comparison drafts have a dedicated review lifecycle and no library world yet.
        const running = (data.running || []).find(job => !['rebuild_draft','rebuild_accept','animation_export','geologic_history'].includes(job.kind));
        if (running) {
          state.isGenerating = true;
          state.activeJobId = running.world_id;
          render(running);
          context.reattach(running.world_id, { reattached: true, kind: running.kind });
          return;
        }
        const finished = (data.finished || []).find(job => !['rebuild_draft','rebuild_accept','animation_export','geologic_history'].includes(job.kind));
        if (finished && finished.status === 'completed'
            && storage?.getItem('cartovox.lastJob') === finished.world_id) {
          render(finished);
        }
      } catch (_error) {
        // No dock is the historical fallback when the local server is absent.
      }
    }

    const handlers = {
      // A notice still showing when the reader changes language is drawn
      // again from its job, so it speaks the new language; the poller only
      // draws a running job, and a finished one would stay in the old.
      language: () => {
        if (dock.job && !elements().root?.classList.contains('hidden')) render(dock.job);
      },
      details: () => context.generationModal?.classList.remove('hidden'),
      open: async () => {
        const destination = dock.destination;
        // A finished file downloads where it is, as every in-window
        // download does (the desktop's save dialog or chosen folder); the
        // notice stays, so a dialog answered "Cancel" can be tried again.
        if (dock.file) {
          downloadFile(doc, dock.file);
          return;
        }
        if (dock.worldId) {
          // Reading a finished world takes a moment; the button says so
          // rather than sitting there as if the click had missed.
          const open = () => context.openWorld(dock.worldId);
          await (typeof interactionState?.track === 'function'
            ? interactionState.track(doc, open, {
              control: elements().open, working: 'Opening…',
              notice: { title: 'Still opening the world', detail: 'Its maps and dossier are being read from the library.' },
            })
            : open());
        }
        context.switchTab(destination);
        forget();
        hide();
      },
      library: async () => {
        const id = dock.worldId;
        context.generationModal?.classList.add('hidden');
        await context.switchTab('archive');
        // The Library may still be fetching the newly saved card.
        const grid = doc.getElementById('archive-grid');
        if (!grid) return;
        const focus = () => {
          const card = Array.from(grid.querySelectorAll('.card-media-open')).find(item => item.dataset.worldId === id);
          if (!card) return false;
          card.focus();
          card.scrollIntoView({ block: 'nearest' });
          return true;
        };
        if (focus()) return;
        doc.getElementById('btn-library-reset-view')?.click();
        if (focus()) return;
        const watch = new MutationObserver(() => {
          if (!grid.getClientRects().length || focus()) watch.disconnect();
        });
        watch.observe(grid, { childList: true });
        setTimer(() => watch.disconnect(), 4000);
      },
      dismiss: () => {
        dock.dismissed = true;
        forget();
        hide();
      },
      workElsewhere: () => context.generationModal?.classList.add('hidden'),
      // The work a queued run waits behind (job-presentation.js queueText):
      // a candidate search is on Create's Candidates step; anything else is
      // a world the Library shows being built.
      queueShow: event => {
        const target = event?.currentTarget?.dataset?.queueShow;
        context.generationModal?.classList.add('hidden');
        if (target === 'candidates') {
          context.switchTab('explorer');
          globalThis.AtlasCreateWorkspaceController?.go?.('candidates');
        } else {
          context.switchTab('archive');
        }
      },
      holdMapPreview: event => event.stopPropagation(),
      closeMapPreview: () => {
        if (dock.worldId) picture.closedFor = `${dock.worldId}:${elements().root?.dataset?.jobKind || ''}`;
        paintPicture(elements().mapPreview, null);
      },
      collapse: () => {
        const next = !collapsed();
        const sessionStorage = storage;
        try { if (sessionStorage) sessionStorage.setItem(COLLAPSED_KEY, String(next)); }
        catch (_error) { /* private browsing: it folds for now */ }
        applyCollapsed(next);
      },
    };

    function languageTarget() {
      return context.window || (typeof window !== 'undefined' ? window : null);
    }

    function init() {
      if (initialized) return controller;
      const el = elements();
      el.details?.addEventListener('click', handlers.details);
      el.open?.addEventListener('click', handlers.open);
      el.dismiss?.addEventListener('click', handlers.dismiss);
      el.library?.addEventListener('click', handlers.library);
      el.result?.addEventListener('click', handlers.library);
      el.workElsewhere?.addEventListener('click', handlers.workElsewhere);
      el.queueShow?.addEventListener('click', handlers.queueShow);
      el.collapse?.addEventListener('click', handlers.collapse);
      el.mapPreviewClose?.addEventListener('click', handlers.closeMapPreview);
      // A press on the picture is not the start of a pan of the map under it.
      el.mapPreview?.addEventListener('pointerdown', handlers.holdMapPreview);
      languageTarget()?.addEventListener?.('atlas:interface-language-changed', handlers.language);
      const Observer = context.window?.ResizeObserver || globalThis.ResizeObserver;
      if (el.root && typeof Observer === 'function') {
        heightObserver = new Observer(syncHeight);
        heightObserver.observe(el.root);
      }
      initialized = true;
      restore();
      return controller;
    }

    function dispose() {
      if (!initialized) return;
      cancelCompletionClear();
      restoreToken += 1;
      const el = elements();
      el.details?.removeEventListener('click', handlers.details);
      el.open?.removeEventListener('click', handlers.open);
      el.dismiss?.removeEventListener('click', handlers.dismiss);
      el.library?.removeEventListener('click', handlers.library);
      el.result?.removeEventListener('click', handlers.library);
      el.workElsewhere?.removeEventListener('click', handlers.workElsewhere);
      el.queueShow?.removeEventListener('click', handlers.queueShow);
      el.collapse?.removeEventListener('click', handlers.collapse);
      el.mapPreviewClose?.removeEventListener('click', handlers.closeMapPreview);
      el.mapPreview?.removeEventListener('pointerdown', handlers.holdMapPreview);
      languageTarget()?.removeEventListener?.('atlas:interface-language-changed', handlers.language);
      heightObserver?.disconnect?.();
      heightObserver = null;
      initialized = false;
    }

    function resetDismissal() {
      dock.dismissed = false;
      // A new build: its first picture is asked for afresh, and a picture
      // closed on the World map during the last build shows again.
      picture.key = '';
      picture.closedFor = '';
    }

    const controller = Object.freeze({
      init,
      render,
      dispose,
      hide,
      restore,
      tabShown,
      elements,
      updateConflicts,
      resetDismissal,
    });
    return controller;
  }

  return { CONFLICTING_CONTROLS, QUIET_DONE_MS, QUIET_FADE_MS, create, downloadFile };
}));
