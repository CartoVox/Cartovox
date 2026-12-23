/* The battle simulator: a quick, plausible, explainable clash of saved forces.

   The game master sets a battle up -- two to four sides of saved regiments
   and fleets (with what they have left in this campaign) or quick forces, a
   place (picked on the campaign map, at a token, or typed), a campaign day
   and a few options -- and fights it. The server reads the ground and the
   day's weather and fights it in rounds (world/battle_sim.py); this shows
   the outcome, the losses, every modifier and why, and each round's break
   tests with their dice. "Fight again" asks for a new seed.

   A battle worth keeping goes in the campaign's battle log
   (world/campaign_battles.py). A kept battle's losses can be applied to the
   saved forces in this campaign, after a confirmation, and undone; it can be
   shown to the players, who then see its summary only. Every change to the
   log names the revision it was read at; when another window changed the log
   first the answer is 409, the log is read again and the change is not made.

   Like the campaign board it takes the map's place in the campaign stage
   while it is open, and gives the map back while a place is picked on it. */
(function attachAtlasCampaignBattle(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCampaignBattle = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function campaignBattleModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  const ARMY = [['infantry', 'Foot'], ['archers', 'Archers'], ['cavalry', 'Horse'], ['siege', 'Siege crews']];
  const FLEET = [['warships', 'Warships'], ['transports', 'Transports'], ['crew', 'Crew'], ['marines', 'Marines']];
  const QUALITY = [['raw', 'Raw levies'], ['regular', 'Regulars'], ['veteran', 'Veterans'], ['elite', 'Elite']];
  const ROLES = [['attack', 'Attacks'], ['defend', 'Defends']];
  const MAX_SIDES = 4, MAX_CONTINGENTS = 12;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function openDisc() {
    const disc = globalThis.AtlasContinentMaps?.instance?.disc?.() || null;
    return disc && Number(disc.globe_radius_km) > 0 ? disc : null;
  }
  function flatSheet() {
    return globalThis.AtlasMapGeometry?.flatSheet?.() || null;
  }
  function discKm(lat, lon) {
    const disc = openDisc(); if (!disc) return null;
    const plane = globalThis.AtlasContinentMaps?.discPlane;
    if (plane?.reading) {
      const at = plane.reading(disc, lat, lon);
      return { distance: at.distance_km, bearing: Math.round(at.bearing_deg) % 360 };
    }
    const back = disc.face === 'back';
    const arc = back ? 90 + Number(lat) : 90 - Number(lat);
    const rho = 2 * Number(disc.globe_radius_km) * Math.sin(arc * Math.PI / 360);
    const turn = Number(lon) * Math.PI / 180;
    const x = back ? -rho * Math.sin(turn) : rho * Math.sin(turn);
    const y = back ? -rho * Math.cos(turn) : -rho * Math.cos(turn);
    return { distance: Math.hypot(x, y), bearing: Math.round((Math.atan2(x, y) * 180 / Math.PI + 360) % 360) % 360 };
  }
  function discLatLon(distance, bearing) {
    const disc = openDisc(); if (!disc) return null;
    const turn = Number(bearing) * Math.PI / 180, far = Math.max(0, Number(distance));
    const x = far * Math.sin(turn), y = far * Math.cos(turn);
    const plane = globalThis.AtlasContinentMaps?.discPlane;
    if (plane?.inverse) return plane.inverse(disc, x, y);
    const back = disc.face === 'back', rho = Math.hypot(x, y);
    const arc = 2 * Math.asin(Math.min(1, rho / (2 * Number(disc.globe_radius_km))));
    return { lat: back ? arc * 180 / Math.PI - 90 : 90 - arc * 180 / Math.PI,
      lon: Math.atan2(back ? -x : x, back ? y : -y) * 180 / Math.PI };
  }
  function sheetKm(lat, lon) {
    return globalThis.AtlasMapGeometry?.sheetPointKm?.({ lat: Number(lat), lon: Number(lon) }, flatSheet()) || null;
  }
  function sheetLatLon(east, north) {
    const sheet = flatSheet(); if (!sheet) return null;
    return { lon: (Number(east) + sheet.width_km / 2) / sheet.width_km * 360 - 180,
      lat: Number(north) / (sheet.height_km / 2) * 90 };
  }
  // A unit's name inside a sentence ("foot 1,560"): its own message, since
  // only English writes it by lowering the label's first letter.
  const UNIT_WORDS = {infantry: 'foot', archers: 'archers', cavalry: 'horse', siege: 'siege crews',
    warships: 'warships', transports: 'transports', crew: 'crew', marines: 'marines'};
  const unitWord = key => (UNIT_WORDS[key] ? t(UNIT_WORDS[key]) : key);
  // Text the simulator wrote, in the reader's language from the message it
  // sent beside its English (world/ui_text.py).
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say(sidecar, english) ?? english;
  const conditionWord = value => ({clear: t('clear'), rain: t('rain'), storm: t('storm'), snow: t('snow'),
    fog: t('fog'), heat: t('heat')})[value] || value;
  const seaWord = value => ({calm: t('calm'), moderate: t('moderate'), rough: t('rough'), gale: t('gale')})[value] || value;
  // A count as the reader's language writes it (web/formatting.js); English keeps "2,000".
  const count = value => (globalThis.AtlasFormatting?.localeString
    ?? (number => number.toLocaleString('en')))(Math.round(Number(value) || 0), {}, 'en');
  const percent = value => `${decimalText((Number(value || 0) * 100).toFixed(1))}%`;
  const clone = value => JSON.parse(JSON.stringify(value));

  function blankSetup(day = 0) {
    return {sides: [{id: 'side_1', name: '', role: 'attack', contingents: []},
      {id: 'side_2', name: '', role: 'defend', contingents: []}],
    place: null, day, options: {ford: false, fortification: 'none', ambush: '', night: false, weather: 'auto'}};
  }

  /* What the players are told: shown battles' summaries, nothing else. */
  function playerBattles(current) {
    return (current?.battles || []).filter(row => row.player_visible)
      .map(row => ({id: row.id, title: say(row.i18n?.title, row.title),
        summary: say(row.i18n?.player_summary, row.player_summary)}));
  }

  /* A force's units in words: "2,637: foot 1,560 · archers 567 · horse 425". */
  function unitWords(units, kind) {
    const rows = (kind === 'fleet' ? FLEET : ARMY).filter(([key]) => Number(units?.[key]) > 0);
    if (kind === 'fleet') {
      const ships = Number(units?.warships || 0) + Number(units?.transports || 0);
      return `${ships === 1 ? t('1 ship') : t('{count} ships', {count: count(ships)})}: ` + rows.map(([key]) => `${unitWord(key)} ${count(units[key])}`).join(' · ');
    }
    const heads = rows.reduce((sum, [key]) => sum + Number(units[key]), 0);
    return `${count(heads)}: ` + rows.map(([key]) => `${unitWord(key)} ${count(units[key])}`).join(' · ');
  }

  function options(rows, chosen) {
    return rows.map(([value, label]) => `<option value="${value}"${value === chosen ? ' selected' : ''}>${t(label)}</option>`).join('');
  }

  function create({document: doc, state, campaign, escapeHtml, requestConfirmation, fetch: request}) {
    const node = id => doc.getElementById(id);
    let mounted = false, opener = null, picking = null, setup = blankSetup(), reading = null;
    // The battle on show: a preview just fought ({battle}) or a kept one ({id}).
    let shown = null, forWorld = null;
    const active = () => campaign.active();
    const playerMode = () => Boolean(state.campaignPlayerMode);
    const isOpen = () => Boolean(node('campaign-battle') && !node('campaign-battle').classList.contains('hidden'));
    const sources = () => state.campaignData?.worldId === state.activeWorldId
      ? (state.campaignData.military_sources || []).filter(row => row.source?.world_id === state.activeWorldId) : [];
    const source = id => sources().find(row => row.id === id);

    function status(text, isError = false) {
      const line = node('campaign-battle-status');
      if (!line) return;
      line.textContent = text || '';
      line.classList.toggle('is-error', Boolean(isError));
    }

    /* A saved force's quality as read, and why: "Veterans (fought in the Varn war, 1220–1224)". */
    function qualityWords(row) {
      if (!row.quality) return '';
      const said = row.quality.i18n || {};
      const read = t('Read as {quality}', {quality: say(said.text, row.quality.text)});
      return row.quality.note ? `${read} · ${say(said.note, row.quality.note)}` : read;
    }

    /* A saved force's units now: its saved record less every applied battle. */
    function forceNow(row) {
      const held = active()?.force_states?.[row.id];
      return {units: held?.left || row.source.snapshot.units, state: held};
    }

    function mount() {
      if (mounted) return;
      if (!node('campaign-battle') || !node('campaign-battle-open')) return;
      mounted = true;
      wire();
    }

    function setOpen(next, {focus = true} = {}) {
      const panel = node('campaign-battle');
      if (!panel) return;
      if (next && !isOpen()) {
        opener = doc.activeElement;
        // One of the board and the simulator has the stage at a time.
        if (node('campaign-board') && !node('campaign-board').classList.contains('hidden')) node('campaign-board-close')?.click();
      }
      panel.classList.toggle('hidden', !next);
      node('campaign-workspace')?.classList.toggle('campaign-battle-open', Boolean(next));
      node('campaign-battle-open')?.setAttribute('aria-expanded', String(Boolean(next)));
      if (!next) {
        if (focus) (opener?.isConnected ? opener : node('campaign-battle-open'))?.focus?.();
        opener = null;
        return;
      }
      if (forWorld !== `${state.activeWorldId}/${active()?.id}`) {
        forWorld = `${state.activeWorldId}/${active()?.id}`;
        setup = blankSetup(active()?.clock?.day || 0);
        reading = null; shown = null;
      }
      renderSetup();
      render();
      if (focus) node('campaign-battle-heading')?.focus?.();
    }

    // ---------------------------------------------------------------- setup

    function forceMarkup(side, item, index) {
      const saved = item.source === 'saved' ? source(item.source_id) : null;
      const name = saved ? saved.name : item.name;
      let detail = '', quality = '';
      if (item.source === 'saved') {
        if (!saved) detail = t('No longer in the saved military lore.');
        else {
          const now = forceNow(saved);
          detail = unitWords(now.units, saved.kind);
          const fought = now.state?.battles.length;
          if (now.state) detail += ` · ${fought === 1 ? t('after 1 applied battle') : t('after {count} applied battles', {count: fought})}${now.state.routed ? `, ${t('routed')}` : ''}`;
          // Read from its type and its realm's Living History (world/force_quality.py);
          // the quality chosen beside it is what this battle fights with.
          quality = qualityWords(saved);
        }
      } else detail = `${item.kind === 'fleet' ? t('Quick fleet') : t('Quick force')} · ${unitWords(item.units, item.kind)}`;
      return `<li class="campaign-battle-force" data-force="${index}">
        <div class="campaign-battle-force-text"><strong>${escapeHtml(name)}</strong><small>${escapeHtml(detail)}</small>${quality ? `<small data-force-derived="${index}">${escapeHtml(quality)}</small>` : ''}</div>
        <select data-force-quality="${index}" aria-label="${escapeHtml(t('Quality of {name}', {name}))}">${options(QUALITY, item.quality || 'regular')}</select>
        <button type="button" class="icon-btn" data-force-remove="${index}" data-ui-action="battle-remove-force"
                aria-label="${escapeHtml(t('Remove {name}', {name}))}">×</button>
      </li>`;
    }

    function sideMarkup(side, index) {
      const used = new Set(setup.sides.flatMap(row => row.contingents.filter(item => item.source === 'saved').map(item => item.source_id)));
      const available = sources().map(row => {
        const now = forceNow(row);
        const label = `${row.name}${row.realm_name ? ` (${row.realm_name})` : ''} · ${unitWords(now.units, row.kind)}`;
        return `<option value="${escapeHtml(row.id)}"${used.has(row.id) ? ' disabled' : ''}>${escapeHtml(label)}</option>`;
      }).join('');
      const number = index + 1, label = escapeHtml(t('Side {number}', {number}));
      return `<section class="campaign-battle-side" data-side="${escapeHtml(side.id)}" aria-label="${label}">
        <div class="campaign-battle-side-head">
          <input data-side-name="${index}" maxlength="80" value="${escapeHtml(side.name)}" placeholder="${label}" aria-label="${escapeHtml(t('Side {number} name', {number}))}">
          <select data-side-role="${index}" aria-label="${escapeHtml(t('Side {number} stance', {number}))}">${options(ROLES, side.role)}</select>
          ${setup.sides.length > 2 ? `<button type="button" class="icon-btn" data-side-remove="${index}" data-ui-action="battle-remove-side" aria-label="${escapeHtml(t('Remove side {number}', {number}))}">×</button>` : ''}
        </div>
        <ul class="campaign-battle-forces">${side.contingents.map((item, at) => forceMarkup(side, item, `${index}:${at}`)).join('')
          || `<li class="campaign-battle-none">${t('No forces yet.')}</li>`}</ul>
        <div class="campaign-battle-add">
          ${available ? `<select data-add-saved="${index}" aria-label="${escapeHtml(t('Add a saved regiment or fleet to side {number}', {number}))}">
            <option value="">${escapeHtml(t('Add a saved regiment or fleet'))}</option>${available}</select>`
            : `<p class="side-note">${escapeHtml(t('No saved regiments or fleets'))}</p>`}
          <details class="campaign-battle-quick">
            <summary class="btn btn-ghost btn-sm" data-ui-action="battle-quick-force" data-i18n="Add a quick force">Add a quick force</summary>
            <div class="campaign-battle-quick-body" data-quick="${index}">
              <label>${t('Kind')}<select data-quick-kind><option value="army" data-i18n="Army">Army</option><option value="fleet" data-i18n="Ships">Ships</option></select></label>
              ${ARMY.map(([key, word]) => `<label data-quick-for="army">${t(word)}<input type="number" min="0" step="1" value="0" data-quick-unit="${key}"></label>`).join('')}
              ${FLEET.filter(([key]) => key !== 'crew').map(([key, word]) => `<label data-quick-for="fleet" hidden>${t(word)}<input type="number" min="0" step="1" value="0" data-quick-unit="${key}"></label>`).join('')}
              <label>${t('Quality')}<select data-quick-quality>${options(QUALITY, 'regular')}</select></label>
              <button type="button" class="btn btn-ghost btn-sm" data-quick-add="${index}" data-ui-action="battle-add-quick">${escapeHtml(t('Add to side {number}', {number}))}</button>
            </div>
          </details>
        </div>
      </section>`;
    }

    function syncPlaceFields() {
      const disc = openDisc(), sheet = disc ? null : flatSheet();
      const lat = node('campaign-battle-lat'), lon = node('campaign-battle-lon');
      const latLabel = lat?.closest?.('label')?.querySelector?.('span');
      const lonLabel = lon?.closest?.('label')?.querySelector?.('span');
      const setLabel = (span, key) => {
        if (!span) return;
        span.dataset.i18n = key;
        span.textContent = t(key);
      };
      if (disc) {
        setLabel(latLabel, 'Distance from the hub in km');
        setLabel(lonLabel, 'Bearing (0–359°)');
        if (lat) { lat.min = '0'; lat.max = String(Number(disc.rim_km) || 90); }
        if (lon) { lon.min = '0'; lon.max = '359'; }
      } else if (sheet) {
        setLabel(latLabel, 'East (km)');
        setLabel(lonLabel, 'North (km)');
        if (lat) { lat.min = String(-sheet.width_km / 2); lat.max = String(sheet.width_km / 2); }
        if (lon) { lon.min = String(-sheet.height_km / 2); lon.max = String(sheet.height_km / 2); }
      } else {
        setLabel(latLabel, 'Latitude');
        setLabel(lonLabel, 'Longitude');
        if (lat) { lat.min = '-90'; lat.max = '90'; }
        if (lon) { lon.min = '-180'; lon.max = '180'; }
      }
    }

    function writePlaceInputs(place) {
      if (!place) return;
      const disc = openDisc(), sheet = disc ? null : flatSheet();
      if (disc) {
        const at = discKm(place.lat, place.lon);
        if (at) {
          node('campaign-battle-lat').value = String(Math.round(at.distance));
          node('campaign-battle-lon').value = String(at.bearing);
          return;
        }
      } else if (sheet) {
        const at = sheetKm(place.lat, place.lon);
        if (at) {
          node('campaign-battle-lat').value = String(Math.round(at.x));
          node('campaign-battle-lon').value = String(Math.round(at.y));
          return;
        }
      }
      node('campaign-battle-lat').value = String(place.lat);
      node('campaign-battle-lon').value = String(place.lon);
    }

    function readPlaceInputs() {
      const first = Number(node('campaign-battle-lat').value), second = Number(node('campaign-battle-lon').value);
      if (node('campaign-battle-lat').value === '' || node('campaign-battle-lon').value === '') return null;
      const disc = openDisc(), sheet = disc ? null : flatSheet();
      if (disc) {
        if (!Number.isFinite(first) || !Number.isFinite(second) || first < 0 || first > (Number(disc.rim_km) || 0) + 1e-6
            || second < 0 || second > 359) {
          status(t('Enter a distance from the hub and a bearing.'), true);
          return null;
        }
        return discLatLon(first, second);
      }
      if (sheet) {
        if (!Number.isFinite(first) || !Number.isFinite(second)
            || Math.abs(first) > sheet.width_km / 2 + 1e-6 || Math.abs(second) > sheet.height_km / 2 + 1e-6) {
          status(t('Enter kilometres east and north of the middle.'), true);
          return null;
        }
        return sheetLatLon(first, second);
      }
      if (!Number.isFinite(first) || !Number.isFinite(second) || Math.abs(first) > 90) {
        status(t('Latitude runs from -90 to 90.'), true);
        return null;
      }
      return { lat: first, lon: second };
    }

    function renderSetup() {
      if (!mounted || !isOpen() || playerMode()) return;
      node('campaign-battle-sides').innerHTML = setup.sides.map(sideMarkup).join('');
      node('campaign-battle-add-side').disabled = setup.sides.length >= MAX_SIDES;
      const ambush = node('campaign-battle-ambush');
      ambush.innerHTML = `<option value="" data-i18n="No ambush">No ambush</option>` + setup.sides.map((side, index) =>
        `<option value="${escapeHtml(side.id)}"${setup.options.ambush === side.id ? ' selected' : ''}>${escapeHtml(t('{side} lies in ambush', {side: side.name || t('Side {number}', {number: index + 1})}))}</option>`).join('');
      node('campaign-battle-ford').checked = setup.options.ford;
      node('campaign-battle-night').checked = setup.options.night;
      node('campaign-battle-fortification').value = setup.options.fortification;
      node('campaign-battle-weather').value = setup.options.weather;
      node('campaign-battle-day').value = String((setup.day || 0) + 1);
      syncPlaceFields();
      if (setup.place) writePlaceInputs(setup.place);
      const tokens = active()?.tokens || [];
      node('campaign-battle-token').innerHTML = `<option value="">${tokens.length ? t('Fight where a token stands') : t('No tokens on the map')}</option>`
        // A default name ("The party", "Token 2") in the reader's language (web/campaign-table.js).
        + tokens.map(token => `<option value="${escapeHtml(token.id)}">${escapeHtml(globalThis.AtlasCampaignTable?.shownName?.(token.name) ?? token.name)}</option>`).join('');
      renderReading();
    }

    function weatherWords(weather) {
      if (!weather) return '';
      if (weather.source === 'none') return say(weather.i18n?.note, weather.note) || t('No weather year: clear weather is assumed.');
      if (weather.source === 'chosen') return t('Weather chosen: {condition}.', {condition: conditionWord(weather.condition)});
      const parts = [`${weather.date ? `${weather.date}: ` : ''}${conditionWord(weather.condition)}`,
        weather.temperature_c != null ? Units.format('temperature-c', weather.temperature_c) : '',
        weather.wind_ms != null ? t('wind {speed} m/s', {speed: weather.wind_ms}) : ''];
      if (weather.storms?.length) parts.push(t('storm near: {places}', {places: weather.storms.join(', ')}));
      return t('Weather from the weather year, {details}.', {details: parts.filter(Boolean).join(', ')});
    }

    function renderReading() {
      const line = node('campaign-battle-place');
      if (!line) return;
      if (!setup.place) {
        line.textContent = openDisc()
          ? t('Pick the place on the campaign map, choose a token, or type its distance from the hub and bearing.')
          : flatSheet()
            ? t('Pick the place on the campaign map, choose a token, or type kilometres east and north of the middle.')
            : t('Pick the place on the campaign map, choose a token, or type its latitude and longitude.');
        return;
      }
      if (!reading) { line.textContent = t('Reading the ground…'); return; }
      const place = reading.place;
      const sea = place.at_sea ? ` ${t('Sea state: {state}. Only fleets fight here.', {state: seaWord(reading.weather?.sea_state || 'moderate')})}` : '';
      line.textContent = `${t('Here: {place}.', {place: say(place.i18n?.label, place.label)})}${sea} ${weatherWords(reading.weather)}`;
    }

    async function post(body) {
      const worldId = state.activeWorldId, current = active();
      const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/campaign-battle`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({campaign_id: current?.id, ...body}),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('The battle could not be fought.'));
      if (state.activeWorldId !== worldId || active()?.id !== current?.id) throw new Error(t('The campaign changed while the battle was being read.'));
      return result;
    }

    /* Read the ground and the day's weather, and suggest a ford or walls. */
    async function readPlace({suggest = true} = {}) {
      if (!setup.place) return;
      // The last reading stays in sight until this one is back, so the
      // controls under it do not jump while a click is on its way.
      const line = node('campaign-battle-place');
      line?.setAttribute('aria-busy', 'true');
      if (!reading) renderReading();
      const asked = JSON.stringify([setup.place, setup.day]);
      try {
        const result = await post({read: 'place', place: setup.place, day: setup.day});
        if (asked !== JSON.stringify([setup.place, setup.day])) return;
        reading = result;
        if (suggest) {
          setup.options.ford = Boolean(result.place.suggested?.ford);
          setup.options.fortification = result.place.suggested?.fortification || 'none';
          node('campaign-battle-ford').checked = setup.options.ford;
          node('campaign-battle-fortification').value = setup.options.fortification;
        }
        renderReading();
      } catch (error) {
        if (line) line.textContent = error.message;
      } finally {
        line?.removeAttribute('aria-busy');
      }
    }

    function setPlace(lat, lon) {
      const place = {lat: Number(Number(lat).toFixed(4)), lon: Number(Number(lon).toFixed(4))};
      if (setup.place && reading && place.lat === setup.place.lat && place.lon === setup.place.lon) return Promise.resolve();
      setup.place = place;
      writePlaceInputs(setup.place);
      return readPlace();
    }

    function payload() {
      return {
        day: setup.day,
        place: setup.place,
        options: clone(setup.options),
        sides: setup.sides.map(side => ({id: side.id, name: side.name, role: side.role,
          contingents: side.contingents.map(item => item.source === 'saved'
            ? {source: 'saved', source_id: item.source_id, quality: item.quality}
            : {source: 'custom', name: item.name, kind: item.kind, units: item.units, quality: item.quality})})),
      };
    }

    const newSeed = () => 1 + Math.floor(Math.random() * 2147483646);

    async function fight(control) {
      if (!setup.place) { status(t('Choose where the battle is fought first.'), true); return; }
      const empty = setup.sides.findIndex(side => !side.contingents.length);
      if (empty >= 0) {
        status(setup.sides[empty].name ? t('Give {side} at least one force.', {side: setup.sides[empty].name})
          : t('Give side {number} at least one force.', {number: empty + 1}), true);
        return;
      }
      const body = {setup: payload(), seed: newSeed()};
      try {
        const task = () => post(body);
        const battle = globalThis.AtlasHelpers?.trackWork
          ? await globalThis.AtlasHelpers.trackWork(task, {control, working: t('Fighting…')}) : await task();
        shown = {battle, setup: body.setup};
        status(t('Fought with seed {seed}. Keep it in the log to apply its losses or show it to the players.', {seed: battle.seed}));
        render();
        // The result opens at its head, who won, rather than its last line:
        // "nearest" brought a tall result in by its bottom edge.
        node('campaign-battle-result')?.scrollIntoView?.({block: 'start'});
        node('campaign-battle-result-heading')?.focus?.({preventScroll: true});
      } catch (error) { status(error.message, true); }
    }

    /* A change to the battle log, named by the revision it was read at. */
    async function logCommand(body, done, control) {
      const current = active();
      if (!current || playerMode()) return null;
      try {
        const result = await campaign.command({campaign_id: current.id, revision: current.battles_revision, ...body},
          control ? {busy: {control, working: t('Saving…')}} : {});
        if (done) status(done);
        return result;
      } catch (error) {
        if (error.status === 409 && error.conflict) {
          await campaign.load({force: true}).catch(() => {});
          status(error.message, true);
        } else status(error.message, true);
        return null;
      }
    }

    // --------------------------------------------------------------- result

    function battleOnShow() {
      if (!shown) return null;
      if (shown.battle) return shown.battle;
      return (active()?.battles || []).find(row => row.id === shown.id) || null;
    }

    function sideName(battle, id) {
      return battle.result.sides.find(row => row.side === id)?.name || id;
    }

    function resultMarkup(battle, kept) {
      const result = battle.result;
      const headline = result.outcome === 'victory' ? t('{side} held the field', {side: sideName(battle, result.winner)}) : t('Neither side carried the day');
      const contingents = Object.fromEntries((battle.setup?.sides || []).flatMap(side => side.contingents.map(item => [item.id, item])));
      const lossRows = result.sides.map(row => {
        const forces = row.contingents.map(item => {
          const lost = Object.entries(item.lost || {}).map(([key, value]) => `${unitWord(key)} ${count(value)}`);
          return `<li>${escapeHtml(contingents[item.id]?.name || t('Force'))}: ${escapeHtml(lost.join(' · ') || t('no losses'))}</li>`;
        }).join('');
        const people = t('{lost} of {start}', {lost: count(row.lost_people), start: count(row.start_people)});
        const ships = row.start_ships ? ` ${t('and {lost} of {start} ships', {lost: count(row.lost_ships), start: count(row.start_ships)})}` : '';
        const share = t('{share} of its strength', {share: percent(row.lost_share)})
          + (row.rout_loss ? `, ${t('{share} of what was left in the rout', {share: percent(row.rout_loss)})}` : '');
        const fate = row.routed ? t('Broke and routed') : row.broken ? t('Broke') : result.winner === row.side ? t('Held the field') : t('Held');
        return `<tr><th scope="row">${escapeHtml(row.name)}<small>${row.role === 'defend' ? t('Defended') : t('Attacked')}</small></th>
          <td>${escapeHtml(people + ships)}<small>${escapeHtml(share)}</small><ul>${forces}</ul></td>
          <td>${fate}</td></tr>`;
      }).join('');
      const modifiers = result.modifiers.map(row => {
        const who = row.sides?.length ? row.sides.map(id => sideName(battle, id)).join(', ') : t('Everyone');
        return `<li><strong>${escapeHtml(say(row.i18n?.text, row.text))}</strong><small>${escapeHtml(who)}. ${escapeHtml(say(row.i18n?.why, row.why))}</small></li>`;
      }).join('') || `<li>${t('No modifiers: an even field on a clear day.')}</li>`;
      const rounds = result.rounds.map(entry => `<li><strong>${escapeHtml(result.naval ? t('Round {number}', {number: entry.round}) : t('Hour {number}', {number: entry.round}))}</strong> ${entry.sides.map(row => {
        const roll = row.test && {dice: row.test.dice.join(' + '), total: row.test.dice[0] + row.test.dice[1], target: row.test.target, why: say(row.test.i18n?.why, row.test.why)};
        const test = !row.test ? '' : ` ${row.test.held ? t('Tested its nerve: rolled {dice} = {total} against {target} ({why}): held.', roll)
          : t('Tested its nerve: rolled {dice} = {total} against {target} ({why}): broke.', roll)}`;
        return escapeHtml(t('{side} lost {share} ({total} in all).', {side: sideName(battle, row.side), share: percent(row.lost), total: percent(row.lost_total)}) + test);
      }).join(' ')}</li>`).join('');
      const actions = kept
        ? `<label class="campaign-battle-share"><input type="checkbox" data-battle-share="${escapeHtml(battle.id)}" data-ui-action="battle-share"${battle.player_visible ? ' checked' : ''}> <span data-i18n="Players see this battle">Players see this battle</span></label>
           ${battle.applied
             ? `<button type="button" class="btn btn-ghost btn-sm" data-battle-undo="${escapeHtml(battle.id)}" data-ui-action="battle-undo" data-i18n="Undo its losses">Undo its losses</button>`
             : `<button type="button" class="btn btn-secondary btn-sm" data-battle-apply="${escapeHtml(battle.id)}" data-ui-action="battle-apply" data-i18n="Apply losses to the forces">Apply losses to the forces</button>
                <button type="button" class="btn btn-danger btn-sm action-apart" data-battle-delete="${escapeHtml(battle.id)}" data-ui-action="battle-delete" data-i18n="Remove from the log">Remove from the log</button>`}`
        : `<button type="button" class="btn btn-primary btn-sm" data-battle-keep data-ui-action="battle-keep" data-i18n="Keep in the log">Keep in the log</button>
           <button type="button" class="btn btn-ghost btn-sm" data-battle-again data-ui-action="battle-fight-again" data-i18n="Fight again">Fight again</button>`;
      return `<div class="campaign-battle-result-head">
          <span class="eyebrow">${escapeHtml(say(battle.i18n?.title, battle.title))}${battle.date_label ? ` · ${escapeHtml(battle.date_label)}` : ''}${` · ${kept ? (battle.applied ? t('losses applied') : t('kept')) : t('not kept')}`}</span>
          <h3 id="campaign-battle-result-heading" tabindex="-1">${escapeHtml(headline)}</h3>
        </div>
        <p class="campaign-battle-narrative">${escapeHtml(say(result.i18n?.narrative, result.narrative))}</p>
        <table class="campaign-battle-losses"><caption>${t('Losses')}</caption>
          <thead><tr><th scope="col">${t('Side')}</th><th scope="col">${t('Lost')}</th><th scope="col">${t('Outcome')}</th></tr></thead>
          <tbody>${lossRows}</tbody></table>
        <section class="campaign-battle-why" aria-labelledby="campaign-battle-why-heading">
          <h4 id="campaign-battle-why-heading" data-i18n="Every modifier, and why">Every modifier, and why</h4>
          <ul class="campaign-battle-modifiers">${modifiers}</ul>
          <p class="side-note">${escapeHtml(t('Ground: {place}.', {place: say(battle.place?.i18n?.label, battle.place?.label || '')}))} ${escapeHtml(weatherWords(battle.weather))}</p>
        </section>
        <details class="campaign-battle-rounds"><summary data-ui-action="battle-rounds">${result.naval ? t('Round by round') : t('Hour by hour')}</summary><ol>${rounds}</ol></details>
        <p class="side-note">${escapeHtml(t('Seed {seed}: the same setup and seed always give this battle.', {seed: battle.seed}))}</p>
        <div class="campaign-battle-result-actions">${actions}</div>`;
    }

    function logMarkup(current, author) {
      if (!author) {
        const rows = playerBattles(current);
        return rows.length ? rows.map(row => `<li class="campaign-battle-entry"><strong>${escapeHtml(row.title)}</strong><p>${escapeHtml(row.summary)}</p></li>`).join('')
          : `<li class="campaign-battle-none">${t('No battles have been shared with the players.')}</li>`;
      }
      const rows = current.battles || [];
      return rows.length ? rows.slice().reverse().map(row => {
        const outcome = row.result.outcome === 'victory' ? t('{side} won', {side: sideName(row, row.result.winner)}) : t('Stalemate');
        const facts = [row.date_label, outcome, row.applied ? t('Losses applied') : t('Losses not applied'), row.player_visible ? t('Shown to players') : t('GM only')];
        return `<li class="campaign-battle-entry${shown?.id === row.id ? ' is-shown' : ''}">
          <button type="button" class="btn btn-ghost btn-sm" data-battle-show="${escapeHtml(row.id)}" data-ui-action="battle-show">${escapeHtml(say(row.i18n?.title, row.title))}</button>
          <small>${escapeHtml(facts.filter(Boolean).join(' · '))}</small></li>`;
      }).join('') : `<li class="campaign-battle-none">${t('No battles kept yet. Fight one, then keep it in the log.')}</li>`;
    }

    function render() {
      if (!mounted) mount();
      if (!mounted) return;
      const current = active();
      const author = !playerMode();
      const openButton = node('campaign-battle-open');
      if (openButton) openButton.disabled = !current;
      if (!current && isOpen()) setOpen(false, {focus: false});
      if (!isOpen() || !current) return;
      node('campaign-battle-setup').hidden = !author;
      node('campaign-battle-hint').hidden = !author;
      node('campaign-battle-log-heading').textContent = author ? t('Battle log') : t('Battles');
      node('campaign-battle-log').innerHTML = logMarkup(current, author);
      const battle = author ? battleOnShow() : null;
      const host = node('campaign-battle-result');
      host.classList.toggle('hidden', !battle);
      host.parentElement?.classList.toggle('result-open', Boolean(battle));
      host.innerHTML = battle ? resultMarkup(battle, !shown?.battle) : '';
    }

    // --------------------------------------------------------------- wiring

    function side(index) { return setup.sides[Number(index)]; }

    function cancelPick(message) {
      if (!picking) return;
      node('campaign-map')?.removeEventListener('click', picking, true);
      picking = null;
      node('campaign-workspace')?.classList.remove('campaign-battle-picking');
      if (message) status(message);
      setOpen(true, {focus: false});
      node('campaign-battle-pick')?.focus?.();
    }

    function startPick() {
      const map = node('campaign-map');
      if (!map) return;
      setOpen(false, {focus: false});
      node('campaign-workspace')?.classList.add('campaign-battle-picking');
      picking = event => {
        const overlay = node('campaign-map-overlay');
        const rect = overlay?.getBoundingClientRect();
        if (!rect?.width || event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) return;
        event.preventDefault(); event.stopPropagation();
        const x = (event.clientX - rect.left) / rect.width * 1000, y = (event.clientY - rect.top) / rect.height * 500;
        const unproject = globalThis.AtlasCampaignTable?.unproject
          || ((px, py) => [px / 1000 * 360 - 180, 90 - py / 500 * 180]);
        const [lon, lat] = unproject(x, y);
        cancelPick('');
        setPlace(lat, lon);
        status(t('Place chosen on the map.'));
      };
      map.addEventListener('click', picking, true);
      const line = node('campaign-table-status') || node('campaign-status');
      if (line) line.textContent = t('Click the campaign map where the battle is fought. Escape cancels.');
    }

    function wire() {
      const panel = node('campaign-battle');
      node('campaign-battle-open').addEventListener('click', () => setOpen(!isOpen()));
      node('campaign-battle-close').addEventListener('click', () => setOpen(false));
      // The board takes the stage when it opens.
      node('campaign-board-open')?.addEventListener('click', () => { if (isOpen()) setOpen(false, {focus: false}); });
      doc.addEventListener('keydown', event => {
        if (event.key === 'Escape' && picking) { event.preventDefault(); cancelPick(t('Picking a place cancelled.')); }
      });
      panel.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || event.defaultPrevented) return;
        if (event.target.closest?.('details[open]')) { event.target.closest('details[open]').open = false; event.preventDefault(); return; }
        event.preventDefault();
        setOpen(false);
      });
      node('campaign-battle-add-side').addEventListener('click', () => {
        if (setup.sides.length >= MAX_SIDES) return;
        const used = new Set(setup.sides.map(row => row.id));
        let n = setup.sides.length + 1;
        while (used.has(`side_${n}`)) n += 1;
        setup.sides.push({id: `side_${n}`, name: '', role: 'attack', contingents: []});
        renderSetup();
        node('campaign-battle-sides').querySelector(`[data-side-name="${setup.sides.length - 1}"]`)?.focus();
      });
      node('campaign-battle-pick').addEventListener('click', startPick);
      node('campaign-battle-token').addEventListener('change', event => {
        const token = active()?.tokens?.find(row => row.id === event.target.value);
        if (token) setPlace(token.lat, token.lon).then(() => status(t('The battle is fought where {name} stands.', {name: token.name})));
      });
      for (const id of ['campaign-battle-lat', 'campaign-battle-lon']) {
        node(id).addEventListener('change', () => {
          const place = readPlaceInputs();
          if (!place) return;
          setPlace(place.lat, place.lon);
        });
      }
      node('campaign-battle-day').addEventListener('change', event => {
        const day = Math.round(Number(event.target.value));
        setup.day = Number.isFinite(day) ? Math.max(0, day - 1) : (active()?.clock?.day || 0);
        readPlace({suggest: false});
      });
      node('campaign-battle-ford').addEventListener('change', event => { setup.options.ford = event.target.checked; });
      node('campaign-battle-night').addEventListener('change', event => { setup.options.night = event.target.checked; });
      node('campaign-battle-fortification').addEventListener('change', event => { setup.options.fortification = event.target.value; });
      node('campaign-battle-weather').addEventListener('change', event => { setup.options.weather = event.target.value; });
      node('campaign-battle-ambush').addEventListener('change', event => { setup.options.ambush = event.target.value; });
      node('campaign-battle-fight').addEventListener('click', event => fight(event.currentTarget));

      const sidesHost = node('campaign-battle-sides');
      sidesHost.addEventListener('change', event => {
        const target = event.target;
        if (target.matches('[data-side-name]')) {
          side(target.dataset.sideName).name = target.value.trim();
          const ambush = node('campaign-battle-ambush'), index = Number(target.dataset.sideName);
          if (ambush.options[index + 1]) ambush.options[index + 1].textContent = t('{side} lies in ambush', {side: target.value.trim() || t('Side {number}', {number: index + 1})});
          return;
        }
        if (target.matches('[data-side-role]')) { side(target.dataset.sideRole).role = target.value; return; }
        if (target.matches('[data-force-quality]')) {
          const [s, c] = target.dataset.forceQuality.split(':').map(Number);
          setup.sides[s].contingents[c].quality = target.value;
          return;
        }
        if (target.matches('[data-add-saved]')) {
          const row = source(target.value), host = side(target.dataset.addSaved);
          if (!row || !host) return;
          if (host.contingents.length >= MAX_CONTINGENTS) { status(t('A side has at most {count} forces.', {count: MAX_CONTINGENTS}), true); return; }
          host.contingents.push({source: 'saved', source_id: row.id, quality: row.quality?.quality || 'regular'});
          if (!host.name) host.name = row.name;
          renderSetup();
          status(t('{force} joins {side}.', {force: row.name, side: host.name}));
          sidesHost.querySelector(`[data-add-saved="${target.dataset.addSaved}"]`)?.focus();
          return;
        }
        if (target.matches('[data-quick-kind]')) {
          const body = target.closest('[data-quick]');
          body.querySelectorAll('[data-quick-for]').forEach(label => { label.hidden = label.dataset.quickFor !== target.value; });
        }
      });
      sidesHost.addEventListener('click', event => {
        const remove = event.target.closest('[data-force-remove]');
        if (remove) {
          const [s, c] = remove.dataset.forceRemove.split(':').map(Number);
          setup.sides[s].contingents.splice(c, 1);
          renderSetup();
          status(t('Force removed from the battle.'));
          return;
        }
        const drop = event.target.closest('[data-side-remove]');
        if (drop) {
          const gone = setup.sides.splice(Number(drop.dataset.sideRemove), 1)[0];
          if (setup.options.ambush === gone?.id) setup.options.ambush = '';
          renderSetup();
          status(t('Side removed.'));
          return;
        }
        const quick = event.target.closest('[data-quick-add]');
        if (quick) {
          const body = quick.closest('[data-quick]'), host = side(quick.dataset.quickAdd);
          const kind = body.querySelector('[data-quick-kind]').value;
          const units = {};
          body.querySelectorAll(`[data-quick-for="${kind}"] [data-quick-unit]`).forEach(input => {
            units[input.dataset.quickUnit] = Math.max(0, Math.round(Number(input.value) || 0));
          });
          if (!Object.values(units).some(Boolean)) { status(t('Give the quick force some troops or ships.'), true); return; }
          if (host.contingents.length >= MAX_CONTINGENTS) { status(t('A side has at most {count} forces.', {count: MAX_CONTINGENTS}), true); return; }
          const name = kind === 'fleet' ? t('Quick fleet') : t('Quick force');
          host.contingents.push({source: 'custom', name, kind, units, quality: body.querySelector('[data-quick-quality]').value});
          if (!host.name) host.name = t('Side {number}', {number: Number(quick.dataset.quickAdd) + 1});
          renderSetup();
          status(t('{force} added to {side}.', {force: name, side: host.name}));
        }
      });

      node('campaign-battle-log').addEventListener('click', event => {
        const show = event.target.closest('[data-battle-show]');
        if (!show) return;
        shown = {id: show.dataset.battleShow};
        render();
        node('campaign-battle-result-heading')?.focus?.();
      });

      const result = node('campaign-battle-result');
      result.addEventListener('change', async event => {
        const share = event.target.closest('[data-battle-share]');
        if (!share) return;
        await logCommand({action: 'share_battle', battle_id: share.dataset.battleShare, shown: share.checked},
          share.checked ? t('Players see this battle now: its summary only, never the numbers or the dice.') : t('This battle is kept from the players.'));
        render();
      });
      result.addEventListener('click', async event => {
        if (event.target.closest('[data-battle-again]')) { fight(event.target.closest('[data-battle-again]')); return; }
        const keep = event.target.closest('[data-battle-keep]');
        if (keep && shown?.battle) {
          const saved = await logCommand({action: 'record_battle', setup: shown.setup, seed: shown.battle.seed},
            t('Kept in the battle log. Only you see it until you tick Players see this battle.'), keep);
          if (saved?.battle_id) { shown = {id: saved.battle_id}; render(); node('campaign-battle-result-heading')?.focus?.(); }
          return;
        }
        const apply = event.target.closest('[data-battle-apply]');
        if (apply) {
          const battle = (active()?.battles || []).find(row => row.id === apply.dataset.battleApply);
          if (!battle) return;
          const saved = battle.setup.sides.flatMap(side => side.contingents.filter(item => item.source === 'saved'));
          const losses = battle.result.sides.map(row => t('{side} loses {count}', {side: row.name, count: count(row.lost_people)})
            + (row.lost_ships ? ` ${t('and {count} ships', {count: count(row.lost_ships)})}` : '') + (row.routed ? ` ${t('and is routed')}` : '')).join('; ');
          const fight = !saved.length ? t('Only quick forces fought, so nothing saved changes.')
            : saved.length === 1 ? t('The saved force in it fights on with what it has left in this campaign; the world’s military lore is not changed.')
              : t('The {count} saved forces in it fight on with what they have left in this campaign; the world’s military lore is not changed.', {count: saved.length});
          const ok = await requestConfirmation({eyebrow: t('Battle simulator'), title: t('Apply this battle’s losses?'),
            description: `${losses}. ${fight} ${t('You can undo this.')}`,
            confirmLabel: t('Apply losses')});
          if (!ok) return;
          await logCommand({action: 'apply_battle', battle_id: battle.id}, t('Losses applied. Undo them from this battle at any time.'), apply);
          render();
          return;
        }
        const undo = event.target.closest('[data-battle-undo]');
        if (undo) {
          await logCommand({action: 'undo_battle', battle_id: undo.dataset.battleUndo}, t('Losses undone: the forces are as they were before this battle.'), undo);
          render();
          return;
        }
        const remove = event.target.closest('[data-battle-delete]');
        if (remove) {
          const battle = (active()?.battles || []).find(row => row.id === remove.dataset.battleDelete);
          if (!battle || !await requestConfirmation({eyebrow: t('Battle simulator'), title: t('Remove “{battle}” from the log?', {battle: say(battle.i18n?.title, battle.title)}),
            description: t('It leaves the battle log. No force changes.'), confirmLabel: t('Remove')})) return;
          if (await logCommand({action: 'delete_battle', battle_id: battle.id}, t('{battle} removed from the log.', {battle: say(battle.i18n?.title, battle.title)}))) shown = null;
          render();
        }
      });
    }

    // Every campaign render (a save, a load, player mode) redraws the log.
    doc.addEventListener('atlas:campaign-rendered', () => {
      if (isOpen() && forWorld !== `${state.activeWorldId}/${active()?.id}`) { setOpen(false, {focus: false}); }
      // What the saved forces have left may have changed; a field being
      // typed in keeps its text.
      if (!doc.activeElement?.closest?.('#campaign-battle-setup')) renderSetup();
      render();
    });
    // Text drawn here follows a change of interface language at once.
    doc.defaultView?.addEventListener('atlas:interface-language-changed', () => { renderSetup(); render(); });
    return Object.freeze({mount, render, open: () => setOpen(true), close: () => setOpen(false)});
  }

  return {create, blankSetup, playerBattles, unitWords, ARMY, FLEET, QUALITY};
}));
