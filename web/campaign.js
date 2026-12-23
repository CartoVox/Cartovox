(function attachAtlasCampaign(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasCampaign = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function campaignModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  // Exports and saved records stay English.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // Server text said from the message beside its English.
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say?.(sidecar, english) ?? english;

  /* --- a journey's weather, as the campaign keeps it -----------------------
     The Travel tab reads the weather day by day; the campaign keeps a
     compact copy so the table can see what the party sailed into. */
  const groundRowKeys = ['ground_midday_c', 'ground_predawn_c', 'ground_c', 'ground_light', 'ground',
    'ground_stellar_flux_wm2', 'ground_declination_deg', 'ground_pressure_bar',
    'ground_energy_residual_wm2', 'ground_cycle_change_c', 'ground_spinup_days', 'lat', 'lon', 'day_of_year'];
  const groundSummaryKeys = ['ground_reading_version', 'ground_days',
    'scorching_ground_days', 'hottest_ground_c', 'hottest_ground', 'underfoot', 'ground_light'];
  // A world whose star never moves has one steady ground per place, not a
  // midday and a pre-dawn (world/fixed_light_ground.py).
  const groundLightWords = { day: 'the star never sets', twilight: 'permanent twilight', night: 'permanent night' };
  const supplied = (value, keys) => Object.fromEntries(keys.filter(key =>
    Object.prototype.hasOwnProperty.call(value, key)).map(key => [key, value[key]]));

  function weatherRouteStatus(track) {
    const original = track?.weather?.original_route;
    if (!Array.isArray(original) || original.length < 2) return 'unknown';
    const current = track.coordinates;
    const matches = Array.isArray(current) && current.length === original.length
      && original.every((point, index) => Array.isArray(current[index])
        && Math.abs(current[index][1] - point[1]) <= 0.0000011
        && Math.abs(((current[index][0] - point[0] + 540) % 360) - 180) <= 0.0000011);
    return matches ? 'same' : 'changed';
  }

  function weatherRouteNote(track) {
    const status = weatherRouteStatus(track);
    return status === 'changed'
      ? 'Journey path changed. This weather belongs to the original planned route.'
      : status === 'same' ? 'This weather belongs to the displayed journey path.'
        : 'Original planned route was not recorded; its match to this path is unknown.';
  }

  function groundRowNote(row) {
    const parts = [];
    if (Number.isFinite(row.ground_midday_c)) parts.push(t('midday ground {temperature}', { temperature: Units.format('temperature-c', row.ground_midday_c) }));
    if (Number.isFinite(row.ground_predawn_c)) parts.push(t('predawn ground {temperature}', { temperature: Units.format('temperature-c', row.ground_predawn_c) }));
    if (Number.isFinite(row.ground_c)) parts.push(t('ground {temperature} day and night', { temperature: Units.format('temperature-c', row.ground_c) }));
    if (groundLightWords[row.ground_light]) parts.push(groundLightWords[row.ground_light]);
    if (row.ground) parts.push(row.ground);
    return parts.join(' · ');
  }

  function trackWeatherFromRoute(data) {
    if (!data?.available || !data.chosen?.summary) return null;
    const summary = data.chosen.summary;
    const ship = data.mode === 'ship';
    const timeline = (data.chosen.timeline || []).map(row => {
      const flags = [];
      (row.storms || []).forEach(storm => flags.push(
        `${storm.name || 'winter front'} · ${storm.category} · ${storm.distance_km} km`));
      if (row.gust_ms) flags.push(`gusts ${row.gust_ms} m/s`);
      (row.extremes || []).forEach(spell => flags.push(spell.kind === 'heatwave'
        ? t('heatwave, up to {temperature}', { temperature: Units.format('temperature-c', spell.temperature_c) }) : t('cold snap, down to {temperature}', { temperature: Units.format('temperature-c', spell.temperature_c) })));
      if (row.ice) flags.push('sea ice');
      if (Number(row.rain) >= 0.45) flags.push('rain');
      if (ship && Number(row.alignment) < -0.2) flags.push('headwind');
      return {
        day: row.day, date: row.date, at_sea: Boolean(row.at_sea),
        wind_ms: row.wind_ms, wind_toward: row.wind_toward,
        temperature_c: row.temperature_c, flags,
        ...supplied(row, groundRowKeys),
      };
    });
    return {
      seed: data.seed, mode: data.mode,
      climate_revision: data.climate_revision, reading_version: data.reading_version,
      radius_km: data.radius_km, steps: data.steps,
      options: data.options ? { ...data.options } : undefined,
      departure_day: summary.departure_day, departure_date: summary.departure_date,
      arrival_date: summary.arrival_date, adjusted_days: summary.adjusted_days,
      wind_effect_pct: summary.wind_effect_pct, risk: summary.risk, verdict: summary.verdict,
      cyclones: summary.cyclones, fronts: summary.fronts, ice_days: summary.ice_days,
      ...supplied(summary, ['worst_gust_ms', 'heatwave_days', 'cold_snap_days']),
      sheet_saved: Boolean(data.sheet_saved),
      ...supplied(summary, groundSummaryKeys),
      ...(summary.ground_forcing ? { ground_forcing: {
        ...summary.ground_forcing, sources: { ...summary.ground_forcing.sources },
        ...(summary.ground_forcing.atmosphere ? { atmosphere: { ...summary.ground_forcing.atmosphere } } : {}) } } : {}),
      ...(summary.ground_status ? { ground_status: { ...summary.ground_status } } : {}),
      ...(data.original_route ? { original_route: data.original_route.map(point => [...point]) } : {}),
      timeline,
      encounters: (data.chosen.encounters || []).map(row => ({
        name: row.name, kind: row.kind, category: row.category, day: row.day,
        distance_km: row.distance_km, ...supplied(row, ['gust']) })),
      tides: (data.tides || []).map(row => ({
        name: row.name, state: row.state, typical_range_m: row.typical_range_m,
        expected_range_m: row.expected_range_m,
        days_to_next_spring_tide: row.days_to_next_spring_tide })),
      note: data.note || '',
    };
  }

  function weatherTimelineMarkdown(track, worldName = '') {
    const weather = track?.weather;
    if (!weather) return '';
    const lines = [`# ${track.title || 'Journey'} — weather timeline`, ''];
    if (worldName) lines.push(`World: ${worldName}  `);
    lines.push(`Leaves ${weather.departure_date} · arrives ${weather.arrival_date}  `);
    lines.push(`Verdict: ${weather.verdict} (risk ${Math.round(Number(weather.risk || 0) * 100)} of 100) · `
      + `${weather.adjusted_days} days`
      + (weather.mode === 'ship' ? ` · wind ${weather.wind_effect_pct > 0 ? '+' : ''}${weather.wind_effect_pct}% along the course` : '')
      + ` · ${weather.cyclones} cyclones and ${weather.fronts} fronts within reach · ${weather.ice_days} ice days  `);
    if (Number.isFinite(weather.worst_gust_ms) || weather.heatwave_days || weather.cold_snap_days) lines.push(
      [Number.isFinite(weather.worst_gust_ms) && weather.worst_gust_ms > 0 ? `Strongest gust ${weather.worst_gust_ms} m/s` : '',
        weather.heatwave_days ? `${weather.heatwave_days} heatwave days` : '',
        weather.cold_snap_days ? `${weather.cold_snap_days} cold-snap days` : ''].filter(Boolean).join(' · ') + '  ');
    lines.push(`Weather seed ${weather.seed}${weather.sheet_saved ? ' (saved sheet)' : ''}`, '');
    if (weather.options) lines.push(`Storm settings: frequency ${weather.options.frequency}, `
      + `intensity ${weather.options.intensity}, variability ${weather.options.variability}.`, '');
    lines.push('Recorded plan: these saved conditions are not recalculated when the world changes.', '');
    lines.push(weatherRouteNote(track), '');
    if (weather.original_route) {
      lines.push('## Original planned route', '', 'Coordinates are longitude, latitude in degrees.', '',
        '```json', JSON.stringify(weather.original_route), '```', '');
    }
    if (Number.isFinite(weather.hottest_ground_c)) lines.push(
      `Hottest ground: ${Units.format('temperature-c', weather.hottest_ground_c)}${weather.hottest_ground ? ` (${weather.hottest_ground})` : ''}. `
      + `${weather.scorching_ground_days ?? 'Unknown'} scorching days of ${weather.ground_days ?? 'unknown'} ground readings.`, '');
    if (weather.ground_status?.status === 'unavailable') lines.push(
      `Ground underfoot: ${weather.ground_status.note}`, '');
    if (weather.ground_forcing) lines.push('## Saved ground forcing', '',
      'Applied sunlight is in W/m2; declination is in degrees. These inputs accompany the saved ground readings.', '',
      '```json', JSON.stringify(weather.ground_forcing, null, 2), '```', '');
    if (weather.tides?.length) {
      lines.push('## Tides at the ports', '');
      weather.tides.forEach(row => lines.push(
        `- ${row.name}: ${row.state}, ${row.expected_range_m} m range (typical ${row.typical_range_m} m)`
        + (row.days_to_next_spring_tide !== null && row.days_to_next_spring_tide !== undefined
          ? `, next spring tide in ${row.days_to_next_spring_tide} days` : '')));
      lines.push('');
    }
    if (weather.encounters?.length) {
      lines.push('## Storms within reach', '');
      weather.encounters.forEach(row => lines.push(
        `- Day ${row.day}: ${row.name || 'winter front'} (${row.category}), ${row.distance_km} km off`
        + (Number.isFinite(row.gust) ? `, gusts ${row.gust} m/s` : '')));
      lines.push('');
    }
    lines.push('## Day by day', '', '| Day | Date | Where | Wind | Temperature | Notes |', '| --- | --- | --- | --- | --- | --- |');
    (weather.timeline || []).forEach(row => lines.push(
      `| ${row.day} | ${row.date} | ${row.at_sea ? 'at sea' : 'ashore'} | ${row.wind_ms} m/s toward ${row.wind_toward} `
      + `| ${Units.format('temperature-c', row.temperature_c)} | ${[...(row.flags || []), groundRowNote(row),
        Number.isFinite(row.ground_stellar_flux_wm2) ? `sunlight ${row.ground_stellar_flux_wm2} W/m2` : '',
        Number.isFinite(row.ground_declination_deg) ? `declination ${row.ground_declination_deg}°` : '',
        Number.isFinite(row.ground_pressure_bar) ? `local pressure ${row.ground_pressure_bar} bar` : '']
        .filter(Boolean).join('; ').replace(/\|/g, '\\|').replace(/[\r\n]+/g, ' ')} |`));
    lines.push('');
    if (weather.note) lines.push(`_${weather.note}_`, '');
    return lines.join('\n');
  }

  const trackWork = (task, options) => Helpers.trackWork(task, options);

  /* --- a starter card's picture --------------------------------------------
     The world's own relief map round where the campaign starts, and where it
     is bound when it travels: the World map's tiles (world/map_tiles.py,
     equirectangular, 2^(level+1) by 2^level tiles of 512 pixels), which the
     server keeps on disk and the browser keeps by revision. Every position
     is a share of the frame, so the picture fits any card width. */
  const STARTER_ART_ASPECT = 0.42;
  const STARTER_ART_SPAN = 11;
  /* Each template's own framing, as a share of STARTER_ART_SPAN: the
     intrigue close on its capital's streets, the one-shot on its place of
     power, the hexcrawl wide over the wilds round its frontier town. Two
     starts a few hundred kilometres apart were two near-identical coasts. */
  const STARTER_ART_ZOOM = { intrigue: 0.3, oneshot: 0.5, hexcrawl: 2.2 };
  // The share of the frame above its caption, where the places are drawn.
  const STARTER_ART_CLEAR = 0.72;
  const TILE_PX = 512;

  /* `deviceWidth`: the card's width in device pixels, so the level drawn
     has at least that many tile pixels across the frame. */
  function starterArtFrame(start, destination, maxLevel = 8, deviceWidth = 512, template = '') {
    const lon = Number(start?.lon), lat = Number(start?.lat);
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
    const there = Number.isFinite(Number(destination?.lon)) && Number.isFinite(Number(destination?.lat))
      ? { lon: Number(destination.lon), lat: Number(destination.lat) } : null;
    let centreLon = lon, centreLat = lat, span = STARTER_ART_SPAN * (STARTER_ART_ZOOM[template] || 1);
    if (there) {
      // Framed the shorter way round the world, with room about both.
      const eastward = ((there.lon - lon + 540) % 360) - 180;
      centreLon = lon + eastward / 2;
      centreLat = (lat + there.lat) / 2;
      span = Math.max(span, Math.abs(eastward) * 1.5,
        Math.abs(there.lat - lat) * 1.4 / (STARTER_ART_ASPECT * STARTER_ART_CLEAR));
    }
    span = Math.min(span, 360);
    // The first level with as many tile pixels across the span as the card
    // has device pixels: sharp on a Retina screen and at 2560, and only a
    // few tiles across and down.
    const wanted = Math.max(256, Number(deviceWidth) || 512);
    const level = Math.max(0, Math.min(maxLevel, Math.ceil(Math.log2(wanted * 360 / (span * 2 * TILE_PX)))));
    const worldWidth = 2 * TILE_PX * 2 ** level, worldHeight = worldWidth / 2;
    const width = span / 360 * worldWidth, height = Math.min(width * STARTER_ART_ASPECT, worldHeight);
    const left = (centreLon + 180) / 360 * worldWidth - width / 2;
    // The places sit in the top of the frame, clear of the caption along
    // its foot; kept on the sheet north and south, wrapped east and west.
    const top = Math.max(0, Math.min(worldHeight - height,
      (90 - centreLat) / 180 * worldHeight - height * STARTER_ART_CLEAR / 2));
    const columns = 2 ** (level + 1), rows = 2 ** level;
    const tiles = [];
    for (let row = Math.floor(top / TILE_PX); row * TILE_PX < top + height && row < rows; row += 1) {
      for (let column = Math.floor(left / TILE_PX); column * TILE_PX < left + width; column += 1) {
        tiles.push({
          level, x: ((column % columns) + columns) % columns, y: row,
          left: (column * TILE_PX - left) / width * 100, top: (row * TILE_PX - top) / height * 100,
          width: TILE_PX / width * 100, height: TILE_PX / height * 100,
        });
      }
    }
    const mark = (place, kind) => {
      const across = (((place.lon + 180) / 360 * worldWidth - left) % worldWidth + worldWidth) % worldWidth;
      return { kind, x: across / width * 100, y: ((90 - place.lat) / 180 * worldHeight - top) / height * 100 };
    };
    return { level, tiles, marks: [mark({ lon, lat }, 'start'), ...(there ? [mark(there, 'destination')] : [])] };
  }

  /* The card's picture on a world whose relief is not drawn as tiles (a
     flat sheet, a region whose tiles are missing, a planet whose tile route
     is unavailable): the one sheet it has, cut round the start as the tiles
     are. `aspect` is the sheet's height over its width; `places` the start
     (and destination) as shares of the sheet across and down, or empty when
     the sheet's projection cannot place them, when the whole sheet is shown
     filling the card. Positions are shares of the frame, as the tiles' are.
     A static sheet is not sharp enough to enlarge as far as a tile, so the
     cut keeps at least STARTER_SHEET_SHARE of the sheet's width. */
  const STARTER_SHEET_SHARE = 0.4;

  /* What Present shows first while the fog is on: the known (unfogged)
     ground with room about it, never the whole world, where a 60 km sight
     is a few pixels. Nothing known yet frames the party token (or the
     starting place). Fog off, the players know the whole map. ``sheet`` is
     where the map lies on the 1000 by 500 plate, when it does not fill it
     (a region's), and ``least`` the narrowest frame its picture bears. */
  function startingFrame(campaign, project, fog, summary, planet,
      { sheet = { left: 0, top: 0, width: 1, height: 1 }, least = 8 } = {}) {
    if (!fog || !campaign?.fog?.enabled) return null;
    const measure = fog.measureFor(summary, planet);
    const reveals = (campaign.fog.steps || []).filter(step => step.op === 'reveal' && step.points?.length);
    const candidates = [];
    for (const step of reveals) {
      for (const ring of fog.rings(step, measure)) candidates.push(...ring);
      candidates.push(...step.points);
    }
    // A long march is many circles: a few thousand of their points are
    // enough to find the edges.
    const stride = Math.max(1, Math.ceil(candidates.length / 4000));
    let known = candidates.filter((point, index) => index % stride === 0
      && fog.visible(campaign.fog, point[0], point[1], measure));
    if (!known.length) {
      const token = (campaign.tokens || []).find(row => row.player_visible !== false
        && Number.isFinite(row.lon) && Number.isFinite(row.lat));
      const here = token || campaign.starting_place;
      if (!here || !Number.isFinite(here.lon) || !Number.isFinite(here.lat)) return null;
      known = fog.circleRing([here.lon, here.lat], Number(token?.reveal_km) > 0 ? Number(token.reveal_km) : 60, measure);
    }
    const shown = known.map(([lon, lat]) => project(lon, lat)).filter(Boolean);
    if (!shown.length) return null;
    const [west, east, north, south] = [sheet.left * 1000, (sheet.left + sheet.width) * 1000,
      sheet.top * 500, (sheet.top + sheet.height) * 500];
    const within = (value, low, high) => (high < low ? (low + high) / 2 : Math.max(low, Math.min(high, value)));
    const xs = shown.map(point => within(point.x, west, east)), ys = shown.map(point => within(point.y, north, south));
    const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const width = Math.min(1000, Math.max(least, (right - left) * 1.6, (bottom - top) * 2 * 1.6));
    const height = width / 2;
    return { x: within((left + right) / 2 - width / 2, west, east - width),
      y: within((top + bottom) / 2 - height / 2, north, south - height), width, height };
  }
  function starterSheetFrame(aspect, places = []) {
    const tall = Number(aspect) > 0 ? Number(aspect) : 0.5;
    const shown = (places || []).filter(place => Number.isFinite(place?.x) && Number.isFinite(place?.y));
    let width = 1;
    if (shown.length) {
      const xs = shown.map(place => place.x), ys = shown.map(place => place.y * tall);
      width = Math.max(STARTER_SHEET_SHARE, (Math.max(...xs) - Math.min(...xs)) * 1.5,
        (Math.max(...ys) - Math.min(...ys)) * 1.4 / (STARTER_ART_ASPECT * STARTER_ART_CLEAR));
    }
    // Never taller than the sheet, so the card is always covered.
    width = Math.min(width, 1, tall / STARTER_ART_ASPECT);
    const height = width * STARTER_ART_ASPECT;
    let left = (1 - width) / 2, top = (tall - height) / 2;
    if (shown.length) {
      const xs = shown.map(place => place.x), ys = shown.map(place => place.y * tall);
      const across = xs.reduce((sum, x) => sum + x, 0) / xs.length;
      const down = ys.reduce((sum, y) => sum + y, 0) / ys.length;
      // Above the caption where there is room; every place in the cut
      // where the sheet allows; and the cut on the sheet.
      const within = (value, low, high) => Math.max(low, Math.min(high, value));
      left = within(within(across - width / 2, Math.max(...xs) - width, Math.min(...xs)), 0, 1 - width);
      top = within(within(down - height * STARTER_ART_CLEAR / 2, Math.max(...ys) - height, Math.min(...ys)), 0, tall - height);
    }
    return {
      sheet: { left: -left / width * 100, top: -top / height * 100, width: 100 / width, height: tall / height * 100 },
      marks: shown.map(place => ({
        kind: place.kind, x: (place.x - left) / width * 100, y: (place.y * tall - top) / height * 100,
      })),
    };
  }

  function create(context = {}) {
    const document = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    let onlineInvite = null, inviteTimer = null, inviteBusy = false, inviteEpoch = 0;
    const inviteNode = id => document.getElementById?.('campaign-invite-' + id);
    function drawInvitation() {
      if (!inviteNode('start')) return;
      // Your own HTTPS web server is a specialist route: Essentials hides
      // the Connection choice and offers the local network only.
      if (document.getElementById('app')?.dataset?.surface === 'essentials' && !onlineInvite) inviteNode('connection').value = 'lan';
      const proxy = inviteNode('connection').value === 'proxy', vpn = inviteNode('connection').value === 'vpn';
      inviteNode('lan').hidden = proxy || vpn;
      inviteNode('proxy').hidden = !proxy;
      if (inviteNode('vpn')) inviteNode('vpn').hidden = !vpn;
      if (inviteNode('address')) inviteNode('address').disabled = inviteBusy || Boolean(onlineInvite);
      inviteNode('origin').required = proxy;
      inviteNode('start').hidden = Boolean(onlineInvite);
      inviteNode('start').disabled = inviteBusy || !activeCampaign();
      inviteNode('connection').disabled = inviteBusy || Boolean(onlineInvite);
      inviteNode('origin').disabled = inviteBusy || Boolean(onlineInvite);
      inviteNode('live').hidden = !onlineInvite;
      if (onlineInvite) {
        if (inviteNode('link').value !== onlineInvite.url) {
          const code = inviteNode('qr'), rows = onlineInvite.qr, draw = globalThis.CartoVoxTabletop?.inviteCode;
          code?.replaceChildren?.();
          if (code) code.hidden = !(rows && draw);
          if (rows && draw) code?.append?.(draw(rows));
        }
        inviteNode('link').value = onlineInvite.url;
        inviteNode('upstream-row').hidden = !onlineInvite.backend;
        inviteNode('upstream').value = onlineInvite.backend || '';
        const grants = globalThis.CartoVoxInviteGrants;
        if (grants) {
          grants.draw({players: inviteNode('players'), everyone: inviteNode('everyone'), extra: inviteNode('extra')}, onlineInvite,
            {t, journeys: true, tokens: onlineInvite.tokens || [], command: inviteCommand, onJourney: planJourney,
              requestConfirmation: context.requestConfirmation});
        } else {
          inviteNode('players').textContent = (onlineInvite.players || []).map(row => row.name).join(', ') || t('No one has joined yet.');
        }
      }
    }
    /* The game master's say over the shared map's players (grants, tokens,
       removing someone, answering a journey, taking down a note). */
    async function inviteCommand(body, message, values = {}) {
      const old = onlineInvite;
      if (!old || inviteBusy) return;
      inviteBusy = true;
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(old.world)}/campaigns/invite?campaign=${encodeURIComponent(old.campaign)}`,
          {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({...body, campaign: old.campaign})});
        const data = await response.json();
        if (!response.ok) throw Error(data.error || t('The table did not answer.'));
        if (onlineInvite !== old) return;
        onlineInvite = {...old, ...data};
        inviteNode('status').textContent = message ? t(message, values) : '';
      } catch (error) {
        if (onlineInvite === old) inviteNode('status').textContent = error.message;
      } finally {
        inviteBusy = false; drawInvitation();
      }
    }
    // An accepted journey is planned in Travel, the app's own planner.
    const planJourney = proposal => context.planJourney?.(proposal.start?.id || '', proposal.to.id);
    async function copyInvitation() {
      if (!onlineInvite) return;
      try { await globalThis.navigator.clipboard.writeText(onlineInvite.url); inviteNode('status').textContent = t('Link copied.'); }
      catch (_) { inviteNode('link').select(); inviteNode('status').textContent = t('Select the link and copy it.'); }
    }
    async function closeInvitationRecord(old, keepalive = false) {
      await request(`/api/worlds/${encodeURIComponent(old.world)}/campaigns/invite?campaign=${encodeURIComponent(old.campaign)}`,
        {method: 'PATCH', keepalive, headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action: 'close', campaign: old.campaign, url: old.url})}).catch(() => {});
    }
    async function endInvitation(keepalive = false) {
      ++inviteEpoch; inviteBusy = false;
      clearTimeout(inviteTimer);
      const old = onlineInvite; onlineInvite = null; drawInvitation();
      if (old) await closeInvitationRecord(old, keepalive);
    }
    async function pollInvitation() {
      const old = onlineInvite;
      if (!old) return;
      if (state.activeWorldId !== old.world || activeCampaign()?.id !== old.campaign) return endInvitation();
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(old.world)}/campaigns/invite?campaign=${encodeURIComponent(old.campaign)}`);
        const data = await response.json();
        if (onlineInvite !== old) return;
        if (!response.ok) throw Error(data.error || t('The table did not answer.'));
        if (!data.open) { onlineInvite = null; drawInvitation(); return; }
        onlineInvite = {...old, ...data}; drawInvitation();
      } catch (error) {
        if (onlineInvite !== old) return;
        inviteNode('status').textContent = error.message;
      }
      if (onlineInvite) inviteTimer = setTimeout(pollInvitation, 2000);
    }
    async function beginInvitation() {
      const campaign = activeCampaign(), world = state.activeWorldId;
      if (!campaign || !world || inviteBusy) return;
      const transport = inviteNode('connection').value;
      if (transport === 'proxy' && !inviteNode('origin').reportValidity()) return;
      const epoch = ++inviteEpoch, view = campaignViewVersion;
      inviteBusy = true; drawInvitation(); inviteNode('status').textContent = t('Opening the invitation…');
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(world)}/campaigns/invite?campaign=${encodeURIComponent(campaign.id)}`, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action: 'open', campaign: campaign.id, transport,
            origin: transport === 'proxy' ? inviteNode('origin').value.trim() : undefined,
            address: transport === 'vpn' ? inviteNode('address')?.value.trim() : undefined})});
        const data = await response.json();
        if (!response.ok) throw Error(data.error || t('The table did not answer.'));
        const opened = {...data, world, campaign: campaign.id};
        if (epoch !== inviteEpoch || view !== campaignViewVersion || !initialized
            || world !== state.activeWorldId || campaign.id !== activeCampaign()?.id) {
          await closeInvitationRecord(opened);
          return;
        }
        onlineInvite = opened;
        inviteNode('status').textContent = '';
        inviteTimer = setTimeout(pollInvitation, 2000);
      } catch (error) {
        if (epoch === inviteEpoch && view === campaignViewVersion && initialized) inviteNode('status').textContent = error.message;
      } finally {
        if (epoch === inviteEpoch) { inviteBusy = false; drawInvitation(); }
      }
    }
    const localStorage = context.storage || {
      getItem: () => null,
      setItem: () => {},
      removeItem: () => {},
    };
    const dateStamp = context.dateStamp || (value => String(value || ''));
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const mapViewUrl = context.mapViewUrl || (view => view?.url || '');
    const travelSvgGeometry = context.travelSvgGeometry || (() => []);
    const annotations = context.annotations
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasMapAnnotations : null)
      || (typeof require === 'function' ? require('./map-annotations.js') : null);
    const planetRadiusKm = () => Number(state.activeWorldData?.summary?.planet?.radius_km) || 6371;
    const displayUnit = context.displayUnit || ((kind, value) => String(value ?? '—'));
    const requestTextInput = context.requestTextInput || (async () => null);
    const requestConfirmation = context.requestConfirmation || (async () => false);
    const switchTab = context.switchTab || (() => {});
    const loadRegionAt = context.loadRegionAt || (async () => {});
    const regionImageUrl = context.regionImageUrl || (() => '');
    // Follows a background job in the build window and the dock.
    const startJob = context.startJob || (() => false);
    let initialized = false;
    // Every load and command bumps the request version, so an older load's
    // answer is never shown. The view version moves only with a load, a world
    // change or closing: a command's answer for an earlier view is refused,
    // while one overtaken by a later command's answer is simply not shown.
    let campaignRequestVersion = 0;
    let campaignViewVersion = 0;
    let campaignCommandSequence = 0;
    let campaignShownCommand = 0;
    const ownedListeners = [];

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

/* A player menu opens under its button with their right edges aligned.
   When the actions wrap (the war animator's button pushed Invite players
   to the start of a second row) that edge would put the menu past the
   stage's left side, cut off, so the menu then opens from the button's
   left edge instead. */
function alignCampaignMenu(menu) {
  const options = menu?.querySelector?.('.campaign-export-options');
  if (!options) return;
  options.classList.remove('opens-from-start');
  if (!menu.open) return;
  const stage = menu.closest('.campaign-stage') || document.documentElement;
  if (options.getBoundingClientRect().left < stage.getBoundingClientRect().left) {
    options.classList.add('opens-from-start');
  }
}

function campaignElements() {
  return {
    workspace: document.getElementById('campaign-workspace'),
    select: document.getElementById('campaign-select'),
    create: document.getElementById('campaign-new'),
    editor: document.getElementById('campaign-editor'),
    name: document.getElementById('campaign-name'),
    playerTitle: document.getElementById('campaign-player-title'),
    summary: document.getElementById('campaign-player-summary'),
    baseMap: document.getElementById('campaign-base-map'),
    mapViews: document.getElementById('campaign-map-views'),
    loreCategories: document.getElementById('campaign-lore-categories'),
    featureReveals: document.getElementById('campaign-feature-reveals'),
    characterReveals: document.getElementById('campaign-character-reveals'),
    save: document.getElementById('campaign-save'),
    remove: document.getElementById('campaign-delete'),
    status: document.getElementById('campaign-status'),
    title: document.getElementById('campaign-title'),
    playerSummary: document.getElementById('campaign-summary'),
    playerControls: document.getElementById('campaign-player-controls'),
    deskToggle: document.getElementById('campaign-desk-toggle'),
    deskClose: document.getElementById('campaign-desk-close'),
    playerMap: document.getElementById('campaign-player-map'),
    present: document.getElementById('campaign-present'),
    handout: document.getElementById('campaign-handout'),
    vault: document.getElementById('campaign-vault'),
    atlas: document.getElementById('campaign-atlas'),
    tokenSheet: document.getElementById('campaign-token-sheet'),
    treasureMap: document.getElementById('campaign-treasure-map'),
    props: document.getElementById('campaign-props'),
    tokenSheetOption: document.getElementById('campaign-token-sheet-option'),
    everyCharacter: document.getElementById('campaign-token-all-characters'),
    exitPresent: document.getElementById('campaign-exit-present'),
    image: document.getElementById('campaign-map-image'),
    tiles: document.getElementById('campaign-map-tiles'),
    overlay: document.getElementById('campaign-map-overlay'),
    empty: document.getElementById('campaign-empty'),
    emptyTitle: document.getElementById('campaign-empty-title'),
    emptyDetail: document.getElementById('campaign-empty-detail'),
    emptyAction: document.getElementById('campaign-empty-action'),
    regions: document.getElementById('campaign-regions'),
    tracks: document.getElementById('campaign-tracks'),
    snapshotLabel: document.getElementById('campaign-snapshot-label'),
    snapshotCapture: document.getElementById('campaign-snapshot-capture'),
    snapshots: document.getElementById('campaign-snapshots'),
    snapshotDiff: document.getElementById('campaign-snapshot-diff'),
  };
}

// Discovery snapshots — named point-in-time reveal states.
//
// The author needs to be able to reveal a secret and take it back, and to
// show the table the map as it stood at session twelve. A snapshot stores
// the whole reveal state, so restoring one is exact rather than a
// reconstruction from memory.
function snapshotStamp(seconds) {
  return dateStamp(seconds);
}

function renderCampaignSnapshots(campaign) {
  const el = campaignElements();
  if (!el.snapshots) return;
  const rows = campaign?.snapshots || [];
  if (!rows.length) {
    el.snapshots.innerHTML =
      `<p class="side-note">${escapeHtml(t('No snapshots yet.'))}</p>`;
    el.snapshotDiff?.classList.add('hidden');
    return;
  }
  // Newest first for reading; storage keeps them oldest-first.
  el.snapshots.innerHTML = rows.slice().reverse().map(row => {
    const hidden = Object.values(row.state?.visibility?.tracks || {})
      .concat(Object.values(row.state?.visibility?.regions || {}))
      .filter(flag => !flag).length;
    const revealed = (row.state?.revealed_feature_ids || []).length;
    return `<div class="campaign-snapshot">
      <div class="campaign-snapshot-head">
        <strong>${escapeHtml(row.label || t('Untitled snapshot'))}</strong>
        <span class="side-note">${escapeHtml(snapshotStamp(row.captured_at))}</span>
      </div>
      <p class="side-note">${escapeHtml(hidden === 1 ? t('{revealed} revealed · 1 hidden annotation', { revealed })
        : t('{revealed} revealed · {hidden} hidden annotations', { revealed, hidden }))}</p>
      <div class="campaign-snapshot-actions">
        <button type="button" class="btn btn-ghost btn-sm" data-snapshot-diff="${escapeHtml(row.id)}">${escapeHtml(t('Changes since'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-snapshot-restore="${escapeHtml(row.id)}" data-i18n="Restore">Restore</button>
        <button type="button" class="icon-btn btn-danger" data-snapshot-delete="${escapeHtml(row.id)}" aria-label="${escapeHtml(row.label ? t('Delete {name}', { name: row.label }) : t('Delete snapshot'))}">×</button>
      </div>
    </div>`;
  }).join('');
}

function renderSnapshotDiff(payload) {
  const el = campaignElements();
  if (!el.snapshotDiff) return;
  const changes = payload?.changes;
  if (!changes) { el.snapshotDiff.classList.add('hidden'); return; }
  el.snapshotDiff.classList.remove('hidden');
  if (!changes.total_changes) {
    el.snapshotDiff.innerHTML =
      `<p class="side-note">${escapeHtml(t('Nothing has changed since {name}.', { name: payload.before?.label || t('that snapshot') }))}</p>`;
    return;
  }
  const learned = changes.revealed_feature_ids?.added || [];
  const unlearned = changes.revealed_feature_ids?.removed || [];
  const shown = changes.visibility?.shown || [];
  const hidden = changes.visibility?.hidden || [];
  const line = (label, count) => count
    ? `<li>${escapeHtml(label)}: <strong>${count}</strong></li>` : '';
  el.snapshotDiff.innerHTML =
    `<p class="side-note">${escapeHtml(t('Since {name}:', { name: payload.before?.label || t('that snapshot') }))}</p><ul>`
    + line(t('revealed'), learned.length)
    + line(t('un-revealed'), unlearned.length)
    + line(t('annotations shown'), shown.length)
    + line(t('annotations hidden'), hidden.length)
    + '</ul>';
}

async function loadSnapshotDiff(snapshotId) {
  const campaign = activeCampaign();
  if (!campaign || !state.activeWorldId) return;
  const url = `/api/worlds/${encodeURIComponent(state.activeWorldId)}`
    + `/campaigns/snapshot-diff?campaign_id=${encodeURIComponent(campaign.id)}`
    + `&before=${encodeURIComponent(snapshotId)}`;
  const response = await request(url);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || t('Could not compare snapshots'));
  renderSnapshotDiff(payload);
}

// A record the server could not parse is dropped rather than taking its whole
// file down with it. Say so, so the author knows something is missing instead
// of quietly wondering where a campaign went.
function skippedRecordNote(payload) {
  const skipped = Number(payload?.skipped_records || 0);
  if (!skipped) return '';
  return ` · ${skipped === 1 ? t('1 unreadable record skipped') : t('{count} unreadable records skipped', { count: skipped })}`;
}

// A campaign profile has an explicit Save button, so the controls between
// renders are a draft rather than server state. Keep that draft beside the
// campaign it belongs to: opening another world, switching campaigns, or a
// desktop restart must not turn "Save" into an undocumented time limit.
let campaignFormRevision = '';
const windowDrafts = new Map();
const CAMPAIGN_DRAFT_PREFIX = 'cartovox.campaignDraft.';

function campaignDraftKey(campaign = activeCampaign()) {
  return state.activeWorldId && campaign?.id
    ? `${CAMPAIGN_DRAFT_PREFIX}${state.activeWorldId}.${campaign.id}` : null;
}

function campaignDraftFromControls() {
  const el = campaignElements();
  return {
    name: el.name?.value || '',
    player_title: el.playerTitle?.value || '',
    player_summary: el.summary?.value || '',
    base_map_view: el.baseMap?.value || '',
    visible_map_views: checkedCampaignValues(
      el.mapViews, 'data-campaign-map-view'),
    visible_lore_categories: checkedCampaignValues(
      el.loreCategories, 'data-campaign-lore-category'),
    revealed_feature_ids: checkedCampaignValues(
      el.featureReveals, 'data-campaign-feature'),
  };
}

function readCampaignDraft(campaign = activeCampaign()) {
  const key = campaignDraftKey(campaign);
  if (!key) return null;
  if (windowDrafts.has(key)) return windowDrafts.get(key);
  try {
    const draft = JSON.parse(localStorage.getItem(key) || 'null');
    return draft && typeof draft === 'object' && !Array.isArray(draft)
      ? draft : null;
  } catch (_) { return null; }
}

function clearCampaignDraft(campaign = activeCampaign()) {
  const key = campaignDraftKey(campaign);
  if (!key) return;
  const own = windowDrafts.get(key);
  windowDrafts.delete(key);
  try {
    if (!own || localStorage.getItem(key) === JSON.stringify(own)) localStorage.removeItem(key);
  }
  catch (_) { /* the server save still succeeded */ }
}

function campaignDraftMatches(campaign, draft) {
  if (!campaign || !draft) return false;
  const sameValues = (left, right) => JSON.stringify(
    [...(left || [])].map(String).sort()) === JSON.stringify(
    [...(right || [])].map(String).sort());
  return String(draft.name || '') === String(campaign.name || '')
    && String(draft.player_title || '') === String(campaign.player_title || '')
    && String(draft.player_summary || '') === String(campaign.player_summary || '')
    && String(draft.base_map_view || '') === String(campaign.base_map_view || '')
    && sameValues(draft.visible_map_views, campaign.visible_map_views)
    && sameValues(
      draft.visible_lore_categories, campaign.visible_lore_categories)
    && sameValues(draft.revealed_feature_ids, campaign.revealed_feature_ids);
}

function saveCampaignDraft() {
  const key = campaignDraftKey();
  if (!key) return;
  const draft = campaignDraftFromControls();
  if (campaignDraftMatches(activeCampaign(), draft)) {
    clearCampaignDraft();
    return;
  }
  draft.profile_revision = campaignFormRevision;
  windowDrafts.set(key, draft);
  try { localStorage.setItem(key, JSON.stringify(draft)); }
  catch (_) { /* private mode: the form still works for this session */ }
}

function restoreCampaignDraft(campaign) {
  const draft = readCampaignDraft(campaign);
  if (!draft) return false;
  if (campaignDraftMatches(campaign, draft)) {
    clearCampaignDraft(campaign);
    return false;
  }
  const el = campaignElements();
  campaignFormRevision = draft.profile_revision || '';
  windowDrafts.set(campaignDraftKey(campaign), draft);
  if (typeof draft.name === 'string') el.name.value = draft.name;
  if (typeof draft.player_title === 'string') {
    el.playerTitle.value = draft.player_title;
  }
  if (typeof draft.player_summary === 'string') {
    el.summary.value = draft.player_summary;
  }
  if (typeof draft.base_map_view === 'string'
      && [...el.baseMap.options].some(row => row.value === draft.base_map_view)) {
    el.baseMap.value = draft.base_map_view;
  }
  [
    [el.mapViews, 'data-campaign-map-view', draft.visible_map_views],
    [el.loreCategories, 'data-campaign-lore-category',
      draft.visible_lore_categories],
    [el.featureReveals, 'data-campaign-feature', draft.revealed_feature_ids],
  ].forEach(([host, attribute, values]) => {
    if (!Array.isArray(values)) return;
    const selected = new Set(values);
    host?.querySelectorAll(`input[${attribute}]`).forEach(input => {
      input.checked = selected.has(input.getAttribute(attribute));
    });
  });
  return true;
}

function activeCampaign() {
  const data = state.campaignData;
  return data?.campaigns?.find(row => row.id === data.active_id) || null;
}

function setCampaignStatus(message, isError = false) {
  const target = campaignElements().status;
  if (!target) return;
  target.textContent = message || '';
  target.classList.toggle('is-error', Boolean(isError));
}

// options.busy names the control (or region) that started the command, so
// it shows the work until the answer is back (interaction-state.js track).
async function campaignCommand(command, options = {}) {
  if (!state.activeWorldId) throw new Error(t('Open a generated world first'));
  const worldId = state.activeWorldId;
  ++campaignRequestVersion;
  const view = campaignViewVersion, sequence = ++campaignCommandSequence;
  const send = async () => {
    const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/campaigns`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(command),
    });
    return { response: answer, result: await answer.json() };
  };
  const { response, result } = options.busy ? await trackWork(send, options.busy) : await send();
  if (!response.ok) {
    // A stale board save answers 409 with the board as it stands
    // (web/campaign-board.js puts its change back on top of it).
    // An error the server raised with a message (world/ui_text.py) is said
    // in the reader's language.
    const said = globalThis.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error) ?? result.error;
    const error = new Error(said || t('Could not update the campaign'));
    error.status = response.status;
    error.conflict = result.conflict || null;
    throw error;
  }
  result.worldId = worldId;
  if (state.activeWorldId !== worldId || view !== campaignViewVersion) {
    throw new Error(t('The campaign change was saved in an earlier view. Reload that campaign to see it.'));
  }
  // Two commands in flight: both are saved, and the later one's answer
  // already holds this one's change.
  if (sequence < campaignShownCommand) return result;
  campaignShownCommand = sequence;
  state.campaignData = result;
  if (options.render !== false) renderCampaignStudio();
  return result;
}

