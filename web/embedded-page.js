/* Scenes and Settlement Studio run inside the CartoVox window, in a frame
   under its own header, so the world behind them stays open. This is the
   page's half of that arrangement; embedded-pages.js is the window's half.

   The same pages still open on their own (a direct address, the browser
   suite): there is no host then, and every call below falls back to the
   plain navigation the page always did. */
(function attachCartoVoxPage(root) {
  'use strict';
  let host = null;
  try {
    if (root.parent && root.parent !== root && root.parent.CartoVoxHost) {
      host = root.parent.CartoVoxHost;
    }
  } catch (_error) { host = null; }

  // The parts of CartoVox a page can hand the author to. A link to the page
  // itself stays inside the frame.
  const ROUTES = new Set(['/', '/index.html', '/scene-studio.html',
    '/city-builder.html', '/tabletop.html', '/empire-sim.html']);
  // The appearance the window chose, as its bootstrap and App settings write
  // it on the root element.
  const APPEARANCE = ['data-app-theme', 'data-theme-choice', 'data-ui-density',
    'data-text-scale', 'data-motion', 'data-unit-system', 'data-explanations'];
  // Window-wide shortcuts: the command palette, App settings, Layout.
  const SHORTCUTS = [
    event => !event.shiftKey && !event.altKey && event.key.toLowerCase() === 'k',
    event => event.key === ',',
    event => event.shiftKey && event.key.toLowerCase() === 'l',
  ];
  const flushers = [];

  function routed(href) {
    let url;
    try { url = new URL(href, root.location.href); } catch (_error) { return null; }
    if (url.origin !== root.location.origin || !ROUTES.has(url.pathname)) return null;
    if (url.pathname === root.location.pathname) return null;
    return url;
  }

  const page = Object.freeze({
    embedded: Boolean(host),
    /* Leave for another part of CartoVox. Inside the window the host opens
       it; on its own the page navigates, as it always has. */
    go(href) {
      const url = host && routed(href);
      if (url) return host.navigate(url.href);
      root.location.href = href;
      return true;
    },
    /* What must be written before this frame shows another address. Every
       registered check must answer true; one false keeps the page. */
    onFlush(check) {
      if (typeof check === 'function') flushers.push(check);
    },
    async flush() {
      for (const check of flushers) {
        try {
          if (!await check()) return false;
        } catch (_error) { return false; }
      }
      return true;
    },
  });
  root.CartoVoxPage = page;
  if (!host) return;

  const doc = root.document;
  doc.documentElement.classList.add('embedded-page');

  function syncAppearance() {
    let source;
    try { source = root.parent.document.documentElement; } catch (_error) { return; }
    const target = doc.documentElement;
    APPEARANCE.forEach(name => {
      const value = source.getAttribute(name);
      if (value === null) target.removeAttribute(name);
      else target.setAttribute(name, value);
    });
    // Colour scheme and any custom theme tokens ride on the inline style.
    target.style.cssText = source.style.cssText;
  }
  syncAppearance();
  try {
    new root.MutationObserver(syncAppearance).observe(
      root.parent.document.documentElement,
      { attributes: true, attributeFilter: [...APPEARANCE, 'style'] });
  } catch (_error) { /* the page keeps the appearance it opened with */ }

  // Links to the world or to the other studio go through the window. A
  // control that already handled its own click (and saved first) has
  // called page.go itself.
  doc.addEventListener('click', event => {
    if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey
        || event.shiftKey || event.altKey) return;
    const link = event.target?.closest?.('a[href]');
    if (!link || (link.target && link.target !== '_self') || link.hasAttribute('download')) return;
    const url = routed(link.href);
    if (!url) return;
    event.preventDefault();
    host.navigate(url.href);
  });

  function back(event) {
    if (!root.parent.CartoVoxBack) return;
    event.preventDefault();
    if (!event.repeat) root.parent.CartoVoxBack.back();
  }
  doc.addEventListener('keydown', event => {
    if (event.altKey && event.key === 'ArrowLeft' && !event.ctrlKey && !event.shiftKey && !event.metaKey) back(event);
  });
  doc.addEventListener('mousedown', event => { if (event.button === 3) event.preventDefault(); });
  doc.addEventListener('mouseup', event => { if (event.button === 3) back(event); });
  doc.addEventListener('auxclick', event => { if (event.button === 3) event.preventDefault(); });

  // Focus inside the frame would otherwise swallow the window's shortcuts.
  doc.addEventListener('keydown', event => {
    if (event.defaultPrevented || !(event.metaKey || event.ctrlKey)) return;
    if (!SHORTCUTS.some(matches => matches(event))) return;
    let forwarded;
    try {
      const parentWindow = root.parent;
      forwarded = new parentWindow.KeyboardEvent('keydown', {
        key: event.key, code: event.code, metaKey: event.metaKey,
        ctrlKey: event.ctrlKey, shiftKey: event.shiftKey, altKey: event.altKey,
        bubbles: true, cancelable: true,
      });
      parentWindow.document.dispatchEvent(forwarded);
    } catch (_error) { return; }
    if (forwarded.defaultPrevented) event.preventDefault();
  });
}(typeof window !== 'undefined' ? window : globalThis));
