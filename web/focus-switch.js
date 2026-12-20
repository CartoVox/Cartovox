/* The workspace focus in the top bar (UI follow-up 4.1): beside the world
   chip, the bar says what is put first (workspace-focus.js) and changes it
   in one choice, where it was only in App settings. It loads in the idle
   moment after the Library paints (app-startup.js), not with the Library.

   A native select, so the keyboard, screen readers and a phone's picker
   work as on any field. It is as wide as the name it shows, measured on a
   hidden twin in its own type, not its longest one; where the bar is still
   short of room it folds to its icon with the select laid invisibly over
   it: one click to change, the focus named in its tip. */
(function attachAtlasFocusSwitch(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFocusSwitch = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function focusSwitchModule() {
  'use strict';
  const t = key => globalThis.AtlasInterfaceLanguage?.t?.(key) ?? key;
  const NAMES = Object.freeze({
    everything: 'Focus · All', novelist: 'Novelist', gm: 'Game master',
    cartographer: 'Cartographer', worldbuilder: 'Worldbuilder',
  });

  function mount(doc = globalThis.document, win = globalThis.window) {
    const focus = globalThis.AtlasWorkspaceFocus;
    const slot = doc?.querySelector('.context-nav-slot');
    if (!focus?.instance || !slot) return null;
    if (slot.querySelector('.focus-switch')) return slot.querySelector('.focus-switch');
    const host = doc.createElement('label');
    host.className = 'focus-switch';
    const icon = doc.createElement('span');
    icon.className = 'focus-switch-icon';
    icon.setAttribute('aria-hidden', 'true');
    const select = doc.createElement('select');
    select.id = 'focus-switch';
    for (const id of focus.choices) {
      const option = doc.createElement('option');
      option.value = id;
      select.appendChild(option);
    }
    const twin = doc.createElement('span');
    twin.className = 'focus-switch-measure';
    twin.setAttribute('aria-hidden', 'true');
    host.append(icon, select, twin);
    // Between the ask bar and the world chip: the focus orders that world.
    slot.insertBefore(host, slot.querySelector('.world-chip'));

    function fit() {
      if (!host.dataset.width || !host.getClientRects().length) return;
      host.classList.remove('is-compact');
      select.style.width = host.dataset.width;
      const first = [...slot.children].find(child => child.getClientRects().length);
      const short = first && first.getBoundingClientRect().left < slot.getBoundingClientRect().left - 0.5;
      host.classList.toggle('is-compact', Boolean(short));
      if (short) select.style.width = '';
    }

    function sync() {
      const current = focus.instance.current();
      if (select.value !== current) select.value = current;
      const shown = select.selectedOptions[0]?.textContent || '';
      host.setAttribute('data-tip-name', `${t('Workspace focus')}: ${shown}`);
      twin.textContent = shown;
      const words = twin.getBoundingClientRect().width;
      // Hidden (a narrow window), the name cannot be measured: forget the
      // last name's width, or a focus changed meanwhile shows in it.
      if (!words) {
        delete host.dataset.width;
        return;
      }
      const style = win.getComputedStyle(select);
      const frame = ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth']
        .reduce((sum, key) => sum + (parseFloat(style[key]) || 0), 0);
      host.dataset.width = `${Math.ceil(words + frame) + 1}px`;
      fit();
    }

    function say() {
      for (const option of select.options) option.textContent = t(NAMES[option.value] || globalThis.AtlasAppSettings.WORKSPACE_FOCUS_PAIRS[option.value]);
      select.setAttribute('aria-label', t('Workspace focus'));
      host.setAttribute('data-tip', t('Workspace focus: puts one kind of work first. Nothing is hidden.'));
      sync();
    }

    select.addEventListener('change', () => focus.instance.set(select.value));
    // Set here, in App settings, on the welcome or from the palette.
    win.addEventListener(focus.CHANGE_EVENT, sync);
    win.addEventListener('atlas:preferences-changed', sync);
    win.addEventListener('atlas:interface-language-changed', say);
    // Measured again on every resize, not only the first that shows it: the
    // app's type grows with the window (12.9 px at 2560 against 12 at 1280),
    // and a width read at the smaller size cut "Everything" short.
    win.addEventListener('resize', sync);
    if (win.MutationObserver) {
      new win.MutationObserver(() => win.requestAnimationFrame(fit))
        .observe(doc.body, { attributes: true, attributeFilter: ['data-active-workspace'] });
    }
    doc.addEventListener('click', event => {
      if (event.target?.closest?.('.tab-btn, .workspace-btn')) win.requestAnimationFrame(fit);
    });
    // Measured again once the app's type has arrived.
    doc.fonts?.ready?.then(sync);
    say();
    return host;
  }

  return Object.freeze({ mount, NAMES });
}));
