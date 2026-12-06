/* How much of CartoVox to show at once.

   The app offers forty-five maps, nineteen instruments on the map dock and
   sixteen Compendium sections. For someone studying a planet that is the point.
   For the tester who wrote "I am VERY overwhelmed and don't know how to use
   most stuff", and then "my world is not actually a planet and so I don't
   need all the bells and whistles offered, so being able to turn them off
   might be useful", it is a wall.

   So there are two depths. `everything` is what CartoVox has always been and
   stays the default. `essentials` hides the specialist surfaces: the
   analytical maps, the laboratory instruments, the planetary panels, the
   Compendium sections about provenance and canon procedure.

   Three things this deliberately is not:

   * It does not change a single thing about how a world is simulated, what
     is written to disk, or what a saved world contains. The same seed makes
     the same world at either depth -- the maps are all still generated, and
     still there when you ask for them.
   * It does not remove anything. Every place that hides something keeps a
     "More" entry at its end -- More tools, More maps, More sections -- that
     says how many it is holding and shows them there, because a feature you
     cannot find is worse than one you were never shown.
   * It is not a beginner mode that graduates you. It is a preference, and a
     reader who wants relief, biomes and realms and nothing else is entitled
     to that permanently. A "More" entry shows what it holds in that one
     place for this session; it never moves the author to Everything. Only
     the author changes the depth, in Layout or App settings, where it is
     called "Tools shown".

   Three things are named apart so none is mistaken for another: Tools shown
   (this file: Essentials or Everything), Panel arrangement (layout-presets.js:
   which panels are hidden or prominent), and Build output (Create's purpose
   question: what a build produces). */
