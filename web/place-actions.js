/* One row of place actions, the same wherever a place is selected.

   A settlement could be inspected from a map click, written about from its
   lore card, planned from its card or its dossier, and travelled to only by
   finding it again in the Travel tab's list. Each surface offered its own
   subset under its own words (design audit, 2026-10-02). This row is the
   one set, in one order, under one set of names:

     Inspect · Journey from here · Journey to here · Write lore · Write a scene here · Services and townsfolk · Open city

   Every action is a shortcut to something the app already does -- the cell
   inspector, the Travel tab's endpoints, the place-canon drawer, Settlement
   Studio -- never a second implementation. A surface leaves out what it
   already is (the cell inspector does not offer Inspect) and an action the
   place cannot take (a peak has no street plan) is simply not offered.

   The row is markup with data attributes; one delegated listener on the
   document carries every click to the handlers app.js installs. The pure
   parts run in Node for the unit tests. */
(function attachAtlasPlaceActions(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlaceActions = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function placeActionsModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  // The settlement ids the catalogue, the travel lab and the lore share.
  const SETTLEMENT_ID = /^[Cst][0-9]+$/;
  // A region map's own towns, villages, hamlets and castles
  // (world/region_peoples.py), planned from the region's fine ground.
  const REGION_PLACE_ID = /^r[tvhk][0-9]+$/;

  const ACTIONS = Object.freeze([
    Object.freeze({ id: 'inspect', label: 'Inspect',
      title: 'Open the cell inspector on this place: its ground, climate, water and story layer' }),
    Object.freeze({ id: 'journey-from', label: 'Journey from here',
      title: 'Open Travel with this place as the start of the journey' }),
    Object.freeze({ id: 'journey-to', label: 'Journey to here',
      title: 'Open Travel with this place as the destination' }),
    Object.freeze({ id: 'edit', label: 'Edit all fields', title: 'Edit all fields' }),
    Object.freeze({ id: 'write', label: 'Write lore',
      title: 'Write about this place; kept as canon through rebuilds' }),
    Object.freeze({ id: 'write-scene', label: 'Write a scene here',
      title: 'Choose a manuscript destination and keep this place on the scene card; creates no prose' }),
    // What a settlement has and who keeps it (web/town-services.js): its
    // inns, smiths, temples and guilds, and its townsfolk, read off its size,
    // goods and people.
    Object.freeze({ id: 'services', label: 'Services and townsfolk',
      title: 'Inns, smiths, temples, guilds and notable people for this place, from its size, goods and people' }),
    // The city builder (Delta V15): the place at its true site, its people,
    // tongue, roads and rivers, up to two million people; kept in the world.
    // It is every settlement's plan, a village's as a metropolis's.
    Object.freeze({ id: 'city', label: 'Open city',
      title: 'Open this place as a city at its true site, with its ground, rivers, roads, people and tongue; kept with the world' }),
  ]);

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]);
  }

  /* A place as the row needs it, from whichever shape a surface holds: a
     lore feature, a cell reading's settlement, a gazetteer dossier. */
  function normalise(place = {}) {
    const raw = String(place.id ?? '').replace(/^cities:/, '');
    const lat = Number(place.lat ?? place.latitude);
    const lon = Number(place.lon ?? place.longitude);
    return {
      id: raw,
      gazetteerId: String(place.gazetteerId || (String(place.id || '').includes(':') ? place.id
        : place.category === 'realms' ? `realms:${raw}` : SETTLEMENT_ID.test(raw) ? `cities:${raw}`
          : place.category && ['realms','continents','oceans','waters','lakes','rivers','ranges','powers'].includes(place.category)
            ? `${place.category}:${raw}` : '')),
      name: String(place.name || ''),
      lat: Number.isFinite(lat) ? lat : null,
      lon: Number.isFinite(lon) ? lon : null,
      settlement: SETTLEMENT_ID.test(raw),
    };
  }

  /* Which actions this place can take on this surface, in the row's order.
     `omit` names actions the surface already is; `can` lets a host say an
     action has nowhere to go (no travel tab, nothing to write in). */
  function available(place, options = {}) {
    const row = normalise(place);
    const omit = new Set(options.omit || []);
    const can = options.can || {};
    const located = row.lat !== null && row.lon !== null;
    return ACTIONS.filter(action => {
      if (omit.has(action.id) || can[action.id] === false) return false;
      if (action.id === 'inspect') return located;
      if (action.id === 'edit') return /^(cities|realms|tongues):/.test(row.gazetteerId);
      if (action.id === 'write') return row.settlement || can.write === true;
      if (action.id === 'write-scene') return /^(cities|realms|continents|oceans|waters|lakes|rivers|ranges|powers|regionplaces):(?:back:)?[^:]+$/.test(row.gazetteerId);
      if (action.id === 'city' && /^edit_town_[a-z0-9-]+$/.test(row.id)) return true;
      // A region map's own places are planned on its ground.
      if (action.id === 'city' && options.region && REGION_PLACE_ID.test(row.id)) return true;
      // Journeys, plans and settlement lore are for settlements only.
      return row.settlement;
    }).map(action => action.id);
  }

  /* The city builder's door for a place: the place's saved city when the
     world keeps one, else a plan at its true site; `region` (`<id>:<level>`)
     plans it on a region map's fine ground. Inside the app the builder opens
     in its own frame, so the world behind stays open. */
  function cityHref(place, worldId, region = null) {
    const row = normalise(place);
    const query = { world_id: String(worldId || ''), place: row.id };
    if (region) query.region = String(region);
    return `/city-builder.html?${new URLSearchParams(query).toString()}`;
  }

  /* The row's markup. Plan this settlement stays a link, as it always was:
     Settlement Studio is a page the app opens in its own frame. */
  function rowHtml(place, options = {}) {
    const row = normalise(place);
    const ids = available(place, options);
    if (!ids.length) return '';
    const data = [
      `data-place-id="${escapeHtml(row.id)}"`,
      `data-place-name="${escapeHtml(row.name)}"`,
      `data-place-gazetteer="${escapeHtml(row.gazetteerId)}"`,
      row.lat === null ? '' : `data-place-lat="${row.lat}"`,
      row.lon === null ? '' : `data-place-lon="${row.lon}"`,
    ].filter(Boolean).join(' ');
    const controls = ids.map(id => {
      const action = ACTIONS.find(entry => entry.id === id);
      if (id === 'edit') return `<button type="button" class="btn btn-ghost btn-sm place-action" data-dossier-edit="${escapeHtml(row.gazetteerId)}">${escapeHtml(t(action.label))}</button>`;
      if (id === 'city') {
        return `<a class="btn btn-ghost btn-sm place-action" data-place-action="city" href="${escapeHtml(cityHref(place, options.worldId, options.region))}" title="${escapeHtml(t(action.title))}">${escapeHtml(t(action.label))}</a>`;
      }
      return `<button type="button" class="btn btn-ghost btn-sm place-action" data-place-action="${id}" title="${escapeHtml(t(action.title))}">${escapeHtml(t(action.label))}</button>`;
    }).join('');
    const label = row.name ? `What to do with ${row.name}` : 'What to do with this place';
    return `<div class="place-actions" role="group" aria-label="${escapeHtml(label)}" ${data}>${controls}</div>`;
  }

  /* The place a clicked action belongs to, read back from its row. */
  function placeFrom(control) {
    const host = control?.closest?.('.place-actions');
    if (!host) return null;
    const lat = Number(host.dataset.placeLat);
    const lon = Number(host.dataset.placeLon);
    return {
      id: host.dataset.placeId || '',
      name: host.dataset.placeName || '',
      gazetteerId: host.dataset.placeGazetteer || '',
      lat: host.dataset.placeLat === undefined || !Number.isFinite(lat) ? null : lat,
      lon: host.dataset.placeLon === undefined || !Number.isFinite(lon) ? null : lon,
    };
  }

  /* One listener for every row on every surface. Handlers:
     inspect(place), journey(place, 'from' | 'to'), write(place),
     services(place) (the town sheet, when a host gives none). A plan
     link is left to the page, which already opens Settlement Studio. */
  function install(doc, handlers = {}) {
    if (!doc?.addEventListener) return () => {};
    const onClick = event => {
      const control = event.target?.closest?.('[data-place-action]');
      if (!control || control.tagName === 'A') return;
      const place = placeFrom(control);
      if (!place) return;
      const action = control.dataset.placeAction;
      event.preventDefault?.();
      if (action === 'inspect') handlers.inspect?.(place);
      else if (action === 'journey-from') handlers.journey?.(place, 'from');
      else if (action === 'journey-to') handlers.journey?.(place, 'to');
      else if (action === 'write') handlers.write?.(place);
      else if (action === 'write-scene') handlers.scene?.(place);
      else if (action === 'services') {
        if (handlers.services) handlers.services(place);
        else globalThis.AtlasTownServices?.open({ document: doc, place });
      }
    };
    doc.addEventListener('click', onClick);
    return () => doc.removeEventListener('click', onClick);
  }

  return { ACTIONS, SETTLEMENT_ID, normalise, available, cityHref, rowHtml, placeFrom, install };
}));