async function loadCampaigns(options = {}) {
  const { signal } = options;
  if (signal?.aborted || !document.getElementById('tab-campaign')) return;
  if (!state.activeWorldId) {
    ++campaignRequestVersion; ++campaignViewVersion;
    state.campaignData = null;
    renderCampaignStudio();
    return;
  }
  const worldId = state.activeWorldId;
  const mapOnly = options.mapOnly && !document.getElementById('tab-campaign').classList.contains('active')
    && readSavedPlayerMode()?.worldId !== worldId;
  if (state.campaignData?.worldId === worldId && !options.force && (mapOnly || !state.campaignData.map_only)) {
    renderCampaignStudio();
    restorePlayerMode();
    return;
  }
  setCampaignStatus(t('Reading campaign profiles…'));
  const requestVersion = ++campaignRequestVersion;
  ++campaignViewVersion;
  const ownsView = () => !signal?.aborted && state.activeWorldId === worldId && requestVersion === campaignRequestVersion;
  try {
    const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/campaigns`
      + (mapOnly ? '?part=map' : ''), { signal });
    const result = await response.json();
    if (!ownsView()) return;
    // A flat world has no campaigns yet: a quiet line, not a failed read.
    const unavailable = globalThis.AtlasHelpers?.notOnFlatWorld?.(result);
    if (unavailable) {
      state.campaignData = null;
      renderCampaignStudio();
      setCampaignStatus(unavailable);
      return;
    }
    if (!response.ok) throw new Error(globalThis.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error)
      || result.error || t('Could not load campaigns'));
    if (options.discardDraft) clearCampaignDraft(options.discardDraft);
    result.worldId = worldId;
    state.campaignData = result;
    renderCampaignStudio();
    restorePlayerMode();
  } catch (error) {
    if (!ownsView()) return;
    state.campaignData = null;
    renderCampaignStudio();
    setCampaignStatus(error.message, true);
    // The campaigns could not be read at all. If this world was being
    // presented, hold the neutral player screen rather than falling back to
    // the author dashboard with its secrets on show.
    const saved = readSavedPlayerMode();
    if (saved && saved.worldId === state.activeWorldId) {
      setCampaignPlayerMode(true, { persist: false });
      setCampaignPlayerUnavailable(t(
        'The campaign data for this world could not be read.'));
    }
  }
}

async function ensureActiveCampaign() {
  if (activeCampaign()) return activeCampaign();
  await campaignCommand({ action: 'create', name: t('First campaign') });
  if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
  return activeCampaign();
}

/* A map group's name ("Climate & seasons") where the catalogue has one;
   its id ('climate') is a code, not words. */
function mapGroupTitle(id) {
  return (state.mapCatalogGroups || []).find(group => group.id === id)?.title || '';
}

function campaignMapViews() {
  return (state.mapCatalog || []).filter(view =>
    view.available && view.layout === 'world-map' && view.url);
}

// What player mode keeps secret until revealed (world/player_handout.py
// SECRET_CATEGORIES): story pins, places of power, wrecks and hoards.
const SECRET_CATEGORIES = ['story_pins', 'wonders', 'wrecks', 'hoards'];

function campaignSecretFeatures() {
  return (state.loreMapData?.features || []).filter(feature => feature.secret || SECRET_CATEGORIES.includes(feature.category));
}

function campaignFeatureIsVisible(feature, campaign) {
  const isStart = feature.id && campaign?.starting_place?.id === feature.id;
  if (!isStart && !campaign?.visible_lore_categories?.includes(feature.category)) return false;
  // A campaign's battle shows once that campaign shows it to its players;
  // never another campaign's (world/player_handout.py visible).
  if (feature.category === 'battlefields'
      && (!feature.show_players || (feature.campaign_id && feature.campaign_id !== campaign.id))) return false;
  // A place its author hid from the players (a hidden deposit's mine)
  // shows only once revealed (world/player_handout.py visible).
  if (feature.secret && !campaign.revealed_feature_ids?.includes(feature.id)) return false;
  // A story pin ticked for players needs no reveal (world/player_handout.py).
  if (SECRET_CATEGORIES.includes(feature.category)
      && !feature.show_players
      && !campaign.revealed_feature_ids?.includes(feature.id)) return false;
  // A place still under the campaign's fog is as unknown as a secret
  // (web/campaign-fog.js, world/campaign_fog.py).
  const fog = globalThis.AtlasCampaignFog;
  return !fog || fog.visible(campaign.fog, feature.lon, feature.lat,
    fog.measureFor(state.activeWorldData?.summary, state.loreMapData?.planet));
}

function checkedCampaignValues(container, attribute) {
  return [...(container?.querySelectorAll(`input[${attribute}]:checked`) || [])]
    .map(input => input.getAttribute(attribute));
}

function renderCampaignEditor(campaign) {
  const el = campaignElements();
  if (!campaign) {
    el.editor?.classList.add('hidden');
    el.editor?.parentElement?.classList.remove('editor-open');
    if (el.select) el.select.innerHTML = state.activeWorldId
      ? `<option value="">${escapeHtml(t('No campaign profile yet'))}</option>`
      : `<option value="">${escapeHtml(t('Open a world first'))}</option>`;
    if (el.create) el.create.disabled = !state.activeWorldId;
    return false;
  }
  el.editor?.classList.remove('hidden');
  el.editor?.parentElement?.classList.add('editor-open');
  if (el.create) el.create.disabled = false;
  el.select.innerHTML = state.campaignData.campaigns.map(row =>
    `<option value="${escapeHtml(row.id)}" ${row.id === campaign.id ? 'selected' : ''}>${escapeHtml(row.name)}</option>`
  ).join('');
  campaignFormRevision = campaign.profile_revision || '';
  el.name.value = campaign.name || '';
  el.playerTitle.value = campaign.player_title || '';
  el.summary.value = campaign.player_summary || '';

  const views = campaignMapViews();
  el.baseMap.innerHTML = views.map(view =>
    `<option value="${escapeHtml(view.id)}" ${view.id === campaign.base_map_view ? 'selected' : ''}>${escapeHtml(t(view.title))}</option>`
  ).join('');
  el.mapViews.innerHTML = views.map(view => `
    <label data-tip="${escapeHtml(t('Choose whether players can see {name} in this campaign.', {name: t(view.title)}))}"><input type="checkbox" data-campaign-map-view="${escapeHtml(view.id)}"
      ${campaign.visible_map_views?.includes(view.id) ? 'checked' : ''}>
      <span>${escapeHtml(t(view.title))}</span><em>${escapeHtml(t(view.group_label || mapGroupTitle(view.group)))}</em></label>`
  ).join('') || `<p class="side-note">${escapeHtml(t('No whole-world map views are available.'))}</p>`;

  const categories = state.loreMapData?.categories || [];
  el.loreCategories.innerHTML = categories.map(category => `
    <label data-tip="${escapeHtml(t('Choose whether players can see {name} in this campaign.', {name: category.label}))}"><input type="checkbox" data-campaign-lore-category="${escapeHtml(category.id)}"
      ${campaign.visible_lore_categories?.includes(category.id) ? 'checked' : ''}>
      <i style="--marker-colour:${escapeHtml(category.colour || '#e4b85f')}"></i>
      <span>${escapeHtml(category.label)}</span><em>${deviceNumber(Number(category.count || 0))}</em></label>`
  ).join('') || `<p class="side-note">${escapeHtml(t('No mapped lore is available.'))}</p>`;

  const secrets = campaignSecretFeatures();
  el.featureReveals.innerHTML = secrets.map(feature => `
    <label data-tip="${escapeHtml(t('Choose whether players can see {name} in this campaign.', {name: feature.name}))}"><input type="checkbox" data-campaign-feature="${escapeHtml(feature.id)}"
      ${campaign.revealed_feature_ids?.includes(feature.id) ? 'checked' : ''}>
      <span><strong>${escapeHtml(feature.name)}</strong><small>${escapeHtml(feature.kind || feature.category)}</small></span></label>`
  ).join('') || `<p class="side-note">${escapeHtml(t('No secret pins or wonders have been authored yet.'))}</p>`;
  renderCharacterReveals(campaign);
  el.remove.disabled = state.campaignData.campaigns.length <= 1;
  return restoreCampaignDraft(campaign);
}


/* Characters the players know, by the player vault's rule: revealed here,
   or on a token they can see (world/player_vault.py known_characters). */
function characterOnTable(campaign, person) {
  const names = new Set((campaign.tokens || []).filter(token => token.player_visible !== false)
    .map(token => String(token.name || '').trim().toLowerCase()));
  return [person.name, ...(person.aliases || [])].some(name => names.has(String(name || '').trim().toLowerCase()));
}

function renderCharacterReveals(campaign) {
  const host = campaignElements().characterReveals;
  if (!host) return;
  const people = state.campaignData?.characters || [];
  const revealed = new Set(campaign?.revealed_feature_ids || []);
  host.innerHTML = people.map(person => {
    const shown = revealed.has(person.id);
    const note = shown ? t('Revealed to players')
      : characterOnTable(campaign, person) ? t('Known from a token on the table') : t('Not met yet');
    return `<div class="campaign-character-reveal"><span><strong>${escapeHtml(person.name)}</strong><small>${escapeHtml(note)}</small></span>
      <button type="button" class="btn btn-ghost btn-sm" data-campaign-character="${escapeHtml(person.id)}"
        data-reveal="${shown ? 'false' : 'true'}">${escapeHtml(shown ? t('Hide from players') : t('Reveal to players'))}</button></div>`;
  }).join('') || `<p class="side-note">${escapeHtml(t('No character pages have been written yet.'))}</p>`;
}

async function toggleCharacterReveal(event) {
  const button = event.target.closest('[data-campaign-character]');
  const campaign = activeCampaign();
  if (!button || !campaign) return;
  const reveal = button.dataset.reveal === 'true';
  try {
    await campaignCommand({
      action: 'reveal_feature', campaign_id: campaign.id,
      feature_id: button.dataset.campaignCharacter, revealed: reveal,
    }, { busy: { control: button, working: t('Saving…') } });
    setCampaignStatus(reveal
      ? t('Revealed: this character is now on the players’ token sheet and in their vault.')
      : t('Hidden: this character is off the players’ token sheet and out of their vault.'));
  } catch (error) { setCampaignStatus(error.message, true); }
}

/* A whole-world base sheet in the projection its catalogue view declares,
   without the data sheet's title band. The lens is set to match so tracks,
   events and pins land on the ground they name. */
function presentedSheet(url, view) {
  if (!url) return url;
  const projection = String(view?.projection?.id || 'equirectangular');
  (typeof window !== 'undefined' ? window : globalThis).AtlasMapProjection?.setActive?.(projection);
  return `${url}${url.includes('?') ? '&' : '?'}caption=0`;
}

/* The World map's tiles over the campaign's picture (tile-picture.js),
   for a planet sheet drawn as tiles; any other picture shows alone. */
function paintCampaignTiles(view) {
  const layer = campaignElements().tiles;
  const pictures = globalThis.AtlasTilePicture;
  if (!layer || !pictures) return;
  const tiled = view && pictures.catalogueView(state, view.id) ? view : null;
  pictures.watch(layer, () => (tiled
    ? { view: tiled, projection: String(tiled.projection?.id || 'equirectangular'),
      viewport: presentationFrame ? layer.parentElement?.getBoundingClientRect() : undefined } : null));
}

let presentationFrame = null;

function projectPresentation(lon, lat) {
  const point = (campaignRegion()?.plate?.project || annotations.projectWorld)(lon, lat);
  const frame = presentationFrame;
  if (!point || !frame) return point;
  return { x: (point.x - frame.x) * 1000 / frame.width,
    y: (point.y - frame.y) * 500 / frame.height };
}

function renderCampaignMap(campaign = activeCampaign()) {
  const el = campaignElements();
  presentationFrame = null;
  placeSheet(el.tiles, null);
  if (!campaign || !state.activeWorldId) {
    paintCampaignTiles(null);
    if (el.image) el.image.removeAttribute('src');
    if (el.overlay) el.overlay.innerHTML = '';
    if (el.emptyTitle) el.emptyTitle.textContent = state.activeWorldId
      ? t('Create a campaign profile') : t('Open a generated world first');
    if (el.emptyDetail) el.emptyDetail.textContent = state.activeWorldId
      ? t('A spoiler-safe view for your players; the world is not changed.')
      : '';
    if (el.emptyAction) {
      el.emptyAction.textContent = state.activeWorldId
        ? t('New campaign') : t('Open World Library');
      el.emptyAction.classList.remove('hidden');
    }
    el.empty?.classList.remove('hidden');
    renderCampaignStarters();
    return;
  }
  removeStarters(document.getElementById('campaign-starters'));
  const region = campaignRegion();
  if (region) {
    paintCampaignTiles(null);
    renderRegionCampaignMap(campaign, region);
    return;
  }
  placeSheet(el.image, null);
  const visibleViews = campaignMapViews().filter(view =>
    campaign.visible_map_views?.includes(view.id));
  const chosenId = visibleViews.some(view => view.id === el.playerMap?.value)
    ? el.playerMap.value
    : visibleViews.some(view => view.id === campaign.base_map_view)
      ? campaign.base_map_view : visibleViews[0]?.id;
  if (!chosenId) {
    paintCampaignTiles(null);
    if (el.image) el.image.removeAttribute('src');
    if (el.overlay) el.overlay.innerHTML = '';
    if (el.empty) {
      if (el.emptyTitle) {
        el.emptyTitle.textContent = t('Choose a player-visible map layer');
      }
      if (el.emptyDetail) {
        el.emptyDetail.textContent = t('Check at least one whole-world layer, then save.');
      }
      if (el.emptyAction) {
        el.emptyAction.textContent = t('Choose player layers');
        el.emptyAction.classList.remove('hidden');
      }
      el.empty.classList.remove('hidden');
    }
    return;
  }
  if (el.playerMap && el.playerMap.value !== chosenId) el.playerMap.value = chosenId;
  const view = visibleViews.find(row => row.id === chosenId);
  const url = presentedSheet(mapViewUrl(view), view);
  if (el.image?.getAttribute('src') !== url) el.image.src = url;
  if (state.campaignPlayerMode) presentationFrame = startingFrame(campaign, annotations.projectWorld,
    globalThis.AtlasCampaignFog, state.activeWorldData?.summary, state.loreMapData?.planet);
  if (presentationFrame) {
    const frame = presentationFrame;
    const box = { left: -frame.x / frame.width, top: -frame.y / frame.height,
      width: 1000 / frame.width, height: 500 / frame.height };
    placeSheet(el.image, box);
    placeSheet(el.tiles, box);
  }
  paintCampaignTiles(view);
  el.emptyAction?.classList.add('hidden');
  el.empty?.classList.add('hidden');

  const categories = new Map((state.loreMapData?.categories || []).map(row => [row.id, row]));
  const storedFeatures = state.loreMapData?.features || [];
  const start = campaign.starting_place;
  const places = start && !storedFeatures.some(feature => feature.id === start.id)
    ? [...storedFeatures, start] : storedFeatures;
  const features = state.campaignPlayerMode
    ? places.filter(feature => campaignFeatureIsVisible(feature, campaign)) : places;
  const tracks = (campaign.tracks || []).filter(track =>
    !state.campaignPlayerMode || track.player_visible);
  const names = campaignPlaceNames(campaign, features, tracks);
  // Pins, tracks and handles are drawn by the shared annotation renderer,
  // so a campaign mark and a Chronicle mark project and split the same way.
  const featureMarkup = features.map(feature => {
    const revealed = campaignFeatureIsVisible(feature, campaign);
    const colour = categories.get(feature.category)?.colour || '#e4b85f';
    return annotations.pointMarkup(feature.lon, feature.lat, {
      className: `campaign-pin ${revealed ? 'is-revealed' : 'is-secret'}`,
      colourVar: annotations.COLOUR_VARIABLES.campaignPin, colour, radius: 4.8, labelOffset: 9,
      title: feature.name, attributes: { 'data-campaign-place': feature.id },
    }, projectPresentation);
  }).join('')
    // The names go over every pin, so a neighbour's disc never covers one.
    + features.filter(feature => names.shown.has(feature.id)).map(feature => annotations.pointMarkup(feature.lon, feature.lat, {
      className: `campaign-pin campaign-pin-name ${feature.id === start?.id ? 'campaign-start-name' : ''} ${campaignFeatureIsVisible(feature, campaign) ? 'is-revealed' : 'is-secret'}`,
      radius: 0, labelOffset: 9, label: feature.name,
    }, projectPresentation)).join('') + names.markup;

  const trackMarkup = tracks.map(track => {
    const paths = annotations.pathMarkup(track.coordinates, {
      line: 'campaign-track-line', shadow: 'campaign-track-shadow',
      colourVar: annotations.COLOUR_VARIABLES.track, colour: track.colour,
    }, projectPresentation);
    if (state.campaignPlayerMode) return `<g><title>${escapeHtml(track.title)}</title>${paths}</g>`;
    const handles = annotations.handleMarkup(track.coordinates, {
      className: 'campaign-track-handle', target: 10,
      attributes: { 'data-campaign-track': track.id }, indexAttribute: 'data-track-index',
      title: t('Drag to adjust {name}', { name: track.title }),
    });
    return `<g><title>${escapeHtml(track.title)}</title>${paths}${handles}</g>`;
  }).join('');
  // Endpoints commonly coincide with city pins. Keep author drag handles on
  // top so the pin cannot swallow pointerdown; route lines ignore pointers.
  el.overlay.innerHTML = featureMarkup + trackMarkup;
  markUnknownPlaces(campaign, features);
}

/* The game master's map shows every place, the ones the players do not
   know yet faded; the key under it says so, and how many, so a fog or a
   map that "ends at the town" reads as what the players will see. */
function markUnknownPlaces(campaign, features) {
  const key = document.getElementById?.('campaign-map-unknown');
  if (!key) return;
  const named = (features || []).filter(feature => feature.name);
  const unknown = state.campaignPlayerMode || !campaign ? 0
    : named.filter(feature => !campaignFeatureIsVisible(feature, campaign)).length;
  key.hidden = !unknown;
  key.textContent = unknown
    ? t('Faded places are not known to the players yet: {count} of {total}.', {
      count: deviceNumber(unknown),
      total: deviceNumber(named.length) })
    : '';
}

/* A region world's campaign plays its region (web/campaign-region.js): the
   overview shows the region's sheet, and every mark goes through its plate.
   Null on a planet world. */
function campaignRegion() {
  return (typeof globalThis !== 'undefined' ? globalThis : window).AtlasCampaignRegion?.overview?.(state) || null;
}

/* The sheet's place on the 2:1 overview: the region's box, or the whole
   plate (``box`` null) for the planet's sheet. */
function placeSheet(image, box) {
  if (!image?.style) return;
  if (!box) {
    ['left', 'top', 'width', 'height'].forEach(key => image.style.removeProperty?.(key));
    return;
  }
  Object.assign(image.style, {
    left: `${box.left * 100}%`, top: `${box.top * 100}%`,
    width: `${box.width * 100}%`, height: `${box.height * 100}%`,
  });
}

/* A region's sheet is one picture, not tiles: framed closer than this
   (of the plate's 1000), it would only be larger, not clearer. */
const REGION_LEAST_FRAME = 220;

/* The overview on a region world: the region's sheet in the chosen view,
   the campaign's own story pins and its journeys on it. Its places and
   their names are on the sheet itself; the table's tokens, operations and
   fog are drawn over it by web/campaign-table.js through the same plate. */
function renderRegionCampaignMap(campaign, region) {
  const el = campaignElements();
  markUnknownPlaces(null, []);
  if (!region.plate) {
    if (el.image) el.image.removeAttribute('src');
    if (el.overlay) el.overlay.innerHTML = '';
    if (el.emptyTitle) el.emptyTitle.textContent = region.error || t('Laying out the region…');
    if (el.emptyDetail) el.emptyDetail.textContent = '';
    el.emptyAction?.classList.add('hidden');
    el.empty?.classList.remove('hidden');
    return;
  }
  const plate = region.plate;
  const chosen = region.views.some(view => view.id === el.playerMap?.value) ? el.playerMap.value : region.views[0].id;
  const url = globalThis.AtlasCampaignRegion.sheetUrl(state.activeWorldId, chosen);
  if (state.campaignPlayerMode) presentationFrame = startingFrame(campaign, plate.projectAll,
    globalThis.AtlasCampaignFog, state.activeWorldData?.summary, state.loreMapData?.planet,
    { sheet: plate.box, least: REGION_LEAST_FRAME });
  const frame = presentationFrame || { x: 0, y: 0, width: 1000, height: 500 };
  placeSheet(el.image, {
    left: (plate.box.left * 1000 - frame.x) / frame.width, top: (plate.box.top * 500 - frame.y) / frame.height,
    width: plate.box.width * 1000 / frame.width, height: plate.box.height * 500 / frame.height,
  });
  if (el.image?.getAttribute('src') !== url) {
    el.image.src = url;
    // The first drawing of a sheet takes a while: say so, not a blank map.
    const settle = error => {
      if (el.image.getAttribute('src') !== url) return;
      if (error) el.image.removeAttribute('src');
      if (error && el.emptyTitle) el.emptyTitle.textContent = t('The region could not be read');
      el.empty?.classList.toggle('hidden', !error);
    };
    el.image.addEventListener?.('load', () => settle(false), { once: true });
    el.image.addEventListener?.('error', () => settle(true), { once: true });
  }
  const drawing = el.image?.complete === false;
  if (drawing && el.emptyTitle) el.emptyTitle.textContent = t('Laying out the region…');
  if (drawing && el.emptyDetail) el.emptyDetail.textContent = '';
  el.emptyAction?.classList.add('hidden');
  el.empty?.classList.toggle('hidden', !drawing);
  const categories = new Map((state.loreMapData?.categories || []).map(row => [row.id, row]));
  // The planet's places are not the region's: only the author's story pins
  // that fall inside the region are drawn over the sheet.
  const pins = (state.loreMapData?.features || []).filter(feature => feature.category === 'story_pins'
    && (!state.campaignPlayerMode || campaignFeatureIsVisible(feature, campaign)));
  const pinMarkup = pins.map(feature => annotations.pointMarkup(feature.lon, feature.lat, {
    className: `campaign-pin ${campaignFeatureIsVisible(feature, campaign) ? 'is-revealed' : 'is-secret'}`,
    colourVar: annotations.COLOUR_VARIABLES.campaignPin, colour: categories.get(feature.category)?.colour || '#e4b85f',
    radius: 4.8, labelOffset: 9, label: feature.name, title: feature.name,
    attributes: { 'data-campaign-place': feature.id },
  }, projectPresentation)).join('');
  const tracks = (campaign.tracks || []).filter(track => !state.campaignPlayerMode || track.player_visible);
  const trackMarkup = tracks.map(track => {
    const paths = annotations.pathMarkup(track.coordinates, {
      line: 'campaign-track-line', shadow: 'campaign-track-shadow',
      colourVar: annotations.COLOUR_VARIABLES.track, colour: track.colour,
    }, projectPresentation);
    const handles = state.campaignPlayerMode ? '' : annotations.handleMarkup(track.coordinates, {
      className: 'campaign-track-handle', target: 10,
      attributes: { 'data-campaign-track': track.id }, indexAttribute: 'data-track-index',
      title: t('Drag to adjust {name}', { name: track.title }),
    }, projectPresentation);
    return `<g><title>${escapeHtml(track.title)}</title>${paths}${handles}</g>`;
  }).join('');
  el.overlay.innerHTML = pinMarkup + trackMarkup;
}

/* The overview writes the names the table needs first and folds the rest
   into "+N" marks that open on click (web/campaign-labels.js). Names are a
   fixed size on screen, so a bigger map has room for more of them. */
let campaignOpenCluster = null;
function campaignPlaceNames(campaign, features, tracks) {
  const labels = globalThis.AtlasCampaignLabels;
  const overlay = document.getElementById('campaign-map-overlay');
  const width = overlay?.getBoundingClientRect?.().width || 0;
  const unit = width > 0 ? 1000 / width : 1;
  overlay?.style?.setProperty('--campaign-label-unit', unit.toFixed(4));
  const candidates = features.filter(feature =>
    (feature.id === campaign.starting_place?.id
      || ['capitals', 'wonders', 'story_pins'].includes(feature.category)) && feature.name);
  if (!labels) return { shown: new Set(candidates.map(feature => feature.id)), markup: '' };
  const project = (lon, lat) => (Number.isFinite(lon) && Number.isFinite(lat) ? projectPresentation(lon, lat) : null);
  const at = feature => project(Number(feature.lon), Number(feature.lat));
  const near = (feature, points, reach) => {
    const here = at(feature);
    return Boolean(here) && points.some(point => point && Math.hypot(point.x - here.x, point.y - here.y) <= reach);
  };
  const journeyPoints = tracks.flatMap(track => (track.coordinates || []).map(point => project(Number(point[0]), Number(point[1]))));
  const partyPoints = (campaign.tokens || []).filter(token => token.kind === 'party'
    && (!state.campaignPlayerMode || token.player_visible)).map(token => project(Number(token.lon), Number(token.lat)));
  const questIds = new Set((campaign.quests || []).filter(quest => quest.status === 'open'
    && (!state.campaignPlayerMode || quest.player_visible)).flatMap(quest => quest.feature_ids || []));
  const context = {
    journey: new Set(candidates.filter(feature => near(feature, journeyPoints, 6)).map(feature => feature.id)),
    party: new Set(candidates.filter(feature => near(feature, partyPoints, 8)).map(feature => feature.id)),
    quest: questIds,
  };
  const items = candidates.map(feature => ({ ...at(feature), id: feature.id, label: feature.name,
    radius: 4.8, priority: feature.id === campaign.starting_place?.id
      ? Infinity : labels.priority(feature, context) })).filter(item => Number.isFinite(item.x));
  const { shown, clusters } = labels.thin(items, { unit, offset: 9 });
  const byId = new Map(items.map(item => [item.id, item]));
  const markup = clusters.map(cluster => {
    const anchor = byId.get(cluster.id);
    const written = shown.has(cluster.id);
    const dx = written ? 9 + (String(anchor.label).length * 6.1 + 4) * unit : 7 * unit;
    const open = campaignOpenCluster === cluster.id;
    const members = cluster.members.map(id => byId.get(id)?.label).filter(Boolean);
    const more = `<g class="campaign-label-more" role="button" tabindex="0" aria-expanded="${open}" data-campaign-cluster="${escapeHtml(cluster.id)}" transform="translate(${(cluster.x + dx).toFixed(2)} ${cluster.y.toFixed(2)})"><text y="4">+${members.length}</text><title>${escapeHtml(members.join(', '))}</title></g>`;
    if (!open) return more;
    const lines = members.map((name, index) => `<text x="0" y="${((index + 1) * 13 * unit).toFixed(2)}">${escapeHtml(name)}</text>`).join('');
    return more + `<g class="campaign-label-list" transform="translate(${(cluster.x + 9).toFixed(2)} ${(cluster.y + 6 * unit).toFixed(2)})">${lines}</g>`;
  }).join('');
  return { shown, markup };
}

function renderCampaignLinks(campaign) {
  const el = campaignElements();
  const regions = (campaign?.regions || []).filter(row =>
    !state.campaignPlayerMode || row.player_visible);
  el.regions.innerHTML = regions.length ? regions.map(region => `
    <div class="campaign-link-row"><button type="button" data-campaign-open-region="${escapeHtml(region.id)}">
      <strong>${escapeHtml(region.title)}</strong><span>${escapeHtml(t('{distance} lens', { distance: displayUnit('distance-km', region.radius_km, 0) }))}</span></button>
      ${state.campaignPlayerMode ? '' : `<button type="button" class="icon-btn btn-danger" data-campaign-delete-region="${escapeHtml(region.id)}" aria-label="${escapeHtml(t('Remove {name}', { name: region.title }))}">×</button>`}</div>`
  ).join('') : `<p class="side-note">${escapeHtml(t('No known regions yet.'))}</p>`;

  const tracks = (campaign?.tracks || []).filter(row =>
    !state.campaignPlayerMode || row.player_visible);
  el.tracks.innerHTML = tracks.length ? tracks.map(track => `
    <div class="campaign-link-row"><div><strong>${escapeHtml(track.title)}</strong><span>${escapeHtml(t('{count} route legs · {distance}', { count: Math.max(0, (track.coordinates?.length || 0) - 1), distance: displayUnit('distance-km', annotations.lengthKm(track.coordinates, planetRadiusKm()), 0) }))}</span></div>
      ${state.campaignPlayerMode ? '' : `<label class="campaign-visible-toggle" data-i18n="Players"><input type="checkbox" data-campaign-track-visible="${escapeHtml(track.id)}" ${track.player_visible ? 'checked' : ''}>Players</label><button type="button" class="icon-btn" data-campaign-delete-track="${escapeHtml(track.id)}" aria-label="${escapeHtml(t('Remove {name}', { name: track.title }))}">×</button>`}</div>
    ${trackDatesMarkup(track)}
    ${track.journey && !state.campaignPlayerMode ? `<button type="button" class="btn btn-ghost btn-sm" data-campaign-open-journey="${escapeHtml(track.id)}">${escapeHtml(t('Open in Travel'))}</button>` : ''}
    ${trackWeatherMarkup(track)}`
  ).join('') : `<p class="side-note">${escapeHtml(t('No known journeys yet.'))}</p>`;
}

/* A journey saved from Travel, in the campaign's dates, with the button
   that moves the clock on by its days. */
function trackLabels(track) {
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say(sidecar, english) ?? english;
  return { departure: say(track.i18n?.departure_label, track.departure_label),
    arrival: track.arrival_label ? say(track.i18n?.arrival_label, track.arrival_label) : '' };
}

function trackDatesMarkup(track) {
  if (!track?.departure_label) return '';
  const labels = trackLabels(track);
  const said = labels.arrival
    ? t('Sets out {departure} · arrives {arrival}', labels)
    : t('Sets out {departure}', labels);
  const arrive = !state.campaignPlayerMode && track.days > 0
    ? ` <button type="button" class="btn btn-ghost btn-sm" data-campaign-arrive="${escapeHtml(track.id)}">${escapeHtml(t('Arrive: move the clock on {days} days', { days: track.days }))}</button>`
    : '';
  return `<p class="side-note campaign-track-dates">${escapeHtml(said)}${arrive}</p>`;
}

function trackWeatherMarkup(track) {
  const weather = track?.weather;
  if (!weather) return '';
  const storms = weather.cyclones || weather.fronts
    ? t('{cyclones}, {fronts} within reach', {
      cyclones: weather.cyclones === 1 ? t('1 cyclone') : t('{count} cyclones', {count: weather.cyclones}),
      fronts: weather.fronts === 1 ? t('1 front') : t('{count} fronts', {count: weather.fronts}) })
    : t('no storm within reach');
  const rows = (weather.timeline || []).map(row => `<li><strong>${escapeHtml(row.day)}</strong><span>${escapeHtml(row.date)} · ${escapeHtml(row.at_sea ? t('at sea') : t('ashore'))} · ${escapeHtml(t('wind {speed} m/s toward {direction}', {speed: row.wind_ms, direction: row.wind_toward}))} · ${escapeHtml(Units.format('temperature-c', row.temperature_c))}${groundRowNote(row) ? ` · ${escapeHtml(groundRowNote(row))}` : ''}${(row.flags || []).length ? ` · ${escapeHtml(row.flags.join(' · '))}` : ''}</span></li>`).join('');
  const tides = (weather.tides || []).map(row => `<li><strong>${escapeHtml(row.name)}</strong><span>${escapeHtml(row.state)} · ${escapeHtml(t('{range} m range', {range: row.expected_range_m}))}</span></li>`).join('');
  return `<details class="campaign-track-weather">
    <summary><span class="campaign-track-verdict is-${escapeHtml(weather.verdict)}">${escapeHtml(weather.verdict)}</span> ${escapeHtml(t('leaves {date} · {days} days · {storms}', {date: weather.departure_date, days: weather.adjusted_days, storms}))}</summary>
    <p class="side-note" data-keep-note data-campaign-weather-route="${weatherRouteStatus(track)}">${escapeHtml(t('Recorded plan.'))} ${escapeHtml(weatherRouteNote(track))} ${escapeHtml(t('Changes to the world do not recalculate this timeline.'))}</p>
    ${weather.ground_status?.status === 'unavailable' ? `<p class="side-note" data-keep-note data-campaign-ground-unavailable>${escapeHtml(weather.ground_status.note)}</p>` : ''}
    ${weather.options ? `<p class="side-note" data-keep-note>${escapeHtml(t('Storm settings: frequency {frequency}, intensity {intensity}, variability {variability}.', {frequency: weather.options.frequency, intensity: weather.options.intensity, variability: weather.options.variability}))}</p>` : ''}
    ${tides ? `<ul class="campaign-track-tides">${tides}</ul>` : ''}
    <ol class="campaign-track-timeline">${rows}</ol>
    <button type="button" class="btn btn-ghost btn-sm" data-campaign-download-weather="${escapeHtml(track.id)}">${escapeHtml(t('Download timeline (Markdown)'))}</button>
  </details>`;
}

function downloadTrackWeather(track) {
  const worldName = state.activeWorldData?.name || state.activeWorldId || '';
  const text = weatherTimelineMarkdown(track, worldName);
  if (!text) return false;
  const BlobConstructor = context.Blob || (typeof Blob !== 'undefined' ? Blob : null);
  const urlApi = context.URL || (typeof URL !== 'undefined' ? URL : null);
  const link = document.createElement?.('a');
  if (!BlobConstructor || !urlApi?.createObjectURL || !link) return false;
  const href = urlApi.createObjectURL(new BlobConstructor([text], { type: 'text/markdown' }));
  link.href = href;
  link.download = `${String(track.title || 'journey').replace(/[^a-z0-9]+/gi, '-').replace(/^-+|-+$/g, '').toLowerCase() || 'journey'}-weather.md`;
  link.click?.();
  urlApi.revokeObjectURL?.(href);
  return true;
}

/* The side panel's lists (regions, journeys, characters, snapshots) are
   drawn again on every change; the keyboard keeps its place through it
   (shared-helpers.js keepFocus). */
function renderCampaignStudio() {
  const scope = typeof document === 'undefined' ? null
    : document.getElementById?.('campaign-workspace') || document;
  return Helpers.keepFocus(scope, drawCampaignStudio);
}

// The profile name belongs to the GM, including when the player title is blank.
function playerTitle(campaign) {
  return campaign.player_title?.trim() || t('The known world');
}

function showCampaignAudience(campaign) {
  const label = document.getElementById('campaign-audience');
  if (label) {
    label.hidden = !campaign;
    label.dataset.i18n = state.campaignPlayerMode ? 'Player preview' : 'GM view';
    label.textContent = t(label.dataset.i18n);
  }
  if (!campaign) return;
  // Counting visible places can involve a fog test for every feature.
  // Only do it while a sharing menu is actually open.
  const summaries = document.querySelectorAll?.('.campaign-export-menu[open] .campaign-audience-summary');
  if (!summaries?.length) return;
  // A preview must never give away the size of a hidden collection.
  const places = state.loreMapData?.features || [];
  const start = campaign.starting_place;
  const visible = places.filter(place => campaignFeatureIsVisible(place, campaign));
  if (start && !places.some(place => place.id === start.id) && campaignFeatureIsVisible(start, campaign)) visible.push(start);
  const fog = globalThis.AtlasCampaignFog;
  const measure = fog?.measureFor(state.activeWorldData?.summary, state.loreMapData?.planet);
  const counts = t('Player map · Places {places} · Journeys {tracks} · Notes {notes}', {
    places: visible.length, tracks: (campaign.tracks || []).filter(row => row.player_visible).length,
    notes: (campaign.player_notes || []).filter(row => !fog || fog.visible(campaign.fog, row.lon, row.lat, measure)).length,
  });
  // Only the saved player projection belongs in this list. In particular
  // never read the draft, lore descriptions, token notes or the GM name.
  const shown = rows => (rows || []).filter(row => row.player_visible);
  const entries = [
    ['Player title', [playerTitle(campaign)]],
    ['Player introduction', [campaign.player_summary]],
    ['Campaign clock', [say(campaign.i18n?.clock_label, campaign.clock_label)]],
    ['Weather', campaign.clock?.weather_shown ? [t('Shown to players')] : []],
    ['News the party has heard', [...(campaign.living?.revealed || [])].sort((a, b) => b.day - a.day)
      .slice(0, 12).map(row => row.text)],
    ['Map layers', Array.from(campaignElements().playerMap?.options || [], option => option.textContent)],
    ['Places', visible.map(place => place.name)],
    ['Known journeys', shown(campaign.tracks).map(row => row.title)],
    ['Known regions', shown(campaign.regions).map(row => row.title)],
    ['Tokens', (campaign.tokens || []).filter(row => row.player_visible !== false).map(row => row.name)],
    ['Campaign board', shown(campaign.board?.cards).map(row => [row.title, row.body].filter(Boolean).join(' · '))],
    ['Battles', shown(campaign.battles).map(row => [row.title, row.player_summary].filter(Boolean).join(' · '))],
    ['Territory', shown(campaign.territory).filter(row => row.from_day <= campaign.clock?.day
      && (row.until_day === null || campaign.clock.day < row.until_day)).map(row => row.title)],
    ['Quests', shown(campaign.quests).map(row => [row.title, row.player_text].filter(Boolean).join(' · '))],
    ['Operations|campaign', shown(campaign.operations).map(row => row.title)],
    ['Notes', (campaign.player_notes || []).filter(row => !fog || fog.visible(campaign.fog, row.lon, row.lat, measure))
      .map(row => [row.title, row.text].filter(Boolean).join(' · '))],
  ];
  for (const summary of summaries) {
    summary.textContent = counts;
    const list = summary.parentElement?.querySelector?.('.campaign-audience-detail dl');
    if (!list) continue;
    list.replaceChildren();
    // A connected player receives one handout base (player_handout._base).
    const live = summary.closest('#campaign-invitation');
    const bases = ['relief', 'biomes'];
    const base = [campaign.base_map_view, ...bases].find(view =>
      bases.includes(view) && campaign.visible_map_views?.includes(view));
    if (live) {
      const handout = document.getElementById('campaign-invite-handout');
      if (handout) handout.disabled = !base;
    }
    for (let [key, values] of entries) {
      if (live && key === 'Map layers') {
        key = 'Map layer';
        values = base ? [t(base === 'relief' ? 'Physical relief' : 'Biomes')] : [];
      }
      const names = values.filter(Boolean);
      if (!names.length) continue;
      const term = document.createElement('dt'), detail = document.createElement('dd');
      term.textContent = t(key); detail.textContent = names.join(' · ');
      list.append(term, detail);
    }
  }
}

function drawCampaignStudio() {
  const el = campaignElements();
  const campaign = activeCampaign();
  drawInvitation();
  renderCampaignTemplates();
  const recoveredDraft = renderCampaignEditor(campaign);
  el.playerControls?.classList.toggle('hidden', !campaign);
  // Open tabletop links the table it opens to this campaign (tabletop.js).
  const tabletop = document.getElementById('campaign-open-tabletop');
  if (tabletop?.dataset) tabletop.dataset.tabletopCampaign = campaign?.id || '';
  el.playerSummary?.classList.toggle('hidden', !campaign);
  el.create?.classList.toggle('hidden', !campaign);
  if (!campaign) {
    // The workspace is the Campaign; with none chosen its title says so.
    el.title.textContent = t('No campaign selected');
    el.playerSummary.textContent = '';
    el.playerMap.innerHTML = '';
    el.present.disabled = true;
    if (el.handout) el.handout.disabled = true;
    if (el.vault) el.vault.disabled = true;
    if (el.atlas) el.atlas.disabled = true;
    if (el.tokenSheet) el.tokenSheet.disabled = true;
    if (el.treasureMap) el.treasureMap.disabled = true;
    if (el.props) el.props.disabled = true;
    if (el.everyCharacter) el.everyCharacter.disabled = true;
    renderCampaignMap(null);
    renderCampaignLinks(null);
    // The list above already says there is none; the note says what to do.
    setCampaignStatus(state.activeWorldId
      ? t('Press New campaign to choose what your players can see. The tabletop works without one.')
      : t('Open a generated world to begin.'));
    document.dispatchEvent(new CustomEvent('atlas:campaign-rendered'));
    return;
  }
  el.title.textContent = playerTitle(campaign);
  el.playerSummary.textContent = campaign.player_summary || '';
  // A region world's players see the region's sheet in its own views.
  const region = campaignRegion();
  const visibleViews = region ? region.views
    : campaignMapViews().filter(view => campaign.visible_map_views?.includes(view.id));
  const prior = el.playerMap.value;
  el.playerMap.innerHTML = visibleViews.map(view =>
    `<option value="${escapeHtml(view.id)}">${escapeHtml(t(view.title))}</option>`).join('');
  el.playerMap.value = visibleViews.some(view => view.id === prior) ? prior
    : region ? visibleViews[0].id : campaign.base_map_view;
  showCampaignAudience(campaign);
  el.present.disabled = !visibleViews.length;
  if (el.handout) el.handout.disabled = !visibleViews.length;
  if (el.vault) el.vault.disabled = false;
  if (el.atlas) el.atlas.disabled = false;
  if (el.tokenSheet) el.tokenSheet.disabled = false;
  if (el.treasureMap) el.treasureMap.disabled = false;
  if (el.props) el.props.disabled = false;
  if (el.everyCharacter) el.everyCharacter.disabled = false;
  renderCampaignMap(campaign);
  renderCampaignLinks(campaign);
  renderCampaignSnapshots(campaign);
  // Labelled counts: "1 journeys" read wrong, and so would any count of one.
  const counts = t('Secrets revealed: {secrets} · journeys: {journeys} · regions: {regions}', {
    secrets: campaign.revealed_feature_ids?.length || 0, journeys: campaign.tracks?.length || 0,
    regions: campaign.regions?.length || 0 });
  setCampaignStatus(`${counts}${skippedRecordNote(state.campaignData)}`
    + (recoveredDraft ? ` · ${t('unsaved profile draft recovered')}` : ''));
  if (drawnAtlas?.worldId === state.activeWorldId && drawnAtlas.rules === JSON.stringify(campaign)) {
    offerPlayerAtlas(campaign, drawnAtlas.worldId, drawnAtlas.result);
  } else drawnAtlas = null;
  // The table (web/campaign-table.js) draws its own layer over this map.
  document.dispatchEvent(new CustomEvent('atlas:campaign-rendered'));
}

// Player mode has to survive a reload.
//
// It lived in memory only, so a refresh, a crash, or the desktop app
// restarting dropped straight back into the author dashboard — in front of
// the table the mode exists to protect. The saved state names the world, the
// campaign and the chosen layer, so the same view comes back rather than a
// generic one.
const PLAYER_MODE_KEY = 'cartovox.playerMode';

function savePlayerMode() {
  try {
    if (!state.campaignPlayerMode) {
      // Only clear a presentation belonging to the world in front of us.
      // Leaving player mode while a *different* world is open must not throw
      // away that other world's saved view.
      const saved = readSavedPlayerMode();
      if (!saved || saved.worldId === state.activeWorldId) {
        localStorage.removeItem(PLAYER_MODE_KEY);
      }
      return;
    }
    localStorage.setItem(PLAYER_MODE_KEY, JSON.stringify({
      worldId: state.activeWorldId,
      campaignId: activeCampaign()?.id || null,
      view: campaignElements().playerMap?.value || null,
    }));
  } catch (_) { /* private storage may be unavailable */ }
}

function readSavedPlayerMode() {
  try {
    const raw = localStorage.getItem(PLAYER_MODE_KEY);
    if (!raw) return null;
    const saved = JSON.parse(raw);
    return saved && saved.worldId ? saved : null;
  } catch (_) {
    return null;
  }
}

// Below 1100 px the desk stood under the Player atlas and covered its
// bottom: Fullscreen, the known regions and the journeys. There it is a
// drawer the campaign header opens, closed until the author opens it and
// remembered after that. Wider, it is the column beside the map as before.
const CAMPAIGN_DESK_KEY = 'cartovox.campaignDesk.v1';
const CAMPAIGN_DESK_DRAWER = '(max-width: 1099px)';

function campaignDeskIsDrawer() {
  return document.defaultView?.matchMedia?.(CAMPAIGN_DESK_DRAWER).matches === true;
}

function readCampaignDeskOpen() {
  try {
    return localStorage.getItem(CAMPAIGN_DESK_KEY) === 'open';
  } catch (_) {
    return false;
  }
}

function setCampaignDesk(open, options = {}) {
  const el = campaignElements();
  el.workspace?.classList?.toggle('campaign-desk-open', open);
  el.deskToggle?.setAttribute?.('aria-expanded', String(open));
  if (open) {
    // A desk folded to its rail on a wide screen opens whole in the drawer.
    const desk = el.workspace?.querySelector?.('.campaign-author-tools');
    if (desk?.classList?.contains('is-panel-collapsed')) {
      desk.querySelector(':scope > .panel-collapse-bar button')?.click();
    }
  }
  if (options.persist !== false) {
    try {
      localStorage.setItem(CAMPAIGN_DESK_KEY, open ? 'open' : 'closed');
    } catch (_) { /* private storage may be unavailable */ }
  }
  if (options.focus && campaignDeskIsDrawer()) {
    (open ? el.deskClose : el.deskToggle)?.focus({ preventScroll: !open });
  }
}

function setCampaignPlayerUnavailable(reason) {
  const panel = document.getElementById('campaign-player-unavailable');
  const text = document.getElementById('campaign-unavailable-reason');
  if (text && reason) text.textContent = reason;
  panel?.classList.toggle('hidden', !reason);
  document.body.classList.toggle('campaign-player-blocked', Boolean(reason));
}

/* One campaign's player view as a page players keep: built by the server from
   the same rules as player mode, so nothing hidden leaves the machine. */
async function downloadPlayerHandout(event) {
  const campaign = activeCampaign();
  const worldId = state.activeWorldId;
  if (!campaign || !worldId) return;
  setCampaignStatus(t('Building the player handout…'));
  try {
    const blob = await trackWork(async () => {
      const response = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/player-handout?campaign=${encodeURIComponent(campaign.id)}`);
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw Error(body.error || t('The player handout could not be built.'));
      }
      return response.blob();
    }, {
      control: event.currentTarget, working: t('Building…'),
      notice: { title: t('Still building the player handout'),
        detail: t('The page is written from every layer the players can see. It is still being built.') },
    });
    Helpers.saveBlob(blob, `${Helpers.safeFilename(playerTitle(campaign))}.html`, { document });
    setCampaignStatus(t('Player handout downloaded: only the places, journeys and regions this campaign shows players.'));
  } catch (error) {
    setCampaignStatus(error.message, true);
  }
}

