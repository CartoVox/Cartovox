/* Only loaded on opening a world. The Library needs neither a map
   decoder nor a background publication monitor at first paint. */
(function attach(root) {
  'use strict';

  function create({ t, actions, state }) {
    /* Resolves once the open world's map picture is decoded, or after
       ``limit`` ms (a region world opens on its region; a picture can
       fail). */
    function mapPictureShown(worldId, limit, signal) {
      const image = document.getElementById('active-map-img');
      const source = image?.getAttribute('src') || '';
      if (signal.aborted || !image || !source.includes(`/worlds/${encodeURIComponent(worldId)}/`)
          || (image.complete && image.naturalWidth > 0)) return Promise.resolve();
      return new Promise(resolve => {
        const heard = new AbortController();
        const done = () => { heard.abort(); clearTimeout(timer); resolve(); };
        const timer = setTimeout(done, limit);
        image.addEventListener('load', done, { signal: heard.signal });
        image.addEventListener('error', done, { signal: heard.signal });
        signal.addEventListener('abort', done, { signal: heard.signal });
      });
    }

    /* The whole world record once its head has opened the map
       (GET /api/worlds/{id}; the head is ?part=head, world/manager.py
       get_world): the open world's data becomes it, and everything after
       the picture reads it. A flat world's record comes whole. */
    async function wholeRecord(head, signal) {
      if (head.record_part !== 'head') return head;
      const res = await fetch(`/api/worlds/${encodeURIComponent(head.id)}`, { signal });
      const world = await res.json();
      if (!res.ok) throw new Error(world.error || t('Could not open that world'));
      if (!signal.aborted && state.activeWorldData === head) state.activeWorldData = world;
      return world;
    }

    let stopWatching;
    function watchPublication(head, signal) {
      stopWatching?.();
      if (!head.publication) return;
      const strip = document.getElementById('publication-strip');
      const text = strip.querySelector('span');
      const button = strip.querySelector('button');
      const url = `/api/worlds/${encodeURIComponent(head.id)}/publication`;
      let timer;
      let serial = 0;
      let refining = Boolean(head.publication.refining);
      let stopping = false;
      const current = () => !signal.aborted && state.activeWorldId === head.id && stopWatching === stop;

      function stop() {
        clearTimeout(timer);
        signal.removeEventListener('abort', stop);
        if (stopWatching !== stop) return;
        stopWatching = null;
        button.onclick = null;
        strip.hidden = true;
        document.body.classList.remove('has-publication-strip');
      }
      function show(progress) {
        if (progress.refining && !['failed', 'paused'].includes(progress.state)) {
          refining = true;
          const tier = progress.refining === 'full' ? t('Full') : t('Quick');
          stopping = progress.stopping;
          // The finer land names its places afresh: said while an author can
          // still keep the Sketch they have begun to write about.
          text.textContent = progress.stopping ? t('Stopping…')
            : [!progress.percent ? t('Preparing to refine to {tier}…', { tier })
              : t('Refining to {tier}… {percent}%', { tier, percent: progress.percent }),
            t('Place names may still change')].join(' · ');
          button.textContent = t('Keep Sketch');
          button.dataset.tip = t('Stop refinement and keep this world and your edits at Sketch resolution.');
          button.disabled = progress.stopping;
          button.onclick = () => update('stop-refining');
          strip.hidden = false;
          document.body.classList.add('has-publication-strip');
          timer = setTimeout(update, 750);
          return;
        }
        const paused = ['paused', 'failed'].includes(progress.state);
        const names = { checkpoint: t('Rebuild checkpoints'), goods: t('Goods'), arms: t('Realm arms'), cities: t('City plans'),
          vault: t('Compendium'), books: t('Realm handbooks'), checks: t('Checks') };
        const products = progress.pending?.map(key => names[key]).filter(Boolean) || [];
        const pending = products.join(', ');
        if (progress.state === 'failed') {
          const reason = { space: t('Not enough disk space'), access: t('Write permission denied'),
            checks: t('Invalid publication data'), interrupted: t('Writer interrupted'),
            connection: t('Could not check progress') };
          text.textContent = [t('Map saved'), t('Last error') + ' · ' + (reason[progress.error] || t('Writing failed')),
            pending].filter(Boolean).join(' · ');
        } else {
          text.textContent = paused ? [t('The map is saved. Writing is paused.'), pending].filter(Boolean).join(' · ')
            : t('Map saved') + ' · ' + t('Still writing {products}', { products: pending || names.checks });
        }
        button.textContent = paused ? t('Resume') : t('Pause');
        button.dataset.tip = paused ? t('Finish writing the files for this world.')
          : t('Pause after the current files. Opening a tool that needs them resumes writing.');
        button.disabled = progress.state === 'stopping';
        button.onclick = () => update(paused ? 'resume' : 'pause');
        strip.hidden = false;
        document.body.classList.add('has-publication-strip');
        timer = setTimeout(update, paused ? 3000 : 750);
      }
      async function update(action) {
        clearTimeout(timer);
        if (!current()) return stop();
        const ticket = ++serial;
        if (action) button.disabled = true;
        try {
          const res = await fetch(url, { signal, cache: 'no-store', ...(action && {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action }),
          }) });
          if (!res.ok) throw new Error(res.statusText);
          const progress = await res.json();
          if (!current() || ticket !== serial) return;
          if (progress.refining || progress.state !== 'complete') return show(progress);
          // The first picture's record could still be missing the freshly
          // calculated goods, arms and city plans. Don't reload the map.
          await state.worldMapShown;
          if (!current()) return;
          const held = state.activeWorldData;
          const full = await wholeRecord(head, signal);
          if (!current()) return;
          // An edit saved while this was read brought a newer record.
          const newest = () => (state.activeWorldData === held || state.activeWorldData === full
            ? full : state.activeWorldData);
          const refined = refining && full.manifest?.resolved_config?.width > head.manifest?.resolved_config?.width;
          if (refined) {
            // Refresh just the map and its data. Reopening the workspace
            // would replace editors (including any unsaved text) and tools.
            state.activeWorldData = newest();
            await actions.loadMapCatalog(null, signal, { preserveCamera: true });
            if (!current()) return;
            actions.renderStatsStrip(full.stats || full.summary?.planet || {});
            actions.loadSimulationHealth(full);
            await actions.loadArchive();
            if (!current()) return;
          }
          if (refining && !refined && !stopping && action !== 'stop-refining') {
            text.textContent = t('Refinement stopped. Your Sketch and edits are safe.');
            button.textContent = t('Close');
            button.disabled = false;
            button.dataset.tip = t('Close');
            button.onclick = stop;
            timer = setTimeout(stop, 7000);
          } else {
            text.textContent = t('All files ready');
            button.disabled = false;
            button.textContent = button.dataset.tip = t('Close');
            button.onclick = stop;
            timer = setTimeout(stop, 4000);
          }
          state.activeWorldData = newest();
          actions.renderWorldDashboard(state.activeWorldData);
          // The map's market pins also carry what each market sells.
          if (refining || state.loreMapData?.worldId === head.id) {
            await actions.loadWorldExploration({ force: true, signal });
          }
        } catch {
          if (current() && ticket === serial) show({ state: 'failed', error: 'connection' });
        }
      }
      stopWatching = stop;
      signal.addEventListener('abort', stop, { once: true });
      show(head.publication);
    }

    return { mapPictureShown, wholeRecord, watchPublication };
  }

  root.AtlasWorldOpening = Object.freeze({ create });
}(globalThis));
