/*
 * The Atlas plate on a phone (760 px wide or less).
 *
 * On a desktop the plate's key and label panel stands in the viewport's top
 * right and the plate editor's in its top left (atlas-label-editor.js,
 * atlas-plate-editor.js). On a phone the two covered the whole plate. Here
 * they become one bottom sheet with three tabs -- Key, Labels, Plate --
 * under a handle: collapsed to the handle by default, half the viewport when
 * opened, and dragged up to the whole of it. The plate keeps filling the
 * screen behind it and is panned and zoomed as before (atlas-browser.js).
 *
 * It owns no panel: the editors build theirs as they always do, and this
 * says on the viewport which tab is showing (data-sheet-tab) and how far the
 * sheet is open (data-sheet, --atlas-sheet-h); atlas-workspace.css lays the
 * panels out from that. Choosing Labels or Plate presses the editor's own
 * "Edit labels" / "Edit plate" button, and pressing one of those opens its
 * tab. A name or stamp selected on the plate is scrolled clear of the sheet.
 */
(function attachAtlasPhoneSheet(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPhoneSheet = api;
  if (root?.document && typeof module === 'undefined') api.mount(root.document, root);
}(typeof globalThis !== 'undefined' ? globalThis : this, function atlasPhoneSheetModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const NARROW = '(max-width: 760px)';
  const TABS = [['key', 'Key'], ['labels', 'Labels'], ['plate', 'Plate|atlas']];
  // A drag shorter than this is a tap on the handle.
  const TAP_PX = 6;

  /* The sheet's body height for a stage, given the viewport's height and
     the handle's: none, half the viewport, or all of it under the handle. */
  function bodyHeight(stage, viewportHeight, handleHeight) {
    const room = Math.max(0, viewportHeight - handleHeight);
    if (stage === 'full') return room;
    if (stage === 'half') return Math.max(0, Math.round(viewportHeight / 2 - handleHeight));
    return 0;
  }

  /* The stage a dragged sheet settles at: the nearest of the three. */
  function settle(height, viewportHeight, handleHeight) {
    const stops = ['collapsed', 'half', 'full']
      .map(stage => [stage, bodyHeight(stage, viewportHeight, handleHeight)]);
    stops.sort((a, b) => Math.abs(a[1] - height) - Math.abs(b[1] - height));
    return stops[0][0];
  }

  /* How far to scroll so a box (screen pixels) sits in the open part of the
     plate, above the sheet: 0 when it already does. */
  function scrollToClear(box, open) {
    const margin = 12;
    if (box.top >= open.top + margin && box.bottom <= open.bottom - margin) return 0;
    const middle = (box.top + box.bottom) / 2;
    return Math.round(middle - (open.top + open.bottom) / 2);
  }

  function create(doc, win) {
    const view = { stage: 'collapsed', tab: 'key', height: 0, drag: null, selected: '' };
    let sheet = null;
    let handle = null;
    let tabs = null;
    let observer = null;
    let media = null;
    let pressed = { labels: false, plate: false };

    const viewport = () => doc.getElementById('atlas-viewport');
    const labelPanel = () => viewport()?.querySelector(':scope > .atlas-label-panel:not(.atlas-plate-panel)');
    const toggle = kind => doc.querySelector(`#tab-atlas .atlas-stage .panel-head .${kind === 'labels'
      ? 'atlas-label-toggle' : 'atlas-plate-toggle'}`);
    const narrow = () => Boolean(media?.matches);

    function el(tag, className, text) {
      const node = doc.createElement(tag);
      if (className) node.className = className;
      if (text !== undefined) node.textContent = text;
      return node;
    }

    function ensureSheet() {
      const host = viewport();
      if (!host) return null;
      if (sheet && sheet.parentElement === host) return sheet;
      sheet = el('div', 'atlas-phone-sheet');
      sheet.hidden = true;
      handle = el('button', 'atlas-phone-sheet-handle');
      handle.type = 'button';
      handle.setAttribute('aria-label', t('Show the key and edit panels'));
      handle.setAttribute('aria-expanded', 'false');
      handle.appendChild(el('span', 'atlas-phone-sheet-grip'));
      handle.addEventListener('pointerdown', startDrag);
      handle.addEventListener('click', event => {
        if (handle.dataset.dragged) { delete handle.dataset.dragged; event.preventDefault(); return; }
        setStage(view.stage === 'collapsed' ? 'half' : 'collapsed');
      });
      tabs = el('div', 'atlas-phone-sheet-tabs');
      tabs.setAttribute('role', 'tablist');
      tabs.setAttribute('aria-label', t('Key and edits'));
      TABS.forEach(([id, label]) => {
        const tab = el('button', 'atlas-phone-sheet-tab', t(label));
        // Said again when the interface language changes (interface-language.js).
        tab.dataset.i18n = label;
        tab.type = 'button';
        tab.dataset.sheetTab = id;
        tab.setAttribute('role', 'tab');
        tab.addEventListener('click', () => choose(id));
        tabs.appendChild(tab);
      });
      sheet.append(handle, tabs);
      host.appendChild(sheet);
      return sheet;
    }

    /* Which tabs have something to show on this plate. */
    function available() {
      const panel = labelPanel();
      return {
        key: Boolean(panel?.querySelector('.atlas-key-section')),
        labels: Boolean(toggle('labels') && !toggle('labels').hidden),
        plate: Boolean(toggle('plate') && !toggle('plate').hidden),
      };
    }

    const isPressed = kind => toggle(kind)?.getAttribute('aria-pressed') === 'true';

    function choose(id) {
      view.tab = id;
      // Labels and Plate are the editors' own modes: their buttons switch them on.
      if (id !== 'key' && !isPressed(id)) toggle(id)?.click();
      if (view.stage === 'collapsed') view.stage = 'half';
      apply();
    }

    function setStage(stage) {
      view.stage = stage;
      apply();
    }

    function handleHeight() { return sheet?.offsetHeight || 0; }

    function startDrag(event) {
      if (event.button !== 0) return;
      const host = viewport();
      if (!host) return;
      view.drag = { y: event.clientY, from: currentHeight(), moved: false };
      handle.setPointerCapture?.(event.pointerId);
      const move = moveEvent => {
        const drag = view.drag;
        if (!drag) return;
        const dy = moveEvent.clientY - drag.y;
        if (!drag.moved && Math.abs(dy) < TAP_PX) return;
        drag.moved = true;
        const room = bodyHeight('full', host.clientHeight, handleHeight());
        view.height = Math.min(room, Math.max(0, drag.from - dy));
        view.stage = 'drag';
        apply();
      };
      const end = () => {
        handle.removeEventListener('pointermove', move);
        handle.removeEventListener('pointerup', end);
        handle.removeEventListener('pointercancel', end);
        const drag = view.drag;
        view.drag = null;
        if (!drag?.moved) return;
        handle.dataset.dragged = '1';
        view.stage = settle(view.height, host.clientHeight, handleHeight());
        apply();
      };
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', end);
      handle.addEventListener('pointercancel', end);
    }

    function currentHeight() {
      const host = viewport();
      if (!host) return 0;
      if (view.stage === 'drag') return view.height;
      return bodyHeight(view.stage, host.clientHeight, handleHeight());
    }

    /* Keep the tab honest about the editors: one switched on opens its tab;
       a tab whose editor was closed (its × in the panel) falls back to the
       key, or the sheet folds when there is nothing else to show. */
    function follow(have) {
      for (const kind of ['labels', 'plate']) {
        const now = isPressed(kind);
        if (now && !pressed[kind]) {
          view.tab = kind;
          if (view.stage === 'collapsed') view.stage = 'half';
        }
        pressed[kind] = now;
      }
      const open = id => (id === 'key' ? have.key : have[id] && isPressed(id));
      if (!open(view.tab)) {
        const next = TABS.map(([id]) => id).find(open);
        if (next) view.tab = next;
        else if (view.stage !== 'collapsed') view.stage = 'collapsed';
      }
    }

    function clear(host) {
      delete host.dataset.sheet;
      delete host.dataset.sheetTab;
      host.style.removeProperty('--atlas-sheet-h');
      host.style.removeProperty('--atlas-sheet-reach');
    }

    function apply() {
      const host = viewport();
      const chrome = ensureSheet();
      if (!host || !chrome) return;
      if (!narrow()) {
        if (!chrome.hidden) chrome.hidden = true;
        clear(host);
        return;
      }
      const have = available();
      const any = have.key || have.labels || have.plate;
      if (chrome.hidden === any) chrome.hidden = !any;
      if (!any) {
        view.stage = 'collapsed';
        clear(host);
        return;
      }
      follow(have);
      tabs.querySelectorAll('[data-sheet-tab]').forEach(tab => {
        const id = tab.dataset.sheetTab;
        if (tab.hidden === Boolean(have[id])) tab.hidden = !have[id];
        tab.setAttribute('aria-selected', String(id === view.tab && view.stage !== 'collapsed'));
      });
      const height = currentHeight();
      if (host.dataset.sheet !== view.stage) host.dataset.sheet = view.stage;
      if (host.dataset.sheetTab !== view.tab) host.dataset.sheetTab = view.tab;
      host.style.setProperty('--atlas-sheet-h', `${height}px`);
      host.style.setProperty('--atlas-sheet-reach', `${height + handleHeight()}px`);
      handle.setAttribute('aria-expanded', String(view.stage !== 'collapsed'));
      handle.setAttribute('aria-label', view.stage === 'collapsed'
        ? t('Show the key and edit panels') : t('Fold the key and edit panels away'));
      handle.dataset.tip = view.stage === 'collapsed'
        ? t('Open the map key and edit panels beside the map.')
        : t('Fold the map key and edit panels away; the map stays as it is.');
      keepSelectedClear(host, height + handleHeight());
    }

    /* A newly selected name or stamp is scrolled into the open part of the
       plate. Only a new selection moves the plate: a name being dragged
       stays where the finger is. */
    function keepSelectedClear(host, reach) {
      const chosen = host.querySelector('.atlas-label-hit[aria-pressed="true"], .atlas-stamp-hit[aria-pressed="true"]');
      const id = chosen ? (chosen.dataset.ref || chosen.dataset.stamp || '') : '';
      if (id === view.selected) return;
      view.selected = id;
      const scroll = doc.getElementById('atlas-plate-scroll');
      if (!chosen || !scroll || view.stage === 'collapsed') return;
      const frame = scroll.getBoundingClientRect();
      // The zoom bar stands just above the sheet.
      const bar = host.querySelector(':scope > .map-view-controls')?.getBoundingClientRect();
      const bottom = Math.min(host.getBoundingClientRect().bottom - reach, bar?.height ? bar.top : Infinity);
      const dy = scrollToClear(chosen.getBoundingClientRect(),
        { top: frame.top, bottom: Math.min(frame.bottom, bottom) });
      if (dy) scroll.scrollTop += dy;
    }

    function mount() {
      const host = viewport();
      if (!host) return false;
      if (host.dataset.phoneSheet) return true;
      host.dataset.phoneSheet = 'on';
      media = typeof win?.matchMedia === 'function' ? win.matchMedia(NARROW) : null;
      media?.addEventListener?.('change', apply);
      ensureSheet();
      // The editors rebuild their panels and toggles as plates load and
      // selections change; the sheet follows. Its own nodes are ignored.
      const stage = host.closest('.atlas-stage') || host;
      observer = new MutationObserver(records => {
        if (records.every(record => sheet?.contains(record.target))) return;
        apply();
      });
      observer.observe(stage, { subtree: true, childList: true, attributes: true,
        attributeFilter: ['hidden', 'aria-pressed'] });
      if (typeof ResizeObserver === 'function') new ResizeObserver(() => apply()).observe(host);
      apply();
      return true;
    }

    return Object.freeze({ mount, apply, choose, setStage, view });
  }

  function mount(doc, win) {
    const sheet = create(doc, win);
    if (!sheet.mount()) {
      doc.addEventListener('DOMContentLoaded', () => sheet.mount(), { once: true });
    }
    return sheet;
  }

  return { create, mount, bodyHeight, settle, scrollToClear };
}));
