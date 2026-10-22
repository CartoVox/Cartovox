/* CartoVox candidate shortlist persistence, filters and taste guidance. */
(function attachAtlasCandidateWorkspace(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidateWorkspace = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function candidateWorkspaceModule() {
    'use strict';

    const CANDIDATE_WORKSPACE_STORE = 'fantasymap.candidateWorkspace';
    const SeedControls=typeof module!=='undefined' && module.exports?require('./candidate-seeds.js'):globalThis.AtlasCandidateSeeds;
    const Sampling=typeof module!=='undefined' && module.exports?require('./candidate-variation-sampling.js'):globalThis.AtlasVariationSampling;
    const Setups=typeof module!=='undefined' && module.exports?require('./candidate-variation-setups.js'):globalThis.AtlasVariationSetups;
    const Design=typeof module!=='undefined' && module.exports?require('./candidate-variation-design.js'):globalThis.AtlasVariationDesign;
    const FILTERS = new Set(['all', 'favorites', 'kept', 'rejected']);
    const SORTS = new Set(['score', 'diversity', 'land', 'seed']);
    const TASTE_INFLUENCES = new Set(['off', 'gentle', 'balanced', 'strong']);
    const SEARCH_HISTORY_LIMIT = 10;

    const candidateKey = world => Number(world?.choice_id ?? world?.seed);
    const copy = value => JSON.parse(JSON.stringify(value));
    function searchRecord(result) {
      if (!result) return null;
      const { results, ...metadata } = result;
      return copy(metadata);
    }

    /* Results saved before candidates had names get them by position. */
    function named(results, nameOf) {
      return results.map((item, index) => (item && !item.label
        ? Object.assign({}, item, { label: nameOf(index) }) : item));
    }

    function supported(value, choices, fallback) {
      return choices.has(value) ? value : fallback;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const storage = context.storage || {
        getItem: () => null,
        setItem: () => {},
        removeItem: () => {},
      };
      const compareCount = context.compareCount || null;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '')
        .replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;',
          '"': '&quot;', "'": '&#039;' }[char])));
      const requestConfirmation = context.requestConfirmation ||
        (async () => false);
      const renderCandidates = context.renderCandidates || (() => {});
      const renderComparison = context.renderComparison || (() => {});
      const onRestore = context.onRestore || (() => {});
      const listeners = [];
      let initialized = false;
      let actionVersion = 0;

      function disable(control, disabled, reason) {
        if (!control) return;
        if (context.interactionState?.setDisabled) {
          context.interactionState.setDisabled(control, disabled, reason);
        } else {
          control.disabled = Boolean(disabled);
          if (control.dataset) control.dataset.disabledReason = disabled ? reason : '';
        }
      }

      function closeCompactPanel(id) {
        if (id === 'candidate-history-panel' && state.candidateStorageFailed) return;
        if (!doc.defaultView?.matchMedia?.('(max-width: 620px)')?.matches) return;
        const panel = doc.getElementById?.(id);
        if (panel) panel.open = false;
      }

      function history() {
        if (!Array.isArray(state.candidateSearchHistory)) state.candidateSearchHistory = [];
        return state.candidateSearchHistory;
      }

      // Store each set independently, including its selection and its 24 more.
      // Browsing it never changes the author's current generation settings.
      function checkpoint() {
        let record = history().find(row => row.id === state.candidateSearchId);
        if (!record) {
          if (!state.candidateWorlds?.length && !state.searchResult) return;
          state.candidateSearchSerial = (Number(state.candidateSearchSerial) || 0) + 1;
          state.candidateSearchId = String(state.candidateSearchSerial);
          record = { id: state.candidateSearchId, searchedAt: '', kind: 'matches' };
          history().push(record);
        }
        Object.assign(record, copy({
          results: state.candidateWorlds || [],
          searchResult: searchRecord(state.searchResult),
          variations: state.candidateVariations || [],
          variationResult: state.variationResult || null,
          variationParent: state.candidateVariationParent ?? null,
          view: state.candidateView || 'matches',
          selected: state.candidateSelected ?? null,
          compareSeeds: Array.from(state.compareSeeds || []),
          filter: state.candidateFilter || 'all',
          sort: state.candidateSort || 'score',
          submittedBrief: state.createCandidateBrief || '',
        }));
        state.candidateSearchHistory = history().slice(-SEARCH_HISTORY_LIMIT);
      }

      function beginSearch(metadata) {
        checkpoint();
        state.candidateSearchSerial = (Number(state.candidateSearchSerial) || 0) + 1;
        state.candidateSearchId = String(state.candidateSearchSerial);
        history().push({ id: state.candidateSearchId,
          searchedAt: new Date().toISOString(), ...metadata });
        state.candidateSearchHistory = history().slice(-SEARCH_HISTORY_LIMIT);
      }

      function renderHistory() {
        const menu = doc.getElementById?.('candidate-search-history');
        const records = history();
        const index = records.findIndex(row => row.id === state.candidateSearchId);
        if (menu) {
          const markup = records.length ? records.map(row => {
            const count = row.kind === 'variations' ? row.variations?.length : row.results?.length;
            const depth = { 24: 'Quick', 36: 'Thorough', 72: 'Deep' }[row.searchResult?.budget] || '';
            const brief = String(row.searchResult?.brief?.thesis || '').slice(0, 65);
            const label = [`Search ${row.id}`, row.kind === 'variations'
              ? `${count || 0} variations`
              : [depth, `${count || 0} worlds`].filter(Boolean).join(' · '), brief].filter(Boolean).join(' · ');
            return `<option value="${escapeHtml(row.id)}">${escapeHtml(label)}</option>`;
          }).join('') : '<option value="" data-i18n="No searches yet">No searches yet</option>';
          if (menu.innerHTML !== markup) menu.innerHTML = markup;
          menu.value = state.candidateSearchId || '';
          disable(menu, Boolean(state.isScanning) || records.length < 2,
            state.isScanning ? 'Finish the current search before switching sets.'
              : 'Search again to keep another candidate set.');
        }
        const previous = doc.getElementById?.('btn-candidate-search-previous');
        const next = doc.getElementById?.('btn-candidate-search-next');
        disable(previous, Boolean(state.isScanning) || index <= 0,
          state.isScanning ? 'Finish the current search before switching sets.' : 'This is the earliest saved search.');
        disable(next, Boolean(state.isScanning) || index < 0 || index >= records.length - 1,
          state.isScanning ? 'Finish the current search before switching sets.' : 'This is the latest saved search.');
        const count = doc.getElementById?.('candidate-history-count');
        if (count) count.textContent = records.length ? `(${records.length})` : '';
        const panel = doc.getElementById?.('candidate-history-panel');
        if (panel && state.candidateStorageFailed) panel.open = true;
        const note = doc.getElementById?.('candidate-history-status');
        if (note) {
          const text = state.candidateStorageFailed
            ? 'Recent searches are available for this session, but could not be saved in this browser.'
            : records.length ? `Search ${state.candidateSearchId} · ${records.length} recent search${records.length === 1 ? '' : 'es'} saved in this browser (up to ${SEARCH_HISTORY_LIMIT}).`
              : 'Your recent searches will be kept here.';
          if (note.textContent !== text) note.textContent = text;
        }
      }

      function restoreSearch(id) {
        if (state.isScanning) return false;
        const record = history().find(row => row.id === String(id));
        if (!record || record.id === state.candidateSearchId) return false;
        checkpoint();
        const saved = copy(record);
        state.candidateSearchId = saved.id;
        state.candidateWorlds = saved.results || [];
        state.searchResult = saved.searchResult || null;
        state.candidateVariations = saved.variations || [];
        state.variationResult = saved.variationResult || null;
        state.candidateVariationParent = saved.variationParent ?? null;
        state.candidateView = saved.view === 'variations' && state.candidateVariations.length
          ? 'variations' : 'matches';
        const seeds = new Set([...state.candidateWorlds, ...state.candidateVariations].map(row => candidateKey(row)));
        state.candidateSelected = saved.selected !== null && seeds.has(Number(saved.selected))
          ? Number(saved.selected) : null;
        state.compareSeeds = new Set((saved.compareSeeds || []).map(Number).filter(seed => seeds.has(seed)));
        state.candidateFilter = supported(saved.filter, FILTERS, 'all');
        state.candidateSort = supported(saved.sort, SORTS, 'score');
        state.createCandidateBrief = saved.submittedBrief || '';
        state.candidateCompareOpen = false;
        state.createSeedShortcut = false;
        const filter = doc.getElementById?.('candidate-filter');
        const sort = doc.getElementById?.('candidate-sort');
        if (filter) filter.value = state.candidateFilter;
        if (sort) sort.value = state.candidateSort;
        if (compareCount) compareCount.textContent = state.compareSeeds.size;
        save();
        renderCandidates();
        renderComparison();
        renderTaste();
        onRestore();
        closeCompactPanel('candidate-history-panel');
        return true;
      }

      function adjacentSearch(direction) {
        const index = history().findIndex(row => row.id === state.candidateSearchId);
        const target = history()[index + direction];
        return target ? restoreSearch(target.id) : false;
      }

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      /* How many search inputs met the brief, out of how many were tried. When fewer
         passed than the grid holds, the rest are near misses and say so. */
      function searchSummary(result) {
        const unapplied = Number(result?.search_contract?.unapplied_cue_count) || 0;
        const pending = unapplied ? ` · ${unapplied} suggestion${unapplied === 1 ? '' : 's'} not applied` : '';
        if (['queued', 'running', 'failed', 'cancelled'].includes(result?.status)) {
          return `${state.isScanning ? 'Search continuing' : 'Partial shortlist'} · ${
            Number(result.completed) || 0} of ${Number(result.budget) || 0} ${result.variation_kind === 'neighbour' ? 'settings' : 'seeds'} checked · ${
            Number(result.pass_count) || 0} passed required checks${pending}`;
        }
        const checked = Math.max(0, Number(result?.budget) || 0);
        const passed = Math.max(0, Number(result?.pass_count) || 0);
        const shown = Array.isArray(result?.results)
          ? result.results.length
          : Math.max(0, Number(result?.result_count)
            || state.candidateWorlds?.length || 0);
        const text = `${passed} of ${checked} passed required checks`;
        const misses = Math.max(0, shown - passed);
        return (misses ? `${text} · ${misses} near miss${misses === 1 ? '' : 'es'}` : text) + pending;
      }

      function tasteExample(candidate) {
        if (!candidate?.metrics) return null;
        return { seed: candidateKey(candidate), metrics: candidate.metrics };
      }

      function tasteProfile() {
        const liked = [];
        const rejected = [];
        Object.values(state.candidateCuration || {}).forEach(decision => {
          if (!decision?.example?.metrics) return;
          if (decision.favorite) liked.push(decision.example);
          else if (decision.rejected) rejected.push(decision.example);
        });
        return {
          influence: state.candidateTasteInfluence,
          liked,
          rejected,
        };
      }

      function renderTaste() {
        const target = doc.getElementById?.('candidate-taste-summary');
        if (!target) return;
        const profile = tasteProfile();
        /* The counts that steer the next search, once there are any; the
           Taste control beside the search says how hard (and what it does,
           on hover), so this does not say it again. */
        if (profile.influence === 'off'
            || (!profile.liked.length && !profile.rejected.length)) {
          target.textContent = '';
          return;
        }
        target.textContent = `Steering by ${profile.liked.length} favourite${
          profile.liked.length === 1 ? '' : 's'} · ${
          profile.rejected.length} rejected`;
      }

      function save() {
        checkpoint();
        const payload = {
          results: state.candidateWorlds || [],
          searchResult: state.searchResult ? { ...searchRecord(state.searchResult),
            result_count: state.candidateWorlds?.length || 0 } : null,
          submittedBrief: state.createCandidateBrief || '',
          history: copy(history()),
          searchId: state.candidateSearchId || '',
          searchSerial: Number(state.candidateSearchSerial) || 0,
          // The nearby choices, their parent, and which set the grid shows;
          // the chosen card, so a
          // reload lands on it again.
          variations: state.candidateVariations || [],
          variationResult: state.variationResult || null,
          variationParent: state.candidateVariationParent ?? null,
          view: state.candidateView === 'variations' ? 'variations' : 'matches',
          selected: state.candidateSelected ?? null,
          curation: state.candidateCuration || {},
          compareSeeds: Array.from(state.compareSeeds || []),
          filter: state.candidateFilter,
          sort: state.candidateSort,
          tasteInfluence: state.candidateTasteInfluence,
          variationSettings: state.candidateVariationOptions || null,
          variationSetups: Setups.clean(state.candidateVariationSetups),
          variationSetupSelected: state.candidateVariationSetupSelected || '',
          variationSetupDraft: String(state.candidateVariationSetupDraft || '').slice(0,120),
          variationSetupUndo: Setups.undoRecord(state.candidateVariationSetupUndo),
          variationLoadUndo: Setups.draftControls(state.candidateVariationLoadUndo),
          variationLoadParts: Setups.loadParts(state.candidateVariationLoadParts),
          variationSetupImportDetails: state.candidateSetupImportDetails===true,
          searchSettings: state.candidateSearchOptions || null,
        };
        try {
          storage.setItem(CANDIDATE_WORKSPACE_STORE, JSON.stringify(payload));
          state.candidateStorageFailed = false;
          renderHistory();
          return true;
        } catch (error) {
          // Embedded previews may exceed private-storage quotas. Authored
          // decisions and lineage matter more than regenerable thumbnails.
          payload.results = payload.results.map(item =>
            Object.assign({}, item, { thumbnail: null }));
          payload.variations = payload.variations.map(item =>
            Object.assign({}, item, { thumbnail: null }));
          payload.history.forEach(record => {
            record.results = (record.results || []).map(item => ({ ...item, thumbnail: null }));
            record.variations = (record.variations || []).map(item => ({ ...item, thumbnail: null }));
          });
          try {
            storage.setItem(
              CANDIDATE_WORKSPACE_STORE, JSON.stringify(payload));
            state.candidateStorageFailed = false;
            renderHistory();
            return true;
          } catch (fallbackError) {
            state.candidateStorageFailed = true;
            renderHistory();
            return false;
          }
        }
      }

      function restore() {
        try {
          const saved = JSON.parse(
            storage.getItem(CANDIDATE_WORKSPACE_STORE) || '{}');
          state.candidateWorlds = named(Array.isArray(saved.results)
            ? saved.results : [], index => `World ${String.fromCharCode(65 + (index % 26))}`);
          state.searchResult = saved.searchResult || null;
          state.createCandidateBrief = typeof saved.submittedBrief === 'string' ? saved.submittedBrief : '';
          state.candidateSearchHistory = (Array.isArray(saved.history) ? saved.history : [])
            .filter(row => row && typeof row.id === 'string' && Array.isArray(row.results))
            .slice(-SEARCH_HISTORY_LIMIT);
          state.candidateSearchSerial = Math.max(Number(saved.searchSerial) || 0,
            ...state.candidateSearchHistory.map(row => Number(row.id) || 0));
          state.candidateSearchId = state.candidateSearchHistory.some(row => row.id === saved.searchId)
            ? saved.searchId : '';
          // Named on from the twelve, as candidate-results.js names the 24 more.
          state.candidateVariations = named(Array.isArray(saved.variations)
            ? saved.variations : [], index => {
            const at = state.candidateWorlds.length + index;
            return at < 26 ? `World ${String.fromCharCode(65 + at)}` : `World ${at + 1}`;
          });
          state.variationResult = saved.variationResult || null;
          state.candidateVariationParent = Number.isFinite(Number(saved.variationParent))
            && saved.variationParent !== null ? Number(saved.variationParent) : null;
          state.candidateView = saved.view === 'variations'
            && state.candidateVariations.length ? 'variations' : 'matches';
          const seeds = new Set([...state.candidateWorlds, ...state.candidateVariations]
            .map(item => candidateKey(item)));
          state.candidateSelected = saved.selected !== null && saved.selected !== undefined
            && seeds.has(Number(saved.selected)) ? Number(saved.selected) : null;
          state.candidateCuration = saved.curation
            && typeof saved.curation === 'object' ? saved.curation : {};
          state.compareSeeds = new Set(
            (Array.isArray(saved.compareSeeds) ? saved.compareSeeds : [])
              .map(Number).filter(Number.isFinite).slice(0, 6));
          state.candidateFilter = supported(saved.filter, FILTERS, 'all');
          state.candidateSort = supported(saved.sort, SORTS, 'score');
          state.candidateTasteInfluence = supported(
            saved.tasteInfluence, TASTE_INFLUENCES, 'balanced');
          state.candidateVariationOptions = saved.variationSettings && typeof saved.variationSettings==='object'
            ? saved.variationSettings : null;
          state.candidateVariationSetups=Setups.clean(saved.variationSetups);
          state.candidateVariationSetupSelected=state.candidateVariationSetups.some(row=>row.id===saved.variationSetupSelected)?saved.variationSetupSelected:'';
          state.candidateVariationSetupDraft=typeof saved.variationSetupDraft==='string'?saved.variationSetupDraft.slice(0,120):'';
          state.candidateVariationSetupUndo=Setups.undoRecord(saved.variationSetupUndo);
          state.candidateVariationLoadUndo=Setups.draftControls(saved.variationLoadUndo);
          state.candidateVariationLoadParts=Setups.loadParts(saved.variationLoadParts);
          state.candidateSetupImportDetails=saved.variationSetupImportDetails===true;
          state.candidateSearchOptions = saved.searchSettings && typeof saved.searchSettings==='object'
            ? saved.searchSettings : null;
          // Old workspaces predate structural snapshots. Rebuild only that
          // derived example, without touching notes or rejection reasons.
          state.candidateWorlds.forEach(candidate => {
            const decision = state.candidateCuration[
              String(candidateKey(candidate))];
            if (decision && !decision.example && candidate.metrics) {
              decision.example = tasteExample(candidate);
            }
          });
        } catch (error) {
          state.candidateWorlds = [];
          state.candidateVariations = [];
          state.variationResult = null;
          state.candidateVariationParent = null;
          state.candidateView = 'matches';
          state.candidateSelected = null;
          state.searchResult = null;
          state.createCandidateBrief = '';
          state.candidateSearchHistory = [];
          state.candidateSearchId = '';
          state.candidateSearchSerial = 0;
          state.candidateCuration = {};
          state.compareSeeds = new Set();
          state.candidateFilter = 'all';
          state.candidateSort = 'score';
          state.candidateTasteInfluence = 'balanced';
          try {
            storage.removeItem(CANDIDATE_WORKSPACE_STORE);
          } catch (removeError) { /* in-memory defaults remain usable */ }
        }
        const filter = doc.getElementById?.('candidate-filter');
        const sort = doc.getElementById?.('candidate-sort');
        const taste = doc.getElementById?.('candidate-taste-influence');
        if (filter) filter.value = state.candidateFilter;
        if (sort) sort.value = state.candidateSort;
        if (taste) taste.value = state.candidateTasteInfluence;
        if (state.candidateSearchOptions) {
          SeedControls.restore(doc,state.candidateSearchOptions.seed_source);
          for (const [id,key] of [['candidate-result-count','count'],['candidate-search-depth','depth'],['brief-budget','depth'],['candidate-search-diversity','diversity']]) {
            const control = doc.getElementById?.(id);
            if (control && state.candidateSearchOptions[key]!=null) control.value=String(state.candidateSearchOptions[key]);
          }
        }
        SeedControls.sync(doc,{busy:state.isScanning,last:state.searchResult});
        const variation = state.candidateVariationOptions;
        Sampling.restore(doc,variation?.sampling_inputs || {});
        Design.restoreControls(doc,variation);
        Sampling.sync(doc,state.isScanning);
        Design.sync(doc,state.isScanning);
        if (compareCount) compareCount.textContent = state.compareSeeds.size;
        const summary = doc.getElementById?.('candidate-search-summary');
        if (summary && state.searchResult) {
          summary.textContent = searchSummary(state.searchResult);
        }
        renderTaste();
        checkpoint();
        renderHistory();
        return state.candidateWorlds;
      }

      function onFilter(event) {
        state.candidateFilter = supported(event.target.value, FILTERS, 'all');
        save();
        renderCandidates(state.candidateWorlds);
        closeCompactPanel('candidate-view-options');
      }

      function onSort(event) {
        state.candidateSort = supported(event.target.value, SORTS, 'score');
        save();
        renderCandidates(state.candidateWorlds);
        closeCompactPanel('candidate-view-options');
      }

      function onTaste(event) {
        state.candidateTasteInfluence = supported(
          event.target.value, TASTE_INFLUENCES, 'balanced');
        save();
        renderTaste();
        closeCompactPanel('candidate-view-options');
      }

      async function clearCuration() {
        const version = ++actionVersion;
        const confirmed = await requestConfirmation({
          title: 'Clear this shortlist?',
          description: 'Favourites, rejection reasons, notes and Compare '
            + 'selections for these candidates are all discarded. The '
            + 'candidates themselves stay.',
          confirmLabel: 'Clear shortlist',
        });
        if (!confirmed || !initialized || version !== actionVersion) return false;
        state.candidateCuration = {};
        state.compareSeeds.clear();
        save();
        if (compareCount) compareCount.textContent = '0';
        renderCandidates(state.candidateWorlds);
        renderComparison();
        renderTaste();
        return true;
      }

      function init() {
        if (initialized) return controller;
        if (!doc.getElementById?.('candidate-filter')) return controller;
        initialized = true;
        listen(doc.getElementById?.('candidate-filter'), 'change', onFilter);
        listen(doc.getElementById?.('candidate-sort'), 'change', onSort);
        listen(doc.getElementById?.('candidate-taste-influence'), 'change',
          onTaste);
        listen(doc.getElementById?.('btn-clear-curation'), 'click',
          clearCuration);
        listen(doc.getElementById?.('candidate-search-history'), 'change', event => restoreSearch(event.target.value));
        listen(doc.getElementById?.('btn-candidate-search-previous'), 'click', () => adjacentSearch(-1));
        listen(doc.getElementById?.('btn-candidate-search-next'), 'click', () => adjacentSearch(1));
        renderHistory();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        actionVersion += 1;
        while (listeners.length) {
          const listener = listeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        save,
        restore,
        checkpoint,
        beginSearch,
        restoreSearch,
        renderHistory,
        searchSummary,
        tasteExample,
        tasteProfile,
        renderTaste,
        clearCuration,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
