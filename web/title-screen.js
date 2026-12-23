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

   Help keeps the interactive climate reading and tips available on demand.
   Discover owns curated starts. A saved world always leads with Continue. */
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
    let opener = null;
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
        byId('title-note-' + action(current))?.classList.remove('is-current');
        byId('title-note-' + action(item))?.classList.add('is-current');
        current?.classList.remove('is-current');
        item.classList.add('is-current');
        current = item;
        emit('move', item);
      }
      if (focus && doc.activeElement !== item) {
        item.focus({ preventScroll: true });
        if (screen.scrollHeight > screen.clientHeight) item.scrollIntoView({block:'nearest'});
      }
    }

    function move(step) {
      const dialog = optionsDialog();
      if (dialog) {
        const stops = optionStops(dialog);
        stops[(stops.indexOf(doc.activeElement) + step + stops.length) % stops.length]?.focus();
        return;
      }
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
      for (const dialog of screen.querySelectorAll('.title-options[open]')) dialog.close?.();
      emit('leave');
      if (screen.contains(doc.activeElement)) doc.activeElement.blur();
      root.setAttribute('data-title-screen', 'leaving');
      // Opened over the running app and closed again, it hands the keyboard
      // back to what opened it.
      if (doc.activeElement === doc.body && opener?.isConnected) opener.focus({ preventScroll: true });
      opener = null;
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
      const close = screen.querySelector('.title-close');
      if (close) close.hidden = false;
      returnTo = { tab: context.activeTab(), world: context.activeWorldId?.() || null };
      if (summary !== undefined) summary = context.continueWorld();
      opener = doc.activeElement !== doc.body ? doc.activeElement : null;
      touched = false;
      screen.classList.add('is-settled');
      root.setAttribute('data-title-screen', 'shown');
      renderContinue();
      if (!current || current.hidden) select(items()[0]);
      else select(current);
      watchNavigation();
      emit('show', summary?.missing ? null : summary);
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
        if (record) store.setItem(WORLD_KEY, JSON.stringify({
          ...record, name: context.activeWorldName?.() || (summary?.id === record.id ? summary.name : undefined),
        }));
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
      if (last?.id === world.id && last.name === world.name && last.shape === world.shape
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

    const byId = id => doc.getElementById(id);
    function renderWrite() {
      const label = byId('title-write-label');
      if (!label) return;
      const name = context.activeWorldName?.();
      label.textContent = name ? t('Write in {world}', {world:name}) : t('Write');
      label.classList.toggle('has-world', Boolean(name));
    }

    // Accept only a directory the author picked. The server verifies its
    // manifest independently and refuses to overwrite an existing folder.
    async function locate(folder) {
      const id = summary?.missing;
      const files = Array.from(folder.files);
      if (!id || !files.length) return;
      folder.value = '';
      const button = byId('title-locate');
      const status = byId('title-locate-status');
      const dialog = byId('title-missing');
      button.disabled = true;
      status.textContent = t('Checking the world folder.');
      try {
        const inventory = files.map(file => [file.webkitRelativePath.split('/').slice(1).join('/'), file.size]);
        const manifest = files[inventory.findIndex(([name]) => name === 'world.json')];
        if (!manifest || JSON.parse(await manifest.text()).id !== id) {
          status.textContent = t('Choose the folder that contains this world’s world.json file.');
          return;
        }
        const body = new Blob([JSON.stringify(inventory) + '\n', ...files]);
        const response = await win.fetch('/api/project-backup/import', {
          method:'POST', headers:{'X-CartoVox-Locate':id}, body,
        });
        if (!response.ok || (await response.json()).world_id !== id) throw Error();
        await context.refreshWorlds();
        if (summary?.missing !== id) return;
        summary = context.continueWorld();
        renderContinue();
        if (!dialog.open || summary?.id !== id) return;
        dialog.close();
        await resume();
      } catch (_) {
        status.textContent = t('Could not restore this world. Check the folder and free space, then try again.');
      } finally {
        button.disabled = false;
      }
    }

    function setupOptions() {
      const interests = byId('title-focus');
      interests?.addEventListener('change', () => {
        const focus = win.AtlasWorkspaceFocus.readInterests(interests);
        context.preferences()?.set?.({workspace:{focus}});
      });
      const draft = byId('title-draft');
      const send = byId('title-send');
      const status = byId('title-draft-status');
      const store = context.localStorage;
      const DRAFT_KEY = 'cartovox.issueDraft.v1';
      if (!draft) return;
      const sync = () => { send.disabled = !draft.value.trim(); };
      try { draft.value = store.getItem(DRAFT_KEY) || ''; } catch (_) { /* session only */ }
      sync();
      draft.addEventListener('input', () => {
        sync();
        status.textContent = '';
        try {
          if (draft.value) store.setItem(DRAFT_KEY, draft.value);
          else store.removeItem(DRAFT_KEY);
        } catch (_) { status.textContent = t('Draft available only in this window.'); }
      });
      byId('title-report').addEventListener('click', () => {
        byId('title-issue').showModal();
        draft.focus();
      });
      byId('title-clear-draft').addEventListener('click', () => {
        draft.value = '';
        draft.dispatchEvent(new win.Event('input'));
        draft.focus();
      });
      send.addEventListener('click', async () => {
        try {
          await win.navigator.clipboard.writeText(draft.value);
          status.textContent = t('Draft copied. Paste it in Discord and press Send there.');
          screen.querySelector('[data-title-action="discord"]').click();
        } catch (_) {
          draft.select();
          status.textContent = t('Copy the selected text and use Join Discord in Help.');
        }
      });
      byId('title-browse').addEventListener('click', library);
      byId('title-locate').addEventListener('click', () => byId('title-folder').click());
      byId('title-folder').addEventListener('change', event => locate(event.target));
      byId('title-startup').addEventListener('click', () => {
        syncStartOption();
        byId('title-settings').showModal();
        byId('title-screen-start').focus();
      });
    }


    function renderContinue() {
      renderWrite();
      const item = screen.querySelector('[data-title-action="continue"]');
      const note = doc.getElementById('title-continue-when');
      if (summary === undefined) {
        // Before the list: offered when a world was open last time.
        item.hidden = !context.localStorage?.getItem('fantasymap.activeWorldId');
        return;
      }
      if (summary?.missing) {
        const record = remembered();
        summary.name = record?.id === summary.missing && record.name || summary.missing;
        summary.saved = t('World not found');
        setShape('globe');
        root.style.setProperty('--title-world', 'none');
      } else paintWorld(summary);
      item.hidden = !summary;
      if (summary) {
        doc.getElementById('title-continue-world').textContent = summary.name;
        note.removeAttribute('data-i18n');
        note.textContent = summary.saved;
        if (!touched) select(item, !doc.activeElement || doc.activeElement === doc.body || screen.contains(doc.activeElement));
      } else if (current === item) {
        select(items()[0], screen.contains(doc.activeElement));
      }
      emit('world', summary?.missing ? null : summary);
    }

    async function resume() {
      if (summary === undefined) await libraryRead;
      if (!summary) { library(); return; }
      if (summary.missing) {
        byId('title-missing-name').textContent = summary.name;
        byId('title-locate-status').textContent = '';
        byId('title-missing').showModal();
        byId('title-locate').focus();
        return;
      }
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

    /* The workspace can still be loading when New world is chosen. */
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

    const optionsDialog = () => ['title-issue', 'title-missing', 'title-help', 'title-settings']
      .map(byId).find(dialog => dialog?.open);

    function optionStops(dialog) {
      return [...dialog.querySelectorAll('a[href],button:not(:disabled),input,summary')]
        .filter(node => node.getClientRects().length);
    }

    function handleOptions(event) {
      const target = event.target;
      const dialog = target.closest('.title-options');
      if (!dialog) return;
      if (target.closest('[data-title-action="discord"]') && bridge()?.open_feedback_page) {
        event.preventDefault();
        bridge().open_feedback_page();
      }
      if (target.closest('[data-panel-close],[data-open-app-settings-section],[data-open-manual]')) dialog.close();
      if (target.closest('#title-import-settings')) {
        dialog.close();
        win.atlasAppSettingsSurface.open('customise', current).then(() => {
          doc.querySelector('[data-profile-action="import"]')?.focus();
        });
      }
      if (target.closest('[data-title-welcome-open]')) {
        dialog.close();
        context.showWelcome();
        doc.getElementById('title-welcome-close')?.focus();
      }
      if (target.closest('[data-start-tutorial],[data-start-capability-tour]')) {
        if (target.closest('[data-start-capability-tour]') && context.activeTab() === 'explorer') library();
        else leave();
      }
    }

    function activate(item, event) {
      emit('activate', item);
      const kind = action(item);
      if (kind === 'continue') resume();
      else if (kind === 'settings' || kind === 'help') {
        syncStartOption();
        doc.getElementById('title-' + kind).showModal();
      } else if (kind === 'library') library();
      else if (kind === 'quit') bridge()?.quit_app?.();
      else if (['new', 'write', 'make', 'discover'].includes(kind)) {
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
      const options = optionsDialog();
      if (options) {
        if (event.key === 'Escape') {
          event.preventDefault();
          const fold = options.querySelector('details[open]');
          if (fold) {
            fold.open = false;
            fold.querySelector('summary')?.focus();
          } else options.close();
        } else if (!target.matches('textarea, select') && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
          event.preventDefault();
          move(event.key === 'ArrowDown' ? 1 : -1);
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
          .filter(node => !node.hidden && !node.disabled && node.getClientRects().length);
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
      if (box && prefs) {
        box.checked = prefs.workspace.titleScreen !== false;
        const destination = {create:'Create', resume:'Resume last', library:'Library'}[prefs.workspace.startup];
        byId('title-start-destination').textContent = t('Without the start screen, CartoVox opens on {destination}.',
          {destination:t(destination || 'Library')});
      }
      if (prefs) win.AtlasWorkspaceFocus?.paintInterests(byId('title-focus'), prefs.workspace.focus);
      const sounds = doc.getElementById('title-screen-sounds');
      if (sounds && prefs) sounds.checked = Boolean(prefs.workspace.titleSounds);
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
      const tour = win.CartoVoxFirstRunTour;
      const news = screen.querySelector('.title-chip-new');
      try {
        if (news && tour) news.hidden = context.localStorage?.getItem(tour.WHATS_NEW_KEY) === tour.WHATS_NEW_EDITION;
      } catch (_error) { /* With storage blocked the release remains accessible. */ }
      setupOptions();
      watchLibrary();
      win.addEventListener('cartovox:world-opened', () => { noteOpened(); renderWrite(); });
      // Continue's saved line is written in the language of the moment it
      // was read (its data-i18n is removed for the date): a language chosen
      // from the title's own Settings door left it in the old one.
      win.addEventListener('atlas:interface-language-changed', () => {
        syncStartOption();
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
        if (event.target.closest('.title-options')) { handleOptions(event); return; }
        const item = event.target.closest('.title-item');
        if (item) {
          select(item, false);
          activate(item, event);
        } else if (event.target.closest('.title-close')) library();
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
      doc.addEventListener('click', event => {
        if (event.target.closest?.('#tour-own, #tour-example, #title-welcome [data-start-tutorial]')) leave();
      });
      win.addEventListener('atlas:preferences-changed', syncStartOption);
      doc.getElementById('title-screen-sounds')?.addEventListener('change', event => {
        context.preferences()?.set?.({ workspace: { titleSounds: event.target.checked } });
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
      activate: () => { settle(); (optionsDialog() ? doc.activeElement : current)?.click(); },
      back: () => optionsDialog() ? optionsDialog().close() : library(),
      world: () => summary?.missing ? null : summary,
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
