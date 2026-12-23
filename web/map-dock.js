/* The world map's controls, split three ways (Delta V5, a user request:
   "split HUD ... make the hud moveable and toggleable ... so that we
   declutter things"):

   - the resolution readout is a quiet line at the top right of the map,
     above the planet card's column, in the band the letterboxed sheet
     leaves empty;
   - the bottom-left corner keeps what is read and how the view is held:
     the key, the distance scale and coordinates, then zoom and Focus;
   - everything that acts -- Map appearance, Sculpt terrain, Export, Tools --
     is one floating bar, centred at the bottom by default. Its grip drags it
     anywhere over the map (arrow keys nudge it, double-click or Home sends
     it home) and the corner's toolbar switch hides and shows it. Where it
     sits and whether it shows are remembered (`cartovox.mapToolbar`); a
     preference reset sends it home. On a phone (620px and narrower) it does
     not float: it docks across the bottom as it always did.

   Existing controls are moved, never rebuilt, so their controllers,
   keyboard behaviour and saved state come with them. */
(function (root) {
  'use strict';
  // The toolbar's own words in the reader's language (web/interface-language.js).
  const t = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;
  const STORE = 'cartovox.mapToolbar';
  // Wider than this the bar floats; at a phone's width it docks.
  const FLOAT_QUERY = '(min-width: 621px)';
  // The room the readout stack keeps beside the bar's home: the key and the
  // coordinate line are 430px cards (world-workspace.css).
  const READOUT_FOOTPRINT = 430;
  const EDGE = 8;
  const GAP = 12;
  const NUDGE = 16;
  /* On a window this short an open key squeezed a tool panel beside it to
     a third of the window (fresh-eyes walk, Delta V16): when one opens,
     the key folds to its header for as long as the panel stays, and its
     own toggle opens it again. The author's saved choice is not touched. */
  const SHORT_QUERY = '(max-height: 900px)';
  /* On a phone the key starts folded to its toggle beside the distance
     scale, so the map keeps the height (owner, 27 Nov); the toggle opens
     it for the visit without changing the saved choice. */
  const PHONE_QUERY = '(max-width: 620px)';
  const TOOL_PANELS = '#editor-toolbar[open]:not(.is-minimized), #render-studio[open], .world-tool-drawer:not(.hidden)';
  function create(doc = document, win = window) {
    let active = false, observer = null, timeline = null;
    const el = id => doc.getElementById(id);
    const make = (tag, name) => {
      const node = doc.createElement(tag);
      node.className = name;
      return node;
    };
    let hud, host, dock, readout, view, tools, viewMenu, toolMenu, toolList;
    let measure, fullscreen, corner, grip, barSwitch, resolution;
    let pref = {};
    let drag = null;
    let panelOpen = false, keyStepsAside = false;
    function menu(label, id) {
      const details = make('details', 'map-dock-menu');
      details.id = id;
      const summary = make('summary', 'map-dock-trigger');
      summary.textContent = t(label);
      summary.dataset.i18n = label;
      const panel = make('div', 'map-dock-popover');
      named(panel, `${label} options`);
      details.append(summary, panel);
      return [details, panel];
    }
    // Leave the grid controller, panel placement and open line controls
    // alone. Only its compact counterpart takes pointer and keyboard input.
    let foldedGrid;
    function foldGrid(exporting) {
      const grid = exporting && [...host.querySelectorAll('.map-grid-card:not(.true-size-card):not([hidden])')]
        .find(panel => panel.getClientRects().length);
      if (foldedGrid && foldedGrid.panel !== grid) {
        foldedGrid.panel.classList.remove('is-export-folded');
        foldedGrid.button.remove();
        foldedGrid = null;
      }
      if (!grid || foldedGrid || !grid.getClientRects().length) return;
      const button = make('button', 'map-export-grid');
      button.type = 'button';
      button.dataset.tip = t('Close Export and adjust the grid.');
      const title = make('strong', 'map-export-grid-title');
      const size = grid.querySelector('#continent-grid-size') || grid.querySelector('select.map-grid-pick');
      const childHex = el('continent-grid-mode')?.value === 'hex' && grid.id === 'continent-grid';
      title.textContent = grid.id === 'continent-grid'
        ? t(childHex ? 'Hex grid' : 'Square grid') : grid.querySelector('strong').textContent;
      const scale = childHex ? el('continent-hex-width').value + ' ' + grid.querySelector('label[for=continent-hex-width]').textContent
        : size?.selectedOptions[0]?.textContent || '';
      button.append(title, ' ' + scale + ' ▾');
      button.addEventListener('click', () => {
        if (el('continent-export-items')?.hidden === false) el('btn-export-dropdown').click();
        closeMenus();
        foldGrid(false);
        (childHex ? el('continent-hex-width') : size)?.focus({preventScroll:true});
      });
      grid.classList.add('is-export-folded');
      host.append(button);
      foldedGrid = {panel:grid, button};
    }
    function exportMenu() { return el('export-dropdown-menu'); }
    function exportOpen() {
      const panel = exportMenu();
      return Boolean(panel && !panel.classList.contains('hidden'));
    }
    /* Close every popover the map's controls own except `except` (a
       <details>, 'export' or 'resolution'). `restore` returns focus to the
       trigger of whatever closed. */
    function closeMenus(except = null, restore = false) {
      const explanation = el('map-resolution-explanation');
      if (except !== 'resolution' && explanation && !explanation.hidden) {
        explanation.hidden = true;
        const toggle = el('map-resolution-toggle');
        toggle.setAttribute('aria-expanded', 'false');
        toggle.textContent = t('What this means');
        el('map-resolution-badge')?.classList.remove('is-expanded');
        if (restore) toggle.focus();
      }
      for (const details of [viewMenu, toolMenu]) {
        if (details !== except && details.open) {
          details.open = false;
          if (restore) details.querySelector('summary').focus();
        }
      }
      if (except !== 'export' && exportOpen()) {
        exportMenu().classList.add('hidden');
        const button = el('btn-export-dropdown');
        button?.setAttribute('aria-expanded', 'false');
        if (restore) button?.focus();
      }
    }
    /* A click anywhere that is not inside an open popover and not on a
       popover's own trigger closes the popovers -- including the bar's and
       the corner's other actions. Sculpt terrain, Focus and zoom used to
       leave Map appearance open over the Sculptor (on a phone it then took
       the Sculptor's first click). */
    function onClick(event) {
      const target = event.target;
      // The look gallery opens over Map appearance but lives outside it in
      // the page (map-look-gallery.js): a look chosen there is a choice in
      // the menu, which stays open as it does for the Map look select.
      const inside = target?.closest?.(
        '.map-dock-popover, #export-dropdown-menu, #map-resolution-explanation, .map-look-gallery');
      const trigger = target?.closest?.(
        '.map-dock-trigger, #btn-export-dropdown, #map-resolution-toggle');
      if (!inside && !trigger) closeMenus();
      // A menu's own trigger closes every other popover at once (its
      // <details> toggles itself after this click).
      const summary = target?.closest?.('.map-dock-trigger');
      if (summary) closeMenus(summary.parentElement);
      // A tool closes the menu; the menu's own "More tools" entry
      // (surface-depth.js) only shows more of it, so the menu stays open.
      // The workspace focus's "Other tools" entry does the same.
      if (target?.closest?.('.map-dock-tool-list button:not([data-depth-more]):not([data-focus-more])')) closeMenus(null, true);
    }
    function onKey(event) {
      // This listener runs in capture. A dialog over Layers gets the key
      // before the dock, even when keyboard focus returns to its trigger.
      if (event.defaultPrevented || event.target?.closest?.('dialog[open], [aria-modal="true"]')) return;
      if (event.key !== 'Escape' || (!viewMenu.open && !toolMenu.open && !exportOpen()
        && el('map-resolution-explanation')?.hidden !== false)) return;
      event.preventDefault();
      event.stopPropagation();
      // A format group turns Export into a sheet. Back folds that group;
      // Escape still puts the whole menu away and returns to Export, so
      // one press closes it from the group summary as from the button.
      if (exportOpen() && exportMenu().classList.contains('is-sheet')) {
        el('export-sheet-back')?.click();
      }
      closeMenus(null, true);
    }

    /* --------------------------------------------------- remembered place */
    function readPref() {
      try {
        const saved = JSON.parse(win.localStorage.getItem(STORE) || 'null');
        return saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {};
      } catch (_error) { return {}; }
    }
    function writePref() {
      try {
        if (pref.hidden || pref.legendCollapsed || typeof pref.phoneKeyOpen === 'boolean' || Number.isFinite(pref.x)) {
          win.localStorage.setItem(STORE, JSON.stringify(pref));
        } else win.localStorage.removeItem(STORE);
      } catch (_error) { /* private mode: the bar still moves, it is just not remembered */ }
    }
    function floating() {
      return Boolean(win.matchMedia?.(FLOAT_QUERY)?.matches);
    }
    const clamp = (value, low, high) => Math.min(Math.max(value, low), Math.max(low, high));
    /* Where the bar may go, in the HUD's own coordinates: `left` from the
       HUD's left edge and `bottom` up from its bottom edge (the HUD is the
       band along the bottom of the map, so its bottom does not move when the
       key grows). The grip stands a little above the bar and stays inside
       the map too. */
    function deskBounds() {
      return host.getBoundingClientRect();
    }

    function frame() {
      const hostBox = deskBounds();
      const hudBox = hud.getBoundingClientRect();
      const width = dock.offsetWidth;
      const height = dock.offsetHeight;
      const rise = grip ? Math.max(0, -grip.offsetTop) : 0;
      const minLeft = hostBox.left + EDGE - hudBox.left;
      const maxLeft = hostBox.right - EDGE - width - hudBox.left;
      // The top row -- World overview, Map layers -- stays the map's own.
      const rail = el('world-task-rail')?.getBoundingClientRect();
      const ceiling = rail && rail.height > 0 && rail.bottom > hostBox.top
        ? rail.bottom + EDGE : hostBox.top + EDGE;
      const maxBottom = Math.max(0, hudBox.bottom - ceiling - height - rise);
      // Home: centred under the map, unless that would sit on the readout
      // stack, in which case just clear of it.
      const centred = hostBox.left + hostBox.width / 2 - width / 2 - hudBox.left;
      const footprint = Math.max(corner?.offsetWidth || 0,
        Math.min(READOUT_FOOTPRINT, hudBox.width - width - GAP));
      let home = clamp(Math.max(centred, footprint + GAP), minLeft, maxLeft);
      // The readout stack, which the bar never covers: zoom, Focus and the
      // switch that brings a hidden bar back live there.
      const stack = readout.getBoundingClientRect();
      const keep = stack.width > 0 ? {
        left: stack.left - hudBox.left, right: stack.right - hudBox.left,
        top: hudBox.bottom - stack.top, bottom: hudBox.bottom - stack.bottom,
      } : null;
      const cornerBox = corner?.getBoundingClientRect?.();
      const keepCorner = cornerBox && cornerBox.width > 0 ? {
        left: cornerBox.left - hudBox.left, right: cornerBox.right - hudBox.left,
        top: hudBox.bottom - cornerBox.top, bottom: hudBox.bottom - cornerBox.bottom,
      } : null;
      // Keep the command bar on its bottom row when both corners leave
      // too little room between them. The readings can sit just above it.
      const besideCorner = keepCorner ? keepCorner.left - GAP - width : maxLeft;
      const stackedReadout = besideCorner >= minLeft && home > besideCorner;
      if (stackedReadout) home = clamp(centred, minLeft, besideCorner);
      return { minLeft, maxLeft, maxBottom, home, height, width, rise, keep, keepCorner,
        hostBox, hudBox, stackedReadout };
    }
    /* A bar dropped on the readout stack stands beside it instead. Beside,
       not on top: the stack's height changes as the pointer reads the map
       (a long reading takes a second row), and a bar standing on it would
       bob with every cell; its width is fixed. */
    function clear(spot, box) {
      let next = spot;
      const keep = box.keep;
      const crossesReadout = () => keep && next.left < keep.right + GAP
        && next.left + box.width > keep.left - GAP && next.bottom < keep.top + GAP
        && next.bottom + box.height + box.rise > keep.bottom - GAP + 0.5;
      if (crossesReadout()) {
        next = { left: clamp(keep.right + GAP, box.minLeft, box.maxLeft), bottom: next.bottom };
      }
      // The corner at the bottom right (zoom, Focus, the toolbar switch):
      // a bar that would sit on it stands to its left. If enlarged text
      // leaves no room beside both corners, lift it above the fixed controls.
      const corner = box.keepCorner;
      if (corner) {
        const across = next.left < corner.right + GAP && next.left + box.width > corner.left - GAP;
        // Level with it: a corner the author moved to the top of the map
        // (ui-layout-editor.js) is no reason to lift a bar at the bottom.
        const level = next.bottom + box.height + box.rise > corner.bottom - GAP;
        if (across && level && next.bottom < corner.top + GAP) {
          next = { left: clamp(corner.left - GAP - box.width, box.minLeft, box.maxLeft), bottom: next.bottom };
          if (next.left + box.width > corner.left - GAP) {
            next.bottom = Math.min(box.maxBottom, corner.top + GAP);
          }
          if (crossesReadout()) {
            next.bottom = Math.min(box.maxBottom, Math.max(corner.top, keep.top) + GAP);
          }
        }
      }
      return next;
    }
    function position(box = frame()) {
      if (!Number.isFinite(pref.x) || !Number.isFinite(pref.y)) return clear({ left: box.home, bottom: 0 }, box);
      return clear({
        left: box.minLeft + clamp(pref.x, 0, 1) * Math.max(0, box.maxLeft - box.minLeft),
        bottom: clamp(pref.y, 0, 1) * box.maxBottom,
      }, box);
    }
    function apply(spot) {
      dock.style.left = `${Math.round(spot.left)}px`;
      dock.style.bottom = `${Math.round(spot.bottom)}px`;
    }
    /* Keep a spot as fractions of the room, so a resized window keeps the
       bar on the same side of the map, inside it. A bar dropped near home
       is home (a nudge by key is taken as meant). */
    function remember(spot, box = frame(), snap = true) {
      if ((snap && Math.abs(spot.left - box.home) < NUDGE && spot.bottom < NUDGE)
          || (Math.abs(spot.left - box.home) < 1 && spot.bottom < 1)) {
        delete pref.x; delete pref.y;
      } else {
        const span = Math.max(1, box.maxLeft - box.minLeft);
        pref.x = Math.round(((spot.left - box.minLeft) / span) * 10000) / 10000;
        pref.y = box.maxBottom > 0 ? Math.round((spot.bottom / box.maxBottom) * 10000) / 10000 : 0;
      }
      writePref();
    }
    function goHome() {
      delete pref.x; delete pref.y;
      writePref();
      // Pointer down can follow Home in the same frame. It needs the
      // restored bounds, not the position before the reset.
      layoutDock();
    }
    function setBarShown(shown, save = true) {
      if (shown) delete pref.hidden; else pref.hidden = true;
      dock.hidden = !shown;
      readout.hidden = !shown;
      hud.classList.toggle('is-bar-hidden', !shown);
      barSwitch?.setAttribute('aria-pressed', String(shown));
      if (barSwitch) barSwitch.title = shown
        ? t('Hide the map toolbar; the map itself does not change.')
        : t('Show the map toolbar with its map actions.');
      if (!shown) closeMenus();
      if (save) {
        writePref();
        layoutDock();
      } else resize();
    }

    /* The whole key folds independently of its existing class-list toggle.
       Keep the original controls alive, including their selections and focus;
       legend renderers may replace their content when the map changes. */
    const phone = () => Boolean(win.matchMedia?.(PHONE_QUERY)?.matches);
    function syncLegend() {
      const legend = el('map-layer-legend');
      const interactive = Boolean(legend?.classList.contains('is-interactive'));
      hud.classList.toggle('interactive-key', interactive);
      readout.classList.toggle('interactive-key', interactive);
      readout.classList.toggle('folded-key', Boolean(legend?.classList.contains('is-folded')));
      readout.classList.toggle('holds-key', Boolean(legend && readout.contains(legend)));
      if (!legend || !legend.childElementCount) return;
      let toggle = legend.querySelector(':scope > .map-legend-toggle');
      if (!toggle) {
        toggle = make('button', 'map-legend-toggle');
        toggle.id = 'btn-map-legend';
        toggle.type = 'button';
        toggle.setAttribute('aria-controls', legend.id);
        toggle.dataset.i18nAttrs = 'aria-label';
        toggle.addEventListener('click', () => {
          if (phone()) {
            pref.phoneKeyOpen = legend.classList.contains('is-legend-collapsed');
            keyStepsAside = false;
          } else {
            if (keyStepsAside) keyStepsAside = false;
            else if (pref.legendCollapsed) delete pref.legendCollapsed;
            else pref.legendCollapsed = true;
          }
          writePref();
          syncLegend();
          resize();
        });
        legend.prepend(toggle);
      }
      // Fold the phone's scale by default. A map with browsable classes or
      // filters opens with its controls until the reader chooses otherwise.
      const scaleOnly = Boolean(legend.querySelector('.map-property-head > [data-i18n="Scale"]'))
        && !legend.querySelector('.map-property-controls');
      const expanded = phone() ? (pref.phoneKeyOpen ?? !scaleOnly) : !pref.legendCollapsed;
      const collapsed = keyStepsAside || !expanded;
      if (legend.classList.contains('is-legend-collapsed') !== collapsed) {
        legend.classList.toggle('is-legend-collapsed', collapsed);
      }
      const label = collapsed ? t('Show map key') : t('Hide map key');
      const detail = collapsed ? t('Show the map key without changing the map.')
        : t('Hide the map key; the map itself does not change.');
      toggle.setAttribute('aria-expanded', String(!collapsed));
      if (toggle.dataset.label !== label) {
        toggle.dataset.label = label;
        toggle.setAttribute('aria-label', label);
        toggle.title = detail;
        toggle.textContent = collapsed ? t('Key') : '';
      }
    }

    function toolPanelOpen() {
      return [...doc.querySelectorAll(TOOL_PANELS)].some(panel => panel.getClientRects().length > 0);
    }
    /* A tool panel opened or closed: on a short window the key steps aside
       while one is open and comes back when the last one closes. */
    function syncToolPanels() {
      const open = toolPanelOpen();
      if (open === panelOpen) return;
      panelOpen = open;
      const before = keyStepsAside;
      keyStepsAside = open && (phone() ? pref.phoneKeyOpen !== false : pref.legendCollapsed !== true)
        && Boolean(win.matchMedia?.(SHORT_QUERY)?.matches);
      if (keyStepsAside === before) return;
      syncLegend();
      resize();
    }

    /* ------------------------------------------------------------ drag */
    function beginDrag(x, y, id = null) {
      if (!floating() || dock.hidden) return false;
      closeMenus();
      const box = frame();
      const spot = position(box);
      drag = { x, y, spot, box, moved: false, id };
      hud.classList.add('is-dragging');
      return true;
    }
    function onGripDown(event) {
      if (event.button !== 0 || !floating()) return;
      event.preventDefault();
      event.stopPropagation();
      if (!beginDrag(event.clientX, event.clientY, event.pointerId)) return;
      grip.setPointerCapture?.(event.pointerId);
    }
    function onGripMove(event) {
      if (!drag) return;
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 3) return;
      drag.moved = true;
      const spot = clear({
        left: clamp(drag.spot.left + dx, drag.box.minLeft, drag.box.maxLeft),
        bottom: clamp(drag.spot.bottom - dy, 0, drag.box.maxBottom),
      }, drag.box);
      drag.now = spot;
      apply(spot);
    }
    function onGripUp() {
      if (!drag) return;
      const { moved, now, box, id } = drag;
      drag = null;
      if (id !== null) grip.releasePointerCapture?.(id);
      hud.classList.remove('is-dragging');
      if (moved && now) remember(now, box);
      layoutDock();
    }
    function onGripKey(event) {
      if (!floating()) return;
      const steps = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] };
      if (event.key === 'Home') {
        event.preventDefault();
        goHome();
        return;
      }
      const step = steps[event.key];
      if (!step) return;
      event.preventDefault();
      event.stopPropagation();
      const box = frame();
      const spot = position(box);
      const size = event.shiftKey ? NUDGE * 4 : NUDGE;
      const next = clear({
        left: clamp(spot.left + step[0] * size, box.minLeft, box.maxLeft),
        bottom: clamp(spot.bottom + step[1] * size, 0, box.maxBottom),
      }, box);
      apply(next);
      remember(next, box, false);
      layoutDock();
    }

    /* ------------------------------------------------------ the popovers */
    /* A floating bar can sit anywhere, so its popovers open towards the
       room: up from a bar low on the map, down from one near the top, and
       slid sideways to stay on the map near either edge. Until placed, a
       popover is invisible (map-dock.css), so it never flashes in the
       wrong place first. */
    function popovers() {
      return [
        viewMenu?.open ? [viewMenu.querySelector('.map-dock-popover'), viewMenu.querySelector('summary')] : null,
        toolMenu?.open ? [toolList, toolMenu.querySelector('summary')] : null,
        exportOpen() ? [exportMenu(), el('btn-export-dropdown')] : null,
      ].filter(Boolean);
    }
    function clearPlacement(panel) {
      if (!panel) return;
      delete panel.dataset.open;
      for (const name of ['left', 'right', 'top', 'bottom', 'max-height']) panel.style.removeProperty(name);
    }
    /* A popover that scrolls says so: a fade at its foot while there is
       more below it (map-dock.css), as the Export menu's "More formats
       below" does. */
    function shadePopover(panel) {
      if (!panel?.classList || panel === exportMenu()) return;
      const below = panel.scrollHeight - panel.clientHeight - panel.scrollTop;
      panel.classList.toggle('can-scroll-down', below > 2);
    }
    function placePopovers() {
      placePopoversNow();
      for (const [panel] of popovers()) shadePopover(panel);
    }
    // Measure the translated labels at the current font size, including icons
    // and padding. Constrain the sheet to the desk before testing its height.
    function fitTools(panel, width, height) {
      const columns = Number(win.getComputedStyle(panel).getPropertyValue('--world-tool-shown'));
      if (!columns) return;
      panel.style.removeProperty('width');
      panel.removeAttribute('data-compact');
      panel.removeAttribute('data-stacked');
      panel.setAttribute('data-measuring', '');
      const labels = [...panel.querySelectorAll('.world-task-action, .world-tool-group')];
      const widest = Math.max(0, ...labels.map(label => label.offsetWidth));
      // On short desks, use a fourth run only if the measured labels fit
      // and three runs cannot hold the actions. Measure the total rather
      // than the current tallest column so rebalancing cannot oscillate.
      const content = labels.reduce((sum, label) => {
        if (!label.offsetHeight) return sum;
        const style = win.getComputedStyle(label);
        return sum + label.offsetHeight + parseFloat(style.marginTop) + parseFloat(style.marginBottom);
      }, 0);
      const purpose = panel.querySelector('.dock-purpose')?.offsetHeight || 0;
      const four = width >= 4 * (widest + 18) && content > 3 * (height - purpose);
      if (four !== panel.hasAttribute('data-four-columns')) {
        panel.toggleAttribute('data-four-columns', four);
      }
      const column = panel.querySelector('.world-tool-column:not([hidden])');
      const extra = Math.max(0, widest - (column?.clientWidth || 0));
      const wanted = panel.offsetWidth + columns * (extra + 6);
      panel.removeAttribute('data-measuring');
      panel.style.width = Math.floor(Math.min(wanted, width)) + 'px';
      // An inspector beside the map can leave too little width for three
      // runs. Let complete groups flow across fewer columns in that case.
      // Allow a long translation to wrap before dropping a whole column.
      // Budget the icon, keyboard mark and scrollbar as well as the words.
      const readable = Math.min(widest + 24, 222);
      if (columns > 1 && width < columns * readable) {
        panel.dataset.stacked = width < readable * 2 ? 'one' : 'two';
      }
      panel.toggleAttribute('data-compact', panel.scrollHeight > height);
    }

    function placePopoversNow() {
      for (const panel of [viewMenu?.querySelector('.map-dock-popover'), toolList, exportMenu()]) {
        if (panel && !popovers().some(([open]) => open === panel)) clearPlacement(panel);
      }
      if (!active || !popovers().length) return;
      if (!floating()) {
        for (const [panel] of popovers()) clearPlacement(panel);
        const rail = el('world-task-rail')?.getBoundingClientRect();
        const ceiling = Math.max(host.getBoundingClientRect().top, rail?.bottom || 0) + EDGE;
        for (const [panel] of popovers()) {
          if (panel === toolList) {
            panel.style.removeProperty('width');
            panel.removeAttribute('data-compact');
            panel.removeAttribute('data-stacked');
          }
          const style = win.getComputedStyle(panel);
          const natural = parseFloat(style.maxHeight) || panel.scrollHeight;
          // The entrance animation translates the panel down from its final
          // position. Size a fixed menu from its CSS inset, before the motion.
          const inset = style.position === 'fixed' ? parseFloat(style.bottom) : NaN;
          const bottom = Number.isFinite(inset) ? win.innerHeight - inset : panel.getBoundingClientRect().bottom;
          const room = bottom - ceiling;
          panel.style.maxHeight = `${Math.max(0, Math.floor(Math.min(natural, room)))}px`;
        }
        return;
      }
      const hostBox = deskBounds();
      const barBox = dock.getBoundingClientRect();
      const rise = grip ? Math.max(0, -grip.offsetTop) : 0;
      const rail = el('world-task-rail')?.getBoundingClientRect();
      const ceiling = rail && rail.height > 0
        ? Math.max(hostBox.top, rail.bottom) : hostBox.top;
      for (const [panel, trigger] of popovers()) {
        // Measuring without the cap lets the panel grow to fit, which sends
        // any list inside it back to the top. This runs on every class change
        // and resize, including the Export menu's own scroll shading, so the
        // reader's place is put back or the menu could never scroll down.
        const scrollers = [panel, ...(panel.querySelectorAll?.('.export-menu-scroll') || [])];
        const kept = scrollers.map(node => node.scrollTop);
        panel.style.removeProperty('max-height');
        const floor = panel === exportMenu() && foldedGrid
          ? Math.max(ceiling, foldedGrid.button.getBoundingClientRect().bottom) : ceiling;
        const above = barBox.top - rise - floor - EDGE * 2;
        if (panel === exportMenu()) panel.style.removeProperty('width');
        if (panel === exportMenu() && panel.classList.contains('is-sheet')) {
          panel.style.width = Math.min(960, hostBox.width - EDGE * 2) + 'px';
        }
        const below = hostBox.bottom - barBox.bottom - EDGE * 2;
        if (panel.classList.contains('map-dock-tool-list')) {
          fitTools(panel, hostBox.width - EDGE * 2, Math.max(above, below));
        }
        if (panel === exportMenu()) {
          panel.removeAttribute('data-short');
          if (!panel.classList.contains('is-sheet') && panel.scrollHeight > Math.max(above,below)) {
            panel.style.width = Math.min(960, hostBox.width - EDGE * 2) + 'px';
            panel.toggleAttribute('data-short', panel.scrollHeight > Math.max(above,below));
          }
        }
        const natural = parseFloat(win.getComputedStyle(panel).maxHeight) || panel.scrollHeight;
        const wanted = Math.min(panel.scrollHeight, natural);
        const up = above >= wanted || above >= below;
        panel.dataset.open = up ? 'up' : 'down';
        panel.style.maxHeight = `${Math.max(120, Math.floor(Math.min(natural, up ? above : below)))}px`;
        scrollers.forEach((node, index) => { if (kept[index]) node.scrollTop = kept[index]; });
        if (panel === exportMenu()) {
          const list = panel.querySelector('.export-menu-scroll');
          panel.classList.toggle('can-scroll-down', list.scrollHeight - list.clientHeight - list.scrollTop > 2);
        }
        const width = panel.offsetWidth;
        const start = (trigger || dock).getBoundingClientRect().left;
        const left = clamp(start, hostBox.left + EDGE, hostBox.right - EDGE - width);
        panel.style.left = `${Math.round(left - barBox.left)}px`;
        panel.style.right = 'auto';
        // The clamp above already keeps the panel inside the map. The Export
        // menu's own nudge into the window (map-exports.js placeMenu) was
        // measured before this placement; kept, it pushed a 960px menu off
        // the right edge of a 1180px window.
        panel.style.removeProperty('translate');
      }
    }

    /* ------------------------------------------------------------ layout */
    // Coalesce legend mutations, panel moves and ResizeObserver deliveries.
    // Writing to the readout inside the observer also causes WebKit resize loops.
    let resizeFrame = 0;
    function resize() {
      if (!active || resizeFrame) return;
      const later = win.requestAnimationFrame || (fn => win.setTimeout(fn, 16));
      resizeFrame = later(() => { resizeFrame = 0; layoutDock(); });
    }
    function layoutDock() {
      if (!active || !el('tab-studio')?.classList.contains('active')) return;
      const strip = host.querySelector('.map-timeline');
      if (strip && strip !== timeline) { timeline = strip; observer?.observe(strip); }
      const compact = host.clientWidth < 800;
      const timelineHeight = Math.ceil(timeline?.getBoundingClientRect().height || 0);
      // The map-first World shell owns task placement after initialization.
      // Do not pull Measure back into the legacy Tools menu on every resize;
      // that made a visible control jump between surfaces as the drawer or
      // viewport changed size.
      for (const button of doc.body?.classList?.contains('world-workspace-ready')
        ? [] : [measure]) {
        if (!button) continue;
        if (compact && button.parentElement !== toolList) toolList.prepend(button);
        if (!compact && button.parentElement !== tools) tools.insertBefore(button, toolMenu);
      }
      const float = floating();
      hud.classList.toggle('is-floating', float);
      let box = null;
      if (float && !dock.hidden) {
        box = frame();
        const room = box.stackedReadout ? READOUT_FOOTPRINT : Math.max(220, Math.floor(box.home - GAP));
        const bottomGap = box.stackedReadout ? `${box.height + box.rise + GAP}px` : '0px';
        if (hud.style.getPropertyValue('--map-readout-room') !== `${room}px`
            || hud.style.getPropertyValue('--map-readout-bottom-gap') !== bottomGap) {
          hud.style.setProperty('--map-readout-room', `${room}px`);
          hud.style.setProperty('--map-readout-bottom-gap', bottomGap);
          // Only a change to wrapping can invalidate the first measurement.
          box = frame();
        }
        if (!drag) apply(position(box));
      } else {
        dock.style.removeProperty('left');
        dock.style.removeProperty('bottom');
        hud.style.removeProperty('--map-readout-bottom-gap');
        // With the bar hidden the readout may widen, but never under the
        // corner at the bottom right.
        const cornerWidth = float ? corner?.offsetWidth || 0 : 0;
        if (cornerWidth) {
          hud.style.setProperty('--map-readout-room',
            `${Math.max(220, Math.floor(hud.getBoundingClientRect().width - cornerWidth - GAP))}px`);
        } else {
          hud.style.removeProperty('--map-readout-room');
        }
      }
      const dockBox = dock.getBoundingClientRect();
      const opens = box && (dockBox.top + dockBox.height / 2 < box.hostBox.top + box.hostBox.height / 2 ? 'down' : 'up');
      // Right-edge tools clear only the stable command bar. The World card
      // also clears the variable reading stack. Keeping those measurements
      // separate prevents a class legend from resizing the map library.
      const layout = host.closest('.studio-layout');
      if (layout) {
        const hostBox = box?.hostBox || deskBounds();
        const hudBox = box?.hudBox || hud.getBoundingClientRect();
        const planet = el('world-planet')?.getBoundingClientRect();
        const obstacles = planet?.width ? [readout, corner].map(part => part?.getBoundingClientRect()) : [];
        const strip = el('untried-tools')?.getBoundingClientRect();
        const row = resolution?.getBoundingClientRect();
        const room = strip && row && strip.width > 0 && strip.top < row.top + GAP && strip.bottom > row.top
          ? `${Math.max(120, Math.floor(row.right - strip.right - GAP))}px` : '';
        let line = row;
        if (resolution && resolution.style.getPropertyValue('--map-resolution-room') !== room) {
          if (room) resolution.style.setProperty('--map-resolution-room', room);
          else resolution.style.removeProperty('--map-resolution-room');
          line = resolution.getBoundingClientRect();
        }
        // The task rail at the map's top left stops short of the readout.
        layout.style.setProperty('--map-resolution-width', `${line?.width > 0 ? Math.ceil(line.width) + GAP : 0}px`);
        // A compact inspection can take the whole map surface and hide the
        // bar with it, and the author can hide it. A hidden bar has nothing
        // to clear; measuring its empty box would push every sheet off the
        // top of the screen.
        const shown = dockBox.width > 0 && dockBox.height > 0;
        // Popovers that must leave the bar's column (phone widths) are
        // fixed to the window, so they need the bar's height in window
        // terms, whatever the bar is holding at this width.
        const windowClearance = shown
          ? `${Math.max(0, Math.ceil((win.innerHeight || 0) - dockBox.top)) + 8}px`
          : '8px';
        host.style.setProperty('--map-dock-clearance', windowClearance);
        // The panels that stand at the window's bottom right beside the map
        // (Trade flows, the Contagion map) are dialogs outside the map, so
        // they read it from the page: without it they covered the bar's
        // Tools button and the zoom corner.
        doc.documentElement?.style?.setProperty('--world-dock-window-clearance', windowClearance);
        // A floating bar clears what it needs at home, wherever it has been
        // dragged: panels do not resize while the author moves it.
        const dockClearance = !shown ? 0 : box
          ? Math.max(0, Math.ceil(hostBox.bottom - hudBox.bottom + box.height + box.rise) + GAP)
          : Math.max(0, Math.ceil(hostBox.bottom - hudBox.bottom + dockBox.height) + GAP);
        // Enlarged text can lift the home position above both readout and
        // zoom controls. The left workbench must clear that raised bar too,
        // while dragging it must still leave the workbench's bounds stable.
        const homeClearance = box && shown
          ? dockClearance + clear({ left: box.home, bottom: 0 }, box).bottom
          : dockClearance;
        const readoutClearance = hudBox.height > 0 ? Math.max(
          homeClearance, Math.ceil(hostBox.bottom - hudBox.top) + GAP) : homeClearance;
        layout.style.setProperty(
          '--world-bar-clearance', `${dockClearance}px`);
        // Where the bar's top stands at home, lifted or not: what floats
        // over the map's middle (the Sculptor's change bar) stands above it.
        layout.style.setProperty('--world-dock-clearance', `${homeClearance}px`);
        const previous = layout.style.getPropertyValue?.('--world-readout-clearance');
        layout.style.setProperty(
          '--world-readout-clearance', `${readoutClearance}px`);
        // The planet card clears only what stands under its own column: an
        // open map key at the other side of the map leaves it its height.
        const planetClearance = planet && planet.width > 0
          ? obstacles.reduce((most, box) => {
            return box && box.height > 0 && box.left < planet.right && box.right > planet.left
              ? Math.max(most, Math.ceil(hostBox.bottom - box.top) + GAP) : most;
          }, homeClearance)
          : readoutClearance;
        layout.style.setProperty('--world-planet-clearance', `${planetClearance}px`);
        const lineClearance = line && line.height > 0 ? `${Math.ceil(line.height) + 6}px` : '0px';
        const lineBefore = layout.style.getPropertyValue?.('--map-resolution-clearance');
        layout.style.setProperty('--map-resolution-clearance', lineClearance);
        // The cards at the top right start under the line, so they move
        // without changing size: the planet under them is measured again.
        if (lineBefore !== lineClearance) {
          win.dispatchEvent?.(new (win.CustomEvent || CustomEvent)('atlas:map-chrome-moved'));
        }
        // The Maps drawer sits on this clearance, so a legend that grows
        // raises the drawer's floor after the list was scrolled for the old
        // one -- and the map just pressed at the bottom of the list slid
        // under the legend. Say so, and the list scrolls it back into view.
        if (previous && previous !== `${readoutClearance}px`) {
          win.dispatchEvent?.(new (win.CustomEvent || CustomEvent)(
            'atlas:map-readout-resized'));
        }
      }
      // Docked by the panel mover the strip stands on this dock (or wherever the
      // author put it), so there is no strip below to stand clear of.
      host.style.setProperty('--map-timeline-clearance',
        timeline?.dataset?.panelDock ? 'var(--world-workspace-inset, 12px)' : `${timelineHeight + 24}px`);
      if (opens) dock.dataset.opens = opens;
      else delete dock.dataset.opens;
      placePopovers();
    }
    /* The "?" says on hover what its card says on a click: the sentence
       map-detail.js writes for this world, or its gist where that sentence
       is too long for a tooltip. While the card is open the hover would
       only repeat it. */
    function syncResolutionTip() {
      const toggle = el('map-resolution-toggle');
      const explanation = el('map-resolution-explanation');
      if (!toggle || !explanation) return;
      const said = explanation.textContent.trim().replace(/\s+/g, ' ');
      const gist = said.split(' ').length <= 15 ? said
        : 'A sharper drawing adds no detail below one simulation cell.';
      const text = explanation.hidden ? gist : '';
      // Compared with what was last written: web/ui-hints.js takes the
      // title off as it makes the tip, so the attribute never matched and
      // every sync wrote it again.
      if (toggle.resolutionTip === text) return;
      toggle.resolutionTip = text;
      toggle.title = text;
    }
    function onPreferences() {
      const saved = readPref();
      if (JSON.stringify(saved) === JSON.stringify(pref)) return;
      pref = saved;
      setBarShown(!pref.hidden, false);
      syncLegend();
    }
    function named(node, english) {
      node.setAttribute('aria-label', english);
      node.setAttribute('data-i18n-attrs', 'aria-label');
    }

    function init() {
      if (active) return;
      host = el('map-viewport');
      hud = host?.querySelector('.map-hud');
      view = hud?.querySelector('.map-hud-view');
      tools = hud?.querySelector('.map-hud-tools');
      if (!hud || !view || !tools) return;
      active = true;
      hud.classList.add('map-dock-layout');
      readout = make('div', 'map-dock-readout');
      readout.id = 'map-dock-readout';
      for (const id of ['map-hover-reading', 'map-layer-legend', 'map-mouse-coords']) {
        const node = el(id);
        if (node) readout.appendChild(node);
      }
      // The corner: zoom, then Focus (world-workspace.js adds it), then the
      // switch that shows and hides the bar.
      corner = make('div', 'map-dock-corner');
      corner.id = 'map-dock-corner';
      corner.setAttribute('role', 'group');
      // The dock is built as the page loads, before the reader's catalogue
      // arrives: its names are the English messages, marked so the
      // interface language says them now and on every later change.
      named(corner, 'Map view');
      const zoom = tools.querySelector('.zoom-controls');
      if (zoom) corner.appendChild(zoom);
      barSwitch = make('button', 'hud-action map-dock-switch');
      barSwitch.id = 'btn-map-toolbar';
      barSwitch.type = 'button';
      named(barSwitch, 'Toolbar');
      barSwitch.setAttribute('aria-controls', 'map-dock map-dock-readout');
      corner.appendChild(barSwitch);
      // Bottom right, on its own: the readout keeps the bottom left (a
      // tester asked for zoom and Focus at the right).
      hud.appendChild(corner);
      // Status messages rise above the corner and the bar rather than
      // cover them (interaction-state.js).
      corner.dataset.noticesClear = '';
      dock = make('div', 'map-dock');
      dock.id = 'map-dock';
      dock.dataset.noticesClear = '';
      dock.setAttribute('role', 'group');
      named(dock, 'Map toolbar');
      grip = make('button', 'map-dock-grip');
      grip.id = 'map-dock-grip';
      grip.type = 'button';
      named(grip, 'Move the toolbar');
      grip.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown Home');
      grip.title = t('Drag to move; double-click to return');
      const row = make('div', 'map-dock-actions');
      dock.append(grip, row);
      // The resolution line: its own quiet readout at the top right. It
      // stands before the map in the document so its "What this means"
      // comes in reading order, not as the page's last Tab stop.
      resolution = make('div', 'map-dock-resolution');
      resolution.id = 'map-dock-resolution';
      const badge = el('map-resolution-badge');
      if (badge) resolution.appendChild(badge);
      const mapCanvas = el('map-container');
      host.insertBefore(resolution, mapCanvas?.parentElement === host ? mapCanvas : hud);
      const exportGroup = el('btn-export-dropdown')?.closest('.dropdown-container');
      let viewPanel;
      // The trigger already says Map appearance; the popover repeats no title.
      [viewMenu, viewPanel] = menu('View', 'map-view-menu');
      // All presentation controls remain the original DOM nodes.
      for (const node of [...view.children]) if (node !== exportGroup) viewPanel.appendChild(node);
      view.appendChild(viewMenu);
      if (exportGroup) view.appendChild(exportGroup);
      [toolMenu, toolList] = menu('Tools', 'map-tools-menu');
      toolList.classList.add('map-dock-tool-list');
      measure = el('btn-map-measure');
      fullscreen = tools.querySelector('.map-fullscreen-toggle');
      for (const button of [...tools.querySelectorAll(':scope > button')]) {
        if (!button.getAttribute('aria-label')) {
          // Named by the button's own message, so its label follows the
          // interface language as its words do (data-i18n-aria-label).
          const key = button.dataset.i18n;
          button.setAttribute('aria-label', key ? key.replace(/\|[a-z][a-z0-9-]*$/, '') : button.textContent.trim());
          if (key) {
            button.dataset.i18nAriaLabel = key;
            const attrs = new Set((button.dataset.i18nAttrs || '').split(' ').filter(Boolean));
            attrs.add('aria-label');
            button.dataset.i18nAttrs = [...attrs].join(' ');
          }
        }
        if (![measure, fullscreen].includes(button)) toolList.appendChild(button);
      }
      tools.insertBefore(toolMenu, fullscreen && fullscreen.parentElement === tools ? fullscreen : null);
      row.append(view, tools);
      hud.append(readout, dock);
      pref = readPref();
      setBarShown(!pref.hidden, false);
      for (const details of [viewMenu, toolMenu]) details.addEventListener('toggle', () => {
        if (details.open) closeMenus(details);
      });
      for (const panel of [viewPanel, toolList]) {
        panel.addEventListener('scroll', () => shadePopover(panel), { passive: true });
      }
      el('btn-export-dropdown')?.addEventListener('click', () => closeMenus('export'));
      el('map-resolution-toggle')?.addEventListener('click', () => closeMenus('resolution'));
      barSwitch.addEventListener('click', () => setBarShown(dock.hidden));
      grip.addEventListener('pointerdown', onGripDown);
      grip.addEventListener('pointermove', onGripMove);
      grip.addEventListener('pointerup', onGripUp);
      grip.addEventListener('pointercancel', onGripUp);
      grip.addEventListener('dblclick', event => { event.preventDefault(); goHome(); });
      grip.addEventListener('keydown', onGripKey);
      doc.addEventListener('click', onClick);
      doc.addEventListener('keydown', onKey, true);
      win.addEventListener('resize', resize);
      win.addEventListener('atlas:preferences-changed', onPreferences);
      // The tooltips are set from script, so they are said again when the
      // reader's language arrives or changes.
      win.addEventListener('atlas:interface-language-changed', () => {
        grip.title = t('Drag to move; double-click to return');
        barSwitch.title = dock.hidden
          ? t('Show the map toolbar with its map actions.')
          : t('Hide the map toolbar; the map itself does not change.');
      });
      if (win.MutationObserver) {
        // Popovers are placed before they paint: a mutation callback runs
        // before the frame that would show them.
        const reflectMenus = () => {
          const menu = viewMenu.open || toolMenu.open;
          const exporting = exportOpen();
          hud.classList.toggle('menu-open', menu);
          foldGrid(exporting || el('continent-export-items')?.hidden === false);
          hud.classList.toggle('export-open', exporting);
          hud.classList.toggle('is-menu-open', menu || exporting);
          placePopovers();
        };
        const watch = new win.MutationObserver(reflectMenus);
        const trigger = el('btn-export-dropdown');
        if (trigger) watch.observe(trigger, {attributes:true, attributeFilter:['aria-expanded']});
        for (const details of [viewMenu, toolMenu]) watch.observe(details, { attributes: true, attributeFilter: ['open'] });
        // The sheet can retain the same outer height when the groups
        // rebalance, so a ResizeObserver alone misses a new column.
        watch.observe(toolList, { subtree: true, attributes: true, attributeFilter: ['hidden'] });
        const panel = exportMenu();
        if (panel) watch.observe(panel, { attributes: true, attributeFilter: ['class'] });
        const legend = el('map-layer-legend');
        if (legend) {
          new win.MutationObserver(() => { syncLegend(); resize(); }).observe(legend,
            { childList: true, attributes: true, attributeFilter: ['class'] });
        }
        const panels = new win.MutationObserver(syncToolPanels);
        for (const panel of doc.querySelectorAll('#editor-toolbar, #render-studio, .world-tool-drawer')) {
          panels.observe(panel, { attributes: true, attributeFilter: ['open', 'class'] });
        }
        const explanation = el('map-resolution-explanation');
        if (explanation) {
          new win.MutationObserver(syncResolutionTip).observe(explanation,
            { attributes: true, attributeFilter: ['hidden'], childList: true, characterData: true, subtree: true });
        }
      }
      syncResolutionTip();
      // Turned to or from a phone's width, the key folds or opens again.
      win.matchMedia?.(PHONE_QUERY)?.addEventListener?.('change', () => { syncLegend(); resize(); });
      if (win.ResizeObserver) {
        observer = new win.ResizeObserver(resize);
        observer.observe(host);
        observer.observe(dock);
        // The Tools menu can rebalance after the open mutation has
        // positioned its narrower, still unbalanced columns.
        observer.observe(toolList);
        observer.observe(readout);
        observer.observe(corner);
        observer.observe(resolution);
        if (el('untried-tools')) observer.observe(el('untried-tools'));
        // The time strip is created only when first opened.
        new win.MutationObserver(resize).observe(host, { childList: true });
      }
      syncLegend();
      resize();
    }
    /* Rearrange the workspace (ui-layout-editor.js) moves the bar by the
       same rules as its grip: the drag, the arrow keys and home. */
    const arrange = Object.freeze({
      begin: (x, y) => beginDrag(x, y),
      move: (x, y) => onGripMove({ clientX: x, clientY: y }),
      end: () => onGripUp(),
      nudge: (key, shiftKey = false) => onGripKey({ key, shiftKey,
        preventDefault() {}, stopPropagation() {} }),
    });
    return { init, resize, goHome, setBarShown, arrange };
  }
  root.AtlasMapDock = { create, STORE };
  if (typeof document !== 'undefined') {
    const start = () => {
      root.AtlasMapDock.instance = create();
      root.AtlasMapDock.instance.init();
      // The World shell waits for these menus and the zoom corner.
      root.AtlasWorldWorkspace?.start?.();
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this));
