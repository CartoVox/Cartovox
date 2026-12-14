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
  // The route's questions and the build action in the reader's language
  // (web/interface-language.js); English where no catalog is loaded.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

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

  /* A region and a disc build from their own sheets, which no purpose
     changes, so choosing one is the whole answer: asking "What is this world
     for?" there was a question with no effect, asked over the whole-world
     brief that the region does not use. */
  const PURPOSELESS_PATHS = Object.freeze(['region', 'disc']);
  const DEFAULT_PURPOSE = 'campaign';

  function chooseRoute(state = {}, choice = '', options = {}) {
    if (state.stage !== 'purpose' && PURPOSELESS_PATHS.includes(String(choice))) {
      const kept = options.purpose && options.purpose !== SKIPPED ? String(options.purpose) : '';
      return {
        state: { path: String(choice), purpose: kept || DEFAULT_PURPOSE, stage: 'purpose' },
        resolve: true,
      };
    }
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
      eyebrow: askingPurpose ? t('Build output') : t('Start a world'),
      question: askingPurpose
        ? t('What is this world for?')
        : t('How do you want to begin?'),
      // The catalog's path names are messages too (world/workflows.py).
      note: askingPurpose
        ? (path?.name ? `${t(path.name)}. ` : '')
          + t('Sets what a build makes; App settings › Tools shown sets what is shown.')
        : '',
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
    if (options.fit && !atlas) {
      return {
        id: 'fit-world',
        label: t('Create fit-to-memory world'),
        consequence: t('Saved fit-to-memory world · add illustrated plates later'),
        note: t('The finest globe grid whose measured peak fits the memory budget; the Run details name the grid and peak.'),
      };
    }
    if (atlas) {
      const paper = EDITION_PAPERS[options.edition] || '';
      return {
        id: 'publication-atlas',
        label: t('Generate publication atlas'),
        consequence: paper
          ? t('Saved world + selected illustrated plates + bound {paper} atlas', { paper })
          : t('Saved world + selected illustrated plates'),
        note: t('Saves the world, then draws the plates you picked. The complete set took about 14 min on an M5 Pro Mac.')
          + (paper ? ` ${paper === 'Letter' ? t('Then bound into a {paper} book in seconds.', { paper })
            : t('Then bound into an {paper} book in seconds.', { paper })}` : ''),
      };
    }
    if (tier === 'sketch') {
      return {
        id: 'sketch-world',
        label: t('Create Sketch world'),
        consequence: t('Saved quarter-resolution world · add illustrated plates later'),
        note: t('360 × 180 grid · about 15 seconds on an M5 Pro Mac · rebuild finer later.'),
      };
    }
    if (tier === 'quick') {
      return {
        id: 'quick-world',
        label: t('Create Quick world'),
        consequence: t('Saved half-resolution world · add illustrated plates later'),
        note: t('720 × 360 grid or finer · about 30 seconds on an M5 Pro Mac · plates later.'),
      };
    }
    return {
      id: 'full-world',
      label: t('Create full-resolution world'),
      consequence: t('Saved full-resolution world · add illustrated plates later'),
      note: t('1440 × 720 grid or finer · about 80 seconds on an M5 Pro Mac · plates later.'),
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

  // Cards and saved searches already carry the source fields. Project them
  // on demand so progressive polls and local history need no second copy.
  const candidateKey = card => Number(card?.choice_id ?? card?.seed);

  function candidateSource(card) {
    if (!card) return null;
    // An import's inputs_hash also covers its prepared foundation.
    return {
      seed: Number(card.seed),
      choice_id: candidateKey(card),
      preset: card.preset || 'balanced',
      search_seed: card.search_seed ?? null,
      parent_seed: card.parent_seed ?? null,
      inputs_hash: card.inputs_hash || null,
      ...(card.variation_kind ? { variation_kind: card.variation_kind } : {}),
      ...(card.variation_overrides ? { variation_overrides: { ...card.variation_overrides } } : {}),
      ...(card.variation_sampling ? { variation_sampling: { ...card.variation_sampling } } : {}),
    };
  }

  function candidatePromise(card) {
    return { ...candidateSource(card), resolution: card.preview?.resolution || null,
      contract: card.contract || null };
  }

  /* What a world is built from, structurally. The candidate search, its
     progressive job, the 24 variations, every preview and the build all
     send exactly these four fields, made here, so a card is drawn from the
     inputs its build will be given (world/generation_inputs.py reads them).
     `overrides` are the author's Advanced changes alone. The planet is sent
     as itself and composed on the server under the brief's choices
     (world/composition.py); its settings used to ride here, after the
     brief, and silently beat the author's explicit choices. */
  function generationInputs(parts = {}) {
    const object = value => (value && typeof value === 'object' && !Array.isArray(value)
      ? value : null);
    const profile = parts.planetProfile;
    return {
      brief: object(parts.brief),
      overrides: { ...(object(parts.settingsOverrides) || {}) },
      planet_profile: typeof profile === 'string' && profile ? profile : null,
      tectonic_intent: object(parts.tectonicIntent),
    };
  }

  /* One set of inputs as text, the same whatever order its keys were set
     in: a search remembers it, and a card is stale once it differs. */
  function inputsSignature(inputs) {
    const canonical = value => {
      if (Array.isArray(value)) return value.map(canonical);
      if (value && typeof value === 'object') {
        return Object.fromEntries(Object.keys(value).sort()
          .map(key => [key, canonical(value[key])]));
      }
      return value;
    };
    try {
      return JSON.stringify(canonical(inputs ?? null));
    } catch (_error) {
      return '';
    }
  }

  return {
    SKIPPED,
    PURPOSELESS_PATHS,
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
    candidateKey,
    candidateSource,
    candidatePromise,
    generationInputs,
    inputsSignature,
  };
}));