/* The bound atlas for players. Drawing its plates takes seconds a plate on a
   Sketch world and minutes on a Full one, so it is a background job like the
   author's atlas: progress in the dock, Stop, the memory allowance. Once the
   plates are drawn, binding them is quick, so a second download is instant
   and only a first one, or one after the campaign's player rules changed,
   starts the job. */
function playerAtlasName(campaign) {
  return `${Helpers.safeFilename(playerTitle(campaign))} — player atlas.pdf`;
}

function playerAtlasUrl(worldId, campaign, partial = false) {
  return `/api/worlds/${encodeURIComponent(worldId)}/export/player-atlas?campaign=${encodeURIComponent(campaign.id)}${partial ? '&partial=1' : ''}`;
}

async function downloadPlayerAtlas() {
  const campaign = activeCampaign();
  const worldId = state.activeWorldId;
  if (!campaign || !worldId) return;
  setCampaignStatus(t('Checking the player atlas…'));
  try {
    // Asking to draw it answers at once when the plates are already drawn
    // under these rules; otherwise it starts the job.
    const started = await trackWork(() => request(`/api/worlds/${encodeURIComponent(worldId)}/player-atlas/render`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ campaign: campaign.id }),
    }), { control: campaignElements().atlas, working: t('Checking…'), notice: false });
    const result = await started.json().catch(() => ({}));
    if (!started.ok) throw Error(result.error || t('The player atlas could not be started.'));
    if (result.status !== 'ready') {
      followPlayerAtlas(campaign, worldId, result.world_id || worldId);
      return;
    }
    const response = await trackWork(() => request(`/api/worlds/${encodeURIComponent(worldId)}/export/player-atlas?campaign=${encodeURIComponent(campaign.id)}`), {
      control: campaignElements().atlas, working: t('Binding…'),
      notice: { title: t('Still binding the player atlas'), detail: t('The drawn plates are being bound into one book.') },
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw Error(body.error || t('The player atlas could not be bound.'));
    }
    Helpers.saveBlob(await response.blob(), playerAtlasName(campaign), { document });
    setCampaignStatus(t('Player atlas downloaded: the plates with only the places this campaign shows players, under its fog.'));
  } catch (error) {
    setCampaignStatus(error.message, true);
  }
}

