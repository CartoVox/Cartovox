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

      function searchSummary(result) {
        const checked = Math.max(0, Number(result?.budget) || 0);
        const passed = Math.max(0, Number(result?.pass_count) || 0);
        const shown = Array.isArray(result?.results)
          ? result.results.length
          : Math.max(0, Number(result?.result_count)
            || state.candidateWorlds?.length || 0);
        const checkedText = `${passed} of ${checked} seeds met your brief's requirements`;
        if (!shown) return checkedText;
        return shown === checked
          ? `${checkedText} · showing all ${shown}`
          : `${checkedText} · showing ${shown} best matches`;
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
        if (profile.influence === 'off') {
          target.innerHTML = '<strong>Taste guidance off.</strong> The next '
            + 'search is ranked by your brief alone, with a push for variety.';
          return;
        }
        if (!profile.liked.length && !profile.rejected.length) {
          target.innerHTML = '<strong>Taste guidance is ready.</strong> '
            + 'Favourite or reject worlds and the next search leans your way. '
            + 'Your notes and reasons stay private in this browser.';
          return;
        }
        target.innerHTML = `<strong>${escapeHtml(profile.influence)} guidance:`
          + `</strong> ${profile.liked.length} favourite${
            profile.liked.length === 1 ? '' : 's'} and ${
            profile.rejected.length} rejection${
            profile.rejected.length === 1 ? '' : 's'} will influence the next `
          + 'search. Your brief\'s requirements still decide what makes the list, '
          + 'and your notes stay in this browser.';
      }

      function save() {
        const payload = {
          results: state.candidateWorlds || [],
          searchResult: state.searchResult ? {
            brief: state.searchResult.brief,
            archetype: state.searchResult.archetype,
            search_seed: state.searchResult.search_seed,
            budget: state.searchResult.budget,
            pass_count: state.searchResult.pass_count,
            result_count: state.candidateWorlds?.length || 0,
            parent_seed: state.searchResult.parent_seed,
            messages: state.searchResult.messages,
          } : null,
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
          state.candidateWorlds = Array.isArray(saved.results)
            ? saved.results : [];
          state.searchResult = saved.searchResult || null;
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
