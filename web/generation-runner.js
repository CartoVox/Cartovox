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
      sketch: 'Your Sketch world is saved: its maps, its places and their story. Its illustrated atlas can be drawn any time from Atlas.',
      quick: 'Your Quick world is saved: its maps, its places and their story. Its illustrated atlas can be drawn any time from Atlas.',
      full: 'Your Full world is saved: its maps, its places and their story. Its illustrated atlas can be drawn any time from Atlas.',
    });
    const PLATES_LATER = Object.freeze({
      sketch: 'Your Sketch world is saved. Its illustrated atlas plates can be drawn any time from Atlas.',
      quick: 'Your Quick world is saved. Its illustrated atlas plates can be drawn any time from Atlas.',
      full: 'Your Full world is saved. Its illustrated atlas plates can be drawn any time from Atlas.',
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
      let abandonRegionView = null;
      const drawingHolds = new Set();

      function changesOpenWorld(kind) {
        // A large map writes only its file: the open map keeps drawing and
        // is not opened again when it is done.
        return !presentation.describe({ kind }).sheets
          && !['atlas_pdf', 'animation_export', 'large_map_export', 'seasonal_plates', 'web_export'].includes(kind);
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

      function nameReview(job) {
        if (job?.outputs?.name_review) return job.outputs.name_review;
        const report = job?.outputs?.version_update?.report;
        if (!report) return { waiting: 0, capitals: 0 };
        return {
          waiting: Number(report.names?.waiting || 0) + Number(report.entries_waiting || 0),
          capitals: Number(report.capitals_waiting || 0),
        };
      }

      function withNameReview(text, review) {
        const waiting = Number(review?.waiting || 0), capitals = Number(review?.capitals || 0);
        const extra = [];
        if (waiting === 1) extra.push(t('One of your names or notes needs a new place.'));
        else if (waiting) extra.push(t('{count} of your names and notes need a new place.', { count: waiting }));
        if (capitals === 1) extra.push(t('A renamed capital waits in the name review.'));
        else if (capitals) extra.push(t('{count} renamed capitals wait in the name review.', { count: capitals }));
        if (!extra.length) return text;
        const said = extra.join(' ');
        return String(text || '').includes(said) ? text : `${text} ${said}`.trim();
      }

      function showNameReview(review) {
        const button = node('btn-generation-name-review');
        if (!button) return;
        const show = Number(review?.waiting || 0) + Number(review?.capitals || 0) > 0;
        button.classList.toggle('hidden', !show);
        button.hidden = !show;
      }

      function formatDuration(seconds) {
        return duration(seconds);
      }

      /* A frame of the world as it is being built. The same stage can be
         reported by several polls, so the image is only re-fetched when the
         file it points at actually changes. */
      const candidateFrameUrls = [];
      let stopCandidateRefinement = null;
      let shownPreview = '';
      let shownFrame = null;
      let openingAlt = '';
      let translateProgress = null;

      /* A frame its build deletes when it ends: a rebuild's, and a region
         or disc build's numbered pictures (region_generation.py discards
         them). Kept as the picture under the next one, it was asked for
         again after the build and answered 404. */
      function isRegionFrame(path) {
        return /^(?:\/api\/worlds\/[^/]+\/file\/)?previews\/region-\d+\.png/.test(path || '');
      }
      function regionFrameNumber(path) {
        const found = /previews\/region-(\d+)\.png/.exec(path || '');
        return found ? Number(found[1]) : NaN;
      }
      /* Whether the region frame `before` is still on disk under `src`.
         Laying it under the new one asks for it again, and the build keeps
         only the two frames before its newest (live_preview.numbered_picture):
         a poll that skipped a frame (2, then 4) finds the one it showed gone. */
      function keepsRegionFrame(before, src) {
        return regionFrameNumber(before) === regionFrameNumber(src) - 1;
      }
      function isRebuildFrame(path) {
        return /^(?:\/api\/worlds\/[^/]+\/file\/)?previews\/rebuild-/.test(path || '') || isRegionFrame(path);
      }

      /* The picture on the stage, faded in over the one before: the last
         picture is kept under the new one until the new one has loaded, so
         a stage arrives as a cross-fade rather than a blank and a flash.
         With motion reduced the fade's duration is zero (design-system.css)
         and the picture simply changes. */
      function stagePicture(src, alt = '', fallback = '') {
        const figure = node('generation-preview');
        const image = node('generation-preview-image');
        if (!figure || !image || !src) return;
        const under = node('generation-preview-under');
        const before = image.getAttribute?.('src') || '';
        const replaceProjectedCandidate = candidateFrameUrls.includes(before) && !candidateFrameUrls.includes(src);
        if (under) {
          // Rebuild frames can be deleted before the status poll sees completion.
          // A region's numbered frame is kept while the next one loads
          // (live_preview.numbered_picture), but not under what follows its build,
          // nor under a frame drawn after one this window never showed.
          const kept = !isRebuildFrame(before)
            || (isRegionFrame(before) && isRegionFrame(src) && keepsRegionFrame(before, src));
          if (before && kept && !figure.classList?.contains('hidden')) {
            under.src = before;
            under.hidden = false;
          } else {
            under.hidden = true;
            under.removeAttribute?.('src');
          }
        }
        image.classList?.add('is-arriving');
        const arrived = event => {
          // A picture that is not there gives way to the one that is.
          if (event?.type === 'error' && fallback && image.getAttribute?.('src') !== fallback) {
            image.addEventListener('load', arrived, { once: true });
            image.src = fallback;
            return;
          }
          if (under && replaceProjectedCandidate && event?.type !== 'error') {
            // The curved candidate is a different projection. Once the
            // flat frame can paint, no part of the candidate should show.
            under.hidden = true;
            under.removeAttribute?.('src');
          }
          image.classList?.remove('is-arriving');
          image.classList?.remove('is-settling');
          if (under && event?.type !== 'error') {
            // The picture underneath is only for the cross-fade. Once the new one
            // is fully in, it goes: a narrower picture (a ring's strip after a
            // wider frame) must not leave the old one showing at its sides.
            const fading = under.getAttribute?.('src') || '';
            const seconds = parseFloat(win.getComputedStyle?.(image)?.transitionDuration || '0') || 0;
            win.setTimeout?.(() => {
              if (!fading || under.getAttribute?.('src') !== fading) return;
              under.hidden = true;
              under.removeAttribute?.('src');
            }, Math.ceil(seconds * 1000) + 50);
          }
          // Restarted, so each new stage drifts from the same place.
          void image.offsetWidth;
          image.classList?.add('is-settling');
        };
        if (typeof image.addEventListener === 'function') {
          image.addEventListener('load', arrived, { once: true });
          image.addEventListener('error', arrived, { once: true });
        }
        image.src = src;
        image.alt = alt;
        if (image.complete && image.naturalWidth > 0) arrived();
        figure.classList.remove('hidden');
        elements.generationModal?.classList?.add('has-picture');
      }

      function showLivePreview(worldId, frame) {
        const figure = node('generation-preview');
        if (!figure) return;
        if (!frame || !frame.file || !worldId) return;
        const key = `${worldId}:${frame.file}`;
        if (key === shownPreview && frame.stage === shownFrame?.stage
            && frame.label === shownFrame?.label && frame.note === shownFrame?.note) return;
        // Towns, roads and names keep the last picture up under their own
        // caption (world/live_preview.py): only the words change.
        stopCandidateRefinement?.();
        stopCandidateRefinement = null;
        const samePicture = key === shownPreview;
        shownPreview = key;
        shownFrame = frame;
        openingAlt = '';
        // Every frame is provisional (world/live_preview.py): the caption
        // says what it shows, that it is provisional and how far it has come.
        const picture = presentation.livePicture(frame, stageFloor);
        /* One template literal, not two joined: the endpoint contract reads
           these literally, and a split path normalises to a route that does
           not exist. */
        const id = encodeURIComponent(worldId);
        if (!samePicture) stagePicture(`/api/worlds/${id}/file/${frame.file}?frame=${Date.now()}`, picture.alt);
        renderLivePreviewCopy(picture);
      }

      function renderLivePreviewCopy(picture) {
        const image = node('generation-preview-image');
        if (image) image.alt = picture.alt;
        const label = node('generation-preview-label');
        if (label) label.textContent = picture.label;
        const tag = node('generation-preview-tag');
        if (tag) tag.textContent = picture.tag;
        const note = node('generation-preview-note');
        if (note) note.textContent = picture.note;
      }

      /* The picture a reveal opens on before the build has drawn its own:
         the candidate card the author chose, or the world being rebuilt as
         the Library shows it (a region world's region), or the picture its
         caller hands over (`given`: a new region's or disc's card, drawn
         from its planet). A new world with none opens on the moving sea
         (build-stage-forming). */
      function openingCandidatePicture(version) {
        const source = context.openingCandidateImage?.();
        if (!source || !doc.createElement || !win.URL?.createObjectURL) return;
        let attempt = 0;
        const paint = image => {
          try {
            const canvas = doc.createElement('canvas');
            if (!win.AtlasMapProjection?.paintEqualEarthPreview(canvas, image)) return;
            const requested = ++attempt;
            canvas.toBlob?.(blob => {
              if (!blob || !initialized || version !== operationVersion || requested !== attempt
                  || !state.isGenerating || shownPreview
                  || elements.generationModal?.classList?.contains('is-revealed')) return;
              const url = win.URL.createObjectURL(blob);
              candidateFrameUrls.push(url);
              openingAlt = 'The candidate you chose';
              stagePicture(url, t(openingAlt));
            }, 'image/webp', .94);
          } catch (_) {
            // A decorative picture must never delay or cancel generation.
          }
        };
        paint(source.image);
        stopCandidateRefinement = source.refine?.(image => {
          stopCandidateRefinement?.();
          stopCandidateRefinement = null;
          paint(image);
        });
      }

      function openingPicture(worldId, kind, given = '') {
        if (!presentation.describe({ kind }).reveal) return;
        const world = worldId ? (state.savedWorlds || []).find(row => row?.id === worldId) : null;
        const saved = world && world.project_status !== 'generating';
        const id = encodeURIComponent(world?.id || '');
        const picture = !saved ? '' : world.region_world ? world.region_world.picture
          : `/api/worlds/${id}/file/02_biomes.png?caption=0`;
        if (picture) {
          openingAlt = 'The world before this rebuild';
          stagePicture(String(picture), t(openingAlt));
        } else if (given) {
          openingAlt = 'The candidate you chose';
          stagePicture(String(given), t(openingAlt));
        }
      }

      /* The world as it now stands, for a finished build shown again. */
      function finishedPicture(job) {
        const world = (state.savedWorlds || []).find(row => row?.id === job.world_id);
        const region = world?.region_world ? String(world.region_world.picture || '') : '';
        if (!job.world_id) return;
        stagePicture(region || `/api/worlds/${encodeURIComponent(job.world_id)}/file/02_biomes.png?caption=0`,
          world?.name || t('The world'));
      }

      /* The reveal's words for where the build stands: the stage's plain
         line, the ladder of six stages, and the time left. ``floor`` keeps
         the ladder from stepping back when a later step reads as an
         earlier stage (the ice after the first climate). */
      let stageFloor = 0;

      function renderLadder(ladder) {
        const list = node('build-stage-ladder');
        if (!list || typeof doc.createElement !== 'function') return;
        list.textContent = '';
        ladder.forEach(rung => {
          const item = doc.createElement('li');
          item.dataset.stage = rung.key;
          item.dataset.state = rung.state;
          if (rung.state === 'current') item.setAttribute('aria-current', 'step');
          item.textContent = rung.name;
          list.appendChild(item);
        });
      }

      function setStage(job) {
        const stage = presentation.buildStage(job, stageFloor);
        const advanced = stage.index !== stageFloor;
        stageFloor = stage.index;
        if (advanced && shownFrame && job.status !== 'completed') {
          renderLivePreviewCopy(presentation.livePicture(shownFrame, stageFloor));
        }
        const line = node('build-stage-line');
        if (line && line.textContent !== stage.line) line.textContent = stage.line;
        renderLadder(stage.ladder);
        return stage;
      }

      function resetReveal() {
        stageFloor = 0;
        const modal = elements.generationModal;
        ['has-picture', 'is-details-open', 'is-revealed'].forEach(name => modal?.classList?.remove(name));
        node('btn-generation-details')?.setAttribute?.('aria-expanded', 'false');
        node('build-next-steps')?.classList?.add('hidden');
        const under = node('generation-preview-under');
        if (under) {
          under.hidden = true;
          under.removeAttribute?.('src');
        }
        node('generation-preview-image')?.removeAttribute?.('src');
        stopCandidateRefinement?.();
        stopCandidateRefinement = null;
        for (const url of candidateFrameUrls.splice(0)) win.URL?.revokeObjectURL?.(url);
        if (firstFrameUrl) win.URL?.revokeObjectURL?.(firstFrameUrl);
        firstFrameUrl = '';
        // The build before this one left its words ("Finished") by the picture.
        renderLivePreviewCopy({ alt: '', label: '', tag: '', note: '' });
        const time = node('build-time-left');
        if (time) time.textContent = '';
        setStage({ current_step: '' });
      }

      /* Where the reveal lands: on the world's own map. The world's name
         takes the stage line; a region world shows its region as the
         Library does. Every other world's last picture is the World map's
         own first frame, drawn once the world is open (revealFirstFrame). */
      function landReveal(worldId, copy) {
        if (!copy.reveal) return;
        const world = (state.savedWorlds || []).find(row => row?.id === worldId);
        if (!world) return;
        // The name, said large where the stages were: the world arriving.
        if (world.name) sayInReveal(world.name);
        const region = world.region_world ? String(world.region_world.picture || '') : '';
        if (region) stagePicture(region, t('{name}, as it opens', { name: world.name || '' }));
      }

      /* The reveal's last picture: the World map the author lands on, in
         the view, projection, turn and style it opens with, drawn from the
         map's own tiles and ink at the reveal's device pixels
         (map-first-frame.js). The pictures drawn while it built
         (world/live_preview.py) are that map's look already, so this is
         the last step of one picture, not a change of map. Where the tiles
         cannot be had, the map's own saved sheet in the same projection
         stands in. */
      let firstFrameUrl = '';

      function revealShowing(worldId) {
        const modal = elements.generationModal;
        return Boolean(modal && !modal.classList?.contains('hidden')
          && modal.classList?.contains('is-revealed') && state.activeWorldId === worldId);
      }

      async function revealFirstFrame(worldId, copy) {
        if (!copy.reveal || !revealShowing(worldId)) return false;
        const world = (state.savedWorlds || []).find(row => row?.id === worldId);
        if (world?.region_world) return false;
        const view = (state.mapCatalog || []).find(row => row?.id === state.activeLayer);
        if (!view?.url) return false;
        const lens = win.AtlasMapProjection;
        const projection = lens?.activeId?.() || view.projection?.id || 'equirectangular';
        const aspect = Number(lens?.describe?.(projection)?.aspect) || 2;
        const address = context.mapViewUrl?.(view) || view.url;
        const alt = t('{name}, as it opens', { name: world?.name || '' });
        const box = node('generation-preview-image')?.getBoundingClientRect?.() || {};
        let width = Number(box.width) || 0;
        let height = width / aspect;
        if (height > (Number(box.height) || 0)) {
          height = Number(box.height) || 0;
          width = height * aspect;
        }
        let shown = '';
        try {
          const canvas = width > 0 && height > 0 ? await win.AtlasMapFirstFrame?.draw({
            window: win, document: doc, fetch: request, view, address, projection,
            centre: lens?.centreLongitude?.() || 0, width, height,
            dpr: win.devicePixelRatio || 1, visibleTiles: win.AtlasMapTiles?.visibleTiles,
          }) : null;
          const blob = canvas ? await new Promise(resolve => canvas.toBlob(resolve, 'image/png')) : null;
          if (blob) shown = win.URL.createObjectURL(blob);
        } catch (error) {
          logError('The World map first frame could not be drawn:', error);
        }
        if (!revealShowing(worldId)) {
          if (shown) win.URL.revokeObjectURL(shown);
          return false;
        }
        if (firstFrameUrl) win.URL.revokeObjectURL(firstFrameUrl);
        firstFrameUrl = shown;
        stagePicture(shown || address, alt);
        const label = node('generation-preview-label');
        if (label) label.textContent = t(view.title || '');
        return Boolean(shown);
      }

      /* Says a line in the reveal in place of the stage: a finish, an
         error, a stop, a lost connection. */
      function sayInReveal(text) {
        const line = node('build-stage-line');
        if (line) line.textContent = String(text || '');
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

      /* Your defaults (M3): the map look and shallows the author made their
         default (app-settings.js `defaults.mapLook`) are set on a world
         Create has just built, as the author would set them under Map look,
         before its maps first open. The build itself never reads them, so
         with nothing saved the world is exactly what the build wrote; a
         bound Atlas Edition keeps the look it was bound under. */
      async function applyNewWorldLook(worldId, data) {
        const look = (context.preferences || globalThis.atlasAppSettings)?.get?.()?.defaults?.mapLook;
        if (!worldId || !look || typeof look !== 'object') return false;
        const edition = data?.outputs?.atlas_edition?.state;
        if (edition && edition !== 'none') return false;
        // A built world opens in Natural with a shelf glow; only a change is sent.
        const updates = {};
        if (typeof look.map_style === 'string' && look.map_style !== 'natural') updates.map_style = look.map_style;
        if (typeof look.shallows === 'string' && look.shallows !== 'glow') updates.shallows = look.shallows;
        if (!Object.keys(updates).length) return false;
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/presentation`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(updates) });
          return Boolean(response?.ok);
        } catch (error) {
          logError('The default map look could not be set:', error);
          return false;
        }
      }

      function hideLivePreview() {
        shownPreview = '';
        shownFrame = null;
        openingAlt = '';
        node('generation-preview')?.classList.add('hidden');
        resetReveal();
      }

      let nextStage = {};
      function presentJob(job) {
        const copy = presentation.describe(job);
        if (job.kind && job.kind !== 'generation') context.setGenerationRecipeNote?.(null);
        const title = node('modal-title');
        if (title) title.textContent = copy.identity || copy.title;
        const note = node('build-source-note');
        if (note) {
          // A build that is one of two says what the second is.
          const next = job.world_id === nextStage.worldId && job.kind === 'generation' ? nextStage.text : '';
          note.textContent = copy.identity ? [next, presentation.buildNotice(job)].filter(Boolean).join(' ') : '';
          note.hidden = !note.textContent;
        }
        const library = node('btn-generation-library');
        if (library) library.hidden = !copy.identity || job.status !== 'completed';
        // A world's build is the full-screen reveal; anything else the
        // compact window (job-presentation.js says which).
        elements.generationModal?.classList?.toggle('is-reveal', Boolean(copy.reveal));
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
        if ((copy.sheets || (copy.reveal && !state.isGenerating)) && job.status === 'completed') {
          const review = nameReview(job);
          if (elements.generationStepText) {
            const said = copy.sheets ? copy.completed : presentation.stepText(job);
            elements.generationStepText.textContent = withNameReview(said, review);
          }
          showNameReview(review);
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
          // The full-screen reveal opened on an empty night with no words:
          // its picture and lines had come from polls this page never made.
          if (copy.reveal && !elements.generationModal?.classList?.contains('is-revealed')) {
            setStage({ status: 'completed' });
            sayInReveal(copy.title);
            setRevealTime(null, presentation.stepText(job));
            if (!elements.generationModal?.classList?.contains('has-picture')) finishedPicture(job);
            elements.generationModal?.classList?.add('is-revealed');
          }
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
        // The reveal says it waits, and how long it has, in its own line.
        sayInReveal(queue.step);
        setRevealTime(null, presentation.queueText(
          { status: 'queued', queue: { waited: queue.waited } }, formatDuration).clock);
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
        setRevealTime({ status: 'running', eta, progress: percent, eta_range: estimate.range,
          eta_confidence: estimate.confidence });
      }

      /* The reveal's time left: one plain sentence (job-presentation.js
         plainTimeLeft), or a closing line once the run has ended. */
      function setRevealTime(job, closing = null) {
        const line = node('build-time-left');
        if (!line) return;
        const text = closing ?? presentation.plainTimeLeft(job);
        if (line.textContent !== text) line.textContent = text;
      }

      // "Worker active 3s ago · using 7.9 GB · 6.1 GB free of 32 GB" — and a
      // warning when free memory has run out (every step is then many times
      // slower) or when the run has said nothing for minutes.

      function formatGigabytes(bytes) {
        const value = Number(bytes || 0) / 1e9;
        return `${value >= 10 ? value.toFixed(0) : decimalText(value.toFixed(1))} GB`;
      }

      // A window of 21 MB read "0.0 GB" beside a 5 GB build.
      function formatMemory(bytes) {
        const value = Number(bytes || 0);
        return value < 0.95e9 ? `${Math.max(1, Math.round(value / 1e6))} MB` : formatGigabytes(value);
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
          idle < 5 ? t('Worker active now')
            : t('Worker last reported {time} ago', { time: formatDuration(Math.round(idle)) }),
        ];
        // The whole app as the system's monitor counts it, the build's share
        // beside it; the worker alone was half of what Task Manager showed.
        // Freed memory the build keeps for reuse (Windows) is said as such:
        // it is handed back when the machine runs short.
        const parked = Number(worker.parked_bytes || 0);
        const kept = parked >= 0.5e9 ? t('{size} of it kept for reuse', { size: formatGigabytes(parked) }) : '';
        // The build's helper processes are the build's: they were counted
        // as the window's, which then read 6 GB beside Task Manager's 21 MB.
        const helpers = Math.max(0, Math.round(Number(worker.helper_count || 0)));
        const buildSaid = memory => [helpers > 1
          ? t('{memory} across {count} processes', { memory, count: helpers + 1 }) : memory, kept]
          .filter(Boolean).join(', ');
        if (app > 0 && windowBytes !== null) {
          parts.push(t('CartoVox using {total} (build {build}, window {window})', {
            total: formatGigabytes(app), build: buildSaid(formatMemory(build)), window: formatMemory(windowBytes) }));
        } else if (build > 0) parts.push(t('using {memory}', { memory: buildSaid(formatMemory(build)) }));
        else if (rss > 0) parts.push(t('using {memory}', { memory: formatGigabytes(rss) }));
        if (total > 0) {
          parts.push(t('{free} free of {total}', { free: formatGigabytes(available), total: formatGigabytes(total) }));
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

      /* ``running``: the job is still going though it cannot be stopped
         (a flat world's build, a rebuild past the point where it rewrites
         the world). Cancel then stays in view, unavailable, saying why: a
         build with no visible way out reads as a trap. ``stopping``: Cancel
         was pressed and the run is on its way to a safe point; a button
         offering Cancel again read as a click that was lost. */
      function setCancellationAvailable(available, atlasPhase = false, running = false, stopping = false) {
        const button = elements.btnCancelGeneration;
        if (available && elements.generationModal) {
          elements.generationModal.dataset.interactionState = 'loading';
        }
        node('btn-work-elsewhere')?.classList?.toggle('hidden', !available && !running);
        const note = node('generation-operation-note');
        if (note) {
          note.textContent = available
            ? atlasPhase
              ? t('Stop saves the plates drawn so far; the rest can follow later.')
              : t('Cancel stops at the next safe point; nothing is replaced.')
            : '';
        }
        if (!button) return;
        const shown = available || running;
        button.classList?.toggle('hidden', !shown);
        button.hidden = !shown;
        interactionState?.setDisabled?.(
          button, stopping || !available,
          stopping ? 'The run stops at the next safe point.'
            : running ? 'This part of the build cannot be stopped; it is safe to work elsewhere while it finishes.'
            : 'Cancellation becomes available after a run starts.');
        button.setAttribute?.('aria-hidden', shown ? 'false' : 'true');
        button.textContent = stopping ? t('Stopping…')
          : atlasPhase ? t('Stop after this plate') : t('Cancel run');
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
        translateProgress = null;
        abandonRegionView?.();
      }

      /* The job this page follows is background plate drawing, which gives
         way to a build the author starts (job-presentation.js). */
      function yielding() {
        return Boolean(state.isGenerating && presentation.yieldsToAuthor?.(state.generationJobKind));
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
            t('The build could not start: {error}. Nothing was replaced, and your settings are kept.', { error: error.message });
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
          return hook?.(data);
        } catch (error) {
          logError(`Generation ${label} hook failed:`, error);
        }
      }

      /* Nothing was started, so nothing failed: put the build's window away. */
      function standDown() {
        state.isGenerating = false;
        state.activeJobId = null;
        state.cancelWhenStarted = false;
        setCancellationAvailable(false);
        elements.generationProgressBar?.classList?.remove('working');
        hideLivePreview();
        elements.generationModal?.classList?.add('hidden');
      }

      /* A world that needs more memory than is free: say so before it
         starts and offer the largest size that fits. Returns what to start
         instead, or null to stay in Create. */
      async function resolveShortMemory(record) {
        const memory = globalThis.AtlasInterfaceLanguage?.sayAll?.(record) || record;
        const answer = await context.requestConfirmation({
          eyebrow: 'Memory',
          title: memory.possible ? 'Not enough free memory for this build'
            : 'This computer has too little memory for this build',
          description: memory.text,
          confirmLabel: memory.offer ? memory.offer_label
            : memory.possible ? memory.anyway_label : 'Back to Create',
          alternativeLabel: memory.offer && memory.possible ? memory.anyway_label : '',
        });
        const anyway = answer === 'alternative' || (answer === true && !memory.offer && memory.possible);
        if (anyway) return { acceptMemory: true };
        if (answer !== true || !memory.offer) return null;
        const size = [...(doc?.querySelectorAll?.('input[name="header-tier"]') || [])]
          .find(input => input.value === memory.offer);
        if (!size) return null;
        size.checked = true;
        if (typeof Event === 'function') size.dispatchEvent?.(new Event('change', { bubbles: true }));
        return {};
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
        if (state.isGenerating && !yielding()) {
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
        if (!initialized || (state.isGenerating && !yielding())) return false;
        // The build takes this page's one job line from the background
        // plates, which pause on the server until it is done.
        if (state.isGenerating) invalidatePoll();
        askToNotify();

        const imported = state.terrainImportUpload;
        // The Build step's "Name this world"; blank keeps the generated name.
        const nameField = node('create-world-name');
        const typedName = String(nameField?.value || '')
          .split(/\s+/).filter(Boolean).join(' ').slice(0, 120);
        // A world made from a Deep Time era is named in that era's own review
        // (geologic-history.js), blank for a generated name: Create's field
        // belongs to the build Create starts, and held the last world's name.
        const chosenName = typeof options.worldName === 'string'
          ? options.worldName.split(/\s+/).filter(Boolean).join(' ').slice(0, 120) : null;
        // An imported map's Build step carries the same field, so a name
        // typed there (or left blank on purpose) is the answer; the dialog
        // is for a build started where that field is out of sight.
        const fieldInSight = Boolean(nameField && nameField.offsetParent);
        if ((imported?.drawn || fieldInSight) && nameField) {
          if (imported) imported.world_name = chosenName ?? typedName;
        } else if (imported && context.requestTextInput) {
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
        state.generationJobKind = 'generation';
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
        const overrides = { ...inputs.overrides };
        if (options.foundationHistoryId && options.generatedLore) {
          overrides.generated_lore = options.generatedLore;
        }
        const overrideCount = Object.keys(overrides).length;
        const shape = imported?.interpretation?.shape;
        const candidate = shape ? null : context.chosenCandidate?.(seed) || null;
        const accepted = !shape && !options.foundationHistoryId
          && context.acceptedShape?.(seed, preset, inputs, candidate);
        const restored = !accepted && !candidate && !shape && !options.foundationHistoryId
          ? context.recipeCandidate?.(seed, preset, inputs) : null;
        const discoveryBox = node('collection-discover');
        const discovering = Boolean(discoveryBox?.checked && !imported
          && !options.foundationHistoryId && !candidate && !restored && !accepted);
        // Switching from Discover to an import, kept era or chosen candidate
        // must not randomize that foundation's seed or leave a rejected build.
        if (discoveryBox && !discovering) discoveryBox.checked = false;
        const worldName = imported?.world_name || (!imported ? chosenName ?? typedName : '');
        state.rememberedRecipe = context.rememberGenerationRecipe?.(preset, worldName) || null;
        context.setGenerationRecipeNote?.(null);
        const atlasNode = node('header-atlas');
        const atlas = !shape && (atlasNode ? Boolean(atlasNode.checked) : true);
        const atlasOptions = context.collectAtlasOptions?.() || {};
        const tier = (() => {
          const chosen = doc?.querySelector?.(
            'input[name="header-tier"]:checked');
          return ['sketch', 'quick', 'full'].includes(chosen?.value)
            ? chosen.value : 'full';
        })();
        const fit = Boolean(state.createFitSelected) && !atlas;
        const fitBudget = (() => {
          const raw = node('header-fit-memory')?.value;
          if (raw === '' || raw === null || raw === undefined) return null;
          const gb = Number(raw);
          return Number.isFinite(gb) && gb >= 0 ? Math.round(gb * 1e9) : null;
        })();

        hideLivePreview();
        elements.generationModal?.classList?.remove('hidden');
        presentJob({ kind: 'generation', status: 'running' });
        // Start with the chosen candidate in the same projection as the
        // simulated frames that will replace it. Direct builds wait for relief.
        if (accepted) {
          openingAlt = 'The candidate you chose';
          stagePicture(accepted.picture, t(openingAlt));
        } else if (candidate && !imported) openingCandidatePicture(version);
        if (elements.generationModal) {
          elements.generationModal.dataset.interactionState = 'loading';
        }
        if (elements.generationProgressBar) {
          elements.generationProgressBar.style.width = '0%';
          elements.generationProgressBar.classList.add('working');
          elements.generationProgressBar.classList.remove('failed');
        }
        if (elements.generationStepText) {
          elements.generationStepText.textContent = t('Setting the world in motion…');
        }
        setRevealTime({ status: 'running' });
        if (elements.generationSubtitle) {
          elements.generationSubtitle.textContent =
            `${t('Seed {seed}', { seed })} · ${preset}`
            + (options.foundationHistoryId ? ` · ${t('selected deep-time era')}` : '')
            + (overrideCount
              ? ` · ${overrideCount === 1 ? t('1 custom setting') : t('{count} custom settings', { count: overrideCount })}`
              : ` · ${t('preset defaults')}`)
            + (fit ? ` · ${t('fit to my memory')}` : tier === 'full' ? '' : ` · ${tier}`)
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
        showNameReview({ waiting: 0, capitals: 0 });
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
              ...(!fit && !imported && !options.foundationHistoryId && !discovering
                && ['quick', 'full'].includes(tier) ? { progressive: true } : {}),
              ...(fit ? { fit: true,
                ...(fitBudget !== null ? { fit_budget_bytes: fitBudget } : {}) } : {}),
              memory_profile: node('header-memory-profile')?.value || 'standard',
              // The server asks before a build this computer has no room for.
              ...(context.requestConfirmation ? { memory_check: true } : {}),
              ...(options.acceptMemory ? { accept_memory: true } : {}),
              brief: inputs.brief ?? null,
              overrides,
              planet_profile: inputs.planet_profile ?? null,
              tectonic_intent: inputs.tectonic_intent ?? null,
              foundation_history_id: options.foundationHistoryId || null,
              terrain_import: terrainGenerationUpload(state.terrainImportUpload),
              ...(worldName ? { name: worldName } : {}),
              nation_brief: context.nationBriefPayload?.(),
              ...(candidate ? { candidate } : restored || {}),
              ...(accepted ? { candidate_shape: accepted.record, ...(imported ? { own_map: 'copy' } : {}) } : {}),
              ...homeFateField(),
            }),
          });
          const data = await response.json();
          if (!initialized || version !== operationVersion) return false;
          if (response.status === 409 && data.refused && data.memory && context.requestConfirmation) {
            standDown();
            const retry = await resolveShortMemory(data.memory);
            return retry && initialized && version === operationVersion
              ? start(seed, preset, { ...options, ...retry }) : false;
          }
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
            // A world Create made from nothing opens in the author's default
            // look; an imported map keeps the look its own picture chose.
            newWorld: !imported,
            // A fit build's base tier is a grid size, not the author's choice:
            // its finish names Fit to my memory, not "Quick" or "Full".
            fit: Boolean(fit && !atlas),
            doneText: atlas
              ? 'Your world is saved, with its maps, its illustrated atlas, its places and their story.'
              : fit
                ? 'Your fit-to-memory world is saved: its maps, its places and their story. Its illustrated atlas can be drawn any time from Atlas.'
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
            && state.activeJobId !== worldId && !yielding()) {
          return false;
        }

        operationVersion += 1;
        state.isGenerating = true;
        state.activeJobId = worldId;
        const kind = options.kind || 'generation';
        state.generationJobKind = kind;
        const stepText = options.startText || t('Setting the world in motion…');

        hideLivePreview();
        nextStage = { worldId, text: options.next || '' };
        elements.generationModal?.classList?.remove('hidden');
        presentJob({ kind, status: 'running', world_id: worldId });
        openingPicture(worldId, kind);
        setRevealTime({ status: 'running' });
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
        showNameReview({ waiting: 0, capitals: 0 });
        // An attached job may be committing a protected world edit. Keep
        // Work elsewhere available until the first poll reports cancellable.
        setCancellationAvailable(false, false, true);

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
        /* A caller that builds a world of its own (a region or disc world,
           region-create.js) asks for the reveal, which then opens on the
           world's stages as Create's builds do. */
        if (options.reveal) {
          hideLivePreview();
          elements.generationModal?.classList?.remove('hidden');
          openingPicture(worldId, options.kind || 'generation', options.openingPicture);
        } else {
          // Keep a saved picture until replaced, but reset live frame identity
          // even when the next job is rebuilding the same world.
          if (isRebuildFrame(node('generation-preview-image')?.getAttribute?.('src'))) {
            hideLivePreview();
          }
          shownPreview = '';
          shownFrame = null;
          openingAlt = '';
          // The next job's stages start from the first rung.
          stageFloor = 0;
          elements.generationModal?.classList?.remove('is-revealed');
          node('build-next-steps')?.classList?.add('hidden');
        }
        releaseDrawingAfterWorldSwitch();
        if (changesOpenWorld(options.kind || 'generation')
            && ![...drawingHolds].some(hold => hold.worldId === worldId)) holdDrawing(worldId);
        const ownedDrawing = [...drawingHolds].filter(hold => hold.worldId === worldId);
        const releaseDrawing = () => ownedDrawing.forEach(hold => hold.release());
        const regionView = options.regionView;
        const finishRegionView = (hook, data) => {
          if (abandonRegionView !== abandon) return;
          abandonRegionView = null;
          releaseDrawing();
          invokeHook(hook, data, 'regional map completion');
        };
        const abandon = () => finishRegionView(options.onCancel);
        if (regionView) abandonRegionView = abandon;
        const token = pollVersion;
        state.isGenerating = true;
        if (doc.body?.dataset) doc.body.dataset.buildActive = '1';
        state.activeJobId = worldId;
        state.generationJobKind = options.kind || 'generation';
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
        let lastProgress = null;
        // Where the build's world went when its folder took its name; told once.
        let movedTo = null;
        presentJob({ kind, status: 'running', world_id: worldId });
        const timers = { tick: null, poll: null };

        const current = () => initialized && token === pollVersion;
        const stop = () => {
          clearTimers(timers);
          if (activeTimers === timers) {
            activeTimers = { tick: null, poll: null };
            translateProgress = null;
            if (doc.body?.dataset) delete doc.body.dataset.buildActive;
          }
        };

        translateProgress = () => {
          if (!lastProgress) return;
          if (queued) {
            queued = presentation.queueText({
              ...lastProgress, queue: { ...lastProgress.queue, waited: queued.waited },
            }, formatDuration);
            setQueue(queued);
          } else {
            setStage(lastProgress);
            if (lastProgress.current_step && elements.generationStepText) {
              elements.generationStepText.textContent = presentation.stepText(lastProgress);
            }
            setClock(percent, elapsed, eta, estimate);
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
            state.generationJobKind = kind;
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
            const going = data.status === 'running' || data.status === 'queued';
            lastProgress = going ? { ...data, kind } : null;
            setCancellationAvailable(Boolean(data.cancellable && going), atlasStop, going,
              Boolean(going && data.cancel_requested));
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
            // The reveal's stage line and ladder follow the step; a queued
            // run says what it waits for instead (setQueue).
            if (data.status === 'running' && !queued) setStage({ ...data, kind });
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
            // A successful rebuild also discards its provisional frames.
            if (data.status !== 'cancelled' && data.status !== 'failed'
                && (data.status !== 'completed' || !isRebuildFrame(data.live_preview?.file))) {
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
              world_name: data.world_name,
              cancellable: data.cancellable,
              atlas_phase: data.atlas_phase,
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
              const review = nameReview(data);
              if (elements.generationStepText) {
                const finished = resolutionUpgrade
                  ? t(doneText || 'The world is rebuilt in full detail.')
                  // Opened at once as a Sketch: the finish says what is still
                  // coming rather than naming a tier the author did not pick.
                  : data.outputs?.refining
                    ? t('Your world is ready to explore. Its {tier} detail is still being made, and place names may change when it arrives.',
                      { tier: data.outputs.refining === 'full' ? t('Full') : t('Quick') })
                  : copy.sheets || copy.file ? copy.completed
                  : atlasRender.available_later
                    ? t(options.fit && doneText ? doneText
                      : PLATES_LATER[data.outputs?.tier] || PLATES_LATER.full)
                    : deferred
                      ? (deferred === 1
                        ? t('Your world is saved. 1 atlas plate is left to draw later from Atlas.')
                        : t('Your world is saved. {count} atlas plates are left to draw later from Atlas.', { count: deferred }))
                      : t(doneText
                        || 'Done. Everything you asked for is saved.');
                elements.generationStepText.textContent = withNameReview(finished, review);
              }
              showNameReview(review);
              if (elements.generationClock) {
                elements.generationClock.textContent =
                  t('finished in {time}', { time: formatDuration(elapsed) });
              }
              // The reveal's moment: every rung lit, the finish said plainly
              // and the picture settling (is-revealed, generation-dock.css).
              setStage({ status: 'completed' });
              // The first of two builds is not the finish: the reveal and the
              // dock stay, saying what comes next, until the second takes over
              // (a region's globe read "Complete · Open the map" meanwhile).
              const handover = Boolean(options.reveal && options.next);
              if (handover) {
                sayInReveal(options.nextStep);
                setRevealTime(null, '');
                context.showDock?.({ kind, world_id: data.world_id || worldId, world_name: data.world_name,
                  status: 'running', progress: 100, current_step: options.nextStep, elapsed, eta: null });
              } else {
                sayInReveal(copy.title);
                setRevealTime(null, `${elements.generationStepText?.textContent || ''} `
                  + t('Built in {time}.', { time: formatDuration(elapsed) }));
                elements.generationModal?.classList?.add('is-revealed');
              }
              // The globe alone is not the map they asked for: nothing to open yet.
              elements.btnViewGeneratedWorld?.classList?.toggle('hidden', handover);
              /* The last picture's caption said the maps and story were
                 "still being written" under "World ready" (fresh-eyes walk,
                 Delta V16): once the build ends it is the finished map. */
              if (!handover && !node('generation-preview')?.classList?.contains('hidden')) {
                const tag = node('generation-preview-tag');
                if (tag) tag.textContent = t('Finished');
                const note = node('generation-preview-note');
                if (note) note.textContent = t('The world is built. Open the map to see every layer.');
              }
              context.setGenerationRecipeNote?.(kind === 'generation' ? state.rememberedRecipe : null);
              keepLogAtEnd(followingLog);

              // A regional Sculpt refresh owns the open region's final read.
              // Its saved map is ready independently of the Library listings.
              if (regionView) {
                const matching = kind === 'region_map' && data.world_id === worldId
                  && data.outputs?.region === regionView.region && data.outputs?.level === regionView.level
                  && data.outputs?.status === 'generated';
                state.isGenerating = false;
                state.activeJobId = null;
                finishRegionView(matching ? options.onComplete : options.onFailure, data);
                await refreshArchive();
                if (currentRequest()) notifyBuildEnd(true, worldId, elements.generationStepText?.textContent);
                return;
              }

              if (options.newWorld && kind === 'generation') {
                await applyNewWorldLook(data.world_id || worldId, data);
              }
              await refreshArchive();
              if (currentRequest() && kind === 'generation' && state.rememberedRecipe) {
                const world = (state.savedWorlds || []).find(row => row.id === (data.world_id || worldId));
                const recipe = context.nameGenerationRecipe?.(state.rememberedRecipe, world?.name);
                if (recipe && recipe !== state.rememberedRecipe) {
                  state.rememberedRecipe = recipe;
                  context.setGenerationRecipeNote?.(recipe);
                }
              }
              if (!handover) notifyBuildEnd(true, data.world_id || worldId, elements.generationStepText?.textContent);
              if (!currentRequest()) return;
              if (!handover) landReveal(data.world_id || worldId, copy);
              // A caller that asked for the reveal opens its world itself
              // (region-create.js): the reveal gives way to that live map.
              if (options.reveal && !handover) elements.generationModal?.classList?.add('hidden');
              const second = invokeHook(options.onComplete, data, 'completion');
              if (handover) {
                Promise.resolve(second).then(started => {
                  // Refused: its starter says why on its own card.
                  if (started === false && current()) {
                    elements.generationModal?.classList?.add('hidden');
                    node('btn-dock-dismiss')?.click?.();
                  }
                });
              }
              const finishedId = data.world_id || worldId;
              // A rebuilt open world resumes drawing only after its fresh
              // catalogue is loaded, including when the progress modal closes.
              try {
                if (!handover && !copy.sheets && kind !== 'large_map_export' && kind !== 'seasonal_plates' && kind !== 'web_export' && finishedId
                    && (!elements.generationModal?.classList?.contains('hidden')
                      || state.activeWorldId === finishedId)) {
                  await context.loadWorldIntoStudio?.(finishedId, {
                    restoreTab: state.activeWorldId !== finishedId,
                    ...(kind === 'generation' ? { fresh: true } : {}),
                  });
                  // The author asked for the finer world. Give them the live
                  // Sketch now, with the Stop control in the publication strip.
                  if (current() && data.outputs?.refining && state.activeWorldId === finishedId) {
                    elements.generationModal?.classList?.add('hidden');
                    node('btn-dock-dismiss')?.click?.();
                  }
                  // Not waited for: the map's tiles may take a moment, and
                  // the reveal's next steps need not wait on a picture.
                  revealFirstFrame(finishedId, copy).catch(error =>
                    logError('The World map first frame could not be drawn:', error));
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
              // The first three things to do, once the world is the one open.
              if (copy.nextSteps && copy.reveal && state.activeWorldId === finishedId
                  && !elements.generationModal?.classList?.contains('hidden')) {
                node('build-next-steps')?.classList?.remove('hidden');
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
              sayInReveal(elements.generationStepText?.textContent);
              setRevealTime(null, '');
              context.setGenerationRecipeNote?.(kind === 'generation' ? state.rememberedRecipe : null);
              notifyBuildEnd(false, worldId, data.error || '');
              if (regionView) finishRegionView(options.onFailure, data);
              else invokeHook(options.onFailure, data, 'failure');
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
                  data.current_step ? presentation.stepText(data) : t('Stopped safely. Nothing was replaced.');
              }
              if (elements.generationClock) {
                elements.generationClock.textContent =
                  t('cancelled after {time}', { time: formatDuration(elapsed) });
              }
              sayInReveal(t('Stopped safely. Nothing was replaced.'));
              setRevealTime(null, '');
              context.setGenerationRecipeNote?.(kind === 'generation' ? state.rememberedRecipe : null);
              if (regionView) finishRegionView(options.onCancel, data);
              await refreshArchive();
              if (!currentRequest()) return;
              if (!regionView) invokeHook(options.onCancel, data, 'cancellation');
              releaseDrawing();
            }
          } catch (error) {
            if (!currentRequest()) return;
            lastProgress = null;
            logError('Poll error:', error);
            if (elements.generationModal) {
              elements.generationModal.dataset.interactionState = 'retrying';
            }
            const lost = t('Lost touch with CartoVox for a moment; the build is probably still going. Trying again…');
            if (elements.generationStepText) elements.generationStepText.textContent = lost;
            sayInReveal(lost);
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

      /* Details opens the engine's own account (the step, the clock, the
         machine's memory and the log) as a drawer beside the reveal. */
      function setDetailsOpen(open) {
        elements.generationModal?.classList?.toggle('is-details-open', open);
        node('btn-generation-details')?.setAttribute?.('aria-expanded', open ? 'true' : 'false');
        if (open) keepLogAtEnd(true);
        node(open ? 'btn-close-generation-details' : 'btn-generation-details')?.focus({ preventScroll: true });
      }

      function onRevealKeyDown(event) {
        const modal = elements.generationModal;
        if (event.key !== 'Escape' || event.defaultPrevented || modal.inert
            || modal.classList.contains('hidden') || !modal.classList.contains('is-details-open')) return;
        event.preventDefault();
        setDetailsOpen(false);
      }

      /* The three first things to do with a world that has just been built.
         The world is already open behind the reveal (the finish loads it),
         so each leaves the reveal for its own workspace. */
      function nextStep(which) {
        const modal = elements.generationModal;
        modal?.classList?.add('hidden');
        node('btn-dock-dismiss')?.click?.();
        if (which === 'atlas') context.switchTab?.('atlas');
        else if (which === 'campaign') context.switchTab?.('campaign');
        else {
          context.switchTab?.('studio');
          interactionState?.notify?.(doc, {
            kind: 'completed',
            title: 'Double-click any place on the map to ask why',
            detail: 'Every place can say why it is wet or dry, high or low, settled or wild.',
          });
        }
      }

      function onRevealClick(event) {
        const target = event.target;
        if (target?.closest?.('#btn-generation-details')) {
          setDetailsOpen(!elements.generationModal.classList.contains('is-details-open'));
          return;
        }
        if (target?.closest?.('#btn-close-generation-details')) {
          setDetailsOpen(false);
          return;
        }
        const step = target?.closest?.('[data-build-next]');
        if (step) nextStep(step.dataset.buildNext);
      }

      function onLanguageChange() {
        if (!state.isGenerating || elements.generationModal?.classList?.contains('is-revealed')) return;
        translateProgress?.();
        if (shownFrame) renderLivePreviewCopy(presentation.livePicture(shownFrame, stageFloor));
        else {
          const image = node('generation-preview-image');
          if (image && openingAlt) image.alt = t(openingAlt);
        }
      }

      const HOME_FATE_NOTES = Object.freeze({
        '': 'A living world, as the climate grows it.',
        ruined: 'Keep the shape. Strip the life.',
        recovering: 'Recovery walks the same climate back, from wasteland to the world as it was.',
      });

      function homeFateField() {
        const fate = node('home-fate-pills')?.querySelector?.('[data-home-fate][aria-pressed="true"]')?.dataset?.homeFate;
        return fate ? { home_fate: fate, lang: doc.documentElement.lang } : {};
      }

      function bindHomeFate() {
        const host = node('home-fate-pills');
        if (!host || host.dataset.homeFateBound) return;
        host.dataset.homeFateBound = '1';
        host.addEventListener('click', (event) => {
          const pill = event.target.closest?.('[data-home-fate]');
          if (!pill || !host.contains(pill)) return;
          for (const button of host.querySelectorAll('[data-home-fate]')) {
            const on = button === pill;
            button.classList.toggle('active', on);
            button.setAttribute('aria-pressed', String(on));
          }
          const note = node('home-fate-note');
          const key = HOME_FATE_NOTES[pill.dataset.homeFate] || HOME_FATE_NOTES[''];
          if (note) {
            note.setAttribute('data-i18n', key);
            note.textContent = t(key);
          }
        });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        bindHomeFate();
        win.addEventListener?.('beforeunload', abortPendingPoll);
        win.addEventListener?.('pagehide', abortPendingPoll);
        win.addEventListener?.('atlas:interface-language-changed', onLanguageChange);
        elements.generationModal?.addEventListener?.('click', onRevealClick);
        elements.generationModal?.addEventListener?.('keydown', onRevealKeyDown);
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
        win.removeEventListener?.('atlas:interface-language-changed', onLanguageChange);
        elements.generationModal?.removeEventListener?.('click', onRevealClick);
        elements.generationModal?.removeEventListener?.('keydown', onRevealKeyDown);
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
