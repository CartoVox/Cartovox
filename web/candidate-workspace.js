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
    const Variations = typeof module !== 'undefined' && module.exports
      ? require('./candidate-variations.js') : globalThis.AtlasCandidateVariations;
    const FILTERS = new Set(['all', 'favorites', 'kept', 'rejected']);
    const SORTS = new Set(['score', 'diversity', 'land', 'seed']);
    const TASTE_INFLUENCES = new Set(['off', 'gentle', 'balanced', 'strong']);
    const SEARCH_HISTORY_LIMIT = 10;

    const { candidateKey } = typeof module !== 'undefined' && module.exports
      ? require('./create-workflow.js') : globalThis.AtlasCreateWorkflow;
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
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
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
        if (!doc.defaultView?.matchMedia?.('(max-height: 800px)')?.matches) return;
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
            // In the reader's language: the list read "Search 1 · Thorough ·
            // 12 worlds" in every language.
            const depth = { 24: 'Quick', 36: 'Thorough', 72: 'Deep', 120: 'Extended', 256: 'Exhaustive',
              512: 'Maximum' }[row.searchResult?.budget];
            // The brief is not in the label: a select cannot wrap, so a
            // long one was cut off mid-word. It is said in full below.
            const label = [t('Search {id}', { id: row.id }), row.kind === 'variations'
              ? t('{count} variations', { count: count || 0 })
              : [depth ? t(depth) : '', t('{count} worlds', { count: count || 0 })].filter(Boolean).join(' · ')]
              .filter(Boolean).join(' · ');
            const brief = String(row.searchResult?.brief?.thesis || '').trim();
            return `<option value="${escapeHtml(row.id)}"${brief ? ` title="${escapeHtml(brief)}"` : ''}>${escapeHtml(label)}</option>`;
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
        // The shown search's description, whole and wrapping.
        const described = doc.getElementById?.('candidate-history-brief');
        if (described) {
          const brief = String(records[index]?.searchResult?.brief?.thesis || '').trim();
          const text = brief ? t('Search {id} looked for “{brief}”', { id: records[index].id, brief }) : '';
          if (described.textContent !== text) described.textContent = text;
          described.hidden = !text;
        }
        const count = doc.getElementById?.('candidate-history-count');
        if (count) count.textContent = records.length ? `(${records.length})` : '';
        const panel = doc.getElementById?.('candidate-history-panel');
        if (panel && state.candidateStorageFailed) panel.open = true;
        const note = doc.getElementById?.('candidate-history-status');
        if (note) {
          const text = state.candidateStorageFailed
            ? t('Recent searches are available for this session, but could not be saved in this browser.')
            : records.length === 1
              ? t('Search {id} · 1 recent search saved in this browser (up to {limit}).', { id: state.candidateSearchId, limit: SEARCH_HISTORY_LIMIT })
              : records.length
                ? t('Search {id} · {count} recent searches saved in this browser (up to {limit}).', {
                  id: state.candidateSearchId, count: records.length, limit: SEARCH_HISTORY_LIMIT })
                : t('Your recent searches will be kept here.');
          if (note.textContent !== text) note.textContent = text;
          note.classList?.toggle?.('is-warning', Boolean(state.candidateStorageFailed));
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
        const pending = !unapplied ? '' : unapplied === 1 ? ` · ${t('1 suggestion not applied')}`
          : ` · ${t('{count} suggestions not applied', { count: unapplied })}`;
        if (['queued', 'running', 'failed', 'cancelled'].includes(result?.status)) {
          const progress = { done: Number(result.completed) || 0, budget: Number(result.budget) || 0 };
          const tried = result.variation_kind === 'neighbour'
            ? t('{done} of {budget} settings checked', progress) : t('{done} of {budget} seeds checked', progress);
          return `${state.isScanning ? t('Search continuing') : t('Partial shortlist')} · ${tried} · ${
            t('{count} passed required checks', { count: Number(result.pass_count) || 0 })}${pending}`;
        }
        const checked = Math.max(0, Number(result?.budget) || 0);
        const passed = Math.max(0, Number(result?.pass_count) || 0);
        const shown = Array.isArray(result?.results)
          ? result.results.length
          : Math.max(0, Number(result?.result_count)
            || state.candidateWorlds?.length || 0);
        const text = t('{passed} of {checked} passed required checks', { passed, checked });
        const misses = Math.max(0, shown - passed);
        const near = misses === 1 ? t('1 near miss') : t('{count} near misses', { count: misses });
        return (misses ? `${text} · ${near}` : text) + pending;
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
        target.textContent = profile.liked.length === 1
          ? t('Steering by 1 favourite · {rejected} rejected', { rejected: profile.rejected.length })
          : t('Steering by {count} favourites · {rejected} rejected', {
            count: profile.liked.length, rejected: profile.rejected.length });
      }

      function save() {
        checkpoint();
        const payload = {
          results: state.candidateWorlds || [],
          searchResult: state.searchResult ? { ...searchRecord(state.searchResult),
            result_count: state.candidateWorlds?.length || 0 } : null,
          submittedBrief: state.createCandidateBrief || '',
          shapes: state.candidateShapes || [],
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
          // The last variation choices, checked again when read back.
          variationSettings: Variations.clean(state.candidateVariationOptions),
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
          state.candidateShapes = Array.isArray(saved.shapes)
            ? saved.shapes.filter(row => typeof row?.key === 'string' && Array.isArray(row.draft?.operations)) : [];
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
          // The panel restores its controls from these once the studio's
          // list of dimensions has loaded (candidate-variations.js).
          state.candidateVariationOptions = Variations.clean(saved.variationSettings);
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
