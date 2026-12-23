/* Arrange the original Sculpt controls without replacing their editor owners. */
'use strict';
const sculptWorkspaceMounts = new WeakMap();
window.AtlasSculptWorkspace = {mount() {
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const node = id => document.getElementById(id);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const panel = node('editor-toolbar');
  if (!panel) return null;
  const existing = sculptWorkspaceMounts.get(panel);
  if (existing) return existing.init();
  const listeners = [];
  let disposed = false;
  let epoch = 0;
  function attach(row) {
    const current = epoch;
    row.listener = event => { if (!disposed && current === epoch) row.callback(event); };
    row.target.addEventListener(row.type, row.listener, row.capture);
  }
  function listen(target, type, callback, capture = false) {
    const row = {target, type, callback, capture};
    listeners.push(row); attach(row);
  }
  const body = panel.querySelector('.sculptor-body');
  const picker = panel.querySelector('.sculpt-tool-picker');
  const nav = panel.querySelector('.sculpt-task-nav');
  const shelf = panel.querySelector('.sculpt-tool-shelf');
  const settings = panel.querySelector('.sculpt-tool-settings');
  const select = node('sculpt-tool-select');
  const browse = node('sculpt-browse-tools');
  const buttons = [...shelf.querySelectorAll('[data-tool]')];
  // Folded to its rail the palette is icons alone, so each tool's tooltip
  // leads with its name (ui-hints says it in the reader's language).
  for (const button of buttons) {
    button.dataset.tipName = button.querySelector('span[data-i18n]')?.dataset.i18n
      || button.textContent.trim();
  }
  const groupLabels = new Map();
  for (const group of shelf.children) {
    const options = document.createElement('optgroup');
    const heading = group.querySelector(':scope > span');
    const label = heading.dataset.i18n;
    if (label) groupLabels.set(options, label);
    options.label = label ? t(label) : heading.textContent;
    for (const button of group.querySelectorAll('[data-tool]')) {
      const option = document.createElement('option');
      option.value = button.dataset.tool;
      const key = button.querySelector('span[data-i18n]')?.dataset.i18n;
      option.textContent = key ? t(key) : button.textContent.trim();
      if (key) option.dataset.i18n = key;
      options.append(option);
    }
    select.append(options);
  }
  const actions = node('btn-undo-edit').parentElement;
  actions.classList.add('sculpt-document-actions');
  actions.setAttribute('aria-label', t('Sculpt history and rebuild'));
  const status = node('sculpt-status');
  const workarea = document.createElement('div');
  workarea.className = 'sculpt-workarea';
  const palette = document.createElement('div');
  palette.className = 'sculpt-palette';
  palette.append(picker, shelf);
  const inspector = document.createElement('div');
  inspector.className = 'sculpt-inspector';
  const content = document.createElement('div');
  content.className = 'sculpt-scroll-content';
  const inspectorHead = document.createElement('div');
  inspectorHead.className = 'sculpt-inspector-head';
  inspectorHead.append(nav);
  inspector.append(inspectorHead, content);
  workarea.append(palette, inspector);
  body.append(workarea);

  const tabs = new Map();
  const panes = new Map();
  let task = 'settings';
  const scrollPositions = new Map();
  nav.setAttribute('role', 'tablist');
  for (const key of ['settings', 'preview', 'edits']) {
    const tab = node(`sculpt-open-${key}`);
    const pane = document.createElement('section');
    pane.id = `sculpt-task-${key}`;
    pane.className = 'sculpt-task-pane';
    pane.setAttribute('role', 'tabpanel');
    pane.setAttribute('aria-labelledby', tab.id);
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-controls', pane.id);
    tabs.set(key, tab); panes.set(key, pane); content.append(pane);
  }
  const help = node('sculpt-open-help');
  const compare = node('sculpt-open-compare');
  // Help remains available beside the tabs; Compare belongs to edit review.
  inspectorHead.append(help);
  help.classList.add('sculpt-help-action');
  help.setAttribute('aria-controls', 'sculpt-shortcuts');
  compare.setAttribute('aria-controls', 'rebuild-drafts-panel');
  panes.get('settings').append(settings, panel.querySelector('.terrain-workflow-guide'), node('sculpt-shortcuts'));
  panes.get('preview').append(node('sculpt-preview-panel'), node('sculpt-quick-look'));
  const edits = document.createElement('section');
  edits.id = 'sculpt-edit-review'; edits.setAttribute('aria-label', t('Edits and rebuild plan'));
  const heading = document.createElement('h3');
  heading.textContent = t('Edits and rebuild plan'); heading.dataset.i18n = 'Edits and rebuild plan';
  edits.append(heading, node('editor-impact-preview'), node('sculpt-pending-list'),
    node('sculpt-pending-empty'), node('applied-edits-panel'), node('editor-edit-plan'));
  const draftsPanel = node('rebuild-drafts-panel');
  const draftsPlace = node('sculpt-rebuild-drafts-place');
  panes.get('edits').append(edits, compare, draftsPlace);
  if (draftsPanel.parentElement !== node('flat-rebuild-drafts-host')) draftsPlace.after(draftsPanel);
  heading.append(node('pending-edits-count'));
  const tabCount = document.createElement('span');
  tabCount.id = 'sculpt-task-count'; tabCount.className = 'badge'; tabCount.hidden = true;
  node('sculpt-open-edits').append(tabCount);
  node('sculpt-control-grid').before(node('sculpt-gesture-hint'), node('sculpt-ground-limit'));
  // Leave any future, unclassified controls reachable in Shape as well.
  const originalWorkbench = panel.querySelector('.sculpt-workbench');
  panes.get('settings').append(...originalWorkbench.children);
  originalWorkbench.remove();
  for (const child of [...body.children]) {
    if (![workarea, actions, status].includes(child)) panes.get('settings').append(child);
  }
  body.append(workarea, actions, status);

  function showTask(key, {focus = false} = {}) {
    if (!panes.has(key)) return;
    scrollPositions.set(task, content.scrollTop);
    task = key;
    for (const [name, pane] of panes) {
      const selected = name === key;
      pane.hidden = !selected;
      tabs.get(name).setAttribute('aria-selected', String(selected));
      tabs.get(name).tabIndex = selected ? 0 : -1;
    }
    content.scrollTop = scrollPositions.get(key) || 0;
    if (focus) tabs.get(key).focus({preventScroll: true});
  }
  for (const [key, tab] of tabs) {
    listen(tab, 'click', () => {
      showTask(key);
      if (key === 'settings') content.scrollTop = 0;
    });
    listen(tab, 'keydown', event => {
      const names = [...tabs.keys()];
      const index = names.indexOf(key);
      const next = {ArrowLeft: names[(index + names.length - 1) % names.length],
        ArrowRight: names[(index + 1) % names.length], Home: names[0], End: names.at(-1)}[event.key];
      if (!next) return;
      event.preventDefault(); showTask(next, {focus: true});
    });
  }
  function reveal(target, key) {
    showTask(key);
    if (target.tagName === 'DETAILS') target.open = true;
    const focus = target.tagName === 'DETAILS' ? target.querySelector('summary') : target;
    focus.focus({preventScroll: true});
    content.scrollTop += target.getBoundingClientRect().top - content.getBoundingClientRect().top;
  }
  listen(help, 'click', () => reveal(node('sculpt-shortcuts'), 'settings'));
  listen(compare, 'click', () => reveal(node('rebuild-drafts-panel'), 'edits'));
  /* With no edit there is nothing to compare: the Compare bar and the
     draft builder step aside, unless a draft is already listed or open. */
  function syncCompare(count) {
    const drafts = node('rebuild-drafts-panel');
    const listed = Boolean(drafts?.open || drafts?.querySelector('.rebuild-draft-card'));
    compare.hidden = !count;
    if (drafts && drafts.parentElement !== node('flat-rebuild-drafts-host')) drafts.hidden = !count && !listed;
  }
  syncCompare(0);
  listen(node('sculpt-open-preview'), 'click', () => { node('sculpt-quick-look').open = true; });
  // Rebuild review populates this plan in place, so returning from its modal
  // must leave the measured boundary and recovery controls in the active pane.
  listen(node('btn-apply-resimulate'), 'click', () => showTask('edits'));
  showTask('settings');

  const catalogue = document.createElement('section');
  catalogue.id = 'sculpt-tool-catalogue'; catalogue.hidden = true;
  catalogue.setAttribute('aria-label', t('Browse Sculpt tools'));
  const head = document.createElement('div'); head.className = 'sculpt-catalogue-head';
  const title = document.createElement('strong');
  title.textContent = t('All {count} tools', {count: buttons.length});
  const close = document.createElement('button');
  close.type = 'button'; close.className = 'btn btn-ghost btn-sm';
  close.dataset.tip = 'Close the catalogue and return to the active tool.';
  close.textContent = t('Back to settings'); close.dataset.i18n = 'Back to settings';
  const search = document.createElement('input');
  search.type = 'search'; search.placeholder = t('Find a tool');
  search.setAttribute('aria-label', t('Find a Sculpt tool'));
  head.append(title, close, search); catalogue.append(head); body.append(catalogue);
  function filter() {
    const words = search.value.trim().toLowerCase().split(/\s+/);
    for (const button of buttons) {
      const text = `${button.textContent} ${button.title} ${button.dataset.tip || ''}`.toLowerCase();
      button.hidden = !words.every(word => text.includes(word));
    }
    for (const group of shelf.children) group.hidden = ![...group.querySelectorAll('[data-tool]')].some(button => !button.hidden);
    title.textContent = search.value.trim()
      ? t('{count} matching tools', {count: buttons.filter(button => !button.hidden).length})
      : t('All {count} tools', {count: buttons.length});
  }
  function revealSelection() {
    const button = buttons.find(item => item.dataset.tool === select.value);
    if (!button || !catalogue.hidden) return;
    const bounds = button.getBoundingClientRect(), viewport = palette.getBoundingClientRect();
    const top = viewport.top + picker.getBoundingClientRect().height;
    if (!viewport.height || (bounds.top >= top && bounds.bottom <= viewport.bottom)) return;
    // It comes to rest a little under the picker; in a short palette (a
    // phone, with an edit pending) that rest could leave its foot below the
    // view, so then it rises until the foot shows, never past the picker.
    let shift = bounds.top - top - 28;
    if (bounds.bottom - shift > viewport.bottom) shift = Math.min(Math.ceil(bounds.bottom - viewport.bottom), bounds.top - top);
    palette.scrollTop += shift;
  }
  function showCatalogue(show, {focus = true} = {}) {
    catalogue.hidden = !show;
    browse.setAttribute('aria-expanded', String(show));
    (show ? catalogue : palette).append(shelf);
    for (const element of [workarea, actions]) element.inert = show;
    search.value = ''; filter();
    if (show) { if (focus) search.focus(); }
    else { revealSelection(); if (focus) select.focus({preventScroll: true}); }
  }
  listen(browse, 'click', () => showCatalogue(catalogue.hidden));
  listen(close, 'click', () => {
    showCatalogue(false); showTask('settings'); content.scrollTop = 0;
  });
  listen(search, 'input', filter);
  listen(window, 'atlas:interface-language-changed', () => {
    for (const [group, label] of groupLabels) group.label = t(label);
    if (!catalogue.hidden) filter();
  });
  listen(catalogue, 'keydown', event => {
    if (event.key !== 'Escape') return;
    event.preventDefault(); event.stopPropagation(); showCatalogue(false);
  });
  listen(select, 'change', () => {
    buttons.find(button => button.dataset.tool === select.value)?.click();
  });
  listen(shelf, 'click', event => {
    if (!event.target.closest('[data-tool]')) return;
    if (!catalogue.hidden) showCatalogue(false);
    showTask('settings'); content.scrollTop = 0;
  });
  const header = panel.querySelector(':scope > summary');
  let observer;
  function observeHeader() {
    const current = epoch;
    observer = new ResizeObserver(() => {
      if (!disposed && current === epoch) panel.style.setProperty('--sculpt-head-h',
        `${header.getBoundingClientRect().height}px`);
      if (!disposed && current === epoch) panel.style.setProperty('--sculpt-picker-h',
        `${picker.getBoundingClientRect().height}px`);
    });
    observer.observe(header);
    observer.observe(picker);
  }
  observeHeader();
  /* One pair folds and closes the Sculptor: Hide controls and the ×. The
     header's own chevrons (the summary's fold) closed it as well, so it
     had four (fresh-eyes walkthrough, Delta V16); a click on the open
     header's words now does nothing. Heard on the way down: the panel's own
     handle (map-panel-move.js) listens too, and closes a heading it is
     clicked on unless the click is already answered. */
  header.tabIndex = -1;
  listen(header, 'click', event => {
    if (panel.open && !event.target.closest('button, a, input, select, label')) event.preventDefault();
  }, true);
  listen(panel, 'toggle', () => {
    if (!panel.open) showCatalogue(false, {focus: false});
    else revealSelection();
  });
  // The rail holds the palette alone: folding puts the catalogue away and
  // brings the shelf home first. (The editor's own listener folds first.)
  listen(node('btn-minimize-sculptor'), 'click', () => {
    if (panel.classList.contains('is-minimized')) showCatalogue(false, {focus: false});
    else revealSelection();
  });
  panel.classList.add('sculpt-workspace-ready');
  const activeIcon = document.createElement('span');
  activeIcon.className = 'sculpt-selected-icon'; activeIcon.setAttribute('aria-hidden', 'true');
  node('sculpt-tool-name').before(activeIcon);
  let active;
  const workspace = {init() {
    if (disposed) {
      disposed = false;
      for (const row of listeners) attach(row);
      observeHeader();
    }
    return workspace;
  }, dispose() {
    if (disposed) return;
    showCatalogue(false, {focus: false});
    disposed = true; epoch += 1;
    for (const row of listeners) row.target.removeEventListener(row.type, row.listener, row.capture);
    observer.disconnect();
  }, showSettings() {
    if (!disposed) showTask('settings');
  }, syncCount(count) {
    if (disposed) return;
    tabCount.textContent = deviceNumber(Number(count));
    tabCount.hidden = !count;
    syncCompare(count);
  }, focusMap() {
    if (disposed) return;
    const map = node('map-container');
    if (map) { map.tabIndex = -1; map.focus({preventScroll: true}); }
  }, sync(tool) {
    if (disposed) return;
    select.value = tool;
    if (tool !== active) {
      active = tool;
      showTask('settings'); content.scrollTop = 0;
      const button = buttons.find(item => item.dataset.tool === tool);
      const icon = button?.querySelector('svg');
      activeIcon.replaceChildren(...(icon ? [icon.cloneNode(true)] : []));
      revealSelection();
    }
  }};
  sculptWorkspaceMounts.set(panel, workspace);
  return workspace;
}};
