/*
 * Atlas Studio Travel domain.
 *
 * Route mathematics and server contracts stay in world.travel. This module
 * owns browser catalog state, journey rendering, solving, and listeners.
 */
(function (root, factory) {
  'use strict';
  const formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : root?.AtlasFormatting;
  const api = Object.freeze(factory(formatting));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTravel = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (formatting) {
  'use strict';

  function create(context = {}) {
    const doc = context.document;
    const state = context.state || {};
    const request = context.fetch;
    const escapeHtml = formatting.escapeHtml;
    const displayUnit = context.displayUnit;
    let initialized = false;

    function travelElements() {
      return {
        start: doc.getElementById('travel-start'),
        end: doc.getElementById('travel-end'),
        mode: doc.getElementById('travel-mode'),
        season: doc.getElementById('travel-season'),
        profile: doc.getElementById('travel-profile'),
        partySize: doc.getElementById('travel-party-size'),
        solve: doc.getElementById('travel-solve'),
        saveCampaign: doc.getElementById('travel-save-campaign'),
        swap: doc.getElementById('travel-swap'),
        note: doc.getElementById('travel-note'),
        title: doc.getElementById('travel-title'),
        subtitle: doc.getElementById('travel-subtitle'),
        image: doc.getElementById('travel-map-image'),
        overlay: doc.getElementById('travel-route-overlay'),
        empty: doc.getElementById('travel-map-empty'),
        results: doc.getElementById('travel-results'),
      };
    }

    function resetTravelLab() {
      state.travelCatalog = null;
      state.travelResult = null;
      state.travelDisplayedAlternative = null;
      const el = travelElements();
      if (el.start) el.start.innerHTML = '<option value="">Open a world first</option>';
      if (el.end) el.end.innerHTML = '<option value="">Open a world first</option>';
      if (el.mode) el.mode.innerHTML = '<option value="">Open a world first</option>';
      if (el.season) el.season.innerHTML = '<option value="">Open a world first</option>';
      if (el.profile) el.profile.innerHTML = '<option value="">Open a world first</option>';
      [el.start, el.end, el.mode, el.season, el.profile, el.partySize, el.swap]
        .forEach(control => { if (control) control.disabled = true; });
      if (el.solve) el.solve.disabled = true;
      if (el.saveCampaign) el.saveCampaign.disabled = true;
      if (el.note) el.note.textContent = 'Commit or open a generated world to begin.';
      if (el.title) el.title.textContent = 'Open a world to plan a journey';
      if (el.subtitle) el.subtitle.textContent = 'Travel uses the saved terrain, settlements, roads and seasons of a committed world.';
      if (el.image) el.image.removeAttribute('src');
      if (el.overlay) el.overlay.innerHTML = '';
      if (el.empty) {
        el.empty.textContent = 'Open a world from Home, or build one in Create, to calculate a journey.';
        el.empty.classList.remove('hidden');
      }
      if (el.results) el.results.innerHTML = '<div class="empty-state"><p>Journey distance, travel time, crossings, hazards and useful resources will appear here.</p></div>';
    }

    function placeOption(place) {
      const flags = [place.tier, place.kind, place.port ? 'port' : null].filter(Boolean).join(' · ');
      return `<option value="${escapeHtml(place.id)}">${escapeHtml(place.name)} — ${escapeHtml(flags)}</option>`;
    }

    function refreshTravelModes() {
      const el = travelElements();
      const places = state.travelCatalog?.places || [];
      const byId = new Map(places.map(place => [place.id, place]));
      const start = byId.get(el.start?.value);
      const end = byId.get(el.end?.value);
      const prior = el.mode?.value || 'foot';
      if (!el.mode) return;
      el.mode.innerHTML = (state.travelCatalog?.modes || []).map(mode => {
        const allowed = Boolean(start?.modes?.includes(mode.id) && end?.modes?.includes(mode.id));
        return `<option value="${escapeHtml(mode.id)}" ${allowed ? '' : 'disabled'}>${escapeHtml(mode.label)}${allowed ? '' : ' — endpoints unavailable'}</option>`;
      }).join('');
      const keep = [...el.mode.options].find(option => option.value === prior && !option.disabled);
      el.mode.value = keep ? prior : ([...el.mode.options].find(option => !option.disabled)?.value || '');
      if (el.solve) el.solve.disabled = !start || !end || start.id === end.id || !el.mode.value;
    }

    async function loadTravelLab(options = {}) {
      if (!doc.getElementById('tab-travel')) return;
      if (!state.activeWorldId) {
        resetTravelLab();
        return;
      }
      if (state.travelCatalog?.worldId === state.activeWorldId && !options.force) return;
      const el = travelElements();
      if (el.note) el.note.textContent = 'Reading named places and route surfaces…';
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/travel/places`);
        const catalog = await response.json();
        if (!response.ok) throw new Error(catalog.error || 'Could not load travel places');
        catalog.worldId = state.activeWorldId;
        state.travelCatalog = catalog;
        state.travelResult = null;
        [el.start, el.end, el.mode, el.season, el.profile, el.partySize, el.swap]
          .forEach(control => { if (control) control.disabled = false; });
        const optionsHtml = catalog.places.map(placeOption).join('');
        el.start.innerHTML = optionsHtml;
        el.end.innerHTML = optionsHtml;
        if (catalog.places.length > 1) {
          const origin = catalog.places[0];
          const nearby = catalog.places.slice(1).reduce((best, place) => {
            const dlon = Math.min(Math.abs(place.lon - origin.lon), 360 - Math.abs(place.lon - origin.lon));
            const score = (place.lat - origin.lat) ** 2 + (dlon * Math.cos(origin.lat * Math.PI / 180)) ** 2;
            return !best || score < best.score ? { id: place.id, score } : best;
          }, null);
          if (nearby) el.end.value = nearby.id;
        }
        el.season.innerHTML = catalog.seasons.map(row =>
          `<option value="${escapeHtml(row.id)}">${escapeHtml(row.label)}</option>`).join('');
        el.profile.innerHTML = (catalog.profiles || [{ id: 'balanced', label: 'Balanced' }]).map(row =>
          `<option value="${escapeHtml(row.id)}">${escapeHtml(row.label)}</option>`).join('');
        el.image.src = `/api/worlds/${encodeURIComponent(state.activeWorldId)}/file/01_relief.png`;
        el.empty?.classList.add('hidden');
        el.overlay.innerHTML = '';
        if (el.note) el.note.textContent = catalog.note;
        refreshTravelModes();
      } catch (error) {
        resetTravelLab();
        if (el.note) el.note.textContent = error.message;
      }
    }

    function travelSvgGeometry(coordinates) {
      const segments = [];
      let current = [];
      for (const point of coordinates || []) {
        const lon = Number(point[0]);
        const lat = Number(point[1]);
        if (current.length && Math.abs(lon - current[current.length - 1].lon) > 180) {
          if (current.length > 1) segments.push(current);
          current = [];
        }
        current.push({ lon, lat, x: (lon + 180) / 360 * 1000, y: (90 - lat) / 180 * 500 });
      }
      if (current.length > 1) segments.push(current);
      return segments;
    }

    function renderTravelRouteGeometry(route, colour = null) {
      const el = travelElements();
      const segments = travelSvgGeometry(route?.coordinates);
      const polylines = segments.map(points => {
        const value = points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ');
        return `<polyline class="travel-route-shadow" points="${value}"></polyline><polyline class="travel-route-line" ${colour ? `style="--travel-route-colour:${escapeHtml(colour)}"` : ''} points="${value}"></polyline>`;
      }).join('');
      const first = route.coordinates[0];
      const last = route.coordinates[route.coordinates.length - 1];
      const marker = (point, cls) => `<circle class="${cls}" cx="${((point[0] + 180) / 360 * 1000).toFixed(2)}" cy="${((90 - point[1]) / 180 * 500).toFixed(2)}" r="6"></circle>`;
      el.overlay.innerHTML = polylines + marker(first, 'travel-route-start') + marker(last, 'travel-route-end');
    }

    function travelElevationChart(profile) {
      const samples = profile?.samples || [];
      if (samples.length < 2) return '<p class="side-note">Elevation samples are unavailable.</p>';
      const maxDistance = Math.max(1, Number(samples.at(-1).distance_km));
      const values = samples.map(row => Number(row.elevation_m));
      const low = Math.min(...values);
      const high = Math.max(...values);
      const span = Math.max(1, high - low);
      const points = samples.map(row => {
        const x = Number(row.distance_km) / maxDistance * 700;
        const y = 122 - (Number(row.elevation_m) - low) / span * 104;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      }).join(' ');
      return `<svg class="travel-elevation-chart" viewBox="0 0 700 140" preserveAspectRatio="none" role="img" aria-label="Elevation profile from ${escapeHtml(displayUnit('length-m', low, 0))} to ${escapeHtml(displayUnit('length-m', high, 0))}">
        <line x1="0" y1="122" x2="700" y2="122"></line>
        <polygon points="0,122 ${points} 700,122"></polygon>
        <polyline points="${points}"></polyline>
        <text x="4" y="14">${escapeHtml(displayUnit('length-m', high, 0))}</text><text x="4" y="136">${escapeHtml(displayUnit('length-m', low, 0))}</text>
      </svg>`;
    }

    async function showTravelRouteChoice(index) {
      const result = state.travelResult;
      if (!result) return;
      const choice = index < 0 ? result : result.alternatives?.[index];
      if (!choice?.route) return;
      if (index >= 0) {
        const el = travelElements();
        if (el.profile) el.profile.value = choice.profile;
        if (el.note) el.note.textContent = `Recalculating ${choice.profile_label} as the active journey…`;
        await solveTravelRoute();
        return;
      }
      state.travelDisplayedAlternative = index;
      const colours = ['#71bfd0', '#db8a73', '#a7c86f'];
      renderTravelRouteGeometry(choice.route, index < 0 ? null : colours[index % colours.length]);
      const el = travelElements();
      el.subtitle.textContent = index < 0
        ? `${result.mode_label} · ${result.season_label} · ${result.profile_label || 'Balanced'} · ${displayUnit('distance-km', result.distance_km, 0)}`
        : `Map showing ${choice.profile_label} alternative · ${displayUnit('distance-km', choice.distance_km, 0)} · ${choice.travel_days.toLocaleString()} days`;
      doc.querySelectorAll('[data-travel-choice]').forEach(button =>
        button.classList.toggle('active', Number(button.dataset.travelChoice) === index));
    }

    function renderTravelRoute(result) {
      const el = travelElements();
      state.travelResult = result;
      state.travelDisplayedAlternative = -1;
      if (el.saveCampaign) el.saveCampaign.disabled = false;
      el.title.textContent = `${result.start.name} → ${result.end.name}`;
      el.subtitle.textContent = `${result.mode_label} · ${result.season_label} · ${result.profile_label || 'Balanced'} · ${displayUnit('distance-km', result.distance_km, 0)}`;
      renderTravelRouteGeometry(result.route);

      const hazardHtml = result.hazards?.length
        ? result.hazards.map(row => `<li><strong>${escapeHtml(row.label)}</strong><span>${Math.round(row.share * 100)}% of route</span></li>`).join('')
        : '<li><strong>No dominant mapped hazard</strong><span>Local difficulties still apply</span></li>';
      const resourceHtml = result.resources_encountered?.length
        ? result.resources_encountered.map(value => `<span class="travel-chip">${escapeHtml(value)}</span>`).join('')
        : '<span class="travel-chip muted">No dominant prospectivity province crossed</span>';
      const elevation = result.elevation_profile || {};
      const current = result.current_advantage;
      const wind = result.wind_advantage;
      const nautical = result.nautical || {};
      const isShip = result.mode === 'ship';
      const supplies = result.supplies || {};
      const tolls = result.tolls || {};
      const markets = result.market_opportunities || [];
      const stops = result.market_stops || [];
      const marketHtml = markets.length ? markets.map(row => `
        <li><strong>${escapeHtml(row.goods)}</strong><span>${escapeHtml(row.source)} · ${Math.round(row.route_share * 100)}%</span></li>`).join('')
        : '<li><strong>No dominant trade good inferred</strong><span>Author interpretation required</span></li>';
      const stopHtml = stops.length ? stops.map(row =>
        `<span class="travel-chip">${escapeHtml(row.name)}${row.port ? ' · port' : ''}</span>`).join('')
        : `<span class="travel-chip muted">No named market lies within ${escapeHtml(displayUnit('distance-km', 180, 0))} of the solved path</span>`;
      const borderHtml = tolls.border_legs?.length ? tolls.border_legs.map(row =>
        `<li><strong>${escapeHtml(row.from)} → ${escapeHtml(row.to)}</strong><span>checkpoint or tariff scene</span></li>`).join('')
        : '<li><strong>No mapped realm frontier</strong><span>No formal border toll inferred</span></li>';
      const alternativesHtml = [
        `<button type="button" class="travel-alternative active" data-travel-choice="-1"><strong>${escapeHtml(result.profile_label || 'Balanced')}</strong><span>${result.travel_days} days · primary analysis</span></button>`,
        ...(result.alternatives || []).map((row, index) => `<button type="button" class="travel-alternative" data-travel-choice="${index}"><strong>${escapeHtml(row.profile_label)}</strong><span>${row.travel_days} days · ${isShip ? `${row.route_difference_pct}% different` : `${Math.round(row.road_share * 100)}% road · ${row.route_difference_pct}% different`}</span></button>`),
      ].join('');
      const routeMetrics = isShip ? `
          <article><span>Open water</span><strong>${escapeHtml(displayUnit('distance-km', nautical.open_water_distance_km || 0, 0))}</strong><small>${Math.round(Number(nautical.open_water_share || 0) * 100)}% beyond coastal cells</small></article>
          <article><span>Longest sea leg</span><strong>${escapeHtml(displayUnit('distance-km', nautical.longest_open_water_leg_km || 0, 0))}</strong><small>${Number(nautical.longest_open_water_leg_days || 0).toLocaleString()} days without coastal shelter</small></article>
          <article><span>Port interval</span><strong>${escapeHtml(displayUnit('distance-km', nautical.longest_port_interval_km || 0, 0))}</strong><small>longest gap between plausible calls</small></article>
          <article><span>Current effect</span><strong>${current ? `${current.estimated_speed_effect_pct > 0 ? '+' : ''}${current.estimated_speed_effect_pct}%` : '—'}</strong><small>${escapeHtml(current?.interpretation || 'No current field saved')}</small></article>
          <article><span>Wind effect</span><strong>${wind ? `${wind.estimated_speed_effect_pct > 0 ? '+' : ''}${wind.estimated_speed_effect_pct}%` : '—'}</strong><small>${escapeHtml(wind?.interpretation || 'No wind field saved')}</small></article>` : `
          <article><span>Total ascent</span><strong>${escapeHtml(displayUnit('length-m', elevation.ascent_m || 0, 0))}</strong><small>${escapeHtml(displayUnit('length-m', elevation.highest_m || 0, 0))} highest route point</small></article>
          <article><span>Realm borders</span><strong>${result.border_crossings}</strong><small>territory transitions</small></article>
          <article><span>River crossings</span><strong>${result.river_crossings}</strong><small>mapped channel encounters</small></article>
          <article><span>Established road</span><strong>${Math.round(result.road_share * 100)}%</strong><small>share of solved route</small></article>
          <article><span>Objective</span><strong>${escapeHtml(result.profile_label || 'Balanced')}</strong><small>${escapeHtml(result.profile_description || '')}</small></article>`;
      const profilePanel = isShip ? `
        <div class="travel-elevation-panel">
          <div><span class="eyebrow">Nautical exposure</span><strong>${Number(nautical.port_calls?.length || 0)} plausible port calls · ${Number(nautical.longest_port_interval_days || 0)} days longest interval</strong></div>
          <p class="side-note">The sea model follows bathymetry only as navigable water; seabed depth is never counted as vessel ascent.</p>
        </div>` : `
        <div class="travel-elevation-panel">
          <div><span class="eyebrow">Elevation profile</span><strong>${escapeHtml(displayUnit('length-m', elevation.ascent_m || 0, 0))} up · ${escapeHtml(displayUnit('length-m', elevation.descent_m || 0, 0))} down</strong></div>
          ${travelElevationChart(elevation)}
        </div>`;
      const logisticsPanel = isShip ? `
        <div class="travel-analysis travel-logistics">
          <article><span class="eyebrow">Vessel capacity · ${Number(result.party_size || 4)} travellers</span><ul>
            <li><strong>Estimated displacement</strong><span>${escapeHtml(displayUnit('mass-tonnes', nautical.estimated_displacement_tonnes || 0, 1))}</span></li>
            <li><strong>Working cargo</strong><span>${escapeHtml(displayUnit('mass-tonnes', nautical.estimated_cargo_capacity_tonnes || 0, 1))}</span></li>
            <li><strong>Potable-water capacity</strong><span>${escapeHtml(displayUnit('volume-l', nautical.potable_water_capacity_l || 0, 0))}</span></li>
            <li><strong>Voyage food</strong><span>${escapeHtml(displayUnit('mass-kg', nautical.food_kg || 0, 0))}</span></li>
          </ul><p>${escapeHtml(nautical.note || '')}</p></article>
          <article><span class="eyebrow">Ports and sea room</span><div class="travel-chips">${nautical.port_calls?.length ? nautical.port_calls.map(row => `<span class="travel-chip">${escapeHtml(row.name)} · ${escapeHtml(displayUnit('distance-km', row.distance_along_route_km, 0))}</span>`).join('') : '<span class="travel-chip muted">No intermediate named port near the route</span>'}</div></article>
        </div>` : `
        <div class="travel-analysis travel-logistics">
          <article><span class="eyebrow">Provisioning · party of ${Number(supplies.party_size || result.party_size || 4)}</span><ul>
            <li><strong>Food plan</strong><span>${escapeHtml(displayUnit('mass-kg', supplies.food_kg || 0, 0))}</span></li>
            <li><strong>Daily water</strong><span>${escapeHtml(displayUnit('volume-l', supplies.water_l_per_day || 0, 0))}</span></li>
            <li><strong>Water reserve</strong><span>${escapeHtml(displayUnit('volume-l', supplies.recommended_water_reserve_l || 0, 0))} · ${Number(supplies.longest_dry_stretch_days || 0)} dry days</span></li>
            ${supplies.resupply_warning ? `<li class="travel-warning"><strong>Dry-gap demand</strong><span>${escapeHtml(displayUnit('volume-l', supplies.water_required_for_dry_stretch_l || 0, 0))} before resupply</span></li>` : ''}
            ${supplies.pack_animals ? `<li><strong>Pack animals</strong><span>${supplies.pack_animals} · ${escapeHtml(displayUnit('mass-kg', supplies.fodder_kg_per_day, 0))} fodder/day</span></li>` : ''}
          </ul>${supplies.resupply_warning ? `<p class="travel-warning-copy">${escapeHtml(supplies.resupply_warning)}</p>` : ''}<p>${escapeHtml(supplies.note || '')}</p></article>
          <article><span class="eyebrow">Markets and resupply</span><ul>${marketHtml}</ul><div class="travel-chips">${stopHtml}</div></article>
        </div>`;
      el.results.innerHTML = `
        <div class="travel-metrics">
          <article><span>Distance</span><strong>${escapeHtml(displayUnit('distance-km', result.distance_km, 0))}</strong><small>great-circle path length</small></article>
          <article><span>Estimated time</span><strong>${result.travel_days.toLocaleString()} days</strong><small>terrain and season adjusted</small></article>
          ${routeMetrics}
        </div>
        <div class="travel-route-choices"><span class="eyebrow">Map route</span><div>${alternativesHtml}</div></div>
        ${profilePanel}
        <div class="travel-analysis">
          <article><span class="eyebrow">Journey pressures</span><ul>${hazardHtml}</ul></article>
          <article><span class="eyebrow">Trade and extraction</span><div class="travel-chips">${resourceHtml}</div></article>
        </div>
        ${logisticsPanel}
        ${isShip ? '' : `<div class="travel-analysis travel-logistics">
          <article><span class="eyebrow">Borders and toll pressure</span><ul>${borderHtml}</ul></article>
          <article><span class="eyebrow">Authoring budget</span><ul>
            <li><strong>Suggested toll burden</strong><span>${Number(tolls.suggested_trade_units || 0).toLocaleString()} trade units · ${escapeHtml(tolls.pressure || 'none')}</span></li>
            <li><strong>Likely border delay</strong><span>${Number(tolls.estimated_delay_days || 0).toLocaleString()} days</span></li>
          </ul><p>${escapeHtml(tolls.note || '')}</p></article>
        </div>`}
        <p class="travel-grid-note">${escapeHtml(result.grid_note)}</p>`;
    }

    async function solveTravelRoute() {
      if (!state.activeWorldId) return;
      const el = travelElements();
      el.solve.disabled = true;
      el.solve.textContent = 'Calculating…';
      if (el.note) el.note.textContent = 'Solving across the saved world grid…';
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/travel/route`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            start_id: el.start.value,
            end_id: el.end.value,
            mode: el.mode.value,
            season: el.season.value,
            profile: el.profile?.value || 'balanced',
            party_size: Number(el.partySize?.value || 4),
          }),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Could not solve that journey');
        renderTravelRoute(result);
        if (el.note) el.note.textContent = 'Route calculated from the committed world. Change an input to test another journey.';
      } catch (error) {
        if (el.note) el.note.textContent = error.message;
      } finally {
        el.solve.textContent = 'Calculate journey';
        refreshTravelModes();
      }
    }

    const handlers = {
      start: () => refreshTravelModes(),
      end: () => refreshTravelModes(),
      solve: () => solveTravelRoute(),
      saveCampaign: () => context.saveToCampaign(),
      results: event => {
        const button = event.target.closest('[data-travel-choice]');
        if (button) showTravelRouteChoice(Number(button.dataset.travelChoice));
      },
      swap: () => {
        const el = travelElements();
        const start = el.start.value;
        el.start.value = el.end.value;
        el.end.value = start;
        refreshTravelModes();
      },
    };

    function init() {
      if (initialized) return controller;
      const el = travelElements();
      el.start?.addEventListener('change', handlers.start);
      el.end?.addEventListener('change', handlers.end);
      el.solve?.addEventListener('click', handlers.solve);
      el.saveCampaign?.addEventListener('click', handlers.saveCampaign);
      el.results?.addEventListener('click', handlers.results);
      el.swap?.addEventListener('click', handlers.swap);
      initialized = true;
      return controller;
    }

    function dispose() {
      if (!initialized) return;
      const el = travelElements();
      el.start?.removeEventListener('change', handlers.start);
      el.end?.removeEventListener('change', handlers.end);
      el.solve?.removeEventListener('click', handlers.solve);
      el.saveCampaign?.removeEventListener('click', handlers.saveCampaign);
      el.results?.removeEventListener('click', handlers.results);
      el.swap?.removeEventListener('click', handlers.swap);
      initialized = false;
    }

    const controller = Object.freeze({
      init,
      render: renderTravelRoute,
      dispose,
      elements: travelElements,
      reset: resetTravelLab,
      placeOption,
      refreshModes: refreshTravelModes,
      load: loadTravelLab,
      svgGeometry: travelSvgGeometry,
      renderGeometry: renderTravelRouteGeometry,
      elevationChart: travelElevationChart,
      showRouteChoice: showTravelRouteChoice,
      solve: solveTravelRoute,
    });
    return controller;
  }

  return { create };
}));