function followPlayerAtlas(campaign, worldId, jobId) {
  setCampaignStatus(t('Drawing the player atlas in the background. Its progress is in the dock; the download appears here when it is ready.'));
  startJob(jobId, {
    kind: 'player_atlas',
    startText: t('Reading what the players know…'),
    subtitle: `${playerTitle(campaign)} · ${t('player atlas')}`,
    doneText: t('The player atlas is drawn.'),
    onComplete: data => offerPlayerAtlas(campaign, worldId, data?.outputs?.player_atlas || {}),
  });
}

/* When the job is done: a link to the book, saying what is missing if a
   plate did not fit in memory. It stays through a redraw of the desk (the
   build's own "Open campaign" opens the page anew) until it is taken or the
   campaign changes. */
let drawnAtlas = null;
function offerPlayerAtlas(campaign, worldId, result) {
  const target = campaignElements().status;
  if (!target) return;
  if (result.state === 'stopped') {
    setCampaignStatus(t('The player atlas was stopped. The plates already drawn are kept; download again to carry on.'));
    return;
  }
  const missing = Number(result.deferred?.length || 0);
  setCampaignStatus(missing
    ? `${missing === 1 ? t('The player atlas is drawn without 1 plate that did not fit in memory. Download again later to try it smaller.')
      : t('The player atlas is drawn without {count} plates that did not fit in memory. Download again later to try them smaller.', { count: missing })} `
    : `${t('The player atlas is drawn.')} `);
  const link = document.createElement('a');
  link.id = 'campaign-atlas-download';
  link.className = 'btn btn-primary btn-sm';
  link.href = playerAtlasUrl(worldId, campaign, missing > 0);
  link.download = playerAtlasName(campaign);
  link.textContent = missing ? (missing === 1 ? t('Download it without 1 plate') : t('Download it without {count} plates', { count: missing }))
    : t('Download the player atlas');
  link.addEventListener('click', () => { drawnAtlas = null; });
  target.append(link);
  drawnAtlas = { worldId, rules: JSON.stringify(campaign), result };
}

