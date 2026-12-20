/* CartoVox: choosing a world on Create's steps 2 and 3.

   Step 2 is one choice among the twelve matches or their nearby variations:
   every card is a radio, so a click or an arrow key chooses,
   and Enter goes on. The comparison opens over the grid and the rail beside
   it holds the search, the shortlist and Compare; the stage's foot holds the
   way on, named for the chosen world.

   Step 3 shows the chosen world large, with its seed for the first time and
   its whole fit -- or, on the "I have a seed" path, the seed field in the
   same place and, once previewed, the same picture of that seed.

   candidate-results.js renders the cards and the comparison and owns the
   result sets; create-generation-controls.js owns the seed field and which
   steps can open. This module only connects them: the selection, the rail,
   the step's heading, and Choose. */
(function attachAtlasCandidateChoice(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidateChoice = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function candidateChoiceModule() {
    'use strict';

    const NOT_CHOSEN = 'Pick a candidate first';
    const STALE = 'The brief or its settings changed since this search';
    const TOO_FEW = 'Pick two to six with Compare';
    const DISCOVER_CANDIDATE = 'A chosen candidate builds from its own seed, so Surprise me, '
      + 'which picks a fresh one, is off.';
    const DISCOVER_MAP = 'An imported map builds on its own coastline, so Surprise me, '
      + 'which picks a fresh seed, is off.';
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g,(match,name)=>Object.hasOwn(values,name)?String(values[name]):match);

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const results = context.results || {};
      const escapeHtml = context.escapeHtml || (value => String(value));
      const interactionState = context.interactionState;
      const saveWorkspace = context.saveWorkspace || (() => true);
      const syncPresetUI = context.syncPresetUI || (() => {});
      const syncGenerationAction = context.syncGenerationAction || (() => {});
      const chosenSeed = context.chosenSeed || (() => null);
      const briefSignature = context.briefSignature || (() => '');
      const searchSummary = context.searchSummary || (() => '');
      const seedValue = context.seedValue || (() => null);
      // The Import/Draw card chosen for this seed, if any: its name and its
      // picture (import-candidates.js).
      const chosenImport = context.chosenImport || (() => ({ name: '', picture: '' }));
      const copyText = context.copyText || (async () => { throw new Error('no clipboard'); });
      // What the steps show beside the choice (candidate-view.js): the
      // spread, the side panel's detail, Choose's sharp map, globe and
      // neighbours. Optional, so the choice works without it.
      const view = context.view || null;
      // The action bar's line (create-workspace.js setStepStatus).
      const setStepStatus = context.setStepStatus || (() => false);
      const history = context.history;
      const listeners = [];
      let initialized = false;
      let syncing = false;
      let copyTimer = null;
      let compactPanels = null;

      function syncResponsivePanels() {
        const compact = Boolean(win.matchMedia?.('(max-height: 800px)')?.matches);
        if (compact === compactPanels) return;
        compactPanels = compact;
        for (const id of ['candidate-view-options', 'candidate-history-panel']) {
          const panel = node(id);
          if (panel) panel.open = !compact;
        }
      }

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      function setDisabled(control, disabled, reason) {
        if (!control) return;
        if (interactionState?.setDisabled) {
          interactionState.setDisabled(control, disabled, reason && t(reason));
        } else {
          control.disabled = Boolean(disabled);
        }
      }

      function selected() {
        return results.findCandidate?.(state.candidateSelected) || null;
      }

      function nameOf(world) {
        return world ? results.candidateName?.(world) || 'This world' : '';
      }

      function stale() {
        const submitted = state.createCandidateBrief;
        return Boolean(submitted && submitted !== briefSignature());
      }

      /* Choose a world: the seed field follows it (Build reads that field),
         the known-seed path ends, and the grid marks it without being
         redrawn, so focus and scroll stay put. */
      function select(seed, options = {}) {
        const world = results.findCandidate?.(seed);
        if (!world) return false;
        const numeric = Number(world.seed);
        state.candidateSelected = Number(world.choice_id ?? world.seed);
        state.createSeedShortcut = false;
        state.activeSeed = numeric;
        if (elements.headerSeedInput) elements.headerSeedInput.value = String(numeric);
        if (world.preset) syncPresetUI(world.preset);
        offerName(world);
        saveWorkspace();
        results.markSelected?.();
        syncGenerationAction();
        sync();
        if (options.focus) pickFor(state.candidateSelected)?.focus?.();
        return true;
      }

      /* The card's name goes into Build's "Name this world", so the world
         is built under the name it was chosen by. Only a field the author
         left blank, or one still holding an earlier card's name, is
         written: a name typed by hand is theirs. */
      function offerName(world) {
        const field = node('create-world-name');
        const name = String(world?.name ? results.candidateName?.(world) || world.name : '').trim();
        if (!field || !name) return;
        const current = String(field.value || '').trim();
        if (current && current !== field.dataset?.fromCandidate) return;
        field.value = name;
        if (field.dataset) field.dataset.fromCandidate = name;
      }

      /* The seed field was changed on purpose (a recipe, a typed seed), so
         the candidate it held is no longer the choice. */
      function selectionDropped() {
        saveWorkspace();
        results.markSelected?.();
        sync();
      }

      function pickFor(seed) {
        return [...(elements.seedGrid?.querySelectorAll?.('.candidate-pick') || [])]
          .find(pick => Number(pick.dataset.seed) === Number(seed)) || null;
      }

      function continueButton() {
        return node('btn-create-to-choose');
      }

      function goOn() {
        const button = continueButton();
        if (!button || button.disabled
            || button.getAttribute?.('aria-disabled') === 'true') return false;
        button.click();
        return true;
      }

      /* Arrows move the choice through the grid as it is laid out: left and
         right along a row, up and down a column. Enter goes on to Choose. */
      function columns(grid) {
        const template = win.getComputedStyle?.(grid)?.gridTemplateColumns || '';
        return Math.max(1, template.split(' ').filter(Boolean).length);
      }

      function onGridKey(event) {
        const pick = event.target?.closest?.('.candidate-pick');
        const grid = elements.seedGrid;
        if (!pick || !grid) return;
        const picks = [...grid.querySelectorAll('.candidate-pick')];
        const index = picks.indexOf(pick);
        const across = columns(grid);
        const next = {
          ArrowRight: picks[index + 1],
          ArrowLeft: picks[index - 1],
          ArrowDown: picks[index + across],
          ArrowUp: picks[index - across],
          Home: picks[0],
          End: picks[picks.length - 1],
        };
        if (event.key === 'Enter') {
          event.preventDefault?.();
          select(pick.dataset.seed);
          goOn();
          return;
        }
        if (!(event.key in next)) return;
        event.preventDefault?.();
        const target = next[event.key];
        if (!target) return;
        select(target.dataset.seed);
        target.focus?.();
      }

      /* Views of step 2 ------------------------------------------------- */
      function viewName() {
        return state.candidateView === 'variations'
          && state.candidateVariations?.length ? 'variations' : 'matches';
      }

      function focusTitle() {
        node('create-candidates-title')?.focus?.({ preventScroll: true });
      }

      function openCompare() {
        if (!(state.compareSeeds?.size > 0)) return false;
        state.candidateCompareOpen = true;
        state.candidateVariationPanelOpen = false;
        results.renderCompare?.();
        sync();
        focusTitle();
        return true;
      }

      function closeCompare() {
        if (!state.candidateCompareOpen) return false;
        state.candidateCompareOpen = false;
        sync();
        (pickFor(state.candidateSelected)
          || elements.seedGrid?.querySelector?.('.candidate-pick[tabindex="0"]')
          || node('btn-open-compare'))?.focus?.();
        return true;
      }

      /* What nearby variations may change: a view over the grid, so the
         chosen world stays beside it in the rail. */
      function openVariations() {
        state.candidateVariationPanelOpen = true;
        state.candidateCompareOpen = false;
        sync();
        focusTitle();
        return true;
      }

      function closeVariations() {
        if (!state.candidateVariationPanelOpen) return false;
        state.candidateVariationPanelOpen = false;
        sync();
        node('btn-variation-controls')?.focus?.();
        return true;
      }

      function showMatches() {
        if (viewName() !== 'variations') return false;
        state.candidateView = 'matches';
        saveWorkspace();
        results.render?.();
        focusTitle();
        return true;
      }

      function back() {
        if (state.candidateCompareOpen) return closeCompare();
        if (state.candidateVariationPanelOpen) return closeVariations();
        return showMatches();
      }

      /* Step 2's heading says which set is on screen, and Back returns to
         the one before it: the grid from the comparison, the twelve from
         the nearby choices. */
      function renderHead(view, compareOpen, variationsOpen) {
        const matches = state.candidateWorlds?.length || 0;
        const more = state.candidateVariations?.length || 0;
        const title = node('create-candidates-title');
        const count = state.compareSeeds?.size || 0;
        if (title) {
          title.textContent = compareOpen ? t('Compare {count}', { count })
            : variationsOpen ? t('Variation controls')
            : view === 'variations'
              ? (more === 1 ? t('1 variation') : t('{count} variations', { count: more }))
              : matches ? (matches === 1 ? t('1 match') : t('{count} matches', { count: matches })) : t('Candidates');
        }
        const backButton = node('btn-candidates-back');
        if (backButton) {
          backButton.hidden = !(compareOpen || variationsOpen || view === 'variations');
          backButton.textContent = compareOpen || variationsOpen ? t('← Back to the grid')
            : t('← Back to the {count}', { count: matches });
        }
        const grid = elements.seedGrid;
        const fold = node('btn-fold-candidate-results');
        const canFold = !compareOpen && !variationsOpen && (view === 'variations' ? more : matches) > 0;
        const preferences = win.atlasAppSettings;
        const prefersFolded = preferences?.get?.()?.workspace?.candidateResultsFolded === true;
        if (prefersFolded && state.isScanning) {
          preferences?.set?.({ workspace: { candidateResultsFolded: false } });
        }
        const folded = canFold && prefersFolded && !state.isScanning;
        if (grid) grid.hidden = compareOpen || variationsOpen || folded;
        if (fold) {
          fold.hidden = !canFold;
          fold.disabled = Boolean(state.isScanning);
          fold.setAttribute('aria-expanded', String(!folded));
          const label = folded ? t('Show candidates ({count})', { count: view === 'variations' ? more : matches })
            : t('Fold candidates');
          if (fold.textContent !== label) fold.textContent = label;
          // Dynamic text already follows the current interface language.
          delete fold.dataset.i18n;
          const board = fold.closest('.candidate-board');
          if (board) board.dataset.resultsFolded = String(folded);
        }
        const compare = node('candidate-compare');
        if (compare) compare.hidden = !compareOpen;
        const panel = node('candidate-variation-panel');
        if (panel) panel.hidden = !variationsOpen;
        // The tip about other ways in belongs to the grid, not to its views.
        results.syncShapeHint?.();
      }

      function renderRail(view, compareOpen) {
        const world = selected();
        const name = nameOf(world);
        const summary = node('candidate-search-summary');
        if (summary) {
          const result = view === 'variations' && state.variationResult
            ? { ...state.variationResult, result_count: state.candidateVariations.length }
            : state.searchResult;
          summary.textContent = result ? searchSummary(result) : '';
          if (summary.dataset) summary.dataset.tip = summary.textContent;
        }
        // Neighbour variations keep this world's seed and plate layout,
        // with small explicit coast and relief settings per card.
        const more = node('btn-roll-similar');
        // The remembered choice: the panel's menus exist only once opened.
        const variationCount = Number(state.candidateVariationOptions?.count) || 24;
        const variationLabel = node('candidate-variations-label');
        if (variationLabel) {
          const key = variationCount===24?'Find 24 variations':'Find {count} variations';
          if (variationCount===24) variationLabel.dataset.i18n = key;
          else delete variationLabel.dataset.i18n;
          variationLabel.textContent = t(key,{count:variationCount});
        }
        if (more?.dataset) more.dataset.tip = 'Keep this world’s seed and plate count, and explore only the dimensions selected in Variation controls. Each result keeps its own settings.';
        setDisabled(more, state.isScanning || !world || stale(), stale() ? STALE : NOT_CHOSEN);
        const tune = node('btn-variation-controls');
        tune?.setAttribute?.('aria-expanded', String(Boolean(state.candidateVariationPanelOpen)));
        tune?.classList?.toggle?.('is-open', Boolean(state.candidateVariationPanelOpen));
        const compare = node('btn-open-compare');
        const count = state.compareSeeds?.size || 0;
        const counter = node('compare-count');
        if (counter) counter.textContent = String(count);
        compare?.setAttribute?.('aria-expanded', String(compareOpen));
        compare?.classList?.toggle?.('is-open', compareOpen);
        setDisabled(compare, !compareOpen && count < 2, TOO_FEW);
        const depth = node('candidate-search-depth');
        const budget = node('brief-budget');
        if (depth && budget && depth.value !== budget.value) depth.value = budget.value;
        if (depth) depth.disabled = Boolean(state.isScanning) || node('candidate-seed-source')?.value==='list';
        const search = node('btn-roll-batch');
        // Held only by a search already running (its label says Searching…).
        // A build or background plate drawing does not hold it: the search
        // starts beside the plates, which pause for it, or waits its turn
        // behind a build and says so on the grid (world/jobs.py).
        setDisabled(search, state.isScanning, 'Wait for the current search to finish.');
        const searchLabel = node('candidate-search-label');
        if (searchLabel) {
          const count = Number(node('candidate-result-count')?.value || 12);
          searchLabel.textContent = state.isScanning ? t('Searching…')
            : node('candidate-seed-source')?.value==='list' ? t('Rank listed seeds')
            : state.searchResult || state.candidateWorlds?.length ? t('Search again')
              : count===12?t('Find 12 strong matches'):t('Find {count} strong matches',{count});
        }
        search?.classList?.add?.('btn-primary');
        search?.classList?.remove?.('btn-ghost');
        const status = node('candidate-input-status');
        if (status) {
          const text = stale()
            ? t('Your settings have changed since this search. Search again to find matching worlds.') : '';
          if (status.textContent !== text) status.textContent = text;
          status.hidden = !stale();
        }
        history?.renderHistory();
        const button = continueButton();
        const blocked = !world ? NOT_CHOSEN : stale() ? STALE : '';
        if (button) {
          button.textContent = world ? t('Select for build · {name} →', { name }) : t('Select for build');
          setDisabled(button, Boolean(blocked), blocked || STALE);
        }
        // The bar says what the way on is waiting for, and nothing once it
        // is not waiting.
        setStepStatus('candidates', !(state.candidateWorlds?.length) ? ''
          : !world ? t('Choose a world to continue') : blocked);
      }

      /* Step 3 ------------------------------------------------------------ */
      function figureRows(subject) {
        const facts = results.figures?.(subject);
        if (!facts) return '';
        const rows = [
          ['Major continents', facts.continents ?? '—'],
          ['Largest landmass', facts.largest],
          ['Land', facts.land],
          ['Islands', facts.islands],
          ['Inner seas', facts.seas],
          ['Coast complexity', facts.coast],
        ];
        return rows.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${
          escapeHtml(value)}</dd></div>`).join('');
      }

      function renderChoose() {
        const host = node('create-choose');
        if (!host) return null;
        const chosen = chosenSeed();
        const foundation = state.terrainImportUpload;
        const world = foundation || chosen === null ? null : results.findCandidate?.(state.candidateSelected);
        const kind = foundation ? 'map' : world ? 'candidate' : 'seed';
        if (host.dataset) host.dataset.chooseKind = kind;
        let subject = world;
        if (kind === 'seed') {
          const seed = seedValue();
          const last = state.lastPreview;
          const tier = doc.querySelector?.('input[name="header-tier"]:checked')?.value || null;
          const matching = last && seed !== null && Number(last.seed) === seed
            && last.preset === (state.activePreset || 'balanced')
            && (last.data?.preview?.tier || null) === tier
            && last.inputSignature === briefSignature();
          subject = view?.sharpFor?.(seed) || (matching ? last.data : null);
        }
        const title = node('create-choose-title');
        if (title) title.textContent = foundation ? foundation.name || t('Your map')
          : world ? nameOf(world) : t('Your seed');
        const image = node('create-choose-image');
        const empty = node('create-choose-empty');
        // Build names the card chosen on the map's Candidates step ("Your
        // map · World C"); its map is that card's world, not the coastline.
        const card = foundation ? chosenImport(seedValue()) : null;
        const picture = foundation
          ? card?.picture || foundation.placement_data_url || foundation.preview_data_url || ''
          : subject?.thumbnail || (kind === 'seed' ? view?.previewImageFor?.(seedValue()) : '') || '';
        if (image) {
          image.hidden = !picture;
          if (picture && image.getAttribute?.('src') !== picture) image.src = picture;
          image.alt = !picture ? ''
            : card?.picture ? t('Map of {name}', { name: card.name })
              : foundation ? t('Coastline positioned on the world')
                : world ? t('Map of {name}', { name: nameOf(world) }) : t('Map of this seed');
        }
        if (empty) {
          empty.hidden = Boolean(picture);
          empty.textContent = foundation ? t('Coastline preview unavailable')
            : world ? t('Preview image expired') : t('Preview the seed to see its map');
        }
        const field = elements.headerSeedInput?.closest?.('.create-seed-field');
        if (field) field.hidden = kind !== 'seed';
        const seedGroup = node('create-world-seed');
        if (seedGroup) seedGroup.hidden = Boolean(foundation);
        const consequence = node('create-preview-consequence');
        if (consequence) consequence.hidden = Boolean(foundation);
        const chosenRow = node('create-chosen-seed-row');
        if (chosenRow) chosenRow.hidden = kind !== 'candidate';
        const seedOut = node('create-chosen-seed');
        if (seedOut) seedOut.textContent = world ? String(world.seed) : '';
        const recipeNote = node('create-chosen-settings-note');
        if (recipeNote) recipeNote.hidden = !world?.variation_overrides;
        // Discover draws a fresh random seed, which a chosen candidate or an
        // imported map does not use: it shows greyed with the reason rather
        // than being unticked when Build is pressed.
        const discover = node('collection-discover');
        if (discover) {
          const reason = kind === 'candidate' ? DISCOVER_CANDIDATE
            : kind === 'map' ? DISCOVER_MAP : '';
          if (reason) discover.checked = false;
          setDisabled(discover, Boolean(reason), reason);
        }
        // A chosen candidate's sharper map, drawn at the selected build grid,
        // answers for it here: its own figures and checks,
        // with a line for each check that changed since the card.
        const detail = kind === 'candidate' ? view?.detailFor?.(world) || null : null;
        const shown = detail || subject;
        if (host.dataset) host.dataset.checks = detail ? 'detail' : 'card';
        const figures = node('create-choose-figures');
        if (figures) figures.innerHTML = shown ? figureRows(shown) : '';
        const checks = node('create-choose-checks');
        if (checks) {
          checks.innerHTML = (shown?.contract?.checks || [])
            .map(check => results.checkRow?.(check) || '').join('')
            + (results.leftOutRow?.(shown?.contract) || '')
            + (detail ? view?.changedChecks?.(world.contract, detail.contract) || [] : [])
              .map(row => row.kind === 'moved'
                ? `<li class="moved"><span>→</span>${escapeHtml(row.line)}</li>`
                : `<li class="changed"><span>≠</span>${escapeHtml(row.line)}</li>`).join('');
          if (shown?.preview?.approximate) {
            // Said for a map-maker, not the engine: the server's note names
            // grids, structural previews and coast stress diagnostics.
            const necks = shown.preview.coastline_sensitivity?.sensitive;
            checks.innerHTML += `<li class="preview-basis"><span>≈</span>${escapeHtml(
              t('This is a quick preview. Building adds erosion, finer coasts and the real climate, and the finished world is measured again.'))}${
              necks ? ` ${escapeHtml(t('Some land here meets at narrow necks, so the finished coasts may join or part a few landmasses.'))}` : ''}</li>`;
          }
        }
        const stories = node('create-choose-stories');
        if (stories) {
          stories.innerHTML = (shown?.story_affordances || []).map(story =>
            `<li>${escapeHtml(story)}</li>`).join('');
        }
        const note = node('create-choose-note');
        if (note) {
          const decision = world ? state.candidateCuration?.[String(world.choice_id ?? world.seed)] || {} : {};
          const taste = world?.taste?.applied ? world.taste.explanation : '';
          const text = decision.rejected
            ? (decision.reason ? t('Rejected: {reason}', { reason: decision.reason }) : t('Rejected'))
            : decision.note || taste || '';
          note.textContent = text;
          note.hidden = !text;
        }
        const quick = node('btn-quick-preview');
        if (quick) quick.hidden = kind !== 'seed';
        const look = node('btn-choose-preview');
        if (look) {
          look.hidden = kind !== 'candidate';
          if (world && look.dataset) look.dataset.seed = String(world.choice_id ?? world.seed);
        }
        context.shape?.sync(kind, subject, seedValue());
        view?.syncChoose?.(kind, world);
        return kind;
      }

      function sync() {
        if (!initialized || syncing) return null;
        syncing = true;
        try {
          const compareOpen = Boolean(state.candidateCompareOpen);
          const variationsOpen = !compareOpen && Boolean(state.candidateVariationPanelOpen);
          const shown = viewName();
          renderHead(shown, compareOpen, variationsOpen);
          renderRail(shown, compareOpen);
          if (compareOpen) results.renderCompare?.({ notify: false });
          view?.syncCandidates?.();
          return renderChoose();
        } finally {
          syncing = false;
        }
      }

      async function copySeed() {
        const button = node('btn-copy-chosen-seed');
        const text = node('create-chosen-seed')?.textContent || '';
        if (!text) return false;
        try {
          await copyText(text);
          if (button) {
            button.textContent = t('Copied');
            if (copyTimer) win.clearTimeout?.(copyTimer);
            copyTimer = win.setTimeout?.(() => { button.textContent = t('Copy'); }, 1600);
          }
          return true;
        } catch (_error) {
          // No clipboard (an insecure origin): select it for the author.
          const range = doc.createRange?.();
          const output = node('create-chosen-seed');
          if (range && output) {
            range.selectNodeContents(output);
            const selection = win.getSelection?.();
            selection?.removeAllRanges?.();
            selection?.addRange?.(range);
          }
          return false;
        }
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        context.shape?.init();
        syncResponsivePanels();
        listen(win, 'resize', () => { syncResponsivePanels(); sync(); });
        const fold = node('btn-fold-candidate-results');
        listen(fold, 'click', () => {
          if (state.isScanning) return;
          win.atlasAppSettings?.set?.({ workspace: {
            candidateResultsFolded: fold.getAttribute('aria-expanded') === 'true',
          } });
          sync();
        });
        listen(win, 'atlas:preferences-changed', () => sync());
        listen(elements.seedGrid, 'keydown', onGridKey);
        // A card, or a column of the comparison, is the choosing gesture.
        const onPick = event => {
          const pick = event.target?.closest?.('.candidate-pick, .compare-pick');
          if (pick) select(pick.dataset.seed);
        };
        listen(elements.seedGrid, 'click', onPick);
        listen(node('compare-grid'), 'click', event => {
          const check = event.target?.closest?.('.compare-check');
          if (check) {
            if (select(check.dataset.seed)) goOn();
          } else onPick(event);
        });
        listen(node('btn-candidates-back'), 'click', back);
        listen(node('btn-open-compare'), 'click', () =>
          (state.candidateCompareOpen ? closeCompare() : openCompare()));
        listen(node('btn-variation-controls'), 'click', () =>
          (state.candidateVariationPanelOpen ? closeVariations() : openVariations()));
        // The way on chooses again first, so a seed field that drifted (a
        // saved world opened meanwhile) is the chosen world's before Choose.
        listen(continueButton(), 'click', () => {
          const world = selected();
          if (world) select(world.choice_id ?? world.seed);
        });
        listen(node('btn-copy-chosen-seed'), 'click', copySeed);
        const depth = node('candidate-search-depth');
        const budget = node('brief-budget');
        listen(depth, 'change', () => {
          if (!budget) return;
          budget.value = depth.value;
          const Event = win.Event || globalThis.Event;
          if (Event) budget.dispatchEvent?.(new Event('change', { bubbles: true }));
        });
        listen(budget, 'change', () => {
          if (depth && depth.value !== budget.value) depth.value = budget.value;
        });
        listen(elements.headerSeedInput, 'input', () => sync());
        listen(win, 'atlas:interface-language-changed', () => sync());
        // Opening the last world on start writes its seed into the field;
        // the chosen candidate takes it back once the app is ready.
        listen(win, 'atlas:ready', () => {
          syncGenerationAction();
          sync();
        });
        sync();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        if (copyTimer) win.clearTimeout?.(copyTimer);
        listeners.splice(0).forEach(([target, type, handler]) =>
          target.removeEventListener?.(type, handler));
      }

      const controller = Object.freeze({
        acceptedShape: (...args) => context.shape?.accepted(...args),
        init,
        dispose,
        select,
        selectionDropped,
        openCompare,
        closeCompare,
        openVariations,
        closeVariations,
        showMatches,
        back,
        sync,
        renderChoose,
        copySeed,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, NOT_CHOSEN, STALE, TOO_FEW };
  }));
