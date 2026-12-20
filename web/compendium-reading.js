/* Local reading state. No journal text, chapter text or answers are stored here. */
(function (root) {
  'use strict';
  const t = key => root.AtlasInterfaceLanguage?.t?.(key) || key;
  const read = (world, key) => {
    try {
      const value = JSON.parse(root.localStorage.getItem('cartovox.compendium.v1:' + world + ':' + key));
      if (Array.isArray(value)) return value;
    } catch (_) { /* private profile */ }
    return [];
  };
  function save(world, key, rows) {
    if (!world) return;
    try { root.localStorage.setItem('cartovox.compendium.v1:' + world + ':' + key, JSON.stringify(rows)); }
    catch (_) { /* reading should work without storage */ }
  }
  function edited(world, view, entry = '') {
    if (!view || !world) return;
    const others = read(world, 'edited').filter(row => row.view !== view || row.entry !== entry);
    save(world, 'edited', [{view, entry}, ...others].slice(0, 5));
  }
  function hasVisited(world) { return read(world, 'edited').length || read(world, 'visited').length; }
  function dismissed(world) { return new Set(read(world, 'dismissed')); }
  function dismiss(world, id, hide) {
    const ids = dismissed(world);
    if (hide) ids.add(id);
    else ids.delete(id);
    save(world, 'dismissed', [...ids]);
  }

  function mount(page, state, context, openView) {
    const doc = page.ownerDocument;
    const point = () => {
      const view = state.activeCodexView;
      const entry = view === 'lands' ? state.activeLandRegionId
        : view === 'gazetteer' ? context.activeEntry?.()
        : view === 'world' ? state.codexWorldSection : '';
      return JSON.stringify([view, entry || '', Boolean(state.codexSearchQuery)]);
    };
    // Key the passage by stable section id or heading and a paragraph index.
    // Keep a numeric fingerprint instead of persisting any of the author's prose.
    function marks() {
      let section = 0, offset = 0;
      const anchors = [];
      for (const el of page.querySelectorAll('h1,h2,h3,h4,p,li,[data-ms-section],.author-question-card')) {
        if (el.matches('h1,h2,h3,h4,[data-ms-section]')) {
          const name = el.dataset.msSection || el.id || el.firstChild?.textContent || '';
          section = 0;
          for (const char of name) section = (31 * section + char.codePointAt(0)) | 0;
          offset = 0;
        }
        anchors.push({el, key: section + '/' + offset++});
      }
      return anchors;
    }
    let route, frame, settled, saved, anchors, persist;
    function remember() {
      if (state.codexSearchQuery || !route || settled || page.clientHeight === 0 || point() !== route.key || state.activeWorldId !== route.world) return;
      const top = page.getBoundingClientRect().top;
      let passage;
      anchors ||= marks();
      for (const mark of anchors) {
        const box = mark.el.getBoundingClientRect();
        if (!box.height) continue;
        if (box.top > top + 1) break;
        passage = {id: mark.key, offset: (top - box.top) / box.height};
      }
      saved = {...route, passage, y: page.scrollTop};
      clearTimeout(persist);
      persist = setTimeout(flush, 200);
    }
    function flush() {
      if (!saved) return;
      const {world, key} = saved;
      save(world, 'places', [saved, ...read(world, 'places').filter(row => row.key !== key)].slice(0, 64));
      saved = null;
    }
    function restore() {
      if (!state.activeWorldId || !page.clientHeight) return;
      flush();
      route = {key: point(), world: state.activeWorldId};
      const old = read(route.world, 'places').find(row => row.key === route.key);
      if (!old?.y) return;
      cancelAnimationFrame(frame);
      settled = true;
      // The shared Back action first restores its raw pixel coordinate.
      // Resolve again once the text has wrapped at the current reading size.
      frame = requestAnimationFrame(() => {
        if (point() === route.key && state.activeWorldId === route.world && page.clientHeight) {
          const el = old.passage && marks().find(mark => mark.key === old.passage.id)?.el;
          const box = el?.getBoundingClientRect();
          page.scrollTop = box?.height ? page.scrollTop + box.top - page.getBoundingClientRect().top
            + old.passage.offset * box.height : old.y;
        }
        settled = false;
      });
    }
    const mutations = new MutationObserver(() => {
      anchors = null;
      if (route?.key !== point() || route?.world !== state.activeWorldId) restore();
      if (state.activeCodexView === 'overview') {
        // The index can finish after the first render. Keep titles in
        // memory only and look them up again after a rename.
        for (const button of page.querySelectorAll('.compendium-edited [data-entry]')) {
          const name = context.entryName?.(button.dataset.entry);
          if (name && button.textContent !== name) button.textContent = name;
        }
      }
    });
    mutations.observe(page, {childList:true, subtree:true});
    page.addEventListener('scroll', remember);
    root.addEventListener('pagehide', flush);
    function recent() {
      if (state.activeCodexView !== 'overview' || state.codexSearchQuery) return;
      const rows = read(state.activeWorldId, 'edited');
      const title = page.querySelector('h1');
      if (!rows.length || !title || page.querySelector('.compendium-edited')) return;
      const group = doc.createElement('section');
      group.className = 'compendium-edited';
      const heading = doc.createElement('h2');
      heading.textContent = t('Recently edited');
      group.append(heading);
      for (const {view, entry} of rows) {
        const link = [...doc.querySelectorAll('.codex-nav-link')].find(item => item.dataset.view === view);
        if (!link) continue;
        const button = doc.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-ghost btn-sm';
        if (entry) button.dataset.entry = entry;
        button.textContent = entry && context.entryName?.(entry) || link.textContent.trim();
        button.title = t('Open this edited page.');
        button.onclick = () => {
          if (entry && view === 'lore') context.openLore({entry});
          else if (entry) context.openGazetteer(entry);
          else openView(view);
        };
        group.append(button);
      }
      title.after(group);
    }
    return {
      rendered() {
        if (state.activeWorldId && state.activeCodexView !== 'overview') save(state.activeWorldId, 'visited', [true]);
        recent();
        if (point() !== route?.key || route?.world !== state.activeWorldId) restore();
      },
      dispose() {
        page.removeEventListener('scroll', remember);
        root.removeEventListener('pagehide', flush);
        cancelAnimationFrame(frame);
        clearTimeout(persist);
        flush();
        mutations.disconnect();
      },
    };
  }
  root.CartovoxReading = {mount, edited, dismiss, dismissed, hasVisited};
})(globalThis);