/* Tokens to print and cut out for the table: the party and units, the
   characters the party has met (the player vault's rule), realm banners and
   the settlements the players know. The game master may ask for every
   character instead; that sheet is named for it and is not the table's. */
async function downloadTokenSheet() {
  const campaign = activeCampaign();
  const worldId = state.activeWorldId;
  if (!campaign || !worldId) return;
  const every = Boolean(campaignElements().everyCharacter?.checked);
  setCampaignStatus(t('Drawing the token sheet…'));
  try {
    const blob = await trackWork(async () => {
      const response = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/token-sheet?campaign=${encodeURIComponent(campaign.id)}${every ? '&characters=all' : ''}`);
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw Error(body.error || t('The token sheet could not be drawn.'));
      }
      return response.blob();
    }, {
      control: campaignElements().tokenSheet, working: t('Drawing…'),
      notice: { title: t('Still drawing the token sheet'),
        detail: t('Every realm’s arms are drawn at print size. It is still being laid out.') },
    });
    Helpers.saveBlob(blob, `${Helpers.safeFilename(playerTitle(campaign))} — ${every ? 'tokens, every character' : 'tokens'}.pdf`, { document });
    setCampaignStatus(every
      ? t('Token sheet downloaded with every character, including ones players have not met: keep it off the table.')
      : t('Token sheet downloaded.'));
  } catch (error) {
    setCampaignStatus(error.message, true);
  }
}

/* The Compendium for players: the server writes it from the campaign's rules, so
   story material and unrevealed places never leave the machine. */
async function downloadPlayerVault() {
  const campaign = activeCampaign();
  const worldId = state.activeWorldId;
  if (!campaign || !worldId) return;
  setCampaignStatus(t('Writing the player vault…'));
  try {
    const blob = await trackWork(async () => {
      const response = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/player-vault?campaign=${encodeURIComponent(campaign.id)}`);
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw Error(body.error || t('The player vault could not be written.'));
      }
      return response.blob();
    }, {
      control: campaignElements().vault, working: t('Writing…'),
      notice: { title: t('Still writing the player vault'),
        detail: t('Every player-visible article is written into the vault. It is still being packed.') },
    });
    Helpers.saveBlob(blob, `${Helpers.safeFilename(playerTitle(campaign))} — player vault.zip`, { document });
    setCampaignStatus(t('Player vault downloaded: the geography, and only the places this campaign shows players, without story material.'));
  } catch (error) {
    setCampaignStatus(error.message, true);
  }
}

