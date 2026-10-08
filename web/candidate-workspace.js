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
    const FILTERS = new Set(['all', 'favorites', 'kept', 'rejected']);
    const SORTS = new Set(['score', 'diversity', 'land', 'seed']);
    const TASTE_INFLUENCES = new Set(['off', 'gentle', 'balanced', 'strong']);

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
      const escapeHtml = context.escapeHtml || (value => String(value));
      const requestConfirmation = context.requestConfirmation ||
        (async () => false);
      const renderCandidates = context.renderCandidates || (() => {});
      const renderComparison = context.renderComparison || (() => {});
      const listeners = [];
      let initialized = false;
      let actionVersion = 0;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      /* How many seeds met the brief, out of how many were tried. When fewer
         passed than the grid holds, the rest are near misses and say so. */
      function searchSummary(result) {
        const unapplied = Number(result?.search_contract?.unapplied_cue_count) || 0;
        const pending = unapplied ? ` · ${unapplied} suggestion${unapplied === 1 ? '' : 's'} not applied` : '';
        if (['queued', 'running', 'failed', 'cancelled'].includes(result?.status)) {
          return `${state.isScanning ? 'Search continuing' : 'Partial shortlist'} · ${
            Number(result.completed) || 0} of ${Number(result.budget) || 0} seeds checked · ${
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
        return { seed: Number(candidate.seed), metrics: candidate.metrics };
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
        const payload = {
          results: state.candidateWorlds || [],
          searchResult: state.searchResult ? {
            brief: state.searchResult.brief,
            archetype: state.searchResult.archetype,
            search_seed: state.searchResult.search_seed,
            search_contract: state.searchResult.search_contract,
            budget: state.searchResult.budget,
            pass_count: state.searchResult.pass_count,
            result_count: state.candidateWorlds?.length || 0,
            parent_seed: state.searchResult.parent_seed,
            messages: state.searchResult.messages,
            status: state.searchResult.status,
            completed: state.searchResult.completed,
          } : null,
          // The 24 variations of one world, which world, and which set the
          // grid shows; the chosen world, so a reload lands on it again.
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
        };
        try {
          storage.setItem(CANDIDATE_WORKSPACE_STORE, JSON.stringify(payload));
          return true;
        } catch (error) {
          // Embedded previews may exceed private-storage quotas. Authored
          // decisions and lineage matter more than regenerable thumbnails.
          payload.results = payload.results.map(item =>
            Object.assign({}, item, { thumbnail: null }));
          payload.variations = payload.variations.map(item =>
            Object.assign({}, item, { thumbnail: null }));
          try {
            storage.setItem(
              CANDIDATE_WORKSPACE_STORE, JSON.stringify(payload));
            return true;
          } catch (fallbackError) {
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
          state.candidateVariations = named(Array.isArray(saved.variations)
            ? saved.variations : [], index => `Variation ${index + 1}`);
          state.variationResult = saved.variationResult || null;
          state.candidateVariationParent = Number.isFinite(Number(saved.variationParent))
            && saved.variationParent !== null ? Number(saved.variationParent) : null;
          state.candidateView = saved.view === 'variations'
            && state.candidateVariations.length ? 'variations' : 'matches';
          const seeds = new Set([...state.candidateWorlds, ...state.candidateVariations]
            .map(item => Number(item.seed)));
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
          // Old workspaces predate structural snapshots. Rebuild only that
          // derived example, without touching notes or rejection reasons.
          state.candidateWorlds.forEach(candidate => {
            const decision = state.candidateCuration[
              String(Number(candidate.seed))];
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
        if (compareCount) compareCount.textContent = state.compareSeeds.size;
        const summary = doc.getElementById?.('candidate-search-summary');
        if (summary && state.searchResult) {
          summary.textContent = searchSummary(state.searchResult);
        }
        renderTaste();
        return state.candidateWorlds;
      }

      function onFilter(event) {
        state.candidateFilter = supported(event.target.value, FILTERS, 'all');
        save();
        renderCandidates(state.candidateWorlds);
      }

      function onSort(event) {
        state.candidateSort = supported(event.target.value, SORTS, 'score');
        save();
        renderCandidates(state.candidateWorlds);
      }

      function onTaste(event) {
        state.candidateTasteInfluence = supported(
          event.target.value, TASTE_INFLUENCES, 'balanced');
        save();
        renderTaste();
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
