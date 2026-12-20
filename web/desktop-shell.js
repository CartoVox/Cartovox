/* CartoVox desktop shell, the page's side (desktop/launcher.py DesktopShell).

   Loaded only in the installed app, once the native bridge has answered
   (desktop-integration.js), so a browser and the Library's first paint
   never carry it. It does these things, each through controls that exist:

     * tells the shell what the page shows -- the open world, any build in
       it, the recent worlds and the menu bar's words in the reader's
       language -- and runs what the menu bar asks for;
     * zooms the whole page (Ctrl/Cmd +, − and 0, the palette's View
       commands), which the shell remembers between launches;
     * imports project files the system opened (double-click, the Dock);
     * after CartoVox closed without being quit, offers to reopen the world
       that was open and says what was still running;
     * says so when the window's page had to be reopened because its
       render process stopped (Linux);
     * takes files dropped anywhere on the window: a map picture, .psd,
       .svg, GeoJSON or shapefile starts an import, a .cartovox project
       opens. Without this, WebKit showed a dropped picture in place of
       the app. A drop zone of a tool's own (a guide card, the canvas)
       still takes its drop first;
     * runs Settings' Where downloads go and says where each download
       was saved;
     * runs Settings' Safe graphics (Windows and Linux), offered too by the
       display notice and the palette;
     * shows who signed the licence, and when, in Settings' Licence;
     * says when a newer CartoVox is on offer or ready: Settings › Updates
       & support, a line on the title screen, a dot on every way into
       Settings, a palette command and a notice or two, all from one
       update state. A skipped version stays findable there. */
