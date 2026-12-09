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
   the workspace it was opened from.

   1.0: a newcomer's first run is this one screen. The welcome is a card on
   it (first-run-tour.js binds #title-welcome; the head's bootstrap shows it
   from first paint), and the menu's first door is the example world, which
   opens straight from here: built already or shipped built, it opens under
   the menu and the menu leaves as its map shows, so nothing else greets the
   author on the way. Only a copy that must build the example first leaves
   at once, for the build to be watched. */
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
  // How long a ring's band may take to draw before its flat sheet shows instead.
  const RING_WAIT_MS = 4000;
  /* The world the title screen last showed and how: its id, its shape and,
     for a disc, region or flat world, the sheet it was shown with, so the
     head's bootstrap (index.html) puts up the right model at first paint
     instead of the host planet. The world list corrects it. */
  const WORLD_KEY = 'cartovox.titleWorld.v1';
  /* The sizes the server draws a disc, region or flat world's title picture
     at (world/title_picture.py SIZES). A screen that needs no more than the
     Library card's 1200 pixels keeps the card. */
  const PICTURE_SIZES = Object.freeze([1024, 1600, 2048, 2560]);
  const CARD_PX = 1200;
  /* Interface text in the reader's language (web/interface-language.js). */
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* The picture a screen of width x height CSS pixels at this density
     needs: the planet's box at its largest, min(76vh, 46vw)
     (title-screen.css), in device pixels. 0 when the card will do. */
  function pictureSize(width, height, ratio) {
    const need = Math.min(0.76 * (height || 0), 0.46 * (width || 0)) * (ratio || 1);
    if (!(need > CARD_PX)) return 0;
    return PICTURE_SIZES.find(size => size >= need) || PICTURE_SIZES[PICTURE_SIZES.length - 1];
  }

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
    let libraryListedAt = 0;
    let leaving = 0;
    let backdropLoading = false;
    let answered = null;
    const libraryRead = new Promise(resolve => { answered = resolve; });

    const shown = () => root.getAttribute('data-title-screen') === 'shown';
    /* The newcomer's welcome card (first-run-tour.js), while it shows. */
    const welcoming = () => root.getAttribute('data-title-welcome') !== null;
    const welcomeCard = () => doc.getElementById('title-welcome');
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
      const state = doc.getElementById('tab-archive')?.dataset.libraryState;
      const fresh = state === 'ready' && Date.now() - libraryListedAt < 60_000;
      if (returnTo || context.activeTab() !== 'archive' || !(fresh || state === 'loading')) {
        context.switchTab('archive');
      }
      leave();
    }

    /* Only the planet follows the last world. A globe wears its own map
       (the still planet here, the turning one in title-backdrop.js); a
       disc, region or flat world shows its own sheet tilted, never wrapped
       round a ball (title-screen.css); no world, or a sheet that will not
       load, is the bundled globe. The Library confirms the world before
       its artwork is chosen. */
    let sheetShown = '';
    const setShape = kind => root.setAttribute('data-title-shape', kind);

    function remembered() {
      try {
        const record = JSON.parse(context.localStorage?.getItem(WORLD_KEY) || 'null');
        return record && typeof record === 'object' ? record : null;
      } catch (_error) { return null; }
    }
    /* Written without optional chaining on the receiver, for the
       storage-key contract in tests/test_app_settings.py. */
    function remember(record) {
      const store = context.localStorage;
      if (!store) return;
      try {
        if (record) store.setItem(WORLD_KEY, JSON.stringify(record));
        else store.removeItem(WORLD_KEY);
      } catch (_error) { /* forgotten: the next launch corrects itself from the list */ }
    }

    /* The sharper picture this screen asks for, or '' when the card will
       do. Sized for the screen rather than the window, so a window made
       full-screen later is still sharp. */
    function sharpSheet(world) {
      const device = win.screen || {};
      const size = pictureSize(Math.max(device.width || 0, win.innerWidth || 0),
        Math.max(device.height || 0, win.innerHeight || 0), win.devicePixelRatio);
      const isSystem = Boolean(world?.ringSystem && (world.ringSystem.rings?.length >= 2 || world.ringSystem.planet));
      const primary = isSystem ? '' : world?.ringSystem?.primary_ring_id;
      const ring = primary ? `&ring=${encodeURIComponent(primary)}` : '';
      return size && world?.id ? `/api/worlds/${encodeURIComponent(world.id)}/title-picture?size=${size}${ring}` : '';
    }

    function showSheet(url, sharp) {
      root.style.setProperty('--title-sheet', `url("${url}")`);
      // The sharp disc is cut at its rim; the card is framed a little past it.
      root.style.setProperty('--title-disc-size', sharp ? '100%' : '106%');
    }

    function loaded(url) {
      return new Promise((resolve, reject) => {
        const image = new win.Image();
        image.onload = () => resolve(image);
        image.onerror = reject;
        image.src = url;
      });
    }

    function paintWorld(world) {
      const sheet = world && world.shape !== 'globe' ? world.sheet : '';
      sheetShown = sheet || '';
      if (!sheet) {
        screen?.classList?.remove?.('is-ring-pending');
        setShape('globe');
        root.style.setProperty('--title-world', world?.map ? `url("${world.map}")` : 'none');
        // A region not built yet has no sheet: remembered as the shape it
        // is, so the next launch shows the example world, not its host.
        remember(world?.id ? { id: world.id, shape: world.shape || 'globe' } : null);
        return;
      }
      setShape(world.shape === 'disc' ? 'disc' : 'plate');
      // Hide a single unrolled strip while its 3D band starts. A system
      // already has a portrait to show while its body textures load.
      const systemPortrait = world.ringSystem?.planet || world.ringSystem?.rings?.length >= 2;
      const band = !systemPortrait && (world.ring || world.torus) && !reduced() && typeof win.WebGL2RenderingContext === 'function';
      screen?.classList?.[band ? 'add' : 'remove']?.('is-ring-pending');
      if (band) win.setTimeout?.(() => screen?.classList?.remove?.('is-ring-pending'), RING_WAIT_MS);
      const sharp = sharpSheet(world);
      const last = remembered();
      // Shown sharp last time: sharp at once, the card only if it fails.
      const sharpFirst = Boolean(sharp) && last?.id === world.id && last.sheet === sharp;
      const chain = [...new Set([sharpFirst ? sharp : '', sheet, world.sheetFallback || ''].filter(Boolean))];
      // Measured, so a plate keeps the sheet's own proportions.
      const settled = (image, url) => {
        const aspect = image.naturalWidth / image.naturalHeight || 1;
        root.style.setProperty('--title-sheet-aspect', String(aspect));
        remember({ id: world.id, shape: world.shape, sheet: url, aspect: Number(aspect.toFixed(4)),
          rim: url === sharp && world.shape === 'disc' });
      };
      const attempt = index => {
        const url = chain[index];
        if (!url) {
          // Unreadable: the example world's globe.
          paintWorld(null);
          emit('world', null);
          return;
        }
        showSheet(url, url === sharp);
        if (!win.Image) return;
        loaded(url).then(image => {
          if (sheetShown !== sheet) return;
          settled(image, url);
          if (!sharp || url === sharp) return;
          // The card is up; the sharper picture replaces it once it is here.
          loaded(sharp).then(better => {
            if (sheetShown !== sheet) return;
            showSheet(sharp, true);
            settled(better, sharp);
          }, () => { /* a region not built yet: the card stays */ });
        }, () => { if (sheetShown === sheet) attempt(index + 1); });
      };
      attempt(0);
    }

    /* Remember the shape and card of a world opened anywhere, so the
       title screen can reuse its settled picture choice after the Library
       confirms it at the next launch. */
    function noteOpened() {
      const world = context.continueWorld?.();
      if (!world?.id || world.id !== context.activeWorldId?.()) return;
      const last = remembered();
      // Already known, with its measured proportions.
      if (last?.id === world.id && last.shape === world.shape
        && Boolean(last.sheet) === Boolean(world.sheet)) return;
      remember(world.shape !== 'globe' && world.sheet
        ? { id: world.id, shape: world.shape, sheet: world.sheet }
        : { id: world.id, shape: world.shape || 'globe' });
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

    /* The example world's door: the first one for a newcomer, and there
       for anyone with no world to continue. Continue already is the
       example once it has been opened. */
    function renderExample() {
      const item = screen.querySelector('[data-title-action="example"]');
      if (!item) return;
      const wasHidden = item.hidden;
      item.hidden = !(welcoming() || summary === null);
      if (item.hidden && current === item) select(items()[0], screen.contains(doc.activeElement));
      else if (wasHidden && !item.hidden && !touched && !summary) select(items()[0], screen.contains(doc.activeElement));
    }

    function renderContinue() {
      const item = screen.querySelector('[data-title-action="continue"]');
      const note = doc.getElementById('title-continue-when');
      renderExample();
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

    /* Whether the example opens in place: built already. Then the menu
       stays, saying so, until its map shows (watchNavigation leaves); a
       build leaves at once for its progress. */
    function exampleOpensHere() {
      return context.exampleState?.()?.status === 'ready';
    }

    /* The example's door says it is opening until the work is done: the
       map shows and the menu leaves, or a notice says why it could not. */
    function markOpening(done) {
      // A fast first click can open the World tab before atlas:ready starts
      // watching navigation. This explicit choice already has a destination.
      const studio = doc.getElementById('tab-studio');
      const opened = () => {
        const id = context.exampleState?.()?.world_id;
        if (id && context.activeWorldId?.() === id && context.activeTab() === 'studio') leave();
      };
      if (studio && win.MutationObserver) {
        const navigation = new win.MutationObserver(opened);
        navigation.observe(studio, { attributes: true, attributeFilter: ['class'] });
        Promise.resolve(done).finally(() => { navigation.disconnect(); opened(); }).catch(() => {});
      }
      const item = screen.querySelector('[data-title-action="example"]');
      const note = item?.querySelector('.title-item-note');
      if (!item || item.hidden || item.getAttribute('aria-busy') === 'true') return;
      const said = note?.textContent;
      select(item, screen.contains(doc.activeElement));
      item.setAttribute('aria-busy', 'true');
      if (note) note.textContent = t('Opening the example world…');
      Promise.resolve(done).catch(() => {}).finally(() => {
        item.removeAttribute('aria-busy');
        if (note && said !== undefined) note.textContent = said;
      });
    }

    function openExample() {
      if (!exampleOpensHere()) {
        context.openExample?.();
        leave();
        return;
      }
      markOpening(context.openExample?.());
    }

    /* The welcome's own button is example-world.js's: it says when it is
       done. */
    function exampleSettled() {
      return new Promise(resolve => {
        doc.addEventListener('cartovox:example-world-settled', resolve, { once: true });
      });
    }

    function activate(item, event) {
      emit('activate', item);
      const kind = action(item);
      if (kind === 'continue') resume();
      else if (kind === 'example') openExample();
      else if (kind === 'library') library();
      else if (kind === 'quit') bridge()?.quit_app?.();
      else if (kind === 'discord' && bridge()?.open_feedback_page) {
        // The desktop window hands the invite to the system browser.
        event?.preventDefault();
        bridge().open_feedback_page();
      } else if (['new', 'write', 'make', 'discover'].includes(kind)) {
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
      const profiles = target.closest?.('#title-profiles');
      if (profiles && event.key !== 'Tab') {
        if (profiles.open && event.key === 'Escape') {
          profiles.open = false;
          profiles.querySelector('summary')?.focus();
          event.preventDefault();
        }
        return;
      }
      settle();
      // The welcome is the top panel: Esc closes it first, then goes to
      // the Library. Its own buttons keep their arrow keys and Enter.
      if (event.key === 'Escape' && welcoming()) {
        doc.getElementById('title-welcome-close')?.click();
        event.preventDefault();
        return;
      }
      if (welcomeCard()?.contains(target) && event.key !== 'Tab') return;
      const list = items();
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') move(event.key === 'ArrowDown' ? 1 : -1);
      else if (event.key === 'Home' || event.key === 'End') select(event.key === 'Home' ? list[0] : list[list.length - 1]);
      else if (event.key === 'Escape') library();
      else if (event.key === 'Enter' && !screen.contains(target)) current?.click();
      else if (event.key === 'Tab') {
        // The Library beneath is hidden: Tab goes round the title screen.
        const stops = [...screen.querySelectorAll('.title-item, input, button, #title-profiles summary, #title-planet[tabindex="0"]')]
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
        if (outcome === 'ready') libraryListedAt = Date.now();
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
      // The welcome coming or going moves the example's door with it.
      if (typeof win.MutationObserver === 'function') {
        new win.MutationObserver(renderExample)
          .observe(root, { attributes: true, attributeFilter: ['data-title-welcome'] });
      }
      win.addEventListener('cartovox:world-opened', noteOpened);
      // Continue's saved line is written in the language of the moment it
      // was read (its data-i18n is removed for the date): a language chosen
      // from the title's own Settings door left it in the old one.
      win.addEventListener('atlas:interface-language-changed', () => {
        if (!summary) return;
        summary = context.continueWorld();
        renderContinue();
      });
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
        } else if (event.target.closest('[data-panel-close]') && !welcomeCard()?.contains(event.target)) library();
      });
      screen.addEventListener('pointermove', event => {
        const item = event.target.closest('.title-item');
        if (item) {
          touched = true;
          select(item);
        }
      });
      screen.addEventListener('focusin', event => {
        if (event.target.id === 'title-planet') settle();
        else if (event.target.classList.contains('title-item')) select(event.target, false);
      });
      doc.addEventListener('keydown', onKey);
      // The welcome's own ways on go on from the title screen: Start my own
      // world and the guided first world leave it; the example leaves it
      // only when it must be built, and otherwise opens under it. Its close
      // comes back to the menu.
      doc.addEventListener('click', event => {
        if (event.target.closest?.('#tour-own, #title-welcome [data-start-tutorial]')) leave();
        else if (event.target.closest?.('#title-welcome [data-example-world-action]')) {
          if (exampleOpensHere()) markOpening(exampleSettled());
          else leave();
        }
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

    /* The menu takes the keys back (the welcome closed under focus). */
    function focusMenu() {
      if (!shown()) return;
      select(current && !current.hidden ? current : items()[0]);
    }

    const controller = Object.freeze({
      init, leave, library, select, show, focusMenu, isShown: shown,
      move: step => { settle(); move(step); },
      activate: () => { settle(); current?.click(); },
      world: () => summary,
      on: hook => hooks.add(hook),
      ensurePlanet: () => context.ensurePlanet(),
      ensureScripts: group => context.ensureScripts?.(group),
      async openAt(world, spot) {
        await context.openAt?.(world, spot);
        if (context.activeWorldId?.() === world.id && context.activeTab() === 'studio') leave();
      },
      preferences: () => context.preferences()?.get?.() || null,
      element: screen,
    });
    return controller;
  }

  return { create, pictureSize, SEEN_KEY, WORLD_KEY };
}));
