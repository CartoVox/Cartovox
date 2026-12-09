/* CartoVox continent maps: the named things of a continent, as the viewer
   shows them (world/continent_gazetteer.py serves them).

   * A named feature's or place's card: what it is, its name's meaning, its
     measured figures (height, length, area, discharge, climate, biome,
     realm), the places nearest it and what it holds; a settlement's card
     adds Plan this settlement and Write a scene here (place-actions.js).
   * Find places: the matches of a search, to fly to.
   * Focus: a sub-region's summary in a side panel, its climate, water,
     ground, life, peoples and places, each with the map types that answer
     questions about it.

   Markup only: continent-maps.js owns the viewer's state and its clicks.
   Every control carries what it acts on in data attributes. Loads with the
   World workspace, not at Library start. */
(function attachAtlasContinentGazetteer(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentGazetteer = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentGazetteerModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const KIND_LABELS = Object.freeze({
    continent: 'Continent', realm: 'Realm', region: 'Natural region', subregion: 'Sub-region',
    range: 'Mountain range', spur: 'Spur', peak: 'Peak', pass: 'Pass', plateau: 'Plateau',
    valley: 'Valley', gorge: 'Gorge', forest: 'Forest', desert: 'Desert', dune_sea: 'Dune sea',
    heath: 'Heath', moor: 'Moor', marsh: 'Marsh', sea: 'Sea', bay: 'Bay', cove: 'Cove',
    strait: 'Strait', sound: 'Sound', peninsula: 'Peninsula', cape: 'Cape', island: 'Island',
    river: 'River', tributary: 'Tributary', lake: 'Lake', ocean: 'Ocean', glacier: 'Glacier', division: 'Division',
    // A region map no realm rules, by its own name (world/region_gazetteer.py).
    wild_land: 'Wild land', unruled_land: 'Unruled land',
    // A region the author drew (world/own_regions.py), on any map.
    author_region: 'Region of your own',
  });
  /* An author's region by its kind (world/own_regions.KIND_LABELS). */
  const OWN_KIND_LABELS = Object.freeze({
    cultural: 'Cultural region', political: 'Political region', historical: 'Historical region',
    informal: 'Informal region', other: 'Region', natural: 'Natural region',
  });
  const UNRULED_KINDS = new Set(['wild_land', 'unruled_land']);
  const PLACE_LABELS = Object.freeze({
    capital: 'Capital', city: 'City', town: 'Town', power: 'Place of power', fort: 'Fort',
    ruin: 'Ruin', landmark: 'Landmark', pin: 'Story pin', built_island: 'Built island',
    pass: 'Pass', label: 'Label', wall: 'Wall', village: 'Village', hamlet: 'Hamlet',
    castle: 'Castle',
  });
  /* A region map's divisions by their term (world/region_peoples.py). */
  const DIVISION_TERMS = Object.freeze({ barony: 'Barony', shire: 'Shire', province: 'Province' });
  /* Kinds a focus frames: ground with an extent, and the world's towns
     (a city's surroundings). */
  const FOCUS_KINDS = new Set(['realm', 'region', 'subregion', 'range', 'spur', 'valley', 'gorge',
    'plateau', 'forest', 'desert', 'dune_sea', 'heath', 'moor', 'marsh', 'peninsula', 'island',
    'peak', 'pass', 'author_region']);
  const FOCUS_PLACES = new Set(['capital', 'city', 'town', 'fort', 'ruin', 'power']);
  const SEASONS = Object.freeze({
    midwinter: 'Midwinter', spring: 'Spring', midsummer: 'Midsummer', autumn: 'Autumn',
  });
  const SECTIONS = Object.freeze([
    ['climate', 'Climate'], ['water', 'Water'], ['ground', 'Ground'], ['life', 'Life'],
    ['peoples', 'Peoples and places'],
  ]);

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function grouped(value, digits = 0) {
    return localeNumber(Number(value), {
      minimumFractionDigits: 0, maximumFractionDigits: digits, signDisplay: 'negative',
    });
  }

  /* A measure in the author's units (units.js), or metric without it. */
  function measure(kind, value, digits = null) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return null;
    return Units.format(kind, value, { digits });
  }

  function kindLabel(kind, placeClass = null) {
    if (kind === 'place' || placeClass) return t(PLACE_LABELS[placeClass] || 'Place');
    return t(KIND_LABELS[kind] || kind || 'Feature');
  }

  function share(value) {
    return `${Math.round(Number(value) * 100)}%`;
  }

  function heightText(height) {
    if (height && typeof height === 'object') {
      if (Math.abs(Number(height.max) - Number(height.min)) < 1) return measure('length-m', height.mean, 0);
      return t('{low} to {high}, {mean} on average', {
        low: measure('length-m', height.min, 0), high: measure('length-m', height.max, 0),
        mean: measure('length-m', height.mean, 0) });
    }
    return measure('length-m', height, 0);
  }

  function worldDetail(text, basis) {
    return basis === 'world' ? t('{value} (at world detail)', { value: text }) : text;
  }

  function climateRows(climate = {}) {
    const rows = [];
    if (climate.temp_annual_c !== undefined) {
      const mean = measure('temperature-c', climate.temp_annual_c, 1);
      rows.push([t('Temperature'), climate.temp_coldest_c !== undefined && climate.temp_warmest_c !== undefined
        ? t('{mean} a year · {cold} to {warm}', { mean,
          cold: measure('temperature-c', climate.temp_coldest_c, 1),
          warm: measure('temperature-c', climate.temp_warmest_c, 1) })
        : mean]);
    }
    if (climate.precip_mm !== undefined) rows.push([t('Rain'), measure('precipitation-mm-year', climate.precip_mm, 0)]);
    if (climate.wettest_season) {
      rows.push([t('Wettest season'), t(SEASONS[climate.wettest_season] || climate.wettest_season)]);
    }
    if (climate.driest_season) {
      rows.push([t('Driest season'), t(SEASONS[climate.driest_season] || climate.driest_season)]);
    }
    if (climate.snow_seasons) rows.push([t('Seasons with snow'), grouped(climate.snow_seasons, 1)]);
    if (climate.ice_share) rows.push([t('Under ice'), share(climate.ice_share)]);
    return rows;
  }

  function facts(rows) {
    const shown = rows.filter(row => row[1] !== null && row[1] !== undefined && row[1] !== '');
    if (!shown.length) return '';
    return `<dl class="continent-facts">${shown.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('')}</dl>`;
  }

  /* One named thing as a control: flies to it and opens its card. */
  function thingButton(row, extra = '') {
    const at = Array.isArray(row.at) ? row.at : [];
    const kind = row.kind === 'division' && DIVISION_TERMS[row.term] ? t(DIVISION_TERMS[row.term])
      : row.kind ? kindLabel(row.kind) : kindLabel('place', row.class);
    return `<button type="button" class="continent-thing" data-continent-feature="${escapeHtml(row.id)}"
        ${at.length === 2 ? `data-at="${at[0]},${at[1]}"` : ''}${row.area_km2 ? ` data-area="${row.area_km2}"` : ''}>
        <span class="continent-thing-name">${escapeHtml(row.name || row.id)}</span>
        <span class="continent-thing-kind">${escapeHtml(kind)}${extra ? ` · ${escapeHtml(extra)}` : ''}</span></button>`;
  }

  function things(title, rows, extra = () => '') {
    if (!rows?.length) return '';
    return `<h4 class="continent-subhead">${escapeHtml(title)}</h4>
      <ul class="continent-things">${rows.map(row => `<li>${thingButton(row, extra(row))}</li>`).join('')}</ul>`;
  }

  function nearestExtra(row) {
    return `${measure('distance-km', row.distance_km, 0)} ${row.direction || ''}`.trim();
  }

  function naming(record, tongue) {
    const parts = [];
    if (record?.meaning) parts.push(`“${record.meaning}”`);
    if (record?.say) parts.push(t('said {say}', { say: record.say }));
    if (tongue?.label) parts.push(t('in {tongue}', { tongue: tongue.label }));
    return parts.length ? `<p class="continent-dossier-meaning">${escapeHtml(parts.join(' · '))}</p>` : '';
  }

  /* Whether a dossier's subject can be focused on: a continent's things,
     and a region map's divisions. */
  function focusable(dossier) {
    if (!dossier) return false;
    if (dossier.region) return dossier.kind === 'division';
    if (dossier.type === 'place') return FOCUS_PLACES.has(dossier.place?.class);
    return FOCUS_KINDS.has(dossier.kind);
  }

  /* A named feature's or place's card. `options.worldId` for the place
     actions. */
  function cardHtml(dossier, options = {}) {
    const place = dossier.type === 'place' ? dossier.place || {} : null;
    const name = place ? place.name : dossier.name;
    const kind = place ? kindLabel('place', place.class)
      : dossier.kind === 'division' && DIVISION_TERMS[dossier.term] ? t(DIVISION_TERMS[dossier.term])
        : dossier.kind === 'author_region' && OWN_KIND_LABELS[dossier.own_kind] ? t(OWN_KIND_LABELS[dossier.own_kind])
          : kindLabel(dossier.kind);
    const id = place ? place.id : dossier.id;
    let rows = [];
    let lists = '';
    let actions = '';
    let lore = '';
    if (place) {
      // A region map's own places carry their people, livelihood and lord.
      const lord = dossier.lord ? `${dossier.lord.title} ${dossier.lord.name}` : null;
      rows = [
        [t('Population'), dossier.population ? grouped(dossier.population) : null],
        [t('Height'), measure('length-m', dossier.height_m, 0)],
        ...climateRows(dossier.climate),
        [t('Lord'), lord],
        [t('Realm'), place.realm?.name || null],
      ];
      lore = dossier.lore ? `<p class="continent-dossier-lore">${escapeHtml(dossier.lore)}</p>` : '';
      lists = things(t('Lies in'), (dossier.in || []).filter(row => row.kind !== 'continent').slice(0, 6))
        + things(t('Nearest places'), dossier.nearest_places, nearestExtra);
      const placeActions = globalThis.AtlasPlaceActions;
      if (placeActions && (place.actions || []).length) {
        // A region place's scene is kept at its gazetteer entry.
        actions = placeActions.rowHtml({ id: place.id, name: place.name, lat: place.lat, lon: place.lon,
          ...(options.region ? { gazetteerId: `regionplaces:${place.id}` } : {}) },
          { omit: ['inspect', 'journey-from', 'journey-to', 'write'], worldId: options.worldId,
            region: options.region || null });
      }
    } else if (dossier.kind === 'division') {
      const data = dossier.data || {};
      rows = [
        [t('Area'), measure('area-km2', data.area_km2, 0)],
        [t('Population'), data.population ? grouped(data.population) : null],
        [t('Seat'), data.seat || null],
        [t('Lord'), data.lord ? `${data.lord.title} ${data.lord.name}` : null],
        [t('Realm'), data.realm?.name || null],
      ];
      lists = things(t('What it holds'), (dossier.holds || []).slice(0, 12));
    } else {
      const data = dossier.data || {};
      const climate = data.climate || {};
      rows = [
        [t('Height'), heightText(data.height_m)],
        [t('Prominence'), measure('length-m', dossier.prominence_m ?? data.prominence_m, 0)],
        [t('Depth'), measure('length-m', dossier.depth_m ?? data.depth_m, 0)],
        [t('Length'), data.length_km && !['peak', 'pass', 'cape'].includes(dossier.kind) ? measure('distance-km', data.length_km, 0) : null],
        [t('Area'), data.area_km2 && !['peak', 'pass'].includes(dossier.kind) ? measure('area-km2', data.area_km2, 0) : null],
        [t('Discharge'), data.discharge_m3s ? worldDetail(measure('flow-m3s', data.discharge_m3s.value, 1), data.discharge_m3s.basis) : null],
        ...climateRows(climate),
        [t('Biome'), data.biome ? worldDetail(data.biome.dominant, data.biome.basis) : null],
        // A region no realm rules: its few people, and a wild land says so.
        [t('Population'), UNRULED_KINDS.has(dossier.kind) && data.population ? grouped(data.population) : null],
        [t('Realm'), data.wild ? t('None: no realm rules wild land') : data.realm?.dominant || null],
        // A region the author drew may take in the sea as well as the land.
        [t('Land'), dossier.kind === 'author_region' && Number.isFinite(Number(data.land_share))
          && data.land_share !== null ? share(data.land_share) : null],
      ];
      lists = things(t('Nearest places'), dossier.nearest_places, nearestExtra)
        + things(t('What it holds'), (dossier.holds || []).slice(0, 12));
      // The author's notes on a region of their own.
      lore = dossier.kind === 'author_region' && dossier.notes
        ? `<p class="continent-dossier-lore">${escapeHtml(dossier.notes)}</p>` : '';
    }
    if (dossier.source && dossier.id?.startsWith('earth-')) {
      rows.push([t('Source'), dossier.source]);
      if (dossier.latlon) {
        rows.push([t('Latitude'), grouped(dossier.latlon[0], 2) + '°'],
          [t('Longitude'), grouped(dossier.latlon[1], 2) + '°']);
      }
    }
    // On a disc a place is so far from the hub, on a bearing, as the map's
    // own readings say it (world/region_gazetteer.py _on_disc).
    if (dossier.hub) {
      rows.unshift([t('Where'), t('{distance} from the hub, bearing {bearing}°', {
        distance: measure('distance-km', dossier.hub.distance_km, 0), bearing: grouped(dossier.hub.bearing_deg) })]);
    }
    const focus = focusable(dossier)
      ? `<button type="button" class="btn btn-primary btn-sm" data-continent-focus="${escapeHtml(id)}">${escapeHtml(t('Focus'))}</button>`
      : '';
    return `<header class="continent-panel-head">
        <div class="continent-panel-title">
          <span class="continent-panel-kind">${escapeHtml(kind)}</span>
          <h3 id="continent-dossier-title">${escapeHtml(name || id)}</h3>
        </div>
        <button type="button" class="continent-panel-close" data-panel-close data-continent-close="card" aria-label="${escapeHtml(t('Close place card'))}">×</button>
      </header>
      <div class="continent-panel-body">
        ${naming(dossier.naming, dossier.tongue)}
        ${facts(rows)}
        ${lore}
        ${lists}
        <div class="continent-panel-actions">${focus}${actions}</div>
      </div>`;
  }

  /* A search's matches, features first, as the endpoint ranks them.
     `options.region` for a region map's own words. */
  function resultsHtml(body, limit = 12, options = {}) {
    const rows = [...(body?.features || []), ...(body?.places || [])];
    if (!rows.length) {
      const empty = options.region ? 'Nothing by that name in this region' : 'Nothing by that name on this continent';
      return `<p class="continent-find-empty">${escapeHtml(t(empty))}</p>`;
    }
    return `<ul class="continent-things" role="list">${rows.slice(0, limit).map(row => `<li>${thingButton(row)}</li>`).join('')}</ul>`;
  }

  function shareList(rows, label = row => row.name) {
    return (rows || []).map(row => `${label(row)} ${share(row.share)}`).join(', ') || null;
  }

  /* The map types a section links to: a continent view where the
     continent draws it, greyed out where it does not yet. */
  function mapTypes(ids, options) {
    const rows = (ids || []).map(id => {
      const title = options.title?.(id) || id;
      const target = options.viewFor?.(id);
      return target
        ? `<button type="button" class="continent-map-type" data-continent-map-type="${escapeHtml(id)}">${escapeHtml(t(title))}</button>`
        : `<button type="button" class="continent-map-type" disabled aria-disabled="true" title="${escapeHtml(t('Not on continent maps yet'))}">${escapeHtml(t(title))}</button>`;
    });
    if (!rows.length) return '';
    return `<div class="continent-map-types" role="group" aria-label="${escapeHtml(t('Maps that answer this'))}">${rows.join('')}</div>`;
  }

  /* A focus's side panel. `options`: `title(id)` and `viewFor(id)` for
     the map types. */
  function focusHtml(focus, options = {}) {
    const subject = focus.subject || {};
    const kind = subject.kind ? kindLabel(subject.kind) : kindLabel('place', subject.class);
    const water = focus.water || {};
    const ground = focus.ground || {};
    const life = focus.life || {};
    const peoples = focus.peoples || {};
    const types = focus.map_types || {};
    const body = {
      climate: facts(climateRows(focus.climate)),
      water: facts([
        [t('Coast'), water.coast_km ? measure('distance-km', water.coast_km, 0) : null],
        [t('Largest flow'), water.largest_discharge_m3s ? worldDetail(measure('flow-m3s', water.largest_discharge_m3s, 1), water.basis) : null],
        [t('Runoff'), water.runoff_mm !== undefined ? measure('precipitation-mm-year', water.runoff_mm, 0) : null],
        [t('Under rivers'), water.river_share ? share(water.river_share) : null],
        [t('Under lakes'), water.lake_share ? share(water.lake_share) : null],
      ]) + things(t('Rivers and lakes'), (water.rivers || []).slice(0, 8))
        + things(t('Its coasts'), (water.coasts || []).slice(0, 8)),
      ground: facts([
        [t('Height'), heightText(ground.height_m)],
        [t('Landforms'), shareList(ground.landforms)],
        [t('Bedrock'), shareList(ground.bedrock)],
      ]) + things(t('Its heights'), (ground.relief || []).slice(0, 8)),
      life: facts([
        [t('Biomes'), (life.biomes || []).length ? worldDetail(shareList(life.biomes), life.basis) : null],
        [t('Tree cover'), life.canopy !== undefined ? share(life.canopy) : null],
        [t('Farming potential'), life.farming_potential !== undefined ? share(life.farming_potential) : null],
      ]) + things(t('Its forests, moors and marshes'), (life.cover || []).slice(0, 8)),
      peoples: facts([
        [t('Realms'), shareList(peoples.realms, row => (row.tongue?.label
          ? `${row.name} (${row.tongue.label})` : row.name))],
        // A region division's own: its people, seat and lord.
        [t('Population'), peoples.population ? grouped(peoples.population) : null],
        [t('Seat'), peoples.seat || null],
        [t('Lord'), peoples.lord?.name ? `${peoples.lord.title || ''} ${peoples.lord.name}`.trim() : null],
        [t('Places'), Object.entries(peoples.places_by_class || {}).map(([cls, count]) => `${count} × ${kindLabel('place', cls)}`).join(', ') || null],
      ]) + things(t('Its places'), (focus.places || []).slice(0, 12)),
    };
    const sections = SECTIONS.map(([key, title]) => `<section class="continent-focus-section" data-focus-section="${key}">
        <h4 class="continent-focus-head">${escapeHtml(t(title))}</h4>
        ${body[key] || `<p class="continent-find-empty">${escapeHtml(t('Nothing measured here'))}</p>`}
        ${mapTypes(types[key], options)}
      </section>`).join('');
    return `<header class="continent-panel-head">
        <div class="continent-panel-title">
          <span class="continent-panel-kind">${escapeHtml(t('Focus · {kind}', { kind }))}</span>
          <h3 id="continent-focus-title">${escapeHtml(subject.name || subject.id || '')}</h3>
        </div>
        <button type="button" class="continent-panel-close" data-panel-close data-continent-close="focus" aria-label="${escapeHtml(t('Close focus'))}">×</button>
      </header>
      <div class="continent-panel-body">
        ${naming(focus.naming)}
        ${facts([[t('Area'), measure('area-km2', focus.area_km2, 0)]])}
        ${sections}
        <p class="continent-focus-note">${escapeHtml(t('Esc leaves the focus.'))}</p>
      </div>`;
  }

  return {
    KIND_LABELS, PLACE_LABELS, kindLabel, focusable, cardHtml, resultsHtml, focusHtml, escapeHtml,
  };
}));