(function attachAtlasSurfaceDepth(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSurfaceDepth = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function surfaceDepthModule() {
    'use strict';

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const SURFACES = Object.freeze(['everything', 'essentials']);
    const DEFAULT_SURFACE = 'everything';

    /* What Essentials holds back comes from the one list of every surface
       (surface-registry.js), so a tool, panel or section is marked there
       once and the Customise page reads the same mark.

       The maps a world is actually read from: what the land looks like, what
       grows on it, who lives there and how you get about. Everything else in
       the catalogue answers a question a reader has to know to ask -- crust
       history, moisture provenance, maritime accessibility -- and answering
       it unprompted, forty-five tiles at a time, is the overwhelm itself.

       The instruments that read the map you are looking at stay; the
       laboratories that interrogate the planet behind it (climate explainer
       and lab, weather year, plates, erosion, coast, Planet Advisor,
       cataclysms) wait until they are asked for.

       The Planet card and its toggle go together, the most literal answer
       to "my world is not actually a planet": no dead control is left
       pointing at a hidden panel.

       Compendium sections about how CartoVox arrived at the world rather
       than about the world -- the questions it raises, your canon, the naming
       studio's queue, trade, the physical dossier, importing lore -- are the
       machinery showing its working; what an author writes with stays. */
    const registry = globalThis.AtlasSurfaceRegistry
      || (typeof require === 'function' ? require('./surface-registry.js') : null);
    const customise = globalThis.AtlasSurfaceCustomise
      || (typeof require === 'function' ? require('./surface-customise.js') : null);
    let instance = null;
    const CORE_MAP_VIEWS = registry.ESSENTIAL_MAPS;
    const ADVANCED_TOOLS = Object.freeze(registry.heldBack('tool').map(entry => entry.element));
    const ADVANCED_PANELS = Object.freeze(registry.heldBack('panel')
      .flatMap(entry => [entry.element, entry.toggle].filter(Boolean)));
    const ADVANCED_CODEX_VIEWS = Object.freeze(registry.heldBack('codex').map(entry => entry.key));

    /* Where Essentials holds things back, and what each place's "More"
       entry is called. The entry is the last thing in its place, always in
       the same position, and present for as long as the place is holding
       something. `maps` is the map library, which filters its own list
       (map-catalog.js) and draws its own entry; the other three are marked
       here. The planet card follows its toggle in the View menu. */
    const SCOPES = Object.freeze({
      tools: Object.freeze({ more: 'More tools', fewer: 'Fewer tools',
                             items: ADVANCED_TOOLS }),
      view: Object.freeze({ more: 'More view controls', fewer: 'Fewer view controls',
                            items: Object.freeze(registry.heldBack('panel').map(entry => entry.toggle).filter(Boolean)),
                            follows: Object.freeze(registry.heldBack('panel').map(entry => entry.element)) }),
      codex: Object.freeze({ more: 'More sections', fewer: 'Fewer sections',
                             items: ADVANCED_CODEX_VIEWS }),
      maps: Object.freeze({ more: 'More maps', fewer: 'Fewer maps',
                            items: Object.freeze([]) }),
    });
    const SCOPE_ORDER = Object.freeze(['tools', 'view', 'codex', 'maps']);

    /** The words on a place's "More" entry: what it holds and how many, or
        how to put them back. */
    function moreLabel(scope, count, open) {
      const words = SCOPES[scope] || SCOPES.tools;
      return open ? words.fewer : `${words.more} · ${Number(count) || 0}`;
    }

    function normalize(value) {
      return SURFACES.includes(String(value)) ? String(value) : DEFAULT_SURFACE;
    }

    function isEssentials(value) {
      return normalize(value) === 'essentials';
    }

    /** The map views to show at a given depth, in catalogue order. */
    function visibleViews(views, surface) {
      const rows = views || [];
      if (!isEssentials(surface)) return rows.slice();
      const core = new Set(CORE_MAP_VIEWS);
      return rows.filter(view => core.has(String(view?.id)));
    }

    /** How many a depth is holding back, so the app can say so rather than
        quietly having fewer maps than the reader remembers. */
    function hiddenCount(views, surface) {
      return (views || []).length - visibleViews(views, surface).length;
    }

    /** Whether one thing is hidden at a given depth. */
    function hides(kind, id, surface) {
      if (!isEssentials(surface)) return false;
      if (kind === 'map') return !CORE_MAP_VIEWS.includes(String(id));
      if (kind === 'tool') return ADVANCED_TOOLS.includes(String(id));
      if (kind === 'codex') return ADVANCED_CODEX_VIEWS.includes(String(id));
      if (kind === 'panel') return ADVANCED_PANELS.includes(String(id));
      return false;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || globalThis;
      /* Resolved on use, not captured: the preferences store installs
         itself after this module is created, so holding the value here meant
         a depth the author had chosen was read as absent on every reload. */
      const preferences = () => (typeof context.preferences === 'function'
        ? context.preferences() : context.preferences) || null;
      const listeners = [];
      let surface = DEFAULT_SURFACE;
      let profile = customise.normalise();
      const shownEntries = new Set();
      /* Places whose held-back things the author asked to see, this
         session. Never written anywhere: showing them is not a change of
         depth. */
      const revealed = new Set();

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push({ target, type, handler });
      }

      function current() {
        return surface;
      }

      function codexItem(view) {
        return doc.querySelector?.(`.codex-nav-link[data-view="${view}"]`)
          ?.closest?.('li') || null;
      }

      function scopeFor(row) {
        if (row.kind === 'tool') return 'tools';
        if (row.kind === 'codex') return 'codex';
        if (row.kind === 'map') return 'maps';
        if (row.kind === 'panel' && row.toggle) return 'view';
        return null;
      }

      function entryElements(row) {
        if (row.kind === 'codex') return [codexItem(row.key)].filter(Boolean);
        if (row.kind === 'setting') {
          return [doc.querySelector?.(`[data-settings-section="${row.key}"]`)].filter(Boolean);
        }
        if (row.kind === 'view') {
          return [...doc.querySelectorAll?.(`.tab-btn[data-tab="${row.key}"]`) || []];
        }
        return [row.element, row.toggle].filter(Boolean).map(id => doc.getElementById?.(id)).filter(Boolean);
      }

      function hidesEntry(id) {
        return customise.hidden(customise.entry(id), surface, profile);
      }

      function scopeElements(scope) {
        return registry.ENTRIES.filter(row => scopeFor(row) === scope && hidesEntry(row.id))
          .flatMap(row => row.toggle ? [doc.getElementById?.(row.toggle)].filter(Boolean) : entryElements(row));
      }

      function paintProfile() {
        for (const row of registry.ENTRIES) {
          if (!customise.canHide(row)) continue;
          const scope = scopeFor(row);
          const explicit = profile.visibility[row.id];
          const show = shownEntries.has(row.id) || revealed.has(scope) || explicit === true;
          for (const element of entryElements(row)) {
            const set = (name, value) => {
              if (value && !element.hasAttribute?.(name)) element.setAttribute?.(name, '');
              else if (!value && element.hasAttribute?.(name)) element.removeAttribute?.(name);
            };
            set('data-profile-hidden', explicit === false && !show);
            set('data-profile-shown', show && row.essentials === false);
          }
        }
        paintPins();
      }

      function paintPins() {
        const panel = doc.getElementById?.('workspace-pins');
        if (!panel) return;
        const current = doc.body?.dataset.activeWorkspace;
        const list = panel.querySelector('.workspace-pins-list');
        const maps = typeof state !== 'undefined' ? state.mapCatalog : [];
        const mapNames = new Map(customise.mapRows(maps).map(row => [row.id, row.label]));
        const rows = profile.pins.map(customise.entry).filter(row =>
          customise.workspaceOf(row) === current && (row.kind !== 'map' || mapNames.has(row.id)));
        const buttons = rows.map(row => {
          const button = doc.createElement('button');
          button.type = 'button';
          button.className = 'btn btn-ghost btn-sm';
          button.dataset.profilePin = row.id;
          button.textContent = t(row.label || mapNames.get(row.id));
          return button;
        });
        if (buttons.map(button => button.outerHTML).join('') !== list.innerHTML) list.replaceChildren(...buttons);
        panel.hidden = !rows.length;
      }

      function revealEntry(id, open = true) {
        if (!customise.entry(id) || open === shownEntries.has(id)) return;
        if (open) shownEntries.add(id);
        else shownEntries.delete(id);
        paint();
      }

      async function openEntry(id, run = false) {
        const row = customise.entry(id);
        if (!row) return;
        revealEntry(id);
        if (row.kind === 'setting') {
          await doc.getElementById('app-settings-host')?.settingsSurface?.open(row.key);
          paintProfile();
          return;
        }
        let view = row;
        while (view && view.kind !== 'view') view = registry.get(view.parent);
        if (view && !doc.getElementById(`tab-${view.key}`)?.classList.contains('active')) {
          await context.switchTab?.(view.key);
        }
        if (row.kind === 'view') return;
        if (row.kind === 'map') { context.selectMapView?.(row.key); return; }
        // The event that invoked the command may also dismiss open menus.
        // Reveal the containing popover on the next paint.
        await new Promise(resolve => win.requestAnimationFrame(resolve));
        if (row.kind === 'codex') {
          if (run) doc.querySelector?.(`.codex-nav-link[data-view="${row.key}"]`)?.click();
          return;
        }
        if (row.kind === 'export' && doc.getElementById('export-dropdown-menu')?.classList.contains('hidden')) {
          doc.getElementById('btn-export-dropdown')?.click();
        }
        const target = doc.getElementById(row.toggle || row.element);
        if (!target) return;
        win.AtlasCreateWorkspaceController?.revealStageOf?.(target);
        for (let node = target.parentElement; node; node = node.parentElement) {
          if (node.tagName === 'DETAILS') node.open = true;
        }
        if (run && target.matches('button, a')) target.click();
        else {
          target.scrollIntoView({ block: 'nearest' });
          target.focus({ preventScroll: true });
        }
      }

      function onPin(event) {
        const button = event.target.closest?.('[data-profile-pin]');
        if (!button) return;
        button.closest('details').open = false;
        openEntry(button.dataset.profilePin, true);
      }

      /* The "More" entry of one place: created at the end of the place the
         first marked item sits in, moved back to the end if something was
         appended after it, removed when the place holds nothing back. */
      function syncMore(scope) {
        const items = scopeElements(scope);
        /* The Compendium's sections sit in five groups, and the ones held
           back are spread across them; their entry ends the whole list of
           sections rather than whichever group the first one is in. */
        const host = (scope === 'codex' && items.length
          && doc.getElementById?.('codex-category-list'))
          || items[0]?.parentElement || null;
        const existing = doc.querySelector?.(`[data-depth-more="${scope}"]`) || null;
        const holder = existing?.closest?.('.surface-more-item') || existing;
        if (!host || !items.length) {
          holder?.remove?.();
          return;
        }
        let button = existing;
        let wrapper = holder;
        if (!button) {
          button = doc.createElement('button');
          button.type = 'button';
          button.className = 'surface-more';
          button.setAttribute('data-depth-more', scope);
          button.title = t('Show these items for this session.');
          wrapper = button;
          if (host.tagName === 'UL' || host.tagName === 'OL') {
            wrapper = doc.createElement('li');
            wrapper.className = 'surface-more-item';
            wrapper.appendChild(button);
          }
        }
        if (host.lastElementChild !== wrapper) host.appendChild(wrapper);
        const open = revealed.has(scope);
        const words = open ? t(SCOPES[scope].fewer)
          : `${t(SCOPES[scope].more)} · ${items.length}`;
        button.textContent = words;
        // The dock names every button it adopts by its text once; keep the
        // name in step with the words, or "Fewer tools" is read as "More".
        button.setAttribute('aria-label', words);
        button.setAttribute('aria-expanded', String(open));
      }

      /* One attribute on the root, so the CSS that hides a marked control is
         a single rule and nothing has to be re-rendered to change depth. A
         second names the places whose held-back things are being shown. */
      function paint() {
        const app = doc.getElementById?.('app') || doc.body;
        if (app) {
          app.dataset.surface = surface;
          const open = SCOPE_ORDER.filter(scope => revealed.has(scope)).join(' ');
          if (open) app.dataset.depthOpen = open;
          else delete app.dataset.depthOpen;
        }
        for (const row of registry.heldBack('tool').concat(registry.heldBack('panel'), registry.heldBack('codex'))) {
          for (const element of entryElements(row)) {
            element.setAttribute?.('data-depth', 'advanced');
            element.setAttribute?.('data-depth-scope', scopeFor(row));
          }
        }
        for (const scope of SCOPE_ORDER) {
          if (scope !== 'maps') syncMore(scope);
        }
        paintProfile();
        context.onChange?.(surface);
      }

      function set(next, { persist = true } = {}) {
        const value = normalize(next);
        if (value === surface) { paint(); return surface; }
        surface = value;
        revealed.clear();
        shownEntries.clear();
        const store = preferences();
        if (persist && store?.set) {
          try { store.set({ workspace: { surface } }); }
          catch (_error) { /* a depth that fails to persist still applies */ }
        }
        paint();
        return surface;
      }

      function toggle() {
        return set(isEssentials(surface) ? 'everything' : 'essentials');
      }

      /* Show, or put back, what one place is holding. The depth is not
         touched: Essentials stays Essentials and is never quietly promoted
         to Everything, and the next session starts held back again. */
      function reveal(scope, open = !revealed.has(scope)) {
        if (!SCOPES[scope]) return false;
        if (open) revealed.add(scope);
        else revealed.delete(scope);
        paint();
        return revealed.has(scope);
      }

      /* Take the stored depth without writing it back, which would turn a
         read into a save and announce a change nobody made. */
      function adopt() {
        const workspace = preferences()?.get?.()?.workspace;
        profile = customise.normalise(workspace?.customise);
        const held = workspace?.surface;
        if (held !== undefined) set(held, { persist: false });
        else paint();
      }

      /* Every "More" entry, wherever it is drawn -- the map library draws
         its own -- comes through here. */
      function onMore(event) {
        const button = event.target?.closest?.('[data-depth-more]');
        if (!button) return;
        event.preventDefault?.();
        const scope = button.getAttribute('data-depth-more');
        reveal(scope);
        // The entry keeps its place; focus stays on it, even if the list
        // that holds it was drawn again.
        doc.querySelector?.(`[data-depth-more="${scope}"]`)?.focus?.({ preventScroll: true });
      }

      function init() {
        instance = controller;
        surface = normalize(preferences()?.get?.()?.workspace?.surface);
        paint();
        // The preferences store installs itself on DOMContentLoaded, which is
        // after every deferred script has run -- so at this point the depth
        // the author chose is not readable yet, and reading it now would
        // silently start everyone on `everything` for ever. Read it again the
        // moment the store exists. The shell registers its installer before
        // this listener, so by the time this runs the store is there.
        // `readyState` is already "interactive" while deferred scripts run,
        // so testing for "loading" here read the store a whole event ahead
        // of it existing. Try now in case it is, and again when the document
        // is done either way; `adopt` is idempotent. The map dock composes
        // its menus in the same window, so the later passes also put each
        // "More" entry back at the end of the menu it belongs to.
        adopt();
        if (doc.readyState !== 'complete') {
          listen(doc, 'DOMContentLoaded', adopt);
          listen(context.window || globalThis, 'load', adopt);
        }
        // Another surface of the app may change the preference; follow it
        // rather than holding a stale copy.
        listen(context.window || globalThis, 'atlas:preferences-changed',
               event => {
                 const workspace = event?.detail?.preferences?.workspace;
                 if (!workspace) return;
                 const next = customise.normalise(workspace.customise);
                 if (JSON.stringify(profile) !== JSON.stringify(next) || event.detail.resetAll) {
                   revealed.clear();
                   shownEntries.clear();
                   profile = next;
                 }
                 set(workspace.surface, { persist: false });
               });
        listen(doc, 'click', onMore);
        listen(doc, 'click', onPin);
        listen(win, 'atlas:workspace-changed', paintPins);
        listen(win, 'atlas:interface-language-changed', paintPins);
        return controller;
      }

      function dispose() {
        if (instance === controller) instance = null;
        for (const entry of listeners.splice(0)) {
          entry.target.removeEventListener?.(entry.type, entry.handler);
        }
      }

      const controller = Object.freeze({
        init, dispose, set, toggle, paint, current, reveal,
        isEssentials: () => isEssentials(surface),
        isRevealed: scope => revealed.has(scope),
        hidesEntry, revealEntry, openEntry, paintProfile, paintPins,
        landing: workspace => profile.firstViews[workspace],
        isEntryRevealed: id => shownEntries.has(id),
        visibleViews: views => (views || []).filter(view => !hidesEntry(`map:${view.id}`)),
        hiddenCount: views => (views || []).filter(view => hidesEntry(`map:${view.id}`)).length,
        hidesMap: id => hidesEntry(`map:${id}`),
        hidesTool: id => hidesEntry(`tool:${id}`),
        hidesCodexView: id => hidesEntry(`codex:${id}`),
      });
      return controller;
    }

    return { get instance() { return instance; }, create, normalize, isEssentials, visibleViews, hiddenCount, hides,
             moreLabel, SURFACES, DEFAULT_SURFACE, CORE_MAP_VIEWS, ADVANCED_TOOLS,
             ADVANCED_CODEX_VIEWS, ADVANCED_PANELS, SCOPES, SCOPE_ORDER };
  }));
