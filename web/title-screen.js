/* The title screen: what CartoVox opens on, over the Library.

   Its markup is static (index.html) and the head's bootstrap shows it before
   first paint, so this file only binds it: the menu, the keyboard, Continue
   and leaving. What moves -- the planet, parallax, gamepad, sounds and tips --
   is title-backdrop.js, loaded once the menu can be used, so the menu never
   waits for it. Nothing here holds an author: a key or click skips the
   entrance, Esc and Library go straight to the Library, which is ready
   underneath the whole time, and every other door leaves as it opens.

   The rail's logo, the palette, the View menu and Cmd/Ctrl+Shift+H bring it
   back over whatever is open ([data-open-start-screen]). Nothing beneath is
   closed or stopped -- a build keeps running, a world stays open, as when
   the author switches workspaces -- and Continue goes back to the world and
   the workspace it was opened from. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxTitleScreen = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  /* Once per launch: a reload in the same window does not show it again. */
  const SEEN_KEY = 'cartovox.titleScreenSeen';
  const LEAVE_MS = 240;
  /* The sky behind every world (tools/build_title_art.py --backdrop). */
  const ART = 'title/backdrop.webp';

  function create(context) {
    const doc = context.document;
    const win = context.window;
    const root = doc.documentElement;
    const screen = doc.getElementById('title-screen');
    const session = context.sessionStorage;
    const hooks = new Set();
    let current = null;
    /* The world Continue resumes: undefined until the Library has read its
       list, then a summary, or null when there is nothing to resume. */
    let summary;
    /* Whether the author has used the menu yet; until then it may move to
       Continue when the Library's list says there is a world to resume. */
    let touched = false;
    /* Where the start screen was opened from, once the app is running: the
       workspace beneath it and the world open in it. Null at launch. */
    let returnTo = null;
    let leaving = 0;
    let backdropLoading = false;
    let answered = null;
    const libraryRead = new Promise(resolve => { answered = resolve; });

    const shown = () => root.getAttribute('data-title-screen') === 'shown';
    const items = () => [...screen.querySelectorAll('.title-item')].filter(item => !item.hidden);
    const action = item => item?.dataset.titleAction;
    const reduced = () => root.getAttribute('data-motion') === 'reduced';
    const emit = (type, detail) => hooks.forEach(hook => hook(type, detail));
    const bridge = () => win.pywebview?.api || null;

    function select(item, focus = true) {
      if (!item) return;
      if (current !== item) {
        current?.classList.remove('is-current');
        item.classList.add('is-current');
        current = item;
        emit('move', item);
      }
      if (focus && doc.activeElement !== item) item.focus({ preventScroll: true });
    }

    function move(step) {
      const list = items();
      if (!list.length) return;
      const index = list.indexOf(current);
      select(list[(Math.max(index, 0) + step + list.length) % list.length]);
    }

    /* The entrance plays once; any key or click finishes it at once. */
    function settle() {
      touched = true;
      screen.classList.add('is-settled');
    }

    function leave() {
      if (!shown()) return;
      try { session?.setItem(SEEN_KEY, '1'); } catch (_error) { /* shown again after a reload */ }
      emit('leave');
      if (screen.contains(doc.activeElement)) doc.activeElement.blur();
      root.setAttribute('data-title-screen', 'leaving');
      leaving = win.setTimeout(() => {
        leaving = 0;
        root.setAttribute('data-title-screen', 'left');
      }, reduced() ? 0 : LEAVE_MS);
    }

    /* Back over the running app. Its menu is already settled (no second
       entrance), Continue names the world open now, and What's new is not
       offered again: that stays once per release (app-shell.js). */
    function show() {
      if (!screen || shown()) return;
      win.clearTimeout(leaving);
      leaving = 0;
      returnTo = { tab: context.activeTab(), world: context.activeWorldId?.() || null };
      if (summary !== undefined) summary = context.continueWorld();
      touched = false;
      screen.classList.add('is-settled');
      root.setAttribute('data-title-screen', 'shown');
      renderContinue();
      if (!current || current.hidden) select(items()[0]);
      else select(current);
      watchNavigation();
      emit('show', summary);
      loadArt();
      loadBackdrop();
    }

    function library() {
      context.switchTab('archive');
      leave();
    }

    /* Only the planet follows the last world. A globe wears its own map
       (the still planet here, the turning one in title-backdrop.js); a
       disc, region or flat world shows its own sheet tilted, never wrapped
       round a ball (title-screen.css); no world, or a sheet that will not
       load, is the example world's globe. */
    let sheetShown = '';
    function paintWorld(world) {
      const sheet = world && world.shape !== 'globe' ? world.sheet : '';
      sheetShown = sheet || '';
      if (!sheet) {
        screen.dataset.titleShape = 'globe';
        root.style.setProperty('--title-world', world?.map ? `url("${world.map}")` : 'none');
        return;
      }
      screen.dataset.titleShape = world.shape === 'disc' ? 'disc' : 'plate';
      screen.style.setProperty('--title-sheet', `url("${sheet}")`);
      if (!win.Image) return;
      // Measured, so a plate keeps the sheet's own proportions.
      const image = new win.Image();
      image.onload = () => {
        if (sheetShown !== sheet) return;
        screen.style.setProperty('--title-sheet-aspect', String(image.naturalWidth / image.naturalHeight || 1));
      };
      image.onerror = () => {
        if (sheetShown !== sheet) return;
        if (world.sheetFallback && image.getAttribute('src') !== world.sheetFallback) {
          screen.style.setProperty('--title-sheet', `url("${world.sheetFallback}")`);
          image.src = world.sheetFallback;
          return;
        }
        // Unreadable: the example world's globe.
        paintWorld(null);
        emit('world', null);
      };
      image.src = sheet;
    }

    /* The full sky after first paint; its blurred copy stands in till then. */
    let art = null;
    function loadArt() {
      if (art || !win.Image) return;
      art = new win.Image();
      art.onload = () => screen.classList.add('has-art');
      art.decoding = 'async';
      win.requestAnimationFrame(() => win.requestAnimationFrame(() => { art.src = ART; }));
    }

    function renderContinue() {
      const item = screen.querySelector('[data-title-action="continue"]');
      const note = doc.getElementById('title-continue-when');
      if (summary === undefined) {
        // Before the list: offered when a world was open last time.
        item.hidden = !context.localStorage?.getItem('fantasymap.activeWorldId');
        return;
      }
      paintWorld(summary);
      item.hidden = !summary;
      if (summary) {
        doc.getElementById('title-continue-world').textContent = summary.name;
        note.removeAttribute('data-i18n');
        note.textContent = summary.saved;
        if (!touched) select(item, !doc.activeElement || doc.activeElement === doc.body || screen.contains(doc.activeElement));
      } else if (current === item) {
        select(items()[0], screen.contains(doc.activeElement));
      }
      emit('world', summary);
    }

    async function resume() {
      if (summary === undefined) await libraryRead;
      if (!summary) { library(); return; }
      // Opened from a world still open: back to it as it was left, in the
      // workspace it was left in (from the Library, its map).
      if (returnTo?.world && returnTo.world === summary.id && returnTo.world === context.activeWorldId?.()) {
        context.switchTab(returnTo.tab === 'archive' ? 'studio' : returnTo.tab);
        leave();
        return;
      }
      await context.openWorld(summary.id, doc.getElementById('title-continue-when'));
      // Opened: the World is showing. Refused: the notice says why, and the
      // menu is still here to choose again.
      if (context.activeTab() === 'studio') leave();
    }

    /* New world begins: Create on Generate's brief, whatever way in was
       used last, never the candidates an earlier search left on screen.
       Once Create is showing: its workspace may still be loading. */
    function startCreate() {
      const tab = doc.getElementById('tab-explorer');
      if (!tab) return;
      const begin = () => context.startCreate?.();
      if (tab.classList.contains('active')) {
        begin();
        return;
      }
      const observer = new win.MutationObserver(() => {
        if (!tab.classList.contains('active')) return;
        observer.disconnect();
        begin();
      });
      observer.observe(tab, { attributes: true, attributeFilter: ['class'] });
      // Another way out taken before Create showed: not this one.
      win.setTimeout(() => observer.disconnect(), 10000);
    }

    function activate(item, event) {
      emit('activate', item);
      const kind = action(item);
      if (kind === 'continue') resume();
      else if (kind === 'library') library();
      else if (kind === 'quit') bridge()?.quit_app?.();
      else if (kind === 'discord' && bridge()?.open_feedback_page) {
        // The desktop window hands the invite to the system browser.
        event?.preventDefault();
        bridge().open_feedback_page();
      } else if (['new', 'write', 'make'].includes(kind)) {
        // Their data-open-workspace opens the workspace (dashboard-shell.js).
        leave();
        if (kind === 'new') win.setTimeout(startCreate, 0);
      }
      // Settings and Help open their own dialogs over the menu and give it
      // back when they close.
    }

    function onKey(event) {
      if (!shown() || event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      // Keys belong to the menu only while focus is on it, never to a dialog
      // (the welcome, Settings, the manual) opened over it.
      const target = event.target;
      if (target !== doc.body && target !== root && !screen.contains(target)) return;
      settle();
      const list = items();
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') move(event.key === 'ArrowDown' ? 1 : -1);
      else if (event.key === 'Home' || event.key === 'End') select(event.key === 'Home' ? list[0] : list[list.length - 1]);
      else if (event.key === 'Escape') library();
      else if (event.key === 'Enter' && !screen.contains(target)) current?.click();
      else if (event.key === 'Tab') {
        // The Library beneath is hidden: Tab goes round the title screen.
        const stops = [...screen.querySelectorAll('.title-item, input, button')]
          .filter(node => !node.hidden && node.getClientRects().length);
        const edge = event.shiftKey ? 0 : stops.length - 1;
        const at = stops.indexOf(target);
        if (at >= 0 && at !== edge) return;
        stops[stops.length - 1 - edge]?.focus();
      } else return;
      event.preventDefault();
    }

    function watchLibrary() {
      const tab = doc.getElementById('tab-archive');
      const read = () => {
        const outcome = tab?.dataset.libraryState;
        if (!['ready', 'error'].includes(outcome)) return false;
        summary = outcome === 'ready' ? context.continueWorld() : null;
        // Read whether or not the menu is up: show() names it from here.
        if (shown()) renderContinue();
        answered();
        return true;
      };
      if (!tab || read()) return;
      const observer = new win.MutationObserver(() => { if (read()) observer.disconnect(); });
      observer.observe(tab, { attributes: true, attributeFilter: ['data-library-state'] });
    }

    /* Once the app has settled, any way out the menu did not take (the
       command palette, a link in a notice) leaves it too. Startup's own
       destination, applied before that, opens beneath it. Opened again
       over the running app, it watches from the workspace beneath. */
    let navigation = null;
    function watchNavigation() {
      navigation?.disconnect();
      let settled = null;
      const observer = new win.MutationObserver(() => {
        if (!shown()) observer.disconnect();
        else if (context.activeTab() !== settled) leave();
      });
      navigation = observer;
      const watch = () => {
        settled = context.activeTab();
        if (shown()) observer.observe(doc.getElementById('main-content') || doc.body,
          { subtree: true, attributes: true, attributeFilter: ['class'] });
      };
      if (returnTo) watch();
      else win.addEventListener('atlas:ready', watch, { once: true });
    }

    function syncQuit() {
      screen.querySelector('[data-title-action="quit"]').hidden = typeof bridge()?.quit_app !== 'function';
    }

    function syncStartOption() {
      const box = doc.getElementById('title-screen-start');
      const prefs = context.preferences()?.get?.();
      if (box && prefs) box.checked = prefs.workspace.titleScreen !== false;
    }

    /* The planet and the rest arrive once the Library beneath has painted
       and the page is idle: an author who goes straight there must not wait
       for a planet they never saw. Not at all for one who has already left. */
    function loadBackdrop() {
      // Attached once; opened again, it hears 'show' and starts again.
      if (backdropLoading) return;
      const later = win.requestIdleCallback || (callback => win.setTimeout(callback, 200));
      const frame = callback => win.requestAnimationFrame(() => win.requestAnimationFrame(callback));
      libraryRead.then(() => frame(() => later(() => {
        if (!shown() || backdropLoading) return;
        backdropLoading = true;
        context.loadBackdrop()
          .then(() => { if (shown()) win.CartoVoxTitleBackdrop?.attach(controller); else backdropLoading = false; })
          .catch(() => { backdropLoading = false; /* the still backdrop is already a whole title screen */ });
      }, { timeout: 1500 })));
    }

    function init() {
      if (!screen) return controller;
      // The way back is there however the app opened: with the title
      // screen, or straight to the Library (turned off, or a reload).
      doc.addEventListener('click', event => {
        if (!event.target.closest?.('[data-open-start-screen]')) return;
        event.preventDefault();
        show();
      });
      watchLibrary();
      if (shown()) {
        renderContinue();
        watchNavigation();
      }
      syncQuit();
      win.addEventListener('pywebviewready', syncQuit);
      screen.addEventListener('pointerdown', settle);
      screen.addEventListener('click', event => {
        const item = event.target.closest('.title-item');
        if (item) {
          select(item, false);
          activate(item, event);
        } else if (event.target.closest('[data-panel-close]')) library();
      });
      screen.addEventListener('pointermove', event => {
        const item = event.target.closest('.title-item');
        if (item) {
          touched = true;
          select(item);
        }
      });
      screen.addEventListener('focusin', event => {
        if (event.target.classList.contains('title-item')) select(event.target, false);
      });
      doc.addEventListener('keydown', onKey);
      // The welcome's own ways on (start my own world, build the example)
      // go on from the title screen too; its close comes back to the menu.
      doc.addEventListener('click', event => {
        if (event.target.closest?.('#tour-own, #tour-modal [data-example-world-action]')) leave();
      });
      doc.getElementById('title-screen-start')?.addEventListener('change', event => {
        context.preferences()?.set?.({ workspace: { titleScreen: event.target.checked } });
      });
      if (shown()) select(items()[0]);
      const ready = () => {
        syncStartOption();
        if (!shown()) return;
        win.performance?.mark?.('cartovox.title.interactive');
        loadArt();
        loadBackdrop();
      };
      if (doc.readyState === 'complete') ready();
      else doc.addEventListener('DOMContentLoaded', ready, { once: true });
      return controller;
    }

    const controller = Object.freeze({
      init, leave, library, select, show, isShown: shown,
      move: step => { settle(); move(step); },
      activate: () => { settle(); current?.click(); },
      world: () => summary,
      on: hook => hooks.add(hook),
      ensurePlanet: () => context.ensurePlanet(),
      preferences: () => context.preferences()?.get?.() || null,
      element: screen,
    });
    return controller;
  }

  return { create, SEEN_KEY };
}));
