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
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const ASSETS = '/assets/discover/';
  const RARITIES = ['common', 'uncommon', 'rare', 'legendary', 'mythic'];

  function rarityLabel(rarity) {
    return {
      common: t('Common world'), uncommon: t('Uncommon world'), rare: t('Rare world'),
      legendary: t('Legendary world'), mythic: t('Mythic world'),
    }[rarity] || rarity;
  }

  function tagLabel(tag) {
    return {
      continents: t('Continents'), islands: t('Islands'), ice: t('Ice'), desert: t('Desert'),
      ocean: t('Ocean'), sky: t('Strange skies'), shape: t('Odd shapes'), seasons: t('Seasons'),
      tides: t('Tides'), mountains: t('Mountains'), rivers: t('Rivers'), tropics: t('Tropics'),
      volcanic: t('Volcanic'), coasts: t('Coasts'), climate: t('Climate'),
      forests: t('Forests'), lakes: t('Lakes'), magic: t('Magic'),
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

  function diskText(estimate) {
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
    const shelves = {world: 'Worlds', region: 'Regions', disc: 'Disc worlds', flat: 'Flat worlds',
      city: 'Cities', dungeon: 'Dungeons', ship: 'Ships', scene: 'Scenes', tabletop: 'Tabletop',
      style: 'Style packs', theme: 'Themes', look: 'Map looks'};
    let catalogue = null;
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
      node('discover-tags').innerHTML = tags.map(tag => `<button type="button" class="discover-tag"
        data-discover-tag="${esc(tag)}" aria-pressed="${filters.tags.has(tag)}">${esc(tagLabel(tag))}</button>`).join('');
      const rarity = node('discover-rarity');
      rarity.innerHTML = [`<option value="">${esc(t('Any rarity'))}</option>`]
        .concat(RARITIES.map(value => `<option value="${value}" ${filters.rarity === value ? 'selected' : ''}>${
          esc(rarityLabel(value))}</option>`)).join('');
    }

    function cardHtml(world) {
      return `<li><button type="button" class="discover-card" data-discover-open="${esc(world.id)}"
          data-rarity="${esc(world.rarity)}" aria-label="${esc(t('Open {name}', { name: world.name }))}">
        <span class="discover-card-picture"><img src="${ASSETS}${esc(world.previews.map)}" alt="" loading="lazy" decoding="async"></span>
        <span class="discover-card-body">
          <span class="discover-card-head"><strong data-i18n-ignore>${esc(world.name)}</strong>
            <span class="discover-rarity" data-rarity="${esc(world.rarity)}">${esc(rarityLabel(world.rarity))}</span></span>
          ${world.credit ? `<span>${esc(t('Shared by {name}', {name:world.credit}))}</span>` : ''}
          <span class="discover-card-pitch" data-i18n-ignore>${esc(t(world.pitch))}</span>
          <span class="discover-card-tags">${(world.tags || []).map(tag => `<span>${esc(tagLabel(tag))}</span>`).join('')}</span>
          <span class="discover-card-time">${esc(timeText(world.estimate))}</span>
        </span>
      </button></li>`;
    }

    function shelfCard(row) {
      const needsWorld = ['scene', 'tabletop', 'style', 'look'].includes(row.kind) && !context.activeWorld?.();
      const previews = row.previews ? Object.values(row.previews).map(path =>
        `<img src="${ASSETS}${esc(path)}" alt="" loading="lazy">`).join('') : '';
      return `<li class="discover-card">
        <span class="discover-card-picture"><img src="${esc(row.picture)}" alt="" loading="lazy"></span>
        <div class="discover-card-body"><strong>${esc(t(row.name))}</strong><p>${esc(t(row.pitch))}</p>
          ${row.credit ? `<span>${esc(t('Shared by {name}', {name:row.credit}))}</span>` : ''}
          ${row.special ? `<p>${esc(t(row.special))}</p>` : ''}
          ${previews ? `<details><summary>${esc(t('Pictures'))}</summary>${previews}</details>` : ''}
          ${needsWorld ? `<p>${esc(t('Open a saved world first.'))}</p>` : ''}
          <button type="button" class="btn" data-discover-use="${esc(row.id)}">${esc(t(needsWorld ? 'Open the Library' : 'Use this'))}</button>
        </div></li>`;
    }

    async function useEntry(row, trigger) {
      if (!row || building) return;
      const worldId = context.activeWorld?.();
      if (['scene', 'tabletop', 'style', 'look'].includes(row.kind) && !worldId) {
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
        if (row.kind === 'theme') {
          globalThis.atlasAppSettings.set({appearance: {theme: recipe.theme}});
          setStatus(t(row.name));
        } else if (row.kind === 'city') {
          await context.openPage('/city-builder.html?discover=' + encodeURIComponent(row.id));
        } else if (row.kind === 'look' || row.kind === 'style') {
          await context.prepareWorld();
          if (row.kind === 'style') {
            await globalThis.AtlasStylePacks.instance.open({trigger, preset: recipe.preset, discoverEntry: recipe.manifest ? row.id : ''});
          } else {
            const select = node('map-style-select');
            if (select.disabled || !Array.from(select.options).some(option => option.value === recipe.look)) {
              throw new Error(t('Map look unavailable.'));
            }
            select.value = recipe.look;
            select.dispatchEvent(new Event('change', {bubbles: true}));
            context.switchTab('studio');
          }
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

    function renderGrid() {
      if (shelf !== 'world') {
        node('discover-grid').innerHTML = catalogue.entries.filter(row => row.kind === shelf).map(shelfCard).join('');
        node('discover-empty').hidden = true;
        return;
      }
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
      if (reset) reset.hidden = !filters.tags.size && !filters.rarity;
    }

    function render() {
      if (!catalogue) return;
      const stale = node('discover-stale');
      // A catalogue made with another generator still builds, but its
      // pictures may not match what this version makes of the recipes.
      if (stale) stale.hidden = catalogue.current !== false;
      const kinds = new Set((catalogue.entries || []).map(row => row.kind));
      node('discover-shelf').innerHTML = Object.entries(shelves).filter(([id]) => id === 'world' || kinds.has(id))
        .map(([id, label]) => `<option value="${id}">${esc(t(label))}</option>`).join('');
      node('discover-shelf').value = shelf;
      node('discover-world-intro').hidden = shelf !== 'world';
      node('discover-tags').closest('.discover-filters').hidden = shelf !== 'world';
      renderFilters();
      renderGrid();
    }

    async function show() {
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
        [t('Build time'), timeText(world.estimate)],
        [t('Disk'), diskText(world.estimate)],
        [t('Detail'), world.tier === 'sketch' ? t('Sketch') : world.tier === 'full' ? t('Full') : t('Quick')],
        [t('Seed'), String(world.seed ?? '')],
      ].concat((world.traits || []).map(row => [t(row.label), `${row.value}${row.unit || ''}`]));
      return rows.filter(([, value]) => value)
        .map(([label, value]) => `<div><dt>${esc(label)}</dt><dd data-i18n-ignore>${esc(value)}</dd></div>`).join('');
    }

    function openDetail(id) {
      const world = (catalogue?.worlds || []).find(row => row.id === id);
      const dialog = node('discover-detail');
      if (!world || !dialog) return;
      opened = world;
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
      node('discover-detail-note').textContent = '';
      node('discover-build').disabled = building;
      if (!dialog.open) dialog.showModal?.();
      node('discover-detail-title').focus?.();
    }

    function closeDetail() {
      const dialog = node('discover-detail');
      if (dialog?.open) dialog.close();
      const card = opened && doc.querySelector(`[data-discover-open="${opened.id}"]`);
      opened = null;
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
      const use = event.target.closest?.('[data-discover-use]');
      if (use) { useEntry(catalogue.entries.find(row => row.id === use.dataset.discoverUse), use); return; }
      const tag = event.target.closest?.('[data-discover-tag]');
      if (tag) {
        const value = tag.dataset.discoverTag;
        if (filters.tags.has(value)) filters.tags.delete(value); else filters.tags.add(value);
        tag.setAttribute('aria-pressed', String(filters.tags.has(value)));
        renderGrid();
        return;
      }
      const card = event.target.closest?.('[data-discover-open]');
      if (card) { openDetail(card.dataset.discoverOpen); return; }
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
      listen(node('tab-discover'), 'click', onClick);
      listen(node('discover-shelf'), 'change', event => { shelf = event.target.value; setStatus(''); render(); });
      listen(node('discover-rarity'), 'change', event => {
        filters.rarity = event.target.value;
        renderGrid();
      });
      listen(node('discover-build'), 'click', () => build());
      listen(node('discover-detail-close'), 'click', closeDetail);
      listen(node('discover-detail'), 'cancel', event => { event.preventDefault(); closeDetail(); });
    }

    function dispose() {
      listeners.splice(0).forEach(remove => remove());
      initialized = false;
    }

    return { init, dispose, show, openDetail, closeDetail, build, loadCatalogue,
      state: () => ({ catalogue, filters, opened }) };
  }

  return { create, filtered, timeText, diskText, rarityLabel, tagLabel, RARITIES };
}));
