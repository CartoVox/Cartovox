/* Keyboard and screen-reader behaviour shared by every div modal.

   The app's div modals (`.modal[role="dialog"][aria-modal="true"]`) promised
   screen readers a modal and then behaved like any other panel: focus stayed
   wherever it had been, Tab walked out into the page behind, a few closed on
   Escape and most did not, and closing one left focus on nothing. One place now
   does the ordinary thing for all of them, watching the `hidden` class each
   module already toggles, so no module had to learn about it:

   - on open, focus moves inside unless the module already put it there;
   - the rest of the app is inert while the modal is up, apart from other open
     modals and live regions, which still have to be heard;
   - Tab wraps at either end;
   - Escape presses the modal's close control, unless the modal declares
     `data-modal-escape="own"`, because its own Escape means something else
     first (cancelling a stroke on the drawing canvas, say);
   - on close, focus returns to whatever opened it, if nothing else took it.

   A modal that manages all of this itself declares `data-modal-manager="off"`.

   Floating panels (`[data-panel="floating"]`: the map's tool panels, the
   lore card, the place drawer) are not modal and are not trapped, but they
   keep the same promise about leaving (Delta V5 panel contract): Escape,
   pressed while focus is inside one, presses its `[data-panel-close]`, and
   focus goes back to the control that opened it -- or, when that control
   sits in a menu that has since closed, to the menu's own trigger. A panel
   whose Escape means something first declares `data-panel-escape="own"`,
   or stops the event, as the weather year does while it is enlarged.

   A floating panel chosen from a menu (the World map's Tools, a page's
   More) opened somewhere the keyboard was not: the menu closed behind the
   choice and focus sat on its trigger, or on nothing, while the panel stood
   open at the far end of the page. Focus now goes to the panel itself, so
   the next Tab is its first control and a screen reader reads its name.

   Native `<dialog>`s (the 1.0.2 studios and labs are built that way) get
   the browser's own modal, Escape and focus return, with two gaps filled
   here: Tab off the last control of a modal one fell out of the page
   instead of wrapping, and closing one that was opened from a menu gave
   focus back to the menu item, now hidden, which leaves it on nothing; it
   goes to the menu's trigger instead, as for a floating panel. A
   non-modal one (`show()`, the journey laboratory's sheets) is a floating
   panel. Dialogs built in script after start are watched as they arrive. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) {
    root.AtlasModalFocus = api;
    if (root.document && !root.__atlasModalFocus) {
      root.__atlasModalFocus = api.create({ document: root.document });
      root.__atlasModalFocus.init();
    }
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const FOCUSABLE = [
    'a[href]', 'button:not([disabled])', 'input:not([disabled]):not([type="hidden"])',
    'select:not([disabled])', 'textarea:not([disabled])', '[tabindex]:not([tabindex="-1"])',
    'summary', '[contenteditable="true"]',
  ].join(',');

  // What a dialog or panel is, for watching ones built after start.
  const LAYERS = 'dialog, .modal[role="dialog"], [data-panel="floating"]';
  const ACTION_MS = 1500;

  function isOpen(modal) {
    if (modal.tagName === 'DIALOG') return modal.open;
    return !modal.classList.contains('hidden') && !modal.hidden;
  }

  function isNativeModal(dialog) {
    try {
      return dialog.tagName === 'DIALOG' && dialog.open && dialog.matches(':modal');
    } catch (_error) {
      return false;
    }
  }

  function isLiveRegion(element) {
    const role = element.getAttribute('role');
    return role === 'status' || role === 'alert' || element.hasAttribute('aria-live');
  }

  function create({ document: doc }) {
    const view = doc.defaultView || globalThis;
    const opened = [];            // managed modals, oldest first
    const openers = new Map();    // modal -> element that had focus before it
    const madeInert = new Set();  // elements this module made inert
    let observer = null;
    let arrivals = null;
    let host = null;
    // The last few elements focused, newest last: what opened a panel is
    // the newest of them outside it.
    const history = [];
    // When the author last pressed a key or the pointer. A panel opening
    // with focus on nothing takes focus only just after one, never as the
    // app restores a panel by itself.
    let lastAction = 0;
    // The element focused last outside any open modal. A module that moves
    // focus into its modal as it opens has already moved it by the time the
    // modal is seen opening, so the opener has to be remembered beforehand.
    let lastOutside = null;

    const modals = () => [...(host?.querySelectorAll('.modal[role="dialog"]:not(dialog)') || [])];
    // Floating panels, and native dialogs anywhere in the document: a
    // modal one is the browser's, but its opener is still remembered here.
    const panels = () => [
      ...(host?.querySelectorAll('[data-panel="floating"]:not(dialog)') || []),
      ...doc.querySelectorAll('dialog'),
    ];
    const observed = new WeakSet();
    const panelOpeners = new Map(); // floating panel -> the control that opened it
    const panelOpen = new Set();
    const managed = modal => modal.getAttribute('data-modal-manager') !== 'off';
    const active = () => opened[opened.length - 1] || null;

    function focusables(modal) {
      // Tab stops only: a menu item or a roving toolbar button is focusable
      // but out of the Tab order, and wrapping on it let Tab slip past.
      return [...modal.querySelectorAll(FOCUSABLE)].filter(element =>
        element.tabIndex >= 0 && !element.closest('[inert]')
        && !element.closest('[hidden], .hidden') && element.getClientRects().length > 0);
    }

    /* The dialog the rest of the app is inert behind: the newest managed
       modal, or else an open modal that manages its own focus. The shared
       question dialog (text-input-modal: a story pin's name, kind and lore,
       the rebuild review) declared itself a modal and left the app behind it
       reachable, so the accessibility tree offered both at once. */
    function inertTop() {
      return active() || modals().find(modal => !managed(modal) && isOpen(modal)) || null;
    }

    function applyInert() {
      const top = inertTop();
      for (const element of [...madeInert]) {
        if (!top || element === top || (element.classList.contains('modal') && isOpen(element))) {
          element.inert = false;
          madeInert.delete(element);
        }
      }
      if (!top || !host) return;
      for (const child of host.children) {
        // `contains`: the shared question asked over a native dialog lives
        // inside that dialog while it is asked (dialogs.js).
        if (child === top || child.contains(top) || madeInert.has(child) || child.inert) continue;
        if (child.classList.contains('modal') && isOpen(child)) continue;
        if (isLiveRegion(child)) continue;
        child.inert = true;
        madeInert.add(child);
      }
    }

    // Remember the reading position only behind a blocking layer. A
    // floating tool leaves the underlying page free to scroll and edit.
    function remember(opener) {
      const scroll = [];
      for (let node = opener; node; node = node.parentElement) {
        if (node.scrollHeight > node.clientHeight || node.scrollWidth > node.clientWidth) {
          scroll.push([node, node.scrollLeft, node.scrollTop]);
        }
      }
      const selection = typeof opener.selectionStart === 'number'
        ? [opener.selectionStart, opener.selectionEnd, opener.selectionDirection] : null;
      return { opener, scroll, selection, value: selection && opener.value };
    }

    function restore(saved, lost) {
      if (!saved) return;
      const { opener, scroll, selection, value } = saved;
      if (!canTakeFocus(opener) || (!lost && doc.activeElement !== opener)) return;
      if (lost) opener.focus({ preventScroll: true });
      if (selection && value === opener.value && typeof opener.selectionStart === 'number') {
        opener.setSelectionRange(...selection);
      }
      for (const [node, left, top] of scroll) {
        if (!node.isConnected) continue;
        if (node.scrollTop !== top) node.scrollTop = top;
        if (node.scrollLeft !== left) node.scrollLeft = left;
      }
    }

    function opening(modal) {
      const focused = doc.activeElement;
      const opener = focused && !modal.contains(focused) && focused !== doc.body
        ? focused : openerFor(modal) || lastOutside;
      if (opener && !modal.contains(opener)) openers.set(modal, remember(opener));
      opened.push(modal);
      applyInert();
      // A module that focuses its own first field does so as it opens; only
      // step in when focus was left behind.
      view.requestAnimationFrame?.(() => {
        if (!isOpen(modal) || modal.contains(doc.activeElement)) return;
        const first = modal.querySelector('[autofocus]') || focusables(modal)[0];
        if (first) first.focus({ preventScroll: true });
        else {
          if (!modal.hasAttribute('tabindex')) modal.setAttribute('tabindex', '-1');
          modal.focus({ preventScroll: true });
        }
      });
    }

    function closing(modal) {
      const index = opened.indexOf(modal);
      if (index >= 0) opened.splice(index, 1);
      applyInert();
      const saved = openers.get(modal);
      openers.delete(modal);
      const lost = !doc.activeElement || doc.activeElement === doc.body
        || modal.contains(doc.activeElement);
      restore(saved, lost);
    }

    /* Where focus goes when a floating panel closes with focus inside it:
       the control that opened it if it can still take focus; if that
       control is inside a menu that closed, the menu's trigger. */
    function canTakeFocus(element) {
      if (!element?.isConnected || element.closest('[inert]')) return false;
      if (!element.getClientRects().length) return false;
      // A closed menu can keep its list laid out but invisible, which still
      // has rectangles and still refuses focus.
      return typeof element.checkVisibility !== 'function'
        || element.checkVisibility({ visibilityProperty: true });
    }

    function returnTarget(opener) {
      if (!opener?.isConnected) return null;
      if (canTakeFocus(opener) && !opener.closest('details:not([open])')) return opener;
      const trigger = opener.closest('details')?.querySelector(':scope > summary');
      return canTakeFocus(trigger) ? trigger : null;
    }

    /* Focus left with nowhere to be as a panel opened: on nothing, on a
       control that has just been hidden, on a menu item, or on the trigger
       of a menu that closed behind the choice. Focus on anything else -- the
       map, a toggle beside its panel -- is where the author meant it. */
    function stranded(panel) {
      const focused = doc.activeElement;
      if (!focused || focused === doc.body) return Date.now() - lastAction < ACTION_MS;
      if (panel.contains(focused)) return false;
      if (!canTakeFocus(focused)) return true;
      if (focused.matches?.('[role^="menuitem"]')) return true;
      const menu = focused.closest?.('details');
      return Boolean(focused.matches?.('summary') && menu && !menu.open);
    }

    function enterPanel(panel) {
      view.requestAnimationFrame?.(() => {
        if (!isOpen(panel) || !stranded(panel)) return;
        const first = panel.querySelector('[autofocus]');
        if (first && canTakeFocus(first)) {
          first.focus({ preventScroll: true });
          return;
        }
        // The panel itself, so Tab goes on to its first control and a
        // screen reader hears the panel's name first.
        if (!panel.hasAttribute('tabindex')) panel.setAttribute('tabindex', '-1');
        panel.focus({ preventScroll: true });
      });
    }

    function openerFor(panel) {
      for (let index = history.length - 1; index >= 0; index -= 1) {
        const element = history[index];
        if (element.isConnected && !panel.contains(element)) return element;
      }
      return null;
    }

    function syncPanels() {
      for (const panel of panels()) {
        const nowOpen = isOpen(panel);
        const wasOpen = panelOpen.has(panel);
        if (nowOpen && !wasOpen) {
          panelOpen.add(panel);
          const focused = doc.activeElement;
          const opener = focused && focused !== doc.body && !panel.contains(focused)
            ? focused : openerFor(panel);
          if (opener && !panel.contains(opener)) panelOpeners.set(panel,
            isNativeModal(panel) ? remember(opener) : { opener });
          // A modal dialog is focused by the browser as it opens.
          if (!isNativeModal(panel)) enterPanel(panel);
        } else if (!nowOpen && wasOpen) {
          panelOpen.delete(panel);
          const saved = panelOpeners.get(panel);
          panelOpeners.delete(panel);
          const lost = !doc.activeElement || doc.activeElement === doc.body
            || panel.contains(doc.activeElement);
          if (saved?.scroll && canTakeFocus(saved.opener)) {
            restore(saved, lost);
            continue;
          }
          const target = lost ? returnTarget(saved?.opener) : null;
          if (target) target.focus({ preventScroll: true });
        }
      }
    }

    /* The modal dialog Tab belongs to: the one holding focus, or, when
       focus has fallen out to the page, the newest one open. */
    function nativeModal() {
      const holder = doc.activeElement?.closest?.('dialog');
      if (holder && isNativeModal(holder)) return holder;
      const open = [...doc.querySelectorAll('dialog[open]')].filter(isNativeModal);
      return open[open.length - 1] || null;
    }

    function onPanelEscape(event) {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (active() && isOpen(active())) return;
      const focused = doc.activeElement;
      const panel = panels().find(candidate => isOpen(candidate) && candidate.contains(focused));
      if (!panel || panel.getAttribute('data-panel-escape') === 'own') return;
      // A modal dialog's Escape is the browser's, and its cancel event is
      // where a dialog refuses it.
      if (isNativeModal(panel)) return;
      // A search field's own Escape clears what was typed first.
      if (focused?.matches?.('input[type="search"]') && focused.value) return;
      const close = panel.querySelector('[data-panel-close]');
      if (!close || close.disabled) return;
      event.preventDefault();
      close.click();
    }

    /* A title-row x added to a dialog whose module already owns a Cancel:
       the x presses that Cancel, so there is still one way to close and
       its module stays the only one that knows what closing means. */
    function onCloseFor(event) {
      const close = event.target?.closest?.('[data-panel-close-for]');
      if (!close) return;
      event.preventDefault();
      doc.getElementById(close.getAttribute('data-panel-close-for'))?.click();
    }

    function sync() {
      syncPanels();
      for (const modal of modals()) {
        if (!managed(modal)) continue;
        const wasOpen = opened.includes(modal);
        const nowOpen = isOpen(modal);
        if (nowOpen && !wasOpen) opening(modal);
        else if (!nowOpen && wasOpen) closing(modal);
      }
      applyInert();
    }

    function onFocusIn(event) {
      const target = event.target;
      if (!target || target === doc.body) return;
      if (history[history.length - 1] !== target) history.push(target);
      if (history.length > 12) history.shift();
      if (modals().some(modal => isOpen(modal) && modal.contains(target))) return;
      if (panels().some(panel => isOpen(panel) && panel.contains(target))) return;
      lastOutside = target;
    }

    function wrapTab(event, modal) {
      const items = focusables(modal);
      if (!items.length) { event.preventDefault(); return; }
      const first = items[0];
      const last = items[items.length - 1];
      const held = doc.activeElement;
      const inside = modal.contains(held);
      // Focus on something that is not itself a Tab stop (a dialog's body,
      // given focus to be read) is past the end if no stop follows it.
      const FOLLOWING = 4;
      const after = inside && !items.includes(held)
        && !items.some(item => held.compareDocumentPosition(item) & FOLLOWING);
      const before = inside && !items.includes(held)
        && items.every(item => held.compareDocumentPosition(item) & FOLLOWING);
      if (event.shiftKey && (held === first || !inside || before)) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && (held === last || !inside || after)) {
        event.preventDefault(); first.focus();
      }
    }

    function onKeyDown(event) {
      const modal = active();
      const above = doc.activeElement?.closest?.('dialog[open]');
      if (modal && above && isNativeModal(above) && !above.contains(modal)) {
        if (event.key === 'Tab' && !event.defaultPrevented) wrapTab(event, above);
        return;
      }
      if (!modal || !isOpen(modal)) {
        if (event.key !== 'Tab' || event.defaultPrevented) return;
        // A modal that manages its own focus (the shared question) still
        // keeps Tab: off its last button it fell to the document. It comes
        // before a native dialog it may be asked over.
        const asked = inertTop();
        const dialog = asked && isOpen(asked) ? asked : nativeModal();
        if (dialog && (dialog === asked || dialog.getAttribute('data-modal-manager') !== 'off')) wrapTab(event, dialog);
        // A keyboard-opened drawer can cycle its controls without making
        // the rest of the workspace inert or stealing focus from a dialog.
        if (!dialog) {
          const drawer = doc.activeElement?.closest?.('[data-tab-loop]');
          if (drawer) wrapTab(event, drawer);
        }
        return;
      }
      if (event.key === 'Tab') {
        wrapTab(event, modal);
        return;
      }
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (modal.getAttribute('data-modal-escape') === 'own') return;
      const close = modal.querySelector('[data-panel-close], [data-modal-close], .close-modal');
      if (!close || close.disabled) return;
      event.preventDefault();
      close.click();
    }

    function watch(element) {
      if (observed.has(element)) return;
      observed.add(element);
      observer.observe(element, { attributes: true, attributeFilter: ['class', 'hidden', 'open'] });
    }

    /* Dialogs and panels built in script after start (most of the 1.0.2
       studios are) are appended to the app or the document body. */
    function onAdded(records) {
      let found = false;
      for (const record of records) {
        for (const node of record.addedNodes) {
          if (node.nodeType !== 1) continue;
          const layers = node.matches(LAYERS) ? [node] : [];
          layers.push(...node.querySelectorAll(LAYERS));
          for (const layer of layers) { watch(layer); found = true; }
        }
      }
      if (found) sync();
    }

    function onAction() {
      lastAction = Date.now();
    }

    /* Tabs move with the arrow keys, Home and End (the WAI-ARIA tabs
       pattern). A dozen dialogs drew a `role="tablist"` of buttons and left
       the keys out, so a screen reader announced tabs that did not behave
       like tabs. A tablist that handles its own keys stops the event first;
       the rest get the ordinary behaviour here: the next tab is focused and
       pressed. Only the chosen tab stays in the Tab order once the list has
       been reached, unless the list sets the order itself. */
    function tabsOf(list) {
      return [...list.querySelectorAll('[role="tab"]')].filter(tab =>
        tab.closest('[role="tablist"]') === list && !tab.disabled
        && tab.getAttribute('aria-disabled') !== 'true' && tab.getClientRects().length > 0);
    }

    function rove(list) {
      const tabs = tabsOf(list);
      if (!list.hasAttribute('data-tabs-roving')) {
        // A list whose module already writes tabindex keeps its own order.
        if (tabs.some(tab => tab.hasAttribute('tabindex'))) return;
        list.setAttribute('data-tabs-roving', '');
      }
      const chosen = tabs.find(tab => tab.getAttribute('aria-selected') === 'true')
        || tabs.find(tab => tab === doc.activeElement) || tabs[0];
      for (const tab of tabs) tab.tabIndex = tab === chosen ? 0 : -1;
    }

    function onTabFocus(event) {
      const list = event.target?.closest?.('[role="tab"]')?.closest('[role="tablist"]');
      if (list) rove(list);
    }

    function onTablistKey(event) {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      const tab = event.target?.closest?.('[role="tab"]');
      const list = tab?.closest('[role="tablist"]');
      if (!list) return;
      const vertical = list.getAttribute('aria-orientation') === 'vertical';
      const steps = vertical ? { ArrowDown: 1, ArrowUp: -1 } : { ArrowRight: 1, ArrowLeft: -1 };
      if (!(event.key in steps) && event.key !== 'Home' && event.key !== 'End') return;
      const tabs = tabsOf(list);
      const at = tabs.indexOf(tab);
      if (at < 0 || tabs.length < 2) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
        : (at + steps[event.key] + tabs.length) % tabs.length;
      tabs[next].focus();
      if (tabs[next].getAttribute('aria-selected') !== 'true') tabs[next].click();
      rove(list);
    }

    function init() {
      // The app's page keeps everything in #app; a page of its own (the
      // City builder, the Scene Studio) has only its body.
      host = doc.getElementById('app') || doc.body;
      if (!host || observer || !view.MutationObserver) return api;
      observer = new view.MutationObserver(sync);
      for (const modal of [...modals(), ...panels()]) watch(modal);
      arrivals = new view.MutationObserver(onAdded);
      arrivals.observe(host, { childList: true });
      if (doc.body && doc.body !== host) arrivals.observe(doc.body, { childList: true });
      doc.addEventListener('keydown', onAction, true);
      doc.addEventListener('pointerdown', onAction, true);
      doc.addEventListener('keydown', onKeyDown);
      doc.addEventListener('keydown', onPanelEscape);
      doc.addEventListener('keydown', onTablistKey);
      doc.addEventListener('click', onCloseFor);
      doc.addEventListener('focusin', onFocusIn, true);
      doc.addEventListener('focusin', onTabFocus);
      sync();
      return api;
    }

    function dispose() {
      observer?.disconnect();
      observer = null;
      arrivals?.disconnect();
      arrivals = null;
      doc.removeEventListener('keydown', onAction, true);
      doc.removeEventListener('pointerdown', onAction, true);
      doc.removeEventListener('keydown', onKeyDown);
      doc.removeEventListener('keydown', onPanelEscape);
      doc.removeEventListener('keydown', onTablistKey);
      doc.removeEventListener('click', onCloseFor);
      doc.removeEventListener('focusin', onFocusIn, true);
      doc.removeEventListener('focusin', onTabFocus);
      panelOpen.clear();
      panelOpeners.clear();
      for (const element of madeInert) element.inert = false;
      madeInert.clear();
      opened.length = 0;
      openers.clear();
    }

    const api = { init, dispose, sync, active };
    return api;
  }

  return { create };
}));
