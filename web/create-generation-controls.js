/* CartoVox Create action policy, persisted options, and static controls. */
(function attachAtlasCreateGenerationControls(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateGenerationControls = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createGenerationControlsModule() {
    'use strict';

    const CREATE_GENERATION_OPTIONS_KEY = 'cartovox.generationOptions';
    const SeedControls=typeof module!=='undefined' && module.exports?require('./candidate-seeds.js'):globalThis.AtlasCandidateSeeds;
    const QUALITY_VALUES = Object.freeze(['draft', 'publication']);
    const TIER_VALUES = Object.freeze(['sketch', 'quick', 'full']);
    const LABEL_OUTPUT_VALUES = Object.freeze(['named', 'unlabelled', 'both']);
    const LABEL_PROFILE_VALUES = Object.freeze(['quiet', 'balanced', 'reference']);
    const LAKE_PROFILE_VALUES = Object.freeze(['scientific', 'balanced', 'major']);
    /* The Atlas Edition: a paper to bind the plates into once they are
       drawn (world/atlas_edition.py), or none. */
    const EDITION_VALUES = Object.freeze(['none', 'a4', 'a3', 'letter']);
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\|[a-z][a-z0-9-]*$/, '').replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    function create(context = {}) {
      const doc = context.document || {};
      const win=context.window || doc.defaultView || globalThis;
      const state = context.state || {};
      const elements = context.elements || {};
      const storage = context.storage;
      const workflow = context.workflow;
      const interactionState = context.interactionState;
      const request = context.fetch;
      const previewSeed = context.previewSeed || (() => {});
      const switchTab = context.switchTab || (() => {});
      const rollBatch = context.rollBatch || (() => {});
      const triggerFullGeneration = context.triggerFullGeneration || (() => {});
      const openExternal = context.openExternal || (() => {});
      let initialized = false;
      let restored = false;
      let cancelVersion = 0;
      const listeners = [];

      /* The three tier radios share a name, so they are read and written as
         one value rather than three independent controls. */
      function tierValue() {
        const chosen = doc.querySelector?.(
          'input[name="header-tier"]:checked');
        const value = chosen?.value;
        return TIER_VALUES.includes(value) ? value : 'full';
      }

      function setTier(value) {
        if (!TIER_VALUES.includes(value)) return;
        (doc.querySelectorAll?.('input[name="header-tier"]') || []).forEach(
          radio => { radio.checked = radio.value === value; });
      }

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      function editionValue() {
        const value = node('header-atlas-edition')?.value;
        return EDITION_VALUES.includes(value) ? value : 'none';
      }

      function shapedImport() {
        return state.terrainImportUpload?.shape_placement || null;
      }

      function makeAtlas() {
        return Boolean(node('header-atlas')?.checked) && !shapedImport();
      }

      function fitBudgetBytes() {
        const raw = node('header-fit-memory')?.value;
        if (raw === '' || raw === null || raw === undefined) return null;
        const gb = Number(raw);
        return Number.isFinite(gb) && gb >= 0 ? Math.round(gb * 1e9) : null;
      }

      function fitChosen() {
        return Boolean(state.createFitSelected) && !makeAtlas()
          && node('header-memory-profile')?.value !== 'low_memory';
      }

      function actionModel() {
        const atlas = makeAtlas();
        const tier = tierValue();
        const edition = editionValue();
        return workflow?.actionModel?.({ atlas, tier, edition, fit: fitChosen(),
          fit_budget_bytes: fitBudgetBytes() }) || {
          id: atlas ? 'publication-atlas' : fitChosen() ? 'fit-world' : `${tier}-world`,
          label: atlas ? 'Generate publication atlas'
            : fitChosen() ? 'Create fit-to-memory world'
              : tier === 'sketch' ? 'Create Sketch world'
                : tier === 'quick' ? 'Create Quick world'
                  : 'Create full-resolution world',
          note: '',
        };
      }

      function seedValue() {
        return workflow?.seedValue?.(elements.headerSeedInput?.value ?? '')
          ?? null;
      }

      /* Everything a search is drawn from, as one string: the brief as it
         was last collected, the planet's settings, the Advanced changes, the
         planet and the tectonic drawing (AtlasCreateWorkflow.generationInputs).
         A shortlist, a sharp map or a previewed seed made from other inputs
         is stale, so changing the planet or a setting stales it as surely as
         editing the brief. */
      function briefSignature() {
        const brief = state.activeBrief || {
          thesis: node('brief-thesis')?.value || '',
          must_have: node('brief-must-have')?.value || '',
          avoid: node('brief-avoid')?.value || '',
        };
        const inputs = context.generationInputs?.({ brief }) || { brief };
        if (workflow?.inputsSignature) return workflow.inputsSignature(inputs);
        try {
          return JSON.stringify(inputs);
        } catch (_error) {
          return '';
        }
      }

      /* The map an author imported or drew, as Create has to describe it: it
         outlives the run it was brought in for, and every later world built
         from this sheet stands on its coastline until it is removed. */
      function foundationMapModel() {
        const upload = state.terrainImportUpload;
        if (!upload) return null;
        const drawn = Boolean(upload.drawn);
        return {
          drawn,
          // A confirmation carried through a reading still on its way
          // (placement, a guide layer) stands while it is made.
          confirmed: Boolean(upload.interpretation?.confirmed || upload.confirm_pending),
          name: String(upload.name || (drawn ? 'Your drawing' : 'Imported map')),
          label: drawn ? 'drawn map' : 'imported map',
        };
      }

      /* On the Import/Draw path the map stands where the seed would: the
         world is built on its coastline until it is removed. */
      function renderFoundationMap(model) {
        const host = node('create-foundation-map');
        if (!host) return null;
        host.hidden = !model;
        const seedRow = node('create-world-seed');
        if (seedRow) seedRow.hidden = Boolean(model);
        if (!model) return null;
        const name = node('create-foundation-name');
        if (name) name.textContent = model.name;
        const status = node('create-foundation-state');
        if (status) {
          status.textContent = model.confirmed
            ? t('coastline confirmed') : t('coastline not confirmed');
        }
        host.classList?.toggle('needs-review', !model.confirmed);
        return model;
      }

      const BRIEF_LIMIT = 72;

      // The summary's words in the reader's language (web/interface-language.js).
      const say = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));

      /* How the main map was read, in the words the summary uses. */
      const MAP_KINDS = Object.freeze({
        'land-water': 'a coastline mask', 'transparent-mask': 'a coastline mask',
        'colour-map': 'a colour map', 'contour-map': 'a contour map',
        heightfield: 'a heightmap', 'hypsometric-map': 'a coloured relief map',
        'elevation-metres': 'elevations in metres',
      });
      const SUPPLIED_HEIGHTS = new Set(['heightfield', 'hypsometric-map', 'elevation-metres']);

      /* The Build sheet with a map attached: one account of what the world
         is built from. The map and its guide layers set the land; the land
         shape chosen in the brief still sets everything else's starting
         values, and the summary says which is which. */
      function importSummaryRows(geography) {
        const upload = state.terrainImportUpload;
        if (!upload) return [];
        const kind = upload.interpretation?.kind || upload.using_kind || '';
        const layers = upload.guide_layers || {};
        const supplied = Boolean(layers.height) || SUPPLIED_HEIGHTS.has(kind);
        const guides = [];
        if (layers.tectonic) {
          guides.push(say('Tectonic plate map, {count} plate regions, {moving} given a motion', {
            count: layers.tectonic.plate_count || 0,
            moving: context.platesGivenMotion?.() || 0 }));
        }
        if (layers.height) guides.push(say('Heightmap {file}', { file: layers.height.filename || '' }));
        if (layers.koppen) guides.push(say('Köppen map, {count} zones', { count: (layers.koppen.codes || []).length }));
        if (layers.biome) guides.push(say('Biome map {file}', { file: layers.biome.filename || '' }));
        if (layers.rivers) guides.push(say('Rivers and lakes {file}', { file: layers.rivers.filename || '' }));
        const planet = (state.settingsSchema || []).find(group => group.id === 'THE PLANET');
        const physical = (planet?.fields || []).filter(field =>
          state.settingsValues?.[field.name] !== undefined
          && String(state.settingsValues[field.name]) !== String(state.settingsBaseline?.[field.name]))
          .map(field => `${state.settingsHelp?.[field.name]?.label || field.name.replace(/_/g, ' ')} ${
            state.settingsValues[field.name]}${state.settingsHelp?.[field.name]?.unit
            ? ` ${state.settingsHelp[field.name].unit}` : ''}`);
        const later = [
          makeAtlas() ? '' : say('illustrated atlas plates'),
          node('header-city-maps') && !node('header-city-maps').checked ? say('city maps') : '',
        ].filter(Boolean);
        const shapeName = node('import-workshop')?.querySelector?.('[data-import-world-shape]')
          ?.selectedOptions?.[0]?.textContent;
        return [
          ...(shapedImport() && shapeName ? [['World shape', shapeName]] : []),
          ['Land shape', upload.drawn
            ? say('Your drawing, {name}', { name: upload.name || '' })
            : say('{name}, read as {kind}', { name: upload.name || '', kind: say(MAP_KINDS[kind] || 'a map') })],
          ['Relief', supplied ? say('From your heights, inside your coastline')
            : say('Generated by CartoVox inside your coastline')],
          ['Guide layers', guides.length ? guides.join(' · ') : say('None')],
          ['Starting values', say('{shape} still sets relief, climate and life; its land shape and its search checks are not used', { shape: geography })],
          ['Planet', [context.planetProfileName?.() || say('The default planet'), physical.length
            ? say('{count} values you set: {values}', { count: physical.length, values: physical.join(', ') })
            : say('no values changed')].filter(Boolean).join(' · ')],
          ['Saves', say('A new world, named when you build. Saved worlds are left as they are.')],
          ['Later', later.length ? say('Not made now: {items}', { items: later.join(', ') })
            : say('Nothing left for later')],
        ];
      }

      function renderImportSummary(foundation, geography) {
        const host = node('create-import-summary');
        if (!host) return;
        host.hidden = !foundation;
        if (!foundation) {
          if (host.innerHTML) host.innerHTML = '';
          return;
        }
        const markup = importSummaryRows(geography).map(([term, text]) =>
          `<div><dt data-i18n="${escape(term)}">${escape(say(term))}</dt><dd>${escape(text)}</dd></div>`).join('');
        if (host.innerHTML !== markup) host.innerHTML = markup;
      }

      /* The brief, in one line on the Build step: what was asked for and the
         shape it is asked of. The seed has its own place beside it, and the
         seed field on Choose says itself when it holds no seed. */
      function renderContract() {
        const host = node('create-contract-inputs');
        const foundation = foundationMapModel();
        renderFoundationMap(foundation);
        const seed = seedValue();
        const hint = node('create-seed-hint');
        if (hint) {
          hint.textContent = seed === null
            ? t('Enter a whole-number seed from 0 to 2,147,483,647') : '';
        }
        elements.headerSeedInput?.setAttribute?.(
          'aria-invalid', String(seed === null));
        if (!host) return '';
        // The world shape is two decisions; both are part of what is built.
        const geography = elements.headerPresetSelect?.selectedOptions?.[0]
          ?.textContent?.trim() || state.activePreset || t('World shape');
        renderImportSummary(foundation, geography);
        const planet = context.planetProfileName?.() || '';
        const thesis = (node('brief-thesis')?.value || '').replace(/\s+/g, ' ').trim();
        const must = (node('brief-must-have')?.value || '')
          .split(',').map(value => value.trim()).filter(Boolean).length;
        const avoid = (node('brief-avoid')?.value || '')
          .split(',').map(value => value.trim()).filter(Boolean).length;
        const prefer = (node('brief-prefer')?.value || '')
          .split(',').map(value => value.trim()).filter(Boolean).length;
        const overrides = Object.entries(state.settingsValues || {}).filter(
          ([name, value]) => state.settingsBaseline?.[name] !== undefined
            && String(value) !== String(state.settingsBaseline[name])).length;
        const clipped = thesis.length > BRIEF_LIMIT
          ? `${thesis.slice(0, BRIEF_LIMIT - 1).trimEnd()}…` : thesis;
        // With a map attached the land shape is the map's; the summary above
        // says what the recipe still sets.
        const parts = [clipped ? `“${clipped}”` : t('No brief yet'), foundation ? '' : geography]
          .filter(Boolean);
        if (planet) parts.push(planet);
        if (must || avoid || prefer) {
          parts.push([must === 1 ? t('1 must-have') : t('{count} must-haves', { count: must }),
            prefer ? t('{count} prefer', { count: prefer }) : '',
            t('{count} avoid', { count: avoid })].filter(Boolean).join(' · '));
        }
        if (overrides) {
          parts.push(overrides === 1 ? t('1 advanced change') : t('{count} advanced changes', { count: overrides }));
        }
        if (state.briefSaveFailed) parts.push(t('autosave unavailable'));
        host.textContent = parts.join(' · ');
        // The whole brief on hover when the line had to cut it.
        if (host.dataset) {
          if (clipped !== thesis) host.dataset.tip = thesis;
          else delete host.dataset.tip;
        }
        return host.textContent;
      }

      /* The route the author is on, as the routing controller publishes it.
         Import and Draw begin from the author's own map, not from a seed. */
      function routePath() {
        return node('tab-explorer')?.dataset?.createPath || '';
      }

      /* Create has several valid exits, but only one of them is the next
         step. Keep the brass treatment on that step instead of presenting
         Preview, Search and Generate as three simultaneous commitments.

         There are three paths to a saved world, and each stage belongs to
         exactly one of them, so the step line under the strip and the brass
         button are read from the same answer and cannot disagree:

           search  Describe -> Candidates -> Build
           seed    Build, opened directly to enter a known seed
           own     Import or draw a map -> Confirm it -> Build

         Previewing one seed used to be a stage of the search path, so the
         first brass button after the brief was "Preview this seed" and the
         search came second. That made one seed and many seeds look like two
         steps of the same thing. One seed is the shortcut now; the search is
         the main road. */
      function primaryActionModel() {
        const foundation = foundationMapModel();
        if (foundation && !foundation.confirmed) {
          return { stage: 'review-map', target: 'review-map', path: 'own' };
        }
        if (foundation?.confirmed) {
          return { stage: 'build-foundation', target: 'generate', path: 'own' };
        }
        if (['import', 'draw'].includes(routePath())) {
          return { stage: 'bring-map', target: null, path: 'own' };
        }

        const thesis = node('brief-thesis')?.value?.trim() || '';
        const seed = seedValue();
        const preset = elements.headerPresetSelect?.value
          || state.activePreset || 'balanced';
        const allCandidates = Array.isArray(state.candidateWorlds)
          ? state.candidateWorlds : [];
        const candidateBrief = state.createCandidateBrief;
        const candidates = candidateBrief
          && candidateBrief !== briefSignature() ? [] : allCandidates;
        const selectedCandidate = chosenCandidate();
        // A candidate in hand is the search path's last step, whichever
        // path the author came in by.
        if (selectedCandidate) {
          return { stage: 'build-candidate', target: 'generate', path: 'search' };
        }

        if (state.createSeedShortcut) {
          if (seed === null) return { stage: 'seed', target: null, path: 'seed' };
          const preview = state.createPreviewInput;
          if (preview && preview.seed === seed && preview.preset === preset
              && preview.brief === briefSignature()) {
            return { stage: 'seed-build', target: 'generate', path: 'seed' };
          }
          return { stage: 'seed-preview', target: 'preview', path: 'seed' };
        }

        if (!thesis) return { stage: 'brief', target: null, path: 'search' };
        if (candidates.length) {
          return { stage: 'choose-candidate', target: null, path: 'search' };
        }
        return { stage: 'search', target: 'search', path: 'search' };
      }

      /* Which step of its path a stage is, by the ids the step line uses. */
      const STAGE_STEPS = Object.freeze({
        brief: 'describe',
        search: 'candidates',
        'choose-candidate': 'candidates',
        'build-candidate': 'build',
        seed: 'build',
        'seed-preview': 'build',
        'seed-build': 'build',
        'bring-map': 'map',
        'review-map': 'review',
        'build-foundation': 'build',
      });
      const BUILD_STAGES = Object.freeze(
        ['build-candidate', 'seed-build', 'build-foundation']);

      /* The candidate the author chose on step 2, while the shortlist it
         came from still answers the brief. Choosing is explicit -- a click
         on a card -- so a seed typed on the "I have a seed" path or left by
         opening a saved world never counts as one. */
      function chosenSeed() {
        const selected = state.candidateSelected;
        // Structured geography alone is a valid search brief. Selection and
        // the submitted signature decide readiness, not optional prose.
        if (state.createSeedShortcut) return null;
        if (selected === null || selected === undefined) return null;
        const seed = Number(selected);
        if (!Number.isFinite(seed)) return null;
        const candidateBrief = state.createCandidateBrief;
        if (candidateBrief && candidateBrief !== briefSignature()) return null;
        const pool = [
          ...(Array.isArray(state.candidateWorlds) ? state.candidateWorlds : []),
          ...(Array.isArray(state.candidateVariations) ? state.candidateVariations : []),
        ];
        const chosen = pool.find(candidate => Number(candidate?.choice_id ?? candidate?.seed) === seed);
        return chosen ? Number(chosen.seed) : null;
      }

      function chosenCandidate() {
        return chosenSeed() !== null;
      }

      /* Build reads the seed field, and opening a saved world writes that
         world's seed into it. While a candidate is chosen the field follows
         the choice, so Build always generates the world being previewed. */
      function followChosenSeed() {
        const seed = chosenSeed();
        const input = elements.headerSeedInput;
        if (seed === null || !input || seedValue() === seed) return false;
        input.value = String(seed);
        state.activeSeed = seed;
        return true;
      }

      /* Which steps of the bar can be opened. Going back never loses
         anything, so a step stays reachable for as long as what it shows
         exists. Build also opens directly to enter a seed. Its seed field
         stays reachable while invalid. On the Import/Draw path the map's
         pages -- its coastline, where it sits on the planet, its guide
         layers and its details -- open once a map is attached, and the
         Candidates and Build once that coastline is confirmed. */
      const MAP_PAGES = Object.freeze(['review', 'placement', 'guides', 'details']);
      function reachableSteps(model = primaryActionModel()) {
        if (model.path === 'own') {
          const map = foundationMapModel();
          if (!map) return ['map'];
          const buildSteps = shapedImport() ? ['build'] : ['choices', 'build'];
          return ['map', ...MAP_PAGES, ...(map.confirmed ? buildSteps : [])];
        }
        // Candidates owns depth and search, including before the first run
        // and after the current settings stop matching an earlier set.
        return ['describe', 'candidates', 'build'];
      }

      function stepModel(model = primaryActionModel()) {
        return {
          path: model.path || 'search',
          step: STAGE_STEPS[model.stage] || 'describe',
          building: BUILD_STAGES.includes(model.stage),
          reachable: reachableSteps(model),
        };
      }

      /* The step bar: one list per path family in the markup (the known-seed
         path walks the search's own steps from Build). This publishes where
         the work is and which steps can be opened; create-workspace.js shows
         the stage and marks the step the author is on. */
      function renderSteps(model) {
        const steps = stepModel(model);
        const host = node('create-steps');
        if (!host) return steps;
        if (host.dataset) {
          host.dataset.createPath = steps.path;
          host.dataset.createStep = steps.step;
          host.dataset.createReachable = steps.reachable.join(' ');
        }
        const family = steps.path === 'own' ? 'own' : 'search';
        (host.querySelectorAll?.('[data-steps-for]') || []).forEach(list => {
          list.hidden = list.dataset.stepsFor !== family;
        });
        // The optional Guide layers step says how many it carries.
        const guides = node('create-step-guides')?.querySelector?.('[data-create-step-note]');
        if (guides) {
          const count = ['height', 'biome', 'koppen', 'tectonic'].filter(kind =>
            state.terrainImportUpload?.guides?.[kind]?.upload_id
            || state.terrainImportUpload?.guides?.[kind]?.data_url).length;
          const text = count ? t('{count} added', { count }) : t('optional');
          if (guides.textContent !== text) guides.textContent = text;
          guides.classList?.toggle('is-counted', Boolean(count));
        }
        return steps;
      }

      /* The World Library folder, shortened from the left so its last,
         telling folders stay on one line; the whole path is on hover. */
      function libraryLocation(limit = 34) {
        const full = String(state.createPreflight?.storage?.location || '');
        if (!full) return { text: t('Your World Library'), full: '' };
        if (full.length <= limit) return { text: full, full };
        const parts = full.split(/[\\/]/);
        let tail = parts.pop() || '';
        while (parts.length && tail.length + parts[parts.length - 1].length + 2 <= limit) {
          tail = `${parts.pop()}/${tail}`;
        }
        return { text: `…/${tail}`, full };
      }

      function selectedOutputs() {
        const action = actionModel();
        const consequence = action.consequence
          || t('A saved world you can rebuild exactly');
        if (!makeAtlas()) return consequence;
        // Each set of plates is its own message, so a language words the
        // list as it needs.
        const picked = ['header-atlas-world', 'header-atlas-continents', 'header-atlas-regions']
          .map(id => (node(id)?.checked ? '1' : '0')).join('');
        const sheetText = {
          100: t('World plates'), '010': t('Continent plates'), '001': t('Regional plates'),
          110: t('World and continent plates'), 101: t('World and regional plates'),
          '011': t('Continent and regional plates'), 111: t('World, continent and regional plates'),
        }[picked] || t('No plates picked');
        const lettering = {
          named: t('labelled|plates'), unlabelled: t('unlabelled|plates'),
          both: t('labelled and unlabelled|plates'),
        }[node('header-atlas-label-output')?.value || 'both'] || '';
        const paper = { a4: 'A4', a3: 'A3', letter: 'Letter' }[editionValue()];
        return [t('Saved world'), `${sheetText}${lettering ? `, ${lettering}` : ''}`,
          paper ? t('bound {paper} atlas', { paper }) : ''].filter(Boolean).join(' · ');
      }

      /* The Build sheet's head: the world it builds -- the candidate chosen
         on step 2 by name, the author's own seed, or their map -- and the
         seed shown beside the preview. */
      function buildLead(seed, foundation) {
        if (foundation) {
          const own = foundation.drawn ? t('Your drawing') : t('Your map');
          // A version chosen on the Candidates step is named beside it.
          const card = seed === null || seed === undefined ? '' : context.chosenImportName?.(seed);
          return card ? `${own} · ${card}` : own;
        }
        const chosen = chosenSeed();
        if (chosen !== null) return context.chosenName?.(chosen) || t('This world');
        return state.createSeedShortcut ? t('Your world') : t('This world');
      }

      /* What to make is one choice of four. The tier radios and the atlas
         switch remain the state everything else reads and saves; the choice
         is read from them and writes to them. */
      const MAKE_VALUES = Object.freeze(['sketch', 'quick', 'full', 'fit', 'atlas']);

      function makeValue() {
        if (makeAtlas()) return 'atlas';
        return fitChosen() ? 'fit' : tierValue();
      }

      function changed(control) {
        const EventClass = context.Event || globalThis.Event;
        if (!control?.dispatchEvent || typeof EventClass !== 'function') return;
        control.dispatchEvent(new EventClass('change', { bubbles: true }));
      }

      function chooseMake(value) {
        if (!MAKE_VALUES.includes(value) || (value === 'atlas' && shapedImport())) return makeValue();
        if (value === 'fit' && node('header-memory-profile')?.value === 'low_memory') {
          return makeValue();
        }
        const atlas = value === 'atlas';
        const fit = value === 'fit';
        // The atlas keeps the world detail already chosen for its plates;
        // coming to it from a world choice it starts at Full.
        const tier = atlas ? (makeValue() === 'atlas' ? tierValue() : 'full')
          : fit ? tierValue() : value;
        state.createFitSelected = fit;
        if (fit) {
          saveFitBudget();
        } else if (tierValue() !== tier) {
          setTier(tier);
          changed([...(doc.querySelectorAll?.('input[name="header-tier"]') || [])]
            .find(radio => radio.value === tier));
        }
        const toggle = node('header-atlas');
        if (toggle && toggle.checked !== atlas) {
          toggle.checked = atlas;
          changed(toggle);
        }
        // The controls' own listeners save and relabel on those events;
        // this holds without them too (a recipe sets values silently).
        savePreferences();
        syncAction();
        return makeValue();
      }

      function saveFitBudget() {
        const input = node('header-fit-memory');
        if (!input) return;
        const total = Number(state.createPreflight?.memory?.total_bytes || 0);
        const fromChoice = Number(state.createMakeChoices?.fit?.budget_bytes || 0);
        const available = Number(state.createPreflight?.memory?.available_bytes || 0);
        const chosen = fromChoice || available;
        if (!input.value && chosen > 0) {
          input.value = (Math.min(chosen, total || chosen) / 1e9).toFixed(1);
        }
        if (total > 0) input.max = (total / 1e9).toFixed(1);
        else input.removeAttribute?.('max');
      }

      function syncMake() {
        if (globalThis.matchMedia?.('(max-width: 899px)').matches
            && state.createFitSelected) state.createFitSelected = false;
        const value = makeValue();
        const shape = shapedImport();
        const lowMemory = node('header-memory-profile')?.value === 'low_memory';
        const fit = node('create-make-fit')?.closest?.('.create-make-option');
        if (fit) fit.hidden = lowMemory;
        if (lowMemory && state.createFitSelected) state.createFitSelected = false;
        const note = node('create-shape-output-note');
        if (note) note.hidden = !shape;
        (doc.querySelectorAll?.('input[name="create-make"]') || []).forEach(radio => {
          if (radio.value === 'atlas') radio.disabled = Boolean(shape);
          if (radio.value === 'fit') radio.disabled = lowMemory;
          radio.checked = radio.value === value;
          radio.closest?.('.create-make-option')?.classList?.toggle(
            'is-selected', radio.checked);
        });
        const budget = node('create-fit-memory');
        if (budget) {
          budget.hidden = value !== 'fit' || lowMemory;
          if (!budget.hidden) saveFitBudget();
        }
        // World detail and the plate options belong to the atlas; for a
        // world on its own the choice above already says all of it.
        const atlas = value === 'atlas';
        const tiers = node('header-tier-choice');
        if (tiers) tiers.hidden = !atlas;
        const plates = node('header-atlas-options');
        if (plates) plates.hidden = !atlas;
        return value;
      }

      /* Each choice's time and peak memory, from the same preflight the
         chosen run is quoted by (state.createMakeChoices, with the guide). */
      function renderMakeCosts() {
        const choices = state.createMakeChoices;
        (doc.querySelectorAll?.('[data-make-cost]') || []).forEach(cost => {
          const row = choices?.[cost.dataset?.makeCost];
          cost.textContent = timeText(row?.time_known === false ? null : row?.time, row?.reference_time)
            || t('Checking…');
          if (cost.dataset) cost.dataset.tip = row?.time_note || '';
        });
        (doc.querySelectorAll?.('[data-make-memory]') || []).forEach(memory => {
          const row = choices?.[memory.dataset?.makeMemory];
          const figures = memory.parentElement?.querySelector('.create-make-figures');
          if (figures) {
            const grid = row?.width && row?.height ? `${row.width} × ${row.height}` : '';
            figures.textContent = [grid, row?.output && t('{amount} on disk', { amount: row.output })]
              .filter(Boolean).join(' · ');
          }
          if (!row) { memory.textContent = ''; return; }
          // "about 1.2 GiB" in any interface language: the figure alone.
          const peak = String(row.memory || '').replace(/^\D+(?=\d)/, '');
          memory.textContent = peak ? t('{amount} memory', { amount: peak }) : '';
          memory.classList?.toggle('is-warning', row.fits === false);
        });
        if (choices?.fit) saveFitBudget();
      }

      /* A build's time as the Build step says it: what builds of this
         kind took on this machine, or, before one has been timed here, the
         reference builds' range as an estimate ("about 30–60 s"). Never
         "Not measured": that told a newcomer nothing at the moment they
         choose what to build. */
      function timeText(measured, reference) {
        if (measured) return shortRange(measured);
        return reference ? t('about {time}', { time: shortRange(reference) }) : '';
      }

      /* "15 sec–45 sec" reads as "15–45 sec": one unit said once. */
      function shortRange(text) {
        // The unit is the reader's language's ("Sek.", "godz.").
        const match = /^(\d+(?:\.\d+)?) ([^\s\d–]+)\s*–\s*(\d+(?:\.\d+)?) ([^\s\d–]+)$/i
          .exec(String(text).trim());
        return match && match[2] === match[4]
          ? `${match[1]}–${match[3]} ${match[2]}` : String(text);
      }

      function renderCoastlineGridNote() {
        const note = node('create-coastline-grid-note');
        if (!note) return;
        const upload = state.terrainImportUpload;
        const preflight = state.createPreflight?.shape;
        const coarse = ['sketch', 'quick'].includes(tierValue())
          && preflight?.tier === tierValue() && preflight.grid && upload?.coastline_shape;
        let losesDetail = false;
        if (coarse) {
          const [height, width] = upload.coastline_shape;
          const { grid } = preflight;
          const placement = upload.coastline_placement;
          const [top, left, bottom, right] = placement?.crop || [0, 0, 1, 1];
          const rows = placement ? grid.height * placement.placed[0] / placement.canvas[0] : grid.height;
          const cols = placement ? grid.width * placement.placed[1] / placement.canvas[1] : grid.width;
          losesDetail = grid.width > 0 && grid.height > 0
            && (height * (bottom - top) > rows || width * (right - left) > cols);
        }
        note.hidden = !losesDetail;
        const text = losesDetail ? t('This grid can lose narrow bays and small islands from your map. Choose Full or build a region to keep more coastline detail.') : '';
        if (note.textContent !== text) note.textContent = text;
      }

      /* On the Build step, what the build makes, what it costs and where it
         goes are the decision, so they are on its sheet. */
      function renderBuildDetails(model) {
        const building = reachableSteps(model).includes('build');
        renderMakeCosts();
        if (!building) return building;
        renderCoastlineGridNote();
        const seed = seedValue();
        const foundation = foundationMapModel();
        const lead = node('create-build-lead');
        if (lead) lead.textContent = buildLead(seed, foundation);
        const output = node('create-build-output');
        if (output) {
          const chosenFit = state.createPreflight?.fit;
          output.textContent = fitChosen() && chosenFit?.width
            ? [selectedOutputs(), `${chosenFit.width} × ${chosenFit.height}`]
              .filter(Boolean).join(' · ')
            : selectedOutputs();
        }
        const cost = node('create-build-cost');
        if (cost) {
          const storage = state.createPreflight?.storage;
          const free = storage?.free;
          cost.textContent = storage?.range_text
            ? [storage.range_text,
              free?.available && free.free_text ? t('{amount} free', { amount: free.free_text }) : '']
              .filter(Boolean).join(' · ')
            : t('Working out the space…');
        }
        const location = node('create-build-location');
        if (location) {
          const place = libraryLocation();
          location.textContent = place.text;
          if (place.full && location.dataset) location.dataset.tip = place.full;
        }
        // The chosen run's time and peak memory, as its own preflight
        // quotes them, beside it and in the action bar.
        const timing = state.createPreflight?.time || {};
        const time = timeText(timing.known === false ? null : timing.range_text,
          timing.reference_range_text);
        const memory = String(state.createPreflight?.memory?.estimate_text || '')
          .replace(/^\D+(?=\d)/, '');
        const takes = node('create-build-time');
        if (takes) {
          takes.textContent = [state.createPreflight?.shape?.morphology, time].filter(Boolean).join(' · ') || t('Working out the time…');
          if (takes.dataset) takes.dataset.tip = state.createPreflight?.time?.note || '';
        }
        const peak = node('create-build-memory');
        if (peak) peak.textContent = memory ? t('{amount} at peak', { amount: memory }) : '';
        if (!runActive) {
          writeStatus(seed === null ? t('Enter a whole-number seed to build')
            : [t(MAKE_NAMES[makeValue()]), time, memory].filter(Boolean).join(' · '));
        }
        return building;
      }

      const MAKE_NAMES = Object.freeze({
        sketch: 'Sketch world', quick: 'Quick world',
        full: 'Full world', fit: 'Fit to my memory', atlas: 'Publication atlas',
      });
      // Whether a run is on the sheet; while one is, the action bar says so.
      let runActive = false;

      function writeStatus(text) {
        const line = node('create-build-status');
        if (line && line.textContent !== text) line.textContent = text;
      }

      /* The build under way, on the sheet that started it. The job dock
         publishes what it shows (generation-jobs.js); this is the same view
         in the Build step's second column, and its buttons are the dock's. */
      function renderRun(view) {
        // Build hides the global dock. Keep its route back to the same job
        // outside the collapsible options panel, beside the live status.
        const generation = node('btn-create-build-generation');
        if (generation) generation.hidden = !view;
        const host = node('create-build-run');
        if (!host) return false;
        host.hidden = !view;
        runActive = Boolean(view) && view.state === 'loading';
        if (!view) {
          renderBuildDetails(primaryActionModel());
          return false;
        }
        host.dataset.runState = view.state || '';
        if (runActive) writeStatus([view.title, view.clock].filter(Boolean).join(' · '));
        else renderBuildDetails(primaryActionModel());
        const set = (id, text) => {
          const target = node(id);
          if (target) target.textContent = text || '';
        };
        set('create-run-title', view.title);
        set('create-run-step', view.step);
        set('create-run-clock', view.clock);
        const bar = node('create-run-bar');
        const percent = Math.max(0, Math.min(100, Number(view.percent) || 0));
        if (bar?.style) bar.style.width = `${percent}%`;
        bar?.parentElement?.setAttribute?.('aria-valuenow', String(Math.round(percent)));
        const open = node('btn-create-run-open');
        if (open) {
          open.hidden = !view.canOpen;
          if (view.openLabel) open.textContent = view.openLabel;
        }
        // The world taking shape, provisional and captioned so (the dock's
        // picture, generation-jobs.js): the sheet that started the build
        // shows it while the build runs.
        const figure = node('create-run-preview');
        if (figure) {
          const picture = view.preview || null;
          figure.hidden = !picture;
          if (picture) {
            const image = node('create-run-preview-image');
            if (image && image.getAttribute?.('src') !== picture.src) image.src = picture.src;
            if (image) image.alt = picture.alt;
            set('create-run-preview-label', picture.label);
            set('create-run-preview-tag', picture.tag);
            set('create-run-preview-note', picture.note);
          }
        }
        return true;
      }

      function setPrimary(button, active) {
        if (!button?.classList) return;
        button.classList.toggle('btn-primary', active);
        button.classList.toggle('btn-ghost', !active);
        if (button.dataset) button.dataset.createPrimary = String(active);
      }

      function syncPrimaryAction() {
        if (followChosenSeed()) renderContract();
        const model = primaryActionModel();
        const targets = {
          preview: elements.btnQuickPreview,
          search: elements.btnRollBatch,
          generate: elements.btnGenerateFull,
          // The card's "Review map" button is gone -- it pointed at a panel
          // already on screen -- so the stage's primary is the control that
          // panel is waiting for.
          'review-map': doc.querySelector?.(
            '#import-workshop [data-confirm-import]:not([disabled])') || null,
        };
        Object.entries(targets).forEach(([name, button]) =>
          setPrimary(button, model.target === name));
        // Generate is on Build alone, and Build is where it is the action.
        if (model.path === 'seed' || model.target === 'generate') {
          setPrimary(elements.btnQuickPreview, false);
          setPrimary(elements.btnGenerateFull, seedValue() !== null);
        }
        const contract = node('create-contract');
        if (contract?.dataset) contract.dataset.createPrimaryStage = model.stage;
        node('brief-thesis')?.classList?.toggle(
          'is-create-next-field', model.stage === 'brief');
        elements.headerSeedInput?.classList?.toggle(
          'is-create-next-field', model.stage === 'seed');
        // Variations and the shortlist filters act on results, so they wait
        // for results; the seed path card waits for the author to ask for it.
        const tab = node('tab-explorer');
        if (tab?.dataset) {
          tab.dataset.createResults = String(Boolean(
            Array.isArray(state.candidateWorlds) && state.candidateWorlds.length));
          tab.dataset.createSeedPath = String(Boolean(state.createSeedShortcut));
        }
        const seedPath = node('create-seed-path');
        if (seedPath) seedPath.hidden = !state.createSeedShortcut;
        const seedNote = node('create-seed-path-seed');
        if (seedNote) {
          const seed = seedValue();
          seedNote.textContent = seed === null ? t('no seed yet') : t('seed {seed}', { seed });
        }
        renderSteps(model);
        renderBuildDetails(model);
        context.onSync?.();
        return model;
      }

      /* The known-seed shortcut. It reuses the strip's own seed field and
         the dock's own Preview and Build buttons: all it changes is which
         path the step line describes and which of those buttons is brass. */
      function setSeedShortcut(on) {
        state.createSeedShortcut = Boolean(on);
        const model = syncPrimaryAction();
        if (on) {
          context.revealSeedField?.();
          elements.headerSeedInput?.focus?.();
          elements.headerSeedInput?.select?.();
        }
        return model;
      }

      /* How long each search depth takes on this machine. The menu said
         "Thorough · about 25 s", measured in October with one card at a
         time; cards are now drawn side by side and a Thorough search takes
         about a second on the Mac it was timed on. The server times one
         card here and says how many workers each depth is admitted
         (POST /api/search/pace, world/preview.py search_pace); a depth then
         takes the workers' start plus its cards in rounds of that many.
         Once a search has finished, its own pace replaces the estimate.
         Until either is known the menu names the seeds, not a time. The
         pace is asked for once Describe has read a description
         (app-create-brief.js), before the first search. */
      const DEPTH_NAMES = Object.freeze({
        24: 'Quick', 36: 'Thorough', 72: 'Deep', 120: 'Extended',
        256: 'Exhaustive', 512: 'Maximum',
      });
      //: Ranking and the polls around the cards, over the cards themselves.
      const PACE_MARGIN = 1.15;
      let searchPace = null;
      let seenPace = null;
      let paceAsked = false;

      async function loadSearchPace() {
        if (paceAsked || !request) return null;
        paceAsked = true;
        try {
          const response = await request('/api/search/pace', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
          });
          const data = await response.json();
          if (response.ok && Number(data?.per_card_seconds) > 0) {
            searchPace = data;
            renderSearchCost();
          }
          return searchPace;
        } catch (_error) {
          return null;
        }
      }

      function startupFor(depth) {
        const workers = Math.max(1, Number(searchPace?.workers?.[String(depth)]) || 1);
        return workers > 1 ? Math.max(0, Number(searchPace?.startup_seconds) || 0) : 0;
      }

      function searchSeconds(depth) {
        const seeds = Number(depth);
        if (!(seeds > 0)) return null;
        if (seenPace) return startupFor(seeds) + seeds * seenPace;
        if (!searchPace) return null;
        const workers = Math.max(1, Number(searchPace.workers?.[String(seeds)]) || 1);
        return startupFor(seeds)
          + Math.ceil(seeds / workers) * Number(searchPace.per_card_seconds) * PACE_MARGIN;
      }

      /* A finished search's own pace: seconds per seed, past the start. */
      function recordSearchPace(budget, seconds) {
        const seeds = Number(budget);
        const took = Number(seconds);
        if (!(seeds > 0) || !(took > 0)) return null;
        seenPace = Math.max(0.001, (took - startupFor(seeds)) / seeds);
        renderSearchCost();
        return seenPace;
      }

      function durationText(seconds) {
        if (seconds === null || !Number.isFinite(seconds)) return '';
        if (seconds < 2) return t('under {count} s', { count: 2 });
        if (seconds < 60) return t('about {count} s', { count: Math.round(seconds) });
        return t('about {count} min', { count: Math.max(1, Math.round(seconds / 60)) });
      }

      function depthLabel(depth) {
        const name = t(DEPTH_NAMES[depth] || 'Search');
        const time = durationText(searchSeconds(depth));
        return time ? t('{depth} · {time}', { depth: name, time })
          : t('{depth} · {count} seeds', { depth: name, count: depth });
      }

      function searchCost() {
        if (node('candidate-seed-source')?.value === 'list') {
          try {
            return t('{count} listed seeds · time not measured', { count: SeedControls.read(doc).seeds.length });
          } catch (_) {
            return t('Check the seed list');
          }
        }
        const depth = Number(node('brief-budget')?.value || 36);
        return durationText(searchSeconds(depth)) || t('{count} seeds', { count: depth });
      }

      /* The depth menu's own words follow the pace; the menu is written
         here, so the page's translation pass no longer owns them. */
      function renderDepthOptions() {
        for (const id of ['candidate-search-depth', 'brief-budget']) {
          for (const option of node(id)?.options || []) {
            const depth = Number(option.value);
            if (!DEPTH_NAMES[depth]) continue;
            option.removeAttribute?.('data-i18n');
            const text = id === 'brief-budget' ? t(DEPTH_NAMES[depth]) : depthLabel(depth);
            if (option.textContent !== text) option.textContent = text;
          }
        }
      }

      function renderSearchCost() {
        renderDepthOptions();
        const text = searchCost();
        const cost = node('candidate-rail-cost');
        if (cost) cost.textContent = text;
        const listCost=node('candidate-seed-cost');
        if (listCost) listCost.textContent=text;
        return text;
      }

      function syncAction() {
        const model = actionModel();
        if (elements.btnGenerateFull) {
          elements.btnGenerateFull.textContent = model.label;
          elements.btnGenerateFull.dataset.workflow = model.id;
        }
        const note = node('create-primary-note');
        if (note) note.textContent = model.note;
        syncMake();
        const seedBuild = node('create-seed-path-build');
        if (seedBuild) seedBuild.textContent = model.label;
        doc.querySelectorAll?.('#candidate-preview-generate')
          ?.forEach(button => { button.textContent = model.label; });
        renderContract();
        syncPrimaryAction();
        return model;
      }

      function focusInvalidSeed() {
        renderContract();
        elements.headerSeedInput?.focus?.();
      }

      function atlasOptions() {
        return {
          ...(node('header-city-maps') ? {city_maps: Boolean(node('header-city-maps').checked)} : {}),
          quality: node('header-atlas-quality')?.value || 'publication',
          include_world: Boolean(node('header-atlas-world')?.checked),
          world_format: node('header-atlas-world-format')?.value || 'projected',
          include_continents: Boolean(node('header-atlas-continents')?.checked),
          include_regions: Boolean(node('header-atlas-regions')?.checked),
          // Sent only when chosen, like the other author-only choices.
          ...(node('header-atlas-follow-regions')?.checked ? { region_plates: 'mine' } : {}),
          // Whole regions with their border drawn are the default; only a
          // choice that turns either off is sent.
          ...(node('header-atlas-region-frame')?.value === 'close' ? { region_frame: 'close' } : {}),
          ...(node('header-atlas-region-outline')?.value === 'none' ? { region_outline: false } : {}),
          label_output: node('header-atlas-label-output')?.value || 'both',
          label_profile: node('header-atlas-label-profile')?.value || 'balanced',
          lake_profile: node('header-lake-display-profile')?.value || 'balanced',
          projection: node('header-map-projection')?.value || 'equal-earth',
          edition: editionValue(),
        };
      }

      function savePreferences() {
        const atlas = node('header-atlas');
        try {
          storage.setItem(CREATE_GENERATION_OPTIONS_KEY, JSON.stringify({
            tier: tierValue(),
            fit: Boolean(state.createFitSelected),
            fitBudget: node('header-fit-memory')?.value || '',
            memoryProfile: node('header-memory-profile')?.value || 'standard',
            cityMaps: node('header-city-maps')?.checked !== false,
            atlas: atlas ? Boolean(atlas.checked) : true,
            atlasQuality: node('header-atlas-quality')?.value || 'publication',
            atlasLabelOutput: node('header-atlas-label-output')?.value || 'both',
            atlasLabelProfile: node('header-atlas-label-profile')?.value
              || 'balanced',
            lakeDisplayProfile: node('header-lake-display-profile')?.value
              || 'balanced',
            mapProjection: node('header-map-projection')?.value || 'equal-earth',
            atlasWorld: Boolean(node('header-atlas-world')?.checked),
            atlasWorldFormat: node('header-atlas-world-format')?.value || 'projected',
            atlasContinents: Boolean(node('header-atlas-continents')?.checked),
            atlasRegions: Boolean(node('header-atlas-regions')?.checked),
            atlasFollowRegions: Boolean(node('header-atlas-follow-regions')?.checked),
            atlasRegionFrame: node('header-atlas-region-frame')?.value || 'whole',
            atlasRegionOutline: node('header-atlas-region-outline')?.value || 'drawn',
            atlasEdition: editionValue(),
          }));
          return true;
        } catch (_) {
          return false;
        }
      }

      function syncAtlasOptions() {
        const atlasEnabled = makeAtlas();
        const labelOutput = node('header-atlas-label-output');
        const labelDetail = node('header-atlas-label-detail');
        const labelProfile = node('header-atlas-label-profile');
        node('header-atlas-options')?.classList?.toggle(
          'is-disabled', !atlasEnabled);
        if (labelDetail) {
          labelDetail.hidden = !atlasEnabled
            || labelOutput?.value === 'unlabelled';
        }
        if (labelProfile) {
          labelProfile.disabled = !atlasEnabled
            || labelOutput?.value === 'unlabelled';
        }
        savePreferences();
        syncAction();
      }

      function restorePreferences() {
        const atlas = node('header-atlas');
        try {
          const saved = JSON.parse(
            storage.getItem(CREATE_GENERATION_OPTIONS_KEY) || '{}');
          if (TIER_VALUES.includes(saved.tier)) setTier(saved.tier);
          if (atlas && typeof saved.atlas === 'boolean') atlas.checked = saved.atlas;
          if (saved.fit && node('header-memory-profile')?.value !== 'low_memory') {
            state.createFitSelected = true;
            const budget = node('header-fit-memory');
            if (budget && saved.fitBudget !== undefined) budget.value = saved.fitBudget;
          }
          if (node('header-city-maps') && typeof saved.cityMaps === 'boolean') node('header-city-maps').checked = saved.cityMaps;
          const memory = node('header-memory-profile');
          if (memory && ['standard', 'low_memory'].includes(saved.memoryProfile)) memory.value = saved.memoryProfile;
          if (memory?.value === 'low_memory') {
            setTier('quick');
            if (atlas) atlas.checked = false;
          }
          const quality = node('header-atlas-quality');
          const worldFormat = node('header-atlas-world-format');
          if (worldFormat && ['projected', 'rectangular', 'both'].includes(saved.atlasWorldFormat)) {
            worldFormat.value = saved.atlasWorldFormat;
          }
          if (quality && QUALITY_VALUES.includes(saved.atlasQuality)) {
            quality.value = saved.atlasQuality;
          }
          const labelOutput = node('header-atlas-label-output');
          if (labelOutput && LABEL_OUTPUT_VALUES.includes(saved.atlasLabelOutput)) {
            labelOutput.value = saved.atlasLabelOutput;
          }
          const labelProfile = node('header-atlas-label-profile');
          if (labelProfile) {
            if (LABEL_PROFILE_VALUES.includes(saved.atlasLabelProfile)) {
              labelProfile.value = saved.atlasLabelProfile;
            } else if (saved.atlasVillageDensity !== undefined) {
              const density = Number(saved.atlasVillageDensity);
              labelProfile.value = density <= 0.3 ? 'quiet'
                : density >= 0.8 ? 'reference' : 'balanced';
            }
          }
          const lakeProfile = node('header-lake-display-profile');
          if (lakeProfile && LAKE_PROFILE_VALUES.includes(
            saved.lakeDisplayProfile)) {
            lakeProfile.value = saved.lakeDisplayProfile;
          }
          const edition = node('header-atlas-edition');
          if (edition && EDITION_VALUES.includes(saved.atlasEdition)) {
            edition.value = saved.atlasEdition;
          }
          const regionFrame = node('header-atlas-region-frame');
          if (regionFrame && ['whole', 'close'].includes(saved.atlasRegionFrame)) {
            regionFrame.value = saved.atlasRegionFrame;
          }
          const regionOutline = node('header-atlas-region-outline');
          if (regionOutline && ['drawn', 'none'].includes(saved.atlasRegionOutline)) {
            regionOutline.value = saved.atlasRegionOutline;
          }
          const projection = node('header-map-projection');
          if ([...(projection?.options || [])].some(option => option.value === saved.mapProjection)) {
            projection.value = saved.mapProjection;
          }
          for (const [id, key] of [
            ['header-atlas-world', 'atlasWorld'],
            ['header-atlas-continents', 'atlasContinents'],
            ['header-atlas-regions', 'atlasRegions'],
            ['header-atlas-follow-regions', 'atlasFollowRegions'],
          ]) {
            const input = node(id);
            if (input && typeof saved[key] === 'boolean') {
              input.checked = saved[key];
            }
          }
        } catch (_) {
          try {
            storage.removeItem(CREATE_GENERATION_OPTIONS_KEY);
          } catch (_) { /* unavailable */ }
        }
        restored = true;
        syncAtlasOptions();
        return atlasOptions();
      }

      /* Output choices carried by a world recipe. Unknown values are left
         as they are rather than guessed. */
      function applyOptions(options = {}) {
        const assign = (id, property, value) => {
          const control = node(id);
          if (control && value !== undefined) control[property] = value;
        };
        assign('header-memory-profile', 'value', options.memory_profile === 'low_memory' ? 'low_memory' : 'standard');
        if (TIER_VALUES.includes(options.tier)) setTier(options.tier);
        if (typeof options.atlas === 'boolean') assign('header-atlas', 'checked', options.atlas);
        const atlas = options.atlas_options && typeof options.atlas_options === 'object'
          ? options.atlas_options : {};
        assign('header-city-maps', 'checked', atlas.city_maps !== false);
        if (['projected', 'rectangular', 'both'].includes(atlas.world_format)) {
          assign('header-atlas-world-format', 'value', atlas.world_format);
        }
        if (QUALITY_VALUES.includes(atlas.quality)) {
          assign('header-atlas-quality', 'value', atlas.quality);
        }
        if (LABEL_OUTPUT_VALUES.includes(atlas.label_output)) {
          assign('header-atlas-label-output', 'value', atlas.label_output);
        }
        if (LABEL_PROFILE_VALUES.includes(atlas.label_profile)) {
          assign('header-atlas-label-profile', 'value', atlas.label_profile);
        }
        if (LAKE_PROFILE_VALUES.includes(atlas.lake_profile)) {
          assign('header-lake-display-profile', 'value', atlas.lake_profile);
        }
        if (EDITION_VALUES.includes(atlas.edition)) {
          assign('header-atlas-edition', 'value', atlas.edition);
        }
        for (const [id, key] of [
          ['header-atlas-world', 'include_world'],
          ['header-atlas-continents', 'include_continents'],
          ['header-atlas-regions', 'include_regions'],
        ]) {
          if (typeof atlas[key] === 'boolean') assign(id, 'checked', atlas[key]);
        }
        if (['mine', 'hearths'].includes(atlas.region_plates)) {
          assign('header-atlas-follow-regions', 'checked', atlas.region_plates === 'mine');
        }
        // A recipe records only the framing that differs from the default.
        assign('header-atlas-region-frame', 'value', atlas.region_frame === 'close' ? 'close' : 'whole');
        assign('header-atlas-region-outline', 'value', atlas.region_outline === false ? 'none' : 'drawn');
        if (options.fit_budget_bytes) {
          assign('header-fit-memory', 'value', String(options.fit_budget_bytes / 1e9));
          chooseMake('fit');
        }
        syncAtlasOptions();
        return atlasOptions();
      }

      function resetPreferences() {
        const assign = (id, property, value) => {
          const control = node(id);
          if (control) control[property] = value;
        };
        setTier('full');
        state.createFitSelected = false;
        assign('header-fit-memory', 'value', '');
        assign('header-city-maps', 'checked', true);
        assign('header-atlas', 'checked', true);
        assign('header-atlas-quality', 'value', 'publication');
        assign('header-atlas-label-output', 'value', 'both');
        assign('header-atlas-label-profile', 'value', 'balanced');
        assign('header-lake-display-profile', 'value', 'balanced');
        assign('header-map-projection', 'value', 'equal-earth');
        assign('header-atlas-world', 'checked', true);
        assign('header-atlas-world-format', 'value', 'projected');
        assign('header-atlas-continents', 'checked', true);
        assign('header-atlas-regions', 'checked', true);
        assign('header-atlas-follow-regions', 'checked', false);
        assign('header-atlas-region-frame', 'value', 'whole');
        assign('header-atlas-region-outline', 'value', 'drawn');
        assign('header-atlas-edition', 'value', 'none');
        syncAtlasOptions();
        return atlasOptions();
      }

      async function cancelGeneration() {
        if (!state.activeJobId) {
          // The button is live from the moment the modal opens, but the job
          // has no id until the server has taken the upload and answered.
          // A click in that window used to do nothing at all; it is held
          // and sent as soon as the run has an id to cancel.
          if (!state.isGenerating) return false;
          state.cancelWhenStarted = true;
          if (elements.generationStepText) {
            elements.generationStepText.textContent =
              t('Cancelling as soon as the run has started…');
          }
          return true;
        }
        const version = ++cancelVersion;
        interactionState?.setDisabled?.(
          elements.btnCancelGeneration, true,
          'The cancellation request is already being sent.');
        const atlasOnly = state.generationAtlasPhase;
        let stopping = false;
        if (elements.generationStepText) {
          elements.generationStepText.textContent = atlasOnly
            ? t('Finishing the current plate; remaining sheets will be deferred…')
            : t('Cancellation requested; finishing the current safe unit…');
        }
        try {
          const response = await request('/api/generate/cancel', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              world_id: state.activeJobId,
              mode: atlasOnly ? 'atlas' : 'run',
            }),
          });
          const result = await response.json();
          if (!initialized || version !== cancelVersion) return false;
          if (!response.ok) {
            throw new Error(result.error || t('cancel request failed'));
          }
          // The run is on its way to a safe point: the button says so until
          // the next status read does (generation-runner.js).
          stopping = !atlasOnly && result.status === 'cancelling';
          return true;
        } catch (error) {
          if (!initialized || version !== cancelVersion) return false;
          if (elements.generationStepText) {
            elements.generationStepText.textContent =
              t('Could not cancel: {error}', { error: error.message });
          }
          return false;
        } finally {
          if (initialized && version === cancelVersion) {
            interactionState?.setDisabled?.(
              elements.btnCancelGeneration, stopping, 'The run stops at the next safe point.');
            if (stopping && elements.btnCancelGeneration) {
              elements.btnCancelGeneration.textContent = t('Stopping…');
            }
          }
        }
      }

      function installListeners() {
        function clearMemoryProfile() {
          const profile = node('header-memory-profile');
          if (profile?.value === 'low_memory'
              && (tierValue() !== 'quick' || node('header-atlas')?.checked)) profile.value = 'standard';
        }
        listen(node('header-memory-profile'), 'change', () => {
          if (node('header-memory-profile')?.value === 'low_memory') {
            state.createFitSelected = false;
            setTier('quick');
            const atlas = node('header-atlas');
            if (atlas) atlas.checked = false;
          }
          syncAtlasOptions();
          syncAction();
        });
        listen(node('header-fit-memory'), 'change', savePreferences);
        (doc.querySelectorAll?.('input[name="header-tier"]') || []).forEach(
          radio => listen(radio, 'change', () => {
            if (state.createFitSelected && radio.checked) {
              state.createFitSelected = false;
            }
            clearMemoryProfile();
            savePreferences();
            syncAction();
          }));
        listen(node('header-atlas'), 'change', () => { clearMemoryProfile(); syncAtlasOptions(); });
        listen(node('header-city-maps'), 'change', () => { savePreferences(); syncAction(); });
        listen(node('header-atlas-label-output'), 'change', syncAtlasOptions);
        listen(node('header-atlas-world-format'), 'change', syncAtlasOptions);
        listen(node('header-atlas-edition'), 'change', syncAtlasOptions);
        doc.querySelectorAll?.(
          '#header-map-options select, #header-atlas-options input, '
            + '#header-atlas-options select')?.forEach(control =>
          listen(control, 'change', savePreferences));

        listen(elements.btnQuickPreview, 'click', () => {
          const seed = seedValue();
          if (seed === null) return focusInvalidSeed();
          state.activeSeed = seed;
          state.activePreset = elements.headerPresetSelect?.value;
          state.createPreviewInput = {
            seed,
            preset: state.activePreset || 'balanced',
            brief: briefSignature(),
          };
          // Previewing one seed is the known-seed path: the next step is
          // building that seed, not searching for others.
          state.createSeedShortcut = true;
          previewSeed(state.activeSeed, state.activePreset);
          syncPrimaryAction();
          switchTab('studio');
        });
        listen(elements.btnGenerateFull, 'click', () => {
          const seed = seedValue();
          if (seed === null) return focusInvalidSeed();
          triggerFullGeneration(seed, elements.headerPresetSelect?.value);
        });
        listen(node('btn-create-remove-map'), 'click',
               () => context.removeImportMap?.());
        (doc.querySelectorAll?.('input[name="create-make"]') || []).forEach(
          radio => listen(radio, 'change', () => {
            if (radio.checked) chooseMake(radio.value);
          }));
        // The run's own buttons are the dock's.
        listen(node('btn-create-run-details'), 'click',
               () => elements.generationModal?.classList?.remove('hidden'));
        listen(node('btn-create-build-generation'), 'click',
               () => elements.generationModal?.classList?.remove('hidden'));
        listen(node('btn-create-run-open'), 'click',
               () => node('btn-dock-open')?.click?.());
        // Searching is the main road: asking for candidates leaves the
        // known-seed shortcut, whichever button asked.
        listen(elements.btnRollBatch, 'click', () => {
          state.createSeedShortcut = false;
          syncPrimaryAction();
          rollBatch(12);
        });
        // Find nearby settings on the chosen card, preserving its parent seed.
        listen(elements.btnRollSimilar, 'click', () => {
          const seed = Number(state.candidateSelected);
          if (state.candidateSelected === null || state.candidateSelected === undefined
              || !Number.isFinite(seed)) return null;
          state.createSeedShortcut = false;
          syncPrimaryAction();
          // The search takes the count from the remembered variation choices.
          return rollBatch(Number(state.candidateVariationOptions?.count) || 24, seed);
        });
        listen(elements.headerSeedInput, 'input', () => {
          // The field follows the chosen candidate without an event, so an
          // input that leaves it is someone choosing a different seed.
          const chosen = chosenSeed();
          if (chosen !== null && seedValue() !== chosen) {
            state.candidateSelected = null;
            context.onSelectionDropped?.();
          }
          renderContract();
          syncPrimaryAction();
        });
        listen(elements.headerPresetSelect, 'change', syncPrimaryAction);
        listen(node('create-step-build'), 'click', () => {
          if (primaryActionModel().path !== 'own' && !chosenCandidate()) setSeedShortcut(true);
        });
        listen(node('create-step-build'), 'cartovox:restore-seed', () => setSeedShortcut(true));
        listen(node('btn-create-seed-exit'), 'click',
               () => setSeedShortcut(false));
        listen(node('brief-budget'), 'change', renderSearchCost);
        listen(node('candidate-search-options'), 'input', renderSearchCost);
        listen(win, 'atlas:interface-language-changed', renderSearchCost);
        listen(elements.btnCloseModal, 'click', () => {
          elements.generationModal?.classList?.add('hidden');
        });
        listen(elements.btnCancelGeneration, 'click', cancelGeneration);
        listen(elements.btnViewGeneratedWorld, 'click', async () => {
          const worldId = elements.generationModal?.dataset?.jobWorldId;
          const destination = elements.generationModal?.dataset?.jobDestination;
          // A finished large map is saved, not opened (generation-jobs.js).
          if (destination === 'download') {
            globalThis.AtlasGenerationJobs?.downloadFile?.(doc, {
              url: elements.generationModal.dataset.jobFileUrl,
              name: elements.generationModal.dataset.jobFileName,
            });
            return;
          }
          if (worldId && state.activeWorldId !== worldId) {
            // Reading the finished world takes a moment; the button says
            // so rather than sitting there as if the click had missed.
            const open = () => context.openWorld?.(worldId);
            await (typeof interactionState?.track === 'function'
              ? interactionState.track(doc, open, {
                control: elements.btnViewGeneratedWorld, working: 'Opening…',
                notice: { title: 'Still opening the world', detail: 'Its maps and dossier are being read from the library.' },
              })
              : open());
          }
          elements.generationModal?.classList?.add('hidden');
          switchTab(['atlas', 'campaign'].includes(destination) ? destination : 'studio');
          node('btn-dock-dismiss')?.click?.(); // seen: no second Open
        });
        listen(elements.btnExportMarkdown, 'click', () => {
          if (!state.activeWorldId) return;
          openExternal(
            `/api/worlds/${state.activeWorldId}/file/WORLDBOOK.md`, '_blank');
        });
      }

      /* The routing controller resolves a route after it has asked for the
         action to sync, so the step model would describe the route being
         left. It follows the route itself. */
      let routeObserver = null;

      function followRoute() {
        const Observer = context.MutationObserver || globalThis.MutationObserver;
        const tab = node('tab-explorer');
        if (!Observer || !tab?.nodeType) return;
        routeObserver = new Observer(() => syncPrimaryAction());
        routeObserver.observe(tab, {
          attributes: true, attributeFilter: ['data-create-path'],
        });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        if (!restored) restorePreferences();
        installListeners();
        renderSearchCost();
        followRoute();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        cancelVersion += 1;
        routeObserver?.disconnect?.();
        routeObserver = null;
        listeners.splice(0).forEach(([target, type, handler]) =>
          target.removeEventListener?.(type, handler));
      }

      const controller = Object.freeze({
        init,
        dispose,
        actionModel,
        syncAction,
        primaryActionModel,
        syncPrimaryAction,
        stepModel,
        reachableSteps,
        makeValue,
        chooseMake,
        renderMakeCosts,
        renderRun,
        chosenSeed,
        chosenCandidate,
        setSeedShortcut,
        searchCost,
        renderSearchCost,
        recordSearchPace,
        loadSearchPace,
        searchSeconds,
        briefSignature,
        seedValue,
        renderContract,
        foundationMapModel,
        focusInvalidSeed,
        savePreferences,
        restorePreferences,
        resetPreferences,
        applyOptions,
        atlasOptions,
        cancelGeneration,
        isInitialized: () => initialized,
        listenerCount: () => listeners.length,
      });
      return controller;
    }

    return { STORAGE_KEY: CREATE_GENERATION_OPTIONS_KEY, create };
  }));
