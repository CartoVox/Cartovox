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

   A modal that manages all of this itself declares `data-modal-manager="off"`. */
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
    '[contenteditable="true"]',
  ].join(',');

  function isOpen(modal) {
    return !modal.classList.contains('hidden') && !modal.hidden;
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
    let host = null;
    // The element focused last outside any open modal. A module that moves
    // focus into its modal as it opens has already moved it by the time the
    // modal is seen opening, so the opener has to be remembered beforehand.
    let lastOutside = null;

    const modals = () => [...(host?.querySelectorAll('.modal[role="dialog"]') || [])];
    const managed = modal => modal.getAttribute('data-modal-manager') !== 'off';
    const active = () => opened[opened.length - 1] || null;

    function focusables(modal) {
      return [...modal.querySelectorAll(FOCUSABLE)].filter(element =>
        !element.closest('[hidden], .hidden') && element.getClientRects().length > 0);
    }

    function applyInert() {
      const top = active();
      for (const element of [...madeInert]) {
        if (!top || element === top || (element.classList.contains('modal') && isOpen(element))) {
          element.inert = false;
          madeInert.delete(element);
        }
      }
      if (!top || !host) return;
      for (const child of host.children) {
        if (child === top || madeInert.has(child) || child.inert) continue;
        if (child.classList.contains('modal') && isOpen(child)) continue;
        if (isLiveRegion(child)) continue;
        child.inert = true;
        madeInert.add(child);
      }
    }

    function opening(modal) {
      const focused = doc.activeElement;
      const opener = focused && !modal.contains(focused) && focused !== doc.body
        ? focused : lastOutside;
      if (opener && !modal.contains(opener)) openers.set(modal, opener);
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
      const opener = openers.get(modal);
      openers.delete(modal);
      const lost = !doc.activeElement || doc.activeElement === doc.body
        || modal.contains(doc.activeElement);
      if (lost && opener?.isConnected && !opener.closest('[inert]')) {
        opener.focus({ preventScroll: true });
      }
    }

    function sync() {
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
      if (modals().some(modal => isOpen(modal) && modal.contains(target))) return;
      lastOutside = target;
    }

    function onKeyDown(event) {
      const modal = active();
      if (!modal || !isOpen(modal)) return;
      if (event.key === 'Tab') {
        const items = focusables(modal);
        if (!items.length) { event.preventDefault(); return; }
        const first = items[0];
        const last = items[items.length - 1];
        if (event.shiftKey && (doc.activeElement === first || !modal.contains(doc.activeElement))) {
          event.preventDefault(); last.focus();
        } else if (!event.shiftKey && (doc.activeElement === last || !modal.contains(doc.activeElement))) {
          event.preventDefault(); first.focus();
        }
        return;
      }
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (modal.getAttribute('data-modal-escape') === 'own') return;
      const close = modal.querySelector('[data-modal-close], .close-modal');
      if (!close || close.disabled) return;
      event.preventDefault();
      close.click();
    }

    function init() {
      host = doc.getElementById('app');
      if (!host || observer || !view.MutationObserver) return api;
      observer = new view.MutationObserver(sync);
      for (const modal of modals()) {
        observer.observe(modal, { attributes: true, attributeFilter: ['class', 'hidden'] });
      }
      doc.addEventListener('keydown', onKeyDown);
      doc.addEventListener('focusin', onFocusIn, true);
      sync();
      return api;
    }

    function dispose() {
      observer?.disconnect();
      observer = null;
      doc.removeEventListener('keydown', onKeyDown);
      doc.removeEventListener('focusin', onFocusIn, true);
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
