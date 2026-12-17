/* CartoVox Map look gallery: the map looks as small pictures to choose from.

   "a compact visual swatch/thumbnail picker ... showing mini map swatches
   for each look" (UI-UX follow-up 4.2). Each picture is one window of a
   built world drawn by the World map's own relief renderer in that look
   (tools/build_map_look_swatches.py writes web/assets/map-looks/<id>.webp),
   so the picture is what choosing the look paints.

   The gallery stands beside a look <select> and never replaces it: the
   select stays the control, keyboard and screen-reader users keep it, and
   the gallery only sets its value and fires its change event, so whatever
   listens to the select (map-catalog.js saving the World map's look,
   Render Studio's palette, the continent sheet) does what it always did.
   The gallery itself is a radio group: arrow keys move through the looks,
   Enter or Space chooses one, Escape closes it.

   Attached to Map appearance's Map look, Render Studio's Palette and the
   continent sheet's Map look. Loads with the World workspace. */
(function attachAtlasMapLookGallery(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapLookGallery = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapLookGalleryModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const SWATCH = id => `assets/map-looks/${encodeURIComponent(id)}.webp`;
  //: The look selects the gallery stands beside, wherever they appear.
  const SELECTS = Object.freeze(['map-style-select', 'render-palette', 'large-map-style']);
  //: The looks that have a picture (every id in world/map_appearance.py MAP_STYLES).
  const LOOKS = Object.freeze(['natural', 'verdant', 'graphical', 'shaded_atlas', 'parchment', 'dusk',
    'tropical', 'ember', 'aurora', 'classic', 'tints', 'tints_fine', 'fantasy', 'paper', 'illustrated',
    'satellite', 'vintage', 'ink_wash', 'minimal', 'night', 'blueprint', 'woodcut', 'watercolour',
    'portolan', 'admiralty']);

  /* The options a gallery offers: the select's own, in its order and words. */
  function choices(select) {
    return [...(select?.options || [])].map(option => ({
      id: option.value, label: option.textContent.trim(), picture: LOOKS.includes(option.value),
    }));
  }

  function create({ doc, win }) {
    let popup = null;
    let owner = null;
    let returnFocus = null;

    /* Escape closes the gallery and nothing behind it: heard on the window
       before the map dock's own capture listener can close its menu. */
    function onEscape(event) {
      if (event.key !== 'Escape' || !popup?.contains(event.target)) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      close();
    }

    function close({ focus = true } = {}) {
      if (!popup) return;
      win.removeEventListener('keydown', onEscape, true);
      popup.remove();
      popup = null;
      owner?.button?.setAttribute('aria-expanded', 'false');
      const back = returnFocus;
      owner = null;
      returnFocus = null;
      if (focus) back?.focus?.();
    }

    function choose(select, id) {
      if (select.value !== id) {
        select.value = id;
        select.dispatchEvent(new win.Event('change', { bubbles: true }));
      }
      close();
    }

    /* Below the button, inside the window: fixed, so a scrolling side panel
       never clips it. */
    function place(button) {
      // Opened from the map's Map appearance menu, the gallery lies over
      // that menu, within its box: dropped to the window's foot it covered
      // the map's own bar and the menu's Map aids, and Style packs with them.
      const menu = button.closest?.('.map-dock-popover')?.getBoundingClientRect?.();
      // A compact menu (Map appearance fits a laptop in about 450 px) would
      // show barely three rows of looks, so the gallery may stand taller
      // than it, upward from the menu's foot, while the window has room.
      if (menu && menu.width > 0 && menu.height > 0) {
        const height = Math.max(160, Math.round(menu.height), Math.min(560, Math.round(menu.bottom - 16)));
        popup.style.left = `${Math.round(menu.left)}px`;
        popup.style.top = `${Math.round(menu.bottom - height)}px`;
        popup.style.width = `${Math.round(menu.width)}px`;
        popup.style.height = `${height}px`;
        return;
      }
      const box = button.getBoundingClientRect();
      const width = Math.min(popup.offsetWidth || 480, win.innerWidth - 32);
      const left = Math.max(16, Math.min(box.left, win.innerWidth - width - 16));
      const below = win.innerHeight - box.bottom - 16;
      const above = box.top - 16;
      popup.style.left = `${Math.round(left)}px`;
      if (below >= Math.min(320, above)) {
        popup.style.top = `${Math.round(box.bottom + 4)}px`;
        popup.style.maxHeight = `${Math.max(160, Math.round(below))}px`;
      } else {
        popup.style.bottom = `${Math.round(win.innerHeight - box.top + 4)}px`;
        popup.style.maxHeight = `${Math.max(160, Math.round(above))}px`;
      }
    }

    function radios() {
      return [...(popup?.querySelectorAll('[role="radio"]') || [])];
    }

    function focusRadio(index) {
      const all = radios();
      if (!all.length) return;
      const next = all[(index + all.length) % all.length];
      for (const radio of all) radio.tabIndex = radio === next ? 0 : -1;
      next.focus();
    }

    function open(select, button) {
      if (popup && owner?.select === select) { close(); return; }
      close({ focus: false });
      if (select.disabled) return;
      owner = { select, button };
      returnFocus = button;
      popup = doc.createElement('div');
      popup.className = 'map-look-gallery';
      popup.id = `${select.id}-gallery`;
      popup.setAttribute('role', 'dialog');
      // A compact title and the app's standard close, so the gallery says
      // what it is and closes by a click as well as by Escape or a click
      // outside (owner, 27 Nov).
      const head = doc.createElement('div');
      head.className = 'map-look-head';
      const title = doc.createElement('strong');
      title.className = 'map-look-title';
      title.id = `${select.id}-gallery-title`;
      title.textContent = t('Map looks');
      const shut = doc.createElement('button');
      shut.type = 'button';
      shut.className = 'close-modal map-look-close';
      shut.setAttribute('data-panel-close', '');
      shut.setAttribute('aria-label', t('Close Map looks'));
      shut.textContent = '\u00d7';
      shut.addEventListener('click', () => close());
      head.append(title, shut);
      popup.setAttribute('aria-labelledby', title.id);
      const grid = doc.createElement('div');
      grid.className = 'map-look-grid';
      grid.setAttribute('role', 'radiogroup');
      grid.setAttribute('aria-labelledby', title.id);
      popup.append(head, grid);
      for (const look of choices(select)) {
        const radio = doc.createElement('button');
        radio.type = 'button';
        radio.className = 'map-look-choice';
        radio.setAttribute('role', 'radio');
        radio.dataset.look = look.id;
        const chosen = look.id === select.value;
        radio.setAttribute('aria-checked', String(chosen));
        radio.tabIndex = chosen ? 0 : -1;
        const frame = doc.createElement('span');
        frame.className = 'map-look-swatch';
        if (look.picture) {
          const picture = doc.createElement('img');
          picture.src = SWATCH(look.id);
          picture.alt = '';
          picture.loading = 'lazy';
          picture.decoding = 'async';
          picture.width = 120;
          picture.height = 76;
          picture.addEventListener('error', () => picture.remove(), { once: true });
          frame.append(picture);
        } else {
          frame.classList.add('is-plain');
        }
        const name = doc.createElement('span');
        name.className = 'map-look-name';
        name.textContent = look.label;
        radio.append(frame, name);
        radio.addEventListener('click', () => choose(select, look.id));
        grid.append(radio);
      }
      if (!radios().some(radio => radio.tabIndex === 0) && radios()[0]) radios()[0].tabIndex = 0;
      popup.addEventListener('keydown', onKey);
      win.addEventListener('keydown', onEscape, true);
      // In the top layer where the browser has it, so neither a side
      // panel's scrolling nor an open dialog can hide or clip it.
      const topLayer = typeof popup.showPopover === 'function';
      if (topLayer) popup.setAttribute('popover', 'manual');
      (select.closest?.('dialog[open]') || doc.getElementById('app') || doc.body).append(popup);
      if (topLayer) popup.showPopover();
      place(button);
      button.setAttribute('aria-expanded', 'true');
      (radios().find(radio => radio.tabIndex === 0) || radios()[0])?.focus();
    }

    function onKey(event) {
      const all = radios();
      const index = all.indexOf(doc.activeElement);
      // The grid's column count, so up and down move a row.
      const grid = popup.querySelector('.map-look-grid') || popup;
      const across = Math.max(1, Math.round((grid.clientWidth || 1) / Math.max(1, all[0]?.offsetWidth || 1)));
      const moves = { ArrowRight: 1, ArrowDown: across, ArrowLeft: -1, ArrowUp: -across };
      if (event.key in moves) {
        event.preventDefault();
        focusRadio(Math.max(0, index) + moves[event.key]);
      } else if (event.key === 'Home' || event.key === 'End') {
        event.preventDefault();
        focusRadio(event.key === 'Home' ? 0 : all.length - 1);
      } else if (event.key === 'Tab' && index >= 0) {
        // Shift+Tab from the looks reaches the close button; Tab on leaves.
        if (event.shiftKey) {
          event.preventDefault();
          popup.querySelector('.map-look-close')?.focus();
        } else {
          close({ focus: false });
        }
      }
    }

    /* A "Browse looks" button after a look select, once. */
    function attach(select) {
      if (!select || select.dataset.lookGallery === 'attached') return null;
      select.dataset.lookGallery = 'attached';
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'text-btn map-look-browse';
      button.dataset.lookGalleryFor = select.id;
      button.setAttribute('aria-haspopup', 'true');
      button.setAttribute('aria-expanded', 'false');
      button.setAttribute('aria-controls', `${select.id}-gallery`);
      button.textContent = t('Browse looks');
      button.dataset.i18n = 'Browse looks';
      button.dataset.tip = t('Compare previews of the available map styles.');
      // Greyed out until its select has looks to offer (interaction-state.js).
      button.dataset.disabledHint = t('The looks can be chosen once this map has loaded.');
      const sync = () => {
        const unavailable = select.disabled || !select.options.length;
        const reason = !select.options.length
          ? t('This map has no alternative looks to preview.')
          : button.dataset.disabledHint;
        if (win.AtlasInteractionState?.setDisabled) win.AtlasInteractionState.setDisabled(button, unavailable, reason);
        else button.disabled = unavailable;
        button.dataset.tip = unavailable ? reason : t('Compare previews of the available map styles.');
      };
      sync();
      new win.MutationObserver(sync).observe(select, { attributes: true, attributeFilter: ['disabled'], childList: true });
      button.addEventListener('click', event => { event.preventDefault(); open(select, button); });
      // After the select's label, not inside it: a button in the label
      // would become part of the select's name ("Map look Browse looks").
      // Where the page keeps a row of links for this select (Map appearance:
      // Browse looks beside Style packs), it leads that row.
      const links = doc.querySelector?.(`[data-look-links-for="${select.id}"]`);
      if (links) links.prepend(button);
      else (select.closest('label') || select).insertAdjacentElement('afterend', button);
      return button;
    }

    function attachAll() {
      for (const id of SELECTS) attach(doc.getElementById(id));
    }

    function init() {
      attachAll();
      // Render Studio and the continent sheet draw their selects later.
      new win.MutationObserver(() => {
        if (SELECTS.some(id => doc.getElementById(id)?.dataset.lookGallery !== 'attached'
          && doc.getElementById(id))) attachAll();
      }).observe(doc.body, { childList: true, subtree: true });
      doc.addEventListener('pointerdown', event => {
        if (popup && !popup.contains(event.target) && event.target !== owner?.button) close({ focus: false });
      }, true);
      win.addEventListener('resize', () => close({ focus: false }));
    }

    return Object.freeze({ init, attach, open, close, isOpen: () => Boolean(popup) });
  }

  const api = { create, choices, LOOKS, SELECTS, SWATCH };
  if (typeof document !== 'undefined' && typeof window !== 'undefined' && document.body) {
    api.instance = create({ doc: document, win: window });
    api.instance.init();
  }
  return Object.freeze(api);
}));
