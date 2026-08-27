/*
 * Atlas Studio generation-action policy.
 *
 * This stays free of DOM access so the Create composer, candidate cards,
 * checklist and tests all use the same words for the same run shape.  The
 * measured, machine-local estimate remains server-owned; these sentences only
 * distinguish the cheap committed-world loop from the publication batch.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateWorkflow = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function actionModel(options = {}) {
    const atlas = Boolean(options.atlas);
    const quick = Boolean(options.quick);
    if (atlas) {
      return {
        id: 'publication-atlas',
        label: 'Generate publication atlas',
        settingsLabel: 'Generate publication atlas with these',
        note: 'Batch operation: build the saved world, then draw the selected '
          + 'publication sheets. Plates commonly take 20–25+ minutes on '
          + 'high-end Apple Silicon and 50–55 minutes on high-end Windows.',
      };
    }
    if (quick) {
      return {
        id: 'quick-world',
        label: 'Create Quick world',
        settingsLabel: 'Create Quick world with these',
        note: 'Commits a 720 × 360-or-larger simulation without illustrated '
          + 'plates. The measured reference run finished in 63 seconds on a '
          + 'fast Apple Silicon Mac; this machine may differ. Publication '
          + 'plates can be created later from the saved world.',
      };
    }
    return {
      id: 'full-world',
      label: 'Create full-resolution world',
      settingsLabel: 'Create full-resolution world with these',
      note: 'Commits a 1440 × 720-or-larger simulation without illustrated '
        + 'plates. It is slower than Quick, but still leaves the publication '
        + 'atlas as a later saved-world action.',
    };
  }

  function defaultsForPurpose(options = {}) {
    const atlas = Boolean(options.atlas);
    return { atlas, quick: !atlas };
  }

  return { actionModel, defaultsForPurpose };
}));
