/*
 * CartoVox first-run and generation-action policy.
 *
 * This stays free of DOM access so the first-run route, Create composer,
 * candidate cards, checklist and tests share one state model. The measured,
 * machine-local estimate remains server-owned; these sentences only
 * distinguish the cheap committed-world loop from the publication batch.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateWorkflow = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const SKIPPED = 'skipped';

  function initialRouteState() {
    return {
      catalog: null,
      stage: 'path',
      path: null,
      purpose: null,
      surfaceMode: 'loading',
      resolved: null,
    };
  }

  function chooseRoute(state = {}, choice = '') {
    if (state.stage !== 'purpose') {
      return {
        state: { path: String(choice), purpose: null, stage: 'purpose' },
        resolve: false,
      };
    }
    return {
      state: { path: state.path || null, purpose: String(choice), stage: 'purpose' },
      resolve: true,
    };
  }

  function backRoute(state = {}) {
    return { path: state.path || null, purpose: null, stage: 'path' };
  }

  function changeRoute(state = {}) {
    return { path: state.path || null, purpose: null, stage: 'path' };
  }

  function skipRoute() {
    return { path: 'generate', purpose: SKIPPED, stage: 'path' };
  }

  function restoreRoute(saved) {
    if (!saved?.path) {
      return { action: 'ask', state: { path: null, purpose: null, stage: 'path' } };
    }
    const state = {
      path: String(saved.path),
      purpose: saved.purpose == null ? null : String(saved.purpose),
      stage: 'path',
    };
    return {
      action: state.purpose === SKIPPED ? 'skip' : 'resolve',
      state,
    };
  }

  function questionModel(state = {}, catalog = {}) {
    const askingPurpose = state.stage === 'purpose';
    // The way in is already answered when the purpose is asked (often by a
    // Library start card), so the question says which one it is setting up.
    const path = (catalog.paths || []).find(row => row.id === state.path);
    return {
      rows: (askingPurpose ? catalog.purposes : catalog.paths) || [],
      /* The purpose question is named "Build output" wherever it appears:
         it decides what a build produces. It is not Tools shown (how much
         of CartoVox is on screen) nor Panel arrangement (which panels are
         prominent); both of those live in Layout. */
      eyebrow: askingPurpose ? 'Build output' : 'Start a world',
      question: askingPurpose
        ? 'What is this world for?'
        : 'How do you want to begin?',
      note: askingPurpose
        ? (path?.name ? `${path.name}. ` : '')
          + 'This sets what the build produces and puts the tools that suit it '
          + 'within reach. It does not hide anything: how much of CartoVox '
          + 'is shown is Tools shown, in Layout. '
          + (catalog.note || '')
        : 'Four ways in, and each builds your world differently.',
      backVisible: askingPurpose,
    };
  }

  function surfaceModel(mode, resolved = null) {
    const resolvedSurface = resolved?.create_surface || {};
    // Asking is no longer a screen of its own: the two questions sit as a
    // band above the brief, which stays live beneath them with its manual
    // defaults, so the first screen is the whole desk rather than an empty
    // sheet with four plates on it. Choosing an answer still resolves the
    // route and re-lays the surface.
    const flags = mode === 'manual' || mode === 'asking' ? {
      show_generation_toolbar: true,
      show_candidate_search: true,
      show_checklist: true,
      show_nation_brief: true,
      show_domestication_intent: false,
    } : resolvedSurface;
    const asking = mode === 'asking';
    const loading = mode === 'loading';
    const resolvedMode = mode === 'resolved';
    const nationBriefVisible = mode === 'manual'
      || Boolean(flags.show_nation_brief);
    const domesticationVisible = resolvedMode
      && Boolean(flags.show_domestication_intent);
    return {
      mode,
      resolved: resolvedMode ? resolved : null,
      pathId: resolved?.path?.id || '',
      purposeId: resolved?.purpose?.id || '',
      flags: {
        show_generation_toolbar: Boolean(flags.show_generation_toolbar),
        show_candidate_search: Boolean(flags.show_candidate_search),
        show_checklist: Boolean(flags.show_checklist),
        show_nation_brief: Boolean(flags.show_nation_brief),
        show_domestication_intent: Boolean(flags.show_domestication_intent),
      },
      asking,
      loading,
      unavailable: {
        start: !asking,
        route: asking || loading,
        checklist: asking || loading || !flags.show_checklist,
        workspace: loading || !flags.show_generation_toolbar,
        foundry: loading || !flags.show_candidate_search,
      },
      nationBrief: {
        visible: nationBriefVisible,
        surfaced: resolvedMode && Boolean(flags.show_nation_brief),
      },
      domestication: {
        visible: domesticationVisible,
        clear: mode === 'manual' || (resolvedMode && !domesticationVisible),
      },
    };
  }

  /* The Atlas Edition's paper, as the consequence line names it. */
  const EDITION_PAPERS = Object.freeze({ a4: 'A4', a3: 'A3', letter: 'Letter' });

  function actionModel(options = {}) {
    const atlas = Boolean(options.atlas);
    const tier = ['sketch', 'quick', 'full'].includes(options.tier)
      ? options.tier : 'full';
    if (atlas) {
      const paper = EDITION_PAPERS[options.edition] || '';
      return {
        id: 'publication-atlas',
        label: 'Generate publication atlas',
        settingsLabel: 'Generate publication atlas with these',
        consequence: paper
          ? `Saved world + selected illustrated plates + bound ${paper} atlas`
          : 'Saved world + selected illustrated plates',
        note: 'Builds and saves the world, then draws the plates you picked. '
          + 'The plates alone often take 20–25+ minutes on a fast Apple '
          + 'Silicon Mac and 50–55 minutes on a fast Windows PC.'
          + (paper ? ` Once the last plate is drawn they are bound into `
            + `${paper === 'Letter' ? 'a' : 'an'} ${paper} book in the world's exports folder, which takes `
            + 'seconds, not minutes; a run stopped early binds it when the '
            + 'remaining plates are finished.' : ''),
      };
    }
    if (tier === 'sketch') {
      return {
        id: 'sketch-world',
        label: 'Create Sketch world',
        settingsLabel: 'Create Sketch world with these',
        consequence: 'Saved quarter-resolution world · add illustrated plates later',
        note: 'Builds and saves a small 360 × 180 world with no illustrated '
          + 'plates. Our test run took 30.5 seconds on a fast Apple Silicon '
          + 'Mac; yours may differ. Every stage runs, so it is a real world: '
          + 'rebuild it as Quick or Full later and that becomes a project of '
          + 'its own.',
      };
    }
    if (tier === 'quick') {
      return {
        id: 'quick-world',
        label: 'Create Quick world',
        settingsLabel: 'Create Quick world with these',
        consequence: 'Saved half-resolution world · add illustrated plates later',
        note: 'Builds and saves a 720 × 360 or larger world with no '
          + 'illustrated plates. Our test run took about 1½ minutes on a fast '
          + 'Apple Silicon Mac; yours may differ. You can draw the illustrated '
          + 'plates later from the saved world.',
      };
    }
    return {
      id: 'full-world',
      label: 'Create full-resolution world',
      settingsLabel: 'Create full-resolution world with these',
      consequence: 'Saved full-resolution world · add illustrated plates later',
      note: 'Builds and saves a 1440 × 720 or larger world with no '
        + 'illustrated plates. Our test run took about 6½ minutes on a fast '
        + 'Apple Silicon Mac; yours may differ. You can draw the illustrated '
        + 'atlas later from the saved world.',
    };
  }

  function seedValue(raw) {
    const text = String(raw ?? '').trim();
    if (!/^\d+$/.test(text)) return null;
    const seed = Number(text);
    return Number.isSafeInteger(seed) && seed >= 0 && seed <= 2147483647
      ? seed : null;
  }

  function defaultsForPurpose(options = {}) {
    const atlas = Boolean(options.atlas);
    return { atlas, tier: atlas ? 'full' : 'quick' };
  }

  function resolvedControls(resolved = {}, options = {}) {
    const atlas = Boolean(resolved.atlas);
    const fallback = defaultsForPurpose({ atlas });
    return {
      atlas,
      tier: options.silent ? null
        : ['sketch', 'quick', 'full'].includes(resolved.tier)
          ? resolved.tier : fallback.tier,
    };
  }

  return {
    SKIPPED,
    initialRouteState,
    chooseRoute,
    backRoute,
    changeRoute,
    skipRoute,
    restoreRoute,
    questionModel,
    surfaceModel,
    actionModel,
    seedValue,
    defaultsForPurpose,
    resolvedControls,
  };
}));
