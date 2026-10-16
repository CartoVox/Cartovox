/* The Sculpt workbench presents the editor's original controls and actions. */
'use strict';
const sculptWorkspaceMounts = new WeakMap();
window.AtlasSculptWorkspace = {mount() {
  const node = id => document.getElementById(id);
  // The workbench's own words in the reader's language (web/interface-language.js).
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
    row.target.addEventListener(row.type, row.listener);
  }
  function listen(target, type, callback) {
    const row = {target, type, callback};
    listeners.push(row);
    attach(row);
  }
  const body = panel.querySelector('.sculptor-body');
  const picker = panel.querySelector('.sculpt-tool-picker');
  const nav = panel.querySelector('.sculpt-task-nav');
  const shelf = panel.querySelector('.sculpt-tool-shelf');
  const select = node('sculpt-tool-select');
  const browse = node('sculpt-browse-tools');
  const buttons = [...shelf.querySelectorAll('[data-tool]')];
  for (const group of shelf.children) {
    const options = document.createElement('optgroup');
    // A label that names its message says it in the reader's language,
    // and keeps saying it after the language changes.
    const heading = group.querySelector(':scope > span');
    options.label = heading.dataset.i18n ? t(heading.dataset.i18n) : heading.textContent;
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
  const content = document.createElement('div');
  content.className = 'sculpt-scroll-content';
  const actions = node('btn-undo-edit').parentElement;
  actions.classList.add('sculpt-document-actions');
  actions.setAttribute('aria-label', t('Sculpt history and rebuild'));
  const status = node('sculpt-status');
  for (const child of [...body.children]) {
    if (![picker, nav, actions, status].includes(child)) content.append(child);
  }
  // The illustrated originals stay beside their settings. Browse temporarily
  // expands this same shelf; there is still only one owner for every tool.
  const workarea = document.createElement('div');
  workarea.className = 'sculpt-workarea';
  const palette = document.createElement('div');
  palette.className = 'sculpt-palette';
  palette.append(shelf);
  workarea.append(palette, content);
  body.append(workarea, actions, status);
  node('sculpt-control-grid').after(node('sculpt-gesture-hint'));

  const catalogue = document.createElement('section');
  catalogue.id = 'sculpt-tool-catalogue';
  catalogue.hidden = true;
  catalogue.setAttribute('aria-label', t('Browse Sculpt tools'));
  const head = document.createElement('div');
  head.className = 'sculpt-catalogue-head';
  const title = document.createElement('strong');
  title.textContent = t('All {count} tools', {count: buttons.length});
  const close = document.createElement('button');
  close.type = 'button'; close.className = 'btn btn-ghost btn-sm';
  close.textContent = t('Back to settings');
  close.dataset.i18n = 'Back to settings';
  const search = document.createElement('input');
  search.type = 'search'; search.placeholder = t('Find a tool');
  search.setAttribute('aria-label', t('Find a Sculpt tool'));
  head.append(title, close, search);
  catalogue.append(head); body.append(catalogue);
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
    if (viewport.height && (bounds.top < viewport.top || bounds.bottom > viewport.bottom))
      palette.scrollTop += bounds.top - viewport.top - 28;
  }
  function showCatalogue(show, {focus = true} = {}) {
    catalogue.hidden = !show;
    browse.setAttribute('aria-expanded', String(show));
    (show ? catalogue : palette).append(shelf);
    for (const element of [picker, workarea, nav, actions]) element.inert = show;
    if (show) { search.value = ''; filter(); if (focus) search.focus(); }
    else { search.value = ''; filter(); revealSelection(); if (focus) select.focus({preventScroll: true}); }
  }
  listen(browse, 'click', () => showCatalogue(catalogue.hidden));
  listen(close, 'click', () => showCatalogue(false));
  listen(search, 'input', filter);
  listen(catalogue, 'keydown', event => {
    if (event.key !== 'Escape') return;
    event.preventDefault(); event.stopPropagation(); showCatalogue(false);
  });
  listen(select, 'change', () => buttons.find(button => button.dataset.tool === select.value)?.click());
  listen(shelf, 'click', event => {
    if (event.target.closest('[data-tool]')) {
      if (!catalogue.hidden) showCatalogue(false);
      content.scrollTop = 0;
    }
  });

  const edits = document.createElement('section');
  edits.id = 'sculpt-edit-review'; edits.setAttribute('aria-label', t('Edits and rebuild plan'));
  const heading = document.createElement('h3'); heading.textContent = t('Edits and rebuild plan');
  heading.dataset.i18n = 'Edits and rebuild plan';
  node('editor-impact-preview').before(edits);
  edits.append(heading, node('pending-edits-count'), node('editor-impact-preview'), node('sculpt-pending-list'),
    node('applied-edits-panel'), node('editor-edit-plan'));
  function reveal(target) {
    showCatalogue(false, {focus: false});
    if (target.tagName === 'DETAILS') target.open = true;
    const focus = target.tagName === 'DETAILS' ? target.querySelector('summary') : target;
    if (!focus.matches('summary,input,select,button,a')) focus.tabIndex = -1;
    focus.focus({preventScroll: true});
    content.scrollTop += target.getBoundingClientRect().top - content.getBoundingClientRect().top;
  }
  for (const [id, target] of [
    ['sculpt-open-settings', panel.querySelector('.sculpt-tool-settings')],
    ['sculpt-open-preview', node('sculpt-quick-look')],
    ['sculpt-open-edits', edits], ['sculpt-open-compare', node('rebuild-drafts-panel')],
    ['sculpt-open-help', node('sculpt-shortcuts')],
  ]) listen(node(id), 'click', () => reveal(target));
  // Live preview switches stay at the top of the preview task, before Quick
  // look's simulation preview. Its terrain-only statement keeps its own owner.
  listen(node('sculpt-open-preview'), 'click', () => {
    if (!node('sculpt-preview-panel').matches('.hidden,[hidden]')) reveal(node('sculpt-preview-panel'));
  });
  const header = panel.querySelector(':scope > summary');
  let observer;
  function observeHeader() {
    const current = epoch;
    observer = new ResizeObserver(() => {
      if (!disposed && current === epoch) panel.style.setProperty('--sculpt-head-h',
        `${header.getBoundingClientRect().height}px`);
    });
    observer.observe(header);
  }
  observeHeader();
  listen(panel, 'toggle', () => { if (!panel.open) showCatalogue(false, {focus: false}); });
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
    disposed = true;
    epoch += 1;
    for (const row of listeners) row.target.removeEventListener(row.type, row.listener);
    observer.disconnect();
  }, focusMap() {
    if (disposed) return;
    const map = node('map-container');
    if (map) { map.tabIndex = -1; map.focus({preventScroll: true}); }
  }, sync(tool) {
    if (disposed) return;
    select.value = tool;
    if (tool !== active) {
      active = tool; content.scrollTop = 0;
      const button = buttons.find(item => item.dataset.tool === tool);
      const icon = button?.querySelector('svg');
      activeIcon.replaceChildren(...(icon ? [icon.cloneNode(true)] : []));
      revealSelection();
    }
  }};
  sculptWorkspaceMounts.set(panel, workspace);
  return workspace;
}};