function setCampaignPlayerMode(enabled, options = {}) {
  state.campaignPlayerMode = Boolean(enabled);
  document.body.classList.toggle('campaign-player-presenting', state.campaignPlayerMode);
  const el = campaignElements();
  el.workspace?.classList.toggle('campaign-player-mode', state.campaignPlayerMode);
  el.present?.classList.toggle('hidden', state.campaignPlayerMode);
  syncCampaignTasks();
  el.handout?.classList.toggle('hidden', state.campaignPlayerMode);
  el.vault?.classList.toggle('hidden', state.campaignPlayerMode);
  el.atlas?.classList.toggle('hidden', state.campaignPlayerMode);
  el.tokenSheet?.classList.toggle('hidden', state.campaignPlayerMode);
  el.treasureMap?.classList.toggle('hidden', state.campaignPlayerMode);
  el.props?.classList.toggle('hidden', state.campaignPlayerMode);
  el.tokenSheetOption?.classList.toggle('hidden', state.campaignPlayerMode);
  el.exitPresent?.classList.toggle('hidden', !state.campaignPlayerMode);
  if (!state.campaignPlayerMode) setCampaignPlayerUnavailable('');
  showCampaignAudience(activeCampaign());
  renderCampaignMap();
  renderCampaignLinks(activeCampaign());
  document.dispatchEvent(new CustomEvent('atlas:campaign-rendered'));
  if (options.persist !== false) savePlayerMode();
}

// Restoring is deliberately separate from entering. Entering is an author
// action on a campaign that is definitely loaded; restoring runs before
// anything is certain and must never guess its way into the author view.
function restorePlayerMode() {
  const saved = readSavedPlayerMode();
  if (!saved) return;
  if (!state.activeWorldId || saved.worldId !== state.activeWorldId) {
    // A different world is open. Stay out of player mode, but keep the saved
    // state: the author may still reopen the world it belongs to.
    return;
  }
  const data = state.campaignData;
  const campaign = data?.campaigns?.find(row => row.id === saved.campaignId);
  if (!campaign) {
    setCampaignPlayerMode(true, { persist: false });
    setCampaignPlayerUnavailable(t(
      'The campaign this player view was built from is no longer in this world.'));
    return;
  }
  if (data.active_id !== campaign.id) data.active_id = campaign.id;
  renderCampaignStudio();
  const el = campaignElements();
  const restorable = [...(el.playerMap?.options || [])]
    .some(option => option.value === saved.view);
  if (saved.view && restorable) el.playerMap.value = saved.view;
  if (!el.playerMap?.options.length) {
    setCampaignPlayerMode(true, { persist: false });
    setCampaignPlayerUnavailable(t(
      'This campaign has no player-visible map layer to show.'));
    return;
  }
  setCampaignPlayerMode(true, { persist: false });
}

async function saveCampaignProfile() {
  const campaign = activeCampaign();
  if (!campaign) return;
  const worldId = state.activeWorldId;
  const el = campaignElements();
  const visibleMapViews = checkedCampaignValues(el.mapViews, 'data-campaign-map-view');
  const baseMap = visibleMapViews.includes(el.baseMap.value)
    ? el.baseMap.value : visibleMapViews[0] || 'relief';
  try {
    setCampaignStatus(t('Saving campaign profile…'));
    await campaignCommand({
      action: 'update', campaign_id: campaign.id, profile_revision: campaignFormRevision, updates: {
        name: el.name.value,
        player_title: el.playerTitle.value,
        player_summary: el.summary.value,
        base_map_view: baseMap,
        visible_map_views: visibleMapViews,
        visible_lore_categories: checkedCampaignValues(el.loreCategories, 'data-campaign-lore-category'),
        // Characters are revealed one at a time below; saving the places
        // must not take them back.
        revealed_feature_ids: [
          ...checkedCampaignValues(el.featureReveals, 'data-campaign-feature'),
          ...(campaign.revealed_feature_ids || []).filter(id => String(id).startsWith('characters:')),
        ],
      },
    }, { render: false, busy: { control: el.save, working: t('Saving…') } });
    clearCampaignDraft(campaign);
    if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
    renderCampaignStudio();
    setCampaignStatus(t('Campaign profile saved.'));
  } catch (error) {
    if (worldId !== state.activeWorldId || campaign.id !== activeCampaign()?.id) return;
    setCampaignStatus(error.message, true);
    if (!error.conflict?.profile) return;
    const choice = await requestConfirmation({
      title: t('Load the saved profile?'), description: t('Loading replaces your draft with the saved profile. Cancel to keep your draft.'),
      confirmLabel: t('Load saved profile'), alternativeLabel: t('Review my draft'),
    });
    if (worldId !== state.activeWorldId || campaign.id !== activeCampaign()?.id) return;
    if (choice === 'alternative') {
      campaignFormRevision = error.conflict.revision;
      saveCampaignDraft();
      setCampaignStatus(t('Review your draft and save again to replace the saved profile.'));
    } else if (choice === true) {
      await loadCampaigns({ force: true, discardDraft: campaign });
    }
  }
}

/* Campaign templates (world/campaign_templates.py): a setup kept in the
   data root, for any world to start a campaign from. */
function renderCampaignTemplates() {
  const list = document.getElementById('campaign-templates');
  if (!list) return;
  const templates = state.campaignData?.templates || [];
  list.innerHTML = templates.length ? templates.map(row => `
    <div class="campaign-template" data-template="${escapeHtml(row.id)}">
      <span><strong>${escapeHtml(row.title)}</strong><small>${escapeHtml(`${row.tokens === 1 ? t('1 token') : t('{count} tokens', { count: row.tokens })} · ${row.quests === 1 ? t('1 quest') : t('{count} quests', { count: row.quests })}`)}</small></span>
      <button type="button" class="btn btn-ghost btn-sm" data-template-start="${escapeHtml(row.id)}">${escapeHtml(t('Start a campaign from it'))}</button>
      <button type="button" class="icon-btn btn-danger" data-template-delete="${escapeHtml(row.id)}" aria-label="${escapeHtml(t('Delete the template {name}', { name: row.title }))}">×</button>
    </div>`).join('') : `<p class="side-note">${escapeHtml(t('No templates yet.'))}</p>`;
}

async function saveCampaignTemplate() {
  const campaign = activeCampaign();
  if (!campaign) return;
  const title = await requestTextInput({
    title: t('Save this setup as a template'),
    description: t('Its players’ title and introduction, maps, lore, fog, season, tokens and quests; not its places.'),
    initial: campaign.name, confirmLabel: t('Save template'),
  });
  if (!title) return;
  try {
    const result = await campaignCommand({ action: 'save_template', campaign_id: campaign.id, title }, {
      busy: { control: document.getElementById('campaign-template-save'), working: t('Saving…') },
    });
    setCampaignStatus(t('Template “{name}” saved. Any world can start a campaign from it.', { name: result.template?.title || title }));
  } catch (error) { setCampaignStatus(error.message, true); }
}

async function campaignTemplateAction(event) {
  const start = event.target.closest('[data-template-start]');
  const remove = event.target.closest('[data-template-delete]');
  const row = (state.campaignData?.templates || []).find(item =>
    item.id === (start?.dataset.templateStart || remove?.dataset.templateDelete));
  if (!row) return;
  if (start) {
    const name = await requestTextInput({
      title: t('A campaign from “{name}”', { name: row.title }),
      description: t('Its tokens start at this world’s first capital; move them where the story begins.'),
      initial: row.title, confirmLabel: t('Create campaign'),
    });
    if (!name) return;
    try {
      await campaignCommand({ action: 'create_from_template', template_id: row.id, name },
        { busy: { control: start, working: t('Creating…') } });
      if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
      setCampaignStatus(t('Campaign “{name}” started from “{template}”.', { name, template: row.title }));
    } catch (error) { setCampaignStatus(error.message, true); }
    return;
  }
  if (!await requestConfirmation({
    eyebrow: t('Campaign templates'), title: t('Delete the template “{name}”?', { name: row.title }),
    description: t('Campaigns already started from it are not touched.'), confirmLabel: t('Delete template'),
  })) return;
  try {
    await campaignCommand({ action: 'delete_template', template_id: row.id, campaign_id: activeCampaign()?.id },
      { busy: { control: remove } });
    setCampaignStatus(t('Template “{name}” deleted.', { name: row.title }));
  } catch (error) { setCampaignStatus(error.message, true); }
}

async function createCampaignProfile() {
  if (!state.activeWorldId) return;
  const el = campaignElements();
  // New campaign is hidden until a first campaign exists; before that the
  // empty state's own button is the one the author pressed.
  const control = el.create && !el.create.classList?.contains('hidden') ? el.create : el.emptyAction;
  const name = await requestTextInput({
    title: t('New campaign profile'),
    description: t('This creates a separate set of player-visible layers, discoveries and routes.'),
    initial: t('New campaign'), confirmLabel: t('Create campaign'),
  });
  if (!name) return;
  try {
    await campaignCommand({ action: 'create', name }, { busy: { control, working: t('Creating…') } });
    if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
    setCampaignStatus(t('Campaign created. Choose what its players can see.'));
  } catch (error) { setCampaignStatus(error.message, true); }
}

/* Starter campaigns (world/campaign_starters.py): a world with no campaign
   offers a few first campaigns, each seeded from the world's own places and
   lore. Read once per world, on demand, and drawn under the empty state. */
const STARTER_WORDS = {
  hexcrawl: ['Sandbox hexcrawl', 'The party starts at a frontier town; the fog clears as they explore.'],
  intrigue: ['City intrigue', 'Plots and factions in a capital.'],
  quest: ['Quest across the realm', 'A task that leads from the capital to the far side of its realm.'],
  voyage: ['Sea voyage', 'A ship out of a port, bound for another across the sea.'],
  oneshot: ['One-shot', 'A single evening near one of the world’s places of power.'],
};
// Quarters told by light, in a world that keeps one warmth all year (world/author_seasons.py).
const STARTER_LIGHT = { spring: 'lengthening days', summer: 'light season', autumn: 'shortening days', winter: 'dark season' };
const STARTER_SEASONS = { spring: 'spring', summer: 'summer', autumn: 'autumn', winter: 'winter' };
let campaignStarters = { worldId: null, rows: null, error: '', pending: null };

function loadCampaignStarters(force = false) {
  const worldId = state.activeWorldId;
  if (!worldId) return;
  // A failed read is kept too: the empty state re-renders when it settles,
  // and asking again from there asked again forever (55 requests a minute).
  if (!force && campaignStarters.worldId === worldId
      && (campaignStarters.rows || campaignStarters.pending || campaignStarters.error)) return;
  // Drawn under the hidden Campaign tab as a world opens: asked for once
  // its map is on screen (app-library.js), not beside the map's picture.
  const job = Promise.resolve(state.worldMapShown).then(() =>
    request(`/api/worlds/${encodeURIComponent(worldId)}/campaigns/starters`)).then(async response => {
    const result = await response.json();
    // A flat world has no templates yet: said in the empty state's own quiet
    // line (web/shared-helpers.js notOnFlatWorld), and not asked again.
    const unavailable = globalThis.AtlasHelpers?.notOnFlatWorld?.(result);
    if (unavailable) throw new Error(unavailable);
    if (!response.ok) throw new Error(globalThis.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error) ?? result.error);
    return result.starters || [];
  });
  campaignStarters = { worldId, rows: force ? campaignStarters.rows : null, error: '', pending: job };
  job.then(rows => {
    if (campaignStarters.pending === job) campaignStarters = { worldId, rows, error: '', pending: null };
  }, error => {
    if (campaignStarters.pending === job) campaignStarters = { worldId, rows: null, error: error.message, pending: null };
  }).finally(() => {
    if (state.activeWorldId === worldId && !activeCampaign()) renderCampaignStarters();
  });
}

/* The card's picture (starterArtFrame): the relief tiles the World map
   draws, at the revision the map catalogue names, chosen for the card's
   width in device pixels. Shown at once as pictures, then redrawn with the
   World map's coast and river ink (inkStarterArt). A world whose relief is
   not drawn as tiles shows the sheet it does have (starterSheetArt). */
const starterFrames = new Map();
let shownStarters = { box: null, html: '' };

function starterArt(row, deviceWidth) {
  const pictures = globalThis.AtlasTilePicture;
  const relief = pictures?.catalogueView(state, 'relief');
  const tiles = relief?.resolution?.tiles;
  const frame = tiles ? starterArtFrame(row.start, row.destination, tiles.max_level, deviceWidth, row.id) : null;
  if (!frame) return starterSheetArt(row);
  starterFrames.set(row.id, frame);
  const images = frame.tiles.map(tile => {
    const at = `--tile-left:${tile.left.toFixed(3)}%;--tile-top:${tile.top.toFixed(3)}%;`
      + `--tile-width:${tile.width.toFixed(3)}%;--tile-height:${tile.height.toFixed(3)}%`;
    return `<img src="${escapeHtml(pictures.tileUrl(relief, 'equirectangular', tile))}" alt="" loading="lazy" decoding="async" style="${at}">`;
  }).join('');
  // The marks beside the tiles, not in them: the inked redraw replaces the
  // tiles' layer whole.
  return `<div class="campaign-starter-tiles tile-picture" data-starter-art="${escapeHtml(row.id)}" aria-hidden="true">${images}</div>${starterMarks(frame.marks)}`;
}

const starterMarks = marks => marks.map(mark =>
  `<i class="campaign-starter-mark is-${mark.kind}" style="--mark-x:${mark.x.toFixed(2)}%;--mark-y:${mark.y.toFixed(2)}%"></i>`).join('');

/* The sheet a world without relief tiles has, and where its places fall on
   it: a region's own sheet on a region world (its plate, once read, places
   the towns), else the World map's relief (or first whole-world) sheet,
   whose equirectangular or flat-sheet frame degrees are shares of it. The
   world's Library picture stands behind either should it not load. */
function starterSheet() {
  const worldId = state.activeWorldId;
  const cover = `/api/worlds/${encodeURIComponent(worldId)}/card-picture?size=720`;
  const region = campaignRegion();
  const regions = globalThis.AtlasCampaignRegion;
  if (region && regions?.sheetUrl) {
    const url = regions.sheetUrl(worldId, 'relief');
    const plate = region.plate;
    if (!plate) return { url, fallback: cover, aspect: 0, place: null };
    const { box } = plate;
    return {
      url, fallback: cover, aspect: box.height / (box.width * 2),
      place: (lon, lat) => {
        const at = plate.project(lon, lat);
        return at ? { x: (at.x / 1000 - box.left) / box.width, y: (at.y / 500 - box.top) / box.height } : null;
      },
    };
  }
  const views = campaignMapViews();
  const view = views.find(row => row.id === 'relief') || views[0];
  const url = view ? mapViewUrl(view) : '';
  if (!url) return { url: cover, fallback: '', aspect: 0, place: null };
  const size = view.resolution?.source_dimensions || {};
  const aspect = Number(size.height) / Number(size.width) || 0.5;
  const projection = String(view.projection?.id || 'equirectangular');
  const place = ['equirectangular', 'flat_sheet'].includes(projection)
    ? (lon, lat) => ({ x: (lon + 180) / 360, y: (90 - lat) / 180 }) : null;
  return { url: `${url}${url.includes('?') ? '&' : '?'}caption=0`, fallback: cover, aspect, place };
}

