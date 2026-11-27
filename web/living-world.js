/* The living world (world/living_world.py): what moves in a campaign's world
   as its clock runs. Beside the Today card the game master reads the news the
   party's town has heard and the word still on the road to it, the market's
   prices on the move, the rumours there and what changed since the last
   session; any piece of news can be told to the players, which is all player
   mode and the player handout ever show. The place card asks what one town
   has heard. Loaded with the World workspace, never at Library start. */
(function attach(root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLivingWorld = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // Server text in the reader's language, from the sidecars it sent beside its English.
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  // One told piece of news in the reader's language, from the message kept beside its English.
  const say = (message, english) => (message && globalThis.AtlasInterfaceLanguage?.say?.(message, english)) || english;
  const KINDS = {war: 'War', storm: 'Storm', heatwave: 'Heatwave', cold_snap: 'Cold snap',
    harvest: 'Harvest', sighting: 'Sighting', battle: 'Battle', conquest: 'Conquest', peace: 'Peace'};
  const BY = {sea: 'by sea', land: 'by land', here: 'here'};

  /* When a town heard a thing, against the day it is read on. */
  function ago(day, today) {
    const gone = Number(today) - Number(day);
    if (!Number.isFinite(gone)) return '';
    return gone <= 0 ? t('Today') : gone === 1 ? t('Yesterday') : t('{count} days ago', {count: gone});
  }

  function newsItem(row, escape, author, today) {
    const told = Boolean(row.revealed);
    const tell = author ? ` <button type="button" class="btn btn-ghost btn-sm" data-living-tell="${escape(row.id)}"
      aria-pressed="${told}">${escape(told ? t('Told to the players') : t('Tell the players'))}</button>` : '';
    const road = row.by && row.by !== 'here'
      ? ` · ${escape(t('{days} days on the road, {by}', {days: row.days_on_road, by: t(BY[row.by] || row.by)}))}` : '';
    return `<li><span class="living-world-when" title="${escape(row.heard_date || row.date || '')}">${escape(ago(row.heard_day ?? row.day, today))}</span>
      ${escape(row.text)}<span class="living-world-when">${road}</span>${tell}</li>`;
  }

  /* The first few rows, the rest folded under "more". */
  function folded(rows, item, escape, first = 4) {
    const list = items => `<ul class="living-world-list">${items.map(item).join('')}</ul>`;
    if (rows.length <= first + 1) return list(rows);
    return list(rows.slice(0, first)) + `<details class="campaign-today-outlook"><summary>${escape(t('{count} more', {count: rows.length - first}))}</summary>
      ${list(rows.slice(first))}</details>`;
  }

  /* What changed between two sessions, for the game master. */
  function digestMarkup(digest, escape) {
    if (!digest) return '';
    if (!digest.days) return `<p class="side-note" data-keep-note>${escape(digest.note || t('No days have passed on the clock since the last session.'))}</p>`;
    const parts = [`<p>${escape(t('{count} days passed, from {from} to {to}.', {count: digest.days, from: digest.from_date, to: digest.to_date}))}</p>`];
    const counts = Object.entries(digest.counts || {}).map(([kind, count]) => `${t(KINDS[kind] || kind)}: ${count}`);
    if (counts.length) parts.push(`<p class="side-note" data-keep-note>${escape(counts.join(' · '))}</p>`);
    if (digest.festivals?.length) {
      parts.push(`<p>${escape(t('Feasts kept: {names}', {names: digest.festivals.slice(0, 6).map(row => row.name).join(', ')}))}</p>`);
    }
    for (const row of digest.clocks || []) {
      parts.push(`<p class="living-world-clock">${escape(t('{title} moved {count} segments: {why}', {title: row.title, count: row.ticks, why: (row.why || []).join('; ')}))}</p>`);
    }
    if (digest.market && digest.market.change_percent) {
      const values = {market: digest.market.name, percent: Math.abs(digest.market.change_percent)};
      parts.push(`<p>${escape(digest.market.change_percent > 0
        ? t('Grain at {market} is {percent}% dearer than at the last session.', values)
        : t('Grain at {market} is {percent}% cheaper than at the last session.', values))}</p>`);
    }
    for (const quest of digest.quests || []) {
      parts.push(`<p>${escape(quest.status === 'opened' ? t('Quest opened: {title}', {title: quest.title})
        : t('Quest closed: {title}', {title: quest.title}))}</p>`);
    }
    if (digest.heard?.length && digest.place) {
      parts.push(`<p><strong>${escape(t('News that reached {town}', {town: digest.place.name}))}</strong></p>
        ${folded(digest.heard, row => newsItem(row, escape, false, digest.to_day), escape)}`);
    }
    const events = (digest.events || []).slice(0, 8);
    if (events.length) {
      parts.push(`<details class="campaign-today-outlook"><summary>${escape(t('What happened in the world ({count})', {count: digest.events.length}))}</summary>
        <ul class="living-world-list">${events.map(row => `<li><span class="living-world-when">${escape(row.date)}</span> ${escape(row.text)}</li>`).join('')}</ul></details>`);
    }
    return parts.join('');
  }

  function create({document: doc, state, fetch: request, escapeHtml: escape, command, status}) {
    const shown = {key: '', data: null, raw: null, pending: null};
    // The session whose digest opens itself: the one just started.
    let fresh = '';
    const host = () => doc.getElementById('campaign-living');
    const url = (path, current) => `/api/worlds/${encodeURIComponent(state.activeWorldId)}/campaigns/${path}?campaign_id=${encodeURIComponent(current.id)}`;

    function keyOf(current) {
      const party = (current?.tokens || []).find(row => row.kind === 'party') || (current?.tokens || [])[0];
      return JSON.stringify([state.activeWorldId, current?.id, current?.clock?.day, current?.clock?.start_day_of_year,
        current?.calendar || '', party ? [party.lat, party.lon] : null, (current?.sessions || []).length,
        (current?.living?.revealed || []).map(row => row.id)]);
    }

    function markup(data, current) {
      const parts = [];
      const town = data.place?.name;
      if (!town) return `<p class="side-note" data-keep-note>${escape(data.note || '')}</p>`;
      parts.push(`<p><strong>${escape(t('Heard in {town}', {town}))}</strong></p>`);
      // Where the party stands, its inns and townsfolk one click away: the
      // sheet was reached only from the map, so an evening that went to the
      // inn left the desk for the World map and a search for the town.
      parts.push(`<button type="button" class="btn btn-ghost btn-sm" data-living-services
        title="${escape(t('Inns, smiths, temples, guilds and notable people for this place, from its size, goods and people'))}">${escape(t('Services and townsfolk'))}</button>`);
      parts.push(data.heard.length ? folded(data.heard, row => newsItem(row, escape, true, data.day), escape)
        : `<p class="side-note" data-keep-note>${escape(t('No news has reached {town} yet.', {town}))}</p>`);
      if (data.on_the_road?.length) {
        parts.push(`<details class="campaign-today-outlook"><summary>${escape(t('Word on the road to {town} ({count})', {town, count: data.on_the_road.length}))}</summary>
          <ul class="living-world-list">${data.on_the_road.map(row => `<li><span class="living-world-when" title="${escape(row.heard_date)}">${escape(t('In {count} days', {count: row.heard_day - data.day}))}</span>
            ${escape(row.text)}</li>`).join('')}</ul></details>`);
      }
      const market = data.market;
      if (market) {
        const movers = market.movers || [];
        parts.push(`<p><strong>${escape(t('The market at {market}', {market: market.name}))}</strong></p>`);
        const prices = row => (row.goods || []).slice(0, 2).map(good =>
          t('{good}: {price}, was {before}', {good: good.label, price: good.price, before: good.base_price})).join(' · ');
        parts.push(movers.length ? `<ul class="living-world-list">${movers.map(row => `<li>${escape(row.text)}
            <span class="living-world-when">${escape(prices(row))}</span></li>`).join('')}</ul>`
          : `<p class="side-note" data-keep-note>${escape(t('Prices stand as usual.'))}</p>`);
        if (market.costs?.length) {
          parts.push(`<p class="side-note" data-keep-note>${escape(market.costs.map(row => `${row.what}: ${row.price}`).join(' · '))}</p>`);
        }
        parts.push(`<button type="button" class="btn btn-ghost btn-sm" data-living-prices="${escape(market.id)}">${escape(t('Download today’s price list'))}</button>`);
      }
      if (data.rumours?.length) {
        parts.push(`<details class="campaign-today-outlook"><summary>${escape(t('Rumours in {town} ({count})', {town, count: data.rumours.length}))}</summary>
          <ul class="living-world-list">${data.rumours.map(row => `<li>${escape(row.text)}</li>`).join('')}</ul></details>`);
      }
      if (data.digest?.session && (current?.sessions || []).length > 1) {
        const open = data.digest.session.id === fresh ? ' open' : '';
        parts.push(`<details class="campaign-today-outlook living-world-digest"${open}><summary>${escape(t('Since the last session'))}</summary>${digestMarkup(data.digest, escape)}</details>`);
      }
      parts.push(`<p class="side-note" data-keep-note>${escape(t('Read from the world’s wars, weather, harvests and bestiary on the campaign’s day: the game master’s alone until told.'))}</p>`);
      parts.push(`<button type="button" class="btn btn-ghost btn-sm" data-living-chronicle
        title="${escape(t('Adds the battles you applied, the borders you redrew and the news you told to the Chronicle, dated in the world’s calendar'))}">${escape(t('Write the campaign into the Chronicle'))}</button>`);
      return parts.join('');
    }

    function playerMarkup(current) {
      const told = [...(current?.living?.revealed || [])].sort((a, b) => b.day - a.day);
      if (!told.length) return '';
      return `<p><strong>${escape(t('News the party has heard'))}</strong></p>
        <ul class="living-world-list">${told.map(row => `<li>${escape(say(row.message, row.text))}</li>`).join('')}</ul>`;
    }

    function render(current) {
      const box = host();
      if (!box) return;
      if (!current || !state.activeWorldId) { box.innerHTML = ''; return; }
      if (state.campaignPlayerMode) { box.innerHTML = playerMarkup(current); return; }
      const key = keyOf(current);
      if (shown.key === key && shown.data) { box.innerHTML = markup(shown.data, current); return; }
      if (shown.pending === key) return;
      shown.pending = key;
      request(url('living', current))
        .then(response => response.json().then(body => ({ok: response.ok, body})))
        .then(({ok, body}) => {
          if (shown.pending !== key) return;
          shown.pending = null;
          if (!ok) { box.textContent = body.error || ''; return; }
          Object.assign(shown, {key, raw: body, data: sayAll(body)});
          if (!state.campaignPlayerMode) box.innerHTML = markup(shown.data, current);
        })
        .catch(() => { if (shown.pending === key) shown.pending = null; });
    }

    function wire() {
      const box = host();
      if (!box || box.dataset.wired) return;
      box.dataset.wired = 'true';
      box.addEventListener('click', async event => {
        const prices = event.target.closest('[data-living-prices]');
        if (prices && !state.campaignPlayerMode) {
          // The market's whole price list on the campaign's day, to print.
          const current = state.campaignData?.campaigns?.find(row => row.id === state.campaignData.active_id);
          if (!current) return;
          const response = await request(`${url('market', current)}&market=${encodeURIComponent(prices.dataset.livingPrices)}&format=md`);
          if (!response.ok) return;
          const Helpers = globalThis.AtlasHelpers;
          Helpers?.saveBlob(await response.blob(), `${Helpers.safeFilename(shown.raw?.market?.name || 'Market')}-prices.md`, {document: doc});
          return;
        }
        const services = event.target.closest('[data-living-services]');
        if (services && !state.campaignPlayerMode) {
          const place = shown.raw?.place;
          if (place?.id) globalThis.AtlasTownServices?.open({document: doc, worldId: state.activeWorldId, place: {id: place.id, name: place.name}});
          return;
        }
        const write = event.target.closest('[data-living-chronicle]');
        if (write && !state.campaignPlayerMode) {
          // The campaign's play as an era of the Chronicle (world/play_chronicle.py).
          const result = await command({action: 'write_chronicle'}, null, {control: write, working: t('Saving…')});
          const done = result?.chronicle;
          if (done) {
            status?.(done.added ? t('{count} events written into the Chronicle under “{era}”.', {count: done.added, era: done.title})
              : t('The Chronicle already holds everything this campaign has made happen.'));
          }
          return;
        }
        const button = event.target.closest('[data-living-tell]');
        if (!button || state.campaignPlayerMode || !shown.raw) return;
        const row = [...shown.raw.heard, ...shown.raw.on_the_road].find(item => item.id === button.dataset.livingTell);
        if (!row) return;
        const telling = button.getAttribute('aria-pressed') !== 'true';
        await command({action: 'reveal_news', news: {id: row.id, text: row.text, message: row.i18n?.text, day: row.heard_day ?? row.day, lat: row.lat, lon: row.lon}, revealed: telling},
          telling ? t('The players are told: {news}', {news: row.text}) : t('The news is kept from the players again.'),
          {control: button, working: t('Saving…')});
      });
    }

    /* After a session starts: its digest opens; the sentence for the status line. */
    function showDigest(digest) {
      if (!digest || state.campaignPlayerMode) return '';
      fresh = digest.session?.id || '';
      const panel = host()?.querySelector('.living-world-digest');
      if (panel) panel.open = true;
      if (!digest.days) return '';
      return digest.days === 1
        ? t('One day passed in the world since the last session.')
        : t('{count} days passed in the world since the last session.', {count: digest.days});
    }

    return {render, wire, showDigest};
  }

  /* The place card's "Heard here": what a town has heard on the active
     campaign's day. The game master's only; nothing is shown in player mode. */
  function heardHere({document: doc, state, fetch: request, escapeHtml: escape, host, placeId}) {
    const current = state.campaignData?.campaigns?.find(row => row.id === state.campaignData.active_id);
    if (!host || !current || state.campaignPlayerMode || state.campaignData?.worldId !== state.activeWorldId) return;
    host.innerHTML = `<p class="side-note" data-keep-note>${escape(t('Reading the news here…'))}</p>`;
    const worldId = state.activeWorldId;
    request(`/api/worlds/${encodeURIComponent(worldId)}/campaigns/heard?campaign_id=${encodeURIComponent(current.id)}&place=${encodeURIComponent(placeId)}`)
      .then(response => response.json().then(body => ({ok: response.ok, body})))
      .then(({ok, body}) => {
        if (state.activeWorldId !== worldId || !host.isConnected) return;
        if (!ok) { host.innerHTML = ''; return; }
        const data = sayAll(body);
        const town = data.place?.name || '';
        const rows = (data.heard || []).slice(0, 6);
        host.innerHTML = `<p><strong>${escape(t('Heard in {town}', {town}))}</strong></p>
          ${rows.length ? `<ul class="living-world-list">${rows.map(row => newsItem(row, escape, false, data.day)).join('')}</ul>`
            : `<p class="side-note" data-keep-note>${escape(t('No news has reached {town} yet.', {town}))}</p>`}`;
      })
      .catch(() => { host.innerHTML = ''; });
  }

  return {create, heardHere, digestMarkup};
}));
