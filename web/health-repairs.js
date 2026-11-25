/* CartoVox health findings on the map, and their repairs.

   Every warning in the World overview's Simulation health saves the place it
   is about (world/health_places.py): the cells of a basin, a boundary, a
   reach, or the densest cluster of a scattered pattern. Show on map frames
   that place and outlines it; a finding saved before places were recorded
   knows only its cell and is shown there.

   A finding with a known repair offers Preview repair, and nothing is
   written until the author applies it:

   * a prepared Sculpt stroke becomes an ordinary pending edit
     (editor.js previewHealthRepair): the live terrain draws it, Quick look
     reads it, Undo takes it back, Apply is the Sculptor's rebuild review;
   * a setting is measured on the saved world (world/health_repair.py), its
     reach outlined, with Apply and Discard in a card beside the finding;
     applied, the world is rebuilt in place with a restore point.

   A World workspace asset: the Library never loads it. */
(function attachAtlasHealthRepairs(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasHealthRepairs = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function healthRepairsModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say?.(sidecar, english) ?? english;

  /* A place's cells as SVG in the plate's own units: a faint fill, and an
     edge wherever the set ends. `geometry` is AtlasMapGeometry, so a cell's
     corners follow the sheet's projection. */
  function areaMarkup(place, plate, geometry) {
    if (place.layers) {
      return `<g class="map-focus-area" aria-hidden="true">${place.layers.map(({ layer, place: patch }) =>
        `<g class="map-basin-${layer}">${areaMarkup(patch, plate, geometry)}</g>`).join('')}</g>`;
    }
    const [width, height] = place.grid.map(Number);
    const step = Math.max(1, Number(place.step) || 1);
    const columns = Math.ceil(width / step);
    const rows = Math.ceil(height / step);
    const cells = new Set(place.cells.map(Number));
    const at = (lat, lon) => {
      const fraction = geometry.latLonToFraction?.(lat, lon);
      return fraction ? `${(fraction.x * plate.width).toFixed(2)} ${(fraction.y * plate.height).toFixed(2)}` : null;
    };
    // On a butterfly or the icosahedron a cell over a cut is filled on each
    // face up to its edge, and its edges parted there, never drawn over the
    // gap between two lobes (map-projection.js ringPieces, lineRuns).
    const lens = globalThis.AtlasMapProjection;
    const faceted = Boolean(lens?.isActive?.() && lens.activeOutlines?.());
    const torn = corners => faceted && corners.some((corner, index) => {
      const next = corners[(index + 1) % corners.length];
      return lens.activeTears(corner[1], corner[0], next[1], next[0]);
    });
    const piecesPath = pieces => pieces.filter(piece => piece.length >= 2).map(piece =>
      `M${piece.map(([x, y]) => `${(x * plate.width).toFixed(2)} ${(y * plate.height).toFixed(2)}`).join('L')}`);
    const edge = (a, b, drawn) => {
      if (!torn([a, b])) return drawn;
      return piecesPath(lens.activeLineRuns([[a[1], a[0]], [b[1], b[0]]], 0.25)
        .map(run => run.map(point => {
          const fraction = geometry.latLonToFraction?.(point.lat, point.lon);
          return fraction ? [fraction.x, fraction.y] : [NaN, NaN];
        }))).join('');
    };
    const fill = [];
    const edges = [];
    for (const cell of cells) {
      const row = Math.floor(cell / columns);
      const column = cell % columns;
      const north = 90 - row * step * 180 / height;
      const south = 90 - Math.min((row + 1) * step, height) * 180 / height;
      const west = -180 + column * step * 360 / width;
      const east = -180 + Math.min((column + 1) * step, width) * 360 / width;
      const corners = [at(north, west), at(north, east), at(south, east), at(south, west)];
      if (corners.some(corner => !corner)) continue;
      const [nw, ne, se, sw] = corners;
      const ground = [[north, west], [north, east], [south, east], [south, west]];
      if (torn(ground)) {
        fill.push(piecesPath(lens.activeRingPieces(ground.map(([lat, lon]) => [lon, lat]), 0.25) || [])
          .map(piece => `${piece}Z`).join(''));
      } else {
        fill.push(`M${nw}L${ne}L${se}L${sw}Z`);
      }
      if (row === 0 || !cells.has(cell - columns)) edges.push(edge(ground[0], ground[1], `M${nw}L${ne}`));
      if (row === rows - 1 || !cells.has(cell + columns)) edges.push(edge(ground[3], ground[2], `M${sw}L${se}`));
      if (!cells.has(row * columns + (column + columns - 1) % columns)) edges.push(edge(ground[0], ground[3], `M${nw}L${sw}`));
      if (!cells.has(row * columns + (column + 1) % columns)) edges.push(edge(ground[1], ground[2], `M${ne}L${se}`));
    }
    return `<g class="map-focus-area" aria-hidden="true">
      <path class="map-focus-area-fill" d="${fill.join('')}"></path>
      <path class="map-focus-area-edge" d="${edges.join('')}"></path>
    </g>`;
  }

  /* Where to look and how close: the middle of the place's bounds, at the
     zoom that fits them with a margin, never closer than a point is shown. */
  function frame(place, plate, stage, geometry) {
    const { north, south, west } = place.bounds;
    // A place across the date line runs east past 180°.
    const crosses = place.bounds.east < west;
    const east = crosses ? place.bounds.east + 360 : place.bounds.east;
    const wrap = lon => (lon > 180 ? lon - 360 : lon);
    const middle = { lat: (north + south) / 2, lon: wrap((west + east) / 2) };
    const corners = [[north, west], [north, east], [south, west], [south, east],
      [north, middle.lon], [south, middle.lon]]
      .map(([lat, lon]) => geometry.latLonToPoint?.(plate, lat, wrap(lon))).filter(Boolean);
    const point = geometry.latLonToPoint?.(plate, middle.lat, middle.lon);
    if (!point || !corners.length) return null;
    const span = values => Math.max(...values) - Math.min(...values);
    const across = crosses ? (east - west) / 360 * plate.width : span(corners.map(corner => corner.x));
    const down = span(corners.map(corner => corner.y));
    const fit = Math.min(stage.clientWidth / Math.max(across * 1.8, 1),
      stage.clientHeight / Math.max(down * 1.8, 1));
    return { point, middle, zoom: Math.min(fit, 6) };
  }

  function create(context = {}) {
    const state = context.state || {};
    const actions = context.actions || {};
    const services = context.services || {};
    const doc = context.document || globalThis.document;
    const win = context.window || globalThis.window;

    const report = () => state.activeWorldData?.simulation_health;
    const finding = checkId => report()?.checks?.find(check => check.id === checkId) || null;
    const map = () => services.mapInteractionsDomain;
    const rerender = () => {
      if (state.activeWorldData) services.worldDashboardDomain?.render?.(state.activeWorldData);
    };

    function focus(latitude, longitude, layer = 'relief', checkId = '') {
      const row = checkId ? finding(checkId) : null;
      const ground = checkId === 'hydrology.dry_channel_heights'
        ? { focusSection: 'cell-section-ground' } : undefined;
      if (row?.place?.cells?.length) {
        return map().focusArea(row.place, layer, {
          label: say(row.i18n?.title, row.title), inspect: Boolean(ground), inspectorOptions: ground });
      }
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return false;
      return actions.focusWorldMapCoordinate(latitude, longitude, layer, true, null, ground);
    }

    /* The card sits with its finding in the World overview; a repair asked
       for from elsewhere (the Planet Advisor) opens the overview to it. */
    function revealCard(checkId) {
      const card = [...doc.querySelectorAll('[data-health-repair-card]')]
        .find(node => node.dataset.healthRepairCard === checkId);
      if (!card) return;
      if (!card.offsetParent) {
        const workspace = win.AtlasWorldWorkspaceController;
        if (workspace?.selectTask && workspace.activeTask?.() !== 'world') workspace.selectTask('world');
        else actions.setWorldPanelCollapsed?.(false);
      }
      for (let fold = card.closest('details'); fold; fold = fold.parentElement?.closest('details')) {
        fold.open = true;
      }
      card.scrollIntoView?.({ block: 'nearest' });
    }

    function showReach() {
      const preview = state.healthRepairPreview;
      const row = preview?.data ? finding(preview.checkId) : null;
      if (preview?.basin && preview.data?.preview) {
        const { place, basin, cut, downstream } = preview.data.preview;
        return map().focusArea({ ...place, layers: [
          { layer: 'basin', place: basin }, { layer: 'downstream', place: downstream },
          { layer: 'cut', place: cut },
        ] }, 'relief', { label: t('Basin outlet and downstream reach') });
      }
      const place = preview?.data?.preview?.place || row?.place;
      if (!row || !place?.cells?.length) return false;
      return map().focusArea(place, row.location?.layer || 'relief', {
        label: say(row.repair.i18n?.title, row.repair.title) });
    }

    function openBasin(checkId) {
      const row = finding(checkId);
      const candidates = row?.evidence?.outlet_candidates || row?.repair?.drained || [];
      if (!candidates.length) return;
      state.healthRepairPreview = { worldId: state.activeWorldId, checkId, basin: true };
      rerender();
      revealCard(checkId);
    }

    async function basinRequest(worldId, body) {
      const response = await win.fetch(`/api/worlds/${encodeURIComponent(worldId)}/health-repair`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(say(data.i18n?.error, data.error) || t('The basin repair could not be completed.'));
      return data;
    }

    async function previewBasin(pit) {
      const previous = state.healthRepairPreview;
      if (!previous?.basin || !Number.isInteger(pit)) return;
      const request = { ...previous, pit, loading: true, data: null, error: '' };
      state.healthRepairPreview = request;
      map().showFocusArea?.(null);
      rerender();
      try {
        const data = await basinRequest(request.worldId, { basin_action: 'preview', pit });
        if (state.healthRepairPreview !== request || state.activeWorldId !== request.worldId) return;
        state.healthRepairPreview = { ...request, loading: false, data };
        rerender();
        revealCard(request.checkId);
        if (!win.matchMedia?.('(max-width: 899px)').matches) showReach();
      } catch (error) {
        if (state.healthRepairPreview !== request) return;
        state.healthRepairPreview = { ...request, loading: false, error: error.message };
        rerender();
        revealCard(request.checkId);
      }
    }

    async function finishBasin(preview, revision = null) {
      const worldId = state.activeWorldId;
      if (!worldId || state.isGenerating) return;
      const applying = !revision;
      const label = applying ? t('Apply outlet cut') : t('Undo basin repair');
      if (!await actions.requestConfirmation({
        eyebrow: t('Simulation health'), title: label, confirmLabel: label,
        description: applying
          ? t('Apply the previewed outlet and rebuild its drainage. Some worlds need a full rebuild. The prior revision is kept for undo.')
          : t('Restore the revision from before this outlet cut and rebuild its maps.'),
      })) return;
      if (state.activeWorldId !== worldId || (applying && state.healthRepairPreview?.data?.preview !== preview)) return;
      try {
        await basinRequest(worldId, applying
          ? { basin_action: 'apply', pit: preview.pit, token: preview.token, revision: preview.revision }
          : { basin_action: 'undo', revision });
        if (state.activeWorldId !== worldId) return;
        discard();
        services.generationRunnerDomain.attach(worldId, {
          kind: applying ? 'resimulate' : 'restore', startText: label,
          doneText: applying ? t('Basin outlet repaired.') : t('Basin repair undone.'),
        });
      } catch (error) {
        if (state.activeWorldId !== worldId) return;
        if (applying && state.healthRepairPreview?.data?.preview === preview) {
          state.healthRepairPreview = { ...state.healthRepairPreview, error: error.message };
          rerender();
        } else {
          actions.announceInteraction?.('unavailable', label, error.message);
        }
      }
    }

    async function previewSetting(row) {
      const worldId = state.activeWorldId;
      if (!worldId) return;
      state.healthRepairPreview = { worldId, checkId: row.id, loading: true };
      rerender();
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(worldId)}/health-repair`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ check_id: row.id, preview: true }) });
        const data = await response.json();
        if (state.activeWorldId !== worldId || state.healthRepairPreview?.checkId !== row.id) return;
        if (!response.ok) throw new Error(data.error || t('the repair could not be planned'));
        state.healthRepairPreview = { worldId, checkId: row.id, data };
        rerender();
        revealCard(row.id);
        // In a narrow window the map would fold the card away, so the reach
        // waits for the card's own Show on map.
        if (!win.matchMedia?.('(max-width: 899px)').matches) showReach();
      } catch (error) {
        if (state.healthRepairPreview?.checkId !== row.id) return;
        state.healthRepairPreview = { worldId, checkId: row.id, error: error.message };
        rerender();
      }
    }

    function discard() {
      state.healthRepairPreview = null;
      map().showFocusArea?.(null);
      rerender();
    }

    async function apply(checkId) {
      const preview = state.healthRepairPreview;
      const worldId = state.activeWorldId;
      if (!worldId || preview?.checkId !== checkId || !preview.data) return;
      if (preview.basin) {
        const selected = doc.querySelector('[data-health-repair-card] select')?.value;
        if (Number(selected) !== preview.pit) {
          state.healthRepairPreview = { ...preview, pit: Number(selected), data: null,
            error: t('Preview the basin outlet before applying it.') };
          map().showFocusArea?.(null);
          rerender();
          revealCard(checkId);
          return;
        }
        return finishBasin(preview.data.preview);
      }
      const data = preview.data;
      const label = say(data.i18n?.label, data.label);
      const description = [
        `${label}.`,
        t('The whole world is simulated again with this setting. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
        say(data.estimate?.i18n?.text, data.estimate?.text || ''),
        data.generator?.title ? `${say(data.generator.i18n?.title, data.generator.title)}. ${say(data.generator.i18n?.detail, data.generator.detail || '')}` : '',
      ].filter(Boolean).join(' ');
      if (!await actions.requestConfirmation({
        eyebrow: t('Simulation health'), title: t('Apply this repair and rebuild the world?'),
        description, confirmLabel: t('Apply and rebuild'),
      })) return;
      if (state.activeWorldId !== worldId || state.healthRepairPreview !== preview) return;
      const started = await win.fetch(`/api/worlds/${encodeURIComponent(worldId)}/health-repair`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ check_id: checkId }) });
      const result = await started.json();
      if (!started.ok) {
        state.healthRepairPreview = { ...preview, error: result.error || t('the rebuild could not start') };
        rerender();
        return;
      }
      state.healthRepairPreview = null;
      map().showFocusArea?.(null);
      services.generationRunnerDomain.attach(worldId, {
        kind: 'health_repair', startText: label,
        subtitle: t('Simulation health · whole rebuild'),
        doneText: t('{label}. A restore point is in this world’s history.', { label }),
      });
    }

    /* Run `callback` once the map has kept one size for a few frames: the
       Sculptor opening beside it narrows it over a short transition. */
    function afterMapSettles(callback) {
      const stage = doc.getElementById('map-container');
      let last = '';
      let steady = 0;
      let frames = 0;
      const check = () => {
        const box = stage?.getBoundingClientRect?.();
        const size = box ? `${Math.round(box.width)}x${Math.round(box.height)}` : '';
        steady = size === last ? steady + 1 : 0;
        last = size;
        frames += 1;
        if (steady >= 3 || frames >= 30) callback();
        else win.requestAnimationFrame(check);
      };
      win.requestAnimationFrame(check);
    }

    function prepare(checkId) {
      const row = finding(checkId);
      if (!row?.repair) return;
      if (row.repair.kind === 'generation_setting') {
        previewSetting(row);
        return;
      }
      if (!row.location) return;
      const at = () => focus(Number(row.location.latitude), Number(row.location.longitude),
        row.location.layer || 'relief', checkId);
      if (row.repair.kind === 'prepared_sculpt'
          && win.mapEditor?.previewHealthRepair?.(row.repair, row)) {
        afterMapSettles(at);
        return;
      }
      at();
      if (!win.mapEditor?.prepareGuidedRepair(row.repair, row)) {
        actions.announceInteraction(
          'unavailable', 'Guided repair is not available here',
          'This finding cannot be prepared in the current terrain editor.',
          'Open the related map and adjust the underlying setting manually.');
      }
    }

    return Object.freeze({ focus, prepare, apply, discard, showReach, openBasin, previewBasin,
      undoBasin: revision => finishBasin(null, revision) });
  }

  return { create, areaMarkup, frame };
}));
