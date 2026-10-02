/* The world map's controls share one measured bottom band. Existing controls
   are moved, preserving their controllers, keyboard behavior and saved state. */
(function (root) {
  'use strict';
  function create(doc = document, win = window) {
    let active = false, observer = null, timeline = null;
    const el = id => doc.getElementById(id);
    const make = (tag, name) => {
      const node = doc.createElement(tag);
      node.className = name;
      return node;
    };
    let hud, host, dock, readout, view, tools, viewMenu, toolMenu, toolList;
    let measure, fullscreen;
    function menu(label, id) {
      const details = make('details', 'map-dock-menu');
      details.id = id;
      const summary = make('summary', 'map-dock-trigger');
      summary.textContent = label;
      const panel = make('div', 'map-dock-popover');
      panel.setAttribute('aria-label', `${label} options`);
      details.append(summary, panel);
      return [details, panel];
    }
    function closeMenus(except = null, restore = false) {
      const explanation = el('map-resolution-explanation');
      if (except !== 'resolution' && explanation && !explanation.hidden) {
        explanation.hidden = true;
        const toggle = el('map-resolution-toggle');
        toggle.setAttribute('aria-expanded', 'false');
        toggle.textContent = 'What this means';
        if (restore) toggle.focus();
      }
      for (const details of [viewMenu, toolMenu]) {
        if (details !== except && details.open) {
          details.open = false;
          if (restore) details.querySelector('summary').focus();
        }
      }
      if (except) {
        el('export-dropdown-menu')?.classList.add('hidden');
        el('btn-export-dropdown')?.setAttribute('aria-expanded', 'false');
      }
    }
    function onClick(event) {
      if (!dock.contains(event.target)) closeMenus();
      // A tool closes the menu; the menu's own "More tools" entry
      // (surface-depth.js) only shows more of it, so the menu stays open.
      if (event.target.closest('.map-dock-tool-list button:not([data-depth-more])')) closeMenus(null, true);
    }
    function onKey(event) {
      if (event.key !== 'Escape' || (!viewMenu.open && !toolMenu.open && el('map-resolution-explanation')?.hidden !== false)) return;
      event.preventDefault();
      event.stopPropagation();
      closeMenus(null, true);
    }
    function resize() {
      if (!active) return;
      const strip = host.querySelector('.map-timeline');
      if (strip && strip !== timeline) { timeline = strip; observer?.observe(strip); }
      host.style.setProperty('--map-timeline-clearance', `${Math.ceil(timeline?.getBoundingClientRect().height || 0) + 24}px`);
      const compact = host.clientWidth < 800;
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
      // Right-edge tools clear only the stable command dock. The World card
      // also clears the variable reading stack. Keeping those measurements
      // separate prevents a class legend from resizing the map library.
      const layout = host.closest('.studio-layout');
      if (layout) {
        const hostBox = host.getBoundingClientRect();
        const dockBox = dock.getBoundingClientRect();
        const hudBox = hud.getBoundingClientRect();
        // A compact inspection can take the whole map surface and hide the
        // dock with it. A hidden dock has nothing to clear; measuring its
        // empty box would push every sheet off the top of the screen.
        const shown = dockBox.width > 0 && dockBox.height > 0;
        // Popovers that must leave the dock's column (compact widths) are
        // fixed to the window, so they need the dock's height in window
        // terms, whatever the dock is holding at this width.
        host.style.setProperty('--map-dock-clearance', shown
          ? `${Math.max(0, Math.ceil((win.innerHeight || 0) - dockBox.top)) + 8}px`
          : '8px');
        const dockClearance = shown ? Math.max(
          0, Math.ceil(hostBox.bottom - hudBox.bottom + dockBox.height) + 12) : 0;
        const readoutClearance = shown ? Math.max(
          dockClearance, Math.ceil(hostBox.bottom - hudBox.top) + 12) : 0;
        layout.style.setProperty(
          '--world-bar-clearance', `${dockClearance}px`);
        const previous = layout.style.getPropertyValue?.('--world-readout-clearance');
        layout.style.setProperty(
          '--world-readout-clearance', `${readoutClearance}px`);
        // The Maps drawer sits on this clearance, so a legend that grows
        // raises the drawer's floor after the list was scrolled for the old
        // one -- and the map just pressed at the bottom of the list slid
        // under the legend. Say so, and the list scrolls it back into view.
        if (previous && previous !== `${readoutClearance}px`) {
          win.dispatchEvent?.(new (win.CustomEvent || CustomEvent)(
            'atlas:map-readout-resized'));
        }
      }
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
      dock = make('div', 'map-dock');
      const row = make('div', 'map-dock-actions');
      dock.appendChild(row);
      const badge = el('map-resolution-badge');
      if (badge) dock.prepend(badge);
      const exportGroup = el('btn-export-dropdown')?.closest('.dropdown-container');
      let viewPanel;
      [viewMenu, viewPanel] = menu('View', 'map-view-menu');
      const title = make('strong', 'map-dock-panel-title');
      title.textContent = 'Map appearance';
      viewPanel.appendChild(title);
      // All presentation controls remain the original DOM nodes.
      for (const node of [...view.children]) if (node !== exportGroup) viewPanel.appendChild(node);
      view.appendChild(viewMenu);
      if (exportGroup) view.appendChild(exportGroup);
      [toolMenu, toolList] = menu('Tools', 'map-tools-menu');
      toolList.classList.add('map-dock-tool-list');
      measure = el('btn-map-measure');
      fullscreen = tools.querySelector('.map-fullscreen-toggle');
      for (const button of [...tools.querySelectorAll(':scope > button')]) {
        if (!button.getAttribute('aria-label')) button.setAttribute('aria-label', button.textContent.trim());
        if (![measure, fullscreen].includes(button)) toolList.appendChild(button);
      }
      tools.insertBefore(toolMenu, tools.querySelector('.zoom-controls'));
      row.append(view, tools);
      hud.append(readout, dock);
      for (const details of [viewMenu, toolMenu]) details.addEventListener('toggle', () => {
        if (details.open) closeMenus(details);
      });
      el('btn-export-dropdown')?.addEventListener('click', () => closeMenus());
      el('map-resolution-toggle')?.addEventListener('click', () => closeMenus('resolution'));
      doc.addEventListener('click', onClick);
      doc.addEventListener('keydown', onKey, true);
      win.addEventListener('resize', resize);
      if (win.ResizeObserver) {
        observer = new win.ResizeObserver(resize);
        observer.observe(host);
        observer.observe(dock);
        observer.observe(readout);
        // The time strip is created only when first opened.
        new win.MutationObserver(resize).observe(host, { childList: true });
      }
      resize();
    }
    return { init, resize };
  }
  root.AtlasMapDock = { create };
  if (typeof document !== 'undefined') {
    const start = () => { root.AtlasMapDock.instance = create(); root.AtlasMapDock.instance.init(); };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this));
