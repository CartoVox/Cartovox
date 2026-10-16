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

  const ARMY = [['infantry', 'Foot'], ['archers', 'Archers'], ['cavalry', 'Horse'], ['siege', 'Siege crews']];
  const FLEET = [['warships', 'Warships'], ['transports', 'Transports'], ['crew', 'Crew'], ['marines', 'Marines']];
  const QUALITY = [['raw', 'Raw levies'], ['regular', 'Regulars'], ['veteran', 'Veterans'], ['elite', 'Elite']];
  const ROLES = [['attack', 'Attacks'], ['defend', 'Defends']];
  const MAX_SIDES = 4, MAX_CONTINGENTS = 12;
  const count = value => Math.round(Number(value) || 0).toLocaleString('en');
  const percent = value => `${(Number(value || 0) * 100).toFixed(1)}%`;
  const clone = value => JSON.parse(JSON.stringify(value));

  function blankSetup(day = 0) {
    return {sides: [{id: 'side_1', name: '', role: 'attack', contingents: []},
      {id: 'side_2', name: '', role: 'defend', contingents: []}],
    place: null, day, options: {ford: false, fortification: 'none', ambush: '', night: false, weather: 'auto'}};
  }

  /* What the players are told: shown battles' summaries, nothing else. */
  function playerBattles(current) {
    return (current?.battles || []).filter(row => row.player_visible)
      .map(row => ({id: row.id, title: row.title, summary: row.player_summary}));
  }

  /* A force's units in words: "2,637: foot 1,560 · archers 567 · horse 425". */
  function unitWords(units, kind) {
    const rows = (kind === 'fleet' ? FLEET : ARMY).filter(([key]) => Number(units?.[key]) > 0);
    if (kind === 'fleet') {
      const ships = Number(units?.warships || 0) + Number(units?.transports || 0);
      return `${count(ships)} ship${ships === 1 ? '' : 's'}: ` + rows.map(([key, label]) => `${label.toLowerCase()} ${count(units[key])}`).join(' · ');
    }
    const heads = rows.reduce((sum, [key]) => sum + Number(units[key]), 0);
    return `${count(heads)}: ` + rows.map(([key, label]) => `${label.toLowerCase()} ${count(units[key])}`).join(' · ');
  }

  function options(rows, chosen) {
    return rows.map(([value, label]) => `<option value="${value}"${value === chosen ? ' selected' : ''}>${label}</option>`).join('');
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
      return `Read as ${row.quality.text}${row.quality.note ? ` · ${row.quality.note}` : ''}`;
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
        if (!saved) detail = 'No longer in the saved military lore.';
        else {
          const now = forceNow(saved);
          detail = unitWords(now.units, saved.kind);
          if (now.state) detail += ` · after ${now.state.battles.length} applied battle${now.state.battles.length === 1 ? '' : 's'}${now.state.routed ? ', routed' : ''}`;
          // Read from its type and its realm's Living History (world/force_quality.py);
          // the quality chosen beside it is what this battle fights with.
          quality = qualityWords(saved);
        }
      } else detail = `Quick ${item.kind === 'fleet' ? 'fleet' : 'force'} · ${unitWords(item.units, item.kind)}`;
      return `<li class="campaign-battle-force" data-force="${index}">
        <div class="campaign-battle-force-text"><strong>${escapeHtml(name)}</strong><small>${escapeHtml(detail)}</small>${quality ? `<small data-force-derived="${index}">${escapeHtml(quality)}</small>` : ''}</div>
        <select data-force-quality="${index}" aria-label="Quality of ${escapeHtml(name)}">${options(QUALITY, item.quality || 'regular')}</select>
        <button type="button" class="icon-btn" data-force-remove="${index}" data-ui-action="battle-remove-force"
                aria-label="Remove ${escapeHtml(name)}">×</button>
      </li>`;
    }

    function sideMarkup(side, index) {
      const used = new Set(setup.sides.flatMap(row => row.contingents.filter(item => item.source === 'saved').map(item => item.source_id)));
      const available = sources().map(row => {
        const now = forceNow(row);
        const label = `${row.name}${row.realm_name ? ` (${row.realm_name})` : ''} · ${unitWords(now.units, row.kind)}`;
        return `<option value="${escapeHtml(row.id)}"${used.has(row.id) ? ' disabled' : ''}>${escapeHtml(label)}</option>`;
      }).join('');
      const label = `Side ${index + 1}`;
      return `<section class="campaign-battle-side" data-side="${escapeHtml(side.id)}" aria-label="${label}">
        <div class="campaign-battle-side-head">
          <input data-side-name="${index}" maxlength="80" value="${escapeHtml(side.name)}" placeholder="${label}" aria-label="${label} name">
          <select data-side-role="${index}" aria-label="${label} stance">${options(ROLES, side.role)}</select>
          ${setup.sides.length > 2 ? `<button type="button" class="icon-btn" data-side-remove="${index}" data-ui-action="battle-remove-side" aria-label="Remove ${label}">×</button>` : ''}
        </div>
        <ul class="campaign-battle-forces">${side.contingents.map((item, at) => forceMarkup(side, item, `${index}:${at}`)).join('')
          || '<li class="campaign-battle-none">No forces yet.</li>'}</ul>
        <div class="campaign-battle-add">
          <select data-add-saved="${index}" aria-label="Add a saved regiment or fleet to ${label}">
            <option value="">${sources().length ? 'Add a saved regiment or fleet' : 'No saved regiments or fleets'}</option>${available}</select>
          <details class="campaign-battle-quick">
            <summary class="btn btn-ghost btn-sm" data-ui-action="battle-quick-force">Add a quick force</summary>
            <div class="campaign-battle-quick-body" data-quick="${index}">
              <label>Kind<select data-quick-kind><option value="army">Army</option><option value="fleet">Ships</option></select></label>
              ${ARMY.map(([key, word]) => `<label data-quick-for="army">${word}<input type="number" min="0" step="1" value="0" data-quick-unit="${key}"></label>`).join('')}
              ${FLEET.filter(([key]) => key !== 'crew').map(([key, word]) => `<label data-quick-for="fleet" hidden>${word}<input type="number" min="0" step="1" value="0" data-quick-unit="${key}"></label>`).join('')}
              <label>Quality<select data-quick-quality>${options(QUALITY, 'regular')}</select></label>
              <button type="button" class="btn btn-ghost btn-sm" data-quick-add="${index}" data-ui-action="battle-add-quick">Add to ${label}</button>
            </div>
          </details>
        </div>
      </section>`;
    }

    function renderSetup() {
      if (!mounted || !isOpen() || playerMode()) return;
      node('campaign-battle-sides').innerHTML = setup.sides.map(sideMarkup).join('');
      node('campaign-battle-add-side').disabled = setup.sides.length >= MAX_SIDES;
      const ambush = node('campaign-battle-ambush');
      ambush.innerHTML = `<option value="">No ambush</option>` + setup.sides.map((side, index) =>
        `<option value="${escapeHtml(side.id)}"${setup.options.ambush === side.id ? ' selected' : ''}>${escapeHtml(side.name || `Side ${index + 1}`)} lies in ambush</option>`).join('');
      node('campaign-battle-ford').checked = setup.options.ford;
      node('campaign-battle-night').checked = setup.options.night;
      node('campaign-battle-fortification').value = setup.options.fortification;
      node('campaign-battle-weather').value = setup.options.weather;
      node('campaign-battle-day').value = String((setup.day || 0) + 1);
      if (setup.place) {
        node('campaign-battle-lat').value = String(setup.place.lat);
        node('campaign-battle-lon').value = String(setup.place.lon);
      }
      const tokens = active()?.tokens || [];
      node('campaign-battle-token').innerHTML = `<option value="">${tokens.length ? 'Fight where a token stands' : 'No tokens on the map'}</option>`
        + tokens.map(token => `<option value="${escapeHtml(token.id)}">${escapeHtml(token.name)}</option>`).join('');
      renderReading();
    }

    function weatherWords(weather) {
      if (!weather) return '';
      if (weather.source === 'none') return weather.note || 'No weather year: clear weather is assumed.';
      if (weather.source === 'chosen') return `Weather chosen: ${weather.condition}.`;
      const parts = [`${weather.date ? `${weather.date}: ` : ''}${weather.condition}`,
        weather.temperature_c != null ? `${weather.temperature_c} °C` : '',
        weather.wind_ms != null ? `wind ${weather.wind_ms} m/s` : ''];
      if (weather.storms?.length) parts.push(`storm near: ${weather.storms.join(', ')}`);
      return `Weather from the weather year, ${parts.filter(Boolean).join(', ')}.`;
    }

    function renderReading() {
      const line = node('campaign-battle-place');
      if (!line) return;
      if (!setup.place) { line.textContent = 'Pick the place on the campaign map, choose a token, or type its latitude and longitude.'; return; }
      if (!reading) { line.textContent = 'Reading the ground…'; return; }
      const place = reading.place;
      const sea = place.at_sea ? ` Sea state: ${reading.weather?.sea_state || 'moderate'}. Only fleets fight here.` : '';
      line.textContent = `Here: ${place.label}.${sea} ${weatherWords(reading.weather)}`;
    }

    async function post(body) {
      const worldId = state.activeWorldId, current = active();
      const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/campaign-battle`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({campaign_id: current?.id, ...body}),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || 'The battle could not be fought.');
      if (state.activeWorldId !== worldId || active()?.id !== current?.id) throw new Error('The campaign changed while the battle was being read.');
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
      node('campaign-battle-lat').value = String(setup.place.lat);
      node('campaign-battle-lon').value = String(setup.place.lon);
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
      if (!setup.place) { status('Choose where the battle is fought first.', true); return; }
      const empty = setup.sides.findIndex(side => !side.contingents.length);
      if (empty >= 0) { status(`Give ${setup.sides[empty].name || `side ${empty + 1}`} at least one force.`, true); return; }
      const body = {setup: payload(), seed: newSeed()};
      try {
        const task = () => post(body);
        const battle = globalThis.AtlasHelpers?.trackWork
          ? await globalThis.AtlasHelpers.trackWork(task, {control, working: 'Fighting…'}) : await task();
        shown = {battle, setup: body.setup};
        status(`Fought with seed ${battle.seed}. Keep it in the log to apply its losses or show it to the players.`);
        render();
        node('campaign-battle-result')?.scrollIntoView?.({block: 'nearest'});
        node('campaign-battle-result-heading')?.focus?.();
      } catch (error) { status(error.message, true); }
    }

    /* A change to the battle log, named by the revision it was read at. */
    async function logCommand(body, done, control) {
      const current = active();
      if (!current || playerMode()) return null;
      try {
        const result = await campaign.command({campaign_id: current.id, revision: current.battles_revision, ...body},
          control ? {busy: {control, working: 'Saving…'}} : {});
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
      const headline = result.outcome === 'victory' ? `${sideName(battle, result.winner)} held the field` : 'Neither side carried the day';
      const contingents = Object.fromEntries((battle.setup?.sides || []).flatMap(side => side.contingents.map(item => [item.id, item])));
      const lossRows = result.sides.map(row => {
        const forces = row.contingents.map(item => {
          const lost = Object.entries(item.lost || {}).map(([key, value]) => `${(ARMY.concat(FLEET).find(pair => pair[0] === key) || [key, key])[1].toLowerCase()} ${count(value)}`);
          return `<li>${escapeHtml(contingents[item.id]?.name || 'Force')}: ${escapeHtml(lost.join(' · ') || 'no losses')}</li>`;
        }).join('');
        const ships = row.start_ships ? ` and ${count(row.lost_ships)} of ${count(row.start_ships)} ships` : '';
        const fate = row.routed ? 'Broke and routed' : row.broken ? 'Broke' : result.winner === row.side ? 'Held the field' : 'Held';
        return `<tr><th scope="row">${escapeHtml(row.name)}<small>${row.role === 'defend' ? 'Defended' : 'Attacked'}</small></th>
          <td>${count(row.lost_people)} of ${count(row.start_people)}${ships}<small>${percent(row.lost_share)} of its strength${row.rout_loss ? `, ${percent(row.rout_loss)} of what was left in the rout` : ''}</small><ul>${forces}</ul></td>
          <td>${fate}</td></tr>`;
      }).join('');
      const modifiers = result.modifiers.map(row => {
        const who = row.sides?.length ? row.sides.map(id => sideName(battle, id)).join(', ') : 'Everyone';
        return `<li><strong>${escapeHtml(row.text)}</strong><small>${escapeHtml(who)}. ${escapeHtml(row.why)}</small></li>`;
      }).join('') || '<li>No modifiers: an even field on a clear day.</li>';
      const rounds = result.rounds.map(entry => `<li><strong>${result.naval ? 'Round' : 'Hour'} ${entry.round}</strong> ${entry.sides.map(row => {
        const test = row.test ? ` Tested its nerve: rolled ${row.test.dice.join(' + ')} = ${row.test.dice[0] + row.test.dice[1]} against ${row.test.target} (${row.test.why}): ${row.test.held ? 'held' : 'broke'}.` : '';
        return `${escapeHtml(sideName(battle, row.side))} lost ${percent(row.lost)} (${percent(row.lost_total)} in all).${escapeHtml(test)}`;
      }).join(' ')}</li>`).join('');
      const actions = kept
        ? `<label class="campaign-battle-share"><input type="checkbox" data-battle-share="${escapeHtml(battle.id)}" data-ui-action="battle-share"${battle.player_visible ? ' checked' : ''}> Players see this battle</label>
           ${battle.applied
             ? `<button type="button" class="btn btn-ghost btn-sm" data-battle-undo="${escapeHtml(battle.id)}" data-ui-action="battle-undo">Undo its losses</button>`
             : `<button type="button" class="btn btn-secondary btn-sm" data-battle-apply="${escapeHtml(battle.id)}" data-ui-action="battle-apply">Apply losses to the forces</button>
                <button type="button" class="btn btn-ghost btn-sm" data-battle-delete="${escapeHtml(battle.id)}" data-ui-action="battle-delete">Remove from the log</button>`}`
        : `<button type="button" class="btn btn-primary btn-sm" data-battle-keep data-ui-action="battle-keep">Keep in the log</button>
           <button type="button" class="btn btn-ghost btn-sm" data-battle-again data-ui-action="battle-fight-again">Fight again</button>`;
      return `<div class="campaign-battle-result-head">
          <span class="eyebrow">${escapeHtml(battle.title)}${battle.date_label ? ` · ${escapeHtml(battle.date_label)}` : ''}${kept ? (battle.applied ? ' · losses applied' : ' · kept') : ' · not kept'}</span>
          <h3 id="campaign-battle-result-heading" tabindex="-1">${escapeHtml(headline)}</h3>
        </div>
        <p class="campaign-battle-narrative">${escapeHtml(result.narrative)}</p>
        <table class="campaign-battle-losses"><caption>Losses</caption>
          <thead><tr><th scope="col">Side</th><th scope="col">Lost</th><th scope="col">Outcome</th></tr></thead>
          <tbody>${lossRows}</tbody></table>
        <section class="campaign-battle-why" aria-labelledby="campaign-battle-why-heading">
          <h4 id="campaign-battle-why-heading">Every modifier, and why</h4>
          <ul class="campaign-battle-modifiers">${modifiers}</ul>
          <p class="side-note">Ground: ${escapeHtml(battle.place?.label || '')}. ${escapeHtml(weatherWords(battle.weather))}</p>
        </section>
        <details class="campaign-battle-rounds"><summary data-ui-action="battle-rounds">${result.naval ? 'Round by round' : 'Hour by hour'}</summary><ol>${rounds}</ol></details>
        <p class="side-note">Seed ${escapeHtml(String(battle.seed))}: the same setup and seed always give this battle.</p>
        <div class="campaign-battle-result-actions">${actions}</div>`;
    }

    function logMarkup(current, author) {
      if (!author) {
        const rows = playerBattles(current);
        return rows.length ? rows.map(row => `<li class="campaign-battle-entry"><strong>${escapeHtml(row.title)}</strong><p>${escapeHtml(row.summary)}</p></li>`).join('')
          : '<li class="campaign-battle-none">No battles have been shared with the players.</li>';
      }
      const rows = current.battles || [];
      return rows.length ? rows.slice().reverse().map(row => {
        const outcome = row.result.outcome === 'victory' ? `${sideName(row, row.result.winner)} won` : 'Stalemate';
        const facts = [row.date_label, outcome, row.applied ? 'Losses applied' : 'Losses not applied', row.player_visible ? 'Shown to players' : 'GM only'];
        return `<li class="campaign-battle-entry${shown?.id === row.id ? ' is-shown' : ''}">
          <button type="button" class="btn btn-ghost btn-sm" data-battle-show="${escapeHtml(row.id)}" data-ui-action="battle-show">${escapeHtml(row.title)}</button>
          <small>${escapeHtml(facts.filter(Boolean).join(' · '))}</small></li>`;
      }).join('') : '<li class="campaign-battle-none">No battles kept yet. Fight one, then keep it in the log.</li>';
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
      node('campaign-battle-log-heading').textContent = author ? 'Battle log' : 'Battles';
      node('campaign-battle-log').innerHTML = logMarkup(current, author);
      const battle = author ? battleOnShow() : null;
      const host = node('campaign-battle-result');
      host.classList.toggle('hidden', !battle);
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
        status('Place chosen on the map.');
      };
      map.addEventListener('click', picking, true);
      const line = node('campaign-table-status') || node('campaign-status');
      if (line) line.textContent = 'Click the campaign map where the battle is fought. Escape cancels.';
    }

    function wire() {
      const panel = node('campaign-battle');
      node('campaign-battle-open').addEventListener('click', () => setOpen(!isOpen()));
      node('campaign-battle-close').addEventListener('click', () => setOpen(false));
      // The board takes the stage when it opens.
      node('campaign-board-open')?.addEventListener('click', () => { if (isOpen()) setOpen(false, {focus: false}); });
      doc.addEventListener('keydown', event => {
        if (event.key === 'Escape' && picking) { event.preventDefault(); cancelPick('Picking a place cancelled.'); }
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
        if (token) setPlace(token.lat, token.lon).then(() => status(`The battle is fought where ${token.name} stands.`));
      });
      for (const id of ['campaign-battle-lat', 'campaign-battle-lon']) {
        node(id).addEventListener('change', () => {
          const lat = Number(node('campaign-battle-lat').value), lon = Number(node('campaign-battle-lon').value);
          if (node('campaign-battle-lat').value === '' || node('campaign-battle-lon').value === '') return;
          if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90) { status('Latitude runs from -90 to 90.', true); return; }
          setPlace(lat, lon);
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
          if (ambush.options[index + 1]) ambush.options[index + 1].textContent = `${target.value.trim() || `Side ${index + 1}`} lies in ambush`;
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
          if (host.contingents.length >= MAX_CONTINGENTS) { status(`A side has at most ${MAX_CONTINGENTS} forces.`, true); return; }
          host.contingents.push({source: 'saved', source_id: row.id, quality: row.quality?.quality || 'regular'});
          if (!host.name) host.name = row.name;
          renderSetup();
          status(`${row.name} joins ${host.name}.`);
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
          status('Force removed from the battle.');
          return;
        }
        const drop = event.target.closest('[data-side-remove]');
        if (drop) {
          const gone = setup.sides.splice(Number(drop.dataset.sideRemove), 1)[0];
          if (setup.options.ambush === gone?.id) setup.options.ambush = '';
          renderSetup();
          status('Side removed.');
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
          if (!Object.values(units).some(Boolean)) { status('Give the quick force some troops or ships.', true); return; }
          if (host.contingents.length >= MAX_CONTINGENTS) { status(`A side has at most ${MAX_CONTINGENTS} forces.`, true); return; }
          const name = kind === 'fleet' ? 'Quick fleet' : 'Quick force';
          host.contingents.push({source: 'custom', name, kind, units, quality: body.querySelector('[data-quick-quality]').value});
          if (!host.name) host.name = `Side ${Number(quick.dataset.quickAdd) + 1}`;
          renderSetup();
          status(`${name} added to ${host.name}.`);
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
          share.checked ? 'Players see this battle now: its summary only, never the numbers or the dice.' : 'This battle is kept from the players.');
        render();
      });
      result.addEventListener('click', async event => {
        if (event.target.closest('[data-battle-again]')) { fight(event.target.closest('[data-battle-again]')); return; }
        const keep = event.target.closest('[data-battle-keep]');
        if (keep && shown?.battle) {
          const saved = await logCommand({action: 'record_battle', setup: shown.setup, seed: shown.battle.seed},
            'Kept in the battle log. Only you see it until you tick Players see this battle.', keep);
          if (saved?.battle_id) { shown = {id: saved.battle_id}; render(); node('campaign-battle-result-heading')?.focus?.(); }
          return;
        }
        const apply = event.target.closest('[data-battle-apply]');
        if (apply) {
          const battle = (active()?.battles || []).find(row => row.id === apply.dataset.battleApply);
          if (!battle) return;
          const saved = battle.setup.sides.flatMap(side => side.contingents.filter(item => item.source === 'saved'));
          const losses = battle.result.sides.map(row => `${row.name} loses ${count(row.lost_people)}${row.lost_ships ? ` and ${count(row.lost_ships)} ships` : ''}${row.routed ? ' and is routed' : ''}`).join('; ');
          const ok = await requestConfirmation({eyebrow: 'Battle simulator', title: 'Apply this battle’s losses?',
            description: `${losses}. ${saved.length ? `The ${saved.length === 1 ? 'saved force' : `${saved.length} saved forces`} in it fight on with what they have left in this campaign; the world’s military lore is not changed.` : 'Only quick forces fought, so nothing saved changes.'} You can undo this.`,
            confirmLabel: 'Apply losses'});
          if (!ok) return;
          await logCommand({action: 'apply_battle', battle_id: battle.id}, 'Losses applied. Undo them from this battle at any time.', apply);
          render();
          return;
        }
        const undo = event.target.closest('[data-battle-undo]');
        if (undo) {
          await logCommand({action: 'undo_battle', battle_id: undo.dataset.battleUndo}, 'Losses undone: the forces are as they were before this battle.', undo);
          render();
          return;
        }
        const remove = event.target.closest('[data-battle-delete]');
        if (remove) {
          const battle = (active()?.battles || []).find(row => row.id === remove.dataset.battleDelete);
          if (!battle || !await requestConfirmation({eyebrow: 'Battle simulator', title: `Remove “${battle.title}” from the log?`,
            description: 'It leaves the battle log. No force changes.', confirmLabel: 'Remove'})) return;
          if (await logCommand({action: 'delete_battle', battle_id: battle.id}, `${battle.title} removed from the log.`)) shown = null;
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
    return Object.freeze({mount, render, open: () => setOpen(true), close: () => setOpen(false)});
  }

  return {create, blankSetup, playerBattles, unitWords, ARMY, FLEET, QUALITY};
}));
