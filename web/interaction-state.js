/*
 * Shared interaction-state contract for CartoVox.
 *
 * Empty, loading, unavailable, failed, deferred, retrying, and completed are
 * product states, not seven unrelated styling decisions. The pure functions
 * below own their vocabulary and markup; the optional DOM helpers render a
 * state surface, announce a transient result, and explain disabled actions.
 */
(function (root, factory) {
  'use strict';
  const formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : root?.AtlasFormatting;
  const api = factory(formatting);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasInteractionState = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (formatting) {
  'use strict';

  const KINDS = Object.freeze({
    empty: Object.freeze({ label: 'Nothing here yet', live: 'polite' }),
    loading: Object.freeze({ label: 'Working', live: 'polite' }),
    unavailable: Object.freeze({ label: 'Unavailable', live: 'polite' }),
    failed: Object.freeze({ label: 'Could not complete', live: 'assertive' }),
    deferred: Object.freeze({ label: 'Saved for later', live: 'polite' }),
    retrying: Object.freeze({ label: 'Retrying', live: 'polite' }),
    completed: Object.freeze({ label: 'Complete', live: 'polite' }),
  });

  const DEFAULT_DISABLED_REASONS = Object.freeze({
    'btn-director-undo': 'Make a Tectonic Director change before undoing it.',
    'btn-director-reset': 'Make a Tectonic Director change before resetting the draft.',
    'btn-director-apply': 'Add a valid Tectonic Director instruction before applying it.',
    'history-undo': 'Make a Deep Time edit before undoing it.',
    'history-redo': 'Undo a Deep Time edit before redoing it.',
    'btn-promote-era': 'Run Deep Time and select a completed era first.',
    'layer-scroll-prev': 'There are no earlier map views in this row.',
    'layer-scroll-next': 'There are no more map views in this row.',
    'btn-undo-edit': 'Make or remove an author edit before undoing it.',
    'btn-redo-edit': 'Undo an author edit before redoing it.',
    'travel-start': 'Open a committed world before choosing a journey start.',
    'travel-end': 'Open a committed world before choosing a journey destination.',
    'travel-mode': 'Open a committed world before choosing a travel mode.',
    'travel-season': 'Open a committed world before choosing a season.',
    'travel-profile': 'Open a committed world before choosing a route profile.',
    'travel-party-size': 'Open a committed world before setting party size.',
    'travel-solve': 'Open a committed world and choose two different places first.',
    'travel-save-campaign': 'Calculate a journey and open or create a campaign first.',
    'campaign-present': 'Open or create a campaign before presenting player view.',
    'chronicle-save-event': 'Add an event title and its required details before saving.',
    'chronicle-play': 'Add at least one historical era before playing the Chronicle.',
    'region-route-finish': 'Add at least two route points before finishing the route.',
    'map-detail-select': 'Open a saved, rerenderable map before choosing drawing detail.',
    'btn-open-current-map': 'Open a saved world and choose an available map first.',
    'btn-download-current-map': 'Open a saved world and choose an available map first.',
    'btn-cancel-generation': 'Cancellation becomes available after a run starts.',
    'btn-apply-resimulate': 'Make a terrain or feature edit before applying and re-simulating.',
    'btn-export-markdown': 'Open a committed world before exporting its lore as Markdown.',
    'btn-export-obsidian-zip': 'Open a committed world before exporting its Obsidian vault.',
    'btn-export-scrivener': 'Open a committed world before creating a Scrivener transfer.',
    'btn-export-ellipsus': 'Open a committed world before creating an Ellipsus transfer.',
    'btn-import-writing': 'Open a committed world before importing writing.',
    'btn-export-handbooks-zip': 'Open a committed world before exporting its atlas plates.',
    'btn-run-history': 'Open a committed world before simulating Deep Time.',
    'btn-trash-empty': 'Move at least one world to Trash before emptying it.',
    'header-atlas-label-profile': 'Open a committed world before changing atlas lettering.',
    'le-apply-event': 'Open a committed world and complete the event fields first.',
    'le-apply-hook': 'Open a committed world and add a story-hook title first.',
    'le-apply-realm': 'Open a committed world and choose a realm first.',
    'le-apply-rename': 'Open a committed world and choose a feature and new name first.',
    'le-era-select': 'Open a committed world before choosing a lore era.',
    'le-event-text': 'Open a committed world before adding a lore event.',
    'le-event-year': 'Open a committed world before dating a lore event.',
    'le-hook-category': 'Open a committed world before categorizing a story hook.',
    'le-hook-synopsis': 'Open a committed world before writing a story hook.',
    'le-hook-title': 'Open a committed world before writing a story hook.',
    'le-json': 'Open a committed world before editing raw lore overrides.',
    'le-note-slug': 'Open a committed world before choosing a lore note.',
    'le-note-text': 'Open a committed world before editing a lore note.',
    'le-political-detail': 'Open a committed world before changing political detail.',
    'le-realm-motto': 'Open a committed world and choose a realm first.',
    'le-realm-presentation': 'Open a committed world and choose a realm first.',
    'le-realm-ruler': 'Open a committed world and choose a realm first.',
    'le-realm-select': 'Open a committed world before choosing a realm.',
    'le-rename-kind': 'Open a committed world before choosing a feature type.',
    'le-rename-new': 'Open a committed world before renaming a feature.',
    'le-rename-target': 'Open a committed world before choosing a feature to rename.',
    'le-world-name': 'Open a committed world before changing its lore title.',
    'region-project-open-base': 'Open a committed world before creating a regional child map.',
    'sculpt-preview-result': 'Make a terrain draft before previewing its simulation result.',
    'travel-swap': 'Choose a journey start and destination before swapping them.',
    'capability-tour-back': 'You are already at the first task in this guide.',
  });

  function escapeHtml(value) {
    return formatting?.escapeHtml(value) ?? String(value == null ? '' : value)
      .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;').replaceAll("'", '&#039;');
  }

  function normalize(input) {
    const source = input && typeof input === 'object' ? input : {};
    const kind = KINDS[source.kind] ? source.kind : 'empty';
    const action = source.action && typeof source.action === 'object'
      && String(source.action.label || '').trim()
      ? {
          label: String(source.action.label).trim(),
          className: String(source.action.className || 'btn btn-primary').trim(),
          dataset: Object.fromEntries(Object.entries(source.action.dataset || {})
            .filter(([key, value]) => /^[a-z][a-zA-Z0-9]*$/.test(key)
              && value !== null && value !== undefined)
            .map(([key, value]) => [key, String(value)])),
          ariaLabel: String(source.action.ariaLabel || '').trim(),
        }
      : null;
    return {
      kind,
      label: String(source.label || KINDS[kind].label).trim(),
      title: String(source.title || '').trim(),
      detail: String(source.detail || '').trim(),
      recovery: String(source.recovery || '').trim(),
      action,
      compact: Boolean(source.compact),
    };
  }

  function datasetAttributes(dataset) {
    return Object.entries(dataset || {}).map(([key, value]) => {
      const attribute = key.replace(/[A-Z]/g, match => `-${match.toLowerCase()}`);
      return ` data-${attribute}="${escapeHtml(value)}"`;
    }).join('');
  }

  function markup(input) {
    const state = normalize(input);
    const definition = KINDS[state.kind];
    const action = state.action
      ? `<button type="button" class="${escapeHtml(state.action.className)}"`
        + `${datasetAttributes(state.action.dataset)}`
        + `${state.action.ariaLabel
          ? ` aria-label="${escapeHtml(state.action.ariaLabel)}"` : ''}>`
        + `${escapeHtml(state.action.label)}</button>`
      : '';
    return `<article class="interaction-state is-${state.kind}${state.compact ? ' is-compact' : ''}"`
      + ` data-interaction-state="${state.kind}" role="${state.kind === 'failed' ? 'alert' : 'status'}"`
      + ` aria-live="${definition.live}">`
      + `<span class="interaction-state-label">${escapeHtml(state.label)}</span>`
      + `${state.title ? `<h2>${escapeHtml(state.title)}</h2>` : ''}`
      + `${state.detail ? `<p>${escapeHtml(state.detail)}</p>` : ''}`
      + `${state.recovery ? `<p class="interaction-state-recovery">${escapeHtml(state.recovery)}</p>` : ''}`
      + `${action ? `<div class="interaction-state-actions">${action}</div>` : ''}`
      + '</article>';
  }

  function render(host, input) {
    if (!host) return null;
    host.innerHTML = markup(input);
    return host.firstElementChild;
  }

  function noticeHost(doc) {
    if (!doc?.body) return null;
    let host = doc.getElementById('interaction-notices');
    if (host) return host;
    host = doc.createElement('div');
    host.id = 'interaction-notices';
    host.className = 'interaction-notices';
    host.setAttribute('aria-label', 'CartoVox status messages');
    doc.body.appendChild(host);
    return host;
  }

  function notify(doc, input, options = {}) {
    const host = noticeHost(doc);
    if (!host) return null;
    const state = normalize(input);
    const row = doc.createElement('div');
    row.className = `interaction-notice is-${state.kind}`;
    row.setAttribute('role', state.kind === 'failed' ? 'alert' : 'status');
    row.innerHTML = `<div><span class="interaction-state-label">${escapeHtml(state.label)}</span>`
      + `${state.title ? `<strong>${escapeHtml(state.title)}</strong>` : ''}`
      + `${state.detail ? `<p>${escapeHtml(state.detail)}</p>` : ''}`
      + `${state.recovery ? `<p class="interaction-state-recovery">${escapeHtml(state.recovery)}</p>` : ''}</div>`
      + '<button type="button" aria-label="Dismiss status message">Dismiss</button>';
    row.querySelector('button')?.addEventListener('click', () => row.remove());
    host.appendChild(row);
    const duration = Number(options.duration ?? (state.kind === 'failed' ? 0 : 7000));
    if (duration > 0) setTimeout(() => row.remove(), duration);
    return row;
  }

  function fallbackDisabledReason(control) {
    const text = String(control?.textContent || control?.getAttribute?.('aria-label') || '')
      .replace(/\s+/g, ' ').trim().toLowerCase();
    if (text.includes('undo')) return 'There is no change to undo yet.';
    if (text.includes('redo')) return 'Undo a change before redoing it.';
    if (text.includes('clear')) return 'There is nothing to clear yet.';
    if (text.includes('save')) return 'Complete the required information before saving.';
    if (text.includes('delete') || text.includes('remove')) {
      return 'This item cannot be removed in its current state.';
    }
    return 'This action becomes available when its required inputs are ready.';
  }

  /* A control's own tooltip. The hint layer moves a native title into its
     own `data-tip` and takes the attribute away, so by the time anything
     here reads one back it may be in either place; reading only the title
     finds nothing and quietly falls through to a generic answer. */
  function controlTip(control) {
    return String(control?.getAttribute?.('title')
      || control?.getAttribute?.('data-tip') || '');
  }

  function reasonFor(control, reasons = {}) {
    if (!control) return '';
    return String(control.dataset?.disabledReason
      || reasons[control.id] || DEFAULT_DISABLED_REASONS[control.id]
      || controlTip(control) || fallbackDisabledReason(control)).trim();
  }

  let activeDisabledTooltip = null;

  function setDisabled(control, disabled, reason = '') {
    if (!control) return;
    const unavailable = Boolean(disabled);
    if (!unavailable && activeDisabledTooltip && activeDisabledTooltip.control() === control) {
      activeDisabledTooltip.hide();
    }
    if ('disabled' in control && control.disabled !== unavailable) {
      control.disabled = unavailable;
    }
    if (control.getAttribute?.('aria-disabled') !== String(unavailable)) {
      control.setAttribute?.('aria-disabled', String(unavailable));
    }
    if (unavailable) {
      const copy = String(reason || reasonFor(control)).trim();
      const alreadyExplained = Boolean(control.dataset.disabledReason);
      if (!alreadyExplained && !control.dataset.originalDisabledTitle) {
        const own = controlTip(control);
        if (own) control.dataset.originalDisabledTitle = own;
      }
      const arriving = control.dataset.disabledReason !== copy;
      if (arriving) control.dataset.disabledReason = copy;
      if (controlTip(control) !== copy) control.setAttribute('title', copy);
      if (control.getAttribute('aria-description') !== copy) {
        control.setAttribute('aria-description', copy);
      }
      // Only when the reason is new or has changed its words. Re-asserting the
      // same one must not undo an Escape the reader has already pressed.
      if (arriving) activeDisabledTooltip?.revealIfPointerOn?.(control);
    } else {
      const generatedTitle = control.dataset.disabledReason || '';
      delete control.dataset.disabledReason;
      control.removeAttribute('aria-description');
      const shown = controlTip(control);
      if (control.dataset.originalDisabledTitle) {
        control.setAttribute('title', control.dataset.originalDisabledTitle);
        delete control.dataset.originalDisabledTitle;
      } else if (generatedTitle && shown === generatedTitle) {
        // Emptied, not removed: once the hint layer has taken the attribute
        // away, removing it again would leave a working control still
        // explaining why it cannot be used.
        control.setAttribute('title', '');
      }
    }
  }

  function controlIsDisabled(control) {
    if (!control) return false;
    // Native controls use their actual disabled property as the source of
    // truth. CartoVox mirrors it to aria-disabled, but feature code historically
    // enables controls by clearing `.disabled`; treating the old ARIA mirror
    // as a second lock would immediately disable them again.
    if ('disabled' in control) return Boolean(control.disabled);
    return control.getAttribute?.('aria-disabled') === 'true';
  }

  function explainDisabled(root, reasons = {}) {
    if (!root?.querySelectorAll) return [];
    const candidates = Array.from(root.querySelectorAll(
      'button:disabled, input:disabled, select:disabled, textarea:disabled, [aria-disabled="true"]'));
    const controls = candidates.filter(control => controlIsDisabled(control));
    candidates.forEach(control => {
      if (controlIsDisabled(control)) {
        setDisabled(control, true, reasonFor(control, reasons));
      } else if (control.dataset?.disabledReason) {
        setDisabled(control, false);
      }
    });
    return controls;
  }

  function setupDisabledExplanations(doc, reasons = {}) {
    if (!doc?.body) return null;
    explainDisabled(doc, reasons);
    let tooltip = doc.getElementById('disabled-action-tooltip');
    if (!tooltip) {
      tooltip = doc.createElement('div');
      tooltip.id = 'disabled-action-tooltip';
      tooltip.className = 'disabled-action-tooltip hidden';
      tooltip.setAttribute('role', 'tooltip');
      doc.body.appendChild(tooltip);
    }
    let shownFor = null;
    let pointerAt = null;
    const hide = () => { tooltip.classList.add('hidden'); shownFor = null; };
    const reveal = node => {
      const control = node?.closest?.('[data-disabled-reason]');
      if (!control) return;
      shownFor = control;
      const box = control.getBoundingClientRect();
      tooltip.textContent = control.dataset.disabledReason;
      tooltip.style.left = `${Math.max(8, Math.min(box.left, innerWidth - 330))}px`;
      tooltip.style.top = `${Math.min(innerHeight - 60, box.bottom + 8)}px`;
      tooltip.classList.remove('hidden');
    };
    activeDisabledTooltip = {
      hide,
      control: () => shownFor,
      /* A control can be blocked while the pointer is already resting on it: a
         run starts, a selection empties. No further pointerover will fire, and
         the hint layer has just taken the control's description off the screen
         to make room, so without this the reader is left with nothing until
         they move away and come back. */
      revealIfPointerOn: control => {
        if (pointerAt?.isConnected && control?.contains?.(pointerAt)) reveal(control);
      },
    };
    const show = event => reveal(event.target);
    doc.addEventListener('pointerover', event => {
      pointerAt = event.target;
      reveal(event.target);
    }, true);
    /* This is the only tooltip a blocked control has -- the hint layer stands
       down while a reason is set, so that the two do not draw over each other
       -- which means reaching one by keyboard has to answer as hovering does.
       A natively disabled control cannot take focus; one held by aria-disabled
       can, and used to be the case this surface never saw. */
    doc.addEventListener('focusin', show, true);
    doc.addEventListener('pointerout', event => {
      // The pointer leaving the window reports no element to have moved to.
      if (!event.relatedTarget) pointerAt = null;
      if (event.target?.closest?.('[data-disabled-reason]')) hide();
    }, true);
    // A reason is about a moment: once the author acts, moves on, or the
    // control is enabled, the explanation must not follow them around.
    doc.addEventListener('click', hide, true);
    doc.addEventListener('keydown', event => { if (event.key === 'Escape' || event.key === 'Tab') hide(); }, true);
    doc.addEventListener('focusout', hide, true);
    doc.defaultView?.addEventListener?.('blur', hide);
    doc.addEventListener('scroll', hide, true);
    const observer = typeof MutationObserver === 'undefined' ? null
      : new MutationObserver(records => {
          records.forEach(record => {
            if (record.type === 'childList') {
              record.addedNodes.forEach(node => {
                if (node.nodeType !== 1) return;
                if (node.matches?.(
                  'button:disabled, input:disabled, select:disabled, textarea:disabled, [aria-disabled="true"]')) {
                  setDisabled(node, true, reasonFor(node, reasons));
                }
                explainDisabled(node, reasons);
              });
              return;
            }
            const control = record.target;
            const disabled = controlIsDisabled(control);
            if (disabled) setDisabled(control, true, reasonFor(control, reasons));
            else if (control.dataset?.disabledReason) setDisabled(control, false);
          });
        });
    observer?.observe(doc.body, { subtree: true, childList: true, attributes: true,
      attributeFilter: ['disabled', 'aria-disabled'] });
    return { explain: () => explainDisabled(doc, reasons), disconnect: () => observer?.disconnect() };
  }

  function estimateConfidence(progress, eta) {
    if (!Number.isFinite(Number(eta)) || Number(eta) <= 0) return null;
    const pct = Math.max(0, Math.min(100, Number(progress) || 0));
    if (pct < 15) return 'low';
    if (pct < 65) return 'medium';
    return 'high';
  }

  return Object.freeze({
    KINDS,
    DEFAULT_DISABLED_REASONS,
    normalize,
    markup,
    render,
    notify,
    reasonFor,
    setDisabled,
    controlIsDisabled,
    explainDisabled,
    setupDisabledExplanations,
    estimateConfidence,
  });
}));
