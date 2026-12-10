/* CartoVox guided creation checklist and generation preflight. */
(function attachAtlasCreationChecklist(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreationChecklist = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function creationChecklistModule() {
    'use strict';

    const CHECKLIST_KEY = 'cartovox.creationChecklist';
    const TRANSIENT_PREFLIGHT_WARNINGS = new Set([
      'large-output', 'long-publication',
    ]);
    const CHECKLIST_SHORT_LABELS = Object.freeze({
      begin: 'Start',
      goal: 'Brief',
      peoples: 'Peoples',
      physical: 'Physical world',
      society: 'Society',
      review: 'Review',
    });
    const PREFLIGHT_NOTICE_MS = 5000;

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const storage = context.storage || {};
      const fetch = context.fetch || (async () => ({
        ok: false,
        status: 503,
        json: async () => ({ error: 'Run details are unavailable.' }),
      }));
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const cssId = context.cssId || (value => String(value));
      // The plan's sentences in the reader's language (web/interface-language.js).
      const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const renderSettingChoiceOptions = context.renderSettingChoiceOptions
        || (() => '');
      const collectSettingsOverrides = context.collectSettingsOverrides
        || (() => ({}));
      const collectAtlasOptions = context.collectAtlasOptions || (() => ({}));
      let lastInputFingerprint = '';
      const route = context.route || {};
      const skipped = context.skipped;
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const EventClass = context.Event;
      const removeListeners = [];
      const pendingTimers = new Set();
      const noticeTimers = new Map();
      const shownPreflightNotices = new Set();
      let initialized = false;
      let disposed = false;
      let loadVersion = 0;
      let checklistTimer = null;

      const checklist = {
        plan: null,
        error: '',
        open: null,
        visited: [],
        expert: false,
        compact: true,
        pending: false,
        refreshQueued: false,
      };

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, name, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler);
        removeListeners.push(() => target.removeEventListener?.(name, handler));
      }

      function defer(callback, delay) {
        let timer = null;
        timer = schedule(() => {
          pendingTimers.delete(timer);
          if (!disposed) callback();
        }, delay);
        pendingTimers.add(timer);
        return timer;
      }

      function cancelTimer(timer) {
        if (timer === null || timer === undefined) return;
        cancel(timer);
        pendingTimers.delete(timer);
      }

      function dispatchChange(control) {
        if (!control?.dispatchEvent || !EventClass) return;
        control.dispatchEvent(new EventClass('change', { bubbles: true }));
      }

      function readChecklistState() {
        try {
          const saved = JSON.parse(storage.getItem?.(CHECKLIST_KEY) || 'null');
          if (!saved || typeof saved !== 'object') return;
          checklist.open = saved.open || null;
          checklist.visited = Array.isArray(saved.visited)
            ? saved.visited.filter(value => typeof value === 'string') : [];
          checklist.expert = !!saved.expert;
          checklist.compact = Object.prototype.hasOwnProperty.call(
            saved, 'compact') ? !!saved.compact : true;
        } catch (_error) {
          // Progress is a convenience when storage is unavailable.
        }
      }

      function saveChecklistState() {
        try {
          storage.setItem?.(CHECKLIST_KEY, JSON.stringify({
            open: checklist.open,
            visited: checklist.visited,
            expert: checklist.expert,
            compact: checklist.compact,
          }));
        } catch (_error) {
          // The guide still works for this session without persistence.
        }
      }

      function fitChosen() {
        return doc?.querySelector?.(
          'input[name="create-make"]:checked')?.value === 'fit';
      }

      function fitBudget() {
        const chosen = doc?.querySelector?.(
          'input[name="create-make"]:checked');
        if (chosen?.value !== 'fit') return null;
        const raw = node('header-fit-memory')?.value;
        if (raw === '' || raw === null || raw === undefined) return null;
        const gb = Number(raw);
        return Number.isFinite(gb) && gb >= 0 ? Math.round(gb * 1e9) : null;
      }

      function checklistPayload() {
        return {
          path: route.path === skipped ? '' : (route.path || ''),
          purpose: route.purpose === skipped ? '' : (route.purpose || ''),
          preset: state.settingsPreset
            || node('header-preset-select')?.value || 'balanced',
          values: collectSettingsOverrides(),
          tier: (() => {
            const chosen = doc?.querySelector?.(
              'input[name="header-tier"]:checked');
            return ['sketch', 'quick', 'full'].includes(chosen?.value)
              ? chosen.value : 'full';
          })(),
          atlas: !!node('header-atlas')?.checked,
          ...(fitChosen() ? { fit: true,
            ...(fitBudget() !== null ? { fit_budget_bytes: fitBudget() } : {}) } : {}),
          memory_profile: node('header-memory-profile')?.value || 'standard',
          atlas_options: collectAtlasOptions(),
          visited: checklist.visited,
          ...(context.generationInputs ? { generation_inputs: context.generationInputs() } : {}),
          ...(context.timingSource?.() || {}),
        };
      }

      async function loadCreationChecklist() {
        if (!node('create-generation-preflight') || disposed) return;
        if (checklist.pending) {
          checklist.refreshQueued = true;
          return;
        }
        const version = ++loadVersion;
        const submitted = checklistPayload();
        const fingerprint = JSON.stringify(submitted);
        lastInputFingerprint = fingerprint;
        checklist.pending = true;
        checklist.error = '';
        try {
          const response = await fetch('/api/creation-checklist', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: fingerprint,
          });
          let payload = {};
          try {
            payload = await response.json();
          } catch (_error) {
            if (response.ok) {
              throw new Error(t('Run details returned unreadable data.'));
            }
          }
          if (!response.ok) {
            throw new Error((globalThis.AtlasInterfaceLanguage?.say?.(
              payload.i18n?.error, payload.error) ?? payload.error)
              || t('The run details request failed ({status}).', { status: response.status }));
          }
          if (!payload || !Array.isArray(payload.steps)) {
            throw new Error(t('Run details returned incomplete data.'));
          }
          if (fingerprint !== JSON.stringify(checklistPayload())) {
            checklist.refreshQueued = true;
          } else if (version === loadVersion && !disposed) checklist.plan = payload;
        } catch (error) {
          if (version === loadVersion && !disposed) {
            checklist.error = error?.message
              || 'Run details could not be loaded.';
          }
        } finally {
          if (version !== loadVersion || disposed) return;
          checklist.pending = false;
          renderCreationChecklist();
          if (checklist.refreshQueued) {
            checklist.refreshQueued = false;
            defer(loadCreationChecklist, 0);
          }
        }
      }

      function renderCreationChecklist() {
        // Run estimates and review belong to Build, independent of the
        // retired Setup window or any saved state from that window.
        // The server writes English with i18n sidecars beside it
        // (world/ui_text.py); the plan is said in the reader's language.
        const plan = checklist.plan ? sayAll(checklist.plan) : null;
        if (plan) {
          renderGenerationPreflight(plan.preflight, plan.choices);
        }
        renderBuildReview();
        const host = node('creation-checklist');
        const list = node('checklist-steps');
        if (!host || !list) return;
        host.classList.remove('hidden');
        syncChecklistChip();
        host.classList.toggle('is-expert', checklist.expert);
        host.classList.toggle(
          'is-compact', checklist.compact || checklist.expert);

        const guideButton = node('btn-checklist-mode');
        if (guideButton) {
          const expanded = !checklist.compact && !checklist.expert;
          guideButton.textContent = expanded ? t('Hide guide') : t('Show guide');
          guideButton.setAttribute('aria-expanded', String(expanded));
          guideButton.classList.toggle('active', expanded);
        }
        node('btn-expert-mode')?.setAttribute(
          'aria-pressed', String(checklist.expert));

        if (!checklist.plan) {
          const failed = Boolean(checklist.error);
          const progress = node('checklist-progress');
          const chip = node('checklist-progress-chip');
          if (progress) {
            progress.textContent = failed
              ? t('Guide unavailable') : t('Loading guide…');
          }
          if (chip) {
            chip.textContent = failed
              ? t('Setup guide · retry') : t('Setup guide · loading');
          }
          list.innerHTML = `
            <li class="checklist-status ${failed ? 'is-error' : 'is-loading'}"
                role="${failed ? 'alert' : 'status'}">
              <strong>${escapeHtml(failed
                ? t('The setup guide could not be loaded.')
                : t('Loading the setup steps…'))}</strong>
              <span>${failed
                ? escapeHtml(checklist.error)
                : ''}</span>
              ${failed
                ? '<button type="button" id="btn-retry-checklist" class="btn btn-ghost btn-sm" data-i18n="Try again">Try again</button>'
                : ''}
            </li>`;
          wireChecklistStep(list);
          return;
        }

        const steps = plan.steps || [];
        const done = (plan.answered || []).length;
        const blocking = plan.blocking || [];
        const nextRequired = blocking[0] || '';
        const matchingStep = steps.find(step => step.id === nextRequired);
        const nextLabel = CHECKLIST_SHORT_LABELS[nextRequired]
          ? t(CHECKLIST_SHORT_LABELS[nextRequired])
          : matchingStep?.name || t('Required step');
        const summary = plan.ready
          ? t('{done} of {total} · Ready to build', { done, total: steps.length })
          : t('{done} of {total} · {step} next', { done, total: steps.length, step: nextLabel });
        const progress = node('checklist-progress');
        if (progress) progress.textContent = summary;
        const chip = node('checklist-progress-chip');
        if (chip) {
          chip.textContent = plan.ready
            ? t('Setup · {done}/{total} complete', { done, total: steps.length })
            : t('Setup · {done}/{total} · {step} next', { done, total: steps.length, step: nextLabel });
        }
        list.innerHTML = steps.map(step => renderChecklistStep(step)).join('');
        wireChecklistStep(list);
      }

      function dismissPreflightNotice(notice) {
        if (!notice) return;
        const timer = noticeTimers.get(notice);
        cancelTimer(timer);
        noticeTimers.delete(notice);
        if (notice.isConnected) notice.remove();
      }

      function armPreflightNotice(notice) {
        if (!notice) return;
        cancelTimer(noticeTimers.get(notice));
        const timer = defer(
          () => dismissPreflightNotice(notice), PREFLIGHT_NOTICE_MS);
        noticeTimers.set(notice, timer);
      }

      function useDraftFinish(notice = null) {
        const quality = node('header-atlas-quality');
        if (quality) {
          quality.value = 'draft';
          dispatchChange(quality);
        }
        if (notice) dismissPreflightNotice(notice);
      }

      function showPreflightNotices(warnings) {
        const host = node('preflight-notices');
        if (!host) return;
        // Advice about a run no longer chosen goes with it.
        const current = new Set(warnings.map(warning => `${warning.id}|${warning.text}`));
        for (const notice of [...(host.querySelectorAll?.('.preflight-notice') || [])]) {
          if (!current.has(notice.dataset?.key)) dismissPreflightNotice(notice);
        }
        for (const warning of warnings) {
          const key = `${warning.id}|${warning.text}`;
          if (shownPreflightNotices.has(key)) continue;
          shownPreflightNotices.add(key);
          const notice = doc.createElement?.('div');
          if (!notice) continue;
          notice.className = 'preflight-notice run-notice';
          notice.dataset.warning = warning.id || '';
          notice.dataset.key = key;
          notice.innerHTML = `
            ${noticeLine(warning)}
            ${warning.action === 'draft' ? `
              <button type="button" class="text-btn"
                      data-preflight-draft data-i18n="Use Draft finish">Use Draft finish</button>` : ''}
            <button type="button" class="preflight-notice-close"
                    aria-label="Dismiss" data-i18n-attrs="aria-label">&times;</button>`;
          host.appendChild(notice);
          listen(notice.querySelector?.('.preflight-notice-close'), 'click',
            () => dismissPreflightNotice(notice));
          listen(notice.querySelector?.('[data-preflight-draft]'), 'click',
            () => useDraftFinish(notice));
          listen(notice, 'mouseenter',
            () => cancelTimer(noticeTimers.get(notice)));
          listen(notice, 'mouseleave', () => armPreflightNotice(notice));
          listen(notice, 'focusin',
            () => cancelTimer(noticeTimers.get(notice)));
          listen(notice, 'focusout', () => armPreflightNotice(notice));
          armPreflightNotice(notice);
        }
      }

      /* One line per notice: the title, then the advice, cut to the line
         with the whole of it on hover. */
      function noticeLine(warning) {
        const title = warning.title || 'Check this run';
        const text = warning.text || '';
        return `<span class="run-notice-text" data-tip="${escapeHtml(
          `${title}. ${text}`)}"><strong>${escapeHtml(title)}</strong> ${
          escapeHtml(text)}</span>`;
      }

      function renderGenerationPreflight(preflight, choices = null) {
        const host = node('create-generation-preflight');
        if (!host || !preflight) return;
        const performanceNote = node('header-memory-profile-note');
        if (performanceNote) performanceNote.textContent = (preflight.performance?.text
          && (globalThis.AtlasInterfaceLanguage?.say?.(preflight.performance.i18n?.text, preflight.performance.text)
            ?? preflight.performance.text)) || t('Climate seasons run side by side when this machine has spare memory; the world comes out the same.');
        const shape = preflight.shape || {};
        const timing = preflight.time || {};
        const storageInfo = preflight.storage || {};
        const free = storageInfo.free || {};
        const memory = preflight.memory || {};
        const fit = preflight.fit || null;
        const fitText = fit ? globalThis.AtlasFormatting?.fitMemoryText?.(fit, t) : '';
        const fitNote = fit?.resampled
          ? t('Real Earth’s 0.25° foundation is 1440 × 720; a finer grid resamples it rather than adding measured ground.')
          : '';
        const lettering = {
          named: t('Labelled'), unlabelled: t('No labels'), both: t('Both versions'),
        }[shape.label_output] || '';
        const atlasDetail = shape.atlas
          ? `${shape.quality === 'draft' ? t('Draft') : t('Publication')} · ${
            lettering} · ${t('{count}× edges', { count: shape.supersample })} · ${
            shape.plate_count?.text || ''} · ${shape.output_count?.text || ''}`
          : t('No illustrated plates in this run');
        const all = preflight.warnings || [];
        const standing = all.filter(
          warning => !TRANSIENT_PREFLIGHT_WARNINGS.has(warning.id));
        /* The bound book is made after the build, so its seconds are said
           on their own rather than folded into a range measured from builds
           that did not bind one. */
        const edition = preflight.edition || {};
        const editionText = edition.books
          ? `${edition.page === 'letter' ? 'Letter'
            : String(edition.page || '').toUpperCase()} · +${edition.time_text || ''}`
          : '';
        showPreflightNotices(all.filter(
          warning => TRANSIENT_PREFLIGHT_WARNINGS.has(warning.id)));
        // What stands -- memory, disk -- is said beside the choice it is
        // about, one line each, for as long as it is true.
        const notices = node('create-run-notices');
        if (notices) {
          notices.innerHTML = standing.map(warning => `
            <div class="preflight-warning run-notice"
                 data-warning="${escapeHtml(warning.id || '')}">
              ${noticeLine(warning)}
              ${warning.action === 'draft' ? `
                <button type="button" class="text-btn"
                        data-preflight-draft data-i18n="Use Draft finish">Use Draft finish</button>` : ''}
            </div>`).join('');
          const draft = notices.querySelector?.('[data-preflight-draft]');
          if (draft) {
            draft.addEventListener('click', () => {
              useDraftFinish();
              context.saveGenerationPreferences?.();
              scheduleChecklistRefresh();
            }, { once: true });
          }
          const profile = preflight.low_memory_profile;
          if (profile?.offered && !profile.active) {
            const action = doc.createElement('button');
            action.type = 'button'; action.className = 'btn btn-ghost btn-sm';
            action.dataset.preflightLowMemory = '';
            action.textContent = t('Use Low memory profile');
            action.addEventListener('click', () => {
              const select = node('header-memory-profile');
              if (select) { select.value = 'low_memory'; dispatchChange(select); }
            }, { once: true });
            notices.appendChild(action);
          }
        }
        /* The facts are the cost. How each was measured is provenance, not
           something a build decision turns on, so it is not restated here. */
        host.innerHTML = `
          <div class="preflight-facts">
            <span><em data-i18n="Time">Time</em><strong>${escapeHtml(
              timing.range_text || t('Unknown'))}</strong></span>
            <span><em data-i18n="Output">Output</em><strong>${escapeHtml(
              storageInfo.range_text || t('Unknown'))}</strong></span>
            <span><em data-i18n="Free disk">Free disk</em><strong>${escapeHtml(
              free.available ? free.free_text : t('Unavailable'))}</strong></span>
            ${memory.estimate_text ? `<span data-tip="${escapeHtml(
            memory.available_text || '')}"><em>${escapeHtml(preflight.low_memory_profile?.active ? t('Server memory') : t('Memory'))}</em><strong>${
              escapeHtml(memory.estimate_text)}</strong></span>` : ''}
            ${editionText ? `<span><em data-i18n="Bound atlas">Bound atlas</em><strong>${
              escapeHtml(editionText)}</strong></span>` : ''}
            <span class="preflight-shape"><em data-i18n="Run">Run</em><strong>${escapeHtml(
              shape.grid?.text || '')} · ${escapeHtml(atlasDetail)} · ${
              escapeHtml(shape.bundle_text || '')}</strong></span>
          </div>${fitText ? `<p class="side-note preflight-fit" data-keep-note>${escapeHtml(fitText)}</p>` : ''}${fitNote ? `<p class="side-note preflight-fit-note" data-keep-note>${escapeHtml(fitNote)}</p>` : ''}${timing.note ? `<p data-keep-note class="side-note" data-timing-note>${escapeHtml(timing.note)}</p>` : ''}${preflight.low_memory_profile?.active ? `<p data-keep-note class="side-note">${escapeHtml(preflight.low_memory_profile.text)} ${escapeHtml(preflight.low_memory_profile.reference?.text || preflight.low_memory_profile.measurement?.text || '')} ${escapeHtml(preflight.low_memory_profile.reference?.scope || '')} ${escapeHtml(preflight.low_memory_profile.scope)}</p>` : ''}`;
        host.classList.remove('hidden');
        // The build step names these facts on its sheet; it reads them from
        // here rather than asking the server a second time, and the cost of
        // each of its choices with them.
        state.createPreflight = preflight;
        state.createMakeChoices = choices || state.createMakeChoices || null;
        context.onGenerationPreflight?.(preflight);
      }

      function renderChecklistStep(step) {
        const open = checklist.open === step.id;
        return `
          <li class="checklist-step is-${step.state} ${
            open ? 'is-open' : ''}" data-step="${escapeHtml(step.id)}">
            <button type="button" class="checklist-summary"
                    data-step-toggle="${escapeHtml(step.id)}"
                    aria-expanded="${open}">
              <span class="checklist-mark" aria-hidden="true">${
                step.state === 'done' ? '✓' : escapeHtml(step.number)}</span>
              <span class="checklist-titles">
                <strong>${escapeHtml(step.name)} ${step.required
                  ? '<em class="checklist-need" data-i18n="required">required</em>'
                  : '<em class="checklist-opt" data-i18n="optional">optional</em>'}</strong>
                <span>${escapeHtml(step.summary || '')}</span>
              </span>
            </button>
            ${open ? `<div class="checklist-body">${
              renderChecklistBody(step)}</div>` : ''}
          </li>`;
      }

      function renderChecklistBody(step) {
        const parts = [
          `<p class="checklist-question">${escapeHtml(step.question)}</p>`,
          `<p class="checklist-why">${escapeHtml(step.why)}</p>`,
        ];
        if (step.optional_note) {
          parts.push(`<p class="checklist-optional">${
            escapeHtml(step.optional_note)}</p>`);
        }
        if (step.id === 'begin' || step.id === 'goal') {
          parts.push(`<div class="checklist-actions">
            <button type="button" class="btn btn-ghost btn-sm"
                    data-step-goto="${escapeHtml(step.tab)}"
                    data-step-element="${escapeHtml(step.element)}"
                    ${step.id === 'begin'
                      ? 'data-step-action="change-route"' : ''}>
              ${escapeHtml(step.id === 'begin'
                ? t('Choose how to begin') : t('Set the purpose and brief'))}
            </button></div>`);
        }
        if (step.settings) parts.push(renderChecklistSettings(step));
        if (step.id === 'review') parts.push(renderChecklistReview());
        return parts.join('');
      }

      function renderChecklistSettings(step) {
        const settings = step.settings;
        const fields = settings.headline.map(
          field => renderChecklistField(field)).join('');
        const rest = [];
        if (settings.tuning_count) {
          rest.push(`${settings.tuning_count} more at default`);
        }
        const notApplicable = settings.not_applicable.length ? `
          <div class="checklist-na">
            <strong>${escapeHtml(settings.not_applicable.length === 1
              ? t('1 setting do not apply to how you began')
              : t('{count} settings do not apply to how you began', { count: settings.not_applicable.length }))}</strong>
            <ul>${settings.not_applicable.map(field => `
              <li><code>${escapeHtml(field.name)}</code> — ${
                escapeHtml(field.why_not)}</li>`).join('')}</ul>
          </div>` : '';
        return `
          <div class="checklist-fields">${fields}</div>
          ${rest.length ? `<p class="checklist-rest">${rest.join('. ')}.
            <button type="button" class="text-btn" data-step-expert data-i18n="Open Expert view">
              Open Expert view</button></p>` : ''}
          ${notApplicable}`;
      }

      function renderChecklistField(field) {
        const value = state.settingsValues?.[field.name];
        const help = state.settingsHelp?.[field.name];
        const id = `ck-${cssId(field.name)}`;
        let control;
        if (field.type === 'bool') {
          control = `<input type="checkbox" id="${id}"
                    data-setting="${escapeHtml(field.name)}"
                    data-type="bool" ${value ? 'checked' : ''}>`;
        } else if (field.type === 'int' || field.type === 'float') {
          control = `<input type="number" id="${id}"
                    data-setting="${escapeHtml(field.name)}" data-type="${field.type}"
                    value="${escapeHtml(value)}" step="${field.type === 'int' ? '1'
                      : globalThis.AtlasFormatting?.decimalStep(value, field.min) ?? 'any'}"
                    ${field.min !== null
                      ? `min="${field.min}" max="${field.max}"` : ''}>`;
        } else if (field.type === 'str' && field.choices?.length) {
          control = `<select id="${id}"
                    data-setting="${escapeHtml(field.name)}" data-type="str">
                    ${renderSettingChoiceOptions(field.choices, value)}
                  </select>`;
        } else {
          control = `<input type="text" id="${id}"
                    data-setting="${escapeHtml(field.name)}" data-type="str"
                    value="${value == null ? '' : escapeHtml(String(value))}">`;
        }
        const dirty = String(value) !== String(
          state.settingsBaseline?.[field.name]);
        const note = (help && help.definition) || field.note || '';
        return `
          <label class="checklist-field ${dirty ? 'dirty' : ''}"
                 for="${id}">
            <span class="checklist-field-text">
              <span class="checklist-field-name">${
                escapeHtml(field.name)}</span>
              <span class="checklist-field-note">${escapeHtml(note)}</span>
            </span>
            ${control}
          </label>`;
      }

      function renderChecklistReview() {
        const plan = sayAll(checklist.plan || {});
        const overrides = collectSettingsOverrides();
        const names = Object.keys(overrides);
        const deep = names.filter(name => state.settingsHelp?.[name]?.cost
          && state.settingsHelp[name].cost.id === 'deep');
        const estimate = plan.estimate || {};
        return `
          <div class="checklist-review">
            <div class="review-block">
              <h4 data-i18n="What you changed">What you changed</h4>
              <p>${escapeHtml(names.length
                ? (names.length === 1
                  ? (deep.length === 1
                    ? t('1 setting, 1 of which reaches the physical simulation.')
                    : t('1 setting, {deep} of which reach the physical simulation.', { deep: deep.length }))
                  : (deep.length === 1
                    ? t('{count} settings, 1 of which reaches the physical simulation.', { count: names.length })
                    : t('{count} settings, {deep} of which reach the physical simulation.', { count: names.length, deep: deep.length })))
                : t('Nothing: the preset as it ships.'))}</p>
              ${names.length ? `<p class="review-list">${
                names.map(escapeHtml).join(', ')}</p>` : ''}
            </div>
            <div class="review-block">
              <h4 data-i18n="How long it takes">How long it takes</h4>
              <p class="${estimate.known
                ? 'review-known' : 'review-unknown'}">${
                escapeHtml(estimate.range_text || estimate.text || '')}</p>
              <ul class="review-shape">${(estimate.shape || []).map(
                line => `<li>${escapeHtml(line)}</li>`).join('')}</ul>
            </div>
            <div class="review-block">
              <h4 data-i18n="What comes out">What comes out</h4>
              <ul class="review-outputs">${(plan.outputs || []).map(output => `
                <li class="${output.absent ? 'is-absent' : ''}">
                  <strong>${escapeHtml(output.name)}</strong>
                  <span>${escapeHtml(output.detail)}</span></li>`).join('')}</ul>
            </div>
            ${(plan.exclusions || []).length ? `
              <div class="review-block review-conflicts">
                <h4 data-i18n="Combinations CartoVox refuses">Combinations CartoVox refuses</h4>
                <ul>${plan.exclusions.map(exclusion => `
                  <li>${escapeHtml(exclusion.text)}</li>`).join('')}</ul>
              </div>` : ''}
            <div class="checklist-actions">
              <button type="button" class="btn btn-ghost btn-sm"
                      data-step-goto="explorer"
                      data-step-element="btn-quick-preview" data-i18n="Preview a few seeds first">
                Preview a few seeds first</button>
              <button type="button" class="btn btn-primary btn-sm"
                      data-step-goto="explorer"
                      data-step-element="btn-generate-full" data-i18n="Go to Generate">
                Go to Generate</button>
            </div>
          </div>`;
      }

      function renderBuildReview() {
        const host = node('create-build-review');
        if (!host) return;
        if (checklist.error) {
          host.innerHTML = `<p role="alert">${escapeHtml(t('Run details could not be refreshed.'))}
            ${escapeHtml(checklist.error)}</p><button type="button"
            id="btn-retry-build-review" class="text-btn" data-i18n="Try again">Try again</button>`;
          host.querySelector?.('#btn-retry-build-review')?.addEventListener(
            'click', loadCreationChecklist);
          return;
        }
        if (!checklist.plan) {
          host.textContent = t('Loading run details…');
          return;
        }
        // Which settings changed, and what each one beats, is the Build
        // step's account of the brief (world-brief.js renderAccount).
        const plan = sayAll(checklist.plan);
        host.innerHTML = `<section><h4 data-i18n="Expected outputs">Expected outputs</h4><ul>${(plan.outputs || []).map(output =>
            `<li><strong>${escapeHtml(output.name)}</strong> · ${escapeHtml(output.detail)}</li>`
          ).join('')}</ul></section>${(plan.exclusions || []).length
          ? `<section><h4 data-i18n="Incompatible choices">Incompatible choices</h4><ul>${plan.exclusions.map(row =>
            `<li>${escapeHtml(row.text)}</li>`).join('')}</ul></section>` : ''}`;
      }

      function wireChecklistStep(list) {
        list.querySelectorAll?.('[data-step-toggle]').forEach(button => {
          button.addEventListener('click', () => {
            const id = button.dataset.stepToggle;
            checklist.open = checklist.open === id ? null : id;
            if (checklist.open && !checklist.visited.includes(id)) {
              checklist.visited.push(id);
            }
            saveChecklistState();
            loadCreationChecklist();
          });
        });
        list.querySelectorAll?.('[data-step-goto]').forEach(button => {
          button.addEventListener('click', () => {
            if (button.dataset.stepAction === 'change-route') {
              context.openCreateRouteChooser?.();
              return;
            }
            context.switchTab?.(button.dataset.stepGoto);
            context.revealControl?.(button.dataset.stepElement);
          });
        });
        list.querySelectorAll?.('[data-step-expert]').forEach(button => {
          // The whole sheet is Describe's Advanced section; the guide card
          // steps aside so it does not stand over it.
          button.addEventListener('click', () => {
            setChecklistOpen(false);
            context.openAdvancedSettings?.();
          });
        });
        list.querySelectorAll?.('[data-setting]').forEach(input => {
          input.addEventListener('change', event => {
            context.onSettingChange?.(event);
            context.renderSettings?.();
            scheduleChecklistRefresh();
          });
        });
        const retry = list.querySelector?.('#btn-retry-checklist');
        if (retry) retry.addEventListener('click', loadCreationChecklist);
      }

      function scheduleChecklistRefresh() {
        cancelTimer(checklistTimer);
        checklistTimer = defer(loadCreationChecklist, 250);
      }

      function refreshForInputs() {
        if (!initialized || disposed) return;
        const fingerprint = JSON.stringify(checklistPayload());
        if (fingerprint === lastInputFingerprint) return;
        lastInputFingerprint = fingerprint;
        checklist.plan = null;
        state.createPreflight = null;
        state.createMakeChoices = null;
        node('create-generation-preflight')?.classList?.add('hidden');
        context.onGenerationPreflight?.(null);
        scheduleChecklistRefresh();
      }

      function setChecklistOpen(open) {
        const host = node('creation-checklist');
        const button = node('btn-open-checklist');
        if (!host || !button) return;
        host.hidden = !open;
        host.classList.toggle('hidden', !open);
        button.setAttribute('aria-expanded', String(open));
        button.classList.toggle('active', open);
      }

      function syncChecklistChip() {
        const button = node('btn-open-checklist');
        const host = node('creation-checklist');
        if (!button || !host) return;
        button.setAttribute('aria-expanded', String(!host.hidden));
      }

      function setupCreationChecklist() {
        if (initialized) return true;
        if (!node('create-generation-preflight')) return false;
        initialized = true;
        disposed = false;
        readChecklistState();
        // A new interface language says the plan already fetched again.
        listen(doc.defaultView, 'atlas:interface-language-changed', () => {
          if (checklist.plan) renderCreationChecklist();
        });
        listen(node('btn-open-checklist'), 'click', () => {
          const host = node('creation-checklist');
          const opening = Boolean(host?.hidden);
          if (opening) {
            checklist.expert = false;
            checklist.compact = false;
            checklist.open = null;
            saveChecklistState();
            renderCreationChecklist();
          }
          setChecklistOpen(opening);
        });
        // A panel that opens needs a visible way to close, and the button
        // that opened it is not obviously one: "there's no X close button
        // and [it] doesn't visually indicate that it is toggled by Setup".
        listen(node('btn-close-checklist'), 'click', () => {
          setChecklistOpen(false);
          node('btn-open-checklist')?.focus?.();
        });
        listen(node('creation-checklist'), 'keydown', event => {
          if (event.key !== 'Escape') return;
          event.preventDefault?.();
          setChecklistOpen(false);
          node('btn-open-checklist')?.focus?.();
        });
        listen(node('btn-checklist-mode'), 'click', () => {
          checklist.expert = false;
          checklist.compact = !checklist.compact;
          checklist.open = null;
          saveChecklistState();
          renderCreationChecklist();
        });
        listen(node('btn-expert-mode'), 'click', () => {
          checklist.expert = true;
          checklist.compact = true;
          checklist.open = null;
          saveChecklistState();
          renderCreationChecklist();
          setChecklistOpen(false);
          context.openAdvancedSettings?.();
        });
        doc.querySelectorAll?.('[data-checklist-shortcut]').forEach(button => {
          listen(button, 'click', () => {
            if (!node('create-start')?.classList.contains('hidden')) {
              context.skipCreateRoute?.();
            }
            checklist.expert = false;
            checklist.compact = true;
            checklist.open = null;
            saveChecklistState();
            renderCreationChecklist();
            if (button.dataset.checklistShortcut === 'shape') {
              context.revealControl?.('create-tuning');
              return;
            }
            // The known-seed path: its own button puts the author in the
            // seed field and moves the brass to Preview. Revealing the button
            // first would chase it after it has stepped aside.
            node('create-step-build')?.click?.();
          });
        });
        [
          'header-tier-choice', 'header-atlas', 'header-preset-select', 'header-memory-profile', 'header-city-maps',
          'header-fit-memory', 'create-make',
          'header-atlas-quality', 'header-atlas-label-output',
          'header-atlas-world', 'header-atlas-continents',
          'header-atlas-regions', 'header-atlas-edition',
        ].forEach(id => listen(
          node(id), 'change', scheduleChecklistRefresh));
        loadCreationChecklist();
        return true;
      }

      function dispose() {
        disposed = true;
        initialized = false;
        loadVersion += 1;
        checklist.pending = false;
        checklist.refreshQueued = false;
        removeListeners.splice(0).forEach(remove => remove());
        pendingTimers.forEach(timer => cancel(timer));
        pendingTimers.clear();
        noticeTimers.clear();
        checklistTimer = null;
      }

      return Object.freeze({
        checklist,
        checklistKey: CHECKLIST_KEY,
        preflightNoticeMs: PREFLIGHT_NOTICE_MS,
        transientPreflightWarnings: TRANSIENT_PREFLIGHT_WARNINGS,
        readChecklistState,
        saveChecklistState,
        checklistPayload,
        loadCreationChecklist,
        renderCreationChecklist,
        dismissPreflightNotice,
        armPreflightNotice,
        showPreflightNotices,
        renderGenerationPreflight,
        renderChecklistStep,
        renderChecklistBody,
        renderChecklistSettings,
        renderChecklistField,
        renderChecklistReview,
        renderBuildReview,
        wireChecklistStep,
        scheduleChecklistRefresh,
        refreshForInputs,
        setChecklistOpen,
        syncChecklistChip,
        setupCreationChecklist,
        dispose,
      });
    }

    return { create };
  }));
