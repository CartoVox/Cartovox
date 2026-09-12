/* Atlas Studio candidate search, cards, curation and comparison surfaces. */
(function attachAtlasCandidateResults(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidateResults = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function candidateResultsModule() {
    'use strict';

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value));
      const renderProductState = context.renderProductState || (() => {});
      const collectBrief = context.collectBrief || (() => null);
      const generationSeedValue = context.generationSeedValue || (() => null);
      const renderCreateContract = context.renderCreateContract || (() => {});
      const collectSettingsOverrides = context.collectSettingsOverrides
        || (() => ({}));
      const buildTasteProfile = context.buildTasteProfile || (() => ({}));
      const saveWorkspace = context.saveWorkspace || (() => true);
      const renderTaste = context.renderTaste || (() => {});
      const searchSummary = context.searchSummary || (() => '');
      const tasteExample = context.tasteExample || (() => null);
      const announce = context.announce || (() => {});
      const requestTextInput = context.requestTextInput || (async () => null);
      const figure = context.figure || (() => '');
      const value = context.value || (() => '—');
      const rounded = context.rounded || (() => '—');
      const displayUnit = context.displayUnit || (() => '—');
      const generationAction = context.generationAction
        || (() => ({ label: 'Generate full world' }));
      const interactionState = context.interactionState;
      const logError = context.logError || (() => {});
      let initialized = false;
      let searchVersion = 0;
      let curationVersion = 0;

      function init() {
        initialized = true;
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        searchVersion += 1;
        curationVersion += 1;
        state.isScanning = false;
        elements.seedScanStatus?.classList?.add('hidden');
      }

      /* A measured search used to finish below the fold. The result grid is
         the consequence of the action, so move focus there immediately. */
      function reveal() {
        const grid = elements.seedGrid || doc.getElementById?.('seed-grid');
        if (!grid || !state.candidateWorlds?.length) return false;
        grid.scrollIntoView?.({ block: 'start', behavior: 'auto' });
        const first = grid.querySelector?.(
          '.candidate-card button, .candidate-card a');
        first?.focus?.({ preventScroll: true });
        return true;
      }

      async function search(count = 6, baseSeed = null) {
        if (!initialized || state.isScanning) return null;
        const contractSeed = generationSeedValue();
        if (baseSeed === null && contractSeed === null) {
          renderCreateContract();
          elements.headerSeedInput?.focus?.();
          return null;
        }
        const version = ++searchVersion;
        state.isScanning = true;
        elements.seedScanStatus?.classList?.remove('hidden');
        if (elements.seedScanStatus?.dataset) {
          elements.seedScanStatus.dataset.interactionState = 'loading';
        }
        const brief = collectBrief();
        const budget = parseInt(
          doc.getElementById?.('brief-budget')?.value || '36', 10);
        if (elements.scanStatusText) {
          elements.scanStatusText.textContent = baseSeed === null
            ? `Searching ${budget} structures for ${count} strong, distinct matches…`
            : `Building ${count} controlled variations around seed ${baseSeed}…`;
        }

        try {
          const endpoint = baseSeed === null ? '/api/search' : '/api/variations';
          const payload = baseSeed === null
            ? {
              brief, count, budget, search_seed: contractSeed,
              width: 240, height: 120,
              overrides: collectSettingsOverrides(),
              taste_profile: buildTasteProfile(),
            }
            : {
              brief, count, parent_seed: baseSeed, width: 240, height: 120,
              overrides: collectSettingsOverrides(),
              taste_profile: buildTasteProfile(),
            };
          const response = await request(endpoint, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          if (!response.ok) {
            throw new Error(`search returned ${response.status}`);
          }
          const data = await response.json();
          if (!initialized || version !== searchVersion) return null;
          state.searchResult = data;
          state.candidateWorlds = data.results || [];
          // Seed-keyed decisions deliberately survive a rerun.
          saveWorkspace();
          render(state.candidateWorlds);
          reveal();
          const summary = doc.getElementById?.('candidate-search-summary');
          if (summary) summary.textContent = searchSummary(data);
          renderTaste();
          const conflicts = data.search_contract?.conflicts || [];
          if (conflicts.length) {
            const control = doc.getElementById?.('brief-must-have');
            control?.scrollIntoView?.({ block: 'center' });
            control?.focus?.({ preventScroll: true });
            announce('warning', 'Resolve conflicting checks', conflicts.join(' '),
              'Edit Must have or Avoid, then search again.');
          } else announce(
            'completed',
            'Candidate shortlist ready',
            `${state.candidateWorlds.length} measured candidate${
              state.candidateWorlds.length === 1 ? '' : 's'} are saved in this browser.`,
            'Preview a candidate, compare at least two, or generate the world you want to keep.',
          );
          const messages = doc.getElementById?.('brief-messages');
          if (messages) {
            messages.innerHTML = (data.messages || []).map(item =>
              `<p class="brief-message ${escapeHtml(item.level)}">${
                escapeHtml(item.message)}</p>`).join('');
          }
          return data;
        } catch (error) {
          if (!initialized || version !== searchVersion) return null;
          logError('Batch scan failed:', error);
          renderProductState(elements.seedGrid, {
            kind: 'failed',
            title: 'Candidate search did not finish',
            detail: error.message,
            recovery: 'Your brief, constraints, and generation settings are '
              + 'unchanged. Check that Studio is still running, then try the '
              + 'search again.',
            action: {
              label: 'Return to search controls',
              className: 'route-step',
              dataset: {
                routeStep: 'explorer', routeElement: 'btn-roll-batch',
              },
            },
          });
          return null;
        } finally {
          if (initialized && version === searchVersion) {
            state.isScanning = false;
            elements.seedScanStatus?.classList?.add('hidden');
          }
        }
      }

      /* The percentage is of measured constraints: the archetype's shape
         checks and any scored author rules. It is not the whole premise.
         Cues the thesis reader found but the author has not applied, and
         wishes nothing measures, are said beside it rather than folded in. */
      function unappliedCues() {
        return Number(state.briefReading?.conflict_count || 0);
      }

      function contractBadge(contract) {
        const score = value(contract?.score, '%');
        const inferredReviews = (contract?.checks || [])
          .filter(check => check?.scored === false).length;
        const reviews = Number(
          contract?.review_required_count || inferredReviews || 0);
        const cues = Number(contract?.unapplied_cue_count ?? unappliedCues());
        const tail = cues ? ` · ${cues} thesis cue${cues === 1 ? '' : 's'} not applied` : '';
        const failures = (contract?.checks || []).filter(check => check.hard && check.passed === false);
        const miss = failures.find(check => check.source === 'author') || failures[0];
        if (miss) return `Must-have missed: ${miss.actual || miss.label}; wanted ${miss.target}${tail}`;
        if (reviews > 0 || contract?.fully_evaluated === false) {
          const count = reviews || 1;
          return `Measured ${score} · ${count} author review${
            count === 1 ? '' : 's'}${tail}`;
        }
        return `${contract?.passed ? 'Measured constraints satisfied'
          : 'Measured constraints partly met'} · ${score}${tail}`;
      }

      function contractTone(contract) {
        if (contract?.passed === false) return 'failed';
        return contract?.status === 'review' || contract?.status === 'near'
          || Number(contract?.unapplied_cue_count ?? unappliedCues()) > 0
          ? 'review' : 'match';
      }

      function cardMarkup(world) {
        const stats = world.stats || {};
        const metrics = world.metrics || {};
        const contract = world.contract || {};
        const checked = state.compareSeeds.has(Number(world.seed));
        const decision = state.candidateCuration[String(world.seed)] || {};
        const taste = world.taste || {};
        const checks = (contract.checks || []).map(check =>
          `<li class="${check.scored === false
            ? 'unscored' : (check.passed ? 'pass' : 'miss')}"><span>${
            check.scored === false ? '?' : (check.passed ? '✓' : '!')}</span>${
            escapeHtml(check.label)}${check.actual ? ` — ${escapeHtml(check.actual)}` : ''} <em>${escapeHtml(check.target)}</em></li>`
        ).join('');
        const stories = (world.story_affordances || []).map(item =>
          `<li>${escapeHtml(item)}</li>`).join('');
        const seed = escapeHtml(world.seed);
        const preset = escapeHtml(world.preset || '');
        const thumbnail = escapeHtml(world.thumbnail || '');
        const continentCount = Number.isFinite(Number(stats.continent_count))
          ? Number(stats.continent_count) : 0;
        return `
          <article class="world-card candidate-card ${
            checked ? 'selected-compare' : ''} ${
            decision.rejected ? 'candidate-rejected' : ''}" data-seed="${seed}">
            <div class="card-media">
              <button class="card-media-open" type="button"
                      aria-label="Preview candidate #${seed}"
                      data-ui-action="candidate-inspect" data-seed="${seed}">
                ${world.thumbnail
                  ? `<img src="${thumbnail}" alt="">`
                  : '<span class="candidate-image-missing">Preview image expired<br><small>Preview to rebuild it</small></span>'}
                <span class="contract-badge ${
                  contractTone(contract)}">${
                  escapeHtml(contractBadge(contract))}</span>
                <span class="candidate-preview-note">Approximate structural preview</span>
              </button>
              <button class="card-fav ${decision.favorite ? 'starred' : ''}"
                      type="button"
                      aria-label="${decision.favorite
                        ? 'Remove favourite' : 'Favourite candidate'}"
                      title="${decision.favorite
                        ? 'Remove favourite' : 'Favourite candidate'}"
                      data-ui-action="candidate-curate" data-seed="${seed}"
                      data-curation-action="favorite"><svg class="icon"><use href="#i-star"/></svg></button>
            </div>
            <div class="card-body">
              <div class="card-title-row">
                <h3 class="card-title" title="Share of this world's land area held by its single largest landmass">${
                  continentCount} ${
                  continentCount === 1 ? 'continent' : 'continents'} · ${
                  escapeHtml(value(Math.round((Number(
                    metrics.largest_land_share) || 0) * 100), '%'))} of land in largest</h3>
                <span class="card-sub">#${seed}</span>
              </div>
              <ul class="contract-checks">${checks}</ul>
              <ul class="story-affordances">${stories}</ul>
              ${decision.note
                ? `<p class="candidate-note"><strong>Author note:</strong> ${escapeHtml(decision.note)}</p>`
                : ''}
              ${decision.rejected
                ? `<p class="candidate-reason"><strong>Rejected:</strong> ${escapeHtml(decision.reason || 'No reason recorded')}</p>`
                : ''}
              ${taste.applied
                ? `<p class="candidate-taste ${Number(taste.affinity) > .12
                  ? 'is-positive' : Number(taste.affinity) < -.12
                    ? 'is-negative' : ''}"><strong>Taste signal:</strong> ${
                  escapeHtml(taste.explanation || '')}<span>${
                  Number(taste.bonus) > 0 ? '+' : ''}${
                  escapeHtml(value(taste.bonus))} ranking</span></p>`
                : ''}
              <div class="figures compact-figures">
                ${figure('Land', value(stats.land_fraction_pct, '%'))}
                ${figure('Islands', value(
                  metrics.island_count ?? stats.island_count))}
                ${figure('Inner seas', displayUnit(
                  'million-area-km2', metrics.inland_sea_area_mkm2, 2))}
              </div>
              <div class="card-actions">
                <button class="btn btn-primary" data-ui-action="candidate-inspect"
                        data-seed="${seed}">Preview</button>
                <label class="compare-choice">
                  <input type="checkbox" ${checked ? 'checked' : ''}
                         data-ui-action="candidate-compare" data-seed="${seed}">
                  <span>Compare</span>
                </label>
                <details class="candidate-more"><summary>More</summary><div>
                  <button class="btn btn-ghost" data-ui-action="candidate-curate"
                          data-seed="${seed}" data-curation-action="note">Add note</button>
                  <button class="btn btn-ghost ${
                    decision.rejected ? 'danger-soft' : ''}"
                          data-ui-action="candidate-curate" data-seed="${seed}"
                          data-curation-action="reject">${
                    decision.rejected ? 'Restore candidate' : 'Reject candidate'}</button>
                </div></details>
                <button class="btn btn-primary candidate-generate"
                        data-ui-action="candidate-generate" data-seed="${seed}"
                        data-preset="${preset}">${
                  escapeHtml(generationAction().label)}</button>
              </div>
            </div>
          </article>`;
      }

      function render(worlds) {
        if (!worlds || !worlds.length) {
          const conflicts = state.searchResult?.search_contract?.conflicts || [];
          renderProductState(elements.seedGrid, {
            kind: 'empty',
            title: conflicts.length ? 'Resolve conflicting checks' : 'No candidate met every must-have',
            detail: conflicts.length ? conflicts.join(' ') : 'The search completed, but none of the measured worlds '
              + 'satisfied this brief strongly enough.',
            recovery: conflicts.length ? 'Keep one exact count in Must have and remove any Avoid rule that forbids it.'
              : 'Relax one must-have or increase search depth; your current brief remains unchanged until you edit it.',
            action: {
              label: 'Review the brief',
              className: 'route-step',
              dataset: {
                routeStep: 'explorer', routeElement: 'brief-must-have',
              },
            },
          });
          return [];
        }
        let visible = worlds.slice().filter(world => {
          const decision = state.candidateCuration[String(world.seed)] || {};
          if (state.candidateFilter === 'favorites') return !!decision.favorite;
          if (state.candidateFilter === 'kept') return !decision.rejected;
          if (state.candidateFilter === 'rejected') return !!decision.rejected;
          return true;
        });
        visible.sort((left, right) => {
          if (state.candidateSort === 'diversity') {
            return Number(right.nearest_selected_distance || 0)
              - Number(left.nearest_selected_distance || 0);
          }
          if (state.candidateSort === 'land') {
            return Number(right.stats?.land_fraction_pct || 0)
              - Number(left.stats?.land_fraction_pct || 0);
          }
          if (state.candidateSort === 'seed') {
            return Number(left.seed) - Number(right.seed);
          }
          return Number(right.contract?.passed === true) - Number(left.contract?.passed === true)
            || Number(right.quality_score || right.contract?.score || 0)
            - Number(left.quality_score || left.contract?.score || 0);
        });
        if (!visible.length) {
          renderProductState(elements.seedGrid, {
            kind: 'empty',
            title: 'No candidates match this filter',
            detail: 'The shortlist is still saved; this view has no matching '
              + 'candidates.',
            recovery: 'Show every candidate to return to the complete shortlist.',
            action: {
              label: 'Show all candidates',
              className: 'btn btn-primary',
              dataset: { uiAction: 'reset-candidate-filter' },
            },
          });
          return [];
        }
        if (elements.seedGrid) {
          elements.seedGrid.innerHTML = visible.map(cardMarkup).join('');
        }
        return visible;
      }

      function toggleCompare(seed) {
        const numericSeed = Number(seed);
        if (!Number.isFinite(numericSeed)) return false;
        if (state.compareSeeds.has(numericSeed)) {
          state.compareSeeds.delete(numericSeed);
        } else if (state.compareSeeds.size < 6) {
          state.compareSeeds.add(numericSeed);
        }
        if (elements.compareCount) {
          elements.compareCount.textContent = state.compareSeeds.size;
        }
        saveWorkspace();
        render(state.candidateWorlds);
        renderCompare();
        return state.compareSeeds.has(numericSeed);
      }

      async function curate(seed, action) {
        const version = ++curationVersion;
        const numericSeed = Number(seed);
        if (!Number.isFinite(numericSeed)) return false;
        const key = String(numericSeed);
        const decision = Object.assign({}, state.candidateCuration[key] || {});
        const candidate = state.candidateWorlds.find(
          item => Number(item.seed) === numericSeed);
        if (candidate?.metrics) decision.example = tasteExample(candidate);
        if (action === 'favorite') {
          decision.favorite = !decision.favorite;
          if (decision.favorite) {
            decision.rejected = false;
            decision.reason = '';
          }
        } else if (action === 'note') {
          const note = await requestTextInput({
            title: `Note for candidate #${seed}`,
            description: 'What do you want to remember about this world?',
            initial: decision.note || '',
            confirmLabel: 'Save note',
            multiline: true,
          });
          if (note === null || !initialized || version !== curationVersion) {
            return false;
          }
          decision.note = note.trim();
        } else if (action === 'reject') {
          if (decision.rejected) {
            decision.rejected = false;
            decision.reason = '';
          } else {
            const reason = await requestTextInput({
              title: `Reject candidate #${seed}`,
              description: 'Why is this world not right? This helps future '
                + 'searches avoid circling back to it.',
              initial: decision.reason || '',
              confirmLabel: 'Reject candidate',
              multiline: true,
            });
            if (reason === null || !initialized || version !== curationVersion) {
              return false;
            }
            decision.rejected = true;
            decision.favorite = false;
            decision.reason = reason.trim();
            state.compareSeeds.delete(numericSeed);
          }
        } else {
          return false;
        }
        if (!initialized || version !== curationVersion) return false;
        state.candidateCuration[key] = decision;
        saveWorkspace();
        if (elements.compareCount) {
          elements.compareCount.textContent = state.compareSeeds.size;
        }
        render(state.candidateWorlds);
        renderCompare();
        renderTaste();
        return true;
      }

      function renderCompare() {
        renderTray();
        const container = doc.getElementById?.('compare-grid');
        if (!container) return [];
        const selected = (state.candidateWorlds || []).filter(item =>
          state.compareSeeds.has(Number(item.seed)));
        if (!selected.length) {
          renderProductState(container, {
            kind: 'empty',
            title: 'No candidates selected for comparison',
            detail: 'Choose two to six candidates so their maps, contract '
              + 'checks, and story affordances can align here.',
            recovery: 'Your shortlist and notes remain in Create.',
            action: {
              label: 'Open the shortlist',
              className: 'btn btn-primary',
              dataset: { openTab: 'explorer' },
            },
          });
          return [];
        }
        container.innerHTML = selected.map(item => {
          const metrics = item.metrics || {};
          const contract = item.contract || {};
          const decision = state.candidateCuration[String(item.seed)] || {};
          const seed = escapeHtml(item.seed);
          const preset = escapeHtml(item.preset || '');
          const thumbnail = escapeHtml(item.thumbnail || '');
          return `<article class="compare-column">
            ${item.thumbnail
              ? `<img src="${thumbnail}" alt="Candidate ${seed}">`
              : '<div class="candidate-image-missing">Preview image expired</div>'}
            <div class="compare-column-body">
              <div class="card-title-row"><h2>#${seed}</h2>
                <span class="contract-badge ${
                  contractTone(contract)}">${
                  escapeHtml(contractBadge(contract))}</span></div>
              <button type="button" class="text-btn compare-remove"
                      data-ui-action="candidate-compare" data-seed="${seed}">Remove from comparison</button>
              <div class="card-actions compare-primary-actions">
                <button class="btn btn-primary" data-ui-action="candidate-inspect"
                        data-seed="${seed}">Preview</button>
                <button class="btn btn-ghost candidate-generate"
                        data-ui-action="candidate-generate" data-seed="${seed}"
                        data-preset="${preset}">${
                  escapeHtml(generationAction().label)}</button>
              </div>
              <dl class="compare-facts">
                <dt>Major continents</dt><dd>${
                  escapeHtml(value(metrics.major_continent_count))}</dd>
                <dt title="Share of this world's land area held by its single largest landmass">Land in largest landmass</dt><dd>${
                  escapeHtml(value(Math.round(
                    (Number(metrics.largest_land_share) || 0) * 100), '%'))}</dd>
                <dt>Substantial islands</dt><dd>${
                  escapeHtml(value(metrics.island_count))}</dd>
                <dt>Enclosed seas</dt><dd>${escapeHtml(displayUnit(
                  'million-area-km2', metrics.inland_sea_area_mkm2, 2))}</dd>
                <dt>Coast complexity index</dt><dd>${
                  escapeHtml(rounded(metrics.coast_complexity, 1))}</dd>
              </dl>
              <p class="compare-scale-help">Coast complexity is coastline length divided by √land area; higher values mean a more broken coast.</p>
              <h3>Why it may be worth writing</h3>
              <ul class="story-affordances">${
                (item.story_affordances || []).map(story =>
                  `<li>${escapeHtml(story)}</li>`).join('')}</ul>
              ${decision.note
                ? `<p class="candidate-note"><strong>Author note:</strong> ${escapeHtml(decision.note)}</p>`
                : ''}
            </div>
          </article>`;
        }).join('');
        return selected;
      }

      function renderTray() {
        const tray = doc.getElementById?.('shortlist-tray');
        const items = doc.getElementById?.('shortlist-tray-items');
        const compare = doc.getElementById?.('shortlist-tray-compare');
        if (!tray || !items || !compare) return [];
        const seeds = Array.from(state.compareSeeds || []);
        tray.classList.toggle('hidden', seeds.length === 0);
        items.innerHTML = seeds.map(seed => `
          <span class="shortlist-tray-chip">Candidate #${escapeHtml(seed)}
            <button type="button" data-ui-action="candidate-compare"
                    data-seed="${escapeHtml(seed)}"
                    aria-label="Remove candidate #${
                      escapeHtml(seed)} from comparison">×</button>
          </span>`).join('');
        interactionState?.setDisabled?.(
          compare, seeds.length < 2,
          'Select at least two candidates before opening comparison.');
        compare.textContent = seeds.length < 2
          ? 'Choose one more to compare'
          : `Compare ${seeds.length} candidates`;
        return seeds;
      }

      function clearComparison() {
        state.compareSeeds.clear();
        if (elements.compareCount) elements.compareCount.textContent = '0';
        saveWorkspace();
        render(state.candidateWorlds);
        renderCompare();
      }

      function resetFilter() {
        state.candidateFilter = 'all';
        const filter = doc.getElementById?.('candidate-filter');
        if (filter) filter.value = 'all';
        saveWorkspace();
        render(state.candidateWorlds);
      }

      const controller = Object.freeze({
        init,
        dispose,
        reveal,
        search,
        contractBadge,
        cardMarkup,
        render,
        toggleCompare,
        curate,
        renderCompare,
        renderTray,
        clearComparison,
        resetFilter,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
