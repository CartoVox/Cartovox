/* Candidates for an imported or drawn map (world/import_candidates.py).

   The Import/Draw path's step between the map's details and Build. The map
   the author confirmed is the same on every card; what a seed raises inside
   it -- where the ranges stand, where the rivers gather, the plates beneath
   -- is what the cards show. Opening the step reads what the map leaves to
   choose (two seeds, a second or two); Find draws a seed stream's cards
   and keeps the most different. A card is chosen with a click, as on
   Generate; Compare sets two to six side by side; Build builds the chosen
   card's seed from the same request, so the world is the one it showed.

   When the author supplied the heights themselves, every seed raises the
   same ground: the step says so and offers Build instead of cards.

   The cards are Generate's (.candidate-card, .compare-table); the module
   owns only this step's state, kept on state.importCandidates. */
(function attachAtlasImportCandidates(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportCandidates = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function importCandidatesModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps the device's own, as toLocaleString() wrote it.
    const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
    const ENDPOINT = '/api/import-workshop/candidates';
    const COUNTS = Object.freeze([6, 9, 12]);
    const { candidatePromise } = typeof module !== 'undefined' && module.exports
      ? require('./create-workflow.js') : globalThis.AtlasCreateWorkflow;
    const COMPARE_MAX = 6;
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) =>
        Object.hasOwn(values, name) ? String(values[name]) : match);

    /* A short, stable name for a string: enough to tell one upload and its
       inputs from another without keeping a copy of them. */
    function fingerprint(text) {
      let hash = 0x811c9dc5;
      const value = String(text || '');
      for (let index = 0; index < value.length; index += 1) {
        hash ^= value.charCodeAt(index);
        hash = Math.imul(hash, 0x01000193) >>> 0;
      }
      return `${value.length.toString(36)}-${hash.toString(36)}`;
    }

    function cardName(index) {
      return `World ${String.fromCharCode(65 + (index % 26))}`;
    }

    // The compass words a card's high ground is described with.
    const WHERE = Object.freeze({
      north: 'north', south: 'south', east: 'east', west: 'west', centre: 'centre',
      'north-east': 'north-east', 'north-west': 'north-west',
      'south-east': 'south-east', 'south-west': 'south-west',
    });

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value));
      const generationInputs = context.generationInputs || (() => ({}));
      const duration = context.formatDuration || (seconds => `${Math.round(seconds)} s`);
      const pause = context.pause || (ms => new Promise(resolve => setTimeout(resolve, ms)));
      const logError = context.logError || (() => {});
      const onChoose = context.onChoose || (() => {});
      const node = id => doc.getElementById?.(id) || null;
      const listeners = [];
      let initialized = false;
      let version = 0;
      let active = null;
      let observer = null;

      function model() {
        if (!state.importCandidates) {
          state.importCandidates = { signature: '', plan: null, results: [], selected: null,
            compare: [], status: 'idle', error: '', note: '', compareOpen: false };
        }
        return state.importCandidates;
      }

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push({ target, type, handler });
      }

      /* The upload as Build sends it (generation-runner.js), and the four
         structural inputs: what a card is drawn from. */
      function payload() {
        const upload = state.terrainImportUpload;
        if (!upload || typeof upload !== 'object') return null;
        const { confirmed_inputs: _confirmed, ...terrain } = upload;
        const inputs = generationInputs() || {};
        return {
          terrain_import: terrain,
          brief: inputs.brief ?? null,
          overrides: inputs.overrides || {},
          planet_profile: inputs.planet_profile ?? null,
          tectonic_intent: inputs.tectonic_intent ?? null,
        };
      }

      /* What the map and its inputs are, for telling when the cards stop
         being theirs. The name typed at Build and the review's own working
         flags are not the map. */
      const SIGNED = Object.freeze(['name', 'upload_id', 'data_url', 'interpretation', 'guides', 'drawn',
        'traced', 'mosaic']);
      function signatureOf(body) {
        if (!body) return '';
        const terrain = Object.fromEntries(SIGNED.filter(key => key in (body.terrain_import || {}))
          .map(key => [key, body.terrain_import[key]]));
        return fingerprint(JSON.stringify({ ...body, terrain_import: terrain }));
      }

      function confirmed() {
        return Boolean(state.terrainImportUpload?.interpretation?.confirmed);
      }

      /* A different map or different inputs make the cards someone else's:
         they go, with the choice. */
      function sync(body = payload()) {
        const current = model();
        const signature = signatureOf(body);
        if (current.signature && current.signature !== signature) {
          cancel();
          Object.assign(current, { signature: '', plan: null, results: [], selected: null,
            compare: [], status: 'idle', error: '', note: '', compareOpen: false });
          onChoose(null);
        }
        return signature;
      }

      function selectedCard() {
        const current = model();
        return current.results.find(card => Number(card.seed) === Number(current.selected)) || null;
      }

      /* The chosen card as the build's request carries it, while it still
         names this map, these inputs and this seed. */
      function chosenCandidate(seed) {
        const current = model();
        const card = selectedCard();
        if (!card || Number(card.seed) !== Number(seed) || !state.terrainImportUpload) return null;
        if (current.signature !== signatureOf(payload())) return null;
        return candidatePromise(card);
      }

      function canShape() {
        const upload = state.terrainImportUpload;
        const options = upload?.interpretation;
        return confirmed() && !options.region_world && !options.shape && !options.real_earth
          && options.outcome !== 'project' && !options.preserve_world
          && !upload.bundled_reference && !upload.rebuild_snapshot;
      }

      function shapeSource(seed) {
        if (!canShape()) return null;
        // Visibility checks must not hash an entire image on every Create refresh.
        if (seed === undefined) return true;
        const {terrain_import, ...inputs} = payload();
        const key = signatureOf({terrain_import, ...inputs});
        const card = selectedCard();
        return {key, upload: terrain_import, inputs,
          card: card && Number(card.seed) === seed && model().signature === key ? candidatePromise(card) : null};
      }

      function chosenName(seed) {
        const current = model();
        const index = current.results.findIndex(card => Number(card.seed) === Number(seed)
          && Number(card.seed) === Number(current.selected));
        return index >= 0 ? cardName(index) : '';
      }

      /* The chosen card's picture, for Build's map: the heading there names
         the card, so the map under it is the card's world, not the bare
         coastline every card shares. */
      function chosenPicture(seed) {
        return chosenName(seed) ? selectedCard()?.thumbnail || '' : '';
      }

      /* Jobs ---------------------------------------------------------------- */
      async function cancel() {
        const job = active;
        active = null;
        version += 1;
        if (!job) return;
        try {
          await request(ENDPOINT, { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ job_id: job, cancel: true }) });
        } catch (error) { logError(error); }
      }

      /* One progressive job: the plan or a search. A poll carries only what
         changed (world/search_jobs.py); rows are merged by seed. */
      async function run(extra, onProgress) {
        const body = payload();
        if (!body || !request) return null;
        const signature = sync(body);
        model().signature = signature;
        await cancel();
        const mine = ++version;
        const response = await request(ENDPOINT, { method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...body, ...extra, progressive: true }) });
        let data = await response.json();
        if (!response.ok) throw new Error(data.error || t('The candidates could not be drawn.'));
        const rows = new Map();
        const merged = {};
        let since = 0;
        const absorb = answer => {
          for (const [key, item] of Object.entries(answer || {})) {
            if (key !== 'results' && key !== 'order') merged[key] = item;
          }
          for (const row of answer?.results || []) {
            const before = rows.get(Number(row.seed));
            rows.set(Number(row.seed), before && !('thumbnail' in row)
              ? Object.assign({}, row, { thumbnail: before.thumbnail }) : row);
          }
          const order = Array.isArray(answer?.order) ? answer.order
            : (answer?.results || []).map(row => row.seed);
          merged.results = order.map(seed => rows.get(Number(seed))).filter(Boolean);
          if (Number.isFinite(Number(answer?.rev))) since = Number(answer.rev);
          return Object.assign({}, merged);
        };
        data = absorb(data);
        while (data.job_id && ['queued', 'running'].includes(data.status)) {
          if (mine !== version || !initialized) return null;
          active = data.job_id;
          onProgress?.(data);
          await pause(400);
          if (mine !== version || !initialized) return null;
          const polled = await request(ENDPOINT, { method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ job_id: data.job_id, since }) });
          if (!polled.ok) throw new Error(t('The candidates could not be drawn.'));
          data = absorb(await polled.json());
        }
        if (mine !== version) return null;
        active = null;
        if (data.status === 'cancelled') return { cancelled: true };
        if (data.status === 'failed') throw new Error(data.error || t('The candidates could not be drawn.'));
        return data;
      }

      function waitingText(data) {
        const waiting = data?.status === 'queued'
          ? globalThis.AtlasJobPresentation?.queueText?.(data, duration) : null;
        if (waiting) return `${waiting.step} · ${waiting.clock}`;
        if (data?.status === 'queued') return t('Starting…');
        return '';
      }

      async function readPlan() {
        const current = model();
        if (!confirmed() || current.status === 'planning') return;
        current.status = 'planning';
        current.error = '';
        render();
        try {
          // A progressive Generate search may still own the search slot
          // when the author leaves a partial spread for their own map.
          const pending = version;
          while (state.isScanning && pending === version) await pause(200);
          if (pending !== version || !initialized || !confirmed()) return;
          const data = await run({ plan_only: true, count: 12, search_seed: freshSeed() }, progress => {
            current.note = waitingText(progress);
            render();
          });
          if (!data || data.cancelled) {
            if (current.status === 'planning') current.status = 'idle';
            render();
            return;
          }
          current.plan = data.plan || null;
          current.status = 'ready';
          const count = node('import-choices-count');
          if (count && current.plan?.recommended_count && !count.dataset.chosen) {
            count.value = String(current.plan.recommended_count);
          }
        } catch (error) {
          logError(error);
          current.status = 'idle';
          current.error = error.message || String(error);
        }
        current.note = '';
        render();
      }

      function freshSeed() {
        const random = globalThis.crypto?.getRandomValues
          ? globalThis.crypto.getRandomValues(new Uint32Array(1))[0] : Math.floor(Math.random() * 2 ** 31);
        return random % 2147483647;
      }

      function count() {
        const chosen = Number(node('import-choices-count')?.value || model().plan?.recommended_count || 12);
        return COUNTS.includes(chosen) ? chosen : 12;
      }

      async function find() {
        const current = model();
        if (!confirmed() || ['searching', 'planning'].includes(current.status)) return;
        // A plan that failed to arrive is read first; a map that leaves
        // nothing to choose has no search to run.
        if (!current.plan) await readPlan();
        if (!current.plan || current.plan.variety === 'none') return;
        current.status = 'searching';
        current.error = '';
        current.results = [];
        current.selected = null;
        current.compare = [];
        current.compareOpen = false;
        onChoose(null);
        render();
        try {
          const data = await run({ count: count(), search_seed: freshSeed() }, progress => {
            if (progress.plan) current.plan = progress.plan;
            current.results = progress.results || [];
            current.note = progress.status === 'queued' ? waitingText(progress)
              : t('Drawn {done} of {total} seeds · the most different are kept',
                { done: Number(progress.completed) || 0, total: Number(progress.budget) || 0 });
            render();
          });
          if (data && !data.cancelled) {
            current.plan = data.plan || current.plan;
            current.results = data.results || [];
          }
        } catch (error) {
          logError(error);
          current.error = error.message || String(error);
        }
        current.status = 'ready';
        current.note = '';
        render();
        node('import-choices-grid')?.querySelector?.('.candidate-pick')?.focus?.({ preventScroll: true });
      }

      async function stop() {
        await cancel();
        const current = model();
        current.status = 'ready';
        current.note = '';
        render();
      }

      /* Choosing ------------------------------------------------------------ */
      function choose(seed) {
        const current = model();
        const card = current.results.find(item => Number(item.seed) === Number(seed));
        if (!card) return;
        current.selected = Number(card.seed);
        onChoose(card);
        render();
      }

      function toggleCompare(seed) {
        const current = model();
        const key = Number(seed);
        const at = current.compare.indexOf(key);
        if (at >= 0) current.compare.splice(at, 1);
        else if (current.compare.length < COMPARE_MAX) current.compare.push(key);
        if (!current.compare.length) current.compareOpen = false;
        render();
      }

      /* Rendering ----------------------------------------------------------- */
      function where(card) {
        const word = WHERE[card?.traits?.high_ground_where] || 'centre';
        return t('High ground: {where}', { where: t(word) });
      }

      function figures(card) {
        const traits = card?.traits || {};
        // A card has room for a short word under each figure; the side
        // panel and the comparison name them whole.
        return [
          { label: t('Mountain ranges'), short: t('ranges'), value: String(Number(traits.ranges) || 0) },
          { label: t('Largest river basin'), short: t('basin'),
            value: `${Math.round(Number(traits.largest_basin_pct) || 0)}%`,
            tip: t('Share of the land that drains into the largest river basin') },
          { label: t('High ground inland'), short: t('inland'),
            value: `${deviceNumber(Number(traits.high_ground_inland_km || 0))} km`,
            tip: t('How far from the sea the highest ground rises, on average') },
        ];
      }

      /* What a promise holds the built world to, in the reader's words. */
      function targetText(check) {
        const low = Math.round(Number(check.low) || 0);
        const high = Math.round(Number(check.high) || 0);
        if (check.metric === 'relief_agreement') {
          return t('agreement of at least {value}', { value: decimalText(Number(check.low).toFixed(2)) });
        }
        if (check.metric === 'largest_basin_pct') return t('{low}–{high}% of the land', { low, high });
        if (check.metric === 'high_ground_inland_km') {
          return t('{low}–{high} km from the sea', { low: deviceNumber(low), high: deviceNumber(high) });
        }
        return String(check.target || '');
      }

      // The grid, its figures and the comparison table all describe the
      // search result. The accepted picture is separate on Build.
      function originalName(card, index) {
        const edited = globalThis.AtlasShapeEditor?.version?.(state, card, 'map');
        return cardName(index) + (edited ? ' · ' + t('Original') : '');
      }

      function cardMarkup(card, index, current) {
        const seed = escapeHtml(card.seed);
        const name = escapeHtml(originalName(card, index));
        const selected = Number(card.seed) === Number(current.selected);
        const comparing = current.compare.includes(Number(card.seed));
        const facts = figures(card);
        return `<article class="world-card candidate-card${selected ? ' is-selected' : ''}${
          comparing ? ' selected-compare' : ''}" data-seed="${seed}">
          <button type="button" class="candidate-pick" role="radio" aria-checked="${selected}"
                  tabindex="${selected || (current.selected === null && index === 0) ? 0 : -1}"
                  data-tip="Choose this version of the imported map for the build." data-import-choice="${seed}">
            <span class="card-media">${card.thumbnail
              ? `<img src="${escapeHtml(card.thumbnail)}" alt="">`
              : `<span class="candidate-image-missing">${escapeHtml(t('Preview image expired'))}</span>`}</span>
            <span class="candidate-name">${name}</span>
            <span class="candidate-signature">${escapeHtml(where(card))}</span>
            <span class="candidate-numbers">${facts.map(fact => `<span data-tip="${
              escapeHtml(fact.tip || fact.label)}"><b>${escapeHtml(fact.value)}</b> <i>${
              escapeHtml(fact.short)}</i></span>`).join('')}</span>
          </button>
          <div class="candidate-card-tools">
            <button class="compare-choice" type="button" aria-pressed="${comparing}"
                    aria-label="${escapeHtml(t('Compare {name}', { name: cardName(index) }))}"
                    data-tip="Include or remove this version in the side-by-side comparison." data-import-compare="${seed}">${escapeHtml(t('Compare'))}</button>
          </div>
        </article>`;
      }

      function loadingMarkup(title, detail) {
        return `<div class="candidate-search-loading import-choices-loading">
          <div class="candidate-search-intro">
            <h3>${escapeHtml(title)}</h3>
            <p>${escapeHtml(detail)}</p>
          </div>
        </div>`;
      }

      function listMarkup(rows) {
        return rows.map(row => `<li>${escapeHtml(t(row.label))}${row.shown === false
          ? ` <small>${escapeHtml(t('not shown on the cards'))}</small>` : ''}</li>`).join('');
      }

      function renderGrid(current) {
        const grid = node('import-choices-grid');
        if (!grid) return;
        const plan = current.plan;
        let markup = '';
        grid.setAttribute?.('aria-busy', String(['planning', 'searching'].includes(current.status)));
        if (!confirmed()) {
          markup = `<div class="empty-state"><h3>${escapeHtml(t('Confirm the coastline first'))}</h3></div>`;
        } else if (current.status === 'planning' || (!plan && current.status === 'idle' && !current.error)) {
          markup = loadingMarkup(t('Reading what your map leaves to choose'),
            t('Two versions of your world are drawn to see what changes between them.'));
        } else if (plan?.variety === 'none') {
          markup = `<div class="empty-state import-choices-fixed-all" data-import-choices="fixed">
            <h3>${escapeHtml(t('Your map already decides this ground'))}</h3>
            <p>${escapeHtml(t('Every seed raises the same relief on your map, so the cards would all show one world. The seed still chooses where peoples settle and what they are called.'))}</p>
            <button type="button" class="btn btn-primary" data-create-go="build" data-tip="Skip candidate comparison and review the build settings for this map." data-import-choices-skip>${
              escapeHtml(t('Continue to Build →'))}</button>
          </div>`;
        } else if (current.results.length) {
          grid.setAttribute?.('role', 'radiogroup');
          markup = current.results.map((card, index) => cardMarkup(card, index, current)).join('');
        } else if (current.status === 'searching') {
          markup = loadingMarkup(t('Drawing versions of your world'),
            t('Cards appear as they are drawn. Everything you supplied stays the same on every one.'));
        } else {
          markup = `<div class="empty-state"><h3>${escapeHtml(t('Choose the world your map becomes'))}</h3>
            <p>${escapeHtml(plan?.variety === 'limited'
              ? t('Your map holds part of the ground, so the versions differ less. A few cards show what there is to choose.')
              : t('Each card keeps everything you supplied and raises the ground inside it from its own seed. Find versions, pick one, then build it.'))}</p></div>`;
        }
        if (current.error) {
          markup = `<p class="side-note is-warning" role="alert">${escapeHtml(current.error)}</p>${markup}`;
        }
        if (!current.results.length) grid.removeAttribute?.('role');
        if (grid.innerHTML !== markup) grid.innerHTML = markup;
      }

      function renderCompare(current) {
        const section = node('import-choices-compare');
        const host = node('import-choices-compare-grid');
        const grid = node('import-choices-grid');
        const open = current.compareOpen && current.compare.length > 0;
        if (section) section.hidden = !open;
        if (grid) grid.hidden = open;
        const button = node('btn-import-choices-compare');
        if (button) {
          button.setAttribute('aria-expanded', String(open));
          button.disabled = current.compare.length < 1;
        }
        const tally = node('import-choices-compare-count');
        if (tally) tally.textContent = String(current.compare.length);
        if (!open || !host) return;
        const cards = current.compare.map(seed => [current.results.findIndex(card => Number(card.seed) === seed), seed])
          .filter(([index]) => index >= 0).map(([index]) => [index, current.results[index]]);
        const rows = [
          [t('Mountain ranges'), card => String(Number(card.traits?.ranges) || 0)],
          [t('Largest river basin'), card => `${Math.round(Number(card.traits?.largest_basin_pct) || 0)}%`],
          [t('High ground inland'), card => `${deviceNumber(Number(card.traits?.high_ground_inland_km || 0))} km`],
          [t('High ground'), card => t(WHERE[card.traits?.high_ground_where] || 'centre')],
          [t('Seed'), card => String(card.seed)],
        ];
        const head = cards.map(([index, card]) => `<th scope="col"><button type="button" class="compare-pick${
          Number(card.seed) === Number(current.selected) ? ' is-selected' : ''}" aria-pressed="${
          Number(card.seed) === Number(current.selected)}" data-tip="Choose this version of the imported map for the build." data-import-choice="${escapeHtml(card.seed)}">${card.thumbnail
          ? `<img src="${escapeHtml(card.thumbnail)}" alt="">` : ''}<span>${escapeHtml(originalName(card, index))}</span></button></th>`).join('');
        const body = rows.map(([label, read]) => {
          const values = cards.map(([, card]) => read(card));
          const same = values.length > 1 && values.every(text => text === values[0]);
          return `<tr${same ? ' class="is-same"' : ''}><th scope="row">${escapeHtml(label)}</th>${
            values.map(text => `<td>${escapeHtml(text)}</td>`).join('')}</tr>`;
        }).join('') + `<tr class="compare-actions"><th scope="row"></th>${cards.map(([index, card]) =>
          `<td><button type="button" class="text-btn compare-remove" data-tip="Include or remove this version in the side-by-side comparison." data-import-compare="${escapeHtml(card.seed)}"
            aria-label="${escapeHtml(t('Remove {name} from the comparison', { name: cardName(index) }))}">${
            escapeHtml(t('Remove'))}</button></td>`).join('')}</tr>`;
        const markup = `<table class="compare-table"><thead><tr><td></td>${head}</tr></thead><tbody>${body}</tbody></table>`;
        if (host.innerHTML !== markup) host.innerHTML = markup;
      }

      function renderDetail(current) {
        const card = selectedCard();
        const index = card ? current.results.indexOf(card) : -1;
        const image = node('import-choices-detail-image');
        if (image) {
          image.hidden = !card?.thumbnail;
          if (card?.thumbnail && image.getAttribute?.('src') !== card.thumbnail) image.src = card.thumbnail;
        }
        const name = node('import-choices-detail-name');
        if (name) name.textContent = card ? `${originalName(card, index)} · ${t('seed {seed}', { seed: card.seed })}`
          : t('No world chosen yet');
        const facts = node('import-choices-detail-figures');
        if (facts) {
          const markup = card ? figures(card).map(fact => `<div><dt>${escapeHtml(fact.label)}</dt><dd>${
            escapeHtml(fact.value)}</dd></div>`).join('') : '';
          if (facts.innerHTML !== markup) facts.innerHTML = markup;
        }
        const promises = node('import-choices-detail-checks');
        if (promises) {
          const markup = card ? (card.contract?.checks || []).map(check => `<li class="pass"${check.method
            ? ` data-tip="${escapeHtml(t(check.method))}"` : ''}><span>✓</span>${escapeHtml(t(check.label))}: ${
            escapeHtml(targetText(check))}</li>`).join('') : '';
          if (promises.innerHTML !== markup) promises.innerHTML = markup;
          promises.hidden = !card;
        }
        const plan = current.plan;
        const fixed = node('import-choices-fixed');
        if (fixed) {
          const markup = listMarkup(plan?.fixed || []);
          if (fixed.innerHTML !== markup) fixed.innerHTML = markup;
        }
        const varies = node('import-choices-varies');
        if (varies) {
          const markup = listMarkup(plan?.varies || []);
          if (varies.innerHTML !== markup) varies.innerHTML = markup;
        }
        const planBox = node('import-choices-plan');
        if (planBox) planBox.hidden = !plan;
        // The chosen world's place waits for cards to choose from.
        const detail = node('import-choices-detail');
        if (detail) detail.hidden = !current.results.length;
      }

      function renderControls(current) {
        const busy = ['planning', 'searching'].includes(current.status);
        const little = current.plan?.variety === 'none';
        const findButton = node('btn-import-choices-find');
        if (findButton) {
          const blocked = busy || little || !confirmed();
          // Busy outranks the stock "confirm the coastline" reason: while the
          // cards are being drawn the coastline is already confirmed.
          const reason = !blocked ? '' : busy ? 'Wait for this search to finish, or stop it.' : '';
          const states = globalThis.AtlasInteractionState;
          if (states?.setDisabled) states.setDisabled(findButton, blocked, reason && t(reason));
          else findButton.disabled = blocked;
          findButton.hidden = little;
        }
        const label = node('import-choices-find-label');
        const text = current.results.length ? t('Find {count} other versions', { count: count() })
          : t('Find {count} versions', { count: count() });
        if (label && label.textContent !== text) label.textContent = text;
        const cost = node('import-choices-cost');
        const seconds = Number(current.plan?.seconds_per_card) * count() * 2;
        if (cost) {
          cost.hidden = !(seconds > 0) || little;
          if (seconds > 0) cost.textContent = t('about {time}', { time: duration(Math.max(2, Math.round(seconds))) });
        }
        const countField = node('import-choices-count-field');
        if (countField) countField.hidden = little;
        const stopButton = node('btn-import-choices-stop');
        if (stopButton) stopButton.hidden = !busy;
        const status = node('import-choices-status');
        if (status) status.classList?.toggle('hidden', !current.note);
        const statusText = node('import-choices-status-text');
        if (statusText && statusText.textContent !== current.note) statusText.textContent = current.note;
        const build = node('btn-import-choices-build');
        if (build) {
          build.disabled = selectedCard() === null;
          build.hidden = little;
        }
        const shape = node('btn-import-shape');
        if (shape) {
          shape.hidden = busy || !(little || selectedCard()) || !canShape();
        }
        const skip = node('btn-import-choices-skip');
        if (skip) skip.hidden = little;
        const summary = node('import-choices-summary');
        if (summary) {
          const text = little ? t('Nothing for the seed to change on the cards')
            : current.results.length ? t('{count} versions of your world · everything you supplied is the same on each',
              { count: current.results.length })
              : current.plan?.variety === 'limited' ? t('Your map holds part of the ground')
                : '';
          if (summary.textContent !== text) summary.textContent = text;
        }
      }

      function render() {
        if (!initialized) return;
        const current = model();
        renderGrid(current);
        renderCompare(current);
        renderDetail(current);
        renderControls(current);
      }

      /* The step on screen: read the plan if this map has none yet. */
      function onShown() {
        const current = model();
        const signature = sync();
        // A region world's versions are region-import.js's own.
        if (!confirmed() || state.terrainImportUpload?.interpretation?.region_world) {
          render();
          return;
        }
        if (!current.plan || current.signature !== signature) {
          current.plan = null;
          readPlan();
        } else {
          render();
        }
      }

      function shown() {
        return node('tab-explorer')?.dataset?.createView === 'choices';
      }

      function onClick(event) {
        const target = event.target;
        const pick = target?.closest?.('[data-import-choice]');
        if (pick) { choose(pick.dataset.importChoice); return; }
        const compare = target?.closest?.('[data-import-compare]');
        if (compare) { toggleCompare(compare.dataset.importCompare); return; }
      }

      function onKey(event) {
        const pick = event.target?.closest?.('.candidate-pick[data-import-choice]');
        if (!pick) return;
        const picks = [...(node('import-choices-grid')?.querySelectorAll?.('.candidate-pick') || [])];
        const at = picks.indexOf(pick);
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
        if (!step || at < 0) return;
        event.preventDefault?.();
        const next = picks[(at + step + picks.length) % picks.length];
        choose(next.dataset.importChoice);
        node('import-choices-grid')?.querySelector?.(
          `.candidate-pick[data-import-choice="${next.dataset.importChoice}"]`)?.focus?.();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        const stage = node('create-stage-choices');
        listen(stage, 'click', onClick);
        listen(node('import-choices-grid'), 'keydown', onKey);
        listen(node('btn-import-choices-find'), 'click', () => find());
        // The step is never a trap: its close goes back to the map's
        // details, and Skip to Build passes it by.
        listen(node('btn-import-choices-close'), 'click', () => {
          const workspace = globalThis.AtlasCreateWorkspaceController;
          workspace?.go?.('details', { focus: true });
        });
        listen(node('btn-import-choices-stop'), 'click', () => stop());
        listen(node('import-choices-count'), 'change', event => {
          if (event.target?.dataset) event.target.dataset.chosen = 'true';
          render();
        });
        listen(node('btn-import-choices-compare'), 'click', () => {
          const current = model();
          current.compareOpen = !current.compareOpen && current.compare.length > 0;
          render();
        });
        listen(node('btn-import-choices-compare-clear'), 'click', () => {
          const current = model();
          current.compare = [];
          current.compareOpen = false;
          render();
        });
        listen(doc.defaultView, 'atlas:interface-language-changed', render);
        const tab = node('tab-explorer');
        const View = doc.defaultView?.MutationObserver;
        if (tab && View) {
          let was = shown();
          observer = new View(() => {
            const now = shown();
            if (now && !was) onShown();
            if (!now && was) cancelPlanning();
            was = now;
          });
          observer.observe(tab, { attributes: true, attributeFilter: ['data-create-view'] });
        }
        if (shown()) onShown();
        else render();
        return controller;
      }

      /* Leaving the step stops a plan still being read; a search the author
         started keeps running and is there when they come back. */
      function cancelPlanning() {
        const current = model();
        if (current.status !== 'planning') return;
        cancel();
        current.status = 'idle';
        current.note = '';
      }

      function dispose() {
        if (!initialized) return;
        cancel();
        observer?.disconnect?.();
        observer = null;
        for (const { target, type, handler } of listeners.splice(0)) {
          target.removeEventListener?.(type, handler);
        }
        initialized = false;
      }

      const controller = Object.freeze({
        init, dispose, render, find, stop, choose, chosenCandidate, chosenName,
        chosenPicture, readPlan, onShown, shapeSource,
      });
      return controller;
    }

    return { create, fingerprint, COUNTS };
  }));