function starterSheetArt(row) {
  if (!state.activeWorldId) return '';
  const sheet = starterSheet();
  const places = [];
  for (const [kind, where] of [['start', row.start], ['destination', row.destination]]) {
    const lon = Number(where?.lon), lat = Number(where?.lat);
    const at = sheet.place && Number.isFinite(lon) && Number.isFinite(lat) ? sheet.place(lon, lat) : null;
    if (at) places.push({ kind, ...at });
  }
  const frame = starterSheetFrame(sheet.aspect, places);
  const at = `--tile-left:${frame.sheet.left.toFixed(3)}%;--tile-top:${frame.sheet.top.toFixed(3)}%;`
    + `--tile-width:${frame.sheet.width.toFixed(3)}%;--tile-height:${frame.sheet.height.toFixed(3)}%`;
  // Where the sheet's shape is unknown it simply fills the card.
  const filled = sheet.aspect ? '' : ' is-filled';
  const fallback = sheet.fallback ? ` data-starter-fallback="${escapeHtml(sheet.fallback)}"` : '';
  return `<div class="campaign-starter-tiles${filled}" aria-hidden="true"><img src="${escapeHtml(sheet.url)}" alt="" loading="lazy" decoding="async" style="${at}"${fallback}></div>`
    + starterMarks(frame.marks);
}

/* A sheet that does not load gives way to the cover, filling the card
   without marks, and a cover that does not load to the plain band. */
function starterPictureFailed(event) {
  const image = event.target;
  if (!image?.matches?.('.campaign-starter-tiles img')) return;
  const next = image.dataset?.starterFallback;
  if (!next) { image.remove(); return; }
  delete image.dataset.starterFallback;
  image.closest('.campaign-starter-art')?.querySelectorAll('.campaign-starter-mark').forEach(mark => mark.remove());
  image.parentElement?.classList.add('is-filled');
  image.src = next;
}

/* Each card's picture redrawn as the World map draws it: the same tiles,
   with the coasts and rivers inked over them as vectors. */
function inkStarterArt(box) {
  const pictures = globalThis.AtlasTilePicture;
  const relief = pictures?.catalogueView(state, 'relief');
  if (!relief) return;
  for (const layer of box.querySelectorAll?.('[data-starter-art]') || []) {
    const frame = starterFrames.get(layer.dataset.starterArt);
    if (frame) pictures.paint(layer, frame.tiles, { view: relief, projection: 'equirectangular' });
  }
}

/* A card's width in device pixels, from the list's width and its grid
   (campaign.css: columns of at least 19rem, a space-4 gap). */
function starterDeviceWidth(box) {
  const width = box?.clientWidth || 0;
  const ratio = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
  if (!width) return 360 * ratio;
  const rem = parseFloat(globalThis.getComputedStyle?.(document.documentElement)?.fontSize) || 16;
  const gap = rem;
  const columns = Math.max(1, Math.floor((width + gap) / (19 * rem + gap)));
  return (width - (columns - 1) * gap) / columns * ratio;
}

function starterCard(row, deviceWidth) {
  const [title, blurb] = STARTER_WORDS[row.id] || [row.id, ''];
  const where = row.start.realm
    ? t('Starts at {town}, {realm}', { town: row.start.name, realm: row.start.realm })
    : t('Starts at {town}', { town: row.start.name });
  const season = t((row.by_light ? STARTER_LIGHT : STARTER_SEASONS)[row.season] || row.season);
  const when = !row.season ? (row.date ? t('First day: {date} in the {calendar}', {
    date: say(row.i18n?.date, row.date), calendar: say(row.i18n?.calendar_name, row.calendar_name) }) : '')
    : row.date
    ? t('First day: {date} in the {calendar}, {season}', {
      date: say(row.i18n?.date, row.date), calendar: say(row.i18n?.calendar_name, row.calendar_name), season })
    : t('First day: the first of {season}', { season });
  const bound = row.destination ? `<span>${escapeHtml(t('Bound for {place}', { place: row.destination.name }))}</span>` : '';
  // Three hooks, each a line of its own: the quests the campaign opens with.
  const hooks = (row.hooks || []).slice(0, 3).map(hook => `<li>${escapeHtml(hook)}</li>`).join('');
  // Five buttons read "Start this campaign"; each is described by its card's title.
  const titleId = `campaign-starter-${escapeHtml(row.id)}-title`;
  return `<article class="campaign-starter" data-campaign-starter-card="${escapeHtml(row.id)}" aria-labelledby="${titleId}">
    <div class="campaign-starter-art">${starterArt(row, deviceWidth)}<span class="campaign-starter-where">${escapeHtml(where)}</span></div>
    <div class="campaign-starter-body">
      <strong id="${titleId}">${escapeHtml(t(title))}</strong>
      <p>${escapeHtml(t(blurb))}</p>
      ${hooks ? `<ul class="campaign-starter-hooks" aria-label="${escapeHtml(t('Hooks'))}">${hooks}</ul>` : ''}
      <p class="campaign-starter-meta">${bound}<span>${escapeHtml(when)}</span></p>
      <button type="button" class="btn btn-sm" data-campaign-starter="${escapeHtml(row.id)}" aria-describedby="${titleId}">${escapeHtml(t('Start this campaign'))}</button>
    </div>
  </article>`;
}

function removeStarters(box) {
  box?.closest?.('.campaign-map-canvas')?.classList.remove('has-starters');
  box?.closest?.('.campaign-map')?.classList.remove('has-starters');
  box?.parentElement?.classList.remove('has-list');
  box?.remove();
}

function renderCampaignStarters() {
  // Opening a world also restores any saved player view, so the hidden
  // Campaign tab can render here. Starter art only needs map tiles when
  // its own tab opens. Navigation reloads the panel after it is active.
  if (!document.getElementById('tab-campaign')?.classList.contains('active')) return;
  const content = document.querySelector?.('#campaign-empty .campaign-empty-content');
  if (!content) return;
  let box = document.getElementById('campaign-starters');
  if (!state.activeWorldId || activeCampaign()) { removeStarters(box); return; }
  content.closest?.('.campaign-map-canvas')?.classList.add('has-starters');
  content.closest?.('.campaign-map')?.classList.add('has-starters');
  if (!box) {
    box = document.createElement('section');
    box.id = 'campaign-starters';
    box.className = 'campaign-starters';
    box.setAttribute('aria-label', t('Start from a template'));
    // A picture's error does not bubble; it is caught on its way down.
    box.addEventListener?.('error', starterPictureFailed, true);
    content.append(box);
  }
  loadCampaignStarters();
  const rows = campaignStarters.worldId === state.activeWorldId ? campaignStarters.rows : null;
  content.classList.toggle('has-list', Boolean(rows?.length));
  const heading = `<h3>${escapeHtml(t('Or start from a template'))}</h3>
    <p class="side-note">${escapeHtml(t('Each is seeded from this world’s own towns, lore and calendar, and is yours to change.'))}</p>`;
  if (!rows) {
    shownStarters = { box: null, html: '' };
    box.innerHTML = heading + `<p class="side-note" role="status">${escapeHtml(campaignStarters.error || t('Reading the world for starting places…'))}</p>`;
    return;
  }
  const deviceWidth = starterDeviceWidth(box);
  starterFrames.clear();
  const html = heading + (rows.length ? `<div class="campaign-starter-list">${rows.map(row => starterCard(row, deviceWidth)).join('')}</div>`
    : `<p class="side-note">${escapeHtml(t('This world has no towns to start a campaign in.'))}</p>`);
  // The campaign map redraws often with no campaign; the same cards stay,
  // inked, rather than flashing back to their bare pictures each time.
  if (shownStarters.box === box && shownStarters.html === html) return;
  shownStarters = { box, html };
  box.innerHTML = html;
  inkStarterArt(box);
}

async function campaignStarterAction(event) {
  const button = event.target.closest?.('[data-campaign-starter]');
  if (!button) return;
  const row = (campaignStarters.rows || []).find(item => item.id === button.dataset.campaignStarter);
  if (!row) return;
  const name = await requestTextInput({
    title: t('A campaign from “{name}”', { name: t((STARTER_WORDS[row.id] || [row.id])[0]) }),
    description: t('The party starts at {town}. Everything it makes is yours to edit.', { town: row.start.name }),
    initial: row.name, confirmLabel: t('Create campaign'),
  });
  if (!name) return;
  try {
    await campaignCommand({ action: 'create_from_starter', starter: row.id, token: row.token, name },
      { busy: { control: button, working: t('Creating…') } });
    if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
    setCampaignStatus(t('Campaign “{name}” started at {town}.', { name, town: row.start.name }));
    // The starters went with the empty state; the focus goes to the new campaign's choice.
    if (!button.isConnected) document.getElementById('campaign-select')?.focus?.();
  } catch (error) {
    // A world rebuilt since the starters were read: read them again.
    if (error.status === 409) loadCampaignStarters(true);
    setCampaignStatus(error.message, true);
  }
}

/* The treasure map handout (world/treasure_map.py) is a player export
   too: the same setup Export › Treasure map handout opens, from the
   campaign's Player exports (web/map-exports.js). */
async function openTreasureMap(event) {
  event?.preventDefault?.();
  document.getElementById('campaign-player-exports')?.removeAttribute('open');
  try {
    if (typeof mapExportsDomain === 'undefined') throw new Error(t('The treasure map could not be drawn.'));
    await mapExportsDomain.ensure();
    await mapExportsDomain.showTreasureSetup();
  } catch (error) { setCampaignStatus(error.message, true); }
}

/* The Props Studio (web/props-studio.js): the campaign's town papers,
   decrees, posters, GM screen and standees, printed from the world. */
function openPropsStudio(event) {
  event?.preventDefault?.();
  document.getElementById('campaign-player-exports')?.removeAttribute('open');
  if (!state.activeWorldId) return;
  globalThis.AtlasPropsStudio?.open({ document, worldId: state.activeWorldId, kind: 'broadsheet' });
}

function journeyVisibility(name) {
  const panel = document.createElement?.('div');
  if (!panel?.append) return null;
  panel.id = 'journey-visibility';
  const scope = document.createElement('strong');
  const label = document.createElement('label');
  const share = document.createElement('input');
  const help = document.createElement('span');
  share.type = 'checkbox';
  share.id = 'journey-share';
  share.setAttribute('aria-describedby', 'journey-share-help');
  label.append(share, t('Share with players'));
  help.id = 'journey-share-help';
  scope.setAttribute('role', 'status');
  const update = () => {
    scope.textContent = [share.checked ? t('Player view') : t('GM only'), name].join(' · ');
    help.textContent = share.checked
      ? t('Players can see the journey name, route and destination. GM notes stay private.')
      : t('Only you can see this journey. To share it later, turn on Players under Known journeys.');
  };
  share.addEventListener('change', update);
  update();
  panel.append(scope, label, help);
  return {panel, share};
}

async function saveTravelRouteToCampaign() {
  const worldId = state.activeWorldId;
  const result = state.travelResult;
  if (!result?.route?.coordinates?.length) return;
  const report = message => {
    const notice = document.getElementById('travel-result-state');
    if (notice) { notice.textContent = message; notice.hidden = false; }
    setCampaignStatus(message, true);
  };
  try {
    if (!state.campaignData || state.campaignData.map_only
        || (state.campaignData.worldId && state.campaignData.worldId !== worldId)) {
      await loadCampaigns();
      if (worldId !== state.activeWorldId || result !== state.travelResult) return;
      if (state.campaignData?.worldId !== worldId) throw new Error(t('Could not load campaigns'));
    }
    // Cancelling the title prompt must not create an empty campaign.
    const target = activeCampaign();
    const visibility = journeyVisibility(target?.name || t('First campaign'));
    const suggested = `${result.start.name} to ${result.end.name}`;
    // What the journey was planned from, so Travel can open it again.
    const { camera: _camera, ...journey } = context.journeyBookmark?.() || {};
    const title = await requestTextInput({
      title: t('Save journey to campaign'), description: t('Journey name'),
      content: visibility?.panel, initial: suggested, confirmLabel: t('Save journey'),
    });
    if (!title) return;
    if (state.activeWorldId !== worldId || state.travelResult !== result || activeCampaign()?.id !== target?.id) {
      report(t('The journey changed. Save the current route again.'));
      return;
    }
    const campaign = target || await ensureActiveCampaign();
    if (state.activeWorldId !== worldId || state.travelResult !== result || !campaign) return;
    const weather = state.travelWeatherRoute === result
      ? trackWeatherFromRoute(state.travelWeather) : null;
    // The rolled road (Travel's "Roll the road"), so the session sheet
    // can print the encounters met on the way (world/session_sheet.py).
    const road = state.travelRoad?.route === result ? {
      seed: state.travelRoad.data.seed,
      encounters: (state.travelRoad.data.rolls || []).flatMap(row => (row.checks || [])
        .filter(check => check.encounter)
        .map(check => ({ day: check.day, roll: check.roll, chance: row.chance, text: check.encounter.text,
          table: check.encounter.table || '' }))),
    } : null;
    // The journey sets out on the campaign's today and takes its days
    // (world/campaign.py date_journey), read back in the campaign's dates.
    const dates = result.campaign_dates?.campaign_id === campaign.id ? result.campaign_dates : null;
    const days = dates ? dates.days : Math.ceil(Number(result.travel_days) || 0);
    const saved = await campaignCommand({
      action: 'save_track', campaign_id: campaign.id,
      track: {
        id: `track_${Date.now().toString(36)}`,
        start_day: campaign.clock?.day || 0,
        days,
        title,
        coordinates: result.route.coordinates,
        player_visible: visibility?.share.checked === true,
        source: 'travel_lab',
        notes: `${result.mode_label}, ${result.season_label}, ${result.drawn ? 'drawn by hand' : `${result.profile_label || 'balanced'} objective`}; ${deviceNumber(Math.round(result.distance_km))} km; about ${result.travel_days} days.`
          + (weather ? ` Leaves ${weather.departure_date}; ${weather.verdict} weather, about ${weather.adjusted_days} days.` : '')
          + (context.assumedLines?.(result) || []).map(line => ` ${line}`).join(''),
        weather,
        ...(road ? { road } : {}),
        ...(journey.mode ? { journey } : {}),
      },
    }, { busy: { control: document.getElementById('travel-save-campaign'), working: t('Saving…') } });
    if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
    context.journeySaved?.(result);
    switchTab('campaign');
    setCampaignStatus(weather
      ? t('Journey saved with its weather timeline. Drag its gold handles to revise the presented path.')
      : t('Journey saved. Drag its gold handles to revise the presented path.'));
    const track = (saved?.campaigns || []).find(row => row.id === campaign.id)?.tracks?.at(-1);
    if (days > 0 && track) await arriveOnTrack(track);
  } catch (error) { report(error.message); }
}

/* The party makes the journey: the campaign's clock moves on by its days,
   once the game master says so (the clock eats rations and moves the
   world's clocks with it, web/campaign-table.js). */
async function arriveOnTrack(track) {
  const campaign = activeCampaign();
  if (!campaign || !(track?.days > 0)) return;
  const ok = await requestConfirmation({
    eyebrow: t('Campaign clock'),
    title: t('Move the clock on {days} days?', { days: track.days }),
    description: track.arrival_label
      ? t('{journey} sets out {departure} and arrives {arrival}. The clock moves to the day of arrival.',
        { journey: track.title, ...trackLabels(track) })
      : t('The clock moves to the day {journey} arrives.', { journey: track.title }),
    confirmLabel: t('Move the clock on'),
  });
  if (!ok) return;
  try {
    await campaignCommand({ action: 'advance_clock', campaign_id: campaign.id, days: track.days });
    setCampaignStatus(t('{days} days pass on the road. Today is {date}.', { days: track.days, date: activeCampaign()?.clock_label || '' }));
  } catch (error) { setCampaignStatus(error.message, true); }
}

async function saveActiveRegionToCampaign() {
  const region = state.activeRegion;
  if (!region?.center) return;
  try {
    const campaign = await ensureActiveCampaign();
    const title = await requestTextInput({
      title: t('Link region to campaign'),
      description: t('This preserves the world coordinates and lens scale as a player-facing regional link.'),
      initial: region.title || 'Campaign region', confirmLabel: t('Link region'),
    });
    if (!title) return;
    await campaignCommand({
      action: 'save_region', campaign_id: campaign.id,
      region: {
        id: `region_${Date.now().toString(36)}`,
        title,
        lat: region.center.lat,
        lon: region.center.lon,
        radius_km: region.radius_km,
        view: document.getElementById('region-view')?.value || 'relief',
        player_visible: true,
      },
    }, { busy: { control: document.getElementById('btn-save-region-campaign'), working: t('Linking…') } });
    if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
    setCampaignStatus(t('Region linked to the active campaign.'));
  } catch (error) { setCampaignStatus(error.message, true); }
}

function campaignPointerCoordinate(event, svg) {
  const rect = svg.getBoundingClientRect();
  const x = Math.max(0, Math.min(1000, (event.clientX - rect.left) / rect.width * 1000));
  const y = Math.max(0, Math.min(500, (event.clientY - rect.top) / rect.height * 500));
  const region = campaignRegion()?.plate;
  if (region) return region.unproject(x, y);
  return [x / 1000 * 360 - 180, 90 - y / 500 * 180];
}

let task = 'prepare';
function syncCampaignTasks() {
  const list = document.getElementById('campaign-tasks');
  if (!list) return;
  list.hidden = Boolean(state.campaignPlayerMode);
  for (const tab of list.querySelectorAll('[role="tab"]')) {
    const panel = document.getElementById(tab.getAttribute('aria-controls'));
    const active = panel.id === 'campaign-' + task;
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
    // Player mode already filters the board and battles to public cards.
    panel.hidden = state.campaignPlayerMode ? panel.id !== 'campaign-play' : !active;
    if (panel.hidden) for (const menu of panel.querySelectorAll('.campaign-export-menu[open]')) menu.open = false;
  }
}

