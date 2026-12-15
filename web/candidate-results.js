/* CartoVox candidate search, cards, curation and comparison surfaces. */
(function attachAtlasCandidateResults(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidateResults = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function candidateResultsModule() {
    'use strict';

    const { candidateKey, candidateSource } = typeof module !== 'undefined' && module.exports
      ? require('./create-workflow.js') : globalThis.AtlasCreateWorkflow;
    const SeedControls=typeof module!=='undefined' && module.exports?require('./candidate-seeds.js'):globalThis.AtlasCandidateSeeds;
    const Variations = typeof module !== 'undefined' && module.exports
      ? require('./candidate-variations.js') : globalThis.AtlasCandidateVariations;
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) =>
        Object.hasOwn(values, name) ? String(values[name]) : match);
    // Completed searches in one sitting before the step offers other ways in.
    const SHAPE_HINT_AFTER = 3;
    const ReviewTools = typeof module !== 'undefined' && module.exports
      ? require('./brief-review-tools.js') : globalThis.AtlasBriefReviewTools;

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value));
      const renderProductState = context.renderProductState || (() => {});
      // The structural inputs every search is drawn from, the build's own
      // (AtlasCreateWorkflow.generationInputs): brief, planet + Advanced
      // overrides, planet and tectonic drawing.
      const generationInputs = context.generationInputs || (() => ({}));
      const generationSeedValue = context.generationSeedValue || (() => null);
      const briefSignature = context.briefSignature || (() => '');
      const history = context.history;
      const renderCreateContract = context.renderCreateContract || (() => {});
      const buildTasteProfile = context.buildTasteProfile || (() => ({}));
      const saveWorkspace = context.saveWorkspace || (() => true);
      const renderTaste = context.renderTaste || (() => {});
      const searchSummary = context.searchSummary || (() => '');
      const tasteExample = context.tasteExample || (() => null);
      const announce = context.announce || (() => {});
      const requestTextInput = context.requestTextInput || (async () => null);
      const value = context.value || (() => '—');
      const rounded = context.rounded || (() => '—');
      const displayUnit = context.displayUnit || (() => '—');
      const interactionState = context.interactionState;
      const logError = context.logError || (() => {});
      // The choosing layer (candidate-choice.js): told whenever the grid,
      // the comparison or the result sets change, so the rail, the step's
      // heading and Choose follow.
      const onChange = context.onChange || (() => {});
      // What nearby variations may change (candidate-variations.js).
      const variations = Variations.create({ document: doc, state, fetch: request,
        saveWorkspace, onChange: () => onChange(), freshSeed: () => freshSeed(), logError });
      const detailFor = context.detailFor || (() => null);
      const selectedTier = context.selectedTier || (() => null);
      let initialized = false;
      let searchVersion = 0;
      let curationVersion = 0;
      let activeSearch = null;
      const pause = context.pause || (ms => new Promise(resolve => setTimeout(resolve, ms)));

      function onLanguageChanged() {
        if (initialized && state.candidateCompareOpen) renderCompare();
        if (initialized) renderSearchSeed();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        variations.init();
        doc.defaultView?.addEventListener?.('atlas:interface-language-changed', onLanguageChanged);
        doc.getElementById?.('candidate-search-options')?.addEventListener?.('change', onSearchSettings);
        doc.getElementById?.('candidate-search-depth')?.addEventListener?.('change', onSearchSettings);
        doc.getElementById?.('candidate-seed-use-last')?.addEventListener?.('click', useLastSeedSource);
        doc.getElementById?.('candidate-shape-hint')?.addEventListener?.('click', onShapeHint);
        SeedControls.sync(doc,{busy:state.isScanning,last:state.searchResult});
        variations.sync();
        if (!currentWorlds().length && !state.searchResult) render();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        variations.dispose();
        doc.defaultView?.removeEventListener?.('atlas:interface-language-changed', onLanguageChanged);
        doc.getElementById?.('candidate-search-options')?.removeEventListener?.('change', onSearchSettings);
        doc.getElementById?.('candidate-search-depth')?.removeEventListener?.('change', onSearchSettings);
        doc.getElementById?.('candidate-seed-use-last')?.removeEventListener?.('click', useLastSeedSource);
        doc.getElementById?.('candidate-shape-hint')?.removeEventListener?.('click', onShapeHint);
        searchVersion += 1;
        curationVersion += 1;
        if (activeSearch) {
          request(activeSearch.endpoint, { method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ job_id: activeSearch.id, cancel: true }),
          }).catch(logError);
          activeSearch = null;
        }
        state.isScanning = false;
        elements.seedScanStatus?.classList?.add('hidden');
        elements.seedGrid?.setAttribute?.('aria-busy', 'false');
      }

      /* A measured search used to finish below the fold. The result grid is
         the consequence of the action, so move focus there immediately. */
      function reveal() {
        const grid = elements.seedGrid || doc.getElementById?.('seed-grid');
        if (!grid || !currentWorlds().length) return false;
        // The step's heading names the set, so it stays in view above it.
        (doc.getElementById?.('create-candidates-title') || grid)
          .scrollIntoView?.({ block: 'nearest', behavior: 'auto' });
        const first = grid.querySelector?.('.candidate-pick[tabindex="0"]')
          || grid.querySelector?.('.candidate-card button');
        first?.focus?.({ preventScroll: true });
        return true;
      }

      /* The twelve matches and nearby variations of the chosen card are two sets;
         the grid shows one at a time and every lookup reads both. */
      function pool() {
        return [...(Array.isArray(state.candidateWorlds) ? state.candidateWorlds : []),
          ...(Array.isArray(state.candidateVariations) ? state.candidateVariations : [])];
      }

      function currentWorlds() {
        const variations = Array.isArray(state.candidateVariations)
          ? state.candidateVariations : [];
        return state.candidateView === 'variations' && variations.length
          ? variations : (Array.isArray(state.candidateWorlds) ? state.candidateWorlds : []);
      }

      function findCandidate(seed) {
        const numeric = Number(seed);
        if (seed === null || seed === undefined || !Number.isFinite(numeric)) return null;
        return pool().find(item => candidateKey(item) === numeric) || null;
      }

      /* A short name in place of the seed, assigned when a passing world
         first appears and kept through final ranking. The seed is first
         shown on Choose. */
      function matchName(index) {
        return `World ${String.fromCharCode(65 + (index % 26))}`;
      }

      /* A card's own name, drawn by the server in the brief's naming style
         (world/preview.py candidate_name), kept unique within the set with
         a numeral; a card without one falls back to "World A". */
      function ownName(row, taken, fallback) {
        const base = String(row?.name || '').trim();
        if (!base) return fallback;
        let name = base;
        for (let count = 2; taken.has(name); count += 1) name = `${base} ${ROMAN[count] || count}`;
        return name;
      }
      const ROMAN = ['', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'];

      /* Where a name sits in the run World A … Z, World 27 …; -1 for none. */
      function nameIndex(label) {
        const letter = /^World ([A-Z])$/.exec(String(label || ''));
        if (letter) return letter[1].charCodeAt(0) - 65;
        const number = /^World (\d+)$/.exec(String(label || ''));
        return number ? Number(number[1]) - 1 : -1;
      }

      /* The 24 more are named on from the twelve (World M, N … Z, then
         World 27 …), not after the chosen card: they come from a separate
         search and are no more like that card than the twelve are. A
         progressive search names a match when it first passes, so the
         twelve can end at World P; the 24 more start after the last name
         the twelve hold, never on one of them. */
      function moreName(index) {
        const matches = Array.isArray(state.candidateWorlds) ? state.candidateWorlds : [];
        const last = matches.reduce((top, item) => Math.max(top, nameIndex(item?.label)),
          matches.length - 1);
        const at = last + 1 + index;
        return at < 26 ? matchName(at) : `World ${at + 1}`;
      }

      /* Which seed a search's stream is drawn from (world/search.py
         search_candidates). The first search of a brief starts from the
         seed field, so that search can be repeated from the brief and the
         seed. Searching a brief that already has a set is a new search: a fresh
         seed, kept with the set (search_seed, on the result and on each
         card) so that set can be reproduced. The seed field follows the
         chosen card for Build (candidate-choice.js select), so while it
         holds a card's seed it is not one the author gave the search: the
         seed the current set started from stands in, and choosing a card
         never changes what the next search finds. Recent searches
         (candidate-workspace.js) is the way back to an earlier set. */
      function sets() {
        const records = Array.isArray(state.candidateSearchHistory)
          ? state.candidateSearchHistory : [];
        return [...records, { kind: 'matches', submittedBrief: state.createCandidateBrief || '',
          searchResult: state.searchResult, results: state.candidateWorlds,
          variations: state.candidateVariations }];
      }

      // The seed field a set's search started from (field_seed); for a set
      // kept from before that was recorded, the seed it was searched with.
      function startedFrom(result) {
        const value = result?.field_seed ?? result?.search_seed;
        if (value === null || value === undefined || value === '') return null;
        const seed = Number(value);
        return Number.isFinite(seed) ? seed : null;
      }

      // Read the recorded stream seed, never the field (which follows a
      // chosen world) or a candidate's own seed.
      function renderSearchSeed() {
        SeedControls.sync(doc,{busy:state.isScanning,last:state.searchResult});
        variations.sync();
        const note = doc.getElementById?.('candidate-search-seed');
        if (!note) return;
        const result = state.candidateView === 'variations' && state.candidateVariations?.length
          ? state.variationResult : state.searchResult;
        const hasShortlist = Boolean(result || currentWorlds().length);
        const parent = result?.variation_kind === 'neighbour';
        if (!parent && result?.seed_plan && result.seed_plan.mode!=='stream') {
          const plan=result.seed_plan;
          note.hidden=false;
          note.textContent=plan.mode==='list'?t('Explicit seed list · {count} unique world seeds',{count:plan.seeds.length})
            :t('World seed sequence · start {start} · step {step}',plan);
          note.title=t('These are world seeds, not a random search stream. Ranking also depends on your current settings.');
          return;
        }
        const raw = parent ? result.parent_seed : result?.search_seed;
        const shown = hasShortlist && Number.isSafeInteger(raw);
        note.hidden = !shown;
        note.textContent = shown ? (parent ? t('Parent world seed: {seed}', { seed: raw })
          : t('Search seed: {seed}', { seed: raw })) : '';
        if (parent && result.variation_options?.sequence_seed != null) {
          note.textContent=t('Parent world seed: {parent} · variation sequence: {sequence}',{
            parent:raw,sequence:result.variation_options.sequence_seed});
        }
        note.title = parent
          ? t('Nearby variations keep this world seed and use their own recorded settings.')
          : t('The seed used to find this shortlist. Repeating it also needs the same world settings, search depth and taste preferences.');
      }

      function cardSeed(seed) {
        return sets().some(record => [...(record.results || []), ...(record.variations || [])]
          .some(row => Number(row?.seed) === seed));
      }

      function freshSeed() {
        if (context.freshSeed) return Number(context.freshSeed());
        const values = new Uint32Array(1);
        globalThis.crypto.getRandomValues(values);
        return (values[0] % 2147483647) + 1;
      }

      function searchSeedFor(field, signature) {
        const author = cardSeed(field) ? startedFrom(state.searchResult) ?? field : field;
        const searched = sets().some(record => record.kind !== 'variations'
          && record.submittedBrief === signature && record.searchResult
          && startedFrom(record.searchResult) === author);
        return { seed: searched ? freshSeed() : author, fieldSeed: author };
      }

      function candidateName(world) {
        if (world?.label) return String(world.label);
        const index = (state.candidateWorlds || []).indexOf(world);
        return index >= 0 ? matchName(index) : 'This world';
      }

      function byBriefMatch(left, right) {
        return Number(right.contract?.passed === true) - Number(left.contract?.passed === true)
          || Number(right.quality_score || right.contract?.score || 0)
          - Number(left.quality_score || left.contract?.score || 0);
      }

      /* Named in the order the grid first shows them (best brief match), so
         the default view reads A, B, C; a name never changes after that. */
      function nameResults(results, nameOf) {
        const list = Array.isArray(results) ? results : [];
        const ranked = list.map((item, index) => ({ item, index }))
          .sort((left, right) => byBriefMatch(left.item, right.item)
            || left.index - right.index);
        const taken = new Set();
        const names = new Map(ranked.map((entry, rank) => {
          const name = nameOf(entry.item, rank, taken);
          taken.add(name);
          return [entry.index, name];
        }));
        return list.map((item, index) =>
          Object.assign({}, item, { label: names.get(index) }));
      }

      /* The starred cards of the set a new search replaces, after its
         matches; a name the new set already holds gets a numeral. */
      function withStarred(rows, starred) {
        const keys = new Set(rows.map(row => candidateKey(row)));
        const taken = new Set(rows.map(row => row.label));
        const kept = [];
        for (const row of starred) {
          if (keys.has(candidateKey(row))) continue;
          const label = ownName({ name: row.label }, taken, row.label);
          taken.add(label);
          kept.push(Object.assign({}, row, { label }));
        }
        return [...rows, ...kept];
      }

      /* Someone with a particular world in mind can search again and again
         without landing it ("generation limbo"): each search rolls new
         worlds. After a few searches in one sitting, the step names the
         ways that do land a picture: draw it, bring it in as a map, or star
         what comes close and vary it. Not now hides it for the session. */
      function syncShapeHint() {
        const hint = doc.getElementById?.('candidate-shape-hint');
        if (!hint) return false;
        const path = doc.getElementById?.('tab-explorer')?.dataset?.createPath || '';
        const show = Number(state.candidateFreshSearches) >= SHAPE_HINT_AFTER
          && !state.candidateShapeHintDismissed && !state.isScanning
          && !state.candidateCompareOpen && !state.candidateVariationPanelOpen
          && !['import', 'draw'].includes(path) && currentWorlds().length > 0;
        hint.hidden = !show;
        return show;
      }

      function onShapeHint(event) {
        const action = event.target?.closest?.('[data-shape-hint]')?.dataset?.shapeHint;
        if (!action) return;
        if (action === 'draw' || action === 'import') {
          globalThis.AtlasCreateWorkspaceController?.chooseSegment?.(action);
        }
        state.candidateShapeHintDismissed = true;
        syncShapeHint();
      }

      /* A selection or a comparison that names a world no longer in either
         set says nothing true, so it goes with the set. */
      function pruneToPool() {
        const seeds = new Set(pool().map(item => candidateKey(item)));
        if (state.candidateSelected !== null && state.candidateSelected !== undefined
            && !seeds.has(Number(state.candidateSelected))) {
          state.candidateSelected = null;
        }
        for (const seed of Array.from(state.compareSeeds || [])) {
          if (!seeds.has(Number(seed))) state.compareSeeds.delete(seed);
        }
        if (elements.compareCount) {
          elements.compareCount.textContent = state.compareSeeds?.size || 0;
        }
      }

      function resultsOnScreen() {
        const tab = doc.getElementById?.('tab-explorer');
        const stage = doc.querySelector?.('#create-foundry [data-create-stage="candidates"]');
        return Boolean(tab?.classList?.contains?.('active') && stage && !stage.hidden
          && doc.visibilityState !== 'hidden');
      }

      function searchingView(count) {
        const grid = elements.seedGrid;
        grid?.setAttribute?.('aria-busy', 'true');
        // A repeat search keeps the real shortlist available while it runs.
        // A first search replaces the idle empty state, never its results.
        if (!grid || currentWorlds().length) return;
        grid.removeAttribute?.('role');
        grid.innerHTML = `<div class="candidate-search-loading">
          <div class="candidate-search-intro">
            <svg class="candidate-search-world" viewBox="0 0 240 200" aria-hidden="true">
              <g fill="none" stroke="currentColor">
                <circle cx="120" cy="100" r="72"/>
                <ellipse cx="120" cy="100" rx="32" ry="72"/>
                <ellipse cx="120" cy="100" rx="72" ry="26"/>
                <path d="M48 100h144M120 28v144M65 54q55 28 110 0M65 146q55-28 110 0"/>
                <ellipse class="candidate-search-orbit" cx="120" cy="100" rx="110" ry="38" transform="rotate(-25 120 100)"/>
              </g>
              <g class="candidate-search-land" fill="currentColor">
                <path d="m75 70 20-14 15 9 7 19-13 11 6 16-14 18-10-8 3-22-15-9zM139 59l20 8 14 25-10 13 5 19-20 18-12-17 7-19-11-21z"/>
              </g>
            </svg>
            <h3 data-i18n="Finding worlds for your story">Finding worlds for your story</h3>
            <p data-i18n="Good matches appear as they are found. You can inspect them while the search continues.">Good matches appear as they are found. You can inspect them while the search continues.</p>
          </div>
          <div class="candidate-search-previews" aria-hidden="true">${
            Array.from({ length: Math.min(24, Math.max(1, count)) }, (_, i) =>
              `<div class="candidate-search-placeholder" style="--preview-order:${i}">
                <span>${String(i + 1).padStart(2, '0')}</span>
                <svg viewBox="0 0 160 80" fill="none">
                  <g transform="translate(80 40) rotate(${(i % 4) * 90}) translate(-80 -40)">
                    <path d="M22 51q-12-23 11-28t25 9q5 13 20 3t21 8q5 22-14 15t-28 4q-21 12-35-11zM110 18q20-9 24 10t-9 14-15-24z"/>
                    <path d="M29 48q-9-14 6-18t19 10 25 0 9 12-29 3-30-7z"/>
                  </g>
                </svg>
              </div>`).join('')}</div>
        </div>`;
      }

      function onSearchSettings(event) {
        // Sync the retained budget before rendering: the choice controller
        // reads it when it refreshes the visible depth selector.
        if (event?.target?.id==='candidate-search-depth') {
          const budget = doc.getElementById?.('brief-budget');
          if (budget) budget.value = event.target.value;
        }
        state.candidateSearchOptions = {
          count:Number(doc.getElementById?.('candidate-result-count')?.value || 12),
          depth:Number(doc.getElementById?.('candidate-search-depth')?.value || 36),
          diversity:Number(doc.getElementById?.('candidate-search-diversity')?.value || 48),
          seed_source:SeedControls.snapshot(doc)};
        const status=doc.getElementById?.('candidate-seed-status');
        if (status) status.textContent='';
        saveWorkspace(); onChange();
        SeedControls.sync(doc,{busy:state.isScanning,last:state.searchResult});
      }
      function useLastSeedSource() {
        if (!state.isScanning && SeedControls.useLast(doc,state.searchResult)) onSearchSettings();
      }

      async function search(count = 12, baseSeed = null) {
        if (!initialized || state.isScanning) return null;
        let seed_plan=null;
        let budget = parseInt(doc.getElementById?.('brief-budget')?.value || '36',10);
        if (baseSeed===null) {
          try {
            seed_plan=SeedControls.read(doc);
            if (seed_plan?.mode==='list') budget=seed_plan.seeds.length;
            if (seed_plan?.mode==='sequential' && seed_plan.start+(Math.max(budget,Number(doc.getElementById?.('candidate-result-count')?.value || count))-1)*seed_plan.step>2147483647) {
              throw Error(t('This seed sequence exceeds the seed limit. Reduce the start, step or search depth.'));
            }
          } catch (error) {
            const status=doc.getElementById?.('candidate-seed-status');
            if (status) status.textContent=error.message;
            doc.getElementById?.('candidate-search-options')?.setAttribute?.('open','');
            doc.getElementById?.('candidate-seed-options')?.setAttribute?.('open','');
            announce('warning', 'Seed source needs attention', error.message);return null;
          }
        }
        let variation_options = null;
        if (baseSeed !== null) {
          try {
            ({ options: variation_options, count } = variations.forSearch(count));
          } catch (error) {
            context.openVariationControls?.();
            announce('warning', 'Variation controls need attention', error.message);
            return null;
          }
        }
        if (baseSeed===null) {
          const requested = Number(doc.getElementById?.('candidate-result-count')?.value);
          if ([6,12,24].includes(requested)) count=requested;
          if (seed_plan?.mode==='list') count=Math.min(count,budget);
        }
        const contractSeed = generationSeedValue();
        if (baseSeed === null && contractSeed === null && !seed_plan) {
          renderCreateContract();
          elements.headerSeedInput?.focus?.();
          return null;
        }
        const version = ++searchVersion;
        const submittedBrief = briefSignature();
        // A new search of the same brief used to drop the starred cards from
        // the grid, so a world that came close was lost at the next roll.
        // They stay beside the new matches; a changed brief would build them
        // differently, so they stay only in Recent searches then.
        const starred = baseSeed === null && state.createCandidateBrief === submittedBrief
          ? (Array.isArray(state.candidateWorlds) ? state.candidateWorlds : []).filter(row => {
            const decision = state.candidateCuration?.[String(candidateKey(row))];
            return decision?.favorite && !decision.rejected;
          }) : [];
        // The variations replace the grid the panel was covering.
        if (baseSeed !== null) state.candidateVariationPanelOpen = false;
        if (history) {
          history.checkpoint();
          saveWorkspace();
        }
        const seeding = baseSeed === null ? seed_plan
          ? {seed:seed_plan.mode==='stream'?seed_plan.seed:null,fieldSeed:contractSeed}
          : searchSeedFor(contractSeed, submittedBrief) : null;
        state.isScanning = true;
        SeedControls.sync(doc,{busy:true,last:state.searchResult});
        variations.sync(true);
        history?.renderHistory();
        onChange();
        elements.seedScanStatus?.classList?.remove('hidden');
        if (elements.seedScanStatus?.dataset) {
          elements.seedScanStatus.dataset.interactionState = 'loading';
        }
        const inputs = generationInputs();
        const parent = baseSeed === null ? null : findCandidate(baseSeed);
        const source = candidateSource(parent);
        const parentSeed = Number(source?.seed ?? baseSeed);
        if (source?.variation_overrides) inputs.overrides = {
          ...inputs.overrides, ...source.variation_overrides };
        if (elements.scanStatusText) {
          elements.scanStatusText.textContent = baseSeed === null
            ? t('Trying {budget} seeds to find {count} good, different matches…', { budget, count })
            : t('Exploring {count} variations of this world…', { count });
        }
        searchingView(count);
        const names = new Map();
        function resultName(row, index, taken) {
          if (baseSeed === null) {
            const fallback = index < 26 ? matchName(index) : `World ${index + 1}`;
            return ownName(row, taken, fallback);
          }
          return parent ? `${candidateName(parent)}·${index + 1}` : moreName(index);
        }
        let receivedProgress = false;
        let firstProgress = true;
        let startedSet = false;
        function publish(data, progressing = false) {
          if (!startedSet) {
            history?.beginSearch({ kind: baseSeed === null ? 'matches' : 'variations',
              searchSeed: baseSeed === null ? seeding.seed : data.search_seed ?? null });
            startedSet = true;
          }
          state.createCandidateBrief = submittedBrief;
          let rows = data.results || [];
          // The server returns the changed axes only. A child must remain
          // reproducible after this search replaces its parent's set.
          if (source?.variation_overrides) {
            rows = rows.map(row => ({ ...row, variation_overrides: {
              ...source.variation_overrides, ...row.variation_overrides } }));
          }
          if (progressing || receivedProgress) {
            const seeds = new Set(rows.map(row => candidateKey(row)));
            // The final ranking may replace an early match. Preserve any world
            // the author chose, compared or annotated during this search.
            const kept = currentWorlds().filter(row => names.has(candidateKey(row))
              && !seeds.has(candidateKey(row))
              && (Number(state.candidateSelected) === candidateKey(row)
                || state.compareSeeds.has(candidateKey(row))
                || state.candidateCuration[String(candidateKey(row))]));
            rows = [...rows, ...kept].map(row => {
              const seed = candidateKey(row);
              if (!names.has(seed)) names.set(seed, resultName(row, names.size, new Set(names.values())));
              return Object.assign({}, row, { label: names.get(seed) });
            });
          } else rows = nameResults(rows, resultName);
          if (starred.length) rows = withStarred(rows, starred);
          if (baseSeed === null) {
            // Which seed field the search started from, beside the seed it
            // was searched with (search_seed): the next search reads both.
            state.searchResult = { ...data, field_seed: seeding.fieldSeed };
            state.candidateWorlds = rows;
            state.candidateVariations = [];
            state.candidateVariationParent = null;
            state.candidateView = 'matches';
          } else {
            state.variationResult = { budget: data.budget,
              pass_count: data.pass_count, variation_kind: data.variation_kind, parent_seed: data.parent_seed ?? baseSeed,
              search_seed: data.search_seed ?? null,
              status: data.status, completed: data.completed, variation_options:data.variation_options };
            state.candidateVariations = rows;
            state.candidateVariationParent = Number(baseSeed);
            state.candidateView = 'variations';
          }
          pruneToPool();
          saveWorkspace();
          const focused = doc.activeElement;
          const focusSeed = focused?.dataset?.seed;
          const focusAction = focused?.dataset?.uiAction;
          const focusHost = focused?.closest?.('#compare-grid')
            || elements.seedGrid;
          render();
          renderCompare();
          if (focusSeed) {
            const controls = focusHost?.querySelectorAll?.('[data-seed]') || [];
            [...controls].find(control => control.tagName === 'BUTTON'
              && control.dataset.seed === focusSeed
              && control.dataset.uiAction === focusAction)?.focus?.({ preventScroll: true });
          } else if (firstProgress) reveal();
          firstProgress = false;
          if (progressing) {
            const summary = doc.getElementById?.('candidate-search-summary');
            if (summary) summary.textContent = data.variation_kind === 'neighbour'
              ? t('Search continuing · {completed} of {budget} settings checked · {passed} passed', {
                completed: data.completed, budget: data.budget, passed: data.pass_count })
              : t('Search continuing · {completed} of {budget} seeds checked · {passed} passed', {
                completed: data.completed, budget: data.budget, passed: data.pass_count });
          }
        }

        try {
          // Nearby choices preserve the parent seed and carry their own settings.
          const endpoint = baseSeed === null ? '/api/search' : '/api/variations';
          // Low memory draws the cards one at a time; otherwise the server
          // draws them side by side when it has room (world/search_workers.py).
          const memory_profile = doc.getElementById?.('header-memory-profile')?.value === 'low_memory'
            ? 'low_memory' : 'standard';
          const payload = baseSeed === null
            ? {
              ...inputs, count, budget, search_seed: seeding.seed,
              ...(seed_plan?{seed_plan}:{}),
              diversity_weight:Number(doc.getElementById?.('candidate-search-diversity')?.value || 48),
              width: 240, height: 120,
              taste_profile: buildTasteProfile(),
              memory_profile,
              progressive: true,
            }
            : {
              ...inputs, count, parent_seed: parentSeed, width: 240, height: 120,
              variation_options,
              taste_profile: buildTasteProfile(),
              memory_profile,
              progressive: true,
            };
          const response = await request(endpoint, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          if (!response.ok) {
            // A refused search says why, in the reader's language.
            const refused = await response.json().catch(() => ({}));
            throw new Error(refused?.error || t('search returned {status}', { status: response.status }));
          }
          /* A poll carries only what changed since the revision already
             here (world/search_jobs.py): new shortlist rows with their
             picture, changed rows without it, and the shortlist's order.
             Every poll used to resend all twelve pictures. */
          const received = new Map();
          const merged = {};
          let since = 0;
          const absorb = answer => {
            for (const [key, item] of Object.entries(answer || {})) {
              if (key !== 'results' && key !== 'order') merged[key] = item;
            }
            for (const row of answer?.results || []) {
              const before = received.get(candidateKey(row));
              received.set(candidateKey(row), before && !('thumbnail' in row)
                ? Object.assign({}, row, { thumbnail: before.thumbnail }) : row);
            }
            const order = Array.isArray(answer?.order) ? answer.order
              : (answer?.results || []).map(row => candidateKey(row));
            merged.results = order.map(seed => received.get(Number(seed))).filter(Boolean);
            if (Number.isFinite(Number(answer?.rev))) since = Number(answer.rev);
            return Object.assign({}, merged);
          };
          let data = absorb(await response.json());
          let lastCompleted = -1;
          while (data.job_id && ['queued', 'running'].includes(data.status)) {
            if (!initialized || version !== searchVersion) {
              await request(endpoint, { method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ job_id: data.job_id, cancel: true }),
              });
              return null;
            }
            activeSearch = { endpoint, id: data.job_id };
            if (data.results?.length && data.completed !== lastCompleted) {
              receivedProgress = true;
              publish(data, true);
              lastCompleted = data.completed;
            }
            // Queued behind a build: which one, its phase and how long this
            // search has waited (job-presentation.js queueText). A search
            // just accepted is queued with nothing ahead of it for a moment;
            // that is starting, not waiting for a build there is not.
            const waiting = data.status === 'queued'
              ? globalThis.AtlasJobPresentation?.queueText?.(data, globalThis.AtlasFormatting?.duration || String)
              : null;
            if (elements.scanStatusText) elements.scanStatusText.textContent =
              data.status === 'queued' ? (waiting ? `${waiting.step} · ${waiting.clock}` : t('Starting…'))
                : t('Checked {completed} of {budget} seeds · {passed} passing. You can inspect the matches now.', {
                  completed: data.completed, budget: data.budget || budget, passed: data.pass_count || 0 });
            await pause(500);
            if (!initialized || version !== searchVersion) return null;
            const polled = await request(endpoint, { method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ job_id: data.job_id, since }),
            });
            if (!polled.ok) throw new Error(t('search returned {status}', { status: polled.status }));
            data = absorb(await polled.json());
          }
          if (['failed', 'cancelled'].includes(data.status)) {
            throw new Error(data.error || t('Candidate search cancelled'));
          }
          if (!initialized || version !== searchVersion) return null;
          state.candidateCompareOpen = false;
          if (baseSeed === null) state.candidateFreshSearches = (Number(state.candidateFreshSearches) || 0) + 1;
          publish(data);
          const summary = doc.getElementById?.('candidate-search-summary');
          if (summary) summary.textContent = searchSummary(data);
          renderTaste();
          const conflicts = data.search_contract?.conflicts || [];
          if (conflicts.length) {
            const control = doc.getElementById?.('brief-must-have');
            // Create shows one step at a time: back to the brief to fix it.
            globalThis.AtlasCreateWorkspaceController?.revealStageOf?.(control);
            control?.scrollIntoView?.({ block: 'center' });
            control?.focus?.({ preventScroll: true });
            announce('warning', 'Two of your checks disagree', conflicts.join(' '),
              'Edit Must have or Avoid, then search again.');
          } else if (!resultsOnScreen()) {
            // Only when the author is elsewhere: on the Candidates step the
            // twelve cards are the news, and the toast sat on Continue.
            const shown = currentWorlds().length;
            announce(
              'completed',
              baseSeed === null ? 'Your shortlist is ready'
                : (shown === 1 ? t('1 variation is ready') : t('{count} variations are ready', { count: shown })),
              shown === 1 ? t('1 world is saved in this browser.') : t('{count} worlds are saved in this browser.', { count: shown }),
            );
          }
          /* The brief's reading already shows its own messages here, read
             from the brief as written; the search validates the cleaned
             brief and so misses notes such as a choice that fell back to
             its default. Add what is new rather than replace them. */
          const messages = doc.getElementById?.('brief-messages');
          if (messages) {
            // A message the reading said in the reader's language keeps
            // its English in data-message (world-brief.js renderMessages).
            const shown = new Set([...(messages.querySelectorAll?.('.brief-message') || [])]
              .map(node => node.dataset?.message ?? node.textContent));
            const current = String(messages.innerHTML || '');
            const added = (data.messages || []).filter(item => !shown.has(item.message))
              .map(item => `<p class="brief-message ${escapeHtml(item.level)}">${
                escapeHtml(item.message)}</p>`)
              .filter(markup => !current.includes(markup));
            if (added.length) messages.innerHTML = current + added.join('');
          }
          return data;
        } catch (error) {
          if (!initialized || version !== searchVersion) return null;
          logError('Batch scan failed:', error);
          if (currentWorlds().length) {
            const partial = baseSeed === null ? state.searchResult : state.variationResult;
            if (['queued', 'running'].includes(partial?.status)) {
              partial.status = 'failed';
              saveWorkspace();
            }
            announce('warning', 'Candidate search did not finish', error.message,
              'The matches already found are kept in Recent searches. Search again starts a new search.');
          } else renderProductState(elements.seedGrid, {
            kind: 'failed',
            title: 'Candidate search did not finish',
            detail: error.message,
            recovery: 'Your brief is unchanged. Check CartoVox is running, '
              + 'then search again.',
            action: {
              label: 'Return to search controls',
              className: 'route-step',
              dataset: {
                routeStep: 'explorer', routeElement: 'btn-roll-batch',
              },
            },
          });
          return null;
        } finally {
          if (initialized && version === searchVersion) {
            activeSearch = null;
            state.isScanning = false;
            elements.seedScanStatus?.classList?.add('hidden');
            elements.seedGrid?.setAttribute?.('aria-busy', 'false');
            history?.renderHistory();
            syncShapeHint();
            onChange();
            SeedControls.sync(doc,{busy:false,last:state.searchResult});
            variations.sync(false);
          }
        }
      }

      /* The stamp on the plate: a score and one word. The sentence that
         explains it goes in the body, where it can wrap. As a banner it grew
         to two lines of prose across the top of the map it was judging.

         The stamp answers for this candidate only. Unapplied thesis cues are
         a fact about the brief, true of every candidate at once, so they tint
         nothing — a grid where all twelve plates are stamped amber for a
         reason none of them owns says nothing about any of them. */
      function contractStamp(contract) {
        const reviews = reviewCount(contract);
        // "miss" with every must-have met is a world that misses most of
        // what it prefers: "0 of 2 active checks passed" is not a fit.
        const tone = contract?.passed === false ? 'failed'
          : (reviews > 0 || contract?.status === 'review'
            || contract?.status === 'near' || contract?.status === 'miss'
            || contract?.fully_evaluated === false) ? 'review' : 'match';
        return {
          tone,
          mark: value(contract?.score, '%'),
          word: tone === 'failed' ? 'Missed'
            : tone === 'review' ? 'Check' : 'Fits',
        };
      }

      function reviewCount(contract) {
        const inferred = (contract?.checks || [])
          .filter(check => check?.scored === false).length;
        return Number(contract?.review_required_count || inferred || 0);
      }

      /* What a check measured, in the units its target is written in: "34%",
         "0.52M km²", "5 major continents". Empty before measuring. */
      const COUNT_NOUNS = Object.freeze({
        major_continent_count: ['{count} major continent', '{count} major continents'],
        island_count: ['{count} island', '{count} islands'],
        land_component_count: ['{count} landmass', '{count} landmasses'],
      });
      function measured(check) {
        const raw = check?.value;
        if (raw === null || raw === undefined || raw === ''
            || !Number.isFinite(Number(raw))) return '';
        const number = Number(raw);
        const nouns = COUNT_NOUNS[check.metric];
        if (nouns) return t(number === 1 ? nouns[0] : nouns[1], {count: number});
        const digits = Math.abs(number) >= 100 ? 0 : Math.abs(number) >= 10 ? 1 : 2;
        return `${Number(number.toFixed(digits))}${check.unit || ''}`;
      }

      /* Must, Prefer or Avoid: on Choose a must and a prefer used to look
         the same. Words a search cannot read keep "Avoid:" in their own
         label, since that label is all they have; it is not said twice. */
      const MODE_WORDS = Object.freeze({ must: 'Must', prefer: 'Prefer', avoid: 'Avoid' });
      function modeWord(check) {
        return MODE_WORDS[check?.mode] ? t(MODE_WORDS[check.mode]) : '';
      }
      function checkLabel(check) {
        const label = String(check?.label ?? '');
        return check?.mode === 'avoid' ? label.replace(/^Avoid:\s*/, '') : label;
      }

      /* What the stamp could not fit, and nothing it already said. A plate
         stamped "100% · MEASURED" beside the sentence "Measured constraints
         satisfied · 100%" was saying one thing twice; a candidate with
         nothing left to qualify now says nothing here at all. */
      /* Unapplied ideas are a fact about the brief, said once by its
         reading ("5 not applied yet"), not six times across the grid. */
      function contractNote(contract) {
        const failures = (contract?.checks || [])
          .filter(check => check.hard && check.passed === false).map(ReviewTools.checkWords);
        const miss = failures.find(check => check.kind !== 'topology')
          || failures[0];
        const parts = [];
        if (miss) {
          const found = measured(miss);
          const reason = miss.mode === 'avoid' ? t('Avoid not met') : t('Must-have missed');
          const target = found ? t('measured {measured}; wanted {target}', {measured: found, target: miss.target})
            : t('wanted {target}', {target: miss.target});
          parts.push(`${reason}: ${checkLabel(miss)}${found ? ' ' : '; '}${target}`);
        } else if (!contract?.passed && contract?.passed !== undefined) {
          parts.push(t('Meets some of what it can measure'));
        }
        const reviews = reviewCount(contract);
        if (reviews > 0 || contract?.fully_evaluated === false) {
          const count = reviews || 1;
          parts.push(t('{count} left for you to judge', {count}));
        }
        return parts.join(' · ');
      }

      function plainText(text) {
        return String(text == null ? '' : text)
          .toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
      }

      /* One check as a reader would say it: whether it held, the author's
         words, what this world has and what was asked for ("Largest landmass
         share: 29.8% (you asked for ≤ 55%)"). A must is the plain case; a
         preference says "If possible" and an avoid says "Avoid". A part is
         dropped only when another part already says it: a count's label is
         often its target, which is how "exactly 1 major continent — 1 major
         continent · exactly 1 major continent" once ended up on a 250px card. */
      const PLAIN_MODE_WORDS = Object.freeze({ prefer: 'If possible:', avoid: 'Avoid:' });
      function checkRow(raw) {
        const check = ReviewTools.checkWords(raw);
        const unread = check.scored === false;
        const label = checkLabel(check);
        const tone = unread ? 'unscored' : (check.passed ? 'pass' : 'miss');
        const mark = unread ? '?' : (check.passed ? '✓' : '!');
        const found = unread ? '' : measured(check);
        const target = plainText(check.target);
        const saysTarget = target && target !== plainText(label);
        const mode = PLAIN_MODE_WORDS[check?.mode] ? t(PLAIN_MODE_WORDS[check.mode]) : '';
        return `<li class="${tone}"${check.id ? ` data-check="${escapeHtml(check.id)}"` : ''}${
          check.unmeasured || check.method ? ` data-tip="${escapeHtml(check.unmeasured || check.method)}"` : ''}><span>${
          mark}</span>${mode ? `<b class="check-mode">${escapeHtml(mode)}</b> ` : ''}${escapeHtml(label)}${
          found ? `: ${escapeHtml(found)}` : ''}${
          saysTarget ? ` <em>${escapeHtml(unread ? check.target : t('(you asked for {target})', { target: check.target }))}</em>` : ''}</li>`;
      }

      /* The land shape's checks a brief with no world ocean leaves out
         (Land coverage "Inland seas only" or "No oceans"), said where the
         checks are listed: a silence there reads as checks forgotten. */
      function leftOutRow(contract) {
        const left = contract?.left_out;
        if (!left?.reason) return '';
        const labels = Array.isArray(left.labels) ? left.labels.join(', ') : '';
        return `<li class="left-out" data-checks-left-out="${escapeHtml(left.band || '')}"><span>–</span>${
          escapeHtml(left.reason)}${labels ? ` ${escapeHtml(t('Left out: {checks}.', { checks: labels }))}` : ''}</li>`;
      }

      /* The fit in one line, and the checks it counts for the tooltip:
         "2 of 2 ✓", "1 of 2 · missed", "2 of 2 · 1 to judge". What each
         check measured is the full list on Choose. */
      function fitSummary(contract) {
        const checks = Array.isArray(contract?.checks) ? contract.checks : [];
        const scored = checks.filter(check => check?.scored !== false);
        const passed = scored.filter(check => check.passed).length;
        const judge = reviewCount(contract) || (contract?.fully_evaluated === false ? 1 : 0);
        const stamp = contractStamp(contract);
        const count = scored.length
          ? t('{passed} of {total} active checks passed', { passed, total: scored.length }) : t('No scored checks');
        const text = stamp.tone === 'failed' ? t('{count} · missed', { count })
          : judge ? t('{count} · {review} to judge', { count, review: judge }) : count;
        const lines = checks.map(ReviewTools.checkWords).map(check => {
          const found = check.scored === false ? '' : measured(check);
          return `${check.scored === false ? '?' : check.passed ? '✓' : '!'} ${
            [modeWord(check), checkLabel(check)].filter(Boolean).join(': ')}${
            check.passed === false && found ? `: ${t('measured {found}, wanted {target}', { found, target: check.target })}` : ''}`;
        });
        const note = contractNote(contract);
        return {
          tone: stamp.tone,
          text,
          detail: [note, ...lines].filter(Boolean).join(' · '),
        };
      }

      /* What "islands" counts, as the search says it: the card, the built
         world and the library count the same landmasses, the card on its
         small preview. */
      function islandsTip() {
        const definition = state.searchResult?.search_contract?.island_definition;
        return definition ? `Islands: ${definition}, counted on this preview` : '';
      }

      function figures(world) {
        const stats = world?.stats || {};
        const metrics = world?.metrics || {};
        const continents = Number.isFinite(Number(metrics.major_continent_count))
          ? Number(metrics.major_continent_count)
          : Number.isFinite(Number(stats.continent_count))
            ? Number(stats.continent_count) : null;
        return {
          continents,
          land: value(stats.land_fraction_pct, '%'),
          islands: value(metrics.island_count ?? stats.island_count),
          largest: value(Math.round((Number(metrics.largest_land_share) || 0) * 100), '%'),
          seas: displayUnit('million-area-km2', metrics.inland_sea_area_mkm2, 2),
          coast: rounded(metrics.coast_complexity, 1),
        };
      }

      /* The same six figures as numbers, for placing a world on the
         spread and for what a set spans. Null where it was not measured. */
      const FIGURE_KEYS = Object.freeze([
        Object.freeze({ key: 'continents', label: 'Major continents', short: 'Continents' }),
        Object.freeze({ key: 'largest', label: 'Largest landmass', short: 'Largest landmass', unit: '%' }),
        Object.freeze({ key: 'land', label: 'Land', short: 'Land', unit: '%' }),
        Object.freeze({ key: 'islands', label: 'Islands', short: 'Islands' }),
        Object.freeze({ key: 'seas', label: 'Inner seas', short: 'Inner seas', unit: ' M km²' }),
        Object.freeze({ key: 'coast', label: 'Coast complexity', short: 'Coast complexity' }),
      ]);

      function figureValues(world) {
        const stats = world?.stats || {};
        const metrics = world?.metrics || {};
        const number = raw => (raw === null || raw === undefined || raw === ''
          || !Number.isFinite(Number(raw)) ? null : Number(raw));
        const share = number(metrics.largest_land_share);
        return {
          continents: number(metrics.major_continent_count ?? stats.continent_count),
          largest: share === null ? null : Math.round(share * 100),
          land: number(stats.land_fraction_pct),
          islands: number(metrics.island_count ?? stats.island_count),
          seas: number(metrics.inland_sea_area_mkm2),
          coast: number(metrics.coast_complexity),
        };
      }

      function isSelected(world) {
        return state.candidateSelected !== null && state.candidateSelected !== undefined
          && Number(state.candidateSelected) === candidateKey(world);
      }

      // Short geographic signatures, never inferred lore. Use the same
      // island/coast thresholds as the measured story affordances, then
      // favour a feature fewer members of this result set share.
      function geographicFeatures(world) {
        const facts = figureValues(world);
        const features = [];
        if (facts.largest !== null && facts.largest >= 70 && facts.largest <= 100) {
          features.push('One dominant landmass');
        }
        if (facts.continents === 1) features.push('One major continent');
        if (facts.islands !== null && facts.islands >= 18) features.push('Many substantial islands');
        if (facts.coast !== null && facts.coast >= 35) features.push('Broken coastlines');
        if (facts.seas !== null && facts.seas >= 3) features.push('Extensive inner seas');
        if (facts.largest !== null && facts.largest > 0 && facts.largest <= 35
            && facts.continents >= 3) features.push('No dominant landmass');
        if (facts.continents !== null && facts.continents >= 5) features.push('Many major continents');
        if (facts.islands !== null && facts.islands >= 0 && facts.islands <= 5) {
          features.push('Few substantial islands');
        }
        if (facts.land !== null && facts.land >= 0 && facts.land < 25) features.push('Ocean-rich world');
        if (facts.land !== null && facts.land > 50 && facts.land <= 100) features.push('Land-rich world');
        return features;
      }

      function geographicSignature(world) {
        const features = geographicFeatures(world);
        if (features.length) {
          const others = currentWorlds().filter(item => candidateKey(item) !== candidateKey(world))
            .map(geographicFeatures);
          const shared = feature => others.filter(items => items.includes(feature)).length;
          return features.reduce((best, feature) => shared(feature) < shared(best) ? feature : best);
        }
        const facts = figureValues(world);
        if (facts.land !== null && facts.land >= 0 && facts.land <= 100) {
          return t('{share}% land coverage', { share: Math.round(facts.land) });
        }
        return t('Geography not measured');
      }

      /* How well a card meets the brief, as a meter rather than a red
         "1 check missed": nine of twelve cards carried that stamp on a
         good search, so the search read as a failure. The share is of the
         scored checks passed; the words say it plainly and the tip lists
         each check. A card with no scored checks has no meter. */
      function matchMeter(contract) {
        const checks = Array.isArray(contract?.checks) ? contract.checks : [];
        const scored = checks.filter(check => check?.scored !== false);
        if (!scored.length) return null;
        const passed = scored.filter(check => check.passed).length;
        const share = passed / scored.length;
        const nearMiss = contract?.passed === false;
        const words = nearMiss ? t('Near miss')
          : t(passed === scored.length ? 'Matches your brief' : share >= 0.5 ? 'Close match' : 'Partial match');
        // What the checks cannot measure is still the author's to judge.
        const judge = reviewCount(contract) || (contract?.fully_evaluated === false ? 1 : 0);
        return {
          share,
          passed,
          total: scored.length,
          judge,
          words,
          tone: nearMiss ? 'partial' : passed === scored.length ? 'full' : share >= 0.5 ? 'close' : 'partial',
          detail: fitSummary(contract).detail,
        };
      }

      function meterMarkup(contract) {
        const meter = matchMeter(contract);
        if (!meter) return '';
        const said = t('{words}: {passed} of {total} checks', {
          words: meter.words, passed: meter.passed, total: meter.total });
        return `<span class="candidate-match is-${meter.tone}" style="--match:${
          Math.round(meter.share * 100)}%" role="img" aria-label="${escapeHtml(said)}"${
          meter.detail ? ` data-tip="${escapeHtml(meter.detail)}"` : ''}><span class="candidate-match-bar" aria-hidden="true"><i></i></span><span class="candidate-match-words">${
          escapeHtml(meter.words)}</span>${meter.judge ? `<span class="candidate-match-judge">${
          escapeHtml(t('{count} to judge', { count: meter.judge }))}</span>` : ''}</span>`;
      }

      function cardWarning(contract) {
        const missed = (contract.checks || []).filter(check =>
          check.scored !== false && check.passed === false);
        if (!missed.length && contract.passed !== false) {
          if (reviewCount(contract) || contract.fully_evaluated === false) {
            return { text: 'Check', tone: 'review', detail: fitSummary(contract).detail };
          }
          return null;
        }
        return {
          text: contract.passed === false ? t('Near miss') : missed.length ? (missed.length === 1 ? t('1 check missed')
            : t('{count} checks missed', { count: missed.length }))
            : t('Requirements missed'),
          tone: contract.passed === false || missed.some(check => check.hard) ? 'failed' : 'review',
          detail: fitSummary(contract).detail,
        };
      }

      /* A card is one radio of the step's choice: the map, a short name,
         three numbers and a geographic signature. Clicking it chooses the world. Compare,
         the favourite star and the "…" menu sit beside the radio, never in
         it. Building is step 3's, so no card carries a build button. A note
         or a rejection is a mark with its words on hover, so every card in
         a row stays the same height; the chosen world's side panel shows
         them whole. */
      function cardMarkup(world, focusable = false) {
        const contract = world.contract || {};
        const checked = state.compareSeeds.has(candidateKey(world));
        const decision = state.candidateCuration[String(candidateKey(world))] || {};
        const selected = isSelected(world);
        const warning = cardWarning(contract);
        const facts = figures(world);
        const seed = escapeHtml(candidateKey(world));
        const name = escapeHtml(candidateName(world));
        const edited = globalThis.AtlasShapeEditor?.version?.(state, world);
        const thumbnail = escapeHtml(edited?.picture || world.thumbnail || '');
        const continents = facts.continents === null ? '—' : facts.continents;
        return `
          <article class="world-card candidate-card${selected ? ' is-selected' : ''}${
            checked ? ' selected-compare' : ''}${
            decision.rejected ? ' candidate-rejected' : ''}" data-seed="${seed}">
            <button type="button" class="candidate-pick" role="radio"
                    title="${escapeHtml(t('Choose this world to review its map and build settings.'))}"
                    aria-checked="${selected}" tabindex="${selected || focusable ? 0 : -1}"${
                    selected || focusable ? ' data-create-autofocus' : ''}
                    data-seed="${seed}">
              <span class="card-media">${thumbnail
                ? `<img src="${thumbnail}" alt="">`
                : '<span class="candidate-image-missing" data-i18n="Preview image expired">Preview image expired</span>'}${
                // The mountains marked on Describe, over this world's map,
                // and how much of them its land carries
                // (create-mountain-sketch.js).
                globalThis.AtlasCreateMountainSketch?.cardOverlay?.(
                  state.activeBrief?.mountain_guide, world.mountain_guide) || ''}</span>
              <span class="candidate-name">${name}${edited ? ' · ' + escapeHtml(t('Edited')) : ''}</span>
              <span class="candidate-signature">${escapeHtml(t(geographicSignature(world)))}</span>
              <span class="candidate-numbers">
                <span><b>${escapeHtml(continents)}</b> <i data-short="cont.">${
                  escapeHtml(continents === 1 ? t('continent') : t('continents'))}</i></span>
                <span${islandsTip() ? ` data-tip="${escapeHtml(islandsTip())}"` : ''}><b>${
                  escapeHtml(facts.islands)}</b> <i data-short="isl.">${escapeHtml(t('islands'))}</i></span>
                <span data-tip="${escapeHtml(t('Share of the land in the largest landmass'))}">${escapeHtml(t('largest'))} <b>${
                  escapeHtml(facts.largest)}</b></span>
              </span>
              ${meterMarkup(contract) || (warning ? `<span class="candidate-fit contract-badge ${warning.tone}"${warning.detail
                ? ` data-tip="${escapeHtml(warning.detail)}"` : ''}>${escapeHtml(warning.text)}</span>` : '')}
            </button>
            <button class="card-fav ${decision.favorite ? 'starred' : ''}"
                    type="button"
                    aria-label="${escapeHtml(decision.favorite
                      ? t('Remove favourite {name}', { name: candidateName(world) })
                      : t('Favourite {name}', { name: candidateName(world) }))}"
                    aria-pressed="${decision.favorite ? 'true' : 'false'}"
                    data-ui-action="candidate-curate" data-seed="${seed}"
                    data-curation-action="favorite"><svg class="icon" aria-hidden="true"><use href="#i-star"/></svg></button>
            <div class="candidate-card-tools">
              <button class="compare-choice" type="button"
                      aria-pressed="${checked ? 'true' : 'false'}"
                      aria-label="${escapeHtml(t('Compare {name}', { name: candidateName(world) }))}"
                      data-ui-action="candidate-compare" data-seed="${seed}" data-i18n="Compare">Compare</button>
              <details class="candidate-more">
                <summary aria-label="${escapeHtml(t('More for {name}', { name: candidateName(world) }))}"><svg
                  class="icon" aria-hidden="true"><use href="#i-more"/></svg></summary><div>
                <button class="btn btn-ghost" type="button" data-ui-action="candidate-curate"
                        data-seed="${seed}" data-curation-action="note">${
                  escapeHtml(decision.note ? t('Edit note') : t('Add note'))}</button>
                <button class="btn btn-ghost ${
                  decision.rejected ? 'danger-soft' : ''}" type="button"
                        data-ui-action="candidate-curate" data-seed="${seed}"
                        data-curation-action="reject">${
                  escapeHtml(decision.rejected ? t('Restore candidate') : t('Reject candidate'))}</button>
              </div></details>
            </div>
            ${decision.rejected
              ? `<p class="candidate-reason"${decision.reason
                ? ` data-tip="${escapeHtml(decision.reason)}"` : ''} data-i18n="Rejected">Rejected</p>`
              : decision.note
                ? `<p class="candidate-note" data-tip="${escapeHtml(decision.note)}" data-i18n="Note">Note</p>` : ''}
          </article>`;
      }

      /* The set on screen, as the grid shows it: filtered and sorted by the
         shortlist's own controls. The spread and Choose's neighbours read the
         same list, so all three agree. */
      function visibleWorlds(worlds = currentWorlds()) {
        const visible = (worlds || []).slice().filter(world => {
          const decision = state.candidateCuration[String(candidateKey(world))] || {};
          if (state.candidateFilter === 'favorites') return !!decision.favorite;
          if (state.candidateFilter === 'kept') return !decision.rejected;
          if (state.candidateFilter === 'rejected') return !!decision.rejected;
          return true;
        });
        visible.sort((left, right) => {
          if (state.candidateSort === 'diversity') {
            return Number(right.nearest_selected_distance || 0)
              - Number(left.nearest_selected_distance || 0);
          }
          if (state.candidateSort === 'land') {
            return Number(right.stats?.land_fraction_pct || 0)
              - Number(left.stats?.land_fraction_pct || 0);
          }
          if (state.candidateSort === 'seed') {
            return candidateKey(left) - candidateKey(right);
          }
          return byBriefMatch(left, right);
        });
        return visible;
      }

      /* The grid shows the twelve, or the 24 more, filtered and sorted
         by the rail. The argument is accepted for old callers; the set on
         screen is always the one the step is showing. */
      function render() {
        renderSearchSeed();
        syncShapeHint();
        const worlds = currentWorlds();
        const grid = elements.seedGrid;
        grid?.removeAttribute?.('role');
        if (!worlds || !worlds.length) {
          const conflicts = state.searchResult?.search_contract?.conflicts || [];
          renderProductState(elements.seedGrid, {
            kind: 'empty',
            label: !state.searchResult ? 'Ready to search' : 'Review search results',
            title: conflicts.length ? 'Two of your checks disagree'
              : !state.searchResult ? 'Find worlds for your story' : 'No world met every must-have',
            detail: conflicts.length ? conflicts.join(' ')
              : !state.searchResult ? 'Choose a search depth above, then find 12 matches. Your recent searches will stay available here.'
                : 'Loosen one must-have or search deeper.',
            recovery: conflicts.length ? 'Keep one exact count in Must have and remove any Avoid rule that forbids it.'
              : '',
            action: state.searchResult ? {
              label: 'Review the brief',
              className: 'route-step',
              dataset: {
                routeStep: 'explorer', routeElement: 'brief-must-have',
              },
            } : null,
          });
          onChange();
          return [];
        }
        const visible = visibleWorlds(worlds);
        if (!visible.length) {
          renderProductState(elements.seedGrid, {
            kind: 'empty',
            title: 'No candidates match this filter',
            detail: 'The shortlist is still saved.',
            action: {
              label: 'Show all candidates',
              className: 'btn btn-primary',
              dataset: { uiAction: 'reset-candidate-filter' },
            },
          });
          onChange();
          return [];
        }
        if (grid) {
          // One tab stop in the group: the chosen card, or the first.
          const tabStop = visible.some(isSelected) ? -1 : 0;
          const cards = visible.map((world, index) => cardMarkup(world, index === tabStop));
          if (!patchCards(grid, cards)) grid.innerHTML = cards.join('');
          grid.setAttribute?.('role', 'radiogroup');
        }
        onChange();
        return visible;
      }

      /* A search in progress redraws the grid every half second. Rebuilding
         every card each time replaced the card under a press before its
         release, so the click was lost, and closed a More menu opened on it.
         A card whose markup is unchanged is kept, moved into place if the
         order changed; only new or changed cards are built. */
      const MARKUP = Symbol('candidate card markup');
      function patchCards(grid, cards) {
        const template = doc.createElement?.('template');
        if (!template?.content || !grid.children || !grid.replaceChildren) return false;
        const kept = new Map();
        for (const card of [...grid.children]) if (card[MARKUP]) kept.set(card[MARKUP], card);
        const nodes = cards.map(markup => {
          const same = kept.get(markup);
          if (same) { kept.delete(markup); return same; }
          template.innerHTML = markup.trim();
          const card = template.content.firstElementChild;
          card[MARKUP] = markup;
          return card;
        });
        const current = [...grid.children];
        if (current.length !== nodes.length || nodes.some((card, index) => card !== current[index])) {
          grid.replaceChildren(...nodes);
        }
        return true;
      }

      /* Choosing a card changes three attributes, not the grid: focus and
         the scroll position stay where the author left them. */
      function markSelected() {
        const grid = elements.seedGrid;
        const cards = [...(grid?.querySelectorAll?.('.candidate-card') || [])];
        const anySelected = cards.some(card => isSelected({ seed: card.dataset.seed }));
        cards.forEach((card, index) => {
          const selected = isSelected({ seed: card.dataset.seed });
          card.classList.toggle('is-selected', selected);
          const pick = card.querySelector('.candidate-pick');
          pick?.setAttribute('aria-checked', String(selected));
          const stop = selected || (!anySelected && index === 0);
          pick?.setAttribute('tabindex', stop ? '0' : '-1');
          // The step's first control: arriving on Candidates focuses it.
          pick?.toggleAttribute?.('data-create-autofocus', stop);
          // The card now reads as render would write it; say so, or the next
          // redraw would keep it on the strength of its old markup.
          const world = findCandidate(card.dataset.seed);
          if (card[MARKUP]) card[MARKUP] = world ? cardMarkup(world, !anySelected && index === 0) : null;
        });
        for (const pick of doc.querySelectorAll?.('#compare-grid .compare-pick') || []) {
          const selected = isSelected({ seed: pick.dataset.seed });
          pick.classList.toggle('is-selected', selected);
          pick.setAttribute('aria-pressed', String(selected));
        }
        return cards.length;
      }

      function toggleCompare(seed) {
        const numericSeed = Number(seed);
        if (!Number.isFinite(numericSeed)) return false;
        if (state.compareSeeds.has(numericSeed)) {
          state.compareSeeds.delete(numericSeed);
        } else if (state.compareSeeds.size < 6) {
          state.compareSeeds.add(numericSeed);
        }
        if (elements.compareCount) {
          elements.compareCount.textContent = state.compareSeeds.size;
        }
        saveWorkspace();
        render();
        renderCompare();
        return state.compareSeeds.has(numericSeed);
      }

      async function curate(seed, action) {
        const version = ++curationVersion;
        const numericSeed = Number(seed);
        if (!Number.isFinite(numericSeed)) return false;
        const key = String(numericSeed);
        const decision = Object.assign({}, state.candidateCuration[key] || {});
        const candidate = findCandidate(numericSeed);
        if (candidate?.metrics) decision.example = tasteExample(candidate);
        if (action === 'favorite') {
          decision.favorite = !decision.favorite;
          if (decision.favorite) {
            decision.rejected = false;
            decision.reason = '';
          }
        } else if (action === 'note') {
          const note = await requestTextInput({
            title: candidate ? t('Note for {name}', { name: candidateName(candidate) }) : t('Note for this world'),
            description: 'What do you want to remember about this world?',
            initial: decision.note || '',
            confirmLabel: 'Save note',
            multiline: true,
          });
          if (note === null || !initialized || version !== curationVersion) {
            return false;
          }
          decision.note = note.trim();
        } else if (action === 'reject') {
          if (decision.rejected) {
            decision.rejected = false;
            decision.reason = '';
          } else {
            const reason = await requestTextInput({
              title: candidate ? t('Reject {name}', { name: candidateName(candidate) }) : t('Reject this world'),
              description: 'Why is this world not right? This helps future '
                + 'searches avoid circling back to it.',
              initial: decision.reason || '',
              confirmLabel: 'Reject candidate',
              multiline: true,
            });
            if (reason === null || !initialized || version !== curationVersion) {
              return false;
            }
            decision.rejected = true;
            decision.favorite = false;
            decision.reason = reason.trim();
            state.compareSeeds.delete(numericSeed);
          }
        } else {
          return false;
        }
        if (!initialized || version !== curationVersion) return false;
        state.candidateCuration[key] = decision;
        saveWorkspace();
        if (elements.compareCount) {
          elements.compareCount.textContent = state.compareSeeds.size;
        }
        render();
        renderCompare();
        renderTaste();
        return true;
      }

      /* Two to six candidates side by side: one column each, the same facts
         in rows. A row where every column says the same thing steps back, so
         what tells them apart is what reads first. */
      function renderCompare(options = {}) {
        const container = doc.getElementById?.('compare-grid');
        if (!container) {
          if (options.notify !== false) onChange();
          return [];
        }
        const selected = pool().filter(item =>
          state.compareSeeds.has(candidateKey(item)));
        if (!selected.length) {
          renderProductState(container, {
            kind: 'empty',
            title: 'Nothing to compare yet',
            detail: 'Pick two to six with Compare on their cards.',
            action: {
              label: 'Back to the grid',
              className: 'btn btn-primary',
              dataset: { uiAction: 'close-comparison' },
            },
          });
          if (options.notify !== false) onChange();
          return [];
        }
        const facts = selected.map(figures);
        const rows = [
          ['Fit', index => fitSummary(selected[index].contract || {}).text,
            index => fitSummary(selected[index].contract || {}).detail],
          ['Major continents', index => facts[index].continents ?? '—'],
          ['Largest landmass', index => facts[index].largest,
            () => 'Share of the land in the single largest landmass'],
          ['Land', index => facts[index].land],
          ['Islands', index => facts[index].islands, islandsTip],
          ['Inner seas', index => facts[index].seas],
          ['Coast complexity', index => facts[index].coast,
            () => 'Coastline length ÷ √land area; higher is more broken'],
        ];
        const cell = (text, tip) => `<td${tip
          ? ` data-tip="${escapeHtml(tip)}"` : ''}>${escapeHtml(text)}</td>`;
        const body = rows.map(([label, read, tip]) => {
          const values = selected.map((_, index) => String(read(index)));
          const same = values.every(text => text === values[0]);
          return `<tr${same && selected.length > 1 ? ' class="is-same"' : ''}><th scope="row">${
            escapeHtml(t(label))}</th>${values.map((text, index) =>
            cell(text, (tipText => (tipText ? t(tipText) : tipText))(tip?.(index)))).join('')}</tr>`;
        });
        // Reuse only the selected-tier pass already measured on Choose.
        // These are additional facts: the original shortlist rows and its
        // ranking remain unchanged, including after a native check fails.
        const tier = selectedTier();
        if (['sketch', 'quick', 'full'].includes(tier)) {
          const tierName = { sketch: t('Sketch'), quick: t('Quick'), full: t('Full') }[tier];
          const details = selected.map(detailFor);
          const nativeFacts = details.map(item => item ? figures(item) : null);
          const nativeRows = [
            [t('{tier} structural fit', { tier: tierName }), index => details[index]
              ? fitSummary(details[index].contract || {}).text : t('Not checked')],
            [t('{tier} major continents', { tier: tierName }), index => nativeFacts[index]?.continents ?? '—'],
            [t('{tier} largest landmass', { tier: tierName }), index => nativeFacts[index]?.largest ?? '—'],
          ];
          for (const [label, read] of nativeRows) {
            body.push(`<tr class="compare-native"><th scope="row">${escapeHtml(label)}</th>${
              selected.map((_, index) => cell(read(index),
                t('A quick preview at the size you chose; the finished world is checked again once it is built.'))).join('')}</tr>`);
          }
          body.push(`<tr class="compare-detail-actions"><th scope="row"></th>${
            selected.map(item => `<td><button type="button" class="text-btn compare-check"
              data-seed="${escapeHtml(candidateKey(item))}">${escapeHtml(
                t('Inspect at {tier} detail', { tier: tierName }))}</button></td>`).join('')}</tr>`);
        }
        body.push(`<tr class="compare-stories"><th scope="row" data-i18n="Worth writing">Worth writing</th>${
          selected.map(item => `<td><ul class="story-affordances">${
            (item.story_affordances || []).map(story =>
              `<li>${escapeHtml(story)}</li>`).join('')}</ul></td>`).join('')}</tr>`);
        const notes = selected.map(item =>
          state.candidateCuration[String(candidateKey(item))]?.note || '');
        if (notes.some(Boolean)) {
          body.push(`<tr class="compare-notes"><th scope="row" data-i18n="Your note">Your note</th>${
            notes.map(note => `<td>${escapeHtml(note)}</td>`).join('')}</tr>`);
        }
        body.push(`<tr class="compare-actions"><th scope="row"></th>${
          selected.map(item => `<td><button type="button" class="text-btn compare-remove"
            data-ui-action="candidate-compare" data-seed="${escapeHtml(candidateKey(item))}"
            aria-label="${escapeHtml(t('Remove {name} from the comparison', { name: candidateName(item) }))}" data-i18n="Remove">Remove</button></td>`).join('')}</tr>`);
        const focused = doc.activeElement;
        const focusedKind = container.contains?.(focused)
          ? ['compare-pick', 'compare-check', 'compare-remove']
            .find(kind => focused.classList?.contains(kind)) : null;
        const focusedSeed = focusedKind ? focused.dataset?.seed : null;
        const markup = `<table class="compare-table"><thead><tr><td></td>${selected.map(item => {
          const seed = escapeHtml(candidateKey(item));
          const chosen = isSelected(item);
          const edited = globalThis.AtlasShapeEditor?.version?.(state, item);
          return `<th scope="col"><button type="button" class="compare-pick${
            chosen ? ' is-selected' : ''}" aria-pressed="${chosen}"
            data-seed="${seed}">${edited || item.thumbnail
            ? `<img src="${escapeHtml(edited?.picture || item.thumbnail)}" alt="">`
            : '<span class="candidate-image-missing" data-i18n="Preview image expired">Preview image expired</span>'}<span>${
            escapeHtml(candidateName(item))}${edited ? ' · ' + escapeHtml(t('Edited')) : ''}</span></button></th>`;
        }).join('')}</tr></thead><tbody>${body.join('')}</tbody></table>`;
        if (container.innerHTML !== markup) {
          container.innerHTML = markup;
          // Selection and completed detail checks may refresh this table
          // while a keyboard user is on a column control.
          if (focusedKind) {
            [...(container.querySelectorAll?.(`.${focusedKind}`) || [])]
              .find(control => control.dataset?.seed === focusedSeed)
              ?.focus?.({ preventScroll: true });
          }
        }
        if (options.notify !== false) onChange();
        return selected;
      }

      function clearComparison() {
        state.compareSeeds.clear();
        state.candidateCompareOpen = false;
        if (elements.compareCount) elements.compareCount.textContent = '0';
        saveWorkspace();
        render();
        renderCompare();
      }

      function resetFilter() {
        state.candidateFilter = 'all';
        const filter = doc.getElementById?.('candidate-filter');
        if (filter) filter.value = 'all';
        saveWorkspace();
        render();
      }

      const controller = Object.freeze({
        init,
        dispose,
        reveal,
        search,
        // The world recipe carries the variation choices both ways.
        variationChoices: () => variations.choices(),
        applyVariationChoices: raw => variations.apply(raw),
        cardMarkup,
        render,
        syncShapeHint,
        markSelected,
        toggleCompare,
        curate,
        renderCompare,
        clearComparison,
        fitSummary,
        matchMeter,
        meterMarkup,
        checkRow,
        leftOutRow,
        figures,
        figureValues,
        FIGURE_KEYS,
        candidateName,
        findCandidate,
        currentWorlds,
        candidateKey,
        visibleWorlds,
        pool,
        resetFilter,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
