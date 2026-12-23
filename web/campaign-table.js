/* The campaign table (F-1): what a game master keeps between and during
   sessions, beside the spoiler-safe player atlas.

   A clock in the world's own calendar that advances a day or a stretch at a
   time; numbered sessions with the game master's notes, each closed by a
   discovery snapshot; tokens for the party and its enemies that leave a
   trail one step a day as they are dragged; quests that remember when they
   opened and closed; and operation arrows for marches, raids and supply
   lines. Every record says whether the players see it, and player mode and
   the player handout honour that (world/campaign.py, world/player_handout.py).

   It draws on its own layer above the campaign map, so the map's own
   overlay (revealed places, journeys and their drag handles) is untouched. */
(function attachAtlasCampaignTable(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCampaignTable = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function campaignTableModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;

  // Option labels are catalog messages, said through t() as each list is
  // drawn. "Open" is a verb elsewhere in the catalog, so the quest status
  // names its own message and keeps the English label.
  const TOKEN_KINDS = [['party', 'Party'], ['army', 'Army'], ['fleet', 'Fleet'], ['unit', 'Unit'], ['marker', 'Marker']];
  // How a token travels, for the time a move on the table takes
  // (world/campaign.py TOKEN_PACES, labelled as world/travel_settings.py MODES).
  const TOKEN_PACES = [['foot', 'On foot'], ['horse', 'Horseback'], ['caravan', 'Caravan'], ['wagon', 'Ox wagon'],
    ['march', 'Marching column'], ['courier', 'Relay courier'], ['ship', 'Sailing ship'], ['riverboat', 'River boat'],
    ['griffon', 'Griffon'], ['dragon', 'Dragon'], ['airship', 'Airship'], ['', 'No travel time']];
  const QUEST_STATUSES = [['open', 'Open', 'Open (quest status)'], ['done', 'Done'], ['failed', 'Failed']];
  const OPERATION_KINDS = [['advance', 'Advance'], ['retreat', 'Retreat'], ['raid', 'Raid'], ['supply', 'Supply line']];
  const SVG = 'http://www.w3.org/2000/svg';
  // Interface text in the reader's language (web/interface-language.js),
  // and text the server wrote, from the message it sent beside its English.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say(sidecar, english) ?? english;
  /* The names the table gives a new token, arrow or territory are saved in
     English ("The party", "Token 2", "Operation 3", "Held by Varn"), as the
     author's to rename; they are shown in the reader's language. Any other
     name is the author's own and is shown as it is. */
  const shownName = name => {
    const text = String(name ?? '');
    if (text === 'The party') return t('The party');
    let match = /^Token (\d+)$/.exec(text);
    if (match) return t('Token {number}', {number: match[1]});
    match = /^Operation (\d+)$/.exec(text);
    if (match) return t('Operation {number}', {number: match[1]});
    match = /^Held by (.+)$/.exec(text);
    if (match) return t('Held by {name}', {name: match[1] === 'no one' ? t('no one') : match[1]});
    return text;
  };
  /* Where the token the day is read for stands. The party's own token
     says "the party" in the sentence, not "Where The party stands". */
  const whereStands = name => {
    const text = String(name ?? '');
    return !text || text === 'The party' ? t('Where the party stands')
      : t('Where {name} stands', {name: shownName(text)});
  };
  /* A saved force's quality as read (world/force_quality.py), in the reader's language. */
  const qualityText = quality => say(quality.i18n?.text, quality.text);
  const qualityNote = quality => say(quality.i18n?.note, quality.note);

  /* A pointer on the 1000 x 500 plate, back to a place: through the world's
     presentation projection when one is active, as the plate was drawn. */
  function unproject(x, y) {
    const projection = globalThis.AtlasMapProjection;
    if (projection?.isActive?.()) {
      const point = projection.activeFromFraction(x / 1000, y / 500);
      if (point) return [Number(point.lon.toFixed(4)), Number(point.lat.toFixed(4))];
    }
    return [Number((x / 1000 * 360 - 180).toFixed(4)), Number((90 - y / 500 * 180).toFixed(4))];
  }

  function options(rows, chosen) {
    const said = (label, key) => { const text = t(key || label); return text === key ? label : text; };
    return rows.map(([value, label, key]) => `<option value="${value}"${value === chosen ? ' selected' : ''} data-i18n-live>${said(label, key)}</option>`).join('');
  }

  function create({document: doc, state, annotations, campaign, escapeHtml, requestConfirmation, fetch: request,
                   openSpecies}) {
    const node = id => doc.getElementById(id);
    /* The overview's plate: a region world's region (web/campaign-region.js)
       or the whole world. Every mark and pointer of the table goes through it. */
    const regionPlate = () => globalThis.AtlasCampaignRegion?.plate?.(state) || null;
    const project = (lon, lat) =>
      (campaign.projectPresentation || regionPlate()?.project || annotations.projectWorld)(lon, lat);
    const marks = {
      pathMarkup: (coordinates, style) => annotations.pathMarkup(coordinates, style, project),
      pointMarkup: (lon, lat, style) => annotations.pointMarkup(lon, lat, style, project),
    };
    const toPlace = (x, y) => regionPlate()?.unproject(x, y) || unproject(x, y);
    let tool = null, draft = [], drag = null, mounted = false, militaryPick = null;
    const rolls = globalThis.AtlasRollTables?.create({document:doc, state, fetch:request, escapeHtml, requestConfirmation});
    const beasts = globalThis.AtlasBestiary?.create({document:doc, state, fetch:request, escapeHtml, openSpecies, requestConfirmation});
    // The world moving with the clock (web/living-world.js): news, markets, rumours.
    const living = globalThis.AtlasLivingWorld?.create({document: doc, state, fetch: request, escapeHtml, command,
      status: text => status(text)});

    function status(text) { const line = node('campaign-table-status'); if (line) line.textContent = text; }
    const active = () => campaign.active();
    const playerMode = () => Boolean(state.campaignPlayerMode);

    // ``busy`` names the button that asked, so it shows the work until the
    // answer is back (interaction-state.js track, through campaign.command).
    // The table's changes reach the server one at a time, in the order they
    // were made: two in flight can be answered the other way round. Pressing
    // Undo straight after typing a token's name saves the name as the field
    // loses focus, and that save's "Saved." could land over what Undo said.
    let queue = Promise.resolve();
    function command(body, done, busy = null) {
      const current = active();
      if (!current) return Promise.resolve(null);
      const send = async () => {
        try {
          const result = await campaign.command({campaign_id: current.id, ...body}, busy ? {busy} : {});
          if (done) status(done);
          return result;
        } catch (error) { status(error.message); return null; }
      };
      // ``send`` answers null rather than failing, so the queue never stalls.
      const sent = queue.then(send);
      queue = sent;
      globalThis.CartoVoxClose?.follow('campaign-table', 'Table in Campaign', queue);
      return sent;
    }

    function mount() {
      if (mounted) return;
      const editor = node('campaign-editor');
      const actions = editor?.querySelector('.campaign-editor-actions');
      const overlay = node('campaign-map-overlay');
      if (!editor || !actions || !overlay) return;
      mounted = true;
      const panel = doc.createElement('details');
      panel.dataset.focusPanel = 'table';
      panel.id = 'campaign-table-panel'; panel.className = 'campaign-disclosure'; panel.open = true;
      panel.innerHTML = `
        <summary data-i18n="At the table">At the table</summary>
        <div class="campaign-clock">
          <strong id="campaign-clock-label" aria-live="polite" data-i18n-live>${escapeHtml(t('Day 1'))}</strong>
          <div class="btn-row">
            <button type="button" data-tip="Move the campaign clock forward by one day." id="campaign-clock-next" class="btn btn-ghost btn-sm" data-i18n="Next day">Next day</button>
            <label class="campaign-clock-days"><span data-i18n="Days">Days</span>
              <input id="campaign-clock-days" type="number" min="1" max="3650" step="1" value="7"></label>
            <button type="button" data-tip="Advance the campaign clock by the number of days you entered." id="campaign-clock-advance" class="btn btn-ghost btn-sm" data-i18n="Advance">Advance</button>
            <button type="button" data-tip="Take back the last advance of the clock: its days, the rations and water they used, and the clocks the world moved. A token's move is undone on its own." id="campaign-clock-undo" class="btn btn-ghost btn-sm" disabled data-i18n="Undo advance">Undo advance</button>
          </div>
          <button type="button" id="campaign-session-start" class="btn btn-ghost btn-sm"
                  title="Snapshots what the party knows, then opens a new session" data-i18n="Start the next session" data-i18n-attrs="title">Start the next session</button>
          <button type="button" id="campaign-session-end" class="btn btn-ghost btn-sm" hidden aria-expanded="false" aria-controls="campaign-session-end-form"
                  title="Write what happened, the rewards and the hooks, then close the session" data-i18n="End session" data-i18n-attrs="title">End session</button>
          <form id="campaign-session-end-form" class="campaign-session-end" hidden>
            <strong id="campaign-session-end-title"></strong>
            <button type="button" id="campaign-session-draft" class="btn btn-ghost btn-sm"
                    title="Writes what the table recorded this session into What happened: the days, each token's journey, quests, secrets found, battles and the places the party learned of"
                    data-i18n="Draft from the table" data-i18n-attrs="title">Draft from the table</button>
            <label><span data-i18n="What happened">What happened</span>
              <textarea id="campaign-session-summary" rows="3" maxlength="4000"></textarea></label>
            <label><span data-i18n="Rewards">Rewards</span>
              <textarea id="campaign-session-rewards" rows="2" maxlength="1200" placeholder="Treasure, experience, favours owed" data-i18n-attrs="placeholder"></textarea></label>
            <label><span data-i18n="Next hooks">Next hooks</span>
              <textarea id="campaign-session-hooks" rows="2" maxlength="1200" placeholder="Threads the next session picks up" data-i18n-attrs="placeholder"></textarea></label>
            <div class="btn-row">
              <button type="submit" id="campaign-session-end-save" class="btn btn-primary btn-sm" data-i18n="End the session">End the session</button>
              <button type="button" id="campaign-session-end-cancel" class="btn btn-ghost btn-sm" data-i18n="Cancel">Cancel</button>
            </div>
          </form>
          <button type="button" id="campaign-session-plan" class="btn btn-ghost btn-sm" hidden
                  title="Puts the next session on the campaign board, with the hooks and the secrets still to find" data-i18n="Plan the next session" data-i18n-attrs="title">Plan the next session</button>
          <button type="button" id="campaign-session-sheet" class="btn btn-ghost btn-sm"
                  title="One page to run the session from: the date and weather, supplies, open clocks, the strong start and secrets, and rumours and encounters rolled for where the party stands"
                  data-i18n="Print the session sheet" data-i18n-attrs="title">Print the session sheet</button>
          <div class="campaign-table-line campaign-calendar-line">
            <label class="campaign-clock-days"><span data-i18n="Calendar">Calendar</span>
              <select id="campaign-calendar" aria-label="Calendar the clock is read in" data-i18n-attrs="aria-label">
                <option value="" data-i18n="The world’s own days">The world’s own days</option></select></label>
            <button type="button" data-tip="Edit the months and dates used to read the campaign clock." id="campaign-calendar-design" class="btn btn-ghost btn-sm" data-i18n="Design calendars">Design calendars</button>
          </div>
          <section id="campaign-today" class="campaign-today campaign-today-card" aria-live="polite"></section>
          <label class="campaign-table-line" data-i18n="Players see today’s weather"><input type="checkbox" id="campaign-weather-shown"> Players see today’s weather</label>
          <section id="campaign-living" class="campaign-today living-world" aria-live="polite"></section>
        </div>
        <details class="campaign-disclosure"><summary data-i18n="Sessions">Sessions</summary>
          <div id="campaign-sessions" class="campaign-table-list"></div>
          <section id="campaign-catchup" class="campaign-session-end" aria-labelledby="campaign-catchup-title" hidden>
            <div class="btn-row">
              <h3 id="campaign-catchup-title" tabindex="-1"></h3>
              <button type="button" id="campaign-catchup-close" class="btn btn-ghost btn-sm" data-panel-close
                aria-label="Close player catch-up" data-i18n-attrs="aria-label" data-i18n="Close">Close</button>
            </div>
            <label id="campaign-catchup-recipient" hidden>
              <span data-i18n="Player">Player</span>
              <select id="campaign-catchup-player"></select>
            </label>
            <p id="campaign-catchup-status" class="side-note" role="status"></p>
            <div id="campaign-catchup-preview"></div>
            <div class="btn-row">
              <button type="button" id="campaign-catchup-download" class="btn btn-primary btn-sm" disabled
                data-i18n="Download as Markdown">Download as Markdown</button>
            </div>
          </section>
        </details>
        <details class="campaign-disclosure" open><summary data-i18n="Tokens">Tokens</summary>
          <button type="button" id="campaign-token-add" class="btn btn-ghost btn-sm" aria-pressed="false"
                  data-tip="Drag it on the map; each day's move is kept as a trail" data-i18n="Place a token">Place a token</button>
          <details id="campaign-military-controls" class="campaign-disclosure"><summary data-i18n="Saved regiments &amp; fleets">Saved regiments & fleets</summary>
            <label data-i18n="Saved force">Saved force<select id="campaign-military-source" aria-label="Saved regiment or fleet" data-i18n-attrs="aria-label"></select></label>
            <p id="campaign-military-summary" class="campaign-source-note" role="status"></p>
            <div class="btn-row"><button type="button" id="campaign-military-station" class="btn btn-ghost btn-sm" data-i18n="Place at saved station">Place at saved station</button>
              <button type="button" id="campaign-military-map" class="btn btn-ghost btn-sm" aria-pressed="false" data-i18n="Choose position on map">Choose position on map</button>
              <button type="button" id="campaign-military-reload" class="btn btn-ghost btn-sm" data-i18n="Reload saved sources">Reload saved sources</button></div>
            <p class="campaign-source-note" data-i18n="Copies a saved force into this campaign, private until you share it. Moving or editing the token changes the campaign copy. The world&#x27;s military records stay as saved.">Copies a saved force into this campaign, private until you share it. Moving or editing the token changes the campaign copy. The world's military records stay as saved.</p>
          </details>
          <div id="campaign-tokens" class="campaign-table-list"></div></details>
        <details class="campaign-disclosure"><summary data-i18n="Quests">Quests</summary>
          <div class="campaign-snapshot-capture">
            <input id="campaign-quest-title" maxlength="160" placeholder="Find the ferryman" aria-label="New quest" data-i18n-attrs="placeholder aria-label">
            <button type="button" id="campaign-quest-add" class="btn btn-ghost btn-sm" data-i18n="Add quest">Add quest</button></div>
          <div id="campaign-quests" class="campaign-table-list"></div></details>
        <details class="campaign-disclosure"><summary data-i18n="Operation arrows">Operation arrows</summary>
          <button type="button" id="campaign-operation-draw" class="btn btn-ghost btn-sm" aria-pressed="false" data-i18n="Draw an arrow">Draw an arrow</button>
          <div id="campaign-operations" class="campaign-table-list"></div></details>
        <details class="campaign-disclosure"><summary data-i18n="Territory">Territory</summary>
          <div class="campaign-table-line">
            <select id="campaign-territory-realm" aria-label="Realm that holds it" data-i18n-attrs="aria-label"></select>
            <button type="button" id="campaign-territory-draw" class="btn btn-ghost btn-sm" aria-pressed="false"
                    data-tip="Held from today; the map shows borders on the clock's day" data-i18n="Draw a territory">Draw a territory</button>
          </div>
          <div id="campaign-territory" class="campaign-table-list"></div></details>
        <details class="campaign-disclosure"><summary data-i18n="Fog on the players&#x27; map">Fog on the players' map</summary>
          <label class="campaign-table-line" data-i18n="Fog of war on the players&#x27; map"><input type="checkbox" id="campaign-fog-enabled"> Fog of war on the players' map</label>
          <div class="btn-row">
            <button type="button" id="campaign-fog-reveal" class="btn btn-ghost btn-sm" aria-pressed="false" data-i18n="Reveal an area">Reveal an area</button>
            <button type="button" id="campaign-fog-cover" class="btn btn-ghost btn-sm" aria-pressed="false" data-i18n="Cover an area">Cover an area</button>
          </div>
          <div class="campaign-table-line">
            <select id="campaign-fog-token" aria-label="Token to reveal around" data-i18n-attrs="aria-label"></select>
            <label class="campaign-clock-days"><span>km</span>
              <input id="campaign-fog-radius" type="number" min="1" max="5000" step="0.001" value="200"></label>
            <button type="button" id="campaign-fog-around" class="btn btn-ghost btn-sm"
                    data-tip="A token that sees clears the fog as it moves" data-i18n="Reveal around it">Reveal around it</button>
          </div>
          <div class="btn-row">
            <button type="button" id="campaign-fog-undo" class="btn btn-ghost btn-sm" disabled data-i18n="Undo fog change">Undo fog change</button>
            <button type="button" id="campaign-fog-reveal-all" class="btn btn-ghost btn-sm" data-i18n="Reveal everything">Reveal everything</button>
            <button type="button" id="campaign-fog-cover-all" class="btn btn-ghost btn-sm" data-i18n="Cover everything">Cover everything</button>
          </div>
          <p id="campaign-fog-summary" class="side-note"></p></details>
        <p id="campaign-table-status" data-i18n-live class="side-note" role="status"></p>`;
      actions.before(panel);
      rolls?.mount(actions);
      beasts?.mount(actions);
      globalThis.AtlasWorkspaceFocus?.instance?.paint();
      // The fog lies on the map picture, under the places and journeys the
      // players are shown and under the table's tokens.
      const fogLayer = doc.createElementNS(SVG, 'svg');
      fogLayer.id = 'campaign-fog-layer';
      fogLayer.setAttribute('viewBox', '0 0 1000 500');
      fogLayer.setAttribute('preserveAspectRatio', 'none');
      fogLayer.setAttribute('aria-hidden', 'true');
      (node('campaign-map-tiles') || node('campaign-map-image') || overlay).after(fogLayer);
      const layer = doc.createElementNS(SVG, 'svg');
      layer.id = 'campaign-table-layer';
      layer.setAttribute('viewBox', '0 0 1000 500');
      layer.setAttribute('preserveAspectRatio', 'none');
      layer.setAttribute('role', 'img');
      layer.setAttribute('aria-label', t('Campaign tokens and operation arrows'));
      overlay.after(layer);
      // What a move on the map cost in time, over the map where the move was
      // made, with the clock's days for it one press away.
      const moveNote = doc.createElement('div');
      moveNote.id = 'campaign-move-note';
      moveNote.className = 'campaign-move-note';
      moveNote.hidden = true;
      moveNote.innerHTML = `<p id="campaign-move-text" role="status" data-i18n-live></p>
        <button type="button" id="campaign-move-advance" class="btn btn-primary btn-sm" data-i18n-live></button>
        <button type="button" id="campaign-move-dismiss" class="icon-btn" aria-label="${escapeHtml(t('Dismiss'))}" data-i18n-live>×</button>`;
      overlay.parentElement?.append(moveNote);
      wire(panel, layer);
      render();
    }

    const militarySources = () => state.campaignData?.worldId === state.activeWorldId ? (state.campaignData.military_sources || []).filter(row => row.source.world_id === state.activeWorldId) : [];
    const selectedMilitary = () => militarySources().find(row => row.id === node('campaign-military-source')?.value);
    const militaryNumbers = snapshot => Object.entries(snapshot?.units || {}).map(([key, count]) =>
      `${globalThis.AtlasFormatting?.number(count) || count} ${key.replaceAll('_', ' ')}`).join(' · ') || t('No recorded unit counts');
    function militaryBody(row) {
      return {action: 'place_military_token', source_id: row.id, source_hash: row.source.source_hash,
        source_world_id: row.source.world_id, source_world_created_at: row.source.world_created_at};
    }
    function renderMilitary() {
      const select = node('campaign-military-source');
      if (!select) return;
      const chosen = select.value, rows = militarySources();
      select.innerHTML = '<option value="" data-i18n="Choose a saved regiment or fleet">Choose a saved regiment or fleet</option>' + rows.map(row =>
        `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)} · ${row.kind === 'fleet' ? t('fleet') : t('regiment')}${row.realm_name ? ' · ' + escapeHtml(row.realm_name) : ''}</option>`).join('');
      if (rows.some(row => row.id === chosen)) select.value = chosen;
      node('campaign-military-controls').hidden = playerMode();
      syncMilitary();
    }
    function syncMilitary() {
      const row = selectedMilitary();
      const disabled = !active() || playerMode() || !row;
      node('campaign-military-station').disabled = disabled || !row?.position;
      node('campaign-military-map').disabled = disabled;
      node('campaign-military-reload').disabled = playerMode() || !state.activeWorldId;
      node('campaign-military-map').setAttribute('aria-pressed', String(tool === 'military'));
      node('campaign-military-summary').textContent = row
        ? `${row.station_name ? t('Saved station: {station}.', {station: row.station_name}) + ' ' : ''}${militaryNumbers(row.source.snapshot)}. ${row.quality ? t('Quality: {quality}.', {quality: qualityText(row.quality)}) + ' ' : ''}${row.position ? t('Station coordinates are saved.') : t('No station coordinates; choose a position on the map.')}`
        : state.campaignData?.military_sources_notice || t('No saved military sources are available.');
    }
    /* Rations and water: three days or fewer is running low, none is out
       (world/campaign.py LOW_SUPPLY_DAYS). */
    const LOW_SUPPLY_DAYS = 3;
    const supplyClass = days => (days === 0 ? ' is-empty' : days !== null && days !== undefined && days <= LOW_SUPPLY_DAYS ? ' is-low' : '');
    function supplyWarnings(current) {
      const out = [], low = [];
      for (const token of current?.tokens || []) {
        const counted = [token.supplies_days, token.water_days].filter(days => days !== null && days !== undefined);
        if (!counted.length) continue;
        if (Math.min(...counted) === 0) out.push(shownName(token.name));
        else if (Math.min(...counted) <= LOW_SUPPLY_DAYS) low.push(shownName(token.name));
      }
      return {out, low};
    }

    /* A fleet placed by hand (not a copied saved force) sails for the realm
       chosen here; at war, it blockades an enemy port near where it lies. */
    function fleetRealmMarkup(token) {
      if (token.kind !== 'fleet' || token.military_source) return '';
      return `<label class="campaign-table-line"><span>${escapeHtml(t('Sails for'))}</span>
          <select data-token-field="realm" aria-label="${escapeHtml(t('Realm {name} sails for', {name: shownName(token.name)}))}">${realmOptions(token.realm || '')}</select></label>
        <p class="side-note" data-keep-note>${escapeHtml(token.realm
          ? t('At war, it blockades any enemy port within 150 km of where it lies.')
          : t('Choose the realm it sails for: a fleet of no realm blockades no one.'))}</p>`;
    }

    function militaryMarkup(token) {
      if (token.military_source_error) return `<p class="cell-error">${escapeHtml(token.military_source_error)} ${escapeHtml(t('The campaign token is kept.'))}</p>`;
      const source = token.military_source;
      if (!source) return '';
      const row = source.snapshot;
      // What the force has left after the battles applied in this campaign
      // (world/campaign_battles.py force_states).
      const held = active()?.force_states?.[source.source_id];
      // Its quality, read from its type and its realm's Living History, never saved.
      const quality = militarySources().find(item => item.id === source.source_id)?.quality;
      return `<details class="campaign-token-source"><summary data-i18n="Copied saved force · GM only">Copied saved force · GM only</summary>
        <p>${escapeHtml(row.name)}${row.realm_name ? ' · ' + escapeHtml(row.realm_name) : ''}${row.station_name ? ' · ' + escapeHtml(row.station_name) : ''}</p>
        <p>${escapeHtml(militaryNumbers(row))}</p>
        ${quality ? `<p data-military-quality>${escapeHtml(t('Quality: {quality}', {quality: qualityText(quality)}))}${quality.note ? `<small>${escapeHtml(qualityNote(quality))}</small>` : ''}</p>` : ''}
        ${held ? `<p>${escapeHtml(t(held.battles.length === 1 ? 'Left after 1 applied battle (Battle simulator): {units}' : 'Left after {count} applied battles (Battle simulator): {units}',
          {count: held.battles.length, units: militaryNumbers({units: held.left})}))}${held.routed ? ` · ${escapeHtml(t('routed'))}` : ''}</p>` : ''}
        <p>${escapeHtml(token.military_source_status?.detail || t('Saved campaign copy; source availability has not been checked.'))}</p>
        <small>${escapeHtml(t('Source {source} · {world} · {revision}', {source: source.source_id, world: source.world_id,
          revision: source.captured_revision || t('no revision recorded')}))}</small>
        ${row.notes ? `<p>${escapeHtml(t('Source notes · GM only: {notes}', {notes: row.notes}))}</p>` : ''}
      </details>`;
    }

    function tokenMarkup(token, author) {
      const trail = author && token.trail?.length > 1
        ? marks.pathMarkup(token.trail.map(step => [step.lon, step.lat]), {
          line: 'campaign-token-trail', colourVar: annotations.COLOUR_VARIABLES.track, colour: token.colour})
        : '';
      const mark = marks.pointMarkup(token.lon, token.lat, {
        className: `campaign-token is-${token.kind}${token.player_visible ? '' : ' is-secret'}`,
        colourVar: annotations.COLOUR_VARIABLES.campaignPin, colour: token.colour, radius: 7, labelOffset: 11,
        label: shownName(token.name), title: author ? t('{name} — drag to move it today', {name: shownName(token.name)}) : shownName(token.name),
        attributes: author ? {'data-campaign-token': token.id} : {},
      });
      return trail + mark;
    }

    /* A marker is painted in the colours of where it is defined, not of the
       line that uses it, so each arrow colour has its own head. */
    const arrowId = colour => `campaign-arrow-${String(colour).replace(/[^0-9a-f]/gi, '')}`;
    function arrowDefs(operations) {
      const colours = [...new Set(operations.map(operation => operation.colour))];
      return `<defs>${colours.map(colour => `<marker id="${arrowId(colour)}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="4" markerHeight="4" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="${escapeHtml(colour)}"></path></marker>`).join('')}</defs>`;
    }

    function operationMarkup(operation) {
      return `<g class="campaign-operation is-${operation.kind}">`
        + marks.pathMarkup(operation.coordinates, {line: 'campaign-operation-line',
          colourVar: annotations.COLOUR_VARIABLES.track, colour: operation.colour, title: shownName(operation.title)})
          .replace(/<polyline class="campaign-operation-line"/g, `<polyline class="campaign-operation-line" marker-end="url(#${arrowId(operation.colour)})"`)
        + '</g>';
    }

    const realms = () => state.campaignData?.realms || [];
    const realmOf = key => realms().find(row => row.key === key);
    function realmOptions(chosen) {
      return [['', t('No one (unclaimed)')], ...realms().map(row => [row.key, row.name])]
        .map(([key, name]) => `<option value="${escapeHtml(key)}"${key === chosen ? ' selected' : ''}>${escapeHtml(name)}</option>`).join('');
    }
    const inForce = (current, row) => row.from_day <= current.clock.day && (row.until_day === null || current.clock.day < row.until_day);

    function territoryMarkup(change) {
      const colour = realmOf(change.realm)?.colour || '#8a8478';
      const fill = marks.pathMarkup(change.points, {line: 'campaign-territory-area', closed: true,
        colourVar: annotations.COLOUR_VARIABLES.region, colour, title: `${shownName(change.title)} — ${realmOf(change.realm)?.name || t('no one')}`});
      const lon = change.points.reduce((sum, point) => sum + point[0], 0) / change.points.length;
      const lat = change.points.reduce((sum, point) => sum + point[1], 0) / change.points.length;
      const label = marks.pointMarkup(lon, lat, {className: 'campaign-territory-label', radius: 0, labelOffset: 0,
        label: shownName(change.title)});
      return `<g class="campaign-territory${change.player_visible ? '' : ' is-secret'}">${fill}${label}</g>`;
    }

    /* The places of the world inside an area: its towns and capitals. */
    function placesInside(points) {
      const fog = globalThis.AtlasCampaignFog;
      if (!fog) return [];
      return (state.loreMapData?.features || [])
        .filter(feature => ['capitals', 'settlements', 'ports'].includes(feature.category))
        .filter(feature => fog.reaches({kind: 'area', points}, feature.lon, feature.lat))
        .map(feature => feature.name);
    }

    function renderFog(current) {
      const layer = node('campaign-fog-layer');
      if (!layer) return;
      const fog = globalThis.AtlasCampaignFog;
      // A region is tens of kilometres across, not thousands: reveal a few
      // kilometres round a token there unless another reach was chosen.
      const reach = node('campaign-fog-radius');
      if (regionPlate() && reach?.value === reach?.defaultValue && reach.defaultValue === '200') reach.value = '5';
      const frame = campaign.presentationFrame?.();
      layer.setAttribute('viewBox', frame
        ? `${frame.x} ${frame.y} ${frame.width} ${frame.height}` : '0 0 1000 500');
      layer.innerHTML = current && fog ? fog.svg(current.fog, regionPlate()?.projectAll || annotations.projectWorld, {
        radiusKm: fog.measureFor(state.activeWorldData?.summary, state.loreMapData?.planet),
        sheet: regionPlate()?.box || null,
        className: playerMode() ? 'campaign-fog' : 'campaign-fog is-author'}) : '';
    }

    function renderLayer(current) {
      const layer = node('campaign-table-layer');
      if (!layer) return;
      const author = !playerMode();
      layer.classList.toggle('is-armed', author && Boolean(tool));
      renderFog(current);
      if (!current) { layer.innerHTML = ''; return; }
      const shown = rows => (rows || []).filter(row => author || row.player_visible);
      const sketch = author && tool === 'operation' && draft.length
        ? marks.pathMarkup(draft, {line: 'campaign-operation-draft', colourVar: annotations.COLOUR_VARIABLES.track, colour: '#b3352b'})
          + draft.map(point => marks.pointMarkup(point[0], point[1], {className: 'campaign-operation-point', radius: 3.5})).join('')
        : '';
      const operations = shown(current.operations);
      const box = author && fogDrag?.to ? fogBox(fogDrag.fromXY, fogDrag.toXY) : '';
      const borders = shown(current.territory).filter(row => inForce(current, row));
      const drafting = author && tool === 'territory' && draft.length
        ? marks.pathMarkup(draft.length >= 3 ? [...draft, draft[0]] : draft, {line: 'campaign-operation-draft',
          colourVar: annotations.COLOUR_VARIABLES.track, colour: realmOf(node('campaign-territory-realm')?.value)?.colour || '#8a8478'})
          + draft.map(point => marks.pointMarkup(point[0], point[1], {className: 'campaign-operation-point', radius: 3.5})).join('')
        : '';
      layer.innerHTML = arrowDefs(operations) + borders.map(territoryMarkup).join('') + drafting
        + operations.map(operationMarkup).join('')
        + shown(current.tokens).map(token => tokenMarkup(token, author)).join('') + sketch + box;
    }

    /* When a quest opened and, once it is settled, how and when it closed. */
    function questDays(quest) {
      const values = {opened: quest.opened_day + 1, closed: quest.closed_day + 1};
      if (quest.closed_day === null) return t('Opened day {opened}', values);
      if (quest.status === 'done') return t('Opened day {opened}, done day {closed}', values);
      if (quest.status === 'failed') return t('Opened day {opened}, failed day {closed}', values);
      return `${t('Opened day {opened}', values)}, ${quest.status} day ${values.closed}`;
    }

    /* A session's preparation, the game master's alone: how it opens, and
       the secrets and clues the party may find, ticked as they are. The ones
       not found move on to the next session when it starts. Open for the
       session in play unless the game master folded it. */
    const prepFolded = new Map();
    /* The board card a secret is about (a person, a threat, a scene): the
       card lists its secrets, and the session sheet names it. */
    function secretCardMarkup(row, sessionId) {
      const cards = active()?.board?.cards || [];
      if (!cards.length) return '';
      return `<select class="campaign-secret-card" data-secret-card="${escapeHtml(row.id)}" data-secret-session="${sessionId}"
          aria-label="${escapeHtml(t('Board card the secret “{text}” is about', {text: row.text}))}">
        <option value="">${escapeHtml(t('No card'))}</option>${cards.map(card =>
          `<option value="${escapeHtml(card.id)}"${card.id === row.card_id ? ' selected' : ''}>${escapeHtml(card.title)}</option>`).join('')}</select>`;
    }

    function prepMarkup(session) {
      const id = escapeHtml(session.id);
      const secrets = session.secrets || [];
      const found = secrets.filter(row => row.found).length;
      const open = prepFolded.has(session.id) ? !prepFolded.get(session.id) : session.end_day === null;
      return `<details class="campaign-session-prep" data-session-prep="${id}"${open ? ' open' : ''}>
        <summary>${escapeHtml(secrets.length ? t('Prep · {found} of {count} secrets found', {found, count: secrets.length}) : t('Prep'))}</summary>
        <label class="campaign-session-start">${escapeHtml(t('Strong start'))}
          <textarea rows="2" maxlength="600" data-session-start="${id}" placeholder="${escapeHtml(t('How the session opens: something happens'))}">${escapeHtml(session.strong_start || '')}</textarea></label>
        <span class="campaign-session-label">${escapeHtml(t('Secrets and clues'))}</span>
        <ul class="campaign-secret-list">${secrets.map(row => `
          <li class="${row.found ? 'is-found' : ''}"><label><input type="checkbox" data-secret-found="${escapeHtml(row.id)}" data-secret-session="${id}"${row.found ? ' checked' : ''}> <span>${escapeHtml(row.text)}</span></label>
            ${secretCardMarkup(row, id)}
            <button type="button" class="icon-btn" data-secret-remove="${escapeHtml(row.id)}" data-secret-session="${id}" aria-label="${escapeHtml(t('Remove the secret “{text}”', {text: row.text}))}">×</button></li>`).join('')}</ul>
        ${secrets.length < 20 ? `<div class="campaign-snapshot-capture">
          <input maxlength="240" data-secret-new="${id}" placeholder="${escapeHtml(t('A secret or clue the party may find'))}" aria-label="${escapeHtml(t('New secret or clue'))}">
          <button type="button" class="btn btn-ghost btn-sm" data-secret-add="${id}">${escapeHtml(t('Add'))}</button></div>` : ''}
        <button type="button" class="btn btn-ghost btn-sm" data-session-download="${id}">${escapeHtml(session.end_day === null ? t('Download prep (Markdown)') : t('Download recap (Markdown)'))}</button>
      </details>`;
    }

    /* A session's prep as a page to print or keep beside the table: its
       strong start, its secrets ticked as found, the clocks that move when
       it ends, and the day's weather and festivals when it is the session
       in play. Game master's copy. */
    function prepDocument(current, session) {
      const title = session.title ? t('Session {number}: {title}', {number: session.number, title: session.title})
        : t('Session {number}', {number: session.number});
      const lines = [`# ${title}`, '', `*${current.name} · ${session.end_day === null
        ? t('from day {day}, in play', {day: session.start_day + 1})
        : t('days {first}–{last}', {first: session.start_day + 1, last: session.end_day + 1})}*`, ''];
      lines.push(`## ${t('Strong start')}`, '', session.strong_start || t('Not written yet.'), '');
      lines.push(`## ${t('Secrets and clues')}`, '');
      const cardTitle = id => (current.board?.cards || []).find(card => card.id === id)?.title;
      lines.push(...((session.secrets || []).length ? session.secrets.map(row => `- [${row.found ? 'x' : ' '}] ${row.text}`
        + (cardTitle(row.card_id) ? ` *(${t('about {name}', {name: cardTitle(row.card_id)})})*` : '')) : [t('None yet.')]), '');
      const clocks = (current.board?.cards || []).filter(card => card.clock);
      if (clocks.length) {
        lines.push(`## ${t('Progress clocks')}`, '');
        lines.push(...clocks.map(card => `- ${card.title}: ${card.clock.filled}/${card.clock.segments}${card.clock.session_end ? ` (${t('ticks at the end of each session')})` : ''}`), '');
      }
      if (session.end_day === null && today.data && today.key === todayKey(current)) {
        const data = today.data;
        lines.push(`## ${t('Today')}`, '', data.clock_label || current.clock_label || '');
        if (data.weather) lines.push('', `${whereStands(data.place?.name)}: ${weatherLine(data.weather)}.`);
        if (data.festivals?.length) lines.push('', t('Festival today: {names}', {names: data.festivals.join(', ')}));
        for (const row of data.festivals_ahead || []) lines.push(`- ${t('{name} in {count} days', {name: row.name, count: row.in_days})}`);
        lines.push('');
      }
      if (session.summary) lines.push(`## ${t('What happened')}`, '', session.summary, '');
      if (session.rewards) lines.push(`## ${t('Rewards')}`, '', session.rewards, '');
      if (session.hooks) lines.push(`## ${t('Next hooks')}`, '', session.hooks, '');
      if (session.notes) lines.push(`## ${t('Notes')}`, '', session.notes, '');
      return lines.join('\n').trimEnd() + '\n';
    }
    /* What End session wrote of a closed session, read in its log row. */
    function recapMarkup(session) {
      if (!session.summary && !session.rewards && !session.hooks) return '';
      return `<div class="campaign-session-recap">
        ${session.summary ? `<p>${escapeHtml(session.summary)}</p>` : ''}
        ${session.rewards ? `<p>${escapeHtml(t('Rewards: {text}', {text: session.rewards}))}</p>` : ''}
        ${session.hooks ? `<p>${escapeHtml(t('Next hooks: {text}', {text: session.hooks}))}</p>` : ''}
      </div>`;
    }
    let catchup = null;
    const catchupMatches = target => target && target === catchup && !playerMode()
      && target.world === state.activeWorldId && target.campaign === active()?.id;

    function closeCatchup(restoreFocus = false) {
      const target = catchup;
      catchup = null;
      node('campaign-catchup').hidden = true;
      node('campaign-catchup-preview').replaceChildren();
      if (restoreFocus && target) {
        doc.querySelector(`[data-session-catchup="${CSS.escape(target.session)}"]`)?.focus();
      }
    }

    const catchupDate = day => t('Day {day}', {day: day + 1});
    function catchupActivity(row) {
      switch (row.kind) {
        case 'roll': return t('Rolled dice at the table.');
        case 'move': return t('Moved your token.');
        case 'note': return t('Pinned a map note.');
        case 'journey': return t('You proposed a journey to {place}.', {place: row.place});
        case 'accepted': return t('Your journey to {place} was accepted.', {place: row.place});
        case 'declined': return t('Your journey to {place} was declined.', {place: row.place});
        default: return '';
      }
    }
    function catchupSections(report) {
      return [
        [t('Shared with the table'), report.events.map(row => [
          catchupDate(row.day), [row.title, ...row.places].join(' · '),
        ])],
        [t('Your table activity'), report.activity.map(row => [catchupDate(row.day), catchupActivity(row)])],
      ].filter(([, rows]) => rows.length);
    }
    const catchupTitle = report => t('Session {number} catch-up for {name}', {number: report.session, name: report.recipient});
    function paintCatchup(report) {
      const preview = node('campaign-catchup-preview');
      if (!report) { preview.replaceChildren(); return; }
      const sections = catchupSections(report);
      preview.innerHTML = `<h4>${escapeHtml(catchupTitle(report))}</h4>`
        + (sections.length ? sections.map(([label, rows]) => `<h5>${escapeHtml(label)}</h5><ul>${rows.map(([day, text]) => (
          `<li><span class="side-note">${escapeHtml(day)}</span> ${escapeHtml(text)}</li>`)).join('')}</ul>`).join('')
          : `<p class="side-note">${escapeHtml(t('No shared events or table activity for this player in this session.'))}</p>`);
    }
    function downloadCatchup(report) {
      // Treat author and player names as literal text in Markdown too.
      const literal = text => String(text).replace(/\s+/g, ' ').replace(/[\\`*_{}\[\]()#+.!|<>&~]/g, '\\$&');
      const lines = [`# ${literal(catchupTitle(report))}`, '',
        literal(t('days {first}–{last}', {first: report.start_day + 1, last: report.end_day + 1})), ''];
      const sections = catchupSections(report);
      for (const [label, rows] of sections) {
        lines.push(`## ${literal(label)}`, '', ...rows.map(([day, text]) => `- ${literal(day)} · ${literal(text)}`), '');
      }
      if (!sections.length) lines.push(literal(t('No shared events or table activity for this player in this session.')), '');
      const helpers = globalThis.AtlasHelpers;
      const Blob = doc.defaultView?.Blob || globalThis.Blob;
      helpers.saveBlob(new Blob([lines.join('\n')], {type: 'text/markdown'}),
        `${helpers.safeFilename(catchupTitle(report))}.md`, {document: doc});
    }

    async function readCatchup(target, player = '', downloading = false) {
      const sequence = ++target.sequence;
      const message = node('campaign-catchup-status');
      const download = node('campaign-catchup-download');
      const select = node('campaign-catchup-player');
      message.textContent = t('Preparing…');
      download.disabled = true;
      const query = new URLSearchParams({campaign: target.campaign, session: target.session, player});
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(target.world)}/campaigns/catchup?${query}`);
        const body = await response.json();
        if (!catchupMatches(target) || sequence !== target.sequence) return;
        if (!response.ok) throw Error(say(body.i18n?.error, body.error) || t('Could not prepare the player catch-up.'));
        if (!player) {
          const names = body.players;
          select.replaceChildren(new Option(t('Choose a player'), ''));
          for (const row of names) {
            const duplicates = names.some(other => other.key !== row.key && other.name === row.name);
            select.add(new Option(duplicates ? `${row.name} · ${row.key.slice(0, 8)}` : row.name, row.key));
          }
          node('campaign-catchup-recipient').hidden = !names.length;
          message.textContent = names.length ? '' : t('Invite a player to the campaign map to make a catch-up.');
          return;
        }
        message.textContent = '';
        if (downloading && JSON.stringify(body) === JSON.stringify(target.report)) {
          downloadCatchup(body);
          message.textContent = t('Player catch-up downloaded.');
        } else if (downloading) {
          message.textContent = t('The handout has changed. Review the preview before downloading.');
        }
        target.report = body;
        paintCatchup(body);
        download.disabled = false;
      } catch (error) {
        if (catchupMatches(target) && sequence === target.sequence) {
          message.textContent = error.message || t('Could not prepare the player catch-up.');
          target.report = null;
          paintCatchup(null);
        }
      }
    }

    function openCatchup(current, id) {
      const session = current.sessions.find(row => row.id === id && row.end_day !== null);
      if (!session || !state.activeWorldId) return;
      catchup = {world: state.activeWorldId, campaign: current.id, session: session.id, sequence: 0, report: null};
      const section = node('campaign-catchup');
      section.hidden = false;
      node('campaign-catchup-recipient').hidden = true;
      paintCatchup(null);
      const title = node('campaign-catchup-title');
      title.textContent = t('Player catch-up · Session {number}', {number: session.number});
      title.focus();
      readCatchup(catchup);
    }

    /* End session and Plan the next session follow the session in play:
       End while one is, Plan once the last one has ended. */
    function syncSessionButtons(current) {
      const sessions = current?.sessions || [];
      const playing = sessions.find(row => row.end_day === null);
      const end = node('campaign-session-end'), plan = node('campaign-session-plan'), form = node('campaign-session-end-form');
      if (!end || !plan || !form) return;
      end.hidden = playerMode() || !playing;
      plan.hidden = playerMode() || Boolean(playing) || !sessions.length;
      if (!playing && !form.hidden) closeEndForm();
    }
    function openEndForm(current) {
      const playing = current?.sessions?.find(row => row.end_day === null);
      if (!playing) return;
      const form = node('campaign-session-end-form');
      form.dataset.session = playing.id;
      node('campaign-session-end-title').textContent = t('End session {number}', {number: playing.number});
      node('campaign-session-summary').value = playing.summary || '';
      node('campaign-session-rewards').value = playing.rewards || '';
      node('campaign-session-hooks').value = playing.hooks || '';
      form.hidden = false;
      node('campaign-session-end').setAttribute('aria-expanded', 'true');
      node('campaign-session-summary').focus();
    }
    function closeEndForm() {
      node('campaign-session-end-form').hidden = true;
      node('campaign-session-end')?.setAttribute('aria-expanded', 'false');
    }
    async function saveSecrets(current, sessionId, change, message, focus = false) {
      const session = current.sessions.find(row => row.id === sessionId);
      if (!session) return;
      const done = await command({action: 'save_session', session: {...session, secrets: change(session.secrets || [])}}, message);
      if (!done || !focus) return;
      // Added with Enter, the field still has focus, and render() leaves the
      // lists alone while a field in the panel is being typed in: the secret
      // was saved but neither appeared nor left the field, so it read as
      // not taken, and a second Enter saved it twice. Its text is saved now.
      renderLists(active());
      doc.querySelector(`[data-secret-new="${CSS.escape(sessionId)}"]`)?.focus();
    }
    async function addSecret(current, sessionId) {
      const input = doc.querySelector(`[data-secret-new="${CSS.escape(sessionId)}"]`);
      const text = input?.value.trim();
      if (!text) { status(t('Write the secret or clue first.')); return; }
      await saveSecrets(current, sessionId, rows => [...rows, {text, found: false}], t('Secret added; only you see it.'), true);
    }

    function renderClock(current) {
      const caption = node('campaign-clock-label');
      if (!caption) return;
      caption.textContent = current
        ? say(current.i18n?.clock_label, current.clock_label || t('Day {day}', {day: (current.clock?.day || 0) + 1}))
        : t('No campaign');
    }

    doc.defaultView?.addEventListener('atlas:interface-language-changed', () => renderClock(active()));

    function renderLists(current) {
      if (!node('campaign-clock-label')) return;
      renderClock(current);
      const sessions = [...(current?.sessions || [])].reverse();
      node('campaign-sessions').innerHTML = sessions.length ? sessions.map(session => `
        <div class="campaign-table-row" data-session="${escapeHtml(session.id)}">
          <strong data-i18n-live>${escapeHtml(session.title ? t('Session {number}: {title}', {number: session.number, title: session.title}) : t('Session {number}', {number: session.number}))}</strong>
          <span class="side-note" data-i18n-live>${escapeHtml(session.end_day === null ? t('from day {day}, in play', {day: session.start_day + 1}) : t('days {first}–{last}', {first: session.start_day + 1, last: session.end_day + 1}))}</span>
          <textarea rows="3" maxlength="8000" data-session-notes="${escapeHtml(session.id)}" aria-label="${escapeHtml(t('Notes for session {number}', {number: session.number}))}" placeholder="What happened; only you see these notes" data-i18n-attrs="placeholder">${escapeHtml(session.notes || '')}</textarea>
          ${recapMarkup(session)}
          ${session.end_day !== null && !playerMode() ? `<div class="btn-row">
            <button type="button" class="btn btn-ghost btn-sm" data-session-catchup="${escapeHtml(session.id)}"
              aria-controls="campaign-catchup" data-i18n-live>${escapeHtml(t('Player catch-up'))}</button></div>` : ''}
          ${prepMarkup(session)}
        </div>`).join('') : '<p class="side-note" data-i18n="No sessions yet.">No sessions yet.</p>';
      syncSessionButtons(current);
      node('campaign-tokens').innerHTML = (current?.tokens || []).map(token => `
        <div class="campaign-table-row" data-token="${escapeHtml(token.id)}">
          <input maxlength="80" value="${escapeHtml(shownName(token.name))}" data-token-field="name" aria-label="Token name" data-i18n-attrs="aria-label">
          <div class="campaign-table-line">
            <select data-token-field="kind" aria-label="Kind of token" data-i18n-attrs="aria-label">${options(TOKEN_KINDS, token.kind)}</select>
            <select data-token-field="pace" aria-label="${escapeHtml(t('How {name} travels; a move on the map is timed at this pace', {name: shownName(token.name)}))}">${options(TOKEN_PACES, token.pace ?? 'foot')}</select>
            <input type="color" value="${escapeHtml(token.colour)}" data-token-field="colour" aria-label="Token colour" data-i18n-attrs="aria-label">
            <label class="campaign-clock-days"><span data-i18n="Sees">Sees</span><input type="number" min="0" max="2000" step="0.001" value="${Number(token.reveal_km || 0)}" data-token-field="reveal_km" aria-label="${escapeHtml(t('How far {name} sees, in km', {name: shownName(token.name)}))}"><span>km</span></label>
            <label class="campaign-clock-days${supplyClass(token.supplies_days)}"><span>${escapeHtml(t('Rations'))}</span><input type="number" min="0" max="10000" step="1" value="${token.supplies_days ?? ''}" placeholder="–" data-token-field="supplies_days" aria-label="${escapeHtml(t('Days of rations {name} carries; the clock uses one a day', {name: shownName(token.name)}))}"><span>${escapeHtml(t('days'))}</span></label>
            <label class="campaign-clock-days${supplyClass(token.water_days)}"><span>${escapeHtml(t('Water'))}</span><input type="number" min="0" max="10000" step="1" value="${token.water_days ?? ''}" placeholder="–" data-token-field="water_days" aria-label="${escapeHtml(t('Days of water {name} carries; the clock uses one a day', {name: shownName(token.name)}))}"><span>${escapeHtml(t('days'))}</span></label>
            <label data-i18n="Players see it"><input type="checkbox" data-token-field="player_visible"${token.player_visible ? ' checked' : ''}> Players see it</label>
          </div>
          <span class="side-note" data-i18n-live>${escapeHtml(token.trail.length > 1 ? t(token.trail.length === 2 ? '1 move since day {day}' : '{count} moves since day {day}', {count: token.trail.length - 1, day: token.trail[0].day + 1}) : t('placed on day {day}', {day: token.trail[0]?.day + 1 || 1}))}</span>
          ${militaryMarkup(token)}
          ${fleetRealmMarkup(token)}
          <div class="campaign-table-line">
            <button type="button" class="btn btn-ghost btn-sm" data-token-undo="${escapeHtml(token.id)}" ${token.trail.length > 1 ? '' : 'disabled'} data-i18n="Undo last recorded move">Undo last recorded move</button>
            <button type="button" class="btn btn-ghost btn-sm" data-i18n-live data-token-forage="${escapeHtml(token.id)}" title="${escapeHtml(t('Draws from the foraging roll table for the ground where it stands and adds the days of rations it finds; by a river or lake it fills its water too'))}">${escapeHtml(t('Forage'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-i18n-live data-token-restock="${escapeHtml(token.id)}" title="${escapeHtml(t('Buys a week of rations and water at the inns and markets of a town within 25 km'))}">${escapeHtml(t('Restock in town'))}</button>
          </div>
          <button type="button" class="btn btn-danger btn-sm action-apart" data-i18n-live data-token-delete="${escapeHtml(token.id)}">${escapeHtml(t('Remove {name}', {name: shownName(token.name)}))}</button>
        </div>`).join('') || '<p class="side-note" data-i18n="No tokens yet. Place one for the party or a force; each day&#x27;s move is kept as a trail.">No tokens yet. Place one for the party or a force; each day\'s move is kept as a trail.</p>';
      node('campaign-quests').innerHTML = (current?.quests || []).map(quest => `
        <div class="campaign-table-row" data-quest="${escapeHtml(quest.id)}">
          <input maxlength="160" value="${escapeHtml(quest.title)}" data-quest-field="title" aria-label="Quest" data-i18n-attrs="aria-label">
          <div class="campaign-table-line">
            <select data-quest-field="status" aria-label="Quest status" data-i18n-attrs="aria-label">${options(QUEST_STATUSES, quest.status)}</select>
            <label data-i18n="Players know of it"><input type="checkbox" data-quest-field="player_visible"${quest.player_visible ? ' checked' : ''}> Players know of it</label>
          </div>
          <input maxlength="600" value="${escapeHtml(quest.player_text || '')}" data-quest-field="player_text" aria-label="What the players are told" placeholder="What the players are told" data-i18n-attrs="aria-label placeholder">
          <textarea rows="2" maxlength="2000" data-quest-field="notes" aria-label="${escapeHtml(t('Your notes on {title}', {title: quest.title}))}" placeholder="Your notes" data-i18n-attrs="placeholder">${escapeHtml(quest.notes || '')}</textarea>
          <span class="side-note">${escapeHtml(questDays(quest))}</span>
          <button type="button" class="btn btn-danger btn-sm action-apart" data-i18n-live data-quest-delete="${escapeHtml(quest.id)}">${escapeHtml(t('Remove {name}', {name: quest.title}))}</button>
        </div>`).join('') || '<p class="side-note" data-i18n="No quests yet. Name one above; the players learn of it only when you tick it.">No quests yet. Name one above; the players learn of it only when you tick it.</p>';
      node('campaign-operations').innerHTML = (current?.operations || []).map(operation => `
        <div class="campaign-table-row" data-operation="${escapeHtml(operation.id)}">
          <input maxlength="120" value="${escapeHtml(shownName(operation.title))}" data-operation-field="title" aria-label="Operation" data-i18n-attrs="aria-label">
          <div class="campaign-table-line">
            <select data-operation-field="kind" aria-label="Kind of operation" data-i18n-attrs="aria-label">${options(OPERATION_KINDS, operation.kind)}</select>
            <label data-i18n="Players see it"><input type="checkbox" data-operation-field="player_visible"${operation.player_visible ? ' checked' : ''}> Players see it</label>
          </div>
          <span class="side-note">${escapeHtml(t('Day {day}', {day: operation.day + 1}))}</span>
          <button type="button" class="btn btn-danger btn-sm action-apart" data-i18n-live data-operation-delete="${escapeHtml(operation.id)}">${escapeHtml(t('Remove {name}', {name: shownName(operation.title)}))}</button>
        </div>`).join('') || '<p class="side-note" data-i18n="No operation arrows yet. Draw one to show a march or a fleet&#x27;s course.">No operation arrows yet. Draw one to show a march or a fleet\'s course.</p>';
      const realmPick = node('campaign-territory-realm'), realmChosen = realmPick.value;
      realmPick.innerHTML = realmOptions(realmChosen);
      node('campaign-territory').innerHTML = (current?.territory || []).map(change => {
        const places = placesInside(change.points);
        const days = {first: change.from_day + 1, last: change.until_day};
        const held = change.until_day === null
          ? (inForce(current, change) ? t('Held from day {first}, in force today.', days) : t('Held from day {first}.', days))
          : (inForce(current, change) ? t('Held days {first}–{last}, in force today.', days) : t('Held days {first}–{last}.', days));
        const inside = places.length > 8
          ? t('Inside: {places} and {count} more.', {places: places.slice(0, 8).join(', '), count: places.length - 8})
          : t('Inside: {places}.', {places: places.join(', ')});
        return `
        <div class="campaign-table-row" data-territory="${escapeHtml(change.id)}">
          <input maxlength="120" value="${escapeHtml(shownName(change.title))}" data-territory-field="title" aria-label="Territory" data-i18n-attrs="aria-label">
          <div class="campaign-table-line">
            <select data-territory-field="realm" aria-label="Held by" data-i18n-attrs="aria-label">${realmOptions(change.realm)}</select>
            <label data-i18n="Players know of it"><input type="checkbox" data-territory-field="player_visible"${change.player_visible ? ' checked' : ''}> Players know of it</label>
          </div>
          <span class="side-note">${escapeHtml(held)}${places.length ? ` ${escapeHtml(inside)}` : ''}</span>
          <div class="campaign-table-line">
            ${change.until_day === null ? `<button type="button" class="btn btn-ghost btn-sm" data-territory-end="${escapeHtml(change.id)}" data-i18n="It ends today">It ends today</button>` : ''}
            <button type="button" class="btn btn-danger btn-sm action-apart" data-territory-delete="${escapeHtml(change.id)}">${escapeHtml(t('Remove {name}', {name: shownName(change.title)}))}</button>
          </div>
        </div>`;
      }).join('') || '<p class="side-note" data-i18n="No territory changes yet. Draw an area a realm holds from today.">No territory changes yet. Draw an area a realm holds from today.</p>';
      const territoryButton = node('campaign-territory-draw');
      territoryButton.setAttribute('aria-pressed', String(tool === 'territory'));
      territoryButton.textContent = tool === 'territory'
        ? (draft.length >= 3 ? t('Finish the territory ({count} points)', {count: draft.length}) : t('Click the map around it')) : t('Draw a territory');
      const fog = current?.fog || {enabled: false, steps: []};
      node('campaign-fog-enabled').checked = Boolean(fog.enabled);
      node('campaign-fog-summary').textContent = fog.enabled
        ? (fog.steps.length === 1 ? t('Fog is on: 1 reveal and cover.') : t('Fog is on: {count} reveals and covers.', {count: fog.steps.length}))
        : t('Fog is off: players see the whole map.');
      const tokenPick = node('campaign-fog-token'), picked = tokenPick.value;
      tokenPick.innerHTML = (current?.tokens || []).map(token => `<option value="${escapeHtml(token.id)}">${escapeHtml(shownName(token.name))}</option>`).join('')
        || `<option value="">${escapeHtml(t('Place a token first'))}</option>`;
      if ((current?.tokens || []).some(token => token.id === picked)) tokenPick.value = picked;
      node('campaign-fog-reveal').setAttribute('aria-pressed', String(tool === 'fog-reveal'));
      node('campaign-fog-cover').setAttribute('aria-pressed', String(tool === 'fog-cover'));
      const tokenButton = node('campaign-token-add'), arrowButton = node('campaign-operation-draw');
      tokenButton.setAttribute('aria-pressed', String(tool === 'token'));
      arrowButton.setAttribute('aria-pressed', String(tool === 'operation'));
      arrowButton.textContent = tool === 'operation'
        ? (draft.length >= 2 ? t('Finish the arrow ({count} points)', {count: draft.length}) : t('Click the map to start the arrow')) : t('Draw an arrow');
      // Every control here waits for a campaign; it says so, not the stock
      // "required inputs" sentence.
      const states = globalThis.AtlasInteractionState;
      for (const control of node('campaign-table-panel').querySelectorAll('button, input, select, textarea')) {
        if (states?.setDisabled) states.setDisabled(control, !current, current ? '' : 'Open or create a campaign first.');
        else control.disabled = !current;
      }
      node('campaign-fog-undo').disabled = !current || !fogHistory.length;
      node('campaign-clock-undo').disabled = !current?.can_undo_advance || playerMode();
      renderMilitary();
      syncMoveUndo(current);
      renderCalendars(current);
      // Opening a world loads campaign pins for the map. Only the table
      // displays its weather and news, both of which simulate a whole world.
      // Entering Campaign renders the current profile again.
      if (node('tab-campaign')?.classList.contains('active')) {
        renderToday(current);
        living?.render(current);
      }
    }

    function syncMoveUndo(current) {
      node('campaign-tokens')?.querySelectorAll('[data-token-undo]').forEach(button => {
        const token = current?.tokens?.find(row => row.id === button.dataset.tokenUndo);
        button.disabled = !token || token.trail.length < 2;
      });
    }

    function render() {
      if (!mounted) mount();
      if (!mounted) return;
      rolls?.render();
      beasts?.render();
      const current = active();
      if (catchup && !catchupMatches(catchup)) closeCatchup();
      if (militaryPick && (militaryPick.world !== state.activeWorldId || militaryPick.campaign !== current?.id)) {
        militaryPick = null; if (tool === 'military') tool = null;
        status(t('Saved-force placement cancelled because the world or campaign changed. Choose a source again.'));
      }
      // A move's time is about this campaign's table, told to the game master.
      if (playerMode() || moveFor !== `${state.activeWorldId}/${current?.id || ''}`) hideMoveNote();
      renderLayer(current);
      syncMoveUndo(current);
      // A campaign render while notes are being typed would wipe them; the
      // lists catch up when the field is left (its change saves it).
      const editing = doc.activeElement?.closest?.('#campaign-table-panel')
        && /^(TEXTAREA|INPUT)$/.test(doc.activeElement.tagName) && doc.activeElement.type !== 'checkbox';
      if (!editing) renderLists(current);
    }

    function arm(name) {
      if (!active()) return;
      if (tool === 'operation' && name === 'operation' && draft.length >= 2) { finishOperation(); return; }
      if (tool === 'territory' && name === 'territory' && draft.length >= 3) { finishTerritory(); return; }
      tool = tool === name ? null : name;
      draft = [];
      // A new map tool moves on from the last move: its note folds away
      // rather than lie over the map the tool is about to be used on (it
      // covered the clicks of an arrow at the 960 x 640 minimum).
      if (tool) hideMoveNote();
      status(tool === 'token' ? t('Click the map where the token stands.')
        : tool === 'operation' ? t('Click along the way the force goes; Finish the arrow when it is drawn.')
        : tool === 'territory' ? t('Click around the area the realm holds; Finish the territory when it is drawn.')
        : tool === 'fog-reveal' ? t('Drag across the map to reveal an area to the players.')
        : tool === 'fog-cover' ? t('Drag across the map to cover an area again.') : '');
      render();
    }

    async function finishTerritory() {
      const points = draft, realm = node('campaign-territory-realm').value;
      tool = null; draft = [];
      if (points.length < 3) { render(); return; }
      // The saved title is the author's to rename, so it is written in English.
      const name = realmOf(realm)?.name || 'no one';
      await command({action: 'save_territory', territory: {title: `Held by ${name}`, realm, points}},
                    t('Territory drawn: held by {name} from {day}. Players do not know of it until you tick it.',
                      {name: realmOf(realm)?.name || t('no one'), day: active()?.clock_label || t('today')}));
      render();
    }

    async function finishOperation() {
      const points = draft;
      tool = null; draft = [];
      const count = (active()?.operations || []).length + 1;
      if (points.length < 2) { render(); return; }
      await command({action: 'save_operation', operation: {title: `Operation ${count}`, coordinates: points}},
                    t('Arrow drawn. Players do not see it until you tick it.'));
      render();
    }

    let fogDrag = null;
    const fogHistory = [];

    function plate(event, layer) {
      const rect = layer.getBoundingClientRect();
      return {x: Math.max(0, Math.min(1000, (event.clientX - rect.left) / rect.width * 1000)),
              y: Math.max(0, Math.min(500, (event.clientY - rect.top) / rect.height * 500))};
    }

    function fogBox(a, b) {
      const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y), w = Math.abs(a.x - b.x), h = Math.abs(a.y - b.y);
      return `<rect class="campaign-fog-box is-${tool === 'fog-cover' ? 'cover' : 'reveal'}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}"></rect>`;
    }

    /* The dragged box as a ring of places, along its edges, so it follows
       the box however the map is projected. */
    function fogRing(a, b) {
      const [left, right] = [Math.min(a.x, b.x), Math.max(a.x, b.x)], [top, bottom] = [Math.min(a.y, b.y), Math.max(a.y, b.y)];
      const corners = [[left, top], [right, top], [right, bottom], [left, bottom]], ring = [];
      corners.forEach(([x1, y1], index) => {
        const [x2, y2] = corners[(index + 1) % 4];
        for (let k = 0; k < 6; k++) ring.push(toPlace(x1 + (x2 - x1) * k / 6, y1 + (y2 - y1) * k / 6));
      });
      return ring;
    }

    async function fogChange(body, done, busy = null) {
      const before = active()?.fog?.steps || [];
      const result = await command(body, done, busy);
      if (result && body.action !== 'set_fog') { fogHistory.push(before); if (fogHistory.length > 30) fogHistory.shift(); }
      render();
      return result;
    }

    function pointer(event, layer) {
      const rect = layer.getBoundingClientRect();
      const x = Math.max(0, Math.min(1000, (event.clientX - rect.left) / rect.width * 1000));
      const y = Math.max(0, Math.min(500, (event.clientY - rect.top) / rect.height * 500));
      return toPlace(x, y);
    }

    const field = input => (input.type === 'checkbox' ? input.checked
      : ['supplies_days', 'water_days'].includes(input.dataset.tokenField) ? (input.value === '' ? null : Number(input.value)) : input.value);
    /* Today on the clock where the party stands (world/campaign_today.py). */
    const today = {key: '', data: null, pending: null};
    const calendars = {worldId: null, rows: [], pending: null};
    const weatherWord = word => (word ? t(word) : '');
    const temperature = value => Units.format('temperature-c', value, { digits: 0 });

    function todayKey(current) {
      const party = (current?.tokens || []).find(row => row.kind === 'party') || (current?.tokens || [])[0];
      return JSON.stringify([state.activeWorldId, current?.id, current?.clock?.day, current?.clock?.start_day_of_year,
        current?.calendar || '', party ? [party.lat, party.lon] : null]);
    }

    function weatherLine(weather) {
      return t('{sky}, {water}, {temperature}, {wind} from the {direction}', {
        sky: weatherWord(weather.sky), water: weatherWord(weather.water), temperature: temperature(weather.temperature_c),
        wind: weatherWord(weather.wind), direction: t(weather.wind_from)});
    }

    function todayMarkup(data, current) {
      const author = !playerMode();
      // A card of its own from the campaign's first day: its heading, the
      // day in the campaign's calendar, then the weather or how to get it.
      const parts = [`<h3 class="campaign-today-head">${escapeHtml(t('Today'))}<span>${escapeHtml((data.date?.text && say(data.date.i18n?.text, data.date.text)) || data.clock_label || '')}</span></h3>`];
      // Whoever is out of rations or water, or nearly, the game master sees first.
      const {out, low} = author ? supplyWarnings(current) : {out: [], low: []};
      if (out.length) parts.push(`<p class="campaign-today-warning">${escapeHtml(t('Out of rations or water: {names}.', {names: out.join(', ')}))}</p>`);
      if (low.length) parts.push(`<p class="campaign-today-warning">${escapeHtml(t('Running low: {names}.', {names: low.join(', ')}))}</p>`);
      if (data.festivals?.length) parts.push(`<p class="campaign-today-feast">${escapeHtml(t('Festival today: {names}', {names: data.festivals.join(', ')}))}</p>`);
      if (!data.weather) {
        if (author && data.note) parts.push(`<p class="side-note" data-keep-note>${escapeHtml(t(data.note))}</p>`);
        return parts.join('');
      }
      parts.push(`<p><strong>${escapeHtml(whereStands(data.place?.name))}:</strong> ${escapeHtml(weatherLine(data.weather))}</p>`);
      for (const storm of data.weather.storms || []) {
        parts.push(`<p class="campaign-today-warning">${escapeHtml(t('Storm warning: {name}, {distance} km away, winds of {speed} m/s.', {
          name: storm.name || t(storm.kind === 'frontal' ? 'a storm front' : storm.kind), distance: storm.distance_km, speed: storm.wind}))}</p>`);
      }
      if (!author) return parts.join('');
      const outlook = data.outlook || [];
      if (outlook.length) {
        const summary = data.outlook_summary;
        // A week at one temperature is said once, not "25 degrees twice".
        const low = temperature(summary.low_c), high = temperature(summary.high_c);
        const said = low === high
          ? t('The next {count} days: {temperature}, {wet} wet, {storms} stormy', {
            count: outlook.length, temperature: low, wet: summary.wet_days, storms: summary.storm_days})
          : t('The next {count} days: {low} to {high}, {wet} wet, {storms} stormy', {
            count: outlook.length, low, high, wet: summary.wet_days, storms: summary.storm_days});
        parts.push(`<details class="campaign-today-outlook"><summary>${escapeHtml(said)}</summary>
          <ol>${outlook.map(row => `<li><span>${escapeHtml(row.date || t('In {count} days', {count: row.in_days}))}</span>
            ${escapeHtml(weatherLine(row))}${row.storms?.length ? ` · ${escapeHtml(t('storm near'))}` : ''}</li>`).join('')}</ol></details>`);
      }
      if (data.festivals_ahead?.length) {
        parts.push(`<p class="side-note" data-keep-note>${escapeHtml(data.festivals_ahead.slice(0, 4).map(row =>
          t('{name} in {count} days', {name: row.name, count: row.in_days})).join(' · '))}</p>`);
      }
      parts.push(`<p class="side-note" data-keep-note>${escapeHtml(t('The saved year’s weather for this day at this place, and the seeded year’s storms: never a forecast.'))}</p>`);
      return parts.join('');
    }

    function renderToday(current) {
      const host = node('campaign-today');
      if (!host) return;
      const shown = node('campaign-weather-shown');
      if (shown) { shown.checked = Boolean(current?.clock?.weather_shown); shown.disabled = !current; shown.closest('label').hidden = playerMode(); }
      // The session sheet is the game master's: its secrets are not the players'.
      if (node('campaign-session-sheet')) node('campaign-session-sheet').hidden = playerMode() || !current;
      if (!current || !state.activeWorldId || (playerMode() && !current.clock?.weather_shown)) { host.innerHTML = ''; return; }
      const key = todayKey(current);
      if (today.key === key && today.data) { host.innerHTML = todayMarkup(today.data, current); return; }
      if (today.pending === key) return;
      today.pending = key;
      request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/campaigns/today?campaign_id=${encodeURIComponent(current.id)}&days=7`)
        .then(response => response.json().then(body => ({ok: response.ok, body})))
        .then(({ok, body}) => {
          if (today.pending !== key) return;
          today.pending = null;
          if (!ok) { host.textContent = body.error || ''; return; }
          Object.assign(today, {key, data: body});
          if (todayKey(active()) === key) host.innerHTML = todayMarkup(body, active());
        })
        .catch(() => { if (today.pending === key) today.pending = null; });
    }

    /* The calendars the clock may be read in, one per culture. */
    function renderCalendars(current) {
      const select = node('campaign-calendar');
      if (!select) return;
      select.closest('.campaign-calendar-line').hidden = playerMode();
      const fill = () => {
        const chosen = current?.calendar || '';
        select.innerHTML = `<option value="">${escapeHtml(t('The world’s own days'))}</option>` + calendars.rows.map(row =>
          `<option value="${escapeHtml(row.id)}"${row.id === chosen ? ' selected' : ''}>${escapeHtml(row.label)}</option>`).join('');
        select.value = chosen;
        select.disabled = !current;
      };
      fill();
      if (!select.closest('#tab-campaign')?.classList.contains('active')) return;
      if (calendars.worldId === state.activeWorldId || calendars.pending === state.activeWorldId || !state.activeWorldId) return;
      const worldId = calendars.pending = state.activeWorldId;
      // After the opening world's map picture (app-library.js worldMapShown).
      Promise.resolve(state.worldMapShown).then(() => request(`/api/worlds/${encodeURIComponent(worldId)}/calendars`))
        .then(response => response.json()).then(body => {
        if (calendars.pending !== worldId) return;
        const say = globalThis.AtlasInterfaceLanguage?.say;
        Object.assign(calendars, {worldId, pending: null, rows: (body.calendars || []).map(row => {
          const name = say ? say(row.i18n?.name, row.name) : row.name;
          return {id: row.id, label: row.culture_name ? `${row.culture_name} · ${name}` : name};
        })});
        if (state.activeWorldId === worldId) renderCalendars(active());
      }).catch(() => { calendars.pending = null; });
    }

    /* A move's distance and time (world/campaign.py move_time), shown over
       the map; Advance puts its days on the clock as the Days field would. */
    let moveDays = 0, moveFor = '';
    function hideMoveNote() {
      const note = node('campaign-move-note');
      if (note) note.hidden = true;
      moveDays = 0;
    }
    function showMoveNote(move, token) {
      const note = node('campaign-move-note');
      if (!note || !move || playerMode()) { hideMoveNote(); return; }
      const pace = TOKEN_PACES.find(([value]) => value === move.pace)?.[1] || move.pace;
      const km = Units.format('distance-km', move.km, {digits: move.km < 10 ? 1 : 0});
      const days = move.days < .5 ? t('under half a day') : move.days === 1 ? t('about 1 day')
        : t('about {count} days', {count: move.days});
      node('campaign-move-text').textContent = t('{name}: {distance} as the crow flies · {pace} · {days}',
        {name: shownName(token?.name || ''), distance: km, pace: t(pace), days});
      moveDays = move.clock_days;
      moveFor = `${state.activeWorldId}/${active()?.id || ''}`;
      const advance = node('campaign-move-advance');
      advance.hidden = moveDays < 1;
      advance.textContent = moveDays === 1 ? t('Advance 1 day') : t('Advance {count} days', {count: moveDays});
      note.hidden = false;
    }

    /* After the clock moves: name whoever has run out of supplies, and the
       clocks the world moved (world/living_world.py). */
    function suppliesNote(result, said) {
      if (!result) return;
      const {out, low} = supplyWarnings(active());
      const lines = [];
      if (out.length) lines.push(t('Out of rations or water: {names}.', {names: out.join(', ')}));
      if (low.length) lines.push(t('Running low: {names}.', {names: low.join(', ')}));
      if (result.clocks_ticked?.length) lines.push(t('The world moved clocks: {names}.', {names: result.clocks_ticked.join(', ')}));
      if (lines.length) status(`${said} ${lines.join(' ')}`);
    }

    function wire(panel, layer) {
      living?.wire();
      node('campaign-clock-next').addEventListener('click', async () => suppliesNote(await command({action: 'advance_clock', days: 1}, t('A day passes.'),
        {control: node('campaign-clock-next'), working: t('Advancing…')}), t('A day passes.')));
      node('campaign-clock-advance').addEventListener('click', () => {
        const days = Math.round(Number(node('campaign-clock-days').value));
        if (!Number.isFinite(days) || days < 1) { status(t('Advance by a whole number of days.')); return; }
        const said = days === 1 ? t('1 day passes.') : t('{count} days pass.', {count: days});
        command({action: 'advance_clock', days}, said, {control: node('campaign-clock-advance'), working: t('Advancing…')})
          .then(result => suppliesNote(result, said));
      });
      node('campaign-clock-undo').addEventListener('click', () => {
        const before = active()?.clock_label;
        command({action: 'undo_advance'}, null, {control: node('campaign-clock-undo'), working: t('Undoing…')})
          .then(result => { if (result) status(t('Advance undone: back to {day}, with the rations and water it used.', {day: active()?.clock_label || before})); });
      });
      node('campaign-move-advance')?.addEventListener('click', () => {
        if (moveDays < 1) return;
        node('campaign-clock-days').value = String(moveDays);
        hideMoveNote();
        node('campaign-clock-advance').click();
      });
      node('campaign-move-dismiss')?.addEventListener('click', hideMoveNote);
      // The game master's page for tonight (world/session_sheet.py); its
      // rumours and encounters are rolled afresh each time.
      node('campaign-session-sheet').addEventListener('click', async () => {
        const current = active();
        if (!current || !state.activeWorldId) return;
        const Helpers = globalThis.AtlasHelpers;
        try {
          // A page set as a PDF takes a second or more on a large world; the
          // button said nothing until the download arrived.
          const blob = await Helpers.trackWork(async () => {
            const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/export/session-sheet?campaign=${encodeURIComponent(current.id)}`);
            if (!response.ok) {
              const body = await response.json().catch(() => ({}));
              throw new Error(body.error || t('The session sheet could not be made.'));
            }
            return response.blob();
          }, {control: node('campaign-session-sheet'), working: t('Writing…')});
          Helpers.saveBlob(blob, `${Helpers.safeFilename(current.name || 'Campaign')}-session-sheet.pdf`, {document: doc});
          status(t('Session sheet downloaded, with rumours and encounters rolled for where the party stands.'));
        } catch (error) { status(error.message); }
      });
      node('campaign-session-start').addEventListener('click', async () => {
        const result = await command({action: 'start_session', played_on: new Date().toISOString().slice(0, 10)}, null,
          {control: node('campaign-session-start'), working: t('Starting…')});
        const current = result && active();
        const session = current?.sessions?.[current.sessions.length - 1];
        const values = {number: session?.number, day: current?.clock_label, previous: (session?.number || 0) - 1};
        if (session) status(session.number > 1 ? t('Session {number} begins on {day}. Session {previous} was kept as a snapshot.', values)
          : t('Session {number} begins on {day}.', values));
        if (result?.clocks_ticked?.length) {
          node('campaign-table-status').textContent += ` ${t('Clocks moved on: {names}.', {names: result.clocks_ticked.join(', ')})}`;
        }
        const since = result?.since_last_session ? living?.showDigest(result.since_last_session) : '';
        if (since) node('campaign-table-status').textContent += ` ${since}`;
      });
      node('campaign-session-end').addEventListener('click', () => {
        if (node('campaign-session-end-form').hidden) openEndForm(active());
        else closeEndForm();
      });
      // What the table recorded this session (world/campaign_session_log.py),
      // put into What happened for the game master to edit; never saved
      // until the session is ended.
      node('campaign-session-draft').addEventListener('click', async () => {
        const current = active(), form = node('campaign-session-end-form'), button = node('campaign-session-draft');
        const worldId = state.activeWorldId;
        if (!current || !worldId || !form.dataset.session) return;
        const query = new URLSearchParams({campaign_id: current.id, session_id: form.dataset.session});
        try {
          const body = await globalThis.AtlasHelpers.trackWork(async () => {
            const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/campaigns/session-log?${query}`);
            const answer = await response.json();
            if (!response.ok) throw Error(say(answer.i18n?.error, answer.error) || t('Could not read the table’s record.'));
            return answer;
          }, {control: button, working: t('Reading…')});
          if (state.activeWorldId !== worldId || active()?.id !== current.id || form.hidden) return;
          const lines = (body.lines || []).map((line, index) => say(body.i18n?.lines?.[index], line));
          const summary = node('campaign-session-summary');
          const draft = lines.join('\n');
          summary.value = summary.value.trim() ? `${summary.value.trimEnd()}\n\n${draft}` : draft;
          summary.focus();
          status(t('What the table recorded is in What happened. Edit it, then end the session.'));
        } catch (error) { status(error.message); }
      });
      node('campaign-session-end-cancel').addEventListener('click', () => {
        closeEndForm();
        node('campaign-session-end').focus();
      });
      node('campaign-session-end-form').addEventListener('keydown', event => {
        if (event.key !== 'Escape') return;
        event.stopPropagation();
        closeEndForm();
        node('campaign-session-end').focus();
      });
      // The session closes with what the game master wrote of it: kept in
      // its log row, its recap Markdown and the next session sheet's
      // "Last time" (world/session_sheet.py).
      node('campaign-session-end-form').addEventListener('submit', async event => {
        event.preventDefault();
        const form = node('campaign-session-end-form');
        const playing = active()?.sessions?.find(row => row.id === form.dataset.session && row.end_day === null);
        if (!playing) { closeEndForm(); return; }
        const result = await command({action: 'end_session', summary: node('campaign-session-summary').value.trim(),
          rewards: node('campaign-session-rewards').value.trim(), hooks: node('campaign-session-hooks').value.trim()}, null,
        {control: node('campaign-session-end-save'), working: t('Ending…')});
        if (!result) return;
        closeEndForm();
        const current = active();
        status(t('Session {number} ended on {day}. What happened is in its log and on the next session sheet.',
          {number: playing.number, day: current?.clock_label || ''}));
        if (result.clocks_ticked?.length) {
          node('campaign-table-status').textContent += ` ${t('Clocks moved on: {names}.', {names: result.clocks_ticked.join(', ')})}`;
        }
        renderLists(current);
        node('campaign-session-plan').focus();
      });
      node('campaign-session-plan').addEventListener('click', async () => {
        const result = await command({action: 'plan_next_session'}, null,
          {control: node('campaign-session-plan'), working: t('Planning…')});
        if (!result?.card_id) return;
        status(t('The next session is on the board, with the hooks and the secrets still to find.'));
        doc.dispatchEvent(new CustomEvent('atlas:campaign-board-open-card', {detail: {id: result.card_id}}));
      });
      node('campaign-calendar').addEventListener('change', event => {
        const label = event.target.selectedOptions?.[0]?.textContent || '';
        command({action: 'set_calendar', calendar: event.target.value},
          event.target.value ? t('The clock reads in {calendar}.', {calendar: label}) : t('The clock counts the world’s own days.'));
      });
      node('campaign-calendar-design').addEventListener('click', () => {
        const designer = globalThis.AtlasCalendarDesigner;
        if (!designer || !state.activeWorldId) return;
        designer.open({document: doc, fetch: request, worldId: state.activeWorldId, requestConfirmation,
          calendarId: active()?.calendar || calendars.rows[0]?.id || ''});
      });
      node('campaign-weather-shown').addEventListener('change', event => {
        command({action: 'set_clock', weather_shown: event.target.checked},
          event.target.checked ? t('The players see today’s weather.') : t('Today’s weather is kept from the players.'));
      });
      // A saved calendar renames the clock's dates: read the calendars and the campaign again.
      doc.addEventListener('atlas:calendars-changed', () => {
        calendars.worldId = null;
        today.key = '';
        campaign.load?.({force: true}).catch(() => {}).finally?.(() => render());
      });
      node('campaign-token-add').addEventListener('click', () => {militaryPick = null; arm('token');});
      node('campaign-military-source').addEventListener('change', () => {militaryPick = null; if (tool === 'military') tool = null; syncMilitary(); renderLayer(active());});
      node('campaign-military-reload').addEventListener('click', async () => {
        militaryPick = null; if (tool === 'military') tool = null;
        try {await campaign.load({force: true}); status(state.campaignData?.worldId === state.activeWorldId ? t('Saved military sources reloaded. Campaign snapshots stay as placed.') : t('Campaign sources could not be read. Reload to retry.'));}
        catch (error) {status(error.message);}
        render();
      });
      node('campaign-military-station').addEventListener('click', async () => {
        const row = selectedMilitary(); if (!row || playerMode() || !row.position) return;
        await command(militaryBody(row), t('Saved force placed privately at its station. Rename or share the campaign copy in Tokens.'),
          {control: node('campaign-military-station'), working: t('Placing…')});
      });
      node('campaign-military-map').addEventListener('click', () => {
        const row = selectedMilitary(); if (!row || playerMode()) return;
        tool = tool === 'military' ? null : 'military'; draft = [];
        militaryPick = tool ? {body: militaryBody(row), world: state.activeWorldId, campaign: active()?.id} : null;
        status(tool ? t('Click the campaign map to place a private copy of this saved force.') : t('Placement cancelled.')); render();
      });
      node('campaign-territory-draw').addEventListener('click', () => arm('territory'));
      node('campaign-fog-reveal').addEventListener('click', () => arm('fog-reveal'));
      node('campaign-fog-cover').addEventListener('click', () => arm('fog-cover'));
      node('campaign-fog-enabled').addEventListener('change', event => fogChange({action: 'set_fog', enabled: event.target.checked},
        event.target.checked ? t('Fog is on: the players see only what you reveal.') : t('Fog is off: the players see the whole map.')));
      node('campaign-fog-around').addEventListener('click', () => {
        const token = active()?.tokens?.find(row => row.id === node('campaign-fog-token').value);
        const reach = Number(node('campaign-fog-radius').value);
        if (!token) { status(t('Place a token first.')); return; }
        if (!(reach >= 1)) { status(t('Reveal at least a kilometre around it.')); return; }
        fogChange({action: 'fog_step', step: {op: 'reveal', kind: 'circle', radius_km: reach, points: [[token.lon, token.lat]]}},
                  t('Revealed {reach} km around {name}.', {reach, name: shownName(token.name)}), {control: node('campaign-fog-around'), working: t('Revealing…')});
      });
      // The whole world as one area, its edge walked in quarter turns: a ring
      // is read edge by edge across the date line, so a single edge from
      // -180 to 180 would be no width at all.
      const WORLD = [[-180, 90], [-90, 90], [0, 90], [90, 90], [180, 90], [180, -90], [90, -90], [0, -90], [-90, -90], [-180, -90]];
      node('campaign-fog-reveal-all').addEventListener('click', () => fogChange({action: 'replace_fog',
        steps: [{op: 'reveal', kind: 'area', points: WORLD}]}, t('Everything revealed.'), {control: node('campaign-fog-reveal-all'), working: t('Revealing…')}));
      node('campaign-fog-cover-all').addEventListener('click', () => fogChange({action: 'replace_fog', steps: []}, t('Everything covered.'),
        {control: node('campaign-fog-cover-all'), working: t('Covering…')}));
      node('campaign-fog-undo').addEventListener('click', async () => {
        if (!fogHistory.length) return;
        const previous = fogHistory[fogHistory.length - 1];
        if (await command({action: 'replace_fog', steps: previous}, t('Fog change undone.'),
          {control: node('campaign-fog-undo'), working: t('Undoing…')})) fogHistory.pop();
        render();
      });
      node('campaign-operation-draw').addEventListener('click', () => arm('operation'));
      node('campaign-quest-add').addEventListener('click', async () => {
        const input = node('campaign-quest-title');
        const title = input.value.trim();
        if (!title) { status(t('Name the quest first.')); return; }
        if (await command({action: 'save_quest', quest: {title}}, t('Quest added. Players do not know of it until you tick it.'),
          {control: node('campaign-quest-add'), working: t('Adding…')})) input.value = '';
      });
      panel.addEventListener('change', event => {
        const target = event.target, current = active();
        if (!current) return;
        const opening = target.closest('[data-session-start]');
        if (opening) {
          const session = current.sessions.find(row => row.id === opening.dataset.sessionStart);
          if (session) command({action: 'save_session', session: {...session, strong_start: opening.value}}, t('Strong start saved.'));
          return;
        }
        const found = target.closest('[data-secret-found]');
        if (found) {
          saveSecrets(current, found.dataset.secretSession, rows => rows.map(row => row.id === found.dataset.secretFound ? {...row, found: found.checked} : row),
            found.checked ? t('Secret found.') : t('Secret kept for later.'));
          return;
        }
        const about = target.closest('[data-secret-card]');
        if (about) {
          saveSecrets(current, about.dataset.secretSession, rows => rows.map(row => row.id === about.dataset.secretCard ? {...row, card_id: about.value} : row),
            about.value ? t('Secret linked to its card.') : t('Secret unlinked from its card.'));
          return;
        }
        if (target.closest('[data-secret-new]')) return;
        const notes = target.closest('[data-session-notes]');
        if (notes) {
          const session = current.sessions.find(row => row.id === notes.dataset.sessionNotes);
          if (session) command({action: 'save_session', session: {...session, notes: notes.value}}, t('Session notes saved.'));
          return;
        }
        for (const [kind, collection, action, key] of [['token', 'tokens', 'save_token', 'token'],
          ['quest', 'quests', 'save_quest', 'quest'], ['operation', 'operations', 'save_operation', 'operation'],
          ['territory', 'territory', 'save_territory', 'territory']]) {
          const input = target.closest(`[data-${kind}-field]`);
          if (!input) continue;
          const row = target.closest(`[data-${kind}]`);
          const record = current[collection].find(item => item.id === row?.dataset[kind]);
          if (!record) return;
          command({action, [key]: {...record, [input.dataset[`${kind}Field`]]: field(input)}}, t('Saved.'));
          return;
        }
      });
      node('campaign-catchup-close').addEventListener('click', () => closeCatchup(true));
      node('campaign-catchup-player').addEventListener('change', event => {
        if (!catchupMatches(catchup)) return;
        catchup.report = null;
        paintCatchup(null);
        if (event.target.value) readCatchup(catchup, event.target.value);
        else {
          catchup.sequence++;
          node('campaign-catchup-download').disabled = true;
          node('campaign-catchup-status').textContent = '';
        }
      });
      node('campaign-catchup-download').addEventListener('click', () => {
        if (catchupMatches(catchup) && catchup.report) readCatchup(catchup, node('campaign-catchup-player').value, true);
      });
      panel.addEventListener('toggle', event => {
        const prep = event.target.closest?.('[data-session-prep]');
        if (prep === event.target) prepFolded.set(prep.dataset.sessionPrep, !prep.open);
      }, true);
      panel.addEventListener('keydown', event => {
        const input = event.target.closest?.('[data-secret-new]');
        if (!input || event.key !== 'Enter' || !active()) return;
        event.preventDefault();
        addSecret(active(), input.dataset.secretNew);
      });
      panel.addEventListener('click', async event => {
        const current = active();
        const handout = event.target.closest('[data-session-catchup]');
        if (handout && current && !playerMode()) {
          openCatchup(current, handout.dataset.sessionCatchup);
          return;
        }
        const download = event.target.closest('[data-session-download]');
        if (download && current && !playerMode()) {
          const session = current.sessions.find(row => row.id === download.dataset.sessionDownload);
          if (!session) return;
          const Helpers = globalThis.AtlasHelpers;
          const Blob = doc.defaultView?.Blob || globalThis.Blob;
          Helpers.saveBlob(new Blob([prepDocument(current, session)], {type: 'text/markdown'}),
            `${Helpers.safeFilename(`${current.name} session ${session.number}`)}.md`, {document: doc});
          status(t('Session prep downloaded.'));
          return;
        }
        const addition = event.target.closest('[data-secret-add]');
        if (addition && current && !playerMode()) {await addSecret(current, addition.dataset.secretAdd); return;}
        const removal = event.target.closest('[data-secret-remove]');
        if (removal && current && !playerMode()) {
          await saveSecrets(current, removal.dataset.secretSession, rows => rows.filter(row => row.id !== removal.dataset.secretRemove), t('Secret removed.'));
          return;
        }
        const foraging = event.target.closest('[data-token-forage]');
        if (foraging && current && !playerMode()) {
          const token = current.tokens.find(row => row.id === foraging.dataset.tokenForage);
          const result = await command({action: 'forage', token_id: foraging.dataset.tokenForage}, null,
            {control: foraging, working: t('Foraging…')});
          if (result?.forage && token) status(t('{name} forages: {result} (+{days} days of rations; {total} in all).',
            {name: shownName(token.name), result: result.forage.text, days: result.forage.days, total: result.forage.supplies_days})
            + (result.forage.water && result.forage.water_days !== null ? ' ' + t('Water skins filled at the river: {days} days of water.', {days: result.forage.water_days}) : '')
            + (result.forage.made ? ' ' + t('A foraging table for this ground, {table}, is now in Roll tables to edit.', {table: result.forage.table}) : ''));
          return;
        }
        const restocking = event.target.closest('[data-token-restock]');
        if (restocking && current && !playerMode()) {
          const token = current.tokens.find(row => row.id === restocking.dataset.tokenRestock);
          const result = await command({action: 'restock', token_id: restocking.dataset.tokenRestock}, null,
            {control: restocking, working: t('Restocking…')});
          if (result?.restock && token) status(t('{name} restocks in {town}: {rations} days of rations and {water} of water.',
            {name: shownName(token.name), town: result.restock.town, rations: result.restock.supplies_days, water: result.restock.water_days}));
          return;
        }
        const undo = event.target.closest('[data-token-undo]');
        if (undo && current && !playerMode()) {
          hideMoveNote();
          const result = await command({action: 'undo_token_move', token_id: undo.dataset.tokenUndo}, null, {control: undo});
          // The way it went is covered again when its march is still the
          // fog's last change; otherwise the game master is told what stays.
          if (result?.undo_move) status(result.undo_move.fog ? t('Last recorded token move undone; the fog it cleared is back.')
            : result.undo_move.fog_left ? t('Last recorded token move undone. The fog it cleared stays open: something was revealed or covered since.')
              : t('Last recorded token move undone.'));
          return;
        }
        const ending = event.target.closest('[data-territory-end]');
        if (ending && current) {
          const change = current.territory.find(row => row.id === ending.dataset.territoryEnd);
          if (change) command({action: 'save_territory', territory: {...change, until_day: Math.max(change.from_day, current.clock.day)}},
                              t('{name} ends on {day}.', {name: shownName(change.title), day: current.clock_label}));
          return;
        }
        for (const [kind, collection, action, key] of [['token', 'tokens', 'delete_token', 'token_id'],
          ['quest', 'quests', 'delete_quest', 'quest_id'], ['operation', 'operations', 'delete_operation', 'operation_id'],
          ['territory', 'territory', 'delete_territory', 'territory_id']]) {
          const button = event.target.closest(`[data-${kind}-delete]`);
          if (!button || !current) continue;
          const record = current[collection].find(item => item.id === button.dataset[`${kind}Delete`]);
          const name = shownName(record?.name || record?.title) || kind;
          if (!await requestConfirmation({eyebrow: t('Campaign'), title: t('Remove “{name}”?', {name}),
            description: t('It leaves the campaign table. The world is not changed.'), confirmLabel: t('Remove')})) return;
          command({action, [key]: button.dataset[`${kind}Delete`]}, t('{name} removed.', {name}));
          return;
        }
      });
      layer.addEventListener('pointerdown', event => {
        if (playerMode()) return;
        if (tool === 'fog-reveal' || tool === 'fog-cover') {
          event.preventDefault();
          layer.setPointerCapture?.(event.pointerId);
          fogDrag = {pointerId: event.pointerId, fromXY: plate(event, layer), toXY: null};
          return;
        }
        const mark = event.target.closest('[data-campaign-token]');
        if (tool || !mark) return;
        event.preventDefault();
        // The layer lets the map's own handles through until a token is
        // taken hold of; then it follows the pointer until it is let go.
        layer.classList.add('is-dragging');
        layer.setPointerCapture?.(event.pointerId);
        drag = {pointerId: event.pointerId, id: mark.dataset.campaignToken, mark};
      });
      layer.addEventListener('pointermove', event => {
        if (fogDrag && fogDrag.pointerId === event.pointerId) { fogDrag.toXY = fogDrag.to = plate(event, layer); renderLayer(active()); return; }
        if (!drag || drag.pointerId !== event.pointerId) return;
        const rect = layer.getBoundingClientRect();
        const x = (event.clientX - rect.left) / rect.width * 1000, y = (event.clientY - rect.top) / rect.height * 500;
        drag.mark.setAttribute('transform', `translate(${x.toFixed(2)} ${y.toFixed(2)})`);
        drag.moved = true;
      });
      const finish = async event => {
        if (fogDrag && fogDrag.pointerId === event.pointerId) {
          const box = {from: fogDrag.fromXY, to: plate(event, layer)}, op = tool === 'fog-cover' ? 'cover' : 'reveal';
          fogDrag = null;
          if (Math.abs(box.from.x - box.to.x) < 2 || Math.abs(box.from.y - box.to.y) < 2) { renderLayer(active()); return; }
          await fogChange({action: 'fog_step', step: {op, kind: 'area', points: fogRing(box.from, box.to)}},
                          op === 'reveal' ? t('Area revealed to the players.') : t('Area covered again.'));
          return;
        }
        if (!drag || drag.pointerId !== event.pointerId) return;
        const {id, moved} = drag;
        drag = null;
        layer.classList.remove('is-dragging');
        if (!moved) return;
        const [lon, lat] = pointer(event, layer);
        const token = active()?.tokens?.find(row => row.id === id);
        const result = await command({action: 'move_token', token_id: id, lat, lon},
                      t('{name} moved on {day}.', {name: token ? shownName(token.name) : t('The token'), day: active()?.clock_label || t('this day')}));
        if (result?.move) showMoveNote(result.move, token); else hideMoveNote();
      };
      layer.addEventListener('pointerup', finish);
      layer.addEventListener('pointercancel', finish);
      layer.addEventListener('click', async event => {
        if (playerMode() || !tool) return;
        event.preventDefault();
        if (tool === 'fog-reveal' || tool === 'fog-cover') return;
        const [lon, lat] = pointer(event, layer);
        if (tool === 'military') {
          const pending = militaryPick; militaryPick = null; tool = null;
          if (!pending || pending.world !== state.activeWorldId || pending.campaign !== active()?.id) {status(t('Choose a saved force again for this world and campaign.')); render(); return;}
          await command({...pending.body, lat, lon}, t('Saved force placed privately on the campaign map.')); render(); return;
        }
        if (tool === 'token') {
          tool = null;
          const count = (active()?.tokens || []).length;
          await command({action: 'save_token', token: {name: count ? `Token ${count + 1}` : 'The party', lat, lon}},
                        t('Token placed. Rename it in the list; drag it on the map to move it.'));
          render();
          return;
        }
        draft.push([lon, lat]);
        render();
      });
      layer.addEventListener('dblclick', event => {
        if (tool === 'operation' && draft.length >= 2) { event.preventDefault(); finishOperation(); }
        if (tool === 'territory' && draft.length >= 3) { event.preventDefault(); finishTerritory(); }
      });
      doc.addEventListener('keydown', event => {
        if (!tool || event.key !== 'Escape' || playerMode()) return;
        tool = null; draft = []; status(t('Cancelled.')); render();
      });
    }

    // Every campaign render (and every switch into or out of player mode)
    // redraws the table; the first one mounts it.
    doc.addEventListener('atlas:campaign-rendered', render);
    return Object.freeze({mount, render, unproject});
  }

  return {create, unproject, shownName};
}));
