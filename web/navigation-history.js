/* Session-local destinations. Back restores the app's existing controllers in
   place so that open documents, frames and Create drafts keep their owners. */
(function (root) {
  'use strict';
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

  function trail() {
    const entries = [];
    return {
      visit(route, dialogOpen = () => false) {
        // Closing a dialog ends that session. Going Back must never replay
        // the command (possibly a Save or Delete) that originally opened it.
        while (entries.at(-1)?.dialog && entries.at(-1).dialog !== route.dialog
            && !dialogOpen(entries.at(-1).dialog)) entries.pop();
        // The opening picture and its first real layer are one destination.
        // A subsequent deliberate layer switch still gets its own entry.
        const last = entries.at(-1);
        // Choosing a world replaces the empty desk. It can't be restored
        // independently once a document is open.
        if (route.tab === 'dossier' && route.world && last?.tab === 'dossier'
            && !last.world && !last.dialog && !last.title && !route.dialog) {
          entries[entries.length - 1] = route;
          return;
        }
        if (route.tab === 'studio' && route.layer && last?.tab === 'studio'
            && last.world === route.world && last.layer === null) last.layer = route.layer;
        if (!same(last, route)) entries.push(route);
      },
      current: () => entries.at(-1),
      previous: () => entries.at(-2),
      arrive(route) {
        entries.pop();
        if (!same(entries.at(-1), route)) entries[entries.length - 1] = route;
      },
    };
  }

  function mount({doc, state, actions, panels, gazetteer, frames, title, flush, library, discover}) {
    const win = doc.defaultView, byId = id => doc.getElementById(id);
    const button = byId('app-back'), home = button.parentElement;
    const stack = trail();
    const readingPositions = new WeakMap();
    // Search, scrolling and row focus belong to a visit. They never add
    // steps to Back. Capture before the rail or a modal takes focus.
    const bookmarks = new WeakMap();
    function remember() {
      const route = stack.current();
      if (busy || !route || route.dialog || route.title) return;
      const owner = route.tab === 'archive' ? library : route.tab === 'discover' ? discover : null;
      if (owner && byId('tab-' + route.tab)?.classList.contains('active')) {
        bookmarks.set(route, owner.bookmark(bookmarks.get(route)));
      }
    }
    const dossier = byId('dossier-content');
    const shelves = ['world-collection', 'trash-section'];
    const panelApi = win.AtlasWorldPanelManager;
    const panelIds = Object.values(panelApi.WORLD_PANEL_ZONES).flat();
    const esc = win.CSS.escape;
    const visible = node => Boolean(node?.getClientRects().length);
    const modalSelector = 'dialog[open], [role="dialog"][aria-modal="true"]:not([hidden],.hidden)';
    const selected = '[role="tab"][aria-selected="true"], [data-settings-section][aria-current="page"], [aria-current="step"]';
    const watched = '.tab-view,#library-details,#create-start,dialog,[role="dialog"],[role="tab"],[data-settings-section],[data-create-go],'
      + '[data-region-go],.ring-step,.codex-link,#continent-stage,#continent-dossier,#title-screen,'
      + [...shelves, ...panelIds].map(id => '#' + id).join(',');
    let busy = false, scheduled = false, armed = false;
    const editedFields = new Set();

    function topDialog() {
      const eligible = node => node?.id && node.id !== 'title-screen' && node.id !== 'back-confirm'
        && !node.inert && visible(node);
      // The innermost open dialog holding focus already wins. On a busy SVG
      // timeline, walking the whole document to rediscover it stalled zoom.
      const focused = doc.activeElement?.closest(modalSelector);
      if (eligible(focused)) return focused;
      const open = [...doc.querySelectorAll(modalSelector)].filter(eligible);
      return open.findLast(node => node.contains(doc.activeElement)) || open.at(-1);
    }

    function selectedControls(area) {
      return [...area.querySelectorAll(selected)].filter(visible).map(node => {
        if (node.id) return '#' + esc(node.id);
        if (node.closest('[data-ring-step]')) return '[data-ring-step="' + esc(node.closest('[data-ring-step]').dataset.ringStep) + '"] button';
        // Discover owns its shelf and query. Its featured recommendations
        // also control the same grid, and replaying one replaces the search.
        if (node.hasAttribute('data-discover-shelf')) return null;
        for (const key of ['data-settings-section', 'data-side-tab', 'aria-controls']) {
          if (node.hasAttribute(key)) return node.tagName.toLowerCase() + '[' + key + '="' + esc(node.getAttribute(key)) + '"]';
        }
        return null;
      }).filter(Boolean);
    }

    function capture() {
      const area = doc.querySelector('.tab-view.active');
      const tab = area?.id.slice(4) || 'archive';
      const dialog = topDialog();
      const route = {tab, world: tab === 'archive' || tab === 'explorer' ? null : state.activeWorldId || null};
      if (title.isShown()) route.title = true;
      if (dialog) route.dialog = dialog.id;
      const scope = dialog || area;
      if (scope && !route.title) route.controls = selectedControls(scope);
      if (tab === 'archive') route.shelves = shelves.filter(id => byId(id)?.open);
      if (tab === 'explorer') {
        route.path = area.dataset.createPath || null;
        if (area.dataset.createRouteState === 'asking') {
          route.question = area.dataset.createAskingPath || 'path';
          if (byId('create-start')?.classList.contains('showing-earth')) route.earth = true;
        }
        else if (area.dataset.createRouteState === 'manual') route.manual = true;
      }
      if (tab === 'dossier') {
        if (route.world === state.quietWorldId) route.world = null;
        route.view = state.activeCodexView;
        if (route.view === 'world') route.section = state.codexWorldSection || '';
        if (route.view === 'gazetteer') route.entry = gazetteer.view?.entryId || null;
        if (route.view === 'lands') route.land = state.activeLandRegionId || null;
      }
      if (tab === 'studio') {
        const maps = win.AtlasContinentMaps?.instance;
        const place = maps?.current();
        route.map = place ? {number: place.number, region: place.region, level: place.level, home: place.home} : null;
        route.layer = state.activeLayer;
        route.panels = panelIds.filter(id => panels.worldPanelIsOpen(id));
        route.pin = panels.pinnedPanel();
        if (route.panels.includes('lore-feature-card')) route.feature = state.activeLoreFeatureId;
        if (route.panels.includes('cell-inspector')) route.cell = state.reportPlace;
        if (route.map) route.card = byId('continent-dossier')?.dataset.feature || null;
      }
      if (frames.tabFor(tab)) route.frame = frames.loadedAddress(tab);
      return route;
    }

    /* The Back is carried into a dialog as a fixed control. A transformed
       host (the centred App settings panel) is its containing block, so the
       clearance is measured from the host's own left edge. Only a heading
       the button actually covers earns the clearance. */
    let carrier = null, sizes = null;
    function clearHeading(host) {
      if (!host || host === home || host === doc.body) return;
      const box = host.getBoundingClientRect?.();
      const back = button.getBoundingClientRect?.();
      const ids = (host.getAttribute?.('aria-labelledby') || '').split(/\s+/).filter(Boolean);
      const title = ids.map(id => byId(id)).find(node => node && visible(node))
        || [...(host.querySelectorAll?.('h1, h2, h3') || [])]
          .find(node => visible(node) && !node.closest('#app-back'));
      // Measure the heading's container, whose left edge the clearance
      // padding does not move; measuring the title itself would remove the
      // clearance on the next frame because the padding had just moved it.
      const head = title
        ? (title.closest('.modal-head, .panel-title-row, .app-settings-head, header') || title)
        : null;
      const headBox = head?.getBoundingClientRect?.();
      const covers = Boolean(box && back && headBox && back.right > headBox.left
        && back.left < headBox.right && back.bottom > headBox.top && back.top < headBox.bottom);
      if (covers) {
        host.style?.setProperty('--back-clear', Math.ceil(back.right - box.left) + 'px');
        host.setAttribute?.('data-back-clear', '');
      } else {
        host.style?.removeProperty?.('--back-clear');
        host.removeAttribute?.('data-back-clear');
      }
    }
    /* A dialog can open a frame after navigation-history's record (its host
       is still hidden when the first measurement runs), and a window resize
       moves both boxes. Re-measure the next few frames and on resize. */
    function clearHeadingSoon(host) {
      let tries = 0;
      const run = () => {
        if (button.parentElement !== host) return;
        clearHeading(host);
        if (++tries < 5) win.requestAnimationFrame?.(run);
      };
      win.requestAnimationFrame?.(run);
    }

    function picking(route) {
      return route.tab === 'studio' && !route.dialog && !route.title
        && win.AtlasWorldWorkspaceController?.activePick?.();
    }

    function backHint(route) {
      const previous = stack.previous();
      const translate = (key, values) => win.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
      if (!route.dialog && state.campaignPlayerMode) return translate('Exit player view');
      const generic = translate('Return to the previous view in this session.');
      if (!previous || previous.title || previous.dialog || route.dialog
          || previous.tab === route.tab || picking(route)) return generic;
      const name = doc.querySelector(`.tab-btn[data-tab="${esc(previous.tab)}"]`)?.getAttribute('aria-label')
        || (previous.tab === 'tabletop' ? translate('Tabletop')
          : previous.tab === 'settlement' ? translate('City builder') : '');
      return name ? translate('Back to {name}, the previous view in this session.', {name}) : generic;
    }

    function paint(route) {
      // Native modal dialogs make the rail inert. Carry the same control
      // into their top layer, anchored to the rail's position.
      const dialog = route.dialog ? byId(route.dialog) : null;
      // A panel docked on the map is a dialog that leaves the rail in reach.
      const docked = dialog?.tagName === 'DIALOG' && !dialog.matches(':modal');
      const layer = dialog ? (docked ? null : dialog) : route.title ? byId('title-screen') : null;
      const host = layer || (visible(home) ? home : doc.body);
      if (button.parentElement !== host) {
        if (button.parentElement === home && visible(button)) {
          const rect = button.getBoundingClientRect();
          button.style.setProperty('--back-left', rect.left + 'px');
          button.style.setProperty('--back-top', rect.top + 'px');
        }
        host.append(button);
      }
      button.classList.toggle('is-over-dialog', host !== home);
      const hint = backHint(route);
      button.setAttribute('data-tip', hint);
      button.setAttribute('aria-description', hint);
      const showingDetails = route.tab === 'archive' && !byId('library-details')?.hidden;
      button.disabled = (!showingDetails && !stack.previous() && !picking(route) && !state.campaignPlayerMode) || busy;
      button.hidden = Boolean(route.title && !route.dialog && !stack.previous());
      clearHeading(host);
      watchHeading(host === home || host === doc.body ? null : host);
    }
    /* A centred dialog that fills in after it opens grows upward, and its
       heading can move under the Back that stood clear of it. */
    function watchHeading(host) {
      if (host) clearHeadingSoon(host);
      if (host === carrier) return;
      carrier = host;
      sizes ||= win.ResizeObserver ? new win.ResizeObserver(() => { if (carrier) clearHeadingSoon(carrier); }) : null;
      sizes?.disconnect();
      if (host) sizes?.observe(host);
    }
    win.addEventListener?.('resize', () => {
      const hostNow = button.parentElement;
      if (hostNow && hostNow !== home && hostNow !== doc.body) clearHeadingSoon(hostNow);
    });

    function record() {
      if (busy) return;
      const route = capture();
      for (const field of editedFields) {
        const dialog = field.closest('dialog,[role="dialog"]');
        if (!field.isConnected || (dialog && !visible(dialog))) editedFields.delete(field);
      }
      stack.visit(route, id => visible(byId(id)));
      paint(route);
      if (!armed && stack.previous()) {
        // A same-document entry catches the platform's native Back gesture
        // before the browser unloads the app. Re-arm it even after Cancel.
        if (!win.history.state?.cartovoxBack) win.history.pushState({cartovoxBack: true}, '');
        armed = true;
      }
    }
    function schedule() {
      if (busy || scheduled) return;
      scheduled = true;
      win.requestAnimationFrame(() => { scheduled = false; record(); });
    }
    function owner(node) { return node?.closest('dialog,[role="dialog"],.tab-view'); }
    doc.addEventListener('input', event => {
      const scope = owner(event.target);
      if (event.target.closest('#library-shelf-tools, #tab-discover')) return;
      if (scope && event.isTrusted && event.target.matches('textarea,input:not([type="search"]),select,[contenteditable]')) editedFields.add(event.target);
    }, true);

    async function restore(route, from) {
      if (from.dialog && route.dialog !== from.dialog) {
        const dialog = byId(from.dialog);
        const closer = dialog.querySelector('[data-panel-close], [data-close-manual], .close-modal');
        if (closer) closer.click();
        else if (dialog.requestClose) dialog.requestClose();
        else return false;
        if (visible(dialog)) return false;
      }
      if (from.title && !route.title) title.leave();
      if (route.world && route.world !== state.activeWorldId) {
        await actions.loadWorldIntoStudio(route.world, {restoreTab: false});
        if (state.activeWorldId !== route.world) return false;
      }
      if (route.frame && route.frame !== frames.loadedAddress(route.tab)) {
        if (!await frames.open(route.frame)) return false;
      } else if (route.tab !== from.tab) await actions.switchTab(route.tab);
      if (route.title) { title.show(); return true; }
      const area = byId('tab-' + route.tab);
      if (!area?.classList.contains('active')) return false;
      if (route.tab === 'archive') {
        for (const id of shelves) byId(id).open = route.shelves.includes(id);
        if (!route.dialog && route.tab !== from.tab) library.restore(bookmarks.get(route), from.world);
      }
      if (route.tab === 'discover' && !route.dialog && bookmarks.has(route)) {
        await discover.restore(bookmarks.get(route));
      }
      if (route.tab === 'studio') {
        const maps = win.AtlasContinentMaps?.instance;
        if (!same(capture().map, route.map)) {
          if (route.map?.region) await maps.openRegion(route.map.region, route.map.level, {home: route.map.home});
          else if (route.map) await maps.openContinent(route.map.number);
          else maps?.close();
        }
        if (route.layer && state.activeLayer !== route.layer) await actions.selectMapView(route.layer);
        if (route.map && route.card !== byId('continent-dossier')?.dataset.feature) {
          if (route.card) await maps.openCard(route.card);
          else maps.closeCard();
        }
        for (const id of panelIds) {
          if (id === 'map-measure-panel') {
            // Measure owns the map's pointer mode as well as the panel.
            const enabled = route.panels.includes(id);
            if (enabled !== state.mapMeasureEnabled) actions.setMapMeasureEnabled(enabled, { pause: !enabled });
          } else if (panels.worldPanelIsOpen(id) && !route.panels.includes(id)) panels.hideWorldPanel(id);
        }
        for (const id of route.panels) {
          if (id === 'lore-feature-card' && route.feature) actions.openLoreFeature?.(route.feature);
          else if (id === 'cell-inspector' && route.cell) await actions.inspectMapCell(route.cell.latitude, route.cell.longitude);
          else if (!panels.worldPanelIsOpen(id)) {
            const control = byId(panelApi.WORLD_PANEL_CONTROLS[id]);
            if (control) control.click();
            else panels.showWorldPanel(id);
          }
          if (id === route.pin) panels.setPinnedPanel(id);
        }
      }
      if (route.tab === 'dossier') {
        if (state.activeCodexView !== route.view) {
          await actions.openCodexView(route.view, {section: route.section || ''});
        } else if (route.view === 'world' && state.codexWorldSection !== route.section) {
          await actions.openCodexView('world', {section: route.section || ''});
        }
        if (route.view === 'gazetteer' && route.entry !== gazetteer.view?.entryId) {
          if (route.entry) await gazetteer.open(route.entry);
          else gazetteer.back();
        }
        if (route.view === 'lands' && route.land !== state.activeLandRegionId) {
          state.activeLandRegionId = route.land;
          actions.renderActiveCodexView();
        }
      }
      if (route.tab === 'explorer' && !route.dialog) {
        if (route.question) {
          const earth = byId('create-start-earth');
          actions.openCreateRouteChooser(route.question === 'path' ? '' : route.question);
          if (Boolean(route.earth) !== (earth?.getAttribute('aria-expanded') === 'true')) earth?.click();
          return true;
        }
        if (area.dataset.createRouteState === 'asking') {
          const resume = byId('create-start-resume');
          if (resume && !resume.hidden) resume.click();
          else if (route.manual) actions.skipCreateRoute();
        }
        if (route.path && route.path !== area.dataset.createPath) await win.AtlasCreateWorkspaceController?.chooseSegment(route.path);
      }
      const scope = route.dialog ? byId(route.dialog) : area;
      for (const selector of route.controls || []) {
        const target = scope?.querySelector(selector);
        if (target && !target.matches(selected) && !target.disabled) target.click();
      }
      if (dossier && readingPositions.has(route)) dossier.scrollTop = readingPositions.get(route);
      return true;
    }

    function confirmLeave() {
      const question = byId('back-confirm');
      question.returnValue = 'stay';
      return new Promise(resolve => {
        question.addEventListener('close', () => resolve(question.returnValue === 'back'), {once: true});
        question.showModal();
      });
    }

    function dismissMenu() {
      const popup = doc.querySelector('.library-popover:popover-open');
      if (popup) {
        popup.hidePopover();
        doc.querySelector(`[popovertarget="${popup.id}"]`)?.focus({preventScroll:true});
        return true;
      }
      const scope = topDialog() || doc.querySelector('.tab-view.active');
      const menu = [...(scope?.querySelectorAll('details[open]') || [])].reverse()
        .find(item => visible(item) && item.querySelector(':scope > .map-dock-popover, :scope > summary[aria-haspopup], :scope > [role="menu"]'));
      if (menu) {
        menu.open = false;
        menu.querySelector('summary')?.focus({preventScroll:true});
        return true;
      }
      const trigger = [...doc.querySelectorAll('[data-card-more][aria-expanded="true"], #home-start-shapes[aria-expanded="true"], .world-chip-button[aria-expanded="true"]')].find(visible);
      if (!trigger) return false;
      trigger.click();
      trigger.focus({preventScroll:true});
      return true;
    }

    async function back() {
      if (busy) return;
      if (dismissMenu()) return;
      const current = capture();
      if (!current.dialog && current.tab === 'archive' && library.closeDetails()) {
        record();
        return;
      }
      // A presentation covers the app. Leaving it returns to the same
      // campaign before another Back can change the workspace behind it.
      if (!current.dialog && state.campaignPlayerMode) {
        actions.setCampaignPlayerMode(false);
        record();
        return;
      }
      if (picking(current) && win.AtlasWorldWorkspaceController.endPick()) {
        record();
        return;
      }
      record();
      const route = stack.previous();
      if (!route) return;
      const from = capture();
      const scope = byId(from.dialog || 'tab-' + from.tab);
      busy = true;
      try {
        let saved = false;
        try { saved = await flush(); } catch { /* ask before leaving */ }
        const leavingForm = from.dialog !== route.dialog || !from.dialog;
        const changingWorld = route.world && route.world !== state.activeWorldId;
        const leavingEdits = [...editedFields].some(field => changingWorld || (leavingForm && scope?.contains(field)));
        if ((!saved || leavingEdits) && !await confirmLeave()) return;
        if (await restore(route, from)) {
          // Changing tabs can leave a live form hidden. Its fields still
          // need protection if a later Back replaces the open world.
          if (changingWorld) editedFields.clear();
          stack.arrive(capture());
        }
      } finally {
        busy = false;
        record();
      }
    }
    button.addEventListener('click', back);
    doc.addEventListener('keydown', event => {
      if (event.altKey && event.key === 'ArrowLeft' && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) void back();
      }
    }, true);
    doc.addEventListener('mouseup', event => {
      if (event.button === 3) { event.preventDefault(); void back(); }
    }, true);
    doc.addEventListener('mousedown', event => { if (event.button === 3) event.preventDefault(); }, true);
    doc.addEventListener('auxclick', event => { if (event.button === 3) event.preventDefault(); }, true);
    win.addEventListener('popstate', () => {
      if (!armed || win.history.state?.cartovoxBack) return;
      win.history.pushState({cartovoxBack: true}, '');
      void back();
    });
    doc.addEventListener('atlas:campaign-rendered', schedule);
    doc.addEventListener('pointerdown', remember, true);
    doc.addEventListener('focusin', remember, true);
    doc.addEventListener('click', remember, true);
    doc.addEventListener('click', schedule, true);
    byId('tab-archive')?.querySelector('.page')?.addEventListener('scroll', remember);
    byId('tab-discover')?.addEventListener('scroll', remember);
    byId('discover-search')?.addEventListener('input', remember);
    byId('library-search')?.addEventListener('input', remember);
    doc.addEventListener('change', schedule, true);
    doc.addEventListener('load', event => { if (event.target.tagName === 'IFRAME') schedule(); }, true);
    new win.MutationObserver(changes => {
      if (changes.some(c => c.target.matches(watched) || c.attributeName === 'data-title-screen')) schedule();
    }).observe(doc.documentElement, {subtree: true, attributes: true,
      attributeFilter: ['class','hidden','open','aria-selected','aria-current','data-feature','data-create-view','data-create-route-state','data-create-asking-path','data-title-screen']});
    // Compendium navigation can complete asynchronously or from a linked name.
    // Store offsets per visit without turning scrolling into navigation.
    dossier?.addEventListener('scroll', () => {
      const route = stack.current();
      if (!busy && route?.tab === 'dossier' && route.view === state.activeCodexView
          && route.world === state.activeWorldId && visible(dossier)) {
        readingPositions.set(route, dossier.scrollTop);
      }
    });
    if (dossier) new win.MutationObserver(schedule).observe(dossier, {childList: true});
    record();
    return {back};
  }
  const api = {mount, trail};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasNavigationHistory = api;
})(globalThis);
