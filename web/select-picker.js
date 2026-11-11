/*
 * CartoVox searchable picker.
 *
 * A <select> that lists every place, article or chapter in a world can hold
 * hundreds of options, and the desktop app's native menu for it (drawn by
 * macOS, outside the page) runs past the window's edges. Once a select holds
 * more than THRESHOLD options, opening it shows this picker instead: a text
 * field that filters as the author types and a bounded list that stays
 * inside the window, keyboard first (the combobox pattern, with
 * aria-activedescendant), groups kept.
 *
 * It is an enhancement, not a replacement. The select stays in the page as
 * the control the author sees, tabs to and labels; its `value` stays the
 * truth, and choosing here sets it and fires the same `input` and `change`
 * events the native menu would. Code that fills the select, reads it, or
 * drives it with Playwright's select_option carries on unchanged, and a
 * short select still opens its native menu. Nothing is wired per select:
 * one listener on the document watches every select, so selects that are
 * built later or rebuilt on every render are covered too. A select can keep
 * its native menu with `data-native-menu`, or set its own threshold with
 * `data-picker-threshold`.
 *
 * The pure helpers (filter, keyboard steps, placement) run in Node for the
 * unit tests; `install` is the only part that touches a document.
 */
(function attachAtlasSelectPicker(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root && root.document) {
    root.AtlasSelectPicker = api;
    api.install(root.document);
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function selectPickerModule() {
  'use strict';

  const THRESHOLD = 40;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // Past this many matches the list asks for a narrower search rather than
  // building thousands of rows the author would never scroll through.
  const RENDER_LIMIT = 400;
  const PAGE_STEP = 10;

  /* Lower case without accents or doubled spaces, so "Ærin" answers "aer",
     "Éa" answers "ea" and "  new   town" answers "new town". */
  function fold(text) {
    return String(text ?? '')
      .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
      .replace(/æ/gi, 'ae').replace(/œ/gi, 'oe').replace(/ß/g, 'ss')
      .toLowerCase().replace(/\s+/g, ' ').trim();
  }

  /* The rows a select offers, in its own order, each knowing its group.
     Hidden options are not offered, as the native menu does not show them. */
  function readOptions(select) {
    const rows = [];
    const options = select?.options || [];
    for (let index = 0; index < options.length; index += 1) {
      const option = options[index];
      if (option.hidden) continue;
      const parent = option.parentElement || option.parentNode;
      const grouped = parent && String(parent.tagName || '').toUpperCase() === 'OPTGROUP';
      rows.push({
        index,
        value: String(option.value ?? ''),
        label: String(option.label || option.textContent || option.text || '').trim(),
        group: grouped ? String(parent.label || '') : '',
        disabled: Boolean(option.disabled || (grouped && parent.disabled)),
      });
    }
    return rows;
  }

  /* Every word typed must appear somewhere in the label, in any order; the
     rows keep the select's order so its groups stay together. */
  function filterOptions(rows, query) {
    const words = fold(query).split(' ').filter(Boolean);
    if (!words.length) return rows.slice();
    return rows.filter(row => {
      const label = fold(row.label);
      return words.every(word => label.includes(word));
    });
  }

  /* The next row the keyboard may land on, `delta` rows away, skipping
     disabled rows and stopping at the ends rather than wrapping (a list of
     three hundred places should not jump from the last to the first). */
  function step(rows, current, delta) {
    const enabled = [];
    rows.forEach((row, position) => { if (!row.disabled) enabled.push(position); });
    if (!enabled.length) return -1;
    if (current < 0 || !enabled.includes(current)) {
      return delta < 0 ? enabled[enabled.length - 1] : enabled[0];
    }
    const at = enabled.indexOf(current);
    const next = Math.max(0, Math.min(enabled.length - 1, at + delta));
    return enabled[next];
  }

  /* Where the keyboard starts: on the current choice when it is still
     listed, otherwise on the first row that can be chosen. */
  function startIndex(rows, selectedIndex) {
    const current = rows.findIndex(row => row.index === selectedIndex && !row.disabled);
    return current >= 0 ? current : step(rows, -1, 1);
  }

  /* Where the picker sits: under its select when there is room, above it
     when there is more room there, and never past the window's edges. The
     list's height is whatever the window can spare, up to `maxHeight`. */
  function placement({ anchor, viewport, contentHeight, margin = 8, gap = 4,
                       maxHeight = 360, minWidth = 240, maxWidth = 480 }) {
    const vw = Math.max(0, Number(viewport?.width) || 0);
    const vh = Math.max(0, Number(viewport?.height) || 0);
    const width = Math.max(0, Math.min(Math.max(anchor.width, minWidth), maxWidth, vw - margin * 2));
    const left = Math.max(margin, Math.min(anchor.left, vw - margin - width));
    const below = vh - anchor.bottom - gap - margin;
    const above = anchor.top - gap - margin;
    const wanted = Math.min(contentHeight, maxHeight);
    const up = below < wanted && above > below;
    const room = Math.max(0, up ? above : below);
    // A select pressed against the window's edge still gets a usable list;
    // it then overlaps its select rather than leaving the window.
    const height = Math.min(wanted, Math.max(room, Math.min(160, vh - margin * 2)));
    let top = up ? anchor.top - gap - height : anchor.bottom + gap;
    top = Math.max(margin, Math.min(top, vh - margin - height));
    return { left: Math.round(left), top: Math.round(top), width: Math.round(width),
             maxHeight: Math.round(height), above: up };
  }

  /* Whether opening this select should show the picker. */
  function wants(select, threshold = THRESHOLD) {
    if (!select || String(select.tagName || '').toUpperCase() !== 'SELECT') return false;
    if (select.multiple || Number(select.size) > 1) return false;
    if (select.disabled || select.hasAttribute?.('data-native-menu')) return false;
    if (typeof select.matches === 'function' && select.matches(':disabled')) return false;
    const own = Number.parseInt(select.getAttribute?.('data-picker-threshold') ?? '', 10);
    const limit = Number.isFinite(own) ? own : threshold;
    return (select.options?.length || 0) > limit;
  }

  /* The select's own name, for the field and the list. A wrapping <label>
     reads without the option texts it also contains. */
  function nameOf(select) {
    const doc = select.ownerDocument;
    const aria = select.getAttribute('aria-label');
    if (aria) return aria.trim();
    const ids = (select.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
    const labelled = ids.map(id => doc.getElementById(id)?.textContent || '').join(' ').trim();
    if (labelled) return labelled.replace(/\s+/g, ' ');
    const label = select.labels && select.labels[0];
    if (label) {
      const copy = label.cloneNode(true);
      copy.querySelectorAll('select, option, optgroup').forEach(node => node.remove());
      const text = copy.textContent.replace(/\s+/g, ' ').trim();
      if (text) return text;
    }
    return select.getAttribute('title') || select.name || 'Choose';
  }

  const installed = new WeakMap();

  /* Wire one document: a single set of listeners serves every select in it. */
  function install(doc, { threshold = THRESHOLD } = {}) {
    if (!doc || installed.has(doc)) return installed.get(doc) || null;
    const win = doc.defaultView;
    let popup = null;
    let input = null;
    let list = null;
    let status = null;
    const open = {
      select: null, rows: [], shown: [], found: 0, active: -1, observer: null,
    };

    function build() {
      if (popup) return;
      popup = doc.createElement('div');
      popup.className = 'select-picker';
      popup.hidden = true;
      input = doc.createElement('input');
      input.type = 'text';
      input.className = 'select-picker-input';
      input.id = 'select-picker-input';
      input.autocomplete = 'off';
      input.spellcheck = false;
      input.placeholder = t('Type to filter…');
      input.setAttribute('role', 'combobox');
      input.setAttribute('aria-autocomplete', 'list');
      input.setAttribute('aria-expanded', 'true');
      list = doc.createElement('div');
      list.className = 'select-picker-list';
      list.id = 'select-picker-list';
      list.setAttribute('role', 'listbox');
      input.setAttribute('aria-controls', list.id);
      status = doc.createElement('p');
      status.className = 'select-picker-count';
      status.setAttribute('role', 'status');
      status.setAttribute('aria-live', 'polite');
      popup.append(input, list, status);
      // A new search starts again from its first match; a list that changes
      // under the picker (the observer below) keeps the row the author is on.
      input.addEventListener('input', () => { filter({ keepActive: false }); place(); });
      input.addEventListener('keydown', onKey);
      // Keep the focus in the field while the list is clicked or scrolled.
      popup.addEventListener('mousedown', event => {
        if (event.target !== input) event.preventDefault();
      });
      list.addEventListener('click', event => {
        const row = event.target.closest?.('[data-picker-row]');
        if (!row || row.getAttribute('aria-disabled') === 'true') return;
        choose(Number(row.dataset.pickerRow));
      });
      list.addEventListener('pointermove', event => {
        const row = event.target.closest?.('[data-picker-row]');
        if (!row) return;
        const position = Number(row.dataset.pickerRow);
        if (position !== open.active && row.getAttribute('aria-disabled') !== 'true') activate(position, false);
      });
    }

    function isOpen() {
      return Boolean(open.select && popup && !popup.hidden);
    }

    function show(select, { query = '' } = {}) {
      if (isOpen()) close({ restore: false });
      build();
      open.select = select;
      // A picker inside a modal dialog must live in that dialog: anything
      // outside the top layer is behind the dialog and inert.
      const host = select.closest('dialog[open]') || doc.body;
      if (popup.parentNode !== host) host.appendChild(popup);
      const name = nameOf(select);
      input.setAttribute('aria-label', name);
      list.setAttribute('aria-label', name);
      input.value = query;
      popup.hidden = false;
      select.setAttribute('aria-expanded', 'true');
      read();
      filter({ keepActive: false });
      place();
      input.focus({ preventScroll: true });
      input.setSelectionRange?.(input.value.length, input.value.length);
      // Rows the page adds while the picker is open (a slow list arriving,
      // a world switched) appear without closing it.
      if (win?.MutationObserver) {
        open.observer = new win.MutationObserver(() => { read(); filter(); place(); });
        open.observer.observe(select, { childList: true, subtree: true, attributes: true,
                                        attributeFilter: ['disabled', 'label', 'hidden'] });
      }
    }

    function close({ restore = true } = {}) {
      if (!open.select) return;
      const select = open.select;
      open.observer?.disconnect();
      open.observer = null;
      open.select = null;
      open.rows = [];
      open.shown = [];
      open.active = -1;
      select.removeAttribute('aria-expanded');
      if (popup) {
        popup.hidden = true;
        list.replaceChildren();
        input.removeAttribute('aria-activedescendant');
      }
      if (restore && select.isConnected) select.focus({ preventScroll: true });
    }

    function read() {
      open.rows = readOptions(open.select);
    }

    function filter({ keepActive = true } = {}) {
      const previous = keepActive ? open.shown[open.active] : null;
      const matches = filterOptions(open.rows, input.value);
      open.found = matches.length;
      // Only the rows on show can be reached by the keyboard.
      open.shown = matches.slice(0, RENDER_LIMIT);
      let active = previous ? open.shown.findIndex(row => row.index === previous.index) : -1;
      if (active < 0 || !input.value.trim()) {
        active = input.value.trim() ? step(open.shown, -1, 1)
          : startIndex(open.shown, open.select.selectedIndex);
      }
      render();
      activate(active, true);
    }

    function render() {
      const fragment = doc.createDocumentFragment();
      const limit = open.shown.length;
      let group = null;
      let groupName = null;
      for (let position = 0; position < limit; position += 1) {
        const row = open.shown[position];
        if (row.group !== groupName) {
          groupName = row.group;
          if (row.group) {
            group = doc.createElement('div');
            group.setAttribute('role', 'group');
            const heading = doc.createElement('div');
            heading.className = 'select-picker-group';
            heading.id = `${list.id}-group-${position}`;
            heading.setAttribute('role', 'presentation');
            heading.textContent = row.group;
            group.setAttribute('aria-labelledby', heading.id);
            group.appendChild(heading);
            fragment.appendChild(group);
          } else {
            group = null;
          }
        }
        const option = doc.createElement('div');
        option.className = 'select-picker-option';
        option.id = `${list.id}-row-${position}`;
        option.setAttribute('role', 'option');
        option.setAttribute('aria-selected', 'false');
        option.dataset.pickerRow = String(position);
        option.textContent = row.label || ' ';
        if (row.index === open.select.selectedIndex) option.classList.add('is-current');
        if (row.disabled) option.setAttribute('aria-disabled', 'true');
        (group || fragment).appendChild(option);
      }
      list.replaceChildren(fragment);
      const total = open.rows.length;
      const found = open.found;
      if (!found) {
        const empty = doc.createElement('p');
        empty.className = 'select-picker-empty';
        empty.textContent = t('Nothing here matches “{query}”.', { query: input.value.trim() });
        list.appendChild(empty);
      }
      status.textContent = found > limit
        ? t('Showing the first {limit} of {found} matches. Keep typing to narrow them.', { limit, found })
        : (input.value.trim() ? t('{found} of {total} match.', { found, total }) : t('{total} to choose from.', { total }));
    }

    function activate(position, scroll) {
      const previous = list.querySelector('[aria-selected="true"]');
      if (previous) previous.setAttribute('aria-selected', 'false');
      open.active = position;
      const row = position >= 0 ? doc.getElementById(`${list.id}-row-${position}`) : null;
      if (!row) { input.removeAttribute('aria-activedescendant'); return; }
      row.setAttribute('aria-selected', 'true');
      input.setAttribute('aria-activedescendant', row.id);
      if (!scroll) return;
      // Scroll the list itself: scrollIntoView would move every scrolling
      // ancestor too, the page behind the picker included.
      const top = row.offsetTop;
      const bottom = top + row.offsetHeight;
      if (top < list.scrollTop) list.scrollTop = top - 4;
      else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight + 4;
    }

    function choose(position) {
      const row = open.shown[position];
      const select = open.select;
      if (!row || row.disabled || !select) return;
      const changed = select.selectedIndex !== row.index;
      close();
      if (!changed) return;
      select.selectedIndex = row.index;
      select.dispatchEvent(new win.Event('input', { bubbles: true }));
      select.dispatchEvent(new win.Event('change', { bubbles: true }));
    }

    function onKey(event) {
      if (event.isComposing) return;
      const key = event.key;
      if (key === 'ArrowDown' || key === 'ArrowUp') {
        event.preventDefault();
        if (event.altKey && key === 'ArrowUp') { choose(open.active); return; }
        activate(step(open.shown, open.active, key === 'ArrowDown' ? 1 : -1), true);
      } else if (key === 'PageDown' || key === 'PageUp') {
        event.preventDefault();
        activate(step(open.shown, open.active, key === 'PageDown' ? PAGE_STEP : -PAGE_STEP), true);
      } else if ((key === 'Home' || key === 'End') && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        activate(step(open.shown, -1, key === 'Home' ? 1 : -1), true);
      } else if (key === 'Enter') {
        event.preventDefault();
        if (open.active >= 0) choose(open.active);
      } else if (key === 'Escape') {
        // Escape belongs to the picker here, not to a dialog or panel behind it.
        event.preventDefault();
        event.stopPropagation();
        close();
      } else if (key === 'Tab') {
        // Hand the focus back to the select and let the Tab carry on from it,
        // so the author moves to the next control as if the menu were native.
        close();
      }
    }

    function place() {
      if (!isOpen()) return;
      const rect = open.select.getBoundingClientRect();
      const viewport = { width: win.innerWidth, height: win.innerHeight };
      if (rect.bottom < 0 || rect.top > viewport.height || (!rect.width && !rect.height)) {
        close({ restore: false });
        return;
      }
      popup.style.maxHeight = 'none';
      popup.style.width = `${Math.max(rect.width, 240)}px`;
      const placed = placement({ anchor: rect, viewport, contentHeight: popup.scrollHeight });
      popup.style.width = `${placed.width}px`;
      popup.style.maxHeight = `${placed.maxHeight}px`;
      popup.style.left = `${placed.left}px`;
      popup.style.top = `${placed.top}px`;
      popup.classList.toggle('is-above', placed.above);
      // A transformed ancestor (an animating dialog) moves the frame that
      // `fixed` measures from; correct by what the box actually did.
      const actual = popup.getBoundingClientRect();
      const dx = Math.round(actual.left - placed.left);
      const dy = Math.round(actual.top - placed.top);
      if (dx) popup.style.left = `${placed.left - dx}px`;
      if (dy) popup.style.top = `${placed.top - dy}px`;
    }

    function qualifies(target) {
      return target && String(target.tagName || '').toUpperCase() === 'SELECT' && wants(target, threshold);
    }

    function onMouseDown(event) {
      const target = event.target;
      if (isOpen()) {
        if (popup.contains(target)) return;
        const same = target === open.select;
        // A click elsewhere dismisses the picker and does whatever it
        // clicked; focus follows the click, not back to the select.
        close({ restore: same });
        if (same) { event.preventDefault(); return; }
      }
      if (event.button !== 0 || !qualifies(target)) return;
      // Stops the native menu (and the focus it would take).
      event.preventDefault();
      show(target);
    }

    const OPENING_KEYS = new Set(['ArrowDown', 'ArrowUp', ' ', 'F4', 'PageDown', 'PageUp', 'Home', 'End']);

    function onKeyDown(event) {
      const target = event.target;
      if (event.defaultPrevented || !qualifies(target)) return;
      if (event.ctrlKey || event.metaKey || event.isComposing) return;
      const key = event.key;
      if (OPENING_KEYS.has(key) || (key === 'Enter' && event.altKey)) {
        event.preventDefault();
        show(target);
      } else if (key && key.length === 1 && !event.altKey) {
        // Type-ahead: the first letter typed on a closed select opens the
        // picker already filtered by it.
        event.preventDefault();
        show(target, { query: key });
      }
    }

    function onScroll(event) {
      if (!isOpen() || (event.target && popup.contains?.(event.target))) return;
      place();
    }

    function onFocusIn(event) {
      if (!isOpen() || popup.contains(event.target) || event.target === open.select) return;
      close({ restore: false });
    }

    doc.addEventListener('mousedown', onMouseDown, true);
    doc.addEventListener('keydown', onKeyDown, true);
    doc.addEventListener('focusin', onFocusIn, true);
    doc.addEventListener('scroll', onScroll, true);
    win?.addEventListener('resize', () => place());
    win?.addEventListener('blur', () => { if (isOpen()) close({ restore: false }); });

    const controller = Object.freeze({
      open: (select, options) => (select && !select.disabled ? show(select, options) : undefined),
      close: () => close(),
      isOpen,
      element: () => popup,
    });
    installed.set(doc, controller);
    return controller;
  }

  return Object.freeze({
    THRESHOLD, RENDER_LIMIT, fold, readOptions, filterOptions, step, startIndex, placement, wants,
    install,
  });
}));
