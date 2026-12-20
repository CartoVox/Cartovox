/* CartoVox Discover: a curated shelf of worlds, built on this machine.

   Worlds are deterministic, so the shelf ships recipes and a few small
   pictures (web/assets/discover/, world/discover_catalogue.py), never
   worlds. A card opens the world's page; Build this world asks the server
   to start an ordinary generation job from its recipe
   (studio_routes/discover.py) and hands the job to the generation window,
   which opens the finished world fresh, as every new world opens.

   Loaded with its own workspace, never at Library start. */
(function attachAtlasDiscover(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDiscover = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function discoverModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\|[a-z][a-z0-9-]*$/, '')
      .replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const ASSETS = '/assets/discover/';
  const RARITIES = ['common', 'uncommon', 'rare', 'legendary', 'mythic'];
  /* The kinds that stay on the first filter row. The rest wait under More
     filters, and a chosen extra kind stays in sight so it can be cleared. */
  const PRIMARY_TAGS = ['continents', 'islands', 'ice', 'desert', 'mountains', 'ocean'];

  /* Each collection's picture is its most telling member, never a world
     another collection's picture could share. */
  const COLLECTIONS = [
    {id: 'new-worlds', title: 'World shapes and Deep Time', cover: 'six-straits', members: ['six-straits', 'inward-sea', 'twinlight-basin', 'other-side-of-winter', 'three-moon-coast', 'after-the-rift', 'strait-atlas', 'the-fjordmark']},
    {id: 'pirate', title: 'A pirate campaign', cover: 'the-grey-kestrel', members: ['ebb-countries', 'skerryhaven', 'the-grey-kestrel', 'gull-quay', 'the-harbour-watch']},
    {id: 'desert', title: 'A desert saga', cover: 'brass-meridian', members: ['brass-meridian', 'tamsa-wells', 'ashen-teeth', 'last-well-camp', 'style-kiln-almanac']},
    {id: 'mountain', title: 'Under the mountain', cover: 'the-chalk-descent', members: ['mountain-spine', 'the-chalk-descent', 'the-split-cairn', 'the-buried-signal', 'style-frost-etching']},
  ];

  /** "World", "Ship", "Style pack": what one row of any shelf makes. */
  function kindLabel(kind, shape) {
    if (kind === 'flat' && shape === 'ringworld') return t('Ringworld');
    if (kind === 'flat' && shape === 'torus') return t('Doughnut planet');
    return {
      world: t('World'), region: t('Region'), disc: t('Disc world'), flat: t('Flat world'),
      city: t('City'), dungeon: t('Dungeon'), ship: t('Ship'), scene: t('Scene'),
      tabletop: t('Tabletop'), style: t('Style pack'),
    }[kind || 'world'] || kind;
  }

  /** How many rows each shelf holds, read from the catalogue itself so a
      shelf's badge stays right as entries are added. */
  function shelfCounts(catalogue) {
    const counts = {world: (catalogue?.worlds || []).length};
    for (const row of catalogue?.entries || []) counts[row.kind] = (counts[row.kind] || 0) + 1;
    return counts;
  }

  function dailyPicks(rows, date = new Date()) {
    // Shuffle a stable catalogue order with one seed per UTC calendar day.
    let seed = Math.floor(date.getTime() / 86400000) >>> 0;
    const shuffled = [...rows].sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
    for (let i = shuffled.length - 1; i > 0; i--) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const j = Math.floor((seed / 4294967296) * (i + 1));
      [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
    }
    const kinds = new Set();
    return shuffled.filter(row => {
      const kind = row.kind || 'world';
      if (kinds.has(kind)) return false;
      kinds.add(kind);
      return true;
    }).slice(0, 3);
  }

  function fold(value) {
    return String(value ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLocaleLowerCase().trim();
  }

  function searchRows(rows, query) {
    const words = fold(query).split(/\s+/).filter(Boolean);
    return rows.filter(row => {
      const fields = [row.name, t(row.name), row.pitch, t(row.pitch), row.special, t(row.special || ''),
        kindLabel(row.kind, row.recipe?.kind), row.recipe?.kind, ...(row.tags || []),
        ...(row.tags || []).map(tagLabel)];
      const text = fields.map(fold).join(' ');
      return words.every(word => text.includes(word));
    });
  }

  function rarityLabel(rarity) {
    return {
      common: t('Common world'), uncommon: t('Uncommon world'), rare: t('Rare world'),
      legendary: t('Legendary world'), mythic: t('Mythic world'),
    }[rarity] || rarity;
  }

  /* One label per tag in world/discover_catalogue.py TAGS. The climate
     words carry a context of their own: as a world's tag they describe
     the world, not a reading. */
  function tagLabel(tag) {
    return {
      continents: t('Continents'), islands: t('Islands'), ice: t('Ice'), desert: t('Desert'),
      ocean: t('Ocean'), sky: t('Strange skies'), shape: t('Odd shapes'), seasons: t('Seasons'),
      tides: t('Tides'), mountains: t('Mountains'), rivers: t('Rivers'), tropics: t('Tropics'),
      volcanic: t('Volcanic'), coasts: t('Coasts'), forests: t('Forests'), lakes: t('Lakes'),
      magic: t('Magic'), hot: t('Hot|world-tag'), cold: t('Cold|world-tag'), dry: t('Dry|world-tag'),
      wet: t('Wet|world-tag'), daynight: t('Day and night'),
    }[tag] || tag;
  }

  function minutes(seconds) {
    const value = Math.max(1, Math.round(Number(seconds) / 60));
    return value === 1 ? t('1 min') : t('{count} min', { count: value });
  }

  /** "About 1–2 min" from an estimate's band of seconds. */
  function timeText(estimate) {
    const [low, high] = estimate?.seconds || [];
    if (!Number.isFinite(low) || !Number.isFinite(high)) return '';
    const lowText = minutes(low);
    const highText = minutes(high);
    return lowText === highText ? t('About {time}', { time: lowText })
      : t('About {low} to {high}', { low: lowText, high: highText });
  }

  function megabytes(bytes) {
    return t('{count} MB', { count: Math.round(Number(bytes) / 1e6) });
  }

  /* A catalogue world is one fixed recipe, so what its build measured is
     what it takes: Create's band for its tier ran below it for 24 of 50. */
  function diskText(estimate) {
    const measured = Number(estimate?.measured_bytes);
    if (Number.isFinite(measured) && measured > 0) return t('{size} on disk', { size: megabytes(measured) });
    const [low, high] = estimate?.bytes || [];
    if (!Number.isFinite(low) || !Number.isFinite(high)) return '';
    return t('{low} to {high} on disk', { low: megabytes(low), high: megabytes(high) });
  }

  /** Worlds that carry every chosen tag and the chosen rarity. */
  function filtered(worlds, filters) {
    return (worlds || []).filter(world =>
      (!filters.rarity || world.rarity === filters.rarity)
      && [...(filters.tags || [])].every(tag => (world.tags || []).includes(tag)));
  }

  function create(context = {}) {
    const doc = context.document;
    const request = context.fetch;
    const esc = context.escapeHtml || (value => String(value ?? ''));
    const node = id => doc.getElementById(id);
    const filters = { tags: new Set(), rarity: '' };
    let shelf = 'world';
    let collection = null;
    let moreFilters = false;
    let detailOpener = null;
    const shelves = {world: 'Worlds', region: 'Regions', disc: 'Disc worlds', flat: 'Flat, ring and doughnut worlds',
      city: 'Cities', dungeon: 'Dungeons', ship: 'Ships', scene: 'Scenes', tabletop: 'Tabletop',
      style: 'Style packs'};
    let catalogue = null;
    let activeStyle = null;
    let styleRequest = 0;
    const bridge = () => doc.defaultView?.pywebview?.api;
    let loading = null;
    let opened = null;
    let building = false;
    let initialized = false;
    const listeners = [];

    function listen(target, type, handler) {
      if (!target) return;
      target.addEventListener(type, handler);
      listeners.push(() => target.removeEventListener(type, handler));
    }

    /* The one place the catalogue is read. An online feed, when there is
       one, would be verified and merged on the server
       (world/discover_catalogue.py load); this page reads whatever it
       lists. */
    async function loadCatalogue() {
      if (catalogue) return catalogue;
      if (!loading) {
        loading = (async () => {
          const response = await request('/api/discover');
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('Discover could not be read.'));
          catalogue = data;
          return data;
        })().finally(() => { loading = null; });
      }
      return loading;
    }

    function setStatus(message) {
      const status = node('discover-status');
      if (status) status.textContent = message || '';
    }

    function renderFilters() {
      const tags = [...new Set((catalogue?.worlds || []).flatMap(world => world.tags || []))]
        .sort((a, b) => tagLabel(a).localeCompare(tagLabel(b)));
      node('discover-tags').classList.toggle('is-folded', !moreFilters);
      const shown = tags.filter(tag => moreFilters || PRIMARY_TAGS.includes(tag) || filters.tags.has(tag));
      node('discover-tags').innerHTML = shown.map(tag => `<button type="button" class="discover-tag"
        data-tip="${esc(t('Filter the world list by {name}.', {name: tagLabel(tag)}))}"
        data-discover-tag="${esc(tag)}" aria-pressed="${filters.tags.has(tag)}">${esc(tagLabel(tag))}</button>`).join('');
      const more = node('discover-more-filters');
      if (more) {
        const extra = tags.filter(tag => !PRIMARY_TAGS.includes(tag)).length;
        more.hidden = extra === 0;
        more.setAttribute('aria-expanded', String(moreFilters));
        more.textContent = moreFilters ? t('Fewer filters') : t('More filters');
      }
      const rarity = node('discover-rarity');
      rarity.innerHTML = [`<option value="">${esc(t('Any rarity'))}</option>`]
        .concat(RARITIES.map(value => `<option value="${value}" ${filters.rarity === value ? 'selected' : ''}>${
          esc(rarityLabel(value))}</option>`)).join('');
    }

    function outcomeLines(row) {
      if (['ship', 'dungeon'].includes(row.kind)) return [t('Builds locally'), t('Creates a scene without building a world')];
      if (row.kind === 'city') return [t('City builder'), row.recipe?.city
        ? t('Saves a new city') : t('Builds a local draft without saving it')];
      if (row.kind === 'style') return [t('Opens immediately'), t('Uses the open world')];
      if (row.kind === 'scene') return [t('Opens immediately'), t('Adds a scene to the saved world')];
      if (row.kind === 'tabletop') return [t('Opens immediately'), t('Adds a scene and campaign to the saved world')];
      const lines = [t('Builds locally'), t('Creates a new project')];
      if (row.build_seconds) {
        const time = t('{count} s', {count: row.build_seconds});
        lines.push(row.kind === 'flat' ? t('About {time}', {time}) : t('Host planet in about {time}', {time}));
      }
      return lines;
    }

    function picksActive() {
      const query = node('discover-search')?.value.trim();
      return Boolean(query || collection || filters.tags.size || filters.rarity);
    }

    function syncPicks() {
      const hide = picksActive();
      for (const section of doc.querySelectorAll('#discover .discover-picks')) section.hidden = hide;
    }

    function cardHtml(world) {
      return `<li><button type="button" class="discover-card" data-tip="${esc(t('Preview {name} before building it.', {name: world.name}))}" data-discover-open="${esc(world.id)}"
          data-rarity="${esc(world.rarity)}" aria-label="${esc(t('Open {name}', { name: world.name }))}">
        <span class="discover-card-picture"><img src="${ASSETS}${esc(world.previews.map)}" alt="" loading="lazy" decoding="async"></span>
        <span class="discover-card-body">
          <span class="discover-card-head"><strong data-i18n-ignore>${esc(world.name)}</strong>
            <span class="discover-rarity" data-rarity="${esc(world.rarity)}">${esc(rarityLabel(world.rarity))}</span></span>
          ${world.credit ? `<span>${esc(t('Shared by {name}', {name:world.credit}))}</span>` : ''}
          <span class="discover-card-pitch" data-i18n-ignore>${esc(t(world.pitch))}</span>
          <span class="discover-card-tags">${(world.tags || []).map(tag => `<span>${esc(tagLabel(tag))}</span>`).join('')}</span>
          <span class="discover-card-outcome">${outcomeLines(world).map(line => `<span>${esc(line)}</span>`).join('')}</span>
          <span class="discover-card-time">${esc(timeText(world.estimate))}</span>
        </span>
      </button></li>`;
    }

    function shelfCard(row) {
      const needsWorld = ['scene', 'tabletop', 'style'].includes(row.kind) && !context.activeWorld?.();
      const tip = needsWorld ? 'Browse and reopen your saved worlds.'
        : row.kind === 'city' ? 'Open this recipe in the city builder.'
        : row.kind === 'style' ? 'Preview this style pack for the active world.'
        : 'Build and open a copy from this Discover recipe.';
      const previews = row.previews ? Object.values(row.previews).map(path =>
        `<img src="${ASSETS}${esc(path)}" alt="" loading="lazy">`).join('') : '';
      // The actions sit at the foot of the card, so a row of cards shares
      // one line of buttons however long each description is.
      return `<li class="discover-card" data-kind="${esc(row.kind)}">
        <span class="discover-card-picture"><img src="${esc(row.picture)}" alt="" loading="lazy"></span>
        <div class="discover-card-body"><strong>${esc(t(row.name))}</strong><p>${esc(t(row.pitch))}</p>
          ${row.credit ? `<span>${esc(t('Shared by {name}', {name:row.credit}))}</span>` : ''}
          ${row.special ? `<p>${esc(t(row.special))}</p>` : ''}
          <span class="discover-card-outcome">${outcomeLines(row).map(line => `<span>${esc(line)}</span>`).join('')}</span>
          ${previews ? `<details><summary>${esc(t('Pictures'))}</summary>${previews}</details>` : ''}
          <div class="discover-card-actions">
            ${needsWorld ? `<p>${esc(t('Open a saved world first.'))}</p>` : ''}
            ${row.kind === 'style' ? `<div class="discover-style-status" data-style-status="${esc(row.id)}" role="status"></div>` : ''}
            ${row.style_file ? `<a class="btn" href="${esc(row.style_file)}" data-discover-download="${esc(row.id)}" download></a>
              <button type="button" hidden class="btn btn-ghost" data-discover-show="${esc(row.id)}"
                data-tip="${esc(t('Reveal the saved style pack in your file manager.'))}">${esc(t('Show file'))}</button>` : ''}
            <button type="button" class="btn" data-tip="${esc(t(tip))}" data-discover-use="${esc(row.id)}">${esc(t(needsWorld ? 'Open the Library' : 'Use this'))}</button>
          </div>
        </div></li>`;
    }

    // Update the status in place. Replacing the card would discard focus,
    // an open picture gallery and the style dialog's original trigger.
    function syncStyles() {
      if (!catalogue) return;
      for (const status of node('discover-grid').querySelectorAll('[data-style-status]')) {
        const id = status.dataset.styleStatus;
        const row = catalogue.entries.find(item => item.id === id);
        const receipt = catalogue.downloads?.[id];
        const style = activeStyle?.world === context.activeWorld?.() && activeStyle?.value;
        // Earlier worlds stored the Discover source and manifest name without an id.
        const current = style && (style.source === 'discover:' + id
          || (style.source === 'discover' && style.name === row.recipe.manifest?.name)
          || (row.recipe.preset && style.source === 'preset:' + row.recipe.preset));
        const marks = [];
        if (receipt) {
          const date = globalThis.AtlasFormatting.dateText(receipt.at);
          marks.push(t('Downloaded · {date}', {date}));
        }
        if (current) marks.push(t('In use on this world'));
        status.replaceChildren(...marks.map(text => {
          const mark = doc.createElement('span');
          mark.textContent = text;
          return mark;
        }));
        const link = status.parentElement.querySelector('[data-discover-download]');
        if (!link) continue;
        link.textContent = receipt ? t('Download again') : t('Download style pack');
        link.dataset.tip = receipt ? t('Save another copy of this style pack.') : t('Save this style pack as a .cvxstyle file.');
        link.classList.toggle('btn-ghost', Boolean(receipt));
        status.parentElement.querySelector('[data-discover-show]').hidden =
          !receipt?.saved || !bridge()?.reveal_discover_download;
      }
    }

    async function refreshStyle() {
      const world = context.activeWorld?.();
      const ticket = ++styleRequest;
      if (activeStyle?.world !== world) activeStyle = null;
      if (!world) { syncStyles(); return; }
      try {
        const response = await request('/api/worlds/' + encodeURIComponent(world) + '/style-pack');
        const value = response.ok ? (await response.json()).style : null;
        if (ticket === styleRequest) activeStyle = {world, value};
      } catch {
        if (ticket === styleRequest) activeStyle = null;
      }
      if (ticket === styleRequest) syncStyles();
    }

    function remember(id, receipt) {
      if (!catalogue || !receipt?.at) return;
      if (receipt.at < catalogue.downloads[id]?.at) return;
      catalogue.downloads[id] = receipt;
      syncStyles();
    }

    function downloadProblem(action, message) {
      const status = action.parentElement?.querySelector('[data-style-status]');
      if (!status?.isConnected) { setStatus(message); return; }
      let note = status.querySelector('p');
      if (!note) { note = doc.createElement('p'); status.append(note); }
      note.textContent = message;
    }

    async function downloadStyle(link) {
      // A browser cannot report a destination. Read the whole file before
      // handing it to the download manager, then remember that transfer.
      const id = link.dataset.discoverDownload;
      try {
        const response = await request(link.href);
        if (!response.ok) throw new Error();
        const blob = await response.blob();
        if (!blob.size) throw new Error();
        globalThis.AtlasHelpers.saveBlob(blob, id + '.cvxstyle', {document: doc});
      } catch {
        downloadProblem(link, t('Could not download this style pack.'));
        return;
      }
      try {
        const response = await request('/api/discover/download', {method: 'POST', keepalive: true,
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id})});
        if (!response.ok) throw new Error();
        remember(id, await response.json());
      } catch { downloadProblem(link, t('Could not remember this download.')); }
    }

    async function showFile(button) {
      try {
        if ((await bridge().reveal_discover_download(button.dataset.discoverShow))?.ok) return;
      } catch { /* The file or its folder may no longer be there. */ }
      downloadProblem(button, t('Could not show the saved file. You can download it again.'));
    }

    async function useEntry(row, trigger) {
      if (!row || building) return;
      const worldId = context.activeWorld?.();
      if (['scene', 'tabletop', 'style'].includes(row.kind) && !worldId) {
        context.switchTab('archive');
        return;
      }
      building = true;
      trigger.disabled = true;
      setStatus('');
      const recipe = row.recipe;
      async function post(path, value) {
        const response = await request(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(value)});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('Discover could not be read.'));
        return data;
      }
      try {
        if (row.kind === 'city') {
          await context.openPage('/city-builder.html?discover=' + encodeURIComponent(row.id));
        } else if (row.kind === 'style') {
          await context.prepareWorld();
          await globalThis.AtlasStylePacks.instance.open({trigger, preset: recipe.preset, discoverEntry: recipe.manifest ? row.id : ''});
        } else if (row.kind === 'ship' || row.kind === 'dungeon') {
          const body = {...recipe, name: row.name};
          const preview = await post('/api/scenes/site', {...body, action: 'preview'});
          const site = await post('/api/scenes/site', {...body, token: preview.token, action: 'create'});
          await context.openPage(site.url);
        } else {
          const result = await post('/api/discover/build', {id: row.id, world_id: worldId || ''});
          if (result.url) {
            await context.openPage(result.url);
          } else {
            await context.prepareWorld();
            const opts = {kind: 'generation', startText: t('Building {name} from Discover…', {name: row.name})};
            if (row.kind === 'disc' || row.kind === 'region') {
              opts.reveal = true;
              opts.onComplete = async data => {
                try {
                  const id = data.world_id || result.world_id;
                  const region = await post('/api/worlds/' + encodeURIComponent(id) + '/region-world', {...recipe, name: result.name || row.name});
                  if (region.status !== 'ready') context.startJob(region.world_id || id, {kind: 'region_map'});
                } catch (error) { setStatus(error.message); }
              };
            }
            context.startJob(result.world_id, opts);
          }
        }
      } catch (error) { setStatus(error.message); }
      finally { building = false; trigger.disabled = false; }
    }

    function allRows() {
      return [...catalogue.worlds, ...(catalogue.entries || [])];
    }

    /* A pick's small second line says what it is: a featured row's kind,
       or how many things a collection holds. */
    function pickButton(attribute, id, label, meta, row, pressed = null) {
      const picture = row.picture || ASSETS + row.previews.map;
      return `<button type="button" class="discover-pick" data-tip="${esc(t('Browse {name} in Discover.', {name: label}))}" ${attribute}="${esc(id)}"
        aria-controls="discover-grid"${pressed === null ? '' : ` aria-pressed="${pressed}"`}>
        <img src="${esc(picture)}" alt="" loading="lazy"><span class="discover-pick-text">
        <span class="discover-pick-name">${esc(label)}</span><span class="discover-pick-meta">${esc(meta)}</span></span></button>`;
    }

    function renderPicks() {
      const rows = allRows();
      node('discover-featured').innerHTML = dailyPicks(rows).map(row =>
        pickButton('data-discover-pick', row.id, row.kind ? t(row.name) : row.name, kindLabel(row.kind, row.recipe?.kind), row)).join('');
      node('discover-collections').innerHTML = COLLECTIONS.map(group => {
        const cover = rows.find(row => row.id === group.cover);
        const count = group.members.filter(id => rows.some(row => row.id === id)).length;
        const meta = count === 1 ? t('1 item') : t('{count} items', {count});
        return cover ? pickButton('data-discover-collection', group.id, t(group.title), meta, cover, group === collection) : '';
      }).join('');
    }

    /* Every shelf is a tab in sight. A collection or a search reads across
       shelves, so no tab is chosen while one is showing. Only the chosen
       tab (or the first) is in the Tab order; the arrow keys move along the
       row (modal-focus.js). Each tab carries its shelf's count in a badge;
       a hidden comma makes the tab read as "Worlds, 47". */
    function renderShelves() {
      const counts = shelfCounts(catalogue);
      const across = Boolean(collection || node('discover-search').value.trim());
      const ids = Object.keys(shelves).filter(id => id === 'world' || counts[id]);
      node('discover-shelf').innerHTML = ids.map((id, index) => {
        const chosen = !across && id === shelf;
        const reachable = across ? index === 0 : chosen;
        // The name is said as "Worlds, 47": the badge is a separate box, and
        // browsers joined the boxes' text with a stray space ("Worlds , 47").
        const label = `${t(shelves[id])}, ${counts[id] || 0}`;
        return `<button type="button" role="tab" class="discover-shelf" data-tip="${esc(t('Browse {name} in Discover.', {name: t(shelves[id])}))}" data-discover-shelf="${id}"
          aria-label="${esc(label)}" aria-selected="${chosen}" aria-controls="discover-grid"
          tabindex="${reachable ? 0 : -1}"><span class="discover-shelf-name">${esc(t(shelves[id]))}</span><span
          class="discover-shelf-count" aria-hidden="true">${counts[id] || 0}</span></button>`;
      }).join('');
    }

    function chooseShelf(id) {
      shelf = id;
      collection = null;
      node('discover-search').value = '';
      render();
      node('discover-shelf').querySelector(`[data-discover-shelf="${id}"]`)?.focus();
    }

    function renderGrid() {
      const query = node('discover-search').value.trim();
      const selected = Boolean(collection || query);
      const onlyWorlds = shelf === 'world' && !selected;
      node('discover-tags').closest('.discover-filters').hidden = !onlyWorlds;
      node('discover-selection').hidden = !selected;
      if (selected || shelf !== 'world') {
        const all = allRows();
        let rows;
        if (query) rows = searchRows(all, query);
        else if (collection) rows = collection.members.map(id => all.find(row => row.id === id)).filter(Boolean);
        else rows = all.filter(row => row.kind === shelf);
        node('discover-grid').innerHTML = rows.map(row => row.kind ? shelfCard(row) : cardHtml(row)).join('');
        syncStyles();
        node('discover-selection-title').textContent = collection ? t(collection.title) : t('Search results');
        node('discover-empty').hidden = true;
        setStatus(query ? t('Matches ({count})', {count: rows.length}) : '');
        syncPicks();
        return;
      }
      setStatus('');
      const worlds = filtered(catalogue?.worlds, filters);
      const grid = node('discover-grid');
      grid.innerHTML = worlds.map(cardHtml).join('');
      const total = (catalogue?.worlds || []).length;
      node('discover-count').textContent = worlds.length === total
        ? t('{count} worlds', { count: total })
        : t('{shown} of {count} worlds', { shown: worlds.length, count: total });
      node('discover-empty').hidden = worlds.length > 0;
      // A narrowed shelf says how to see every world again beside its count,
      // not only once nothing at all is left.
      const reset = node('discover-reset');
      if (reset) reset.disabled = !filters.tags.size && !filters.rarity;
      syncPicks();
    }

    function render() {
      if (!catalogue) return;
      const stale = node('discover-stale');
      // A catalogue made with another generator still builds, but its
      // pictures may not match what this version makes of the recipes.
      if (stale) stale.hidden = catalogue.current !== false;
      renderShelves();
      renderPicks();
      renderFilters();
      renderGrid();
    }

    async function show() {
      refreshStyle();
      if (catalogue) { render(); return; }
      setStatus(t('Opening Discover…'));
      try {
        await loadCatalogue();
        setStatus('');
        render();
      } catch (error) {
        setStatus(error.message);
      }
    }

    function facts(world) {
      const rows = [
        [t('Opens'), t('A new world in your Library')],
        [t('Builds'), t('On this computer')],
        [t('Project'), t('Creates a new project')],
        [t('Build time'), timeText(world.estimate)],
        [t('Disk'), diskText(world.estimate)],
        [t('Detail'), world.tier === 'sketch' ? t('Sketch') : world.tier === 'full' ? t('Full') : t('Quick')],
        [t('Seed'), String(world.seed ?? '')],
      ].concat((world.traits || []).map(row => [t(row.label), `${row.value}${row.unit || ''}`]));
      return rows.filter(([, value]) => value)
        .map(([label, value]) => `<div><dt>${esc(label)}</dt><dd data-i18n-ignore>${esc(value)}</dd></div>`).join('');
    }

    function openDetail(id, opener = null) {
      const world = (catalogue?.worlds || []).find(row => row.id === id);
      const dialog = node('discover-detail');
      if (!world || !dialog) return;
      opened = world;
      detailOpener = opener;
      renderDetail(world);
      node('discover-detail-note').textContent = '';
      node('discover-build').disabled = building;
      if (!dialog.open) dialog.showModal?.();
      node('discover-detail-title').focus?.();
    }

    function renderDetail(world) {
      // The world's own name replaces the panel's fallback title; it is not
      // translated, so a language change must not put "Discover" back.
      node('discover-detail-title').removeAttribute?.('data-i18n');
      node('discover-detail-title').textContent = world.name;
      const rarity = node('discover-detail-rarity');
      rarity.textContent = rarityLabel(world.rarity);
      rarity.dataset.rarity = world.rarity;
      // The curator's prose is filed in the interface catalogue under its
      // English (tests/test_discover_catalogue.py keeps every row there).
      node('discover-detail-pitch').textContent = t(world.pitch);
      node('discover-detail-special').textContent = t(world.special);
      node('discover-detail-tags').innerHTML = (world.tags || [])
        .map(tag => `<span>${esc(tagLabel(tag))}</span>`).join('');
      node('discover-detail-plate').src = ASSETS + world.previews.plate;
      node('discover-detail-plate').alt = t('The illustrated world map of {name}', { name: world.name });
      node('discover-detail-globe').src = ASSETS + world.previews.globe;
      node('discover-detail-globe').alt = t('{name} seen from space', { name: world.name });
      node('discover-detail-map').src = ASSETS + world.previews.map;
      node('discover-detail-map').alt = t('The biome map of {name}', { name: world.name });
      node('discover-detail-card').src = ASSETS + world.previews.card;
      node('discover-detail-card').alt = t('The world card of {name}', { name: world.name });
      node('discover-detail-facts').innerHTML = facts(world);
    }

    function targetSelector(element) {
      if (element?.id) return '#' + CSS.escape(element.id);
      const attr = element?.getAttributeNames?.().find(name => name.startsWith('data-discover-'));
      return attr && `[${attr}="${CSS.escape(element.getAttribute(attr))}"]`;
    }

    function bookmark(previous) {
      const panel = node('tab-discover');
      const focus = panel.contains(doc.activeElement) ? targetSelector(doc.activeElement) : previous?.focus;
      const top = panel.getBoundingClientRect().top;
      const first = [...node('discover-grid').querySelectorAll('[data-discover-open], [data-discover-use]')]
        .find(el => el.getBoundingClientRect().bottom > top);
      return {shelf, collection: collection?.id, query: node('discover-search').value,
        rarity: filters.rarity, tags: [...filters.tags], focus, scroll: panel.scrollTop,
        anchor: targetSelector(first), offset: first && first.getBoundingClientRect().top - top};
    }

    async function restore(saved) {
      if (!catalogue) await loadCatalogue();
      shelf = saved.shelf;
      collection = COLLECTIONS.find(row => row.id === saved.collection) || null;
      filters.tags = new Set(saved.tags);
      filters.rarity = saved.rarity;
      node('discover-search').value = saved.query;
      render();
      const panel = node('tab-discover');
      const anchor = saved.anchor && node('discover-grid').querySelector(saved.anchor);
      panel.scrollTop = anchor ? panel.scrollTop + anchor.getBoundingClientRect().top
        - panel.getBoundingClientRect().top - saved.offset : saved.scroll;
      (saved.focus && panel.querySelector(saved.focus) || node('discover-search')).focus({preventScroll:true});
    }

    function onLanguageChange() {
      if (!catalogue) return;
      // Cards and filters are rebuilt. Recover their focus targets by the
      // same stable actions used by the delegated click handler.
      const panel = node('tab-discover');
      const focused = targetSelector(doc.activeElement);
      const opener = targetSelector(detailOpener);
      render();
      if (opened) {
        renderDetail(opened);
        if (opener) detailOpener = panel.querySelector(opener);
      }
      if (focused) panel.querySelector(focused)?.focus({preventScroll: true});
    }

    function closeDetail() {
      const dialog = node('discover-detail');
      if (dialog?.open) dialog.close();
      const card = detailOpener || opened && doc.querySelector(`[data-discover-open="${opened.id}"]`);
      opened = null;
      detailOpener = null;
      card?.focus?.();
    }

    /* Start the build on the server, then hand the running job to the
       generation window. The server names the world or, when the Library
       already has one of that name, gives it a numeral of its own. */
    async function build(world = opened) {
      if (!world || building) return null;
      building = true;
      const button = node('discover-build');
      const note = node('discover-detail-note');
      if (button) { button.disabled = true; button.textContent = t('Starting…'); }
      note.textContent = '';
      try {
        const starting = request('/api/discover/build', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: world.id }),
        });
        context.prepareWorld?.()?.catch?.(() => {});
        const response = await starting;
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.world_id) {
          throw new Error(data.error || t('This world could not be started just now.'));
        }
        closeDetail();
        context.startJob?.(data.world_id, {
          kind: 'generation',
          startText: t('Building {name} from Discover…', { name: data.name || world.name }),
          subtitle: t('Seed {seed}', { seed: world.seed }),
        });
        return data;
      } catch (error) {
        note.textContent = error.message;
        return null;
      } finally {
        building = false;
        if (button) { button.disabled = false; button.textContent = t('Build this world'); }
      }
    }

    function onClick(event) {
      const group = event.target.closest?.('[data-discover-collection]');
      const pick = event.target.closest?.('[data-discover-pick]');
      if (group) {
        collection = COLLECTIONS.find(row => row.id === group.dataset.discoverCollection);
        node('discover-search').value = '';
        render();
        node('discover-selection-title').focus();
        return;
      }
      if (pick) {
        const row = allRows().find(item => item.id === pick.dataset.discoverPick);
        if (!row) return;
        if (!row.kind) { openDetail(row.id, pick); return; }
        collection = null;
        node('discover-search').value = '';
        shelf = row.kind;
        render();
        node('discover-grid').querySelector(`[data-discover-use="${row.id}"]`)?.focus();
        return;
      }
      const shelfTab = event.target.closest?.('[data-discover-shelf]');
      if (shelfTab) { chooseShelf(shelfTab.dataset.discoverShelf); return; }
      if (event.target.closest?.('#discover-leave-selection')) {
        const previous = collection;
        collection = null;
        node('discover-search').value = '';
        render();
        if (previous) node('discover-collections').querySelector(`[data-discover-collection="${previous.id}"]`)?.focus();
        else node('discover-search').focus();
        return;
      }
      const link = event.target.closest?.('[data-discover-download]');
      if (link) {
        // Let the native handlers in desktop/downloads.py choose the path.
        if (!bridge()?.reveal_discover_download) {
          event.preventDefault();
          downloadStyle(link);
        }
        return;
      }
      const show = event.target.closest?.('[data-discover-show]');
      if (show) { showFile(show); return; }
      const use = event.target.closest?.('[data-discover-use]');
      if (use) { useEntry(catalogue.entries.find(row => row.id === use.dataset.discoverUse), use); return; }
      const tag = event.target.closest?.('[data-discover-tag]');
      if (tag) {
        const value = tag.dataset.discoverTag;
        if (filters.tags.has(value)) filters.tags.delete(value); else filters.tags.add(value);
        tag.setAttribute('aria-pressed', String(filters.tags.has(value)));
        render();
        return;
      }
      const card = event.target.closest?.('[data-discover-open]');
      if (card) { openDetail(card.dataset.discoverOpen, card); return; }
      const clear = event.target.closest?.('#discover-clear, #discover-reset');
      if (clear) {
        filters.tags.clear();
        filters.rarity = '';
        render();
        // The button just pressed hides itself; the filters keep the focus.
        node('discover-tags')?.querySelector?.('[data-discover-tag]')?.focus?.();
      }
    }

    function init() {
      if (initialized) return;
      initialized = true;
      listen(doc.defaultView, 'atlas:interface-language-changed', onLanguageChange);
      listen(doc.defaultView, 'cartovox:discover-downloaded', event => remember(event.detail.id, event.detail));
      listen(doc, 'cartovox:style-pack-changed', refreshStyle);
      listen(node('tab-discover'), 'click', onClick);
      listen(node('discover-search'), 'input', () => {
        if (collection) collection = null;
        if (catalogue) render();
      });
      listen(node('discover-more-filters'), 'click', () => {
        moreFilters = !moreFilters;
        renderFilters();
      });
      listen(node('discover-rarity'), 'change', event => {
        filters.rarity = event.target.value;
        render();
      });
      listen(node('discover-build'), 'click', () => build());
      listen(node('discover-detail-close'), 'click', closeDetail);
      listen(node('discover-detail'), 'cancel', event => { event.preventDefault(); closeDetail(); });
    }

    function dispose() {
      listeners.splice(0).forEach(remove => remove());
      initialized = false;
    }

    return { init, dispose, show, bookmark, restore, openDetail, closeDetail, build, loadCatalogue,
      state: () => ({ catalogue, filters, opened }) };
  }

  return { create, filtered, shelfCounts, dailyPicks, searchRows, COLLECTIONS, timeText, diskText, rarityLabel, tagLabel, kindLabel, RARITIES };
}));
