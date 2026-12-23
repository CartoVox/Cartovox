/* The game engine terrain pack (world/engine_pack.py): a dialog choosing the
   engine, the heightmap's size and, for Unreal, its tiles, then the zip from
   the World map (…/export/engine-pack), a continent map
   (…/continent-engine-pack) or a region map (…/region-engine-pack).
   Opened from the World map's Export menu (#btn-dl-engine-pack) and from a
   continent's or region's Export menu (web/continent-maps.js). */
(function attach(root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasEnginePack = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* Each engine's square heightmap sizes and the one chosen first, as the
     server takes them (world/engine_pack.py ENGINES). */
  const ENGINES = {
    unity: {label: 'Unity', sizes: [513, 1025, 2049, 4097], size: 2049},
    unreal: {label: 'Unreal Engine', sizes: [505, 1009, 2017, 4033], size: 2017},
    godot: {label: 'Godot (Terrain3D)', sizes: [1024, 2048, 4096], size: 2048},
  };
  const TILES = [1, 2, 4];

  const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (values && name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, ch => (
    {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));

  let host = null;
  let target = null;

  /* The address of a pack: the open map, the engine, size and tiles. */
  function packUrl(map, engine, size, tiles) {
    const world = encodeURIComponent(map.worldId);
    const choice = `engine=${encodeURIComponent(engine)}&size=${encodeURIComponent(size)}`
      + (engine === 'unreal' && Number(tiles) > 1 ? `&tiles=${encodeURIComponent(tiles)}` : '');
    if (map.scope === 'region') {
      return `/api/worlds/${world}/region-engine-pack?region=${encodeURIComponent(map.region)}`
        + `&level=${encodeURIComponent(map.level || 'standard')}&${choice}`;
    }
    if (map.scope === 'continent') {
      return `/api/worlds/${world}/continent-engine-pack?number=${encodeURIComponent(map.number)}&${choice}`;
    }
    return `/api/worlds/${world}/export/engine-pack?${choice}`;
  }

  function node(id) { return host?.querySelector(`#engine-pack-${id}`); }

  function fillSizes() {
    const engine = ENGINES[node('engine').value] || ENGINES.unity;
    node('size').innerHTML = engine.sizes.map(size => `<option value="${size}"${size === engine.size ? ' selected' : ''}>`
      + `${escape(t('{size} × {size} samples', {size}))}</option>`).join('');
    node('tiles-field').hidden = node('engine').value !== 'unreal';
    if (node('tiles-field').hidden) node('tiles').value = '1';
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'engine-pack';
    host.className = 'engine-pack';
    host.setAttribute('aria-labelledby', 'engine-pack-title');
    host.innerHTML = `<div class="modal-head"><div><span class="eyebrow">${escape(t('Export'))}</span>
        <h2 id="engine-pack-title">${escape(t('Game engine pack'))}</h2></div>
        <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Game engine pack'))}">&times;</button></div>
      <div class="modal-body engine-pack-body">
        <p class="side-note" id="engine-pack-what"></p>
        <label><span>${escape(t('Engine'))}</span><select id="engine-pack-engine">${Object.entries(ENGINES).map(([key, row]) =>
    `<option value="${key}">${escape(t(row.label))}</option>`).join('')}</select></label>
        <label><span>${escape(t('Heightmap size'))}</span><select id="engine-pack-size"></select></label>
        <label id="engine-pack-tiles-field"><span>${escape(t('Tiles'))}</span><select id="engine-pack-tiles">${TILES.map(n =>
    `<option value="${n}">${escape(n === 1 ? t('One heightmap') : t('{n} × {n} tiles with shared edges', {n}))}</option>`).join('')}</select></label>
        <p class="side-note">${escape(t('A 16-bit RAW heightmap, splatmaps for rock, grass, sand and snow, a water mask, tree density, river splines, settlements and a README with the scale and import steps. Heights finer than the map’s own cells are read between them and add no relief.'))}</p>
      </div>
      <div class="modal-foot engine-pack-foot">
        <button type="button" class="btn btn-primary btn-sm" id="engine-pack-download">${escape(t('Download pack'))}</button>
        <p id="engine-pack-status" role="status" aria-live="polite"></p>
      </div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => close());
    host.addEventListener('cancel', event => { event.preventDefault(); close(); });
    node('engine').addEventListener('change', fillSizes);
    node('download').addEventListener('click', () => download(doc));
    return host;
  }

  function close() {
    if (host?.open) host.close();
    // An Export menu item folds away with its menu: then its menu's button.
    const opener = target?.opener;
    const shown = opener?.isConnected && opener.getClientRects?.().length;
    (shown ? opener : target?.menuButton)?.focus?.();
  }

  function download(doc) {
    if (!target) return;
    const engine = node('engine').value;
    const size = node('size').value;
    const link = doc.createElement('a');
    link.href = packUrl(target, engine, size, node('tiles').value);
    link.download = `${target.stem || 'terrain'}_${engine}_terrain_${size}.zip`;
    doc.body.appendChild(link);
    link.click();
    link.remove();
    node('status').textContent = t('Preparing the pack: it saves as soon as it is ready.');
  }

  /* Opens the dialog for a map: {document, worldId, scope ('world',
     'continent' or 'region'), number, region, level, name, disc (a disc
     world's own map), twoFaces (its pack holds both)}. */
  function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    const name = String(options.name || '');
    target = {...options, scope: options.scope || 'world', opener: doc.activeElement,
      menuButton: options.menuButton || null,
      stem: name.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')};
    // A disc world's own map is a region map, but the disc is the world.
    node('what').textContent = target.disc ? t('This disc’s ground, for Unity, Unreal Engine or Godot.') : {
      world: t('The World map’s ground, for Unity, Unreal Engine or Godot.'),
      continent: t('This continent’s ground, for Unity, Unreal Engine or Godot.'),
      region: t('This region’s ground, for Unity, Unreal Engine or Godot.'),
    }[target.scope] || '';
    if (target.twoFaces) {
      node('what').textContent += ` ${t('The pack holds both faces, each in its own folder: front and back.')}`;
    }
    node('status').textContent = '';
    fillSizes();
    if (!host.open) host.showModal?.();
    node('engine')?.focus?.();
    return host;
  }

  /* The World map's Export menu item. */
  function onDocumentClick(event) {
    const item = event.target?.closest?.('#btn-dl-engine-pack');
    if (!item) return;
    event.preventDefault();
    const state = globalThis.AtlasHelpers?.appState?.() || {};
    if (!state.activeWorldId) return;
    open({document: item.ownerDocument, worldId: state.activeWorldId, scope: 'world',
      name: state.activeWorldData?.export_stem || state.activeWorldId,
      menuButton: item.ownerDocument.getElementById('btn-export-dropdown')});
  }
  if (typeof document !== 'undefined') document.addEventListener('click', onDocumentClick);

  return {open, close, packUrl, ENGINES};
}));