function setupCampaignStudio() {
  if (initialized) return controller;
  initialized = true;
  const el = campaignElements();
  setCampaignDesk(readCampaignDeskOpen(), { persist: false });
  listen(el.deskToggle, 'click', () => {
    setCampaignDesk(!el.workspace?.classList?.contains('campaign-desk-open'), { focus: true });
  });
  listen(el.deskClose, 'click', () => setCampaignDesk(false, { focus: true }));
  listen(el.workspace?.querySelector?.('.campaign-author-tools'), 'keydown', event => {
    if (event.key !== 'Escape' || event.defaultPrevented || !campaignDeskIsDrawer()) return;
    event.preventDefault();
    setCampaignDesk(false, { focus: true });
  });
  listen(el.editor, 'input', saveCampaignDraft);
  listen(el.editor, 'change', saveCampaignDraft);
  const tasks = document.getElementById('campaign-tasks');
  const chooseTask = tab => {
    task = tab.getAttribute('aria-controls').slice('campaign-'.length);
    syncCampaignTasks();
  };
  listen(tasks, 'click', event => {
    const tab = event.target.closest('[role="tab"]');
    if (tab) chooseTask(tab);
  });
  listen(tasks, 'keydown', event => {
    const tabs = [...tasks.children], index = tabs.indexOf(event.target);
    const next = {ArrowRight: (index+1)%tabs.length, ArrowLeft: (index+tabs.length-1)%tabs.length,
      Home: 0, End: tabs.length-1}[event.key];
    if (next == null) return;
    event.preventDefault(); chooseTask(tabs[next]); tabs[next].focus();
  });
  listen(document.getElementById('campaign-play-tabletop'), 'click', () => document.getElementById('campaign-open-tabletop').click());
  listen(document.getElementById('campaign-scenes'), 'click', () => {
    if (state.activeWorldId) window.CartoVoxHost?.navigate('/scene-studio.html?' + new URLSearchParams({world_id: state.activeWorldId, campaign: activeCampaign()?.id || ''}));
  });
  function jumpTo(id) {
    const target = document.getElementById(id);
    if (!target) return;
    if (target.tagName === 'DETAILS') target.open = true;
    target.closest('details')?.setAttribute('open', '');
    target.scrollIntoView({block: 'start', behavior: 'instant'});
    (target.matches('input, select') ? target : target.querySelector('summary, input, button'))?.focus({preventScroll: true});
  }
  listen(el.editor?.querySelector?.('.campaign-section-nav'), 'click', event => {
    const link = event.target.closest('a[href^="#campaign-"]');
    if (!link) return;
    event.preventDefault(); jumpTo(link.getAttribute('href').slice(1));
  });
  listen(el.playerControls, 'click', event => {
    const button = event.target.closest('[data-campaign-jump]');
    if (!button) return;
    setCampaignDesk(true); jumpTo(button.dataset.campaignJump);
  });
  const exportMenus = [...(document.querySelectorAll?.('.campaign-export-menu') || [])];
  function fitExportMenu(menu) {
    const options = menu.querySelector('.campaign-export-options');
    if (!menu.open || !options) return;
    options.style.transform = '';
    const rect = options.getBoundingClientRect();
    // Keep the list inside the campaign stage, which clips what overflows it:
    // a menu that wraps to the start of the action row would otherwise open
    // its right-aligned list under the desk beside the stage.
    const stage = menu.closest('.campaign-stage')?.getBoundingClientRect();
    const start = Math.max(8, stage ? stage.left + 8 : 8);
    const end = Math.min(document.documentElement.clientWidth, stage ? stage.right : Infinity) - 8;
    const left = Math.max(start, Math.min(rect.left, end - rect.width));
    options.style.transform = `translateX(${left - rect.left}px)`;
  }
  for (const menu of exportMenus) {
    listen(menu, 'keydown', event => {
      if (event.key !== 'Escape' || !menu.open) return;
      event.preventDefault(); event.stopPropagation(); menu.open = false;
      menu.querySelector('summary').focus();
    });
    listen(menu, 'toggle', () => {
      if (menu.open) {
        for (const other of exportMenus) if (other !== menu) other.open = false;
        showCampaignAudience(activeCampaign());
        fitExportMenu(menu);
      }
    });
  }
  listen(document.defaultView, 'resize', () => exportMenus.forEach(fitExportMenu));
  listen(document, 'click', event => {
    for (const menu of exportMenus) {
      if (!menu.open || menu.contains(event.target)) continue;
      // saveBlob clicks a temporary download link on the body. Inspecting the
      // handout should leave the invitation choices open for the GM.
      if (menu.id === 'campaign-invitation' && !event.isTrusted && event.target.matches?.('a[download]')) continue;
      menu.open = false;
    }
  });
  listen(el.select, 'change', async () => {
    try {
      // A select cannot carry a spinner; the desk it is about to refill dims.
      await campaignCommand({ action: 'activate', campaign_id: el.select.value },
        { busy: { region: el.editor } });
      if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
    } catch (error) { setCampaignStatus(error.message, true); }
  });
  listen(el.create, 'click', () => createCampaignProfile());
  listen(document.getElementById('campaign-template-save'), 'click', saveCampaignTemplate);
  listen(document.getElementById('campaign-templates'), 'click', campaignTemplateAction);
  listen(el.empty, 'click', campaignStarterAction);
  listen(el.emptyAction, 'click', () => {
    if (!state.activeWorldId) {
      switchTab('archive');
      return;
    }
    if (!activeCampaign()) {
      createCampaignProfile();
      return;
    }
    setCampaignDesk(true);
    document.querySelector('.campaign-author-tools')?.scrollIntoView({
      behavior: 'smooth', block: 'start',
    });
    el.mapViews?.closest('details')?.setAttribute('open', '');
  });
  listen(el.save, 'click', saveCampaignProfile);
  listen(el.snapshotCapture, 'click', async () => {
    const campaign = activeCampaign();
    if (!campaign) return;
    try {
      const result = await campaignCommand({
        action: 'capture_snapshot', campaign_id: campaign.id,
        label: el.snapshotLabel?.value || '',
      }, { busy: { control: el.snapshotCapture, working: t('Saving…') } });
      if (el.snapshotLabel) el.snapshotLabel.value = '';
      const dropped = Number(result.snapshot_report?.dropped_oldest || 0);
      setCampaignStatus(dropped
        ? t('Snapshot saved. The oldest {count} was dropped at the ceiling.', { count: dropped })
        : t('Snapshot saved.'));
    } catch (error) { setCampaignStatus(error.message, true); }
  });
  listen(el.snapshots, 'click', async event => {
    const button = event.target.closest('[data-snapshot-restore],'
      + '[data-snapshot-delete],[data-snapshot-diff]');
    if (!button) return;
    const campaign = activeCampaign();
    if (!campaign) return;
    try {
      if (button.dataset.snapshotDiff) {
        await trackWork(() => loadSnapshotDiff(button.dataset.snapshotDiff),
          { control: button, working: t('Comparing…') });
        return;
      }
      if (button.dataset.snapshotDelete) {
        if (!await requestConfirmation({
          title: t('Delete this discovery snapshot?'),
          description: t('The campaign itself is not changed.'),
          confirmLabel: t('Delete snapshot'),
        })) return;
        await campaignCommand({ action: 'delete_snapshot',
          campaign_id: campaign.id,
          snapshot_id: button.dataset.snapshotDelete }, { busy: { control: button } });
        setCampaignStatus(t('Snapshot deleted.'));
        return;
      }
      const result = await campaignCommand({ action: 'restore_snapshot',
        campaign_id: campaign.id,
        snapshot_id: button.dataset.snapshotRestore },
      { busy: { control: button, working: t('Restoring…') } });
      const report = result.snapshot_report || {};
      const newer = Number(report.records_newer_than_snapshot || 0);
      const restored = { name: report.label, revealed: report.revealed_features, count: newer };
      setCampaignStatus(!newer ? t("Restored '{name}'. {revealed} revealed.", restored)
        : newer === 1 ? t("Restored '{name}'. {revealed} revealed · 1 newer annotation left as they are.", restored)
        : t("Restored '{name}'. {revealed} revealed · {count} newer annotations left as they are.", restored));
    } catch (error) { setCampaignStatus(error.message, true); }
  });
  listen(el.remove, 'click', async () => {
    const campaign = activeCampaign();
    if (!campaign) return;
    if (!await requestConfirmation({
      title: t('Delete the “{name}” campaign profile?', { name: campaign.name }),
      description: t('The simulated world is not changed.'),
      confirmLabel: t('Delete campaign'),
    })) return;
    try {
      await campaignCommand({ action: 'delete', campaign_id: campaign.id },
        { busy: { control: el.remove, working: t('Deleting…') } });
      clearCampaignDraft(campaign);
    }
    catch (error) { setCampaignStatus(error.message, true); }
  });
  listen(el.playerMap, 'change', () => {
    renderCampaignMap();
    // The chosen layer is part of the presentation, so it is saved with it.
    if (state.campaignPlayerMode) savePlayerMode();
  });
  listen(el.present, 'click', () => setCampaignPlayerMode(true));
  listen(inviteNode('connection'), 'change', drawInvitation);
  listen(inviteNode('start'), 'click', beginInvitation);
  listen(inviteNode('revoke'), 'click', () => endInvitation());
  listen(inviteNode('copy'), 'click', copyInvitation);
  listen(document.getElementById?.('campaign-invitation'), 'toggle', drawInvitation);
  for (const id of ['campaign-invitation', 'campaign-player-exports']) {
    const menu = document.getElementById?.(id);
    listen(menu, 'toggle', () => alignCampaignMenu(menu));
  }
  listen(document.defaultView, 'pagehide', () => endInvitation(true));
  listen(el.handout, 'click', downloadPlayerHandout);
  listen(document.getElementById('campaign-invite-handout'), 'click', downloadPlayerHandout);
  listen(el.vault, 'click', downloadPlayerVault);
  listen(el.atlas, 'click', downloadPlayerAtlas);
  listen(el.tokenSheet, 'click', downloadTokenSheet);
  listen(el.treasureMap, 'click', openTreasureMap);
  listen(el.props, 'click', openPropsStudio);
  listen(el.characterReveals, 'click', toggleCharacterReveal);
  // Only an explicit exit clears the saved state. Anything else — a reload, a
  // crash, the desktop app restarting — must come back into player mode.
  listen(el.exitPresent, 'click', () => setCampaignPlayerMode(false));
  listen(document.getElementById('campaign-unavailable-exit'), 'click', () => setCampaignPlayerMode(false));
  listen(document, 'keydown', event => {
    if (event.key === 'Escape' && state.campaignPlayerMode) setCampaignPlayerMode(false);
  });
  listen(el.overlay, 'pointerdown', event => {
    if (state.campaignPlayerMode) return;
    const handle = event.target.closest('[data-campaign-track]');
    const campaign = activeCampaign();
    const track = campaign?.tracks?.find(row => row.id === handle?.dataset.campaignTrack);
    const index = Number(handle?.dataset.trackIndex);
    if (!track || !Number.isInteger(index) || !track.coordinates[index]) return;
    event.preventDefault();
    el.overlay.setPointerCapture?.(event.pointerId);
    state.campaignTrackDrag = { pointerId: event.pointerId, track, index };
  });
  listen(el.overlay, 'pointermove', event => {
    const drag = state.campaignTrackDrag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    drag.track.coordinates[drag.index] = campaignPointerCoordinate(event, el.overlay);
    renderCampaignMap();
  });
  const finishDrag = async event => {
    const drag = state.campaignTrackDrag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    state.campaignTrackDrag = null;
    try {
      setCampaignStatus(t('Saving the journey path…'));
      await campaignCommand({ action: 'save_track', campaign_id: activeCampaign().id, track: drag.track });
      if (state.campaignData) state.campaignData.worldId = state.activeWorldId;
      setCampaignStatus(t('Authored journey path updated.'));
    } catch (error) { setCampaignStatus(error.message, true); }
  };
  listen(el.overlay, 'pointerup', finishDrag);
  listen(el.overlay, 'pointercancel', finishDrag);
  // A folded "+N" opens its names; a second click, or one elsewhere, folds it.
  const openCluster = target => {
    const cluster = target?.closest?.('[data-campaign-cluster]');
    const next = cluster ? cluster.dataset.campaignCluster : null;
    campaignOpenCluster = next && next !== campaignOpenCluster ? next : null;
    renderCampaignMap();
    if (campaignOpenCluster) el.overlay.querySelector(`[data-campaign-cluster="${CSS.escape(campaignOpenCluster)}"]`)?.focus?.();
  };
  listen(el.overlay, 'click', event => {
    if (event.target.closest('[data-campaign-cluster]') || campaignOpenCluster) openCluster(event.target);
  });
  listen(el.overlay, 'keydown', event => {
    if ((event.key === 'Enter' || event.key === ' ') && event.target.closest?.('[data-campaign-cluster]')) {
      event.preventDefault();
      openCluster(event.target);
    }
  });
  // The names are a fixed size on screen: a resized map re-fits them.
  if (typeof ResizeObserver === 'function' && el.overlay) {
    let width = 0;
    new ResizeObserver(entries => {
      const next = Math.round(entries[0]?.contentRect?.width || 0);
      if (!next || Math.abs(next - width) < 24) return;
      width = next;
      renderCampaignMap();
    }).observe(el.overlay);
  }
  listen(el.regions, 'click', async event => {
    const open = event.target.closest('[data-campaign-open-region]');
    const remove = event.target.closest('[data-campaign-delete-region]');
    const campaign = activeCampaign();
    if (open) {
      const region = campaign?.regions?.find(row => row.id === open.dataset.campaignOpenRegion);
      if (!region) return;
      // Known regions are listed for the table to read, but opening one used
      // to drop out of the presentation and into the author World workspace —
      // handing the players the dashboard the mode exists to hide.
      if (state.campaignPlayerMode) return;
      setCampaignPlayerMode(false);
      switchTab('studio');
      await loadRegionAt(region.lat, region.lon, region.radius_km, region.title);
      const view = document.getElementById('region-view');
      if (view && [...view.options].some(option => option.value === region.view)) {
        view.value = region.view;
        document.getElementById('region-map-image').src = regionImageUrl(state.activeRegion);
      }
    }
    if (remove && campaign) {
      const region = campaign.regions?.find(row => row.id === remove.dataset.campaignDeleteRegion);
      if (!await requestConfirmation({
        eyebrow: t('Campaign'),
        title: region?.title ? t('Delete the known region “{name}”?', { name: region.title }) : t('Delete the known region?'),
        description: t('The players lose it from their table. The world is not changed.'),
        confirmLabel: t('Delete region'),
      })) return;
      await campaignCommand({ action: 'delete_region', campaign_id: campaign.id, region_id: remove.dataset.campaignDeleteRegion },
        { busy: { control: remove } });
    }
  });
  listen(el.tracks, 'change', async event => {
    const input = event.target.closest('[data-campaign-track-visible]');
    const campaign = activeCampaign();
    const track = campaign?.tracks?.find(row => row.id === input?.dataset.campaignTrackVisible);
    if (!track) return;
    await campaignCommand({ action: 'save_track', campaign_id: campaign.id,
      track: { ...track, player_visible: input.checked } },
    { busy: { region: input.closest('.campaign-link-row'), notice: false } });
  });
  listen(el.tracks, 'click', async event => {
    const campaign = activeCampaign();
    const download = event.target.closest('[data-campaign-download-weather]');
    if (download && campaign) {
      const track = campaign.tracks?.find(row => row.id === download.dataset.campaignDownloadWeather);
      if (track && downloadTrackWeather(track)) setCampaignStatus(t('Weather timeline for “{name}” downloaded.', { name: track.title }));
      return;
    }
    const plan = event.target.closest('[data-campaign-open-journey]');
    if (plan && campaign) {
      const journey = campaign.tracks?.find(row => row.id === plan.dataset.campaignOpenJourney)?.journey;
      if (journey) await context.openJourney?.(journey);
      return;
    }
    const arrive = event.target.closest('[data-campaign-arrive]');
    if (arrive && campaign) {
      await arriveOnTrack(campaign.tracks?.find(row => row.id === arrive.dataset.campaignArrive));
      return;
    }
    const remove = event.target.closest('[data-campaign-delete-track]');
    if (!remove || !campaign) return;
    const track = campaign.tracks?.find(row => row.id === remove.dataset.campaignDeleteTrack);
    if (!await requestConfirmation({
      eyebrow: t('Campaign'),
      title: track?.title ? t('Delete the journey “{name}”?', { name: track.title }) : t('Delete the journey?'),
      description: t('Its route leaves the campaign. The world is not changed.'),
      confirmLabel: t('Delete journey'),
    })) return;
    await campaignCommand({ action: 'delete_track', campaign_id: campaign.id, track_id: remove.dataset.campaignDeleteTrack },
      { busy: { control: remove } });
  });
  return controller;
}

// ==========================================================================

    function dispose() {
      endInvitation();
      ++campaignRequestVersion; ++campaignViewVersion;
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      state.campaignTrackDrag = null;
      initialized = false;
    }

    const controller = Object.freeze({
      init: setupCampaignStudio,
      render: renderCampaignStudio,
      dispose,
      elements: campaignElements,
      active: activeCampaign,
      load: loadCampaigns,
      command: campaignCommand,
      ensureActive: ensureActiveCampaign,
      renderLinks: renderCampaignLinks,
      setPlayerMode: setCampaignPlayerMode,
      restorePlayerMode,
      saveTravelRoute: saveTravelRouteToCampaign,
      saveActiveRegion: saveActiveRegionToCampaign,
      skippedRecordNote,
      draftKey: campaignDraftKey,
      draftFromControls: campaignDraftFromControls,
      saveDraft: saveCampaignDraft,
      restoreDraft: restoreCampaignDraft,
      clearDraft: clearCampaignDraft,
      featureIsVisible: campaignFeatureIsVisible,
      projectPresentation,
      presentationFrame: () => presentationFrame,
      pointerCoordinate: campaignPointerCoordinate,
      trackWeatherMarkup,
      downloadTrackWeather,
    });
    return controller;
  }

  return { create, trackWeatherFromRoute, weatherTimelineMarkdown, weatherRouteStatus,
    starterArtFrame, starterSheetFrame, startingFrame };
}));
