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

  // A state's words in the reader's language (web/interface-language.js),
  // said as they are shown; the state model itself keeps its English.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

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
    // The names' background is only as solid as it is drawn (map-name-style.js).
    'map-name-opacity': 'Set Name background to On to choose how solid it is.',
    'btn-director-reset': 'Make a Tectonic Director change before resetting the draft.',
    'btn-director-apply': 'Add a valid Tectonic Director instruction before applying it.',
    'history-undo': 'Make a Deep Time edit before undoing it.',
    'history-redo': 'Undo a Deep Time edit before redoing it.',
    'btn-promote-era': 'Run Deep Time and select a completed era first.',
    'layer-scroll-prev': 'There are no earlier map views in this row.',
    'layer-scroll-next': 'There are no more map views in this row.',
    'btn-undo-edit': 'Nothing to undo here. To take back an applied edit, remove it under Edits, then re-simulate.',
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
    'le-apply-faith': 'Choose a faith above before applying it.',
    'editor-stamp-shape-image': 'Choose an image first.',
    'btn-apply-resimulate': 'Make a terrain or feature edit before applying and re-simulating.',
    'btn-export-markdown': 'Open a committed world before exporting its lore as Markdown.',
    'btn-export-obsidian-zip': 'Open a committed world before exporting its Obsidian vault.',
    'btn-export-scrivener': 'Open a committed world before creating a Scrivener transfer.',
    'btn-export-ellipsus': 'Open a committed world before creating an Ellipsus transfer.',
    'btn-import-writing': 'Open a committed world before importing writing.',
    'btn-export-handbooks-zip': 'Open a committed world before exporting its atlas plates.',
    'btn-run-history': 'The starting crust is still being prepared.',
    'btn-trash-empty': 'Move at least one world to Trash before emptying it.',
    'manuscript-book-select': 'No books yet. Start one with New book.',
    'manuscript-new-chapter': 'Start a book with New book first.',
    'candidate-seed-use-last': 'Run a match search first; this repeats its seeds.',
    'btn-inspect-candidate-strait': 'Pick a candidate first',
    'chronicle-edit-era': 'Choose an era on the timeline first.',
    'chronicle-scale': 'This history has no dated years to read by yet.',
    'atlas-generate-region-frame': 'Turn on regional plates framed on hearths or natural regions first.',
    'atlas-generate-region-outline': 'Turn on regional plates first; a drawn rectangle has no outline.',
    'atlas-lettering-named': 'Choose a plate to change its lettering.',
    'atlas-lettering-unlabelled': 'Choose a plate to change its lettering.',
    'le-arms-keep': 'Choose a realm and change its arms first.',
    'le-arms-world': "These arms are already the world's own.",
    'le-arms-second': 'Choose a divided field for a second tincture.',
    'le-arms-ordinary': 'A divided field takes no ordinary; choose a plain field.',
    'le-arms-line': 'Choose an ordinary on a plain field first.',
    'le-arms-ordinary-tincture': 'Choose an ordinary on a plain field first.',
    'le-arms-arrangement': 'Choose a charge first.',
    'le-arms-charge-tincture': 'Choose a charge on a plain field first; on a divided field it takes the opposite tinctures.',
    'le-provinces-keep': 'Change the provinces above first.',
    'le-provinces-world': "These names are already the world's own.",
    'le-provinces-realm-depth': 'Choose a realm first.',
    'le-regiments-keep': 'Change the armies above first.',
    'le-regiments-world': "These armies are already the world's own.",
    'le-regiments-raise': 'Choose a realm that holds a town first.',
    'le-regiments-raise-fleet': 'Choose a realm that holds a town first.',
    'le-markets-keep': 'Change a market or specialty above first.',
    'le-markets-world': "These markets are already the world's own.",
    'le-diplomacy-keep': 'Change a relation above first.',
    'history-plate-speed': 'Select a painted plate first.',
    'history-adopt-plates': 'Show generated plates first.',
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
    'region-project-open-base': 'Open a committed world before creating a working map.',
    'sculpt-preview-result': 'Make a terrain draft before previewing its simulation result.',
    'travel-swap': 'Choose a journey start and destination before swapping them.',
    'capability-tour-back': 'You are already at the first task in this guide.',
    'tour-back': 'You are on the first step of the tour.',
    'brief-limit-add-feature': 'Wait for the list of features a check can count to load.',
    'brief-limit-add-range': 'Wait for the list of measured ranges to load.',
    'btn-atlas-pdf-export': 'The PDF waits until the saved plates are read and ready; the note above says what is missing.',
    'btn-climate-adjust-apply': 'Change a climate setting above first.',
    'btn-climate-adjust-reset': 'Change a climate setting above first.',
    'btn-continue-history': 'Run a Deep Time history first.',
    'btn-import-choices-build': 'Choose one of the versions first.',
    'btn-import-choices-compare': 'Tick a version to compare first.',
    'btn-import-choices-find': 'Confirm the map’s coastline first.',
    'btn-plate-motion-reverse': 'Click a plate on the map first.',
    'editor-plate-motion-speed': 'Click a plate on the map first.',
    'editor-crater-history-stamp': 'Choose a crater history first.',
    'editor-realm-found': 'Draw a realm on the map first.',
    'btn-rules-load': 'No rules are saved yet. Save these rules first.',
    'btn-structure-place': 'Load a structure first.',
    'btn-structure-center': 'Load a structure first.',
    'btn-structure-clear': 'Load a structure first.',
    'btn-structure-export': 'Select objects on the canvas first.',
    'btn-cataclysm-run': 'Choose a place on the map first.',
    'map-realm-palette-select': 'Make a realm palette in Colour ramps first.',
    'tok-facing-deg': 'Tick Facing arrow first.',
    'tok-status-color': 'Tick Status ring first.',
    'render-object-reference-snap': 'Import a reference map image first.',
    'candidate-stream-seed': 'Choose “Fixed search sequence” above first.',
    'candidate-seed-start': 'Choose “Sequential world seeds” above first.',
    'candidate-seed-step': 'Choose “Sequential world seeds” above first.',
    'candidate-seed-list': 'Choose “World seed list” above first.',
    'candidate-variation-relative-percent': 'Choose “Percentage of current settings” first.',
    'candidate-variation-sequence-seed': 'Choose “Use custom sequence” first.',
    'chronicle-branch-adopt': 'This history is already canon.',
    'chronicle-history-another': 'Run a history first; this tries another from the same start.',
    'climate-lab-season': 'Wait for the climate lab to read the world.',
    'coast-detect-run': 'Load an image to trace first.',
    'coast-detect-mark-land': 'Load an image to trace first.',
    'coast-detect-mark-water': 'Load an image to trace first.',
    'coast-detect-paint-land': 'Detect the coastline first.',
    'coast-detect-paint-water': 'Detect the coastline first.',
    'coast-detect-protect': 'Detect the coastline first.',
    'coast-detect-reset-edit': 'Make a correction first.',
    'import-coast-run': 'Wait for the imported map to load.',
    'import-coast-mark-land': 'Wait for the imported map to load.',
    'import-coast-mark-water': 'Wait for the imported map to load.',
    'import-coast-paint-land': 'Detect the coastline first.',
    'import-coast-paint-water': 'Detect the coastline first.',
    'import-coast-protect': 'Detect the coastline first.',
    'import-coast-reset-edit': 'Make a correction first.',
    'manuscript-main-pick': 'Add a chapter to the book first.',
    'manuscript-beside-pick': 'Add a chapter to the book first.',
    'manuscript-rename-book': 'Start a book with New book first.',
    'manuscript-delete-book': 'Start a book with New book first.',
    'manuscript-export': 'Start a book with New book first.',
    'manuscript-insights-xlsx': 'Start a book with New book first.',
    'manuscript-figure': 'Open a chapter first.',
    'manuscript-trash-empty': 'The manuscript trash is empty.',
    'manuscript-suggest-prev': 'This chapter has no suggestions to review.',
    'manuscript-suggest-next': 'This chapter has no suggestions to review.',
    'manuscript-suggest-accept-all': 'This chapter has no suggestions to review.',
    'manuscript-suggest-reject-all': 'This chapter has no suggestions to review.',
    'manuscript-outline-filter-value': 'Choose a scene field first.',
    'nation-pin-apply': 'Click the map to place the homeland pin first.',
    'oblique-map': 'Render the tilted view first; after a change, render it again.',
    'region-step-candidates': 'Describe the place first.',
    'region-step-build': 'Choose a place first.',
    'roll-table-generate': 'This world has no biomes or regions to roll on yet.',
    'roll-table-scope': 'This world has no biomes or regions to roll on yet.',
    'scene-start-confirm': 'Wait for the place and its history to be read.',
    'terrain-foundation-apply': 'Choose a PNG or JPEG and review its plate regions first.',
    'vector-map-wind-season': 'Tick the winds layer first.',
    'vector-map-edges': 'Page edges are for PDF: choose PDF as the format to set them.',
    'voxel-whole': 'You are already viewing the whole world.',
    'voxel-region': 'Click the terrain to pick a place first.',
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
        + `${escapeHtml(t(state.action.label))}</button>`
      : '';
    // Callers pass the English message, as notify() takes it; a sentence
    // already in the reader's language has no entry and is said as it is.
    return `<article class="interaction-state is-${state.kind}${state.compact ? ' is-compact' : ''}"`
      + ` data-interaction-state="${state.kind}" role="${state.kind === 'failed' ? 'alert' : 'status'}"`
      + ` aria-live="${definition.live}">`
      // Each names its message too, so a language chosen after the state
      // was drawn says it as well (web/interface-language.js).
      + `<span class="interaction-state-label" data-i18n="${escapeHtml(state.label)}">${escapeHtml(t(state.label))}</span>`
      + `${state.title ? `<h2 data-i18n="${escapeHtml(state.title)}">${escapeHtml(t(state.title))}</h2>` : ''}`
      + `${state.detail ? `<p data-i18n="${escapeHtml(state.detail)}">${escapeHtml(t(state.detail))}</p>` : ''}`
      + `${state.recovery ? `<p class="interaction-state-recovery" data-i18n="${escapeHtml(state.recovery)}">${escapeHtml(t(state.recovery))}</p>` : ''}`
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
    host.setAttribute('role', 'region');
    host.setAttribute('aria-label', t('CartoVox status messages'));
    host.setAttribute('data-i18n-attrs', 'aria-label');
    host.setAttribute('data-i18n-aria-label', 'CartoVox status messages');
    doc.body.appendChild(host);
    const win = doc.defaultView;
    const reposition = () => { if (host.childElementCount) clearOfMapBars(doc, host); };
    win?.addEventListener?.('atlas:map-chrome-moved', reposition);
    win?.addEventListener?.('resize', reposition);
    const studio = doc.getElementById('tab-studio');
    if (studio && win?.ResizeObserver) new win.ResizeObserver(reposition).observe(studio);
    return host;
  }

  /* Messages stand at the window's bottom right, where the map's own bar
     and its zoom corner can stand too (map-dock.js marks them
     data-notices-clear): a message that would cover one rises above it. */
  const NOTICE_GAP = 8;
  const NOTICE_LIMIT = 3;
  function clearOfMapBars(doc, host) {
    const win = doc.defaultView;
    if (!win?.getComputedStyle) return;
    host.style.removeProperty('bottom');
    const column = host.getBoundingClientRect();
    const resting = parseFloat(win.getComputedStyle(host).bottom) || 0;
    let lift = 0;
    doc.querySelectorAll('[data-notices-clear]').forEach(part => {
      const box = part.getBoundingClientRect();
      if (!box.width || !box.height || box.right <= column.left || box.left >= column.right) return;
      lift = Math.max(lift, Math.ceil(win.innerHeight - box.top) + NOTICE_GAP);
    });
    if (lift > resting) host.style.bottom = `${lift}px`;
  }

  /* What the app has said this session, newest last: a message that faded
     before it was read can be read again (the palette's "Messages from this
     session"). Kept in memory only; nothing about it outlives the window. */
  const NOTICE_LOG_LIMIT = 50;
  const noticeLog = [];
  function notices() {
    return noticeLog.map(row => Object.assign({}, row));
  }

  function notify(doc, input, options = {}) {
    const host = noticeHost(doc);
    if (!host) return null;
    const state = normalize(input);
    const row = doc.createElement('div');
    row.className = `interaction-notice is-${state.kind}`;
    row.setAttribute('role', state.kind === 'failed' ? 'alert' : 'status');
    // A caller's words are said from the catalog when they are a message
    // (most callers pass English); an error's own text is shown as given.
    // Each names its message, as markup() does, so a message still showing
    // when the reader changes language is said in the new one.
    const said = text => t(String(text));
    const named = text => ` data-i18n="${escapeHtml(String(text))}"`;
    row.innerHTML = `<div><span class="interaction-state-label"${named(state.label)}>${escapeHtml(t(state.label))}</span>`
      + `${state.title ? `<strong${named(state.title)}>${escapeHtml(said(state.title))}</strong>` : ''}`
      + `${state.detail ? `<p${named(state.detail)}>${escapeHtml(said(state.detail))}</p>` : ''}`
      + `${state.recovery ? `<p class="interaction-state-recovery"${named(state.recovery)}>${escapeHtml(said(state.recovery))}</p>` : ''}</div>`
      + '<button type="button" class="interaction-notice-close" data-i18n-attrs="aria-label data-tip"'
      + ` data-i18n-data-tip="Remove this message from the screen." data-tip="${escapeHtml(t('Remove this message from the screen.'))}"`
      + ` data-i18n-aria-label="Dismiss status message" aria-label="${escapeHtml(t('Dismiss status message'))}">`
      + '&times;</button>';
    row.querySelector('button')?.addEventListener('click', () => row.remove());
    // The same words said again replace the earlier message rather than
    // stack a copy over it (a loading message belongs to its own task, so
    // each keeps its own).
    const key = state.kind === 'completed' && input?.saveKey
      ? `saved|${input.saveKey}`
      : `${state.kind}|${state.title}|${state.detail}|${state.recovery}`;
    row.setAttribute('data-notice-key', key);
    const standing = () => [...(host.querySelectorAll?.('.interaction-notice') || [])];
    if (state.kind !== 'loading') {
      standing().forEach(other => {
        if (other.getAttribute('data-notice-key') === key) other.remove();
      });
    }
    host.appendChild(row);
    // At most a few messages stand at once, so the column never climbs over
    // the controls above it: the oldest that is not a task still running
    // goes first. Every message stays in the session's log either way.
    // A phone's column is the screen's width: two stand there.
    const limit = (doc.defaultView?.innerWidth || 1024) <= 820 ? NOTICE_LIMIT - 1 : NOTICE_LIMIT;
    let excess = standing().length - limit;
    for (const old of standing()) {
      if (excess <= 0) break;
      if (old !== row && !old.classList.contains('is-loading')) { old.remove(); excess -= 1; }
    }
    clearOfMapBars(doc, host);
    noticeLog.push({
      kind: state.kind, label: t(state.label), at: Date.now(),
      title: state.title ? said(state.title) : '',
      detail: state.detail ? said(state.detail) : '',
      recovery: state.recovery ? said(state.recovery) : '',
    });
    if (noticeLog.length > NOTICE_LOG_LIMIT) noticeLog.splice(0, noticeLog.length - NOTICE_LOG_LIMIT);
    const duration = Number(options.duration ?? (state.kind === 'failed' ? 0 : 7000));
    if (duration > 0) {
      // A message being read -- under the pointer or holding the focus --
      // waits; it goes its full time after the reader leaves it.
      let timer = setTimeout(() => row.remove(), duration);
      const hold = () => { clearTimeout(timer); timer = 0; };
      const release = () => {
        if (timer || row.matches?.(':hover') || row.contains(doc.activeElement)) return;
        timer = setTimeout(() => row.remove(), duration);
      };
      row.addEventListener?.('pointerenter', hold);
      row.addEventListener?.('focusin', hold);
      row.addEventListener?.('pointerleave', release);
      row.addEventListener?.('focusout', () => setTimeout(release, 0));
    }
    return row;
  }

  function fallbackDisabledReason(control) {
    // The English words of a translated control are its data-i18n key.
    const text = String(control?.dataset?.i18n || control?.textContent || control?.getAttribute?.('aria-label') || '')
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
    // A section can say once what all of its controls wait for
    // (data-disabled-hint), which beats the stock sentence for each.
    return String(control.dataset?.disabledReason
      || reasons[control.id] || DEFAULT_DISABLED_REASONS[control.id]
      || controlTip(control) || control.closest?.('[data-disabled-hint]')?.dataset?.disabledHint
      || fallbackDisabledReason(control)).trim();
  }

  let activeDisabledTooltip = null;

  function setDisabled(control, disabled, reason = '') {
    if (!control) return;
    const unavailable = Boolean(disabled);
    if (!unavailable && activeDisabledTooltip && activeDisabledTooltip.control() === control) {
      activeDisabledTooltip.hide();
    }
    // A busy control that holds the keyboard's focus is disabled by its ARIA
    // state alone (busyControl): the native attribute would drop the focus.
    if ('disabled' in control && control.disabled !== unavailable
        && !(unavailable && control.dataset?.busyHeld)) {
      control.disabled = unavailable;
    }
    if (control.getAttribute?.('aria-disabled') !== String(unavailable)) {
      control.setAttribute?.('aria-disabled', String(unavailable));
    }
    if (unavailable) {
      // Said in the reader's language: the title and the screen reader's
      // description carry it as it is.
      const copy = t(String(reason || reasonFor(control)).trim());
      const alreadyExplained = Boolean(control.dataset.disabledReason);
      if (!alreadyExplained && !control.dataset.originalDisabledTitle) {
        const own = controlTip(control);
        if (own) control.dataset.originalDisabledTitle = own;
      }
      const arriving = control.dataset.disabledReason !== copy;
      // The control's own description (its help, written by its panel or
      // by the hint layer from its title) is lent to the reason, not lost:
      // kept whenever it is anything but a reason this put there, so help
      // written while the control was already disabled is kept too. It is
      // kept even when it reads as the reason: a control with no reason of
      // its own is explained by its own tip (reasonFor), and that is still
      // its description once it works.
      const described = control.getAttribute('aria-description');
      if (described !== null && described !== control.dataset.disabledReason) {
        control.dataset.originalDisabledDescription = described;
      }
      if (arriving) control.dataset.disabledReason = copy;
      if (controlTip(control) !== copy) control.setAttribute('title', copy);
      if (described !== copy) control.setAttribute('aria-description', copy);
      // Only when the reason is new or has changed its words. Re-asserting the
      // same one must not undo an Escape the reader has already pressed.
      if (arriving) activeDisabledTooltip?.revealIfPointerOn?.(control);
    } else {
      const generatedTitle = control.dataset.disabledReason || '';
      delete control.dataset.disabledReason;
      // Its own description comes back; only a reason this put there goes.
      // A control never explained keeps whatever describes it.
      const own = control.dataset.originalDisabledDescription;
      if (own !== undefined) {
        control.setAttribute('aria-description', own);
        delete control.dataset.originalDisabledDescription;
      } else if (generatedTitle && control.getAttribute('aria-description') === generatedTitle) {
        control.removeAttribute('aria-description');
      }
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
    if (control.dataset?.busyHeld) return true;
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

  /* Modules that mark their own controls busy disable them (or the fieldset
     around them), and a disabled control drops the keyboard's focus to the
     page. The control that had it is remembered, and when it is usable again
     -- and nothing else has taken the focus meanwhile -- it gets it back.
     Chromium blurs a control as it is disabled, before the observer hears of
     it; WebKit blurs it later, so the observer still finds it focused. */
  function keepFocusThroughDisabling(doc) {
    let dropped = null;
    let parked = null;
    const lost = () => !doc.activeElement || doc.activeElement === doc.body;
    doc.addEventListener('focusin', () => { parked = null; }, true);
    doc.addEventListener('focusout', event => {
      if (event.relatedTarget) return;
      const node = event.target;
      dropped = node;
      // Only the blur of this very task counts: a click on the page's
      // background must not park a control that is disabled later.
      setTimeout(() => { if (dropped === node) dropped = null; }, 0);
    }, true);
    const keeper = {
      // The control waiting for its focus back, while it is still in the
      // page: a panel redrawn meanwhile hands the focus to its twin instead
      // (shared-helpers.js keepFocus).
      parked: () => (parked?.isConnected && lost() ? parked : null),
      park(node) { parked = node; },
      changed(target) {
        if (parked && target.contains?.(parked)) {
          if (!parked.isConnected) { parked = null; return; }
          if (parked.matches?.(':disabled')) return;
          const node = parked;
          parked = null;
          if (lost()) node.focus?.({ preventScroll: true });
          return;
        }
        const active = doc.activeElement;
        const candidate = active && active !== doc.body && target.contains?.(active) ? active : dropped;
        if (candidate && target.contains?.(candidate) && candidate.matches?.(':disabled')) parked = candidate;
      },
    };
    focusKeepers.set(doc, keeper);
    return keeper;
  }
  const focusKeepers = new WeakMap();
  function parkedFocus(doc) {
    return doc ? focusKeepers.get(doc)?.parked() || null : null;
  }
  // A redrawn control that is still disabled waits for the focus in turn.
  function parkFocus(doc, node) {
    if (doc && node) focusKeepers.get(doc)?.park(node);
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
    let watching = null;
    const hide = () => {
      tooltip.classList.add('hidden');
      shownFor = null;
      if (watching) { clearInterval(watching); watching = null; }
    };
    /* The control can go while the pointer rests where it was: its page
       gives way to a studio's frame, or its card is drawn again. No
       pointerout follows, and the reason stayed over the next page. */
    const leaveWithControl = () => {
      if (!shownFor?.isConnected || shownFor.getClientRects?.().length === 0) hide();
    };
    const reveal = node => {
      const control = node?.closest?.('[data-disabled-reason]');
      if (!control) return;
      shownFor = control;
      const box = control.getBoundingClientRect();
      // The reason is said when shown: a catalog message in the reader's
      // language, any other reason as written.
      tooltip.textContent = t(control.dataset.disabledReason);
      tooltip.classList.remove('hidden');
      tooltip.style.left = `${Math.max(8, Math.min(box.left, innerWidth - 330))}px`;
      // Under the control, or over it where the window ends: never on it.
      const height = tooltip.offsetHeight;
      const under = box.bottom + 8;
      tooltip.style.top = `${under + height > innerHeight - 8 ? Math.max(8, box.top - height - 8) : under}px`;
      watching ||= setInterval(leaveWithControl, 200);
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
    const keeper = keepFocusThroughDisabling(doc);
    const observer = typeof MutationObserver === 'undefined' ? null
      : new MutationObserver(records => {
          records.forEach(record => {
            if (record.type === 'childList') {
              record.addedNodes.forEach(node => {
                if (node.nodeType !== 1) return;
                // :disabled also matches controls inside a busy fieldset.
                // Do not turn that temporary inherited state into a permanent
                // lock on a newly mounted control.
                if (controlIsDisabled(node) && node.matches?.(
                  'button:disabled, input:disabled, select:disabled, textarea:disabled, [aria-disabled="true"]')) {
                  setDisabled(node, true, reasonFor(node, reasons));
                }
                explainDisabled(node, reasons);
              });
              return;
            }
            const control = record.target;
            keeper.changed(control);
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

  /* ---- Work in progress ------------------------------------------------
     Anything the author starts that the app then waits on says so. track()
     marks the control that started it busy (a spinner, disabled against a
     second press, optionally a "Working…" label that grows a clock after a
     couple of seconds), dims the region the answer will fill, and holds a
     "still working" notice if the wait runs long; all of it ends however the
     task ends. activity() drives the thin bar along the top of the window
     that any tracked task, or any request that takes a while, raises. */
  const BUSY_CLOCK_AFTER_MS = 2000;
  const BUSY_NOTICE_AFTER_MS = 6000;
  const BUSY_REASON = 'Working on it. This comes back when it finishes.';
  const ACTIVITY_SHOW_AFTER_MS = 600;

  const activityState = new WeakMap();
  // Tracked waits that may hold a notice, oldest first, per document.
  const noticeQueues = new WeakMap();

  function noticeHolders(doc) {
    const key = doc || globalThis;
    if (!noticeQueues.has(key)) noticeQueues.set(key, []);
    return noticeQueues.get(key);
  }

  function activityFor(doc) {
    if (!doc?.body) return null;
    let entry = activityState.get(doc);
    if (entry) return entry;
    entry = { count: 0, timer: null, bar: null };
    activityState.set(doc, entry);
    return entry;
  }

  function activityBar(doc, entry) {
    if (entry.bar?.isConnected) return entry.bar;
    const bar = doc.getElementById('app-activity-bar') || doc.createElement('div');
    bar.id = 'app-activity-bar';
    bar.className = 'app-activity-bar';
    bar.setAttribute('aria-hidden', 'true');
    if (!bar.isConnected) doc.body.appendChild(bar);
    entry.bar = bar;
    return bar;
  }

  /* ---- Quiet work ------------------------------------------------------
     Work the author did not ask for yet (the app reopening the last world
     as it starts) runs out of sight: no bar, no busy control, no notice.
     quietWork() hands back a handle that track() and activity() honour
     until reveal() is called, when the author asks for that work after
     all; from then on it shows as any other wait would. A request is
     quiet when it carries the handle's signal or reads one of its paths
     (quietRequest), so the fetch wrapper can leave its bar down too. */
  const quietHandles = new Set();

  function quietWork(options = {}) {
    const paths = (options.paths || []).map(String).filter(Boolean);
    let quiet = true;
    let waiting = [];
    const handle = {
      get quiet() { return quiet; },
      // Show the work from now on; anything waiting starts showing at once.
      reveal() {
        if (!quiet) return;
        quiet = false;
        quietHandles.delete(handle);
        const ready = waiting;
        waiting = [];
        ready.forEach(show => show());
      },
      whenRevealed(show) {
        if (quiet) waiting.push(show);
        else show();
      },
      // The work is over: its requests are no longer its, and a later
      // reveal has nothing to show.
      end() {
        quietHandles.delete(handle);
        waiting = [];
      },
      covers(url, init) {
        if (options.signal && init?.signal === options.signal) return true;
        const path = String(url?.pathname ?? url ?? '');
        return paths.some(prefix => path === prefix || path.startsWith(`${prefix}/`));
      },
    };
    quietHandles.add(handle);
    return handle;
  }

  /** The quiet handle a request belongs to, if any (see quietWork). */
  function quietRequest(url, init) {
    for (const handle of quietHandles) {
      if (handle.quiet && handle.covers(url, init)) return handle;
    }
    return null;
  }

  /** Count one piece of work in progress; call the returned function once
      when it ends. The bar shows only for work that outlasts a blink.
      options.quiet (a quietWork handle) holds it back until revealed. */
  function activity(doc, options = {}) {
    const quiet = options.quiet;
    if (quiet?.quiet) {
      let end = null;
      let ended = false;
      quiet.whenRevealed(() => {
        if (!ended) end = activity(doc);
      });
      return () => {
        ended = true;
        end?.();
      };
    }
    const entry = activityFor(doc);
    if (!entry) return () => {};
    entry.count += 1;
    if (entry.count === 1 && !entry.timer) {
      entry.timer = setTimeout(() => {
        entry.timer = null;
        if (entry.count > 0) {
          activityBar(doc, entry).classList.add('is-active');
          doc.body.classList.add('app-is-working');
        }
      }, ACTIVITY_SHOW_AFTER_MS);
    }
    let ended = false;
    return () => {
      if (ended) return;
      ended = true;
      entry.count = Math.max(0, entry.count - 1);
      if (entry.count) return;
      clearTimeout(entry.timer);
      entry.timer = null;
      // Most work ends before the bar was ever shown. remove() rewrites the
      // class attribute even when the class is not there, and on <body>
      // that woke every page-wide observer at the end of every request (a
      // hover reading's included); a forced toggle writes only a change.
      entry.bar?.classList.toggle('is-active', false);
      doc.body.classList.toggle('app-is-working', false);
    };
  }

  function formatElapsed(ms) {
    const seconds = Math.floor(ms / 1000);
    if (seconds < 60) return `${seconds} s`;
    return `${Math.floor(seconds / 60)} min ${String(seconds % 60).padStart(2, '0')} s`;
  }

  /* A natively disabled button gives up the keyboard's focus to the page, so
     a control that has the focus when its work starts is held instead: it
     says aria-busy and aria-disabled, keeps the focus, and its presses are
     swallowed here until the work ends, so it still cannot start the work
     twice. A control without the focus (a pointer press in WebKit leaves the
     focus where it was) is disabled natively, as before. */
  const heldDocuments = new WeakSet();
  function swallowHeldPresses(doc) {
    if (!doc?.addEventListener || heldDocuments.has(doc)) return;
    heldDocuments.add(doc);
    const swallow = event => {
      if (!event.target?.closest?.('[data-busy-held]')) return;
      if (event.type === 'keydown' && event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      event.stopImmediatePropagation();
    };
    doc.addEventListener('click', swallow, true);
    doc.addEventListener('keydown', swallow, true);
  }

  function holdsFocus(doc, control) {
    const active = doc?.activeElement;
    return Boolean(active && active !== doc.body
      && (active === control || control.contains?.(active)));
  }

  // Overlapping work shares the first snapshot and restores it only once.
  const controlState = new WeakMap();

  function busyControl(doc, control, working) {
    let entry = controlState.get(control);
    if (!entry) {
      entry = {count: 0, started: Date.now(), display: startBusyControl(doc, control, working)};
      controlState.set(control, entry);
    }
    entry.count += 1;
    let ended = false;
    return {
      tick() {
        entry.display.tick(Date.now() - entry.started);
      },
      restore() {
        if (ended) return;
        ended = true;
        entry.count -= 1;
        if (entry.count) return;
        controlState.delete(control);
        entry.display.restore();
      },
    };
  }

  function startBusyControl(doc, control, working) {
    const saved = {
      nodes: Array.from(control.childNodes),
      disabled: controlIsDisabled(control),
      busy: control.getAttribute('aria-busy'),
    };
    const held = !saved.disabled && holdsFocus(doc, control);
    if (held) {
      swallowHeldPresses(doc);
      control.dataset.busyHeld = 'true';
    }
    control.classList.add('is-busy');
    control.setAttribute('aria-busy', 'true');
    // Through setDisabled, so the disabled-reason tooltip says why and the
    // observer that mirrors disabled to aria-disabled stays in step.
    setDisabled(control, true, BUSY_REASON);
    const spinner = doc.createElement('span');
    spinner.className = 'busy-spinner';
    spinner.setAttribute('aria-hidden', 'true');
    // An icon button (a card's pencil, its bin) has no room for words: the
    // spinner takes the icon's place, and the words stay in its tooltip.
    // "Renaming… 3 s" used to spill out of the pencil over its neighbours.
    const iconOnly = !String(control.textContent || '').trim();
    const label = working && !iconOnly ? doc.createElement('span') : null;
    const replaced = Boolean(label) || iconOnly;
    if (label) {
      label.className = 'busy-label';
      label.textContent = t(String(working));
      control.replaceChildren(spinner, label);
    } else if (iconOnly) {
      control.replaceChildren(spinner);
    } else {
      control.insertBefore(spinner, control.firstChild);
    }
    return {
      tick(elapsed) {
        if (label && elapsed >= BUSY_CLOCK_AFTER_MS) {
          label.textContent = `${t(String(working))} ${formatElapsed(elapsed)}`;
        }
      },
      restore() {
        control.classList.remove('is-busy');
        if (saved.busy === null) control.removeAttribute('aria-busy');
        else control.setAttribute('aria-busy', saved.busy);
        if (replaced) control.replaceChildren(...saved.nodes);
        else spinner.remove();
        if (held) delete control.dataset.busyHeld;
        // Hand the control back as it was; whatever the caller decides next
        // (for instance "nothing left to apply") runs after this. A control
        // that was already disabled is re-disabled natively so its own
        // reason, not the busy one, explains it again.
        setDisabled(control, false);
        if (saved.disabled) {
          if ('disabled' in control) control.disabled = true;
          else setDisabled(control, true);
        }
      },
    };
  }

  const regionState = new WeakMap();

  function busyRegion(region) {
    let entry = regionState.get(region);
    if (!entry) {
      entry = {
        count: 0,
        busy: region.getAttribute('aria-busy'),
        dimmed: region.classList.contains('busy-region'),
      };
      regionState.set(region, entry);
    }
    entry.count += 1;
    region.setAttribute('aria-busy', 'true');
    region.classList.add('busy-region');
    let ended = false;
    return () => {
      if (ended) return;
      ended = true;
      entry.count -= 1;
      if (entry.count) return;
      regionState.delete(region);
      if (entry.dimmed) region.classList.add('busy-region');
      else region.classList.remove('busy-region');
      if (entry.busy === null) region.removeAttribute('aria-busy');
      else region.setAttribute('aria-busy', entry.busy);
    };
  }

  /**
   * Run ``task`` (a function returning a promise, or a promise) and show that
   * it is working until it settles. Resolves or rejects exactly as the task.
   *
   * options.control  a button (or list) that started the work
   * options.working  its label while working, e.g. 'Saving…' (it keeps its
   *                  own label, with a spinner, when omitted)
   * options.region   an element (or list) the answer will fill; dimmed
   * options.notice   { title, detail, after } for the held notice shown when
   *                  the wait outlasts ``after`` ms (default 6 s); false for
   *                  none
   * options.onTick   called each second with the elapsed milliseconds
   * options.quiet    a quietWork handle: nothing shows until it is revealed,
   *                  and the notice's wait counts from the reveal
   */
  async function track(doc, task, options = {}) {
    const list = value => (Array.isArray(value) ? value : [value]).filter(Boolean);
    let started = Date.now();
    let shown = false;
    let settled = false;
    let endActivity = () => {};
    let controls = [];
    let regions = [];
    const noticeOptions = options.notice === false ? null : (options.notice || {});
    let notice = null;
    // One held notice at a time: a wait inside another (the example's open
    // runs the world's own open) is said by the outer one alone. Opening
    // the example stacked "Still opening the example world" over "Still
    // opening this world".
    const holder = {};
    const holders = noticeOptions ? noticeHolders(doc) : null;
    const show = () => {
      if (shown || settled) return;
      shown = true;
      started = Date.now();
      endActivity = activity(doc);
      controls = list(options.control).map(control => busyControl(doc, control, options.working || ''));
      regions = list(options.region).map(busyRegion);
      holders?.push(holder);
    };
    if (options.quiet?.quiet) options.quiet.whenRevealed(show);
    else show();
    const tick = () => {
      if (!shown) return;
      const elapsed = Date.now() - started;
      controls.forEach(control => control.tick(elapsed));
      options.onTick?.(elapsed);
      if (noticeOptions && !notice && holders[0] === holder
          && elapsed >= Number(noticeOptions.after ?? BUSY_NOTICE_AFTER_MS)) {
        notice = notify(doc, {
          kind: 'loading',
          title: noticeOptions.title || 'Still working',
          detail: noticeOptions.detail
            || 'This one takes a little longer. It is still working; you can keep going elsewhere.',
        }, { duration: 0 });
      }
    };
    const ticker = setInterval(tick, 1000);
    try {
      return await (typeof task === 'function' ? task() : task);
    } finally {
      settled = true;
      clearInterval(ticker);
      notice?.remove();
      if (holders?.includes(holder)) holders.splice(holders.indexOf(holder), 1);
      regions.forEach(restore => restore());
      controls.forEach(control => control.restore());
      endActivity();
    }
  }

  return Object.freeze({
    KINDS,
    DEFAULT_DISABLED_REASONS,
    track,
    activity,
    quietWork,
    quietRequest,
    formatElapsed,
    normalize,
    markup,
    render,
    notify,
    notices,
    reasonFor,
    setDisabled,
    controlIsDisabled,
    parkedFocus,
    parkFocus,
    explainDisabled,
    setupDisabledExplanations,
    estimateConfidence,
  });
}));
