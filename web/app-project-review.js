/* Cross-workspace review handoffs keep each editor as the owner of decisions. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppProjectReview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create({state, services, actions}) {
    function composeProjectReviewDomain() {
      const sameWorld = worldId => {
        if (state.activeWorldId !== worldId) throw new Error(t('The active world changed. Reopen Project review.'));
      };
      async function openTarget(row, worldId) {
        sameWorld(worldId);
        if (row.source === 'continuity') {
          await services.workspaceAssets.ensure('manuscript'); sameWorld(worldId);
          const manuscript = services.manuscriptDomain;
          if (!await manuscript.load({force: true})) throw new Error(t('The book could not be opened. Your draft is still kept.'));
          sameWorld(worldId);
          const book = manuscript.view.manuscript.books.find(book => book.id === row.target.book);
          if (!book) throw new Error(t('This book is no longer available. Refresh reports.'));
          const chapter = row.target.chapter || book.chapters?.[0]?.file;
          if (!chapter) throw new Error(t('This book has no readable chapter. Open it in Manuscript to review its metadata.'));
          if (!await manuscript.openChapter(book.id, chapter)) throw new Error(t('The chapter could not be opened. Your draft is still kept.'));
          sameWorld(worldId);
          await actions.switchTab('manuscript'); sameWorld(worldId);
          if (Number.isInteger(row.target.scene)) manuscript.jumpToScene(row.target.scene);
          await manuscript.openReview(row.target);
          return;
        }
        await services.workspaceAssets.ensure('world'); sameWorld(worldId);
        if (row.source === 'plausibility') {
          await actions.switchTab('studio'); sameWorld(worldId);
          const response = await window.fetch(`/api/worlds/${encodeURIComponent(worldId)}/climate-plausibility`);
          const report = await response.json(); sameWorld(worldId);
          if (!response.ok) throw new Error(report.error || t('These climate checks could not be read.'));
          state.climatePlausibility = report;
          const finding = document.querySelector('.simulation-health, #world-dashboard');
          finding?.scrollIntoView?.({block: 'nearest'});
          return;
        }
        if (row.source === 'atlas') {
          await actions.switchTab('atlas'); sameWorld(worldId);
          await services.atlasPlateBrowserDomain.openReview(row.target, worldId);
          return;
        }
        // Never replace an inline answer form (including a failed save) just
        // because another finding was opened from the global desk.
        const answer = document.querySelector('.author-answer');
        if (answer) {
          const link = document.querySelector(`a[href="#atlas-question-edit-${encodeURIComponent(row.target.id)}"]`);
          if (row.source === 'questions' && link?.closest('.author-question-card')?.contains(answer)) {
            answer.scrollIntoView({block: 'nearest'}); answer.querySelector('textarea')?.focus(); return;
          }
          throw new Error(t('Finish or cancel the open author answer before opening another Compendium finding.'));
        }
        const response = await window.fetch(`/api/worlds/${encodeURIComponent(worldId)}`);
        const world = await response.json(); sameWorld(worldId);
        if (!response.ok) throw new Error(world.error || t('The current world could not be read.'));
        if (row.source === 'naming') {
          const response = await window.fetch(`/api/worlds/${encodeURIComponent(worldId)}/names`);
          const data = await response.json(); sameWorld(worldId);
          if (!response.ok || !data.registry?.records?.some(record => record.id === row.target.id)) throw new Error(t('This name is no longer in the registry. Refresh reports.'));
          world.summary = {...world.summary, name_registry: data.registry};
          delete world.name_registry_deferred;
          services.codexContentDomain.reviewName(worldId, row.target.id);
        } else if (!world.lore?.author_questions?.some(question => question.id === row.target.id)) {
          throw new Error(t('This question is no longer available. Refresh reports.'));
        }
        state.activeWorldData = world;
        // The editors' copy comes with the revision its saves must name.
        await services.loreEditorDomain.load(); sameWorld(worldId);
        state.codexSearchQuery = '';
        const search = document.getElementById('codex-search');
        if (search) search.value = '';
        await services.codexBrowserDomain.openView(row.source === 'naming' ? 'names' : 'questions');
        sameWorld(worldId);
        if (row.source === 'questions') services.codexContentDomain.openQuestionEditor(row.target.id);
        else {
          const card = document.querySelector('.name-review-selection');
          if (!card) throw new Error(t('The name could not be revealed. Refresh reports.'));
          card.tabIndex = -1; card.scrollIntoView({block: 'nearest'}); card.focus();
        }
      }
      return window.AtlasProjectReview.create({
        document, state, fetch: (...args) => window.fetch(...args),
        escapeHtml: actions.escapeHtml, model: window.AtlasProjectReviewModel,
        flush: () => services.manuscriptDomain.flush(), openTarget,
      });
    }
    return {composeProjectReviewDomain};
  }
  return {create};
}));
