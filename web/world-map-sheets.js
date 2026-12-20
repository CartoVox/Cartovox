/* Shortcuts on the movable World task strip. The original map tools still
   own their actions, shortcuts, scope, visibility and disabled states. */
(function worldMapSheets() {
  'use strict';

  // One row per region. Prefer the finest current build, then a stale
  // but openable build. Never offer a partly built level as complete.
  function regionLevel(levels) {
    return [...levels].reverse().find(level => level.status === 'generated')
      || [...levels].reverse().find(level => level.open)
      || levels.find(level => level.status !== 'not_generated') || levels[0];
  }

  // The toolbar can float halfway down the map. Keep the larger free
  // band above or below it, even after moving the strip or the scale.
  function freeBand(top, bottom, pieces) {
    let edge = top;
    let best = { top, height: 0 };
    for (const piece of [...pieces, { top: bottom, bottom }].sort((a, b) => a.top - b.top)) {
      if (piece.top - edge > best.height) best = { top: edge, height: piece.top - edge };
      edge = Math.max(edge, piece.bottom);
      if (edge >= bottom) break;
    }
    return best;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { regionLevel, freeBand };
    return;
  }

  const byId = id => document.getElementById(id);
  const t = key => window.AtlasInterfaceLanguage?.t(key) ?? key;
  const world = () => window.AtlasHelpers.appState().activeWorldId;
  const maps = byId('btn-submaps');
  const tools = byId('btn-tool-sheet');
  function make(tag, text = '') {
    const element = document.createElement(tag);
    element.textContent = text;
    if (tag === 'button') element.type = 'button';
    return element;
  }

  const sheet = make('section');
  sheet.id = 'world-map-sheet';
  sheet.hidden = true;
  const header = make('header');
  const title = make('h2');
  title.id = 'world-map-sheet-title';
  sheet.setAttribute('aria-labelledby', title.id);
  const dismiss = make('button');
  const content = make('div');
  content.className = 'map-sheet-content';
  header.append(title, dismiss);
  sheet.append(header, content);
  byId('tab-studio').append(sheet);

  let opener = null;
  let request = null;
  const pieces = ['world-task-rail', 'map-dock', 'map-dock-corner', 'map-distance-scale', 'map-layer-legend'];
  function place() {
    if (!opener) return;
    const area = byId('map-viewport').getBoundingClientRect();
    const rail = byId('world-task-rail').getBoundingClientRect();
    const width = Math.min(area.width - 16, opener === maps ? 420 : 970);
    const left = opener === maps ? Math.min(rail.left, area.right - width - 8)
      : area.left + (area.width - width) / 2;
    const obstacles = pieces.map(id => byId(id)?.getBoundingClientRect())
      .filter(box => box?.height && box.right > left && box.left < left + width);
    const band = freeBand(area.top, area.bottom, obstacles);
    Object.assign(sheet.style, { left: left + 'px', width: width + 'px',
      top: (band.top + 6) + 'px', maxHeight: (band.height - 12) + 'px' });
  }

  const resize = new ResizeObserver(place);
  function close(restore = true) {
    if (!opener) return;
    request?.abort();
    resize.disconnect();
    sheet.hidden = true;
    opener.setAttribute('aria-expanded', 'false');
    if (restore) opener.focus({ preventScroll: true });
    opener = null;
  }

  function shortcut(control) {
    if (!control || control.hidden || control.classList.contains('hidden')
        || getComputedStyle(control).display === 'none') return null;
    const label = control.cloneNode(true);
    label.querySelectorAll('svg, .hint-mark, .ui-tip, .world-dock-label-short, kbd').forEach(node => node.remove());
    const button = make('button', label.textContent.trim() || control.getAttribute('aria-label'));
    button.dataset.sheetTool = control.id;
    button.disabled = control.disabled;
    button.title = control.dataset.tip || control.title;
    if (control.hasAttribute('aria-pressed')) button.setAttribute('aria-pressed', control.getAttribute('aria-pressed'));
    button.onclick = () => {
      close();
      control.click();
    };
    return button;
  }

  function showTools() {
    const { TOOL_GROUPS, TOOL_FOOTER } = window.AtlasWorldWorkspace;
    content.replaceChildren();
    for (const group of TOOL_GROUPS) {
      const ids = group.title === 'Artwork' ? ['btn-open-sculptor', ...group.ids] : group.ids;
      const buttons = ids.map(id => shortcut(byId(id))).filter(Boolean);
      if (!buttons.length) continue;
      const section = make('section');
      section.append(make('h3', t(group.title)), ...buttons);
      content.append(section);
    }
    for (const id of TOOL_FOOTER) {
      const report = shortcut(byId(id));
      if (report) header.insertBefore(report, dismiss);
    }
    const more = document.querySelector('[data-depth-more="tools"]');
    if (more) {
      const toggle = make('button', more.textContent);
      toggle.onclick = () => {
        more.click();
        open(tools);
      };
      header.insertBefore(toggle, dismiss);
    }
  }

  async function showMaps(signal) {
    const id = world();
    const viewer = window.AtlasContinentMaps.instance;
    const regions = window.AtlasRegionMaps;
    content.replaceChildren(make('p', t('Loading…')));
    const read = async url => {
      const response = await fetch(url, { signal });
      const data = await response.json();
      return response.ok && !data.needs_update ? data : null;
    };
    const [land, areas] = await Promise.all([
      read(`/api/worlds/${encodeURIComponent(id)}/continents`).catch(() => null),
      read(`/api/worlds/${encodeURIComponent(id)}/region-maps`).catch(() => null),
    ]);
    if (signal.aborted || world() !== id) return;
    content.replaceChildren();
    function row(name, detail, status, action) {
      const item = make(action ? 'button' : 'div');
      item.className = 'map-sheet-row';
      item.dataset.status = status;
      item.append(make('strong', name), make('span', detail));
      if (action) item.onclick = () => {
        close();
        if (world() === id) action();
      };
      content.append(item);
    }
    if (!land) content.append(make('p', t('The continents could not be read.')));
    if (land?.continents?.length) content.append(make('h3', t('Continent maps')));
    for (const entry of land?.continents || []) {
      const card = window.AtlasContinentMaps.cardModel(entry);
      const cell = regions.cellText(entry.levels.standard.cell_km);
      row(card.name, [cell, card.statusLabel].join(' · '), card.status,
        card.actions.some(action => action.action === 'open') && (() => viewer.openContinent(card.number)));
    }
    if (!areas) content.append(make('p', t('The region maps could not be read.')));
    if (areas?.regions?.length) content.append(make('h3', t('Region maps')));
    for (const [index, entry] of (areas?.regions || []).entries()) {
      const card = regions.cardModel(entry, index);
      const level = regionLevel(card.levels);
      row(card.name, [level.name, level.cell, level.statusLabel].join(' · '), level.status,
        level.open && (() => viewer.openRegion(card.id, level.level)));
    }
    if (!content.childElementCount) content.append(make('p', t('No submaps yet.')));
    const manage = shortcut(byId('btn-continents'));
    if (manage) content.append(manage);
  }

  function open(button) {
    close(false);
    opener = button;
    opener.setAttribute('aria-expanded', 'true');
    sheet.hidden = false;
    sheet.classList.toggle('tool-sheet', button === tools);
    title.textContent = t(button === tools ? 'Tool sheet' : 'Submaps');
    dismiss.textContent = t('Close');
    dismiss.dataset.tip = t('Dismiss this list and return to the map.');
    header.replaceChildren(title, dismiss);
    request = new AbortController();
    if (button === tools) showTools();
    else showMaps(request.signal);
    content.scrollTop = 0;
    place();
    for (const id of [...pieces, 'map-viewport']) {
      const node = byId(id);
      if (node) resize.observe(node);
    }
    dismiss.focus({ preventScroll: true });
  }

  for (const button of [maps, tools]) button.onclick = () => opener === button ? close() : open(button);
  dismiss.onclick = () => close();
  document.addEventListener('pointerdown', event => {
    if (opener && !sheet.contains(event.target) && !opener.contains(event.target)) close(false);
  }, true);
  window.addEventListener('keydown', event => {
    if (!opener) return;
    if (event.key === 'F9') return close(false);
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopImmediatePropagation();
    close();
  }, true);
  window.addEventListener('atlas:workspace-changed', () => close(false));
  window.addEventListener('atlas:interface-language-changed', () => close());
  window.addEventListener('atlas:preferences-changed', () => close());
}());
