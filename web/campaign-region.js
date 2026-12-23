/* A region world's region as a campaign's table (docs/region-worlds.md, R5;
   world/region_table.py).

   On a region world the campaign panel offers the region map as the
   campaign's table: the region's sheet with its roads, places and divisions,
   in a player-safe view, under a hex or square grid of 1, 3, 6 or 12 miles a
   cell, the ruler in miles or kilometres at the region's true scale. "Open
   the region on the tabletop" makes the table (or opens the one this
   campaign already has with these settings) and opens the tabletop on it,
   where its fog, ruler and player display are the tabletop's own.

   A regiment, fleet or the party is stationed at one of the region's places
   here (a fleet only at a harbour); the table seats every campaign token
   that stands inside the region where it stands. Loads with the world
   workspace. */
(function attachAtlasCampaignRegion(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCampaignRegion = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function campaignRegionModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* Which grid sizes fit the region: a table holds up to a hundred columns. */
  function cellOptions(grids, chosen) {
    return (grids || []).map(row => {
      const label = t('{miles} miles a cell', { miles: row.cell_miles });
      return `<option value="${row.cell_miles}"${row.available ? '' : ' disabled'}${
        Number(chosen) === row.cell_miles ? ' selected' : ''}>${label}</option>`;
    }).join('');
  }

  /* --- the overview map ---------------------------------------------------
     A region world's campaign shows its region on the overview, not the
     planet: the region's sheet (GET region-world/sheet, its roads, places
     and names drawn on it) on the overview's 2:1 plate of 1000 × 500, its
     own shape centred so a cell is square, as Travel shows it. Every mark
     the campaign draws there (pins, journeys, tokens, their trails,
     operations, borders, fog) and every pointer goes through this plate,
     so a token stationed at a region place stands on it. */
  const PLATE_WIDTH = 1000;
  const PLATE_HEIGHT = 500;
  const VIEWS = Object.freeze([
    ['natural_colour', 'Natural colour'],
    ['relief', 'Physical relief'],
    ['biomes', 'Biomes'],
    ['vegetation_types', 'Vegetation types'],
  ]);

  function isRegionWorld(state) {
    const record = state?.activeWorldData?.region_world;
    return Boolean(record?.built && state.activeWorldData?.id === state.activeWorldId);
  }

  /* Where the region's frame sits on the plate, as fractions of it. */
  function regionBox(frame) {
    const aspect = (Number(frame.width) / Number(frame.height)) / 2;
    return aspect <= 1 ? { left: (1 - aspect) / 2, top: 0, width: aspect, height: 1 }
      : { left: 0, top: (1 - 1 / aspect) / 2, width: 1, height: 1 / aspect };
  }

  /* The plate for a region frame ({lat0, lon0, radius_km, cell_km, width,
     height, x_min_km, y_max_km}): ``project`` a place to the plate (null
     off the region), ``projectAll`` without that limit (fog is cut by the
     plate itself), ``unproject`` a plate point back to [lon, lat]. */
  function plateFor(frame, laea) {
    const box = regionBox(frame);
    const onPlate = (lon, lat, clip) => {
      const at = laea.toFraction(frame, Number(lat), Number(lon));
      if (!at || !Number.isFinite(at.fx) || !Number.isFinite(at.fy)) return null;
      if (clip && (at.fx < -0.002 || at.fx > 1.002 || at.fy < -0.002 || at.fy > 1.002)) return null;
      return { x: (box.left + at.fx * box.width) * PLATE_WIDTH, y: (box.top + at.fy * box.height) * PLATE_HEIGHT };
    };
    const clamp = value => Math.max(0, Math.min(1, value));
    return Object.freeze({
      box,
      project: (lon, lat) => onPlate(lon, lat, true),
      projectAll: (lon, lat) => onPlate(lon, lat, false),
      unproject(x, y) {
        const point = laea.fromFraction(frame, clamp((x / PLATE_WIDTH - box.left) / box.width),
          clamp((y / PLATE_HEIGHT - box.top) / box.height));
        return [Number(point.lon.toFixed(5)), Number(point.lat.toFixed(5))];
      },
    });
  }

  /* The region overview while a region world is open: its views (their
     English titles, said where they are listed, as a planet's map views
     are), and its plate once the region has been read (null until then),
     or the reason it could not be. Null on a planet world. */
  function overview(state) {
    if (!isRegionWorld(state)) return null;
    const shown = state.campaignRegionOverview?.world === state.activeWorldId ? state.campaignRegionOverview : null;
    return {
      views: VIEWS.map(([id, title]) => ({ id, title })),
      plate: shown?.plate || null,
      error: shown?.error || '',
    };
  }

  /* The plate the overview's marks are drawn on, or null for the planet's. */
  function plate(state) {
    return overview(state)?.plate || null;
  }

  function sheetUrl(worldId, view) {
    const id = VIEWS.some(([key]) => key === view) ? view : VIEWS[0][0];
    return `/api/worlds/${encodeURIComponent(worldId)}/region-world/sheet?view=${encodeURIComponent(id)}&size=2048`;
  }

  function create({ document: doc, state, campaign, fetch: request, escapeHtml, openTabletop }) {
    const node = id => doc.getElementById(id);
    let info = null, places = null, loading = null, worldShown = null;

    function regionWorld() {
      const record = state.activeWorldData?.region_world;
      return record?.built && state.activeWorldData?.id === state.activeWorldId ? record : null;
    }

    /* The overview's plate from the region's frame, once per world; the
       campaign is drawn again on it. */
    function showOverview(world, frame, error = '') {
      const laea = globalThis.AtlasLaea;
      const prior = state.campaignRegionOverview;
      if (prior?.world === world && (prior.plate || prior.error === error)) return;
      state.campaignRegionOverview = frame && laea ? { world, plate: plateFor(frame, laea), error: '' }
        : { world, plate: null, error: error || t('The region could not be read') };
      campaign.render?.();
    }

    function status(text) {
      const el = node('campaign-region-status');
      if (el) el.textContent = text || '';
    }

    async function read() {
      const world = state.activeWorldId;
      if (worldShown === world && info) return;
      if (loading?.world === world) return loading.promise;
      const promise = (async () => {
        const id = encodeURIComponent(world);
        const [sheet, catalog] = await Promise.all([
          request(`/api/worlds/${id}/region-world/sheet-info`).then(r => r.json().then(body => ({ ok: r.ok, body }))),
          request(`/api/worlds/${id}/travel/places?scope=region`).then(r => r.json().then(body => ({ ok: r.ok, body }))),
        ]);
        if (state.activeWorldId !== world) return;
        if (!sheet.ok) throw new Error(sheet.body.error || t('The region could not be read'));
        if (!catalog.ok) throw new Error(catalog.body.error || t('The region could not be read'));
        info = sheet.body;
        places = catalog.body.places || [];
        worldShown = world;
        showOverview(world, catalog.body.frame);
      })();
      loading = { world, promise };
      try { await promise; } finally { if (loading?.promise === promise) loading = null; }
    }

    function settings() {
      return {
        view: node('campaign-region-view')?.value || 'natural_colour',
        grid: node('campaign-region-grid')?.value || 'hex',
        cell_miles: Number(node('campaign-region-cell')?.value || 3),
        unit: node('campaign-region-unit')?.value || 'mi',
      };
    }

    function fillPlaces() {
      const token = (campaign.active()?.tokens || []).find(row => row.id === node('campaign-region-token')?.value);
      const select = node('campaign-region-place');
      if (!select) return;
      const harbours = token?.kind === 'fleet';
      const rows = (places || []).filter(place => !harbours || place.port);
      const prior = select.value;
      select.innerHTML = rows.map(place => `<option value="${escapeHtml(place.id)}">${escapeHtml(place.name)} — ${
        escapeHtml(t(place.tier))}${place.port ? ` · ${escapeHtml(t('harbour'))}` : ''}</option>`).join('')
        || `<option value="">${escapeHtml(harbours ? t('No harbour in this region') : t('No place in this region'))}</option>`;
      if (rows.some(place => place.id === prior)) select.value = prior;
      const station = node('campaign-region-station');
      if (station) station.disabled = !token || !rows.length;
    }

    function fill(current) {
      const section = node('campaign-region-table');
      const held = current?.region_table || {};
      node('campaign-region-size').textContent = t('{name}, {width} × {height} miles ({kmWidth} × {kmHeight} km) on the ground', {
        name: info.name || t('The region'),
        width: Math.round(info.width_mi), height: Math.round(info.height_mi),
        kmWidth: Math.round(info.width_km), kmHeight: Math.round(info.height_km),
      });
      const view = node('campaign-region-view');
      view.innerHTML = (info.views || []).map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(t(row.title))}</option>`).join('');
      if (held.view) view.value = held.view;
      if (held.grid) node('campaign-region-grid').value = held.grid;
      if (held.unit) node('campaign-region-unit').value = held.unit;
      const firstFit = (info.grids || []).find(row => row.available && row.cell_miles >= 3)
        || (info.grids || []).find(row => row.available);
      const cell = (info.grids || []).some(row => row.available && row.cell_miles === held.cell_miles)
        ? held.cell_miles : firstFit?.cell_miles;
      node('campaign-region-cell').innerHTML = cellOptions(info.grids, cell);
      const tokens = (current?.tokens || []).filter(row => ['army', 'fleet', 'party', 'unit'].includes(row.kind));
      const tokenSelect = node('campaign-region-token');
      const prior = tokenSelect.value;
      tokenSelect.innerHTML = tokens.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join('')
        || `<option value="">${escapeHtml(t('Place a token in the campaign first'))}</option>`;
      if (tokens.some(row => row.id === prior)) tokenSelect.value = prior;
      tokenSelect.disabled = !tokens.length;
      fillPlaces();
      node('campaign-region-open').disabled = !current || !(info.grids || []).some(row => row.available);
      section.hidden = false;
    }

    async function render() {
      const section = node('campaign-region-table');
      if (!section) return;
      const current = campaign.active();
      // The atlas's plates are of the planet a region world lies on; its
      // players have the handout, the web map and the live map of the region.
      const atlas = node('campaign-atlas');
      if (atlas) atlas.hidden = regionWorld();
      if (!regionWorld() || !current) { section.hidden = true; return; }
      const world = state.activeWorldId;
      try {
        await read();
        if (!regionWorld() || campaign.active()?.id !== current.id) return;
        fill(campaign.active());
      } catch (error) {
        section.hidden = false;
        status(error.message);
        if (state.activeWorldId === world) showOverview(world, null, error.message);
      }
    }

    async function station() {
      const current = campaign.active();
      const token = (current?.tokens || []).find(row => row.id === node('campaign-region-token')?.value);
      const place = (places || []).find(row => row.id === node('campaign-region-place')?.value);
      if (!current || !token || !place) return;
      try {
        await campaign.command({ action: 'move_token', campaign_id: current.id, token_id: token.id,
          lat: place.lat, lon: place.lon }, { busy: { control: node('campaign-region-station'), working: t('Saving…') } });
        status(t('{token} is stationed at {place}.', { token: token.name, place: place.name }));
      } catch (error) { status(error.message); }
    }

    async function openTable() {
      const current = campaign.active();
      if (!current) return;
      const button = node('campaign-region-open');
      button.disabled = true;
      status(t('Laying out the region as a table…'));
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/campaigns/region-table`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ campaign_id: current.id, ...settings() }),
        });
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || t('The region could not be laid out as a table'));
        status(t('The table is ready: {columns} columns of {size} {unit}.', {
          columns: body.table.columns, size: body.table.cell_size, unit: body.table.unit }));
        await campaign.load({ force: true });
        await openTabletop({ scene: body.scene, world: state.activeWorldId });
      } catch (error) {
        status(error.message);
      } finally {
        button.disabled = false;
      }
    }

    function mount() {
      doc.addEventListener('atlas:campaign-rendered', render);
      node('campaign-region-token')?.addEventListener('change', fillPlaces);
      node('campaign-region-station')?.addEventListener('click', station);
      node('campaign-region-open')?.addEventListener('click', openTable);
    }

    mount();
    return Object.freeze({ render, settings, openTable, station });
  }

  return { create, cellOptions, isRegionWorld, regionBox, plateFor, overview, plate, sheetUrl };
}));
