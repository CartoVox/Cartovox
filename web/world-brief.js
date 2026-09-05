/* Atlas Studio authored World Brief form, starter catalog and autosave. */
(function attachAtlasWorldBrief(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldBrief = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function worldBriefModule() {
    'use strict';

    const WORLD_BRIEF_STORE = 'fantasymap.worldBrief';
    const CHANGE_FIELDS = Object.freeze([
      'brief-thesis', 'brief-story-frame', 'brief-geology-age', 'brief-coasts',
      'brief-land', 'brief-mountains', 'brief-temperature', 'brief-wetness',
      'brief-seasons', 'brief-rivers', 'brief-density', 'brief-maritime',
      'brief-magic', 'brief-magic-source', 'brief-magic-cost',
      'brief-name-length', 'brief-apostrophes', 'brief-family-relation',
      'brief-family-min', 'brief-family-max', 'brief-family-allowed',
      'brief-family-forbidden', 'brief-must-have', 'brief-avoid',
    ]);
    const LIVE_TEXT_FIELDS = Object.freeze([
      'brief-thesis', 'brief-must-have', 'brief-avoid',
    ]);
    const READING_DELAY_MS = 450;
    /* Which control a thesis cue lands in. The archetype is the header
       silhouette, not a brief select, so it goes through the preset path. */
    const CUE_CONTROLS = Object.freeze({
      'climate.temperature': 'brief-temperature',
      'climate.wetness': 'brief-wetness',
      'climate.seasonality': 'brief-seasons',
      'geology.age': 'brief-geology-age',
      'geology.mountains': 'brief-mountains',
      'geology.coasts': 'brief-coasts',
      'civilisation.maritime': 'brief-maritime',
      'civilisation.density': 'brief-density',
      'hydrology.great_rivers': 'brief-rivers',
      'magic.prevalence': 'brief-magic',
    });

    function copy(value) {
      return value == null ? value : JSON.parse(JSON.stringify(value));
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const storage = context.storage || {
        getItem: () => null,
        setItem: () => {},
      };
      const renderContract = context.renderContract || (() => {});
      const reconcileDomestication = context.reconcileDomestication
        || (() => {});
      const updateOverrideCount = context.updateOverrideCount || (() => {});
      const loadCreationChecklist = context.loadCreationChecklist || (() => {});
      const switchTab = context.switchTab || (() => {});
      const adjustGeneratedRecipe = context.adjustGeneratedRecipe || (() => {});
      const logError = context.logError || (() => {});
      const escapeHtml = context.escapeHtml || (value => String(value));
      const applyArchetype = context.applyArchetype || (() => {});
      const requestConfirmation = context.requestConfirmation || (async () => true);
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const listeners = [];
      let initialized = false;
      let loadVersion = 0;
      let readingTimer = null;
      let readingVersion = 0;
      let lastReading = null;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function save() {
        if (!state.activeBrief) return true;
        try {
          storage.setItem(WORLD_BRIEF_STORE, JSON.stringify(state.activeBrief));
          state.briefSaveFailed = false;
          return true;
        } catch (error) {
          state.briefSaveFailed = true;
          return false;
        }
      }

      function syncFamilyRange() {
        const relation = doc.getElementById?.('brief-family-relation');
        const oneFamily = relation?.value === 'one_family';
        [['brief-family-min', '2'], ['brief-family-max', '4']]
          .forEach(([id, fallback]) => {
            const node = doc.getElementById?.(id);
            if (!node) return;
            if (oneFamily) {
              if (node.value !== '1') node.dataset.previousValue = node.value;
              node.value = '1';
              node.disabled = true;
            } else {
              node.disabled = false;
              if (node.value === '1') {
                node.value = node.dataset.previousValue || fallback;
                delete node.dataset.previousValue;
              }
            }
          });
      }

      function fill(brief) {
        if (!brief) return;
        // Dynamic language options must exist before restoring selections.
        context.prepareOptions?.(brief);
        const set = (id, value) => {
          const node = doc.getElementById?.(id);
          if (node && value != null) node.value = value;
        };
        const setMany = (id, values) => {
          const selected = new Set(values || []);
          (doc.querySelectorAll?.(`#${id} option`) || []).forEach(option => {
            option.selected = selected.size
              ? selected.has(option.value)
              : option.value === '';
          });
        };
        set('brief-thesis', brief.thesis || '');
        set('brief-story-frame', brief.story_frame || 'epic');
        set('brief-geology-age', brief.geology?.age || 'mature');
        set('brief-coasts', brief.geology?.coasts || 'varied');
        const land = brief.topology?.land_fraction || [.26, .36];
        const landMid = (Number(land[0]) + Number(land[1])) / 2;
        set('brief-land', landMid < .28
          ? 'low' : (landMid > .33 ? 'high' : 'balanced'));
        set('brief-mountains', brief.geology?.mountains || 'prominent');
        set('brief-temperature', brief.climate?.temperature || 'temperate');
        set('brief-wetness', brief.climate?.wetness || 'varied');
        set('brief-seasons', brief.climate?.seasonality || 'varied');
        set('brief-rivers', brief.hydrology?.great_rivers || 'several');
        set('brief-density', brief.civilisation?.density || 'balanced');
        set('brief-maritime', brief.civilisation?.maritime || 'mixed');
        const domestication = doc.getElementById?.(
          'brief-domestication-hearths');
        if (domestication) {
          // Missing in old briefs means off. Never infer consent in migration.
          domestication.checked =
            brief.civilisation?.use_domestication_hearths === true;
          reconcileDomestication();
        }
        set('brief-magic', brief.magic?.prevalence || 'rare');
        set('brief-magic-source', brief.magic?.source || 'geological');
        set('brief-magic-cost', brief.magic?.cost || 'high');
        set('brief-name-length', String(brief.naming?.max_syllables || 4));
        set('brief-apostrophes', brief.naming?.apostrophes || 'rare');
        const familyCount = brief.naming?.family_count || [2, 4];
        set('brief-family-relation', brief.naming?.family_relation
          || (brief.naming?.related_languages === false
            ? 'varied_world' : 'related_cluster'));
        set('brief-family-min', String(familyCount[0] || 2));
        set('brief-family-max', String(familyCount[1] || 4));
        setMany('brief-family-allowed', brief.naming?.allowed_families || []);
        setMany('brief-family-forbidden', brief.naming?.forbidden_families || []);
        syncFamilyRange();
        set('brief-must-have', (brief.must_have || [])
          .map(value => typeof value === 'string' ? value : value.rule)
          .join(', '));
        set('brief-avoid', (brief.avoid || [])
          .map(value => typeof value === 'string' ? value : value.rule)
          .join(', '));
        context.onFilled?.(brief);
      }

      function applyStarter(archetype, overwriteCreativeFields = true) {
        const starter = (state.briefStarters || [])
          .find(item => item.id === archetype);
        if (!starter) {
          state.activeBrief = state.activeBrief || { topology: { archetype } };
          state.activeBrief.topology = Object.assign(
            {}, state.activeBrief.topology, { archetype });
          return state.activeBrief;
        }
        if (overwriteCreativeFields || !state.activeBrief) {
          state.activeBrief = copy(starter.brief);
        } else {
          const next = copy(starter.brief);
          // A new silhouette must not erase the author's creative contract.
          next.thesis = state.activeBrief.thesis || '';
          next.story_frame = state.activeBrief.story_frame || next.story_frame;
          ['geology', 'climate', 'hydrology', 'civilisation', 'magic', 'naming']
            .forEach(key => {
              next[key] = Object.assign(
                next[key] || {}, state.activeBrief[key] || {});
            });
          next.must_have = state.activeBrief.must_have || [];
          next.avoid = state.activeBrief.avoid || [];
          next.author_notes = state.activeBrief.author_notes || '';
          state.activeBrief = next;
        }
        fill(state.activeBrief);
        save();
        return state.activeBrief;
      }

      function collect() {
        syncFamilyRange();
        const val = id => doc.getElementById?.(id)?.value || '';
        const list = id => val(id).split(',')
          .map(item => item.trim()).filter(Boolean);
        const selected = id => Array.from(
          doc.getElementById?.(id)?.selectedOptions || [],
          option => option.value).filter(Boolean);
        const base = state.activeBrief || {};
        const landRanges = {
          low: [.18, .27], balanced: [.26, .36], high: [.34, .45],
        };
        state.activeBrief = Object.assign({}, base, {
          schema_version: 2,
          thesis: val('brief-thesis'),
          story_frame: val('brief-story-frame') || 'epic',
          topology: Object.assign({}, base.topology || {}, {
            archetype: state.activePreset,
            land_fraction: landRanges[val('brief-land')] || [.26, .36],
          }),
          geology: Object.assign({}, base.geology || {}, {
            age: val('brief-geology-age'),
            coasts: val('brief-coasts'),
            mountains: val('brief-mountains'),
          }),
          climate: Object.assign({}, base.climate || {}, {
            temperature: val('brief-temperature'),
            wetness: val('brief-wetness'),
            seasonality: val('brief-seasons'),
          }),
          hydrology: Object.assign({}, base.hydrology || {}, {
            great_rivers: val('brief-rivers'),
          }),
          civilisation: Object.assign({}, base.civilisation || {}, {
            density: val('brief-density'),
            maritime: val('brief-maritime'),
            use_domestication_hearths:
              !!doc.getElementById?.('brief-domestication-hearths')?.checked,
          }),
          magic: Object.assign({}, base.magic || {}, {
            prevalence: val('brief-magic'),
            source: val('brief-magic-source'),
            cost: val('brief-magic-cost'),
          }),
          naming: Object.assign({}, base.naming || {}, {
            max_syllables: parseInt(val('brief-name-length') || '4', 10),
            apostrophes: val('brief-apostrophes'),
            family_relation: val('brief-family-relation') || 'related_cluster',
            family_count: val('brief-family-relation') === 'one_family'
              ? [1, 1]
              : [parseInt(val('brief-family-min') || '2', 10),
                 parseInt(val('brief-family-max') || '4', 10)],
            allowed_families: selected('brief-family-allowed'),
            forbidden_families: selected('brief-family-forbidden'),
          }),
          must_have: list('brief-must-have')
            .map(rule => ({ rule, priority: 'must' })),
          avoid: list('brief-avoid')
            .map(rule => ({ rule, priority: 'avoid' })),
        });
        save();
        renderContract();
        return state.activeBrief;
      }

      async function load() {
        const version = ++loadVersion;
        try {
          const response = await request('/api/briefs');
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || 'could not load World Brief starters');
          }
          if (!initialized || version !== loadVersion) return null;
          state.briefStarters = data.briefs || [];
          let saved = null;
          try {
            saved = storage.getItem(WORLD_BRIEF_STORE);
          } catch (error) {
            state.briefSaveFailed = true;
          }
          if (saved) {
            try {
              state.activeBrief = JSON.parse(saved);
            } catch (error) { /* malformed old autosave falls back to starter */ }
          }
          if (!state.activeBrief) applyStarter(state.activePreset, true);
          else fill(state.activeBrief);
          scheduleReading();
          return state.activeBrief;
        } catch (error) {
          if (initialized && version === loadVersion) {
            logError('Could not load world brief starters:', error);
          }
          return null;
        }
      }

      /* ---- the thesis reading ------------------------------------------- */

      function scheduleReading() {
        if (readingTimer) cancel(readingTimer);
        readingTimer = schedule(() => {
          readingTimer = null;
          readThesis();
        }, READING_DELAY_MS);
      }

      function renderReading(host, data) {
        if (!host) return;
        const plan = data.search_contract || {};
        const checks = plan.checks || [];
        const measured = checks.filter(check => check.scored);
        const review = checks.filter(check => !check.scored);
        const method = measured.find(check => check.method)?.method;
        const searchContract = checks.length ? `
          <details class="thesis-search-contract" open>
            <summary><strong>Search checks</strong> · ${measured.length} measurable · ${review.length} for your review</summary>
            <ul>${checks.map(check => `<li><strong>${check.scored
              ? ({must:'Must have', prefer:'Prefer', avoid:'Avoid'}[check.mode] || 'Check')
              : 'Your review'}:</strong> ${escapeHtml(check.label)}${check.scored
              ? ` <span>(${escapeHtml(check.target)})</span>` : ''}</li>`).join('')}</ul>
            ${method ? `<p>${escapeHtml(method)}</p>` : ''}
            <p>${escapeHtml(plan.note || '')}</p>
            ${(plan.conflicts || []).map(message => `<p class="brief-message error" role="alert">${escapeHtml(message)}</p>`).join('')}
          </details>` : '';
        if (data.strength === 'empty') {
          host.innerHTML = '<p class="thesis-reading-empty">Two or three sentences: '
            + 'what the world is, what is scarce or contested, and what the map '
            + 'must show. <button type="button" class="text-btn" data-thesis-example>'
            + 'Use an example</button></p>' + searchContract;
          return;
        }
        const strength = { thin: 'Thin', workable: 'Workable', strong: 'Strong' }[
          data.strength] || 'Read';
        const cues = (data.cues || []).map(cue => `
          <li class="thesis-cue ${cue.agrees ? 'agrees' : 'differs'}">
            <span>“${escapeHtml(cue.evidence)}” reads as ${escapeHtml(cue.label)}</span>
            ${cue.agrees
              ? '<em>set</em>'
              : `<button type="button" class="text-btn" data-thesis-apply="${
                escapeHtml(cue.field)}" data-thesis-value="${escapeHtml(cue.value)}">${cue.field === 'must_have.continent_count'
                  ? (cue.current?.length ? 'Replace check' : 'Apply check') : 'Apply'}</button>`}
          </li>`).join('');
        const conflicts = Number(data.conflict_count) || 0;
        host.innerHTML = `
          <div class="thesis-reading-head">
            <strong>${strength} thesis</strong>
            <span>${data.word_count} word${data.word_count === 1 ? '' : 's'} · ${
              (data.cues || []).length} cue${(data.cues || []).length === 1 ? '' : 's'} read${
              conflicts ? ` · ${conflicts} differ${conflicts === 1 ? 's' : ''} from the controls` : ''}</span>
            ${conflicts > 1 ? '<button type="button" class="text-btn" data-thesis-apply-all>Apply all</button>' : ''}
          </div>
          ${cues ? `<ul class="thesis-cues">${cues}</ul>` : ''}
          ${searchContract}
          ${(data.advice || []).length
            ? `<ul class="thesis-advice">${data.advice.map(line =>
              `<li>${escapeHtml(line)}</li>`).join('')}</ul>` : ''}`;
      }

      async function readThesis() {
        const host = doc.getElementById?.('brief-thesis-reading');
        if (!host || !request) return null;
        const thesis = doc.getElementById?.('brief-thesis')?.value || '';
        const version = ++readingVersion;
        try {
          const response = await request('/api/brief/reading', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ thesis, brief: state.activeBrief || null }),
          });
          const data = await response.json();
          if (!initialized || version !== readingVersion) return null;
          if (!response.ok) throw new Error(data.error || 'could not read the thesis');
          lastReading = data;
          state.briefReading = data;
          renderReading(host, data);
          return data;
        } catch (error) {
          if (initialized && version === readingVersion) host.innerHTML = '';
          return null;
        }
      }

      function applyCue(field, value) {
        if (field === 'must_have.continent_count') {
          const cue = lastReading?.cues?.find(row => row.field === field && row.value === value);
          const control = doc.getElementById?.('brief-must-have');
          if (!cue || !control) return false;
          const rules = control.value.split(',').map(rule => rule.trim()).filter(Boolean);
          const replaced = new Set(cue.replace_rules || []);
          control.value = [...new Set([...rules.filter(rule => !replaced.has(rule)),
            cue.label])].join(', ');
        } else if (field === 'topology.archetype') {
          applyArchetype(value);
        } else {
          const control = doc.getElementById?.(CUE_CONTROLS[field] || '');
          if (!control) return false;
          control.value = value;
        }
        collect();
        updateOverrideCount();
        loadCreationChecklist();
        scheduleReading();
        return true;
      }

      function applyAllCues() {
        (lastReading?.cues || [])
          .filter(cue => !cue.agrees)
          .forEach(cue => applyCue(cue.field, cue.value));
      }

      function exampleThesis() {
        const archetype = state.activeBrief?.topology?.archetype
          || state.activePreset || 'balanced';
        const starter = (state.briefStarters || []).find(item => item.id === archetype)
          || (state.briefStarters || [])[0];
        return starter?.example_thesis || '';
      }

      async function useExample() {
        const thesisNode = doc.getElementById?.('brief-thesis');
        const example = exampleThesis();
        if (!thesisNode || !example) return false;
        if (String(thesisNode.value || '').trim()) {
          const confirmed = await requestConfirmation({
            eyebrow: 'World thesis',
            title: 'Replace your thesis with the example?',
            description: 'The example is a worked starting point for the current '
              + 'silhouette. Your current sentences are discarded.',
            confirmLabel: 'Use the example',
          });
          if (!confirmed) return false;
        }
        thesisNode.value = example;
        collect();
        updateOverrideCount();
        loadCreationChecklist();
        scheduleReading();
        return true;
      }

      function onReadingClick(event) {
        const target = event.target;
        const apply = target?.closest?.('[data-thesis-apply]');
        if (apply) {
          applyCue(apply.dataset.thesisApply, apply.dataset.thesisValue);
          return;
        }
        if (target?.closest?.('[data-thesis-apply-all]')) {
          applyAllCues();
          return;
        }
        if (target?.closest?.('[data-thesis-example]')) useExample();
      }

      function onDomesticationChange() {
        collect();
        updateOverrideCount();
        loadCreationChecklist();
      }

      function init() {
        if (initialized) return controller;
        if (!doc.getElementById?.('brief-thesis')) return controller;
        initialized = true;
        CHANGE_FIELDS.forEach(id =>
          listen(doc.getElementById?.(id), 'change', collect));
        // Capture text before a silhouette click can replace focused input.
        LIVE_TEXT_FIELDS.forEach(id =>
          listen(doc.getElementById?.(id), 'input', collect));
        // The reading follows the thesis and the controls it is read against.
        CHANGE_FIELDS.forEach(id =>
          listen(doc.getElementById?.(id), 'change', scheduleReading));
        LIVE_TEXT_FIELDS.forEach(id =>
          listen(doc.getElementById?.(id), 'input', scheduleReading));
        listen(doc.getElementById?.('brief-thesis-reading'), 'click', onReadingClick);
        listen(doc.getElementById?.('btn-brief-example'), 'click', useExample);
        listen(doc.getElementById?.('brief-domestication-hearths'), 'change',
          onDomesticationChange);
        listen(doc.getElementById?.('btn-advanced-settings'), 'click',
          () => switchTab('settings'));
        listen(doc.getElementById?.('btn-generation-adjust'), 'click',
          adjustGeneratedRecipe);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        if (readingTimer) cancel(readingTimer);
        readingTimer = null;
        readingVersion += 1;
        initialized = false;
        loadVersion += 1;
        while (listeners.length) {
          const listener = listeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        readThesis,
        applyCue,
        useExample,
        dispose,
        load,
        applyStarter,
        fill,
        syncFamilyRange,
        collect,
        save,
        state: () => ({
          activeBrief: copy(state.activeBrief),
          starters: copy(state.briefStarters || []),
          saveFailed: Boolean(state.briefSaveFailed),
        }),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
