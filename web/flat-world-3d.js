/* Explore in 3D on a flat world's or a ringworld's own map, and the Arch.

   * Tools › Explore in 3D opens the whole sheet as ground to fly over
     (web/flythrough.js, GET /api/worlds/<id>/flat-world/terrain3d), over the
     spot at the middle of the map as it is framed; a ringworld's floor is
     bent into its cylinder there (web/flythrough-ring.js), and a doughnut
     planet's sheet wrapped onto its torus (web/flythrough-torus.js).
   * Tools › View the Arch stands on a ringworld's floor at that spot and
     looks up: the ring rising from both horizons to meet overhead, the rim
     walls as lines, the shadow screens' night crossing it, the lamp.
   * The place inspector offers both at the cell it reads.
   * Leaving the 3D view centres the map on where the camera was.

   The ground wears the map's own picture, in any of its saved views; the
   world's settlements are its pins. Loads with the World workspace (three.js
   comes with the planet, fetched here when first needed). */
(function attachAtlasFlatWorld3d(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFlatWorld3d = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function flatWorld3dModule(root) {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? globalThis.__atlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* The saved maps the ground can wear (maps/<id>.png), the first the default. */
  const VIEWS = Object.freeze([
    { value: 'relief', label: 'Relief' }, { value: 'biomes', label: 'Biomes' },
    { value: 'realms', label: 'Realms' }, { value: 'koppen', label: 'Köppen climate' },
    { value: 'temperature', label: 'Temperature' }, { value: 'rain', label: 'Rainfall' },
  ]);
  /* A settlement's pin kind from its summary's first word. */
  const PLACE_KINDS = Object.freeze(['capital', 'city', 'town', 'village', 'hamlet']);

  /* A spot of the map's frame (shares, 0 the west and north edges) from a
     point of the map's layout, and back; a ringworld's map may be turned
     (its centre `turn` degrees east of the sheet's), so the sheet's share
     is the shown one moved by the turn, round the seam. */
  function shareFromLayout(point, rect, turn = 0, ring = false, tilt = 0) {
    let fx = (point.x - rect.left) / rect.width;
    let fy = (point.y - rect.top) / rect.height;
    if (ring) fx = ((fx + turn / 360) % 1 + 1) % 1;
    // A doughnut's map may be turned north to south too (`tilt` frame
    // degrees north at the middle, web/map-projection.js centreLatitude).
    if (tilt) fy = ((fy - tilt / 180) % 1 + 1) % 1;
    return { fx: Math.max(0, Math.min(1, fx)), fy: Math.max(0, Math.min(1, fy)) };
  }

  function layoutFromShare(share, rect, turn = 0, ring = false, tilt = 0) {
    const fx = ring ? ((share.fx - turn / 360) % 1 + 1) % 1 : share.fx;
    const fy = tilt ? ((share.fy + tilt / 180) % 1 + 1) % 1 : share.fy;
    return { x: rect.left + rect.width * fx, y: rect.top + rect.height * fy };
  }

  /* The point of the layout at the middle of the stage, for the map's zoom
     and pan (the inverse of web/map-workspace.js ``focusPoint``). */
  function stageCentre(stageWidth, stageHeight, zoom, pan) {
    const scale = zoom || 1;
    return { x: stageWidth / 2 - (pan?.x || 0) / scale, y: stageHeight / 2 - (pan?.y || 0) / scale };
  }

  /* The cell inspector's frame degrees as shares of the sheet. */
  function shareFromDegrees(lat, lon) {
    return { fx: Math.max(0, Math.min(1, (Number(lon) + 180) / 360)), fy: Math.max(0, Math.min(1, (90 - Number(lat)) / 180)) };
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    let world = null;
    let card = null;

    const ring = () => Boolean(card?.ringworld);
    const torus = () => Boolean(card?.torus);
    // Both loop east to west; a doughnut's north to south as well.
    const loops = () => ring() || torus();
    const turn = () => (loops() ? win.AtlasMapProjection?.centreLongitude?.() || 0 : 0);
    const tilt = () => (torus() ? win.AtlasMapProjection?.centreLatitude?.() || 0 : 0);
    const imageRect = () => {
      const image = el('active-map-img');
      return image && win.AtlasMapGeometry?.geoRectInLayout?.(image, null);
    };

    /* The spot at the middle of the map as it is framed now. */
    function viewCentre() {
      const rect = imageRect();
      const stage = el('map-container');
      const state = win.AtlasEditorBridge?.state;
      if (!rect || !stage || !state) return { fx: 0.5, fy: 0.5 };
      const point = stageCentre(stage.clientWidth, stage.clientHeight, state.mapZoom, state.mapPan);
      return shareFromLayout(point, rect, turn(), loops(), tilt());
    }

    /* The map centred on a spot again, at the zoom it had. */
    function frame(share, minZoom = 1, options) {
      const rect = imageRect();
      if (!rect || !share) return;
      const zoom = Math.max(minZoom, Number(win.AtlasEditorBridge?.state?.mapZoom) || 1);
      win.AtlasEditorBridge?.frameMapPoint?.(layoutFromShare(share, rect, turn(), loops(), tilt()), zoom, options);
    }

    function inspectedSpot() {
      const place = win.AtlasEditorBridge?.state?.reportPlace;
      return place ? shareFromDegrees(place.latitude, place.longitude) : null;
    }

    async function pictureOf(view, maxSide, signal, ringId = '') {
      const ringPart = ringId ? `&ring=${encodeURIComponent(ringId)}` : '';
      const url = `/api/worlds/${encodeURIComponent(world.id)}/file/maps/${encodeURIComponent(view)}.png?rev=`
        + encodeURIComponent(world.active_revision || '') + ringPart;
      const response = await win.fetch(url, { signal });
      if (!response.ok) throw new Error(t('The map’s picture could not be read.'));
      const bitmap = await win.createImageBitmap(await response.blob());
      const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
      const canvas = doc.createElement('canvas');
      canvas.width = Math.max(1, Math.round(bitmap.width * scale));
      canvas.height = Math.max(1, Math.round(bitmap.height * scale));
      canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      bitmap.close?.();
      return canvas;
    }

    async function placePins() {
      const response = await win.fetch(`/api/worlds/${encodeURIComponent(world.id)}/place-finder`);
      if (!response.ok) return [];
      const body = await response.json();
      const rows = (body.entries || []).filter(entry => entry.kind === 'cities' && entry.cell);
      rows.sort((a, b) => (b.facts?.population || 0) - (a.facts?.population || 0));
      return rows.map(entry => {
        const word = String(entry.subtitle || '').split(/[\s·]/)[0].toLowerCase();
        return { id: entry.id, name: entry.name, kind: PLACE_KINDS.includes(word) ? word : 'town', rank: 1,
          fx: (entry.cell.col + 0.5) / entry.cell.width, fy: (entry.cell.row + 0.5) / entry.cell.height };
      });
    }

    /* Explore in 3D over `share` of the sheet ({fx, fy}), in `mode`
       ('free', or 'arch' on a ringworld). */
    async function open({ mode = 'free', share = null, onReturnToSystem = null } = {}) {
      if (!world) return null;
      if (!win.THREE) await win.AtlasEditorBridge?.ensureWorkspace?.('planet');
      if (!win.THREE || !win.AtlasFlythrough || !world) return null;
      const opened = world;
      const activeRingId = card?.ring_system?.active_ring_id || world?.ring_system?.active_ring_id || '';
      const ringPart = activeRingId ? `&ring=${encodeURIComponent(activeRingId)}` : '';
      const start = { ...(share || viewCentre()), mode: ring() && mode === 'arch' ? 'arch' : 'free' };
      return win.AtlasFlythrough.open({
        kind: ring() ? 'ring' : torus() ? 'torus' : 'flat',
        title: card?.ring_system?.active_ring?.name || opened.name || (ring() ? t('Ringworld') : card?.torus ? t('Doughnut planet') : t('Flat world')),
        worldId: opened.id,
        mode: start.mode,
        start,
        view: 'relief',
        views: VIEWS.map(row => ({ ...row })),
        async loadGround({ nodes, signal }) {
          const response = await win.fetch(`/api/worlds/${encodeURIComponent(opened.id)}/flat-world/terrain3d?nodes=${nodes}${ringPart}`, { signal });
          if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            throw new Error(body.error || t('The ground could not be loaded.'));
          }
          return response.arrayBuffer();
        },
        loadPicture: ({ view, maxSide, signal }) => pictureOf(view || 'relief', maxSide, signal, activeRingId),
        // The saved maps that paint the river cells (world/flat_world.py
        // draw_maps): the viewer gives them back to the ground beside them.
        paintsRivers: view => view === 'relief' || view === 'biomes',
        pins: () => placePins(),
        onClose: where => {
          if (world?.id === opened.id && where) frame(where);
          if (typeof onReturnToSystem === 'function') onReturnToSystem();
        },
      });
    }

    function sync() {
      const flat = Boolean(world);
      for (const [id, show] of [['btn-flat-explore3d', flat], ['btn-ringworld-arch', flat && ring()],
        ['btn-cell-explore3d', flat], ['btn-cell-arch', flat && ring()]]) {
        const node = el(id);
        if (node) node.hidden = !show;
      }
      const row = el('cell-inspector-3d');
      if (row) row.hidden = !flat;
    }

    /* Called as any world opens (web/flat-world-map.js worldOpened). */
    function worldOpened(record, flatCard) {
      world = record && flatCard ? record : null;
      card = world ? flatCard : null;
      sync();
    }

    function init() {
      el('btn-flat-explore3d')?.addEventListener('click', () => open({ mode: 'free' }));
      el('btn-ringworld-arch')?.addEventListener('click', () => open({ mode: 'arch' }));
      el('btn-cell-explore3d')?.addEventListener('click', () => open({ mode: 'free', share: inspectedSpot() }));
      el('btn-cell-arch')?.addEventListener('click', () => open({ mode: 'arch', share: inspectedSpot() }));
      // A world opened before this script loaded.
      const opened = win.AtlasFlatWorldMap?.instance?.opened?.();
      if (opened?.world) worldOpened(opened.world, opened.card);
      else sync();
    }

    return Object.freeze({ init, worldOpened, open, viewCentre, frame, state: () => ({ world: world?.id || null, ring: ring() }) });
  }

  const api = { create, shareFromLayout, layoutFromShare, stageCentre, shareFromDegrees, VIEWS };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