(function attachDesktopShell(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxDesktopShell = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function desktopShellModule() {
  'use strict';

  const PROJECT_FILE = /\.cartovox$/i;
  // What the Import door's own chooser takes (#terrain-heightfield-file).
  const MAP_FILE = /\.(png|jpe?g|tiff?|webp|bmp|gif|psd|svg|npy|npz|csv|tsv|txt|asc|geojson|json|warmap|stl|obj|shp|zip)$/i;
  const SYNC_MS = 1500;
  const MAX_RECENT = 10;
  const PENDING = new Set(['generating', 'editing', 'interrupted', 'failed', 'incomplete']);
  /* The menu bar's own words where a menu says it differently from a
     button ("Ansicht", not "Ansehen"). */
  const MENU_KEY = label => `Menu: ${label}`;
  // Ctrl/Cmd with these keys zooms the page (= and + share a key, as - and _).
  const ZOOM_KEYS = Object.freeze({ '=': 'in', '+': 'in', '-': 'out', '_': 'out', '0': 'reset' });
  const ZOOM_COMMANDS = Object.freeze([
    ['in', 'Zoom In', '+'], ['out', 'Zoom Out', '−'], ['reset', 'Actual Size', '0'],
  ]);

  /* An update on offer: a newer version CartoVox can fetch, is fetching or
     has ready, until it is installed, skipped or found up to date. */
  const UPDATE_PENDING = new Set(['offer', 'error', 'waiting', 'downloading', 'ready', 'saving', 'closing']);
  function updatePending(state) {
    return !!(state?.available && state.version && UPDATE_PENDING.has(state.phase));
  }
  /* The one next step for it, in Settings' words, or null while it runs. */
  const UPDATE_TIPS = {
    'check': 'Check online for a newer CartoVox release.',
    'download': 'Download the offered update to this computer.',
    'restart': 'Restart CartoVox to install the downloaded update.',
    'reveal': 'Show the downloaded installer in the file manager.',
    'notes': 'Open the release notes for the available update.',
    'cancel': 'Cancel the pending update request.',
    'later': 'Dismiss this update notice while keeping the version available in Settings.',
    'skip': 'Stop offering this version until a newer release is available.',
    'install-skipped': 'Resume the update process for the version you previously skipped.',
    'unskip': 'Make the skipped version available for update prompts again.',
  };
  function updateTip(action, state) {
    if (action === 'download' && state.can_restart) return 'Download the update and restart CartoVox to install it.';
    return UPDATE_TIPS[action];
  }

  function updateStep(state) {
    if (!updatePending(state)) return null;
    if (state.phase === 'ready') {
      return state.can_restart ? { action: 'restart', key: 'Restart to update' }
        : { action: 'reveal', key: 'Open download folder' };
    }
    if (!['offer', 'error'].includes(state.phase)) return null;
    if (!state.can_download) return { action: 'notes', key: 'Get it from the release page' };
    if (state.phase === 'error') return { action: 'download', key: 'Try again' };
    return { action: 'download', key: state.can_restart ? 'Update and restart' : 'Download' };
  }

  /* 'project', 'map' or null for what was dropped. */
  function classify(files) {
    const names = Array.from(files || []).map(file => String(file?.name || ''));
    if (!names.length) return null;
    if (names.some(name => PROJECT_FILE.test(name))) return 'project';
    return names.every(name => MAP_FILE.test(name)) ? 'map' : null;
  }

  /* Most recently saved worlds that open, as the Library shelf orders them. */
  function recentWorlds(worlds) {
    const when = world => Number(world?.updated_at) || Number(world?.created_at) || 0;
    return (Array.isArray(worlds) ? worlds : [])
      .filter(world => world?.id && !world.archived && !PENDING.has(world.project_status))
      .sort((a, b) => when(b) - when(a))
      .slice(0, MAX_RECENT)
      .map(world => ({ id: String(world.id), name: String(world.name || world.id) }));
  }

  function create(context = {}) {
    const doc = context.document;
    const win = context.window;
    const call = context.call;
    const appState = () => globalThis.AtlasHelpers?.appState?.() || {};
    const t = key => win.AtlasInterfaceLanguage?.t?.(key) ?? key;
    const fill = (text, values) => Object.entries(values)
      .reduce((out, [name, value]) => out.split(`{${name}}`).join(String(value)), text);
    const notify = notice => win.AtlasInteractionState?.notify?.(doc, notice);
    const frame = () => new Promise(resolve => win.setTimeout(resolve, 60));
    let english = [];
    let lastSent = '';
    let syncTimer = 0;
    let veil = null;
    let updateState = null;
    let updateTimer = 0;
    let updateSequence = 0;
    let updateNotice = null;
    let announcedVersion = null;
    let restartAfterDownload = false;

    /* --- what the shell is told ------------------------------------------ */
    function menuWords() {
      const words = {};
      for (const label of english) {
        const keyed = t(MENU_KEY(label));
        words[label] = keyed === MENU_KEY(label) ? t(label) : keyed;
      }
      return words;
    }
    function currentWork() {
      const dock = doc.getElementById('generation-dock');
      if (!doc.body?.classList.contains('has-generation-dock') || !dock || dock.hidden
          || dock.classList.contains('is-done')
          || doc.getElementById('dock-spinner')?.classList.contains('hidden')) return '';
      const title = doc.getElementById('dock-title')?.textContent?.trim() || '';
      const step = doc.getElementById('dock-step')?.textContent?.trim() || '';
      const percent = Number(doc.getElementById('dock-progress-bar')?.parentElement
        ?.getAttribute('aria-valuenow'));
      const detail = [Number.isFinite(percent) ? `${Math.round(percent)}%` : '', step]
        .filter(Boolean).join(' · ');
      return detail ? `${title} (${detail})` : title;
    }
    const editButtons = {
      canvas: ['world-canvas-undo'],
      drawing: ['history-undo', 'history-redo'],
      terrain: ['btn-undo-edit', 'btn-redo-edit'],
    };
    function editor() {
      const focus = doc.activeElement;
      if (focus?.isContentEditable || focus?.matches?.('input, textarea, select')) return '';
      return Object.keys(editButtons).find(key => {
        const button = doc.getElementById(editButtons[key][0]);
        return button?.getClientRects?.().length && !button.closest?.('[inert]');
      }) || '';
    }
    function sync() {
      const state = appState();
      const id = state.activeWorldId || null;
      const open = id ? (state.savedWorlds || []).find(world => world.id === id) : null;
      const payload = {
        world: id ? { id: String(id), name: String(open?.name || id) } : null,
        work: currentWork(),
        recent: recentWorlds(state.savedWorlds),
        labels: menuWords(),
        menu_context: { edit: editor(), tutorial: doc.querySelector?.('[data-resume-tutorial]')?.hidden === false },
        language: doc.documentElement?.lang,
      };
      const signature = JSON.stringify(payload);
      if (signature === lastSent) return;
      lastSent = signature;
      call('sync_shell', payload);
    }

    /* --- what the menu bar asks for --------------------------------------- */
    function run(action) {
      const id = String(action || '');
      if (id === 'menu:start') return doc.getElementById('rail-start')?.click();
      if (id === 'menu:backup' || id === 'menu:export') {
        if (!appState().activeWorldId) return;
        return doc.getElementById(id === 'menu:backup' ? 'btn-dl-project-backup' : 'btn-dl-layer-zip')?.click();
      }
      const edit = /^menu:(canvas|drawing|terrain):(undo|redo)$/.exec(id);
      if (edit) {
        if (editor() !== edit[1]) return;
        return doc.getElementById(editButtons[edit[1]][Number(edit[2] === 'redo')])?.click();
      }
      if (id === 'menu:settings') return doc.getElementById('app-settings-launcher')?.click();
      if (id === 'menu:check-updates') return checkUpdates();
      if (id === 'menu:new-world') {
        return doc.querySelector('.home-start-card[data-create-choice="generate"]')?.click();
      }
      if (id === 'menu:palette') return win.AtlasCommand?.instance?.open?.();
      if (id === 'menu:open-world') {
        return Promise.resolve(win.switchTab?.('archive')).then(frame)
          .then(() => doc.getElementById('library-search')?.focus());
      }
      if (id.startsWith('menu:workspace:')) {
        const name = id.slice('menu:workspace:'.length);
        return doc.querySelector(`.workspace-btn[data-workspace="${CSS.escape(name)}"]`)?.click();
      }
      return win.AtlasCommand?.instance?.run?.(id);
    }

    /* --- page zoom --------------------------------------------------------- */
    /* Zoom In, Zoom Out and Actual Size: the View menu's on a Mac, the
       palette's View commands and Ctrl/Cmd +, − and 0 on every system. The
       shell zooms the whole page and remembers it for the next launch. */
    const zoomKey = event => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return null;
      return ZOOM_KEYS[event.key] || null;
    };
    function onZoomKey(event) {
      const step = zoomKey(event);
      if (!step) return;
      // Before a map's own + and − (the canvases do not ask for a modifier).
      event.preventDefault();
      event.stopPropagation();
      call('zoom_page', step);
    }
    /* The palette's View commands (command-features.js asks for them); the
       palette says the labels in the reader's language. */
    function commands() {
      const mod = /Mac/i.test(win.navigator?.platform || '') ? '⌘' : 'Ctrl+';
      const zoom = ZOOM_COMMANDS.map(([step, label, key]) => ({
        id: `zoom:${step}`, group: 'View', label, hint: `${mod}${key}`,
        keywords: 'zoom page bigger smaller interface scale',
        run: () => call('zoom_page', step),
      }));
      const update = updateCommand();
      if (update) zoom.push(update);
      // Only where the switch exists (graphics_settings said so).
      if (!graphics?.supported) return zoom;
      return zoom.concat({
        id: 'set:safe-graphics', group: 'Settings', label: 'Safe graphics',
        hint: graphics.next ? t('On') : t('Off'),
        keywords: 'safe graphics gpu graphics processor driver display blank black window crash troubleshooting',
        run: () => openUpdates(),
      });
    }

    /* --- project files the system opened ---------------------------------- */
    async function importOpened() {
      const answer = await call('take_opened_files');
      for (const file of answer?.ok ? answer.files || [] : []) {
        // `mapExportsDomain` is app.js's top-level const, read by name.
        if (file.kind !== 'project' || typeof mapExportsDomain === 'undefined') continue;
        await mapExportsDomain.ensure();
        await mapExportsDomain.importProjectBackup({ token: file.token, name: file.name });
      }
    }

    /* --- after the window's page process stopped (Linux) ------------------ */
    /* The shell reopened the page after its render process crashed or was
       stopped (desktop/startup_watch.py RenderCrashWatch); say so once, and
       after a second stop in a few minutes suggest safe graphics. */
    function displayStopReason(reason) {
      if (reason === 'crashed') return t('it crashed');
      if (reason === 'killed') return t('the system stopped it, often for lack of memory');
      return t('it stopped unexpectedly');
    }
    async function offerDisplayNotice() {
      const answer = await call('take_display_notice');
      const notice = answer?.ok ? answer.notice : null;
      if (!notice) return;
      const title = fill(t("The window's display stopped ({reason}) and was reopened. What you saved is safe; changes you had not saved yet may be lost."),
        { reason: displayStopReason(notice.reason) });
      const settings = notice.repeated && !notice.safe_graphics ? graphics || await readGraphics() : null;
      // Offered only when Safe graphics can still be turned on from here.
      const offer = settings?.supported && !settings.next && !settings.forced_by;
      const recovery = offer
        ? t('It stopped twice in a few minutes. If it keeps happening, turn on Safe graphics, which draws without the graphics processor.')
        : '';
      const row = win.AtlasInteractionState?.notify?.(doc, { kind: 'unavailable', title, recovery }, { duration: 0 });
      if (!row || !offer) return;
      const button = doc.createElement('button');
      button.type = 'button';
      button.dataset.i18n = 'Turn on Safe graphics';
      button.textContent = t('Turn on Safe graphics');
      button.addEventListener('click', async () => {
        button.disabled = true;
        const answer = await setSafeGraphics(true);
        row.remove();
        if (!answer?.ok) {
          notify({ kind: 'failed', title: t(answer?.error || 'CartoVox could not save this choice on this computer.') });
          return;
        }
        const done = win.AtlasInteractionState?.notify?.(doc, { kind: 'completed',
          title: 'Safe graphics is on from the next time CartoVox starts.' }, { duration: 0 });
        if (done && answer.can_restart) done.append(restartButton());
      });
      row.append(button);
    }

    /* --- after an unclean exit -------------------------------------------- */
    async function waitForLibrary() {
      for (let tries = 0; tries < 100 && !Array.isArray(appState().savedWorlds); tries += 1) {
        await new Promise(resolve => win.setTimeout(resolve, 100));
      }
    }
    async function offerRecovery() {
      const answer = await call('take_recovery');
      const recovery = answer?.ok ? answer.recovery : null;
      if (!recovery) return;
      await waitForLibrary();
      const known = (appState().savedWorlds || []).find(world => world.id === recovery.world?.id);
      const dialog = doc.createElement('dialog');
      dialog.className = 'desktop-recovery';
      dialog.id = 'desktop-recovery';
      dialog.setAttribute('aria-labelledby', 'desktop-recovery-title');
      const head = doc.createElement('header');
      const title = doc.createElement('h2');
      title.id = 'desktop-recovery-title';
      title.textContent = t('CartoVox closed unexpectedly');
      const close = doc.createElement('button');
      close.type = 'button';
      close.className = 'icon-btn';
      close.dataset.panelClose = '';
      close.setAttribute('aria-label', t('Close recovery notice'));
      close.textContent = '×';
      head.append(title, close);
      const lines = [t('The last time CartoVox was open, it closed without being quit: a crash, a forced quit or the computer turning off.')];
      if (recovery.world?.name) lines.push(fill(t('“{name}” was open.'), { name: recovery.world.name }));
      if (recovery.work) lines.push(fill(t('Still running when it closed: {work}'), { work: recovery.work }));
      const body = lines.map(line => {
        const paragraph = doc.createElement('p');
        paragraph.textContent = line;
        return paragraph;
      });
      const actions = doc.createElement('div');
      actions.className = 'btn-row';
      const button = (label, kind, handler) => {
        const control = doc.createElement('button');
        control.type = 'button';
        control.className = `btn ${kind}`;
        control.textContent = label;
        control.addEventListener('click', handler);
        actions.append(control);
        return control;
      };
      const done = () => { dialog.close(); dialog.remove(); };
      let first = null;
      if (known) {
        first = button(fill(t('Reopen {name}'), { name: known.name || known.id }), 'btn-primary', () => {
          done();
          win.loadWorldIntoStudio?.(known.id, { fresh: true });
          win.setTimeout(() => win.switchTab?.('studio'), 60);
        });
      }
      button(t('Report on Discord'), 'btn-ghost', () => call('open_feedback_page'));
      const later = button(t('Not now'), 'btn-ghost', done);
      close.addEventListener('click', done);
      dialog.addEventListener('cancel', () => win.setTimeout(() => dialog.remove(), 0));
      dialog.append(head, ...body, actions);
      doc.body.append(dialog);
      dialog.showModal?.();
      (first || later).focus();
    }

    /* --- files dropped on the window -------------------------------------- */
    const carriesFiles = event => Array.from(event.dataTransfer?.types || []).includes('Files');
    // A field or a file chooser takes a drop the way the system would.
    const ownsDrop = target => !!target?.closest?.('input, textarea, [contenteditable=""], [contenteditable="true"]');
    function showVeil(on) {
      if (on && !veil) {
        veil = doc.createElement('div');
        veil.className = 'desktop-drop-veil';
        veil.setAttribute('aria-hidden', 'true');
        const words = doc.createElement('p');
        words.textContent = t('Drop a map to import it, or a .cartovox project to open it');
        veil.append(words);
        doc.body.append(veil);
      }
      veil?.classList.toggle('is-shown', on);
    }
    function putFiles(input, files) {
      const transfer = new win.DataTransfer();
      files.forEach(file => transfer.items.add(file));
      input.files = transfer.files;
      input.dispatchEvent(new win.Event('change', { bubbles: true }));
    }
    async function importMap(files) {
      await win.switchTab?.('explorer');
      doc.dispatchEvent(new win.CustomEvent('atlas:create-choice', { detail: { choice: 'import' } }));
      // The door shows at once, or after "What is this world for?" on a
      // first visit; its chooser takes the files either way.
      for (let tries = 0; tries < 20 && !doc.getElementById('heightfield-drop')?.offsetParent; tries += 1) {
        await frame();
      }
      const input = doc.getElementById('terrain-heightfield-file');
      if (input) putFiles(input, files);
    }
    function onDragOver(event) {
      if (!carriesFiles(event)) return;
      // Someone nearer the pointer took it (a guide card, the canvas).
      if (event.defaultPrevented || ownsDrop(event.target)) { showVeil(false); return; }
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
      showVeil(true);
    }
    function onDrop(event) {
      showVeil(false);
      if (!carriesFiles(event) || event.defaultPrevented || ownsDrop(event.target)) return;
      event.preventDefault();
      const files = Array.from(event.dataTransfer.files || []);
      const kind = classify(files);
      if (kind === 'project') {
        const projects = files.filter(file => PROJECT_FILE.test(file.name));
        const input = doc.getElementById('project-backup-file');
        if (input) putFiles(input, projects.slice(0, 1));
        if (projects.length > 1) {
          notify({ kind: 'unavailable', title: 'One project at a time',
            detail: fill(t('Opening {name}; drop the others after it.'), { name: projects[0].name }) });
        }
      } else if (kind === 'map') {
        importMap(files);
      } else if (files.length) {
        notify({ kind: 'unavailable', title: 'CartoVox cannot open that file',
          recovery: 'Drop a map picture, Photoshop .psd, SVG, GeoJSON or shapefile to import it, or a .cartovox project backup to open it.' });
      }
    }

    /* --- where downloads go ------------------------------------------------ */
    /* Settings › Data & privacy › Where downloads go (desktop/downloads.py):
       asked each time, or saved straight into one chosen folder. Each save
       is announced here with the folder it went to. */
    function onSaved(event) {
      const detail = event?.detail || {};
      if (!detail.name) return;
      notify({ kind: 'completed', saveKey: `downloads:${detail.folder || ''}`,
        title: fill(t('Saved {name}'), { name: detail.name }),
        detail: fill(t('In {folder}'), { folder: detail.folder || '' }) });
    }
    function showDownloads(answer, message = '') {
      const box = doc.getElementById('settings-downloads');
      if (!box || !answer || !('mode' in answer)) return;
      box.hidden = false;
      for (const radio of box.querySelectorAll('input[name="settings-downloads-mode"]')) {
        radio.checked = radio.value === answer.mode;
      }
      const row = doc.getElementById('settings-downloads-folder-row');
      if (row) row.hidden = !answer.folder;
      const folder = doc.getElementById('settings-downloads-folder');
      if (folder) folder.textContent = answer.folder || '';
      const status = doc.getElementById('settings-downloads-status');
      if (status) {
        status.textContent = message || (answer.folder && !answer.folder_exists
          ? t('That folder is not there now; CartoVox asks where to save until it is.') : '');
      }
    }
    async function onDownloadsInput(event) {
      const radio = event.target?.closest?.('input[name="settings-downloads-mode"]');
      if (!radio?.checked) return;
      let answer = await call('set_download_mode', radio.value);
      // Saving into a folder starts by choosing it.
      if (answer?.needs_folder) answer = await call('choose_download_folder');
      showDownloads(answer, answer?.ok || answer?.cancelled ? '' : t(answer?.error || ''));
    }
    async function onDownloadsClick(event) {
      if (!event.target?.closest?.('#btn-settings-downloads-choose')) return;
      const answer = await call('choose_download_folder');
      showDownloads(answer, answer?.ok || answer?.cancelled ? '' : t(answer?.error || ''));
    }
    async function mountDownloads() {
      const box = doc.getElementById('settings-downloads');
      if (!box || box.dataset.bound) return;
      const answer = await call('download_settings');
      if (!answer?.ok) return;
      box.dataset.bound = 'true';
      box.addEventListener('change', onDownloadsInput);
      box.addEventListener('click', onDownloadsClick);
      showDownloads(answer);
    }

    /* --- safe graphics -------------------------------------------------- */
    /* Settings › Updates & support › Safe graphics (desktop/startup_watch.py):
       the window starts without the graphics processor, from the next
       launch on. Windows and Linux only: a Mac's window has no such switch,
       so the field stays hidden there. A launch option or the environment
       variable that decides it shows it as it is, and fixed. */
    let graphics = null;
    async function readGraphics() {
      const answer = await call('graphics_settings');
      if (answer?.ok) graphics = answer;
      return answer?.ok ? answer : null;
    }
    async function setSafeGraphics(on) {
      const answer = await call('set_safe_graphics', on);
      if (answer && 'supported' in answer) graphics = answer;
      showGraphics();
      return answer;
    }
    function restartButton() {
      const button = doc.createElement('button');
      button.type = 'button';
      button.dataset.i18n = 'Restart now';
      button.textContent = t('Restart now');
      // The close asks about running builds and unsaved work first, and a
      // second press while it asks changes nothing.
      button.addEventListener('click', () => call('restart_app'));
      return button;
    }
    function graphicsStatus(state) {
      if (state.forced_by === 'flag') {
        return state.next
          ? fill(t('On because CartoVox was started with {option}.'), { option: '--safe-graphics' })
          : fill(t('Off because CartoVox was started with {option}.'), { option: '--normal-graphics' });
      }
      if (state.forced_by === 'env') {
        return fill(t('Set by {name} on this computer.'), { name: 'CARTOVOX_SAFE_GRAPHICS' });
      }
      if (state.automatic && state.next && state.safe) {
        return t('On automatically: on an NVIDIA graphics card through XWayland, the window can stay blank without it.');
      }
      if (state.next === state.safe) return state.safe ? t('On now.') : '';
      return state.next ? t('Turns on the next time CartoVox starts.')
        : t('Turns off the next time CartoVox starts.');
    }
    function showGraphics(message = '') {
      const box = doc.getElementById('settings-safe-graphics');
      const state = graphics;
      if (!box || !state?.supported) return;
      box.hidden = false;
      const toggle = doc.getElementById('settings-safe-graphics-on');
      if (toggle) {
        toggle.checked = !!state.next;
        toggle.disabled = !!state.forced_by;
      }
      const restart = doc.getElementById('btn-settings-safe-graphics-restart');
      if (restart) restart.hidden = !(state.can_restart && !state.forced_by && state.next !== state.safe);
      const status = doc.getElementById('settings-safe-graphics-status');
      if (status) status.textContent = message || graphicsStatus(state);
    }
    async function onGraphicsInput(event) {
      if (event.target?.id !== 'settings-safe-graphics-on') return;
      const answer = await setSafeGraphics(event.target.checked);
      if (!answer?.ok) showGraphics(t(answer?.error || 'CartoVox could not save this choice on this computer.'));
    }
    function onGraphicsClick(event) {
      if (event.target?.closest?.('#btn-settings-safe-graphics-restart')) call('restart_app');
    }
    async function mountGraphics() {
      const box = doc.getElementById('settings-safe-graphics');
      if (!box || box.dataset.bound) return;
      if (!(graphics || await readGraphics())) return;
      box.dataset.bound = 'true';
      box.addEventListener('change', onGraphicsInput);
      box.addEventListener('click', onGraphicsClick);
      showGraphics();
    }

    /* --- signed application updates ------------------------------------- */
    /* One update state, read from the bridge and given to every surface as
       a `cartovox:update-state` event on the document: Settings › Updates &
       support, the title screen's update line, the dots on every way into
       Settings and the palette's command. A browser, or an app that cannot
       update itself (a source checkout), never has one, so none of them
       shows. */
    const updateBox = () => doc.getElementById('desktop-updates');
    const updateTitle = version => fill(t('CartoVox {version} is available.'), { version });
    const titleShown = () => doc.documentElement?.getAttribute?.('data-title-screen') === 'shown';
    // Versions the author said Later to: no more notices about them this
    // session, though the dots stay.
    const quiet = new Set();
    let readyVersion = null;
    let readyNotice = null;
    let skipNotice = null;
    let installSkipped = false;
    let titleLine = null;
    const dots = new Map();

    function updateWords(state) {
      const message = state.message;
      if (message) return fill(t(message.key), message.values || {});
      const percent = state.size ? Math.floor(100 * state.received / state.size) : 0;
      return ({
        checking: t('Checking for updates…'),
        current: t('CartoVox is up to date.'),
        waiting: t('CartoVox will wait for your current work to finish.'),
        downloading: fill(t('Downloading update… {percent}%'), { percent }),
        ready: t('The verified update is ready.'),
        saving: t('Saving your work before restarting…'),
        closing: t('Restarting CartoVox…'),
        offer: state.can_download ? '' : t('Install this update from the release page.'),
      })[state.phase] || '';
    }

    function renderUpdates() {
      const state = updateState;
      const box = updateBox();
      const help = doc.getElementById('help-check-updates');
      if (help) help.hidden = !state?.available;
      if (!box || !state?.available) return;
      box.hidden = false;
      const discord = doc.getElementById('desktop-updates-discord');
      discord?.classList.add('hidden');
      const status = box.querySelector('#desktop-updates-status');
      const downloading = state.phase === 'downloading';
      const waiting = state.phase === 'waiting';
      const ready = state.phase === 'ready';
      const offer = state.version && ['offer', 'error'].includes(state.phase);
      const busy = ['waiting', 'checking', 'downloading', 'saving', 'closing'].includes(state.phase);
      const checked = state.checked_at ? fill(t('Last checked {time}'), {
        time: new Date(state.checked_at * 1000).toLocaleString(doc.documentElement?.lang || undefined),
      }) : t('No checks yet');
      const words = [state.version ? updateTitle(state.version) : '', updateWords(state), checked].filter(Boolean).join(' ');
      if (status.textContent !== words) status.textContent = words;
      box.querySelector('#desktop-updates-automatic').checked = state.automatic;
      const progress = box.querySelector('#desktop-updates-progress');
      progress.hidden = !downloading;
      progress.max = state.size || 1;
      progress.value = state.received;
      // A skipped version stays findable: said here, with Install it
      // anyway and Stop skipping, until something newer comes.
      const skipped = !!state.skipped && !updatePending(state);
      const skippedRow = box.querySelector('#desktop-updates-skipped');
      if (skippedRow) skippedRow.hidden = !skipped;
      const skippedLine = box.querySelector('#desktop-updates-skipped-line');
      if (skippedLine) {
        skippedLine.textContent = skipped ? fill(t('You skipped CartoVox {version}.'), { version: state.skipped }) : '';
      }
      const later = (offer || ready) && !quiet.has(state.version);
      const visible = { check: true, download: offer && state.can_download,
        restart: ready && state.can_restart, reveal: ready && !state.can_restart,
        notes: offer || ready, cancel: waiting, later, skip: offer || ready,
        'install-skipped': skipped && !busy, unskip: skipped && !busy };
      box.querySelectorAll('[data-update-action]').forEach(control => {
        control.hidden = !visible[control.dataset.updateAction];
        control.dataset.tip = updateTip(control.dataset.updateAction, state);
        if (control.dataset.updateAction === 'check') control.disabled = busy;
        if (control.dataset.updateAction === 'download') {
          const retry = state.phase === 'error';
          const key = retry ? 'Try again' : state.can_restart ? 'Update and restart' : 'Download';
          control.classList.toggle('btn-primary', !retry);
          control.classList.toggle('btn-ghost', retry);
          control.dataset.i18n = key;
          control.textContent = t(key);
        }
      });
    }

    /* The title screen's line, by the What's new chip: which version, the
       one thing to do about it, and its notes. It is the notice while the
       title screen shows, so no toast is stacked on it. */
    function titleUpdate() {
      if (titleLine) return titleLine;
      const foot = doc.querySelector('#title-screen .title-foot');
      if (!foot) return null;
      const box = doc.createElement('div');
      box.className = 'title-update';
      box.id = 'title-update';
      box.hidden = true;
      const mark = doc.createElement('span');
      mark.className = 'title-update-mark';
      mark.setAttribute('aria-hidden', 'true');
      const line = doc.createElement('p');
      line.className = 'title-update-line';
      line.setAttribute('role', 'status');
      const detail = doc.createElement('span');
      detail.className = 'title-update-detail';
      const primary = doc.createElement('button');
      primary.type = 'button';
      primary.className = 'title-chip title-update-go';
      primary.addEventListener('click', () => act(primary.dataset.updateAction));
      const notes = doc.createElement('button');
      notes.type = 'button';
      notes.className = 'title-chip title-update-notes';
      notes.addEventListener('click', () => act('notes'));
      box.append(mark, line, detail, primary, notes);
      foot.prepend(box);
      titleLine = { box, line, detail, primary, notes };
      return titleLine;
    }
    function paintTitle() {
      const state = updateState;
      const pending = updatePending(state);
      const pill = pending ? titleUpdate() : titleLine;
      if (!pill) return;
      pill.box.hidden = !pending;
      if (!pending) return;
      const line = updateTitle(state.version);
      if (pill.line.textContent !== line) pill.line.textContent = line;
      // An offer says itself in the line and its button.
      const words = state.phase === 'offer' && !state.message ? '' : updateWords(state);
      if (pill.detail.textContent !== words) pill.detail.textContent = words;
      pill.detail.hidden = !words;
      // The download's percentage is shown, not read out at every step.
      pill.detail.setAttribute('aria-live', state.phase === 'downloading' ? 'off' : 'polite');
      const step = updateStep(state);
      pill.primary.hidden = !step;
      if (step) {
        pill.primary.dataset.updateAction = step.action;
        pill.primary.dataset.tip = updateTip(step.action, state);
        pill.primary.textContent = t(step.key);
      }
      // Without a download the release page is the button already.
      pill.notes.dataset.tip = UPDATE_TIPS.notes;
      pill.notes.hidden = step?.action === 'notes';
      pill.notes.textContent = fill(t('What’s new in {version}'), { version: state.version });
    }

    /* A dot on every way into Settings, and on its Updates & support
       section, while an update is on offer or ready. */
    const DOT_PLACES = Object.freeze([
      { selector: '#app-settings-launcher', label: ['App settings', 'App settings — update available'] },
      { selector: '#title-screen [data-title-action="settings"] .title-item-label' },
      { selector: '#app-settings [data-settings-section="updates"]' },
    ]);
    const DOT_ENTRIES = '#app-settings-launcher, #title-screen [data-title-action="settings"]';
    function paintDots() {
      const on = updatePending(updateState);
      for (const place of DOT_PLACES) {
        const entry = doc.querySelector(place.selector);
        let dot = entry ? dots.get(entry) : null;
        if (!entry || (!on && !dot)) continue;
        if (!dot) {
          // An <i>, not a span: the rail hides a narrow launcher's spans.
          dot = doc.createElement('i');
          dot.className = 'update-dot';
          const words = doc.createElement('span');
          words.className = 'sr-only';
          dot.append(words);
          dots.set(entry, dot);
          entry.append(dot);
        }
        dot.hidden = !on;
        dot.firstChild.textContent = t('Update available');
        entry.classList.toggle('has-update-dot', on);
        if (place.label) entry.setAttribute('aria-label', t(place.label[on ? 1 : 0]));
      }
    }
    /* Opened from a dotted way in, Settings opens on the update itself. */
    function onSettingsEntry(event) {
      if (!updatePending(updateState)) return;
      const entry = event.target?.closest?.(DOT_ENTRIES);
      const surface = doc.getElementById('app-settings-host')?.settingsSurface;
      // A click that closes Settings stays a close.
      if (!entry || !surface || surface.isOpen?.()) return;
      win.setTimeout(() => showUpdates(entry), 0);
    }

    function publish() {
      const state = updateState;
      const detail = { ...state, pending: updatePending(state), later: quiet.has(state?.version) };
      if (win.CustomEvent) doc.dispatchEvent?.(new win.CustomEvent('cartovox:update-state', { detail }));
    }
    function onUpdateState() {
      renderUpdates();
      paintTitle();
      paintDots();
    }

    function showUpdateNotice(state) {
      if (state.phase !== 'offer' || state.manual || state.version === announcedVersion) return;
      announcedVersion = state.version;
      // The title screen's own line says it there.
      if (quiet.has(state.version) || titleShown()) return;
      updateNotice = win.AtlasInteractionState?.notify?.(doc, {
        kind: 'completed', title: updateTitle(state.version),
      }, { duration: 0 });
      if (!updateNotice) return;
      const button = doc.createElement('button');
      button.type = 'button';
      button.dataset.tip = 'Open the update details and installation options.';
      button.dataset.i18n = 'View update';
      button.textContent = t('View update');
      button.addEventListener('click', () => {
        showUpdates(button);
        updateNotice?.remove();
      });
      updateNotice.append(button);
    }

    /* Once per version, when a download is ready and nothing is about to
       restart for it. */
    function showReadyNotice(state) {
      if (state.phase !== 'ready' || !state.can_restart || state.version === readyVersion) return;
      readyVersion = state.version;
      if (quiet.has(state.version) || titleShown()) return;
      readyNotice = win.AtlasInteractionState?.notify?.(doc, {
        kind: 'completed', title: fill(t('CartoVox {version} is downloaded and ready.'), { version: state.version }),
      }, { duration: 0 });
      if (!readyNotice) return;
      const button = doc.createElement('button');
      button.type = 'button';
      button.dataset.tip = UPDATE_TIPS.restart;
      button.dataset.i18n = 'Restart to update';
      button.textContent = t('Restart to update');
      button.addEventListener('click', () => {
        readyNotice?.remove();
        act('restart');
      });
      readyNotice.append(button);
    }

    /* Skip is never final: say where the version still is, with Undo. */
    function showSkipNotice(version) {
      skipNotice?.remove();
      skipNotice = win.AtlasInteractionState?.notify?.(doc, {
        kind: 'completed',
        title: fill(t('Skipped CartoVox {version}. You can still install it from Settings › Updates.'), { version }),
      });
      if (!skipNotice) return;
      const button = doc.createElement('button');
      button.type = 'button';
      button.dataset.tip = UPDATE_TIPS.unskip;
      button.dataset.i18n = 'Undo';
      button.textContent = t('Undo');
      button.addEventListener('click', () => {
        skipNotice?.remove();
        act('unskip');
      });
      skipNotice.append(button);
    }

    async function readUpdates(action, value) {
      win.clearTimeout(updateTimer);
      const sequence = ++updateSequence;
      const state = action ? await call('update_action', action, value) : await call('update_status');
      if (sequence !== updateSequence || !state?.available) return;
      updateState = state;
      publish();
      if (state.phase !== 'offer') updateNotice?.remove();
      if (state.phase !== 'ready') readyNotice?.remove();
      showUpdateNotice(state);
      if (restartAfterDownload && state.phase === 'ready') {
        restartAfterDownload = false;
        await readUpdates('restart');
        return;
      }
      showReadyNotice(state);
      if (['idle', 'offer', 'error'].includes(state.phase)) restartAfterDownload = false;
      // Install it anyway: the skipped version is on offer again, so take
      // its one next step (the release page where there is no download).
      if (installSkipped && !['checking', 'waiting', 'downloading', 'saving', 'closing'].includes(state.phase)) {
        installSkipped = false;
        const step = state.phase === 'offer' ? updateStep(state) : null;
        if (step) await act(step.action);
        return;
      }
      if (['checking', 'waiting', 'downloading', 'saving', 'closing'].includes(state.phase)) {
        updateTimer = win.setTimeout(readUpdates, 650);
      }
    }

    /* Every update button runs through here: Settings', the title line's,
       the notices' and the palette's. */
    async function act(action) {
      const version = updateState?.version;
      if (action === 'later') {
        // Kept on offer, and dotted, only quieter.
        quiet.add(version);
        updateNotice?.remove();
        readyNotice?.remove();
        publish();
        return;
      }
      if (action === 'install-skipped') {
        installSkipped = true;
        await readUpdates('unskip');
        return;
      }
      if (action === 'download') restartAfterDownload = !!updateState?.can_restart;
      if (action !== 'notes') {
        updateNotice?.remove();
        readyNotice?.remove();
      }
      if (action === 'unskip') skipNotice?.remove();
      await readUpdates(action);
      if (action === 'skip' && version && updateState?.skipped === version) showSkipNotice(version);
    }

    function openUpdates(source) {
      return doc.getElementById('app-settings-host')?.settingsSurface?.open('updates', source);
    }

    /* Settings on Updates & support, with the update's own next step (or
       Check for updates) focused and in view. */
    async function showUpdates(source) {
      await openUpdates(source);
      const box = updateBox();
      if (!box || box.hidden) return;
      box.scrollIntoView?.({ block: 'nearest' });
      const controls = Array.from(box.querySelectorAll('[data-update-action]'))
        .filter(control => !control.hidden && !control.disabled);
      const next = controls.find(control => control.dataset.updateAction !== 'check') || controls[0];
      next?.focus?.({ preventScroll: true });
    }

    async function checkUpdates(source) {
      if (doc.body?.classList.contains('campaign-player-presenting')) return;
      await openUpdates(source);
      if (updateState?.available) await readUpdates('check');
    }

    /* The palette's update command, while there is one to install: the
       offered version, or a skipped one. */
    const UPDATE_WORDS = 'update upgrade new version release download install restart';
    function updateCommand() {
      const state = updateState;
      if (updatePending(state)) {
        const step = updateStep(state);
        const restart = step?.action === 'restart';
        const key = restart ? 'Restart to update' : 'Update CartoVox to {version}';
        return {
          id: 'update:install', group: 'Settings', label: fill(t(key), { version: state.version }),
          aliases: [fill(key, { version: state.version })], hint: 'Update available', tip: step ? updateTip(step.action, state) : 'Open the update details and installation options.', keywords: UPDATE_WORDS,
          run: async () => {
            if (step) await act(step.action);
            if (!restart) await showUpdates();
          },
        };
      }
      if (!state?.available || !state.skipped) return null;
      const key = 'Install skipped update {version}';
      return {
        id: 'update:install-skipped', group: 'Settings', label: fill(t(key), { version: state.skipped }),
        aliases: [fill(key, { version: state.skipped })], hint: 'Updates & support', tip: UPDATE_TIPS['install-skipped'], keywords: UPDATE_WORDS,
        run: async () => {
          await act('install-skipped');
          await showUpdates();
        },
      };
    }

    function mountUpdates() {
      const box = updateBox();
      if (!box || box.dataset.bound) return;
      box.dataset.bound = 'true';
      box.addEventListener('change', event => {
        if (event.target.id === 'desktop-updates-automatic') readUpdates('automatic', event.target.checked);
      });
      box.addEventListener('click', event => {
        const action = event.target.closest('[data-update-action]')?.dataset.updateAction;
        if (action) act(action);
      });
      onUpdateState();
    }

    function onHelpUpdate(event) {
      const source = event.target?.closest?.('#help-check-updates');
      if (source) checkUpdates(source);
    }

    /* --- licence acceptance --------------------------------------------- */
    function acceptedOn(stamp) {
      const when = new Date(String(stamp || ''));
      if (Number.isNaN(when.getTime())) return String(stamp || '');
      try {
        return new Intl.DateTimeFormat(win.AtlasInterfaceLanguage?.language?.() || undefined,
          { dateStyle: 'long' }).format(when);
      } catch (_error) {
        return when.toDateString();
      }
    }
    async function mountLicenceAcceptance() {
      const line = doc.getElementById('legal-acceptance');
      if (!line || line.dataset.bound) return;
      const answer = await call('licence_acceptance');
      if (!answer?.ok) return;
      line.dataset.bound = 'true';
      line.hidden = !answer.accepted;
      if (!answer.accepted) return;
      line.textContent = answer.accepted_in_setup
        ? fill(t('Accepted in Windows Setup · EULA {version}'), { version: answer.eula_version })
        : fill(t('Accepted on {date} · EULA {version}'), {
          date: acceptedOn(answer.accepted_utc), version: answer.eula_version });
    }
    function mountSettings() {
      mountDownloads();
      mountGraphics();
      mountLicenceAcceptance();
      mountUpdates();
    }

    async function start() {
      win.addEventListener('cartovox:download-saved', onSaved);
      win.addEventListener('atlas:settings-mounted', mountSettings);
      win.addEventListener('cartovox:graphics-changed', event => {
        if (!event.detail?.ok) return;
        graphics = event.detail;
        showGraphics();
      });
      win.addEventListener('atlas:interface-language-changed', onUpdateState);
      doc.addEventListener('click', onHelpUpdate);
      doc.addEventListener('click', onSettingsEntry, true);
      doc.addEventListener('cartovox:update-state', onUpdateState);
      // Before Settings first opens, for the palette's Safe graphics.
      await readGraphics();
      mountSettings();
      readUpdates();
      const answer = await call('menu_labels');
      english = answer?.ok && answer.menu ? answer.labels || [] : [];
      win.addEventListener('dragover', onDragOver);
      win.addEventListener('drop', onDrop);
      win.addEventListener('dragleave', event => { if (!event.relatedTarget) showVeil(false); });
      win.addEventListener('cartovox:desktop-open', importOpened);
      win.addEventListener('keydown', onZoomKey, true);
      call('zoom_page', 'restore');
      sync();
      if (english.length) doc.addEventListener?.('focusin', sync);
      syncTimer = win.setInterval(sync, SYNC_MS);
      await importOpened();
      await offerDisplayNotice();
      await offerRecovery();
    }
    function dispose() {
      doc.removeEventListener?.('focusin', sync);
      win.removeEventListener('cartovox:download-saved', onSaved);
      win.removeEventListener('atlas:settings-mounted', mountSettings);
      win.removeEventListener('atlas:interface-language-changed', onUpdateState);
      doc.removeEventListener('click', onHelpUpdate);
      doc.removeEventListener('click', onSettingsEntry, true);
      doc.removeEventListener('cartovox:update-state', onUpdateState);
      win.clearTimeout(updateTimer);
      ++updateSequence;
      updateNotice?.remove();
      readyNotice?.remove();
      skipNotice?.remove();
      win.clearInterval(syncTimer);
      win.removeEventListener('dragover', onDragOver);
      win.removeEventListener('drop', onDrop);
      win.removeEventListener('cartovox:desktop-open', importOpened);
      win.removeEventListener('keydown', onZoomKey, true);
      veil?.remove();
    }

    return Object.freeze({ start, dispose, run, sync, commands });
  }

  let instance = null;
  /* desktop-integration.js starts it once the bridge is there. */
  function start(context) {
    if (instance) return instance;
    instance = create(context);
    instance.start();
    return instance;
  }
  const run = action => instance?.run(action);
  const commands = () => instance?.commands() || [];

  return { create, start, run, commands, classify, recentWorlds, updatePending, updateStep, MENU_KEY };
}));
